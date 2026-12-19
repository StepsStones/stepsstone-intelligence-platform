"""Master Task Phase 1 tests for additive schema, expanded enums, and preservation."""

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.seed import seed_default_locations
from app.models import (
    AIAnalysis,
    BulkResearchJob,
    BulkResearchJobItem,
    InfrastructureProject,
    InfrastructureSource,
    ProjectEvidenceClaim,
    ProjectLocationMapping,
    ProjectMedia,
    ResearchRun,
)
from app.models.enums import (
    BulkFilterMode,
    BulkJobItemStatus,
    BulkJobStatus,
    GeographicImpactClassification,
    InfrastructureCategory,
    MediaType,
    ProjectStatus,
    RelevanceType,
    RunScope,
    VerificationStatus,
)


@pytest.fixture()
def phase1_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = TestingSession()
    seed_default_locations(session)
    try:
        yield session, engine
    finally:
        session.close()
        engine.dispose()


def test_phase1_enums_and_tables_exist(phase1_db):
    session, engine = phase1_db
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert {
        "infrastructure_projects",
        "infrastructure_sources",
        "monitored_locations",
        "project_location_mapping",
        "research_runs",
        "project_status_history",
        "ai_analysis",
        "bulk_research_jobs",
        "bulk_research_job_items",
        "project_evidence_claims",
        "project_media",
    }.issubset(tables)

    # All 13+ infrastructure categories and 5-tier classifications present
    cat_values = {c.value for c in InfrastructureCategory}
    assert {
        "Metro Rail",
        "National & State Highway",
        "Road Expansion & Flyover",
        "Airport & Aviation",
        "Railway & Suburban Rail",
        "Industrial Parks & SIPCOT",
        "IT Parks & Technology Hubs",
        "Port & Logistics",
        "Government Development Project",
        "Water Supply & Infrastructure",
        "Urban Development",
        "Bridges & Connectivity",
        "Other Infrastructure",
    }.issubset(cat_values)

    assert [g.value for g in GeographicImpactClassification] == [
        "Direct Scope",
        "Indirect Corridor Association",
        "Nearby – Confirmed",
        "Nearby – Unconfirmed",
        "No Established Relationship",
    ]
    assert MediaType.CONSTRUCTION_PHOTO.value == "construction_photo"
    assert RunScope.PROJECT_DEEP_RESEARCH.value == "project_deep_research"
    assert BulkFilterMode.INCOMPLETE_INFO.value == "incomplete_info"
    assert session.query(InfrastructureProject).count() == 0


def test_phase1_additive_defaults_claims_media_and_bulk_job_persistence(phase1_db):
    session, _ = phase1_db
    now = datetime.now(timezone.utc)

    proj = InfrastructureProject(
        project_name="Chembarambakkam Water Pipeline Augmentation",
        normalized_name="chembarambakkam water pipeline augmentation",
        category=InfrastructureCategory.WATER_INFRASTRUCTURE.value,
        status=ProjectStatus.ONGOING.value,
        verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
        dedup_fingerprint="phase1_water_test_fp",
        primary_location="Poonamallee",
    )
    session.add(proj)
    session.flush()

    assert proj.deep_research_count == 0
    assert proj.has_conflicting_claims is False

    job = BulkResearchJob(
        filter_mode=BulkFilterMode.INCOMPLETE_INFO.value,
        status=BulkJobStatus.RUNNING.value,
        concurrency_limit=2,
        total_projects=1,
        heartbeat_at=now,
    )
    session.add(job)
    session.flush()

    item = BulkResearchJobItem(
        bulk_job_id=job.id,
        project_id=proj.id,
        status=BulkJobItemStatus.RUNNING.value,
        attempt_count=1,
    )
    session.add(item)
    session.flush()

    run = ResearchRun(
        run_scope=RunScope.PROJECT_DEEP_RESEARCH.value,
        target_project_id=proj.id,
        bulk_job_id=job.id,
        bulk_filter=BulkFilterMode.INCOMPLETE_INFO.value,
        new_facts_found=2,
        facts_updated=1,
        conflicting_claims_count=1,
        input_tokens=1500,
        output_tokens=600,
        total_tokens=2100,
        estimated_cost_usd=Decimal("0.012500"),
        retry_log=[{"attempt": 1, "reason": "ok"}],
    )
    session.add(run)
    session.flush()
    item.research_run_id = run.id

    src = InfrastructureSource(
        project_id=proj.id,
        research_run_id=run.id,
        source_url="https://cmwssb.tn.gov.in/water-update",
        source_organization="CMWSSB",
        verification_status=VerificationStatus.VERIFIED.value,
        supporting_evidence="Pipeline tender awarded for West Chennai feeder.",
        confidence_assessment="high",
        is_official=True,
    )
    session.add(src)
    session.flush()

    claim = ProjectEvidenceClaim(
        project_id=proj.id,
        research_run_id=run.id,
        source_id=src.id,
        claim_category="budget",
        claim_text="Estimated cost revised to Rs 420 crore.",
        extracted_value="Rs 420 crore",
        source_organization="CMWSSB",
        source_url=src.source_url,
        publication_date=date(2026, 11, 15),
        verification_status=VerificationStatus.VERIFIED.value,
        is_conflicting=True,
        conflict_group="estimated_cost",
        conflict_explanation="Earlier press note stated Rs 380 crore.",
    )
    media = ProjectMedia(
        project_id=proj.id,
        research_run_id=run.id,
        media_url="https://cmwssb.tn.gov.in/maps/feeder-alignment.png",
        source_page_url=src.source_url,
        source_organization="CMWSSB",
        title="Official Alignment Map",
        media_type=MediaType.ROUTE_MAP.value,
        verification_status=VerificationStatus.VERIFIED.value,
        is_verified=True,
    )
    mapping = ProjectLocationMapping(
        project_id=proj.id,
        location_id=1,
        relevance_type=RelevanceType.DIRECT.value,
        impact_classification=GeographicImpactClassification.DIRECT_SCOPE.value,
        evidence_basis="Official feeder corridor crosses Poonamallee node.",
        coordinates_verified=True,
    )
    analysis = AIAnalysis(
        project_id=proj.id,
        research_run_id=run.id,
        version_number=1,
        report_title="Water Supply Intelligence v1",
        executive_summary="Summary",
        infrastructure_details="Details",
        geographic_relevance="Poonamallee direct scope.",
        connectivity_benefits="Utilities infrastructure",
        real_estate_opportunities="Supports municipal water reliability.",
        risks_and_limitations="Pending civil commissioning.",
        recommended_monitoring_action="Track CMWSSB tenders.",
        sections_json=[{"key": "executive_summary", "title": "Executive Summary", "content": "Summary"}],
        missing_information_gaps=["Exact commissioning month unconfirmed"],
        input_tokens=1500,
        output_tokens=600,
        total_tokens=2100,
        estimated_cost_usd=Decimal("0.012500"),
    )
    session.add_all([claim, media, mapping, analysis])
    session.commit()

    # Verify unique constraint prevents duplicate job items & media URLs
    session.add(BulkResearchJobItem(bulk_job_id=job.id, project_id=proj.id))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()

    session.add(
        ProjectMedia(
            project_id=proj.id,
            media_url="https://cmwssb.tn.gov.in/maps/feeder-alignment.png",
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()
