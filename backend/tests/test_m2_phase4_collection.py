"""Module 2 – Phase 4 mocked tests for Google Ads/Trends collection and research orchestration."""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.base import Base
from app.db.seed import seed_default_locations
from app.db.seed_keywords import seed_default_keywords
from app.models.search_enums import KeywordRunStatus, SearchSourceType
from app.models.search_intelligence import KeywordMaster, KeywordMetric, KeywordResearchRun
from app.services.search_intelligence.adapters.base import (
    AdapterError,
    BaseKeywordPlannerAdapter,
    BaseTrendsAdapter,
    GoogleAdsKeywordMetricResult,
    GoogleAdsKeywordRequest,
    GoogleTrendsKeywordResult,
    GoogleTrendsRequest,
    MonthlySearchVolume,
    TrendsDataPoint,
)
from app.services.search_intelligence.collection_service import KeywordMetricCollectionService
from app.services.search_intelligence.research_orchestrator import (
    ConcurrentKeywordRunError,
    KeywordResearchOrchestrator,
)


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = TestingSession()
    seed_default_locations(session)
    seed_default_keywords(session)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


class StubAdsAdapter(BaseKeywordPlannerAdapter):
    def __init__(self, *, fail: bool = False):
        self.fail = fail
        self.calls = 0

    def generate_keyword_ideas(self, request: GoogleAdsKeywordRequest):
        return []

    def get_historical_metrics(self, request: GoogleAdsKeywordRequest):
        self.calls += 1
        if self.fail:
            raise AdapterError(
                "Simulated Google Ads quota failure",
                provider="google_ads_api",
                code="quota_exceeded",
                status_code=429,
            )
        results = []
        for kw in request.keywords:
            if kw == "plots in Chennai":
                results.append(
                    GoogleAdsKeywordMetricResult(
                        keyword=kw,
                        average_monthly_searches=2900,
                        competition_level="HIGH",
                        competition_index=Decimal("82.00"),
                        monthly_volumes=[
                            MonthlySearchVolume(
                                year=2026, month=10, search_period="2026-10", monthly_searches=2400
                            ),
                            MonthlySearchVolume(
                                year=2026, month=11, search_period="2026-11", monthly_searches=2900
                            ),
                        ],
                        provenance="Mock Google Ads v26",
                    )
                )
            elif kw == "DTCP approved plots in Chennai":
                results.append(
                    GoogleAdsKeywordMetricResult(
                        keyword=kw,
                        average_monthly_searches=None,
                        competition_level=None,
                        competition_index=None,
                        monthly_volumes=[],
                        provenance="Mock Google Ads v26 (missing volume)",
                    )
                )
        return results


class StubTrendsAdapter(BaseTrendsAdapter):
    def __init__(self, *, fail: bool = False):
        self.fail = fail

    def fetch_interest_over_time(self, request: GoogleTrendsRequest):
        if self.fail:
            raise AdapterError(
                "Simulated Trends 429 rate limit",
                provider="google_trends",
                code="rate_limited",
                status_code=429,
            )
        results = []
        for kw in request.keywords:
            if kw == "plots in Chennai":
                results.append(
                    GoogleTrendsKeywordResult(
                        keyword=kw,
                        geo=request.geo,
                        timeframe=request.timeframe,
                        latest_relative_interest=Decimal("85.00"),
                        average_relative_interest=Decimal("78.00"),
                        series=[
                            TrendsDataPoint(
                                search_period="2026-10-01", relative_interest=Decimal("71.00")
                            ),
                            TrendsDataPoint(
                                search_period="2026-11-01", relative_interest=Decimal("85.00")
                            ),
                        ],
                        source_type=SearchSourceType.GOOGLE_TRENDS_UNOFFICIAL.value,
                        provenance="Mock Trends (0-100 relative index)",
                        is_official_api=False,
                    )
                )
        return results


