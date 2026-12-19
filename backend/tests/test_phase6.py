"""Phase 6 verification tests: Chennai location intelligence and AI analysis generation."""

from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.seed import seed_default_locations
from app.models.enums import ConfidenceLevel, RelevanceType, VerificationStatus
from app.services.intelligence.ai_analyzer import (
    ANALYSIS_DISCLAIMER,
    GeneratedAnalysisSchema,
    ProjectIntelligenceAnalyzer,
    compute_confidence_indicator,
)
from app.services.intelligence.location_intelligence import analyze_project_locations
from app.services.research.extraction_validator import ValidatedInfrastructureProject
from app.services.research.openai_client import StructuredWebResponse


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    session = TestingSession()
    seed_default_locations(session)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _sample_verified_project() -> ValidatedInfrastructureProject:
    return ValidatedInfrastructureProject(
        project_name="Sriperumbudur - Oragadam Six-Lane Highway Upgrade",
        category="National & State Highway",
        description="Six-lane widening of industrial freight link.",
        announcing_authority="NHAI",
        announcement_date=date(2025, 4, 10),
        expected_completion_date="2028",
        status="ongoing",
        estimated_cost="Rs. 1,450 crore",
        primary_location="Sriperumbudur",
        district="Kanchipuram",
        nearby_growth_corridors=["Oragadam", "Sunguvarchatram"],
        connectivity_benefits="Faster industrial freight movement between NH48 and Oragadam.",
        real_estate_impact="Improves arterial accessibility across industrial catchment.",
        source_title="NHAI Corridor Press Note",
        source_url="https://nhai.gov.in/sriperumbudur-oragadam",
        source_domain="nhai.gov.in",
        source_type="government",
        is_official=True,
        verification_status=VerificationStatus.VERIFIED.value,
    )


def test_location_intelligence_maps_direct_and_nearby_corridors(db_session):
    project = _sample_verified_project()
    matches = analyze_project_locations(db_session, project)
    by_name = {m.location_name: m for m in matches}

    assert "Sriperumbudur" in by_name
    assert by_name["Sriperumbudur"].relevance_type == RelevanceType.DIRECT.value
    assert "Oragadam" in by_name
    assert by_name["Oragadam"].relevance_type == RelevanceType.DIRECT.value
    # Sunguvarchatram or Poonamallee should also be matched as direct/nearby
    assert "Sunguvarchatram" in by_name
    assert "Poonamallee" in by_name
    assert by_name["Poonamallee"].relevance_type == RelevanceType.NEARBY.value


def test_confidence_indicator_reflects_source_and_completeness():
    verified_proj = _sample_verified_project()
    conf = compute_confidence_indicator(verified_proj)
    assert conf.level == ConfidenceLevel.HIGH.value
    assert conf.score >= 0.85

    sparse_unverified = ValidatedInfrastructureProject(
        project_name="Unconfirmed Local Road Proposal",
        category="Road Expansion & Flyover",
        status="proposed",
        source_url="https://unknownsite.example.net/post",
        source_domain="unknownsite.example.net",
        source_type="other",
        is_official=False,
        verification_status=VerificationStatus.UNVERIFIED.value,
    )
    low_conf = compute_confidence_indicator(sparse_unverified)
    assert low_conf.level == ConfidenceLevel.LOW.value
    assert low_conf.score < 0.45


def test_ai_analyzer_distinguishes_facts_assessments_and_disclaimer(db_session):
    project = _sample_verified_project()
    matches = analyze_project_locations(db_session, project)

    class StubClient:
        def run_structured_web_search(self, **kwargs):
            return StructuredWebResponse(
                parsed=GeneratedAnalysisSchema(
                    executive_summary="NHAI is widening the Sriperumbudur-Oragadam link.",
                    infrastructure_details="Six-lane upgrade announced on 2025-04-10.",
                    geographic_relevance="Directly serves Sriperumbudur and Oragadam corridors.",
                    connectivity_benefits="Reduces freight congestion along NH48 feeder road.",
                    real_estate_opportunities="Supports commuter access for industrial workforce housing.",
                    risks_and_limitations="Utility shifting could delay milestone dates.",
                    recommended_monitoring_action="Track NHAI tender milestones quarterly.",
                    verified_facts=["NHAI announced six-lane upgrade with Rs. 1,450 crore budget."],
                    ai_assessments=["Assessment: Enhances commuter linkage to Sunguvarchatram."],
                ),
                model="gpt-test",
            )

    analyzer = ProjectIntelligenceAnalyzer(client=StubClient())
    analysis = analyzer.analyze_project(project, matches)

    assert analysis.confidence_level == ConfidenceLevel.HIGH.value
    assert analysis.disclaimer == ANALYSIS_DISCLAIMER
    assert len(analysis.verified_facts) == 1
    assert len(analysis.ai_assessments) == 1
    assert analysis.model_used == "gpt-test"
