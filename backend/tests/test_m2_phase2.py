"""Module 2 – Phase 2 tests: additive DB models, Integer PKs, constraints, and keyword seeding."""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.seed import seed_default_locations
from app.db.seed_keywords import DEFAULT_KEYWORDS, seed_default_keywords
from app.models import (
    KeywordMaster,
    KeywordMetric,
    KeywordResearchRun,
    KeywordTrendAnalysis,
    MonitoredLocation,
    SearchIntelligenceReport,
)
from app.models.search_enums import (
    KeywordCategory,
    KeywordRunStatus,
    SearchSourceType,
    TrendDirection,
)


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fk(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_module2_tables_created_alongside_module1(db_session):
    tables = set(inspect(db_session.bind).get_table_names())
    expected_m1 = {
        "infrastructure_projects",
        "infrastructure_sources",
        "project_location_mapping",
        "research_runs",
        "project_status_history",
        "ai_analysis",
        "monitored_locations",
    }
    expected_m2 = {
        "keyword_master",
        "keyword_metrics",
        "keyword_research_runs",
        "keyword_trend_analysis",
        "search_intelligence_reports",
    }
    assert expected_m1.issubset(tables)
    assert expected_m2.issubset(tables)


def test_seed_default_keywords_is_idempotent_and_links_locations(db_session):
    seed_default_locations(db_session)
    first = seed_default_keywords(db_session)
    second = seed_default_keywords(db_session)

    assert first == len(DEFAULT_KEYWORDS) == 28
    assert second == 0

    all_kw = db_session.query(KeywordMaster).all()
    assert len(all_kw) == 28
    assert all(isinstance(k.id, int) for k in all_kw)
    assert all(k.is_active for k in all_kw)
    assert all(k.location_id is None for k in all_kw)
    assert len({k.category for k in all_kw}) == 11
    assert db_session.query(KeywordMetric).count() == 0


def test_duplicate_keyword_prevented_and_metric_uniqueness_enforced(db_session):
    seed_default_locations(db_session)
    seed_default_keywords(db_session)

    kw = db_session.query(KeywordMaster).filter_by(keyword="plots in Chennai").one()
    loc = db_session.query(MonitoredLocation).filter_by(name="OMR").one()

    # Duplicate normalized keyword must fail
    db_session.add(
        KeywordMaster(
            keyword="Plots in Chennai duplicate",
            normalized_keyword=kw.normalized_keyword,
            category=KeywordCategory.RESIDENTIAL_PLOTS.value,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    run = KeywordResearchRun(
        trigger_type="manual",
        execution_status=KeywordRunStatus.COMPLETED.value,
        source_types=[SearchSourceType.GOOGLE_ADS_API.value],
        total_keywords=1,
        total_locations=1,
        total_metrics_collected=1,
    )
    db_session.add(run)
    db_session.flush()

    metric = KeywordMetric(
        keyword_id=kw.id,
        location_id=loc.id,
        research_run_id=run.id,
        search_period="2026-11",
        average_monthly_searches=2400,
        competition_level="HIGH",
        competition_index=Decimal("78.50"),
        trend_interest=None,
        source_type=SearchSourceType.GOOGLE_ADS_API.value,
        provenance="Google Ads KeywordPlanIdeaService (geo: Chennai)",
    )
    db_session.add(metric)
    db_session.commit()
    db_session.refresh(metric)

    assert isinstance(metric.id, int)
    assert metric.keyword_ref.id == kw.id
    assert metric.location.id == loc.id
    assert metric.competition_index == Decimal("78.50")

    # Duplicate (keyword_id, location_id, search_period, source_type) must fail
    db_session.add(
        KeywordMetric(
            keyword_id=kw.id,
            location_id=loc.id,
            search_period="2026-11",
            source_type=SearchSourceType.GOOGLE_ADS_API.value,
            provenance="Duplicate period test",
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # RESTRICT must prevent deleting a keyword that has historical metrics
    db_session.delete(kw)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_trend_analysis_and_reports_persistence(db_session):
    seed_default_locations(db_session)
    seed_default_keywords(db_session)
    kw = db_session.query(KeywordMaster).filter_by(keyword="land for investment in Chennai").one()
    loc = db_session.query(MonitoredLocation).filter_by(name="Sriperumbudur").one()

    run = KeywordResearchRun(execution_status=KeywordRunStatus.COMPLETED.value)
    db_session.add(run)
    db_session.flush()

    analysis = KeywordTrendAnalysis(
        keyword_id=kw.id,
        location_id=loc.id,
        research_run_id=run.id,
        analysis_period="2026-Q4",
        demand_summary="Observed metrics recorded from imported dataset; no fabricated growth.",
        trend_direction=TrendDirection.RISING.value,
        opportunity_score=Decimal("72.50"),
        confidence_score=Decimal("0.80"),
        analysis_model="gpt-6.2-astra",
    )
    report = SearchIntelligenceReport(
        research_run_id=run.id,
        report_title="Chennai Plotted Demand Report — 2026-12",
        report_period="2026-12",
        executive_summary="Summary grounded strictly in collected metrics.",
        key_findings={"top_corridors": ["Sriperumbudur", "OMR"]},
        recommendations=["Verify land inventory near Sriperumbudur NH48"],
        confidence_score=Decimal("0.80"),
        analysis_model="gpt-6.2-astra",
    )
    db_session.add_all([analysis, report])
    db_session.commit()

    assert isinstance(analysis.id, int)
    assert isinstance(report.id, int)
    assert len(kw.trend_analyses) == 1
