"""Master Task Phase 3 tests: Adaptive 24-section reports, versioning, diff comparison & PDF export."""

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.seed import seed_default_locations
from app.db.session import get_db
from app.main import create_app
from app.models import (
    AIAnalysis,
    InfrastructureProject,
    InfrastructureSource,
    ProjectEvidenceClaim,
    ProjectLocationMapping,
    ProjectMedia,
)
from app.models.enums import (
    GeographicImpactClassification,
    InfrastructureCategory,
    MediaType,
    ProjectStatus,
    RelevanceType,
    VerificationStatus,
)
from app.services.intelligence.report_generator import (
    AdaptiveAIReportOutput,
    AdaptiveProjectReportEngine,
    DynamicSectionOutput,
    select_applicable_section_keys,
)
from app.services.intelligence.report_versioning import (
    compare_report_versions,
    persist_versioned_report,
)
from app.services.reports.pdf_service import (
    generate_consolidated_management_pdf,
    generate_project_report_pdf,
)
from app.services.research.openai_client import OpenAIResearchError, StructuredWebResponse


@pytest.fixture()
def phase3_env():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    with TestingSession() as db:
        seed_default_locations(db)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    test_settings = Settings(
        openai_api_key="sk-phase3-test-secret",
        openai_model="gpt-6.2-astra",
        openai_input_cost_per_1m_usd=0.0,
        openai_output_cost_per_1m_usd=0.0,
    )
    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings
    client = TestClient(app)

    yield client, TestingSession, test_settings

    app.dependency_overrides.clear()
    engine.dispose()


class StubReportOpenAIClient:
    def __init__(self, output: AdaptiveAIReportOutput, raise_err: Exception | None = None):
        self.output = output
        self.raise_err = raise_err
        self.calls: list[dict] = []

    def run_structured_web_search(self, **kwargs):
        self.calls.append(kwargs)
        if self.raise_err:
            raise self.raise_err
        return StructuredWebResponse(
            parsed=self.output,
            model="gpt-6.2-astra",
            input_tokens=2100,
            output_tokens=950,
            total_tokens=3050,
        )


def test_category_adaptive_section_selection_and_titles(phase3_env):
    _, TestingSession, _ = phase3_env
    with TestingSession() as db:
        # 1. Metro Rail (ongoing + tender claim) -> includes tender & construction sections
        metro = InfrastructureProject(
            project_name="CMRL Phase 2 Corridor 5",
            normalized_name="cmrl phase 2 corridor 5",
            category=InfrastructureCategory.METRO_RAIL.value,
            status=ProjectStatus.ONGOING.value,
            verification_status=VerificationStatus.VERIFIED.value,
            dedup_fingerprint="fp_p3_metro",
            primary_location="Porur",
        )
        # 2. Water Infrastructure (new, no tenders or construction progress yet) -> omits tender/construction
        water = InfrastructureProject(
            project_name="Perur 400 MLD Desalination Feasibility",
            normalized_name="perur 400 mld desalination feasibility",
            category=InfrastructureCategory.WATER_INFRASTRUCTURE.value,
            status=ProjectStatus.NEW.value,
            verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
            dedup_fingerprint="fp_p3_water",
            primary_location="ECR",
        )
        db.add_all([metro, water])
        db.flush()
        db.add(
            ProjectEvidenceClaim(
                project_id=metro.id,
                claim_category="tender",
                claim_text="Viaduct civil package tender awarded.",
                source_url="https://chennaimetrorail.org/tenders",
                verification_status=VerificationStatus.VERIFIED.value,
            )
        )
        db.commit()

        metro_keys = select_applicable_section_keys(metro, metro.evidence_claims, [])
        water_keys = select_applicable_section_keys(water, [], [])

        assert "tender_and_contract_details" in metro_keys
        assert "construction_progress" in metro_keys
        assert len(metro_keys) == 24

        assert "tender_and_contract_details" not in water_keys
        assert "construction_progress" not in water_keys
        assert len(water_keys) == 22

        # Deterministic category customization check
        engine = AdaptiveProjectReportEngine(
            client=StubReportOpenAIClient(
                output=AdaptiveAIReportOutput(
                    report_title="Water Feasibility Brief",
                    narrative_sections=[
                        DynamicSectionOutput(
                            key="executive_summary",
                            title="Executive Summary",
                            content="400 MLD Perur feasibility initiated; cost and tenders unavailable.",
                        )
                    ],
                )
            ),
            settings=Settings(openai_api_key="sk-test"),
        )
        rep = engine.generate_report(db, project_id=water.id, use_ai=True)
        titles = {s["key"]: s["title"] for s in rep.sections}
        assert "Capacity (MLD)" in titles["route_stations_and_locations"]
        # Cost unknown when rate=0 -> None (not $0.00)
        assert rep.estimated_cost_usd is None
        assert rep.total_tokens == 3050


