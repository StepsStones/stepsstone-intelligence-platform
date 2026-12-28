"""Phase D mocked regression tests: 1,200+ record trends, batch workflow, auth & geo separation."""

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.base import Base
from app.db.seed import seed_default_locations
from app.main import app
from app.models.search_enums import KeywordRunStatus, SearchSourceType
from app.models.search_intelligence import KeywordMaster, KeywordMetric, KeywordResearchRun
from app.services.search_intelligence.adapters.base import (
    AdapterError,
    BaseKeywordPlannerAdapter,
    GoogleAdsKeywordMetricResult,
    GoogleAdsKeywordRequest,
    MonthlySearchVolume,
)
from app.services.search_intelligence.analytics_service import (
    build_executive_overview,
    build_filtered_monthly_trends,
)
from app.services.search_intelligence.batch_collection_service import (
    run_confirmed_batch_collection,
)


@pytest.fixture()
def db_session():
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


class MockBatchAdsAdapter(BaseKeywordPlannerAdapter):
    def __init__(self, *, fail_second_batch: bool = False):
        self.calls = 0
        self.fail_second_batch = fail_second_batch

    def generate_keyword_ideas(self, request: GoogleAdsKeywordRequest):
        return []

    def get_historical_metrics(self, request: GoogleAdsKeywordRequest):
        self.calls += 1
        if self.fail_second_batch and self.calls == 2:
            raise AdapterError(
                "Simulated quota limit",
                provider="google_ads_api",
                code="quota_exceeded",
                status_code=429,
            )
        results = []
        # Intentionally omit last keyword to test unavailable_keywords tracking
        for kw in request.keywords[:-1]:
            results.append(
                GoogleAdsKeywordMetricResult(
                    keyword=kw,
                    average_monthly_searches=120,
                    competition_level="MEDIUM",
                    competition_index=Decimal("45"),
                    monthly_volumes=[
                        MonthlySearchVolume(
                            year=2026, month=11, search_period="2026-11", monthly_searches=120
                        )
                    ],
                    provenance="Mock Google Ads v26",
                )
            )
        return results


def test_server_side_trends_handles_over_1000_records(db_session):
    now = datetime.now(timezone.utc)
    # Create 100 keywords x 12 months = 1,200 historical metric rows
    kws = []
    for i in range(100):
        kw = KeywordMaster(
            keyword=f"plots test keyword {i}",
            normalized_keyword=f"plots test keyword {i}",
            category="Residential Plots",
            keyword_type="city_wide",
            is_active=True,
        )
        db_session.add(kw)
        kws.append(kw)
    db_session.flush()

    metrics = []
    for kw in kws:
        for m in range(1, 13):
            metrics.append(
                KeywordMetric(
                    keyword_id=kw.id,
                    location_id=None,
                    search_period=f"2026-{m:02d}",
                    average_monthly_searches=100 + m * 10,
                    source_type=SearchSourceType.GOOGLE_ADS_API.value,
                    provenance="mock",
                    collected_at=now,
                )
            )
    db_session.add_all(metrics)
    db_session.commit()

    assert db_session.query(KeywordMetric).count() == 1200

    res = build_filtered_monthly_trends(db_session, category="Residential Plots")
    assert len(res["series"]) == 12
    assert res["series"][0]["keyword_count"] == 100
    assert res["series"][0]["avg_monthly_searches"] == 110.0
    assert res["series"][11]["avg_monthly_searches"] == 220.0
    assert res["series"][0]["mom_growth_pct"] is None
    assert res["series"][1]["mom_growth_pct"] == pytest.approx(9.09, abs=0.01)


