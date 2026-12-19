"""Phase 9 end-to-end API integration tests covering full Module 1 workflow."""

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
from app.services.intelligence.ai_analyzer import GeneratedAnalysisSchema
from app.services.research.openai_client import CitedSource, StructuredWebResponse
from app.services.research.web_research_agent import RawDiscoveredProject, WebResearchBatchResult


@pytest.fixture()
def e2e_client(monkeypatch):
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
        openai_api_key="sk-test-e2e-only",
        openai_model="gpt-test-e2e",
        n8n_webhook_secret="n8n-secret-123",
        single_request_research_enabled=False,
    )
    monkeypatch.setattr("app.services.research.orchestrator.get_settings", lambda: test_settings)

    run_counter = {"n": 0}

    class FakeOpenAIClient:
        def run_structured_web_search(self, **kwargs):
            schema = kwargs["response_schema"]
            if schema is WebResearchBatchResult:
                status_val = "proposed" if run_counter["n"] == 1 else "ongoing"
                cost_val = None if run_counter["n"] == 1 else "Rs. 63,246 crore"
                return StructuredWebResponse(
                    parsed=WebResearchBatchResult(
                        projects=[
                            RawDiscoveredProject(
                                project_name="Chennai Metro Phase 2 Poonamallee - Porur Stretch",
                                category="Metro Rail",
                                description="Elevated metro corridor connecting Poonamallee and Porur.",
                                announcing_authority="CMRL",
                                announcement_date="2025-01-10",
                                expected_completion_date="2027",
                                status=status_val,
                                estimated_cost=cost_val,
                                relevant_location="Poonamallee",
                                district="Tiruvallur",
                                nearby_growth_corridors=["Kattupakkam", "Porur"],
                                source_title="CMRL Official Corridor Update",
                                source_url="https://chennaimetrorail.org/phase2-corridor4",
                                is_verified_source=True,
                            )
                        ]
                    ),
                    citations=[
                        CitedSource(
                            url="https://chennaimetrorail.org/phase2-corridor4",
                            title="CMRL Official Corridor Update",
                        )
                    ],
                    model="gpt-test-e2e",
                )
            return StructuredWebResponse(
                parsed=GeneratedAnalysisSchema(
                    executive_summary="CMRL Phase 2 stretch improves Poonamallee-Porur transit.",
                    infrastructure_details="Elevated metro alignment via Kattupakkam.",
                    geographic_relevance="Direct impact on Poonamallee, Kattupakkam, and Porur.",
                    connectivity_benefits="Reduces Mount-Poonamallee road commute times.",
                    real_estate_opportunities="Supports transit-oriented residential catchment.",
                    risks_and_limitations="Commissioning timeline depends on viaduct civil works.",
                    recommended_monitoring_action="Review CMRL monthly progress bulletins.",
                    verified_facts=["CMRL corridor connects Poonamallee and Porur."],
                    ai_assessments=["Assessment: Nearby Kattupakkam gains feeder access."],
                ),
                model="gpt-test-e2e",
            )

    monkeypatch.setattr(
        "app.services.research.orchestrator.OpenAIResponsesClient",
        lambda *a, **kw: FakeOpenAIClient(),
    )

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings

    # Wrap POST /research/run test calls to increment run_counter cleanly
    client = TestClient(app)
    yield client, run_counter

    app.dependency_overrides.clear()
    engine.dispose()