def test_evidence_conflicts_fallback_and_version_comparison_api(phase3_env, monkeypatch):
    client, TestingSession, _ = phase3_env
    now = datetime.now(timezone.utc)

    with TestingSession() as db:
        proj = InfrastructureProject(
            project_name="SIPCOT Sriperumbudur Logistics Node",
            normalized_name="sipcot sriperumbudur logistics node",
            category=InfrastructureCategory.INDUSTRIAL_PARKS.value,
            status=ProjectStatus.PROPOSED.value,
            verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
            dedup_fingerprint="fp_p3_sipcot",
            primary_location="Sriperumbudur",
        )
        db.add(proj)
        db.flush()
        src1 = InfrastructureSource(
            project_id=proj.id,
            source_title="The Hindu Logistics Update",
            source_url="https://thehindu.com/sipcot-logistics",
            source_domain="thehindu.com",
            source_type="news",
            is_official=False,
            verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
            source_organization="The Hindu",
        )
        db.add(src1)
        db.add(
            ProjectLocationMapping(
                project_id=proj.id,
                location_id=2,  # Sriperumbudur
                relevance_type=RelevanceType.CORRIDOR.value,
                impact_classification=GeographicImpactClassification.INDIRECT_CORRIDOR.value,
                evidence_basis="Initial news mention near NH48 corridor.",
            )
        )
        db.add(
            ProjectEvidenceClaim(
                project_id=proj.id,
                claim_category="general",
                claim_text="Unverified local rumor mentions warehouse zone.",
                source_url="https://thehindu.com/sipcot-logistics",
                source_organization="The Hindu",
                verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
            )
        )
        db.commit()
        pid = proj.id

    # Version 1: simulate OpenAI failure -> clean deterministic fallback report
    monkeypatch.setattr(
        "app.services.intelligence.report_generator.OpenAIResponsesClient",
        lambda *a, **kw: StubReportOpenAIClient(
            output=AdaptiveAIReportOutput(report_title="unused"),
            raise_err=OpenAIResearchError("Rate limit", status_code=429),
        ),
    )
    res_v1 = client.post(f"/api/v1/projects/{pid}/reports/generate", json={"use_ai": True})
    assert res_v1.status_code == 201
    v1_body = res_v1.json()
    assert v1_body["version_number"] == 1
    assert v1_body["model_used"] == "deterministic-fallback"
    assert v1_body["estimated_cost_usd"] is None
    assert "Estimated project cost and funding pattern are not available." in str(v1_body["sections_json"])

    # Enrich project in DB before generating Version 2
    with TestingSession() as db:
        proj = db.get(InfrastructureProject, pid)
        assert proj is not None
        proj.verification_status = VerificationStatus.VERIFIED.value
        proj.estimated_cost = "Rs 1,250 crore"
        proj.has_conflicting_claims = True
        src2 = InfrastructureSource(
            project_id=pid,
            source_title="SIPCOT Official Release",
            source_url="https://sipcot.tn.gov.in/logistics-park-sanction",
            source_domain="sipcot.tn.gov.in",
            source_type="government",
            is_official=True,
            verification_status=VerificationStatus.VERIFIED.value,
            source_organization="SIPCOT",
        )
        db.add(src2)
        db.add(
            ProjectEvidenceClaim(
                project_id=pid,
                claim_category="budget",
                claim_text="SIPCOT sanctioned Rs 1,250 crore; earlier article cited Rs 980 crore.",
                extracted_value="Rs 1,250 crore",
                source_url="https://sipcot.tn.gov.in/logistics-park-sanction",
                source_organization="SIPCOT",
                verification_status=VerificationStatus.VERIFIED.value,
                is_conflicting=True,
                conflict_group="estimated_cost",
                conflict_explanation="News estimate Rs 980 crore vs SIPCOT GO Rs 1,250 crore.",
            )
        )
        db.add(
            ProjectMedia(
                project_id=pid,
                media_url="https://sipcot.tn.gov.in/maps/sriperumbudur-park.png",
                source_page_url="https://sipcot.tn.gov.in/logistics-park-sanction",
                source_organization="SIPCOT",
                title="SIPCOT Logistics Park Alignment Map",
                media_type=MediaType.ROUTE_MAP.value,
                published_or_captured_date=date(2026, 11, 10),
                verification_status=VerificationStatus.VERIFIED.value,
                is_verified=True,
                attribution_note="Official SIPCOT Master Plan Map",
                retrieved_at=now,
            )
        )
        mapping = db.query(ProjectLocationMapping).filter_by(project_id=pid).one()
        mapping.impact_classification = GeographicImpactClassification.DIRECT_SCOPE.value
        mapping.evidence_basis = "Confirmed directly inside SIPCOT Sriperumbudur sector."
        db.commit()

    # Version 2 via mocked GPT-6.2 Astra
    monkeypatch.setattr(
        "app.services.intelligence.report_generator.OpenAIResponsesClient",
        lambda *a, **kw: StubReportOpenAIClient(
            output=AdaptiveAIReportOutput(
                report_title="SIPCOT Sriperumbudur Logistics Node — Industrial Report v2",
                narrative_sections=[
                    DynamicSectionOutput(
                        key="executive_summary",
                        title="Executive Summary",
                        content="SIPCOT formally sanctioned Rs 1,250 crore for the Sriperumbudur logistics park.",
                        source_urls=["https://sipcot.tn.gov.in/logistics-park-sanction"],
                    )
                ],
                verified_facts_bullets=[
                    "SIPCOT sanctioned Rs 1,250 crore per official notification."
                ],
                ai_assessment_bullets=[
                    "Industrial warehouse employment likely increases rental/plot interest near NH48."
                ],
            )
        ),
    )
    res_v2 = client.post(f"/api/v1/projects/{pid}/reports/generate", json={"use_ai": True})
    assert res_v2.status_code == 201
    v2_body = res_v2.json()
    assert v2_body["version_number"] == 2
    assert v2_body["model_used"] == "gpt-6.2-astra"
    assert v2_body["total_tokens"] == 3050

    # Both v1 and v2 preserved in history
    history = client.get(f"/api/v1/projects/{pid}/analysis").json()
    assert len(history) == 2
    assert [h["version_number"] for h in history] == [2, 1]
    assert history[0]["is_latest"] is True and history[1]["is_latest"] is False

    # Compare v1 vs v2
    diff = client.get(
        f"/api/v1/projects/{pid}/reports/compare",
        params={"from_version": 1, "to_version": 2},
    )
    assert diff.status_code == 200
    diff_data = diff.json()
    assert len(diff_data["new_sources"]) == 1
    assert diff_data["new_sources"][0]["organization"] == "SIPCOT"
    assert len(diff_data["new_conflicting_claims"]) == 1
    assert len(diff_data["changed_geographic_classifications"]) == 1
    assert diff_data["changed_geographic_classifications"][0]["new_classification"] == "Direct Scope"
    assert len(diff_data["newly_discovered_information"]) >= 1
    assert len(diff_data["updated_project_facts"]) >= 1

    # PDF Export endpoints (latest and specific report_id)
    pdf_latest = client.get(f"/api/v1/projects/{pid}/reports/latest/pdf")
    assert pdf_latest.status_code == 200
    assert pdf_latest.headers["content-type"] == "application/pdf"
    assert "stepsstone_project_" in pdf_latest.headers["content-disposition"]
    assert pdf_latest.content.startswith(b"%PDF-1.")
    assert len(pdf_latest.content) > 2500

    pdf_v1 = client.get(f"/api/v1/projects/{pid}/reports/{v1_body['id']}/pdf")
    assert pdf_v1.status_code == 200
    assert "v1.pdf" in pdf_v1.headers["content-disposition"]