def test_collection_with_ads_and_disabled_trends_preserves_nulls_and_dedups(db_session):
    settings = Settings(google_trends_provider="disabled")
    collection = KeywordMetricCollectionService(
        settings=settings,
        google_ads_adapter=StubAdsAdapter(),
        google_trends_adapter=StubTrendsAdapter(),
    )
    orchestrator = KeywordResearchOrchestrator(settings=settings, collection_service=collection)

    run1 = orchestrator.start_collection_run(
        db_session,
        location_names=["OMR", "Tambaram"],
        idempotency_key="m2-cycle-1",
    )
    assert run1.execution_status == KeywordRunStatus.COMPLETED.value
    assert run1.source_types == ["google_ads_api"]
    # plots in Chennai (2 months * 2 locations = 4) + DTCP approved plots in Chennai (rolling_12m * 2 locations = 2) = 6
    assert run1.total_metrics_collected == 6

    # Verify NULL preservation on DTCP approved plots in Chennai
    dtcp_kw = db_session.query(KeywordMaster).filter_by(keyword="DTCP approved plots in Chennai").one()
    dtcp_metrics = db_session.query(KeywordMetric).filter_by(keyword_id=dtcp_kw.id).all()
    assert len(dtcp_metrics) == 2
    assert all(m.average_monthly_searches is None for m in dtcp_metrics)
    assert all(m.trend_interest is None for m in dtcp_metrics)

    # Idempotency key returns same run without duplicating
    run1_dup = orchestrator.start_collection_run(
        db_session,
        location_names=["OMR", "Tambaram"],
        idempotency_key="m2-cycle-1",
    )
    assert run1_dup.id == run1.id
    assert db_session.query(KeywordMetric).count() == 6

    # Re-run without idempotency key skips duplicate period+source rows safely
    run2 = orchestrator.start_collection_run(db_session, location_names=["OMR", "Tambaram"])
    assert run2.execution_status == KeywordRunStatus.COMPLETED.value
    assert run2.total_metrics_collected == 0
    assert db_session.query(KeywordMetric).count() == 6


def test_collection_with_ads_and_trends_enabled(db_session):
    settings = Settings(google_trends_provider="google_trends_unofficial")
    collection = KeywordMetricCollectionService(
        settings=settings,
        google_ads_adapter=StubAdsAdapter(),
        google_trends_adapter=StubTrendsAdapter(),
    )
    orchestrator = KeywordResearchOrchestrator(settings=settings, collection_service=collection)

    run = orchestrator.start_collection_run(db_session, location_names=["OMR"])
    assert run.execution_status == KeywordRunStatus.COMPLETED.value
    # plots in OMR: 2 Ads monthly rows + 2 Trends series rows + DTCP approved plots (1 Ads row) = 5
    assert run.total_metrics_collected == 5

    trends_rows = (
        db_session.query(KeywordMetric)
        .filter_by(source_type=SearchSourceType.GOOGLE_TRENDS_UNOFFICIAL.value)
        .all()
    )
    assert len(trends_rows) == 2
    assert all(r.average_monthly_searches is None for r in trends_rows)
    assert {r.trend_interest for r in trends_rows} == {Decimal("71.00"), Decimal("85.00")}


def test_partial_and_complete_provider_failures_and_concurrent_lock(db_session):
    # Partial failure: Ads succeeds, Trends fails -> completed_with_errors & Ads metrics kept
    settings = Settings(google_trends_provider="google_trends_unofficial")
    partial_collection = KeywordMetricCollectionService(
        settings=settings,
        google_ads_adapter=StubAdsAdapter(fail=False),
        google_trends_adapter=StubTrendsAdapter(fail=True),
    )
    orch = KeywordResearchOrchestrator(settings=settings, collection_service=partial_collection)
    partial_run = orch.start_collection_run(db_session, location_names=["OMR"])
    assert partial_run.execution_status == KeywordRunStatus.COMPLETED_WITH_ERRORS.value
    assert partial_run.total_metrics_collected == 3  # 2 for plots in OMR + 1 for DTCP
    assert "Simulated Trends 429 rate limit" in (partial_run.error_message or "")

    # Complete failure: Ads fails + Trends disabled -> failed
    disabled_settings = Settings(google_trends_provider="disabled")
    fail_collection = KeywordMetricCollectionService(
        settings=disabled_settings,
        google_ads_adapter=StubAdsAdapter(fail=True),
        google_trends_adapter=StubTrendsAdapter(fail=False),
    )
    fail_orch = KeywordResearchOrchestrator(
        settings=disabled_settings, collection_service=fail_collection
    )
    failed_run = fail_orch.start_collection_run(db_session, location_names=["OMR"])
    assert failed_run.execution_status == KeywordRunStatus.FAILED.value
    assert "Simulated Google Ads quota failure" in (failed_run.error_message or "")

    # Concurrent run lock
    running = KeywordResearchRun(execution_status=KeywordRunStatus.RUNNING.value)
    db_session.add(running)
    db_session.commit()
    with pytest.raises(ConcurrentKeywordRunError):
        orch.start_collection_run(db_session, location_names=["OMR"])