def test_batch_collection_confirmation_partial_failure_cancel_and_lock(db_session):
    # Seed 5 keywords across city-wide scope
    for i in range(5):
        db_session.add(
            KeywordMaster(
                keyword=f"batch kw {i}",
                normalized_keyword=f"batch kw {i}",
                category="Residential Plots",
                keyword_type="city_wide",
                is_active=True,
            )
        )
    db_session.commit()

    # 1. Must require explicit confirmation
    with pytest.raises(ValueError, match="Explicit confirmation"):
        run_confirmed_batch_collection(db_session, confirmed=False, adapter=MockBatchAdsAdapter())

    # 2. Partial failure preserves succeeded batch & records unavailable keywords
    report = run_confirmed_batch_collection(
        db_session,
        confirmed=True,
        batch_size=3,
        adapter=MockBatchAdsAdapter(fail_second_batch=True),
    )
    assert report.status == KeywordRunStatus.COMPLETED_WITH_ERRORS.value
    assert report.total_batches == 2
    assert report.succeeded_keywords == 2  # batch 1 had 3 kw, mock omitted 1
    assert report.unavailable_keywords == 1
    assert report.failed_keywords == 2  # batch 2 failed
    assert report.metrics_saved == 2
    assert db_session.get(KeywordResearchRun, report.research_run_id) is not None

    # 3. Cancellation between batches stops cleanly
    cancel_state = {"calls": 0}

    def should_cancel():
        cancel_state["calls"] += 1
        return cancel_state["calls"] >= 1

    cancelled_report = run_confirmed_batch_collection(
        db_session,
        confirmed=True,
        only_uncollected=True,
        batch_size=2,
        adapter=MockBatchAdsAdapter(),
        should_cancel=should_cancel,
    )
    assert cancelled_report.cancelled is True
    assert cancelled_report.completed_batches == 0

    # 4. Concurrent run lock blocks duplicate execution
    db_session.add(KeywordResearchRun(execution_status=KeywordRunStatus.RUNNING.value))
    db_session.commit()
    with pytest.raises(RuntimeError, match="Duplicate execution blocked"):
        run_confirmed_batch_collection(db_session, confirmed=True, adapter=MockBatchAdsAdapter())


def test_batch_collection_endpoint_requires_auth():
    client = TestClient(app)
    resp = client.post("/api/v1/search-intelligence/collection/batch-start?confirmed=true")
    assert resp.status_code in (401, 503)


def test_overview_separates_generic_and_competitor_demand(db_session):
    from app.models.infrastructure import MonitoredLocation

    omr = db_session.query(MonitoredLocation).filter_by(name="OMR").one()
    gen_kw = KeywordMaster(
        keyword="plots in omr",
        normalized_keyword="plots in omr",
        category="Residential Plots",
        location_id=omr.id,
        keyword_type="corridor_specific",
        is_active=True,
    )
    comp_kw = KeywordMaster(
        keyword="gsquare omr",
        normalized_keyword="gsquare omr",
        category="Competitor Branded",
        location_id=omr.id,
        keyword_type="competitor_branded",
        competitor_brand="G Square",
        is_active=True,
    )
    db_session.add_all([gen_kw, comp_kw])
    db_session.flush()

    now = datetime.now(timezone.utc)
    db_session.add_all(
        [
            KeywordMetric(
                keyword_id=gen_kw.id,
                location_id=omr.id,
                search_period="2026-11",
                average_monthly_searches=40,
                source_type=SearchSourceType.GOOGLE_ADS_API.value,
                provenance="mock",
                collected_at=now,
            ),
            KeywordMetric(
                keyword_id=comp_kw.id,
                location_id=omr.id,
                search_period="2026-11",
                average_monthly_searches=100,
                source_type=SearchSourceType.GOOGLE_ADS_API.value,
                provenance="mock",
                collected_at=now,
            ),
        ]
    )
    db_session.commit()

    ov = build_executive_overview(db_session, settings=Settings())
    omr_row = next(c for c in ov["corridors"] if c["location_name"] == "OMR")
    assert omr_row["generic_mean_monthly_searches"] == 40.0
    assert omr_row["competitor_mean_monthly_searches"] == 100.0
    assert omr_row["mean_monthly_searches"] == 70.0
    assert omr_row["is_ranked"] is True
