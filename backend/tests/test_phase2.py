"""Phase 2 verification tests: ORM models, constraints, relationships, and location seeding."""

from datetime import date

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.seed import DEFAULT_LOCATIONS, seed_default_locations
from app.models import (
    AIAnalysis,
    InfrastructureProject,
    InfrastructureSource,
    MonitoredLocation,
    ProjectLocationMapping,
    ProjectStatusHistory,
    ResearchRun,
)
from app.models.enums import ConfidenceLevel, ProjectStatus, VerificationStatus


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_all_seven_tables_created(db_session):
    inspector = inspect(db_session.bind)
    tables = set(inspector.get_table_names())
    expected = {
        "infrastructure_projects",
        "infrastructure_sources",
        "project_location_mapping",
        "research_runs",
        "project_status_history",
        "ai_analysis",
        "monitored_locations",
    }
    assert expected.issubset(tables)


def test_seed_default_locations_is_idempotent(db_session):
    first_count = seed_default_locations(db_session)
    second_count = seed_default_locations(db_session)
    assert first_count == len(DEFAULT_LOCATIONS) == 12
    assert second_count == 0
    names = {loc.name for loc in db_session.query(MonitoredLocation).all()}
    assert {"Poonamallee", "Sriperumbudur", "Oragadam", "OMR", "ECR"}.issubset(names)


def test_project_relationships_and_duplicate_constraints(db_session):
    seed_default_locations(db_session)
    loc = db_session.query(MonitoredLocation).filter_by(name="Sriperumbudur").one()

    run = ResearchRun(trigger_type="manual", target_locations=["Sriperumbudur"], model_used="test")
    db_session.add(run)
    db_session.flush()

    project = InfrastructureProject(
        project_name="Chennai Metro Phase 2 Extension to Sriperumbudur",
        normalized_name="chennai metro phase 2 extension to sriperumbudur",
        category="Metro Rail",
        announcing_authority="CMRL",
        normalized_authority="cmrl",
        announcement_date=date(2025, 3, 1),
        status=ProjectStatus.PROPOSED.value,
        primary_location="Sriperumbudur",
        district="Kanchipuram",
        verification_status=VerificationStatus.VERIFIED.value,
        dedup_fingerprint="fp-unique-001",
        latest_research_run_id=run.id,
    )
    db_session.add(project)
    db_session.flush()

    source = InfrastructureSource(
        project_id=project.id,
        research_run_id=run.id,
        source_title="CMRL Official Release",
        source_url="https://chennaimetrorail.org/sample-release",
        source_domain="chennaimetrorail.org",
        source_type="statutory_body",
        is_official=True,
    )
    mapping = ProjectLocationMapping(
        project_id=project.id,
        location_id=loc.id,
        relevance_type="direct",
    )
    history = ProjectStatusHistory(
        project_id=project.id,
        research_run_id=run.id,
        previous_status=None,
        new_status=ProjectStatus.PROPOSED.value,
        change_summary="Initial discovery",
    )
    analysis = AIAnalysis(
        project_id=project.id,
        research_run_id=run.id,
        executive_summary="Summary",
        infrastructure_details="Details",
        geographic_relevance="Sriperumbudur",
        connectivity_benefits="Transit access",
        real_estate_opportunities="Corridor visibility",
        risks_and_limitations="Awaiting DPR approval",
        recommended_monitoring_action="Track CMRL tenders",
        confidence_level=ConfidenceLevel.MEDIUM.value,
        confidence_score=0.75,
    )
    db_session.add_all([source, mapping, history, analysis])
    db_session.commit()

    db_session.refresh(project)
    assert len(project.sources) == 1
    assert len(project.location_mappings) == 1
    assert len(project.status_history) == 1
    assert len(project.ai_analyses) == 1

    # Duplicate dedup_fingerprint must fail at DB level
    dup_project = InfrastructureProject(
        project_name="Duplicate",
        normalized_name="duplicate",
        category="Metro Rail",
        dedup_fingerprint="fp-unique-001",
    )
    db_session.add(dup_project)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # Duplicate (project_id, source_url) must fail at DB level
    dup_source = InfrastructureSource(
        project_id=project.id,
        source_url="https://chennaimetrorail.org/sample-release",
    )
    db_session.add(dup_source)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()
