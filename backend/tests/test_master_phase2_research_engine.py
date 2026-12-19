"""Master Task Phase 2 mocked tests: Dynamic Astra Deep Research, claims, media, 5-tier geo & enrichment."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, estimate_openai_cost_usd
from app.db.base import Base
from app.db.seed import seed_default_locations
from app.models import (
    InfrastructureProject,
    InfrastructureSource,
    ProjectEvidenceClaim,
    ProjectLocationMapping,
    ProjectMedia,
    ProjectStatusHistory,
)
from app.models.enums import (
    GeographicImpactClassification,
    InfrastructureCategory,
    MediaType,
    ProjectStatus,
    VerificationStatus,
)
from app.services.intelligence.enrichment_service import ProjectEnrichmentService
from app.services.intelligence.location_intelligence import (
    evaluate_project_geography,
    haversine_km,
)
from app.services.research.category_research_strategy import (
    build_project_deep_research_prompt,
    get_category_strategy,
)
from app.services.research.deep_research_agent import (
    DeepProjectResearchAgent,
    DeepResearchExtractionResult,
    RawDiscoveredMedia,
    RawDiscoveredSource,
    RawExtractedClaim,
    RawLocationEvidence,
    UpdatedProjectMetadata,
)
from app.services.research.openai_client import CitedSource, StructuredWebResponse


@pytest.fixture()
def phase2_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = TestingSession()
    seed_default_locations(session)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


class StubDeepOpenAIClient:
    def __init__(self, result: DeepResearchExtractionResult, citations: list[CitedSource]):
        self.result = result
        self.citations = citations
        self.calls: list[dict] = []

    def run_structured_web_search(self, **kwargs):
        self.calls.append(kwargs)
        return StructuredWebResponse(
            parsed=self.result,
            citations=self.citations,
            model="gpt-6.2-astra",
            input_tokens=1850,
            output_tokens=620,
            total_tokens=2470,
        )


def test_category_adaptive_strategies_and_cost_estimator(phase2_db):
    metro = get_category_strategy(InfrastructureCategory.METRO_RAIL.value)
    highway = get_category_strategy(InfrastructureCategory.HIGHWAY.value)
    water = get_category_strategy(InfrastructureCategory.WATER_INFRASTRUCTURE.value)
    urban = get_category_strategy(InfrastructureCategory.URBAN_DEVELOPMENT.value)
    sipcot = get_category_strategy(InfrastructureCategory.INDUSTRIAL_PARKS.value)

    assert "chennaimetrorail.org" in metro.preferred_domains
    assert "nhai.gov.in" in highway.preferred_domains
    assert "cmwssb.tn.gov.in" in water.preferred_domains
    assert "cmdachennai.gov.in" in urban.preferred_domains
    assert "sipcot.tn.gov.in" in sipcot.preferred_domains

    proj = InfrastructureProject(
        project_name="Parandur Greenfield Airport Phase 1",
        normalized_name="parandur greenfield airport phase 1",
        category=InfrastructureCategory.AIRPORT.value,
        status=ProjectStatus.PROPOSED.value,
        verification_status=VerificationStatus.UNVERIFIED.value,
        dedup_fingerprint="fp_parandur_test",
        primary_location="Sriperumbudur",
    )
    phase2_db.add(proj)
    phase2_db.flush()

    prompt, strat, missing = build_project_deep_research_prompt(
        proj,
        existing_sources=[],
        existing_claims=[],
        monitored_location_names=["Poonamallee", "Sriperumbudur", "OMR"],
    )
    assert strat.category == InfrastructureCategory.AIRPORT.value
    assert "aai.aero" in prompt
    assert "estimated/revised budget" in missing
    assert "Do NOT repeat stored facts" in prompt

    settings = Settings(
        openai_input_cost_per_1m_usd=2.50,
        openai_output_cost_per_1m_usd=10.00,
    )
    cost = estimate_openai_cost_usd(1_000_000, 500_000, settings=settings)
    assert cost == Decimal("7.500000")
    assert estimate_openai_cost_usd(1000, 500, settings=Settings()) is None


def test_deep_research_airport_missing_field_enrichment_media_and_tokens(phase2_db):
    proj = InfrastructureProject(
        project_name="Chennai Greenfield International Airport Parandur",
        normalized_name="chennai greenfield international airport parandur",
        category=InfrastructureCategory.AIRPORT.value,
        status=ProjectStatus.PROPOSED.value,
        verification_status=VerificationStatus.UNVERIFIED.value,
        dedup_fingerprint="fp_airport_001",
        primary_location="Sriperumbudur",
    )
    phase2_db.add(proj)
    phase2_db.commit()

    fake_res = DeepResearchExtractionResult(
        research_queries_executed=["Parandur greenfield airport TIDCO AAI site clearance status"],
        updated_metadata=UpdatedProjectMetadata(
            status="awaiting_approval",
            announcing_authority="TIDCO & Airports Authority of India",
            announcement_date="2025-02-14",
            expected_completion_date="2028-12",
            estimated_cost="Rs 20,000 crore",
            district="Kancheepuram",
            description="Greenfield international airport proposed near Parandur in Sriperumbudur taluk.",
            connectivity_benefits="Connects via NH48 and proposed CMRL extension.",
        ),
        discovered_sources=[
            RawDiscoveredSource(
                source_title="TIDCO Parandur Airport Update",
                source_url="https://tidco.com/parandur-airport-site-clearance",
                source_organization="TIDCO",
                published_date="2025-02-14",
                supporting_evidence="Stage-1 site clearance obtained from Ministry of Civil Aviation.",
            ),
            RawDiscoveredSource(
                source_title="Blocked Fake Domain",
                source_url="https://example.com/fake-source",
            ),
        ],
        extracted_claims=[
            RawExtractedClaim(
                claim_category="approval",
                claim_text="Ministry granted in-principle site clearance for Parandur airport.",
                extracted_value="Site clearance granted",
                source_url="https://tidco.com/parandur-airport-site-clearance",
                source_organization="TIDCO",
                publication_date="2025-02-14",
                supporting_evidence="Official TIDCO project release.",
                is_verified_claim=True,
            ),
        ],
        discovered_media=[
            RawDiscoveredMedia(
                media_url="https://tidco.com/assets/parandur-site-map.png",
                source_page_url="https://tidco.com/parandur-airport-site-clearance",
                source_organization="TIDCO",
                title="Official Parandur Site Boundary Map",
                media_type=MediaType.GEOGRAPHICAL_MAP.value,
                published_or_captured_date="2025-02-14",
            ),
        ],
        location_evidence=[
            RawLocationEvidence(
                location_name="Sriperumbudur",
                proposed_classification=GeographicImpactClassification.DIRECT_SCOPE.value,
                evidence_text="Parandur site falls within Sriperumbudur influence belt.",
                coordinates_note="Verified taluk hub coordinates",
            ),
            RawLocationEvidence(
                location_name="Sunguvarchatram",
                proposed_classification=GeographicImpactClassification.NEARBY_CONFIRMED.value,
                evidence_text="Confirmed adjacent NH48 feeder access near Sunguvarchatram junction.",
                coordinates_note="Verified NH48 junction proximity",
            ),
        ],
        missing_information_gaps=["Final EPC concession tender schedule pending"],
    )

    stub_client = StubDeepOpenAIClient(
        fake_res,
        [CitedSource(url="https://tidco.com/parandur-airport-site-clearance", title="TIDCO Update")],
    )
    settings = Settings(openai_input_cost_per_1m_usd=2.0, openai_output_cost_per_1m_usd=8.0)
    agent = DeepProjectResearchAgent(client=stub_client, settings=settings)

    deep_out = agent.research_project(
        proj,
        existing_sources=[],
        existing_claims=[],
        monitored_location_names=["Sriperumbudur", "Sunguvarchatram", "OMR"],
    )
    assert deep_out.total_tokens == 2470
    assert deep_out.estimated_cost_usd == Decimal("0.008660")
    assert stub_client.calls[0]["enable_web_search"] is True

    summary = ProjectEnrichmentService().apply_deep_research(phase2_db, project=proj, deep_output=deep_out)
    phase2_db.commit()

    assert summary.new_sources_added == 1  # blocked example.com ignored
    assert summary.new_claims_saved == 1
    assert summary.new_media_saved == 1
    assert proj.verification_status == VerificationStatus.VERIFIED.value
    assert proj.status == ProjectStatus.AWAITING_APPROVAL.value
    assert proj.estimated_cost == "Rs 20,000 crore"
    assert proj.announcement_date == date(2025, 2, 14)
    assert proj.deep_research_count == 1
    assert proj.completeness_score is not None and proj.completeness_score >= 0.85

    media_row = phase2_db.query(ProjectMedia).filter_by(project_id=proj.id).one()
    assert media_row.is_verified is True
    assert media_row.source_organization == "TIDCO"

    # Check 12-corridor 5-tier classification
    by_loc = {c.location_name: c for c in summary.location_classifications}
    assert len(by_loc) == 12
    assert by_loc["Sriperumbudur"].impact_classification == GeographicImpactClassification.DIRECT_SCOPE.value
    assert by_loc["Sunguvarchatram"].impact_classification == GeographicImpactClassification.NEARBY_CONFIRMED.value
    assert by_loc["Oragadam"].impact_classification == GeographicImpactClassification.NEARBY_UNCONFIRMED.value
    assert by_loc["ECR"].impact_classification == GeographicImpactClassification.NO_ESTABLISHED_RELATIONSHIP.value
    # Mapping table preserves only affected corridors (not ECR/OMR unrelated ones)
    mapped_count = phase2_db.query(ProjectLocationMapping).filter_by(project_id=proj.id).count()
    assert mapped_count < 12


def test_verified_fact_preservation_conflict_retention_and_ai_media_guard(phase2_db):
    """Verify uncorroborated claims never overwrite verified facts and conflicts are preserved."""
    proj = InfrastructureProject(
        project_name="Nemmeli 150 MLD Desalination Plant",
        normalized_name="nemmeli 150 mld desalination plant",
        category=InfrastructureCategory.WATER_INFRASTRUCTURE.value,
        status=ProjectStatus.ONGOING.value,
        verification_status=VerificationStatus.VERIFIED.value,
        dedup_fingerprint="fp_water_nemmeli",
        announcing_authority="CMWSSB",
        estimated_cost="Rs 1,516 crore",
        expected_completion_date="2026-06",
        primary_location="ECR",
        district="Chengalpattu",
    )
    phase2_db.add(proj)
    phase2_db.flush()
    phase2_db.add(
        InfrastructureSource(
            project_id=proj.id,
            source_url="https://cmwssb.tn.gov.in/nemmeli-150mld",
            source_domain="cmwssb.tn.gov.in",
            source_type="government",
            is_official=True,
            verification_status=VerificationStatus.VERIFIED.value,
        )
    )
    phase2_db.commit()

    weak_conflict_res = DeepResearchExtractionResult(
        updated_metadata=UpdatedProjectMetadata(
            status="completed",  # Weak blog tries to change status & overwrite cost
            estimated_cost="Rs 2,100 crore",
            expected_completion_date="2028-01",
        ),
        discovered_sources=[
            RawDiscoveredSource(
                source_title="Unverified Forum Post",
                source_url="https://randominfraforum.in/nemmeli-rumor",
                source_organization="Random Forum",
            )
        ],
        extracted_claims=[
            RawExtractedClaim(
                claim_category="budget",
                claim_text="Forum rumor suggests cost escalated to Rs 2,100 crore.",
                extracted_value="Rs 2,100 crore",
                source_url="https://randominfraforum.in/nemmeli-rumor",
                source_organization="Random Forum",
                is_verified_claim=True,  # Must NOT trust AI flag for unverified URL
            )
        ],
        discovered_media=[
            RawDiscoveredMedia(
                media_url="https://randominfraforum.in/render.png",
                source_organization="Forum",
                media_type=MediaType.AI_ILLUSTRATION.value,
            )
        ],
    )
    agent = DeepProjectResearchAgent(
        client=StubDeepOpenAIClient(weak_conflict_res, []),
        settings=Settings(openai_api_key="sk-test"),
    )
    out = agent.research_project(
        proj,
        existing_sources=proj.sources,
        existing_claims=[],
        monitored_location_names=["ECR", "OMR"],
    )
    summary = ProjectEnrichmentService().apply_deep_research(phase2_db, project=proj, deep_output=out)
    phase2_db.commit()

    # Previously verified metadata MUST remain untouched
    assert proj.estimated_cost == "Rs 1,516 crore"
    assert proj.expected_completion_date == "2026-06"
    assert proj.status == ProjectStatus.ONGOING.value
    assert proj.verification_status == VerificationStatus.VERIFIED.value

    # Conflicting claim is preserved explicitly and project flagged
    assert summary.conflicting_claims_count == 1
    assert proj.has_conflicting_claims is True
    claim = phase2_db.query(ProjectEvidenceClaim).filter_by(project_id=proj.id).one()
    assert claim.is_conflicting is True
    assert claim.verification_status == VerificationStatus.UNVERIFIED.value
    assert "Rs 1,516 crore" in (claim.conflict_explanation or "")

    # AI illustration must never be marked as verified photo
    media = phase2_db.query(ProjectMedia).filter_by(project_id=proj.id).one()
    assert media.is_verified is False
    assert "NOT a verified photograph" in (media.attribution_note or "")


def test_official_revision_and_haversine_coordinate_utility(phase2_db):
    """Official revision updates cost while preserving prior value in status history."""
    proj = InfrastructureProject(
        project_name="SIPCOT Oragadam Industrial Corridor Expansion",
        normalized_name="sipcot oragadam industrial corridor expansion",
        category=InfrastructureCategory.INDUSTRIAL_PARKS.value,
        status=ProjectStatus.PROPOSED.value,
        verification_status=VerificationStatus.VERIFIED.value,
        dedup_fingerprint="fp_sipcot_ora",
        estimated_cost="Rs 950 crore",
        primary_location="Oragadam",
    )
    phase2_db.add(proj)
    phase2_db.commit()

    official_revision = DeepResearchExtractionResult(
        updated_metadata=UpdatedProjectMetadata(
            status="ongoing",
            estimated_cost="Rs 1,180 crore",
        ),
        extracted_claims=[
            RawExtractedClaim(
                claim_category="budget",
                claim_text="SIPCOT revised project sanction to Rs 1,180 crore.",
                extracted_value="Rs 1,180 crore",
                source_url="https://sipcot.tn.gov.in/oragadam-expansion-go",
                source_organization="SIPCOT",
            )
        ],
    )
    agent = DeepProjectResearchAgent(
        client=StubDeepOpenAIClient(
            official_revision,
            [CitedSource(url="https://sipcot.tn.gov.in/oragadam-expansion-go")],
        ),
        settings=Settings(openai_api_key="sk-test"),
    )
    out = agent.research_project(
        proj,
        existing_sources=[],
        existing_claims=[],
        monitored_location_names=["Oragadam", "Sriperumbudur"],
    )
    summary = ProjectEnrichmentService().apply_deep_research(phase2_db, project=proj, deep_output=out)
    phase2_db.commit()

    assert proj.estimated_cost == "Rs 1,180 crore"
    assert proj.status == ProjectStatus.ONGOING.value
    assert summary.changed_fields["estimated_cost"] == {"old": "Rs 950 crore", "new": "Rs 1,180 crore"}
    hist = phase2_db.query(ProjectStatusHistory).filter_by(project_id=proj.id).one()
    assert hist.previous_status == ProjectStatus.PROPOSED.value
    assert hist.new_status == ProjectStatus.ONGOING.value
    # Zero fake media created when none discovered
    assert phase2_db.query(ProjectMedia).filter_by(project_id=proj.id).count() == 0

    # Geographic utility + distance check
    km = haversine_km(13.0489, 80.0956, 12.9675, 80.1492)
    assert 9.0 < km < 13.0
    geo = evaluate_project_geography(phase2_db, project=proj)
    assert len(geo.all_12_classifications) == 12
