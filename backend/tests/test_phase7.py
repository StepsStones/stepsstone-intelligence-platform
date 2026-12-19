"""Phase 7 verification tests: duplicate detection, status history updates, and full pipeline."""

from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.seed import seed_default_locations
from app.models import (
    AIAnalysis,
    InfrastructureProject,
    InfrastructureSource,
    ProjectStatusHistory,
    ResearchRun,
)
from app.models.enums import ProjectStatus, ResearchRunStatus, VerificationStatus
from app.services.intelligence.ai_analyzer import (
    GeneratedAnalysisSchema,
    ProjectIntelligenceAnalyzer,
)
from app.services.intelligence.deduplication import ProjectPersistenceService
from app.services.research.extraction_validator import ValidatedInfrastructureProject
from app.services.research.openai_client import StructuredWebResponse
from app.services.research.orchestrator import execute_research_pipeline
from app.services.research.web_research_agent import RawDiscoveredProject, WebResearchBatchResult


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


def _stub_client_factory(project_batches: list[list[RawDiscoveredProject]]):
    class StubOpenAIClient:
        def __init__(self):
            self.batch_idx = 0

        def run_structured_web_search(self, **kwargs):
            schema = kwargs["response_schema"]
            if schema is WebResearchBatchResult:
                items = (
                    project_batches[self.batch_idx]
                    if self.batch_idx < len(project_batches)
                    else []
                )
                self.batch_idx += 1
                return StructuredWebResponse(
                    parsed=WebResearchBatchResult(projects=items),
                    citations=[],
                    model="gpt-test",
                )
            return StructuredWebResponse(
                parsed=GeneratedAnalysisSchema(
                    executive_summary="Verified summary",
                    infrastructure_details="Verified details",
                    geographic_relevance="Chennai corridor",
                    connectivity_benefits="Improved transit",
                    real_estate_opportunities="Corridor visibility",
                    risks_and_limitations="Execution timeline subject to approvals",
                    recommended_monitoring_action="Track official portal",
                    verified_facts=["Verified fact 1"],
                    ai_assessments=["Assessment 1"],
                ),
                model="gpt-test",
            )

    return StubOpenAIClient()


def test_duplicate_detection_updates_status_and_preserves_history(db_session):
    stub_client = _stub_client_factory([])
    service = ProjectPersistenceService(analyzer=ProjectIntelligenceAnalyzer(client=stub_client))

    first = ValidatedInfrastructureProject(
        project_name="Chennai Metro Phase 2 Corridor 4 (Poonamallee - Light House)",
        category="Metro Rail",
        description="Elevated metro rail corridor.",
        announcing_authority="CMRL",
        announcement_date=date(2024, 1, 15),
        status=ProjectStatus.PROPOSED.value,
        primary_location="Poonamallee",
        district="Tiruvallur",
        source_title="The Hindu Report",
        source_url="https://www.thehindu.com/news/cities/chennai/corridor-4",
        source_domain="thehindu.com",
        source_type="news",
        is_official=False,
        verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
    )

    out1 = service.upsert_project(db_session, first)
    db_session.commit()
    assert out1.action == "created"
    assert db_session.query(InfrastructureProject).count() == 1

    # Exact duplicate second time -> skipped_duplicate
    out2 = service.upsert_project(db_session, first)
    db_session.commit()
    assert out2.action == "skipped_duplicate"
    assert db_session.query(InfrastructureProject).count() == 1

    # Status update + official CMRL source -> updated, history recorded, verified upgraded, AI analysis created
    updated = ValidatedInfrastructureProject(
        project_name="Chennai Metro Phase II Corridor 4 (Poonamallee - Light House)",
        category="Metro Rail",
        description="Elevated metro rail corridor.",
        announcing_authority="CMRL",
        announcement_date=date(2024, 1, 15),
        expected_completion_date="2027",
        status=ProjectStatus.ONGOING.value,
        estimated_cost="Rs. 12,000 crore",
        primary_location="Poonamallee",
        district="Tiruvallur",
        source_title="CMRL Official Status",
        source_url="https://chennaimetrorail.org/corridor-4-update",
        source_domain="chennaimetrorail.org",
        source_type="statutory_body",
        is_official=True,
        verification_status=VerificationStatus.VERIFIED.value,
    )
    out3 = service.upsert_project(db_session, updated)
    db_session.commit()

    assert out3.action == "updated"
    assert db_session.query(InfrastructureProject).count() == 1
    assert db_session.query(InfrastructureSource).count() == 2
    assert db_session.query(AIAnalysis).count() == 1

    history = (
        db_session.query(ProjectStatusHistory)
        .filter_by(project_id=out3.project.id)
        .order_by(ProjectStatusHistory.id.asc())
        .all()
    )
    assert len(history) == 2
    assert history[1].previous_status == ProjectStatus.PROPOSED.value
    assert history[1].new_status == ProjectStatus.ONGOING.value
    assert history[1].new_verification_status == VerificationStatus.VERIFIED.value


def test_full_research_pipeline_deduplicates_across_batches(db_session):
    same_project = RawDiscoveredProject(
        project_name="Tambaram - Chengalpattu Elevated Corridor",
        category="National & State Highway",
        description="Proposed elevated corridor along GST Road.",
        announcing_authority="NHAI",
        announcement_date="2025-02-01",
        status="awaiting_approval",
        relevant_location="Tambaram",
        district="Chengalpattu",
        source_title="NHAI Update",
        source_url="https://nhai.gov.in/tambaram-chengalpattu",
        is_verified_source=True,
    )

    # Returned in both batches -> second occurrence must be counted as duplicate_skipped
    stub_client = _stub_client_factory([[same_project], [same_project]])
    run = ResearchRun(
        trigger_type="manual",
        status=ResearchRunStatus.RUNNING.value,
        target_locations=["Tambaram", "Guduvanchery", "Maraimalai Nagar", "Chengalpattu", "OMR"],
        model_used="gpt-test",
    )
    db_session.add(run)
    db_session.commit()

    completed = execute_research_pipeline(db_session, run, openai_client=stub_client)
    assert completed.status == ResearchRunStatus.COMPLETED.value
    assert completed.projects_discovered == 2
    assert completed.projects_created == 1
    assert completed.duplicates_skipped == 1
    assert db_session.query(InfrastructureProject).count() == 1
    assert db_session.query(AIAnalysis).count() == 1