def test_pdf_service_handles_no_media_and_consolidated_management_brief(phase3_env):
    """Verify PDF renders safely with zero verified media and consolidated portfolio helper."""
    _, TestingSession, _ = phase3_env
    with TestingSession() as db:
        proj = InfrastructureProject(
            project_name="Adyar River Bridge Widening",
            normalized_name="adyar river bridge widening",
            category=InfrastructureCategory.BRIDGES_CONNECTIVITY.value,
            status=ProjectStatus.PROPOSED.value,
            verification_status=VerificationStatus.UNVERIFIED.value,
            dedup_fingerprint="fp_p3_bridge",
            primary_location="Porur",
        )
        db.add(proj)
        db.flush()

        # AI illustration only -> excluded from verified media in PDF
        db.add(
            ProjectMedia(
                project_id=proj.id,
                media_url="https://blog.example.org/ai-bridge.png",
                media_type=MediaType.AI_ILLUSTRATION.value,
                is_verified=False,
            )
        )
        db.commit()

        rep_data = AdaptiveProjectReportEngine().generate_report(db, project_id=proj.id, use_ai=False)
        persisted = persist_versioned_report(db, project_id=proj.id, report=rep_data)

        pdf_bytes = generate_project_report_pdf(
            project=proj,
            report=persisted,
            sources=[],
            claims=[],
            media_items=proj.media_items,
            location_mappings=[],
        )
        assert pdf_bytes.startswith(b"%PDF-1.")
        assert len(pdf_bytes) > 1500

        consolidated = generate_consolidated_management_pdf(
            projects=[proj],
            management_summary={
                "major_developments": ["Adyar bridge widening proposed near Porur."],
                "priority_locations": ["Porur (1 proposed crossing)"],
                "critical_risks": ["Awaiting official PWD/Highways tender verification."],
                "recommended_actions": ["Monitor Tamil Nadu Highways notifications."],
            },
        )
        assert consolidated.startswith(b"%PDF-1.")
        assert len(consolidated) > 1500
        assert isinstance(compare_report_versions(persisted, persisted), object)
        assert isinstance(AIAnalysis, type)
        assert isinstance(Decimal("0.01"), Decimal)