def test_end_to_end_research_dedup_n8n_and_dashboard_queries(e2e_client):
    client, run_counter = e2e_client

    # 1. n8n webhook rejects invalid secret and accepts valid secret
    bad_n8n = client.post(
        "/api/v1/research/run",
        json={"locations": ["Poonamallee"], "trigger_type": "n8n_webhook"},
        headers={"X-N8N-Webhook-Secret": "wrong"},
    )
    assert bad_n8n.status_code == 401

    # 2. Run 1: discovers and creates verified project with AI analysis & location mappings
    run_counter["n"] = 1
    r1 = client.post(
        "/api/v1/research/run",
        json={"locations": ["Poonamallee"], "idempotency_key": "cycle-1"},
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["status"] == "completed"
    assert d1["projects_created"] == 1
    assert d1["projects_updated"] == 0

    # Idempotency check: re-submitting same key returns existing run without re-running
    r1_dup = client.post(
        "/api/v1/research/run",
        json={"locations": ["Poonamallee"], "idempotency_key": "cycle-1"},
    )
    assert r1_dup.status_code == 200
    assert r1_dup.json()["id"] == d1["id"]

    # 3. Verify dashboard summary & project detail
    summary = client.get("/api/v1/projects/summary").json()
    assert summary["total_projects"] == 1
    assert summary["proposed_projects"] == 1
    assert summary["verified_projects"] == 1

    projects = client.get("/api/v1/projects", params={"location": "Kattupakkam"}).json()
    assert projects["total"] == 1
    pid = projects["items"][0]["id"]

    detail = client.get(f"/api/v1/projects/{pid}").json()
    assert detail["latest_ai_analysis"]["confidence_level"] == "high"
    mapped_names = {m["location_name"] for m in detail["location_mappings"]}
    assert {"Poonamallee", "Kattupakkam", "Porur"}.issubset(mapped_names)

    # 4. Run 2: same project transitions from proposed -> ongoing & gains cost -> updates existing record
    run_counter["n"] = 2
    r2 = client.post(
        "/api/v1/research/run",
        json={"locations": ["Poonamallee"], "trigger_type": "n8n_webhook"},
        headers={"X-N8N-Webhook-Secret": "n8n-secret-123"},
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["projects_created"] == 0
    assert d2["projects_updated"] == 1

    detail_after = client.get(f"/api/v1/projects/{pid}").json()
    assert detail_after["status"] == "ongoing"
    assert detail_after["estimated_cost"] == "Rs. 63,246 crore"
    assert len(detail_after["status_history"]) == 2
    assert detail_after["status_history"][0]["previous_status"] == "proposed"
    assert detail_after["status_history"][0]["new_status"] == "ongoing"

    analyses = client.get(f"/api/v1/projects/{pid}/analysis").json()
    assert len(analyses) == 2
    assert analyses[0]["is_latest"] is True
    assert analyses[1]["is_latest"] is False


def test_audit_regression_fixes_negation_sansad_and_near_duplicates():
    from app.models.enums import RelevanceType, VerificationStatus
    from app.services.intelligence.deduplication import ProjectPersistenceService
    from app.services.intelligence.location_intelligence import analyze_project_locations
    from app.services.research.extraction_validator import (
        ValidatedInfrastructureProject,
        classify_source_url,
    )

    # 1. sansad.in must be classified as official government source
    ok, dom, stype, official = classify_source_url(
        "https://sansad.in/getFile/annex/271/AU2830_lfScKq.pdf?source=pqars"
    )
    assert ok is True and dom == "sansad.in" and stype == "government" and official is True

    engine = create_engine("sqlite://")
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        seed_default_locations(db)

        # 2. Negated location text ("not in Sunguvarchatram itself") must NOT match as direct
        mmlp = ValidatedInfrastructureProject(
            project_name="Mappedu Multimodal Logistics Park",
            category="Port & Logistics",
            status="ongoing",
            primary_location="Mappedu, 11 km from Sriperumbudur NH-48 junction; not in Sunguvarchatram itself",
            source_url="https://shipmin.gov.in/mmlp.pdf",
            source_domain="shipmin.gov.in",
            source_type="government",
            is_official=True,
            verification_status=VerificationStatus.VERIFIED.value,
        )
        matches = analyze_project_locations(db, mmlp)
        by_name = {m.location_name: m for m in matches}
        assert by_name["Sriperumbudur"].relevance_type == RelevanceType.DIRECT.value
        assert by_name["Sunguvarchatram"].relevance_type == RelevanceType.NEARBY.value

        # 3. Near-duplicate merging across batches (same URL + subset/synonym names) & corridor guard
        svc = ProjectPersistenceService()
        r_a = svc.upsert_project(
            db,
            ValidatedInfrastructureProject(
                project_name="Guduvanchery-Chengalpattu fourth railway line",
                category="Railway & Suburban Rail",
                status="ongoing",
                primary_location="Guduvanchery",
                source_url="https://www.dtnext.in/story/4th-line",
                source_domain="dtnext.in",
                source_type="news",
                is_official=False,
                verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
            ),
        )
        r_b = svc.upsert_project(
            db,
            ValidatedInfrastructureProject(
                project_name="Tambaram-Chengalpattu fourth railway line",
                category="Railway & Suburban Rail",
                status="ongoing",
                primary_location="Tambaram",
                source_url="https://www.dtnext.in/story/4th-line",
                source_domain="dtnext.in",
                source_type="news",
                is_official=False,
                verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
            ),
        )
        assert r_a.action == "created"
        assert r_a.project.id == r_b.project.id

        # Different numbered corridors must NOT merge
        c3 = svc.upsert_project(
            db,
            ValidatedInfrastructureProject(
                project_name="Chennai Metro Phase 2 Corridor 3",
                category="Metro Rail",
                status="ongoing",
                primary_location="OMR",
                source_url="https://chennaimetrorail.org/c3",
                source_domain="chennaimetrorail.org",
                source_type="statutory_body",
                is_official=True,
                verification_status=VerificationStatus.VERIFIED.value,
            ),
        )
        c4 = svc.upsert_project(
            db,
            ValidatedInfrastructureProject(
                project_name="Chennai Metro Phase 2 Corridor 4",
                category="Metro Rail",
                status="ongoing",
                primary_location="Poonamallee",
                source_url="https://chennaimetrorail.org/c4",
                source_domain="chennaimetrorail.org",
                source_type="statutory_body",
                is_official=True,
                verification_status=VerificationStatus.VERIFIED.value,
            ),
        )
        assert c3.project.id != c4.project.id
    engine.dispose()
