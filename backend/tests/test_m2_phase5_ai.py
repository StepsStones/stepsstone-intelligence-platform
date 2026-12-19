"""Module 2 – Phase 5 mocked tests for GPT-6.2 Astra AI analysis and opportunity scoring."""

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.base import Base
from app.db.seed import seed_default_locations
from app.db.seed_keywords import seed_default_keywords
from app.models.infrastructure import MonitoredLocation
from app.models.search_enums import SearchSourceType, TrendDirection
from app.models.search_intelligence import (
    KeywordMaster,
    KeywordMetric,
    KeywordTrendAnalysis,
    SearchIntelligenceReport,
)
from app.services.research.openai_client import OpenAIResearchError, StructuredWebResponse
from app.services.search_intelligence.opportunity_scoring import (
    WEIGHT_COMPETITION,
    WEIGHT_COVERAGE,
    WEIGHT_DEMAND,
    WEIGHT_MOMENTUM,
    compute_opportunity_score,
)
from app.services.search_intelligence.search_ai_analyzer import (
    AstraKeywordInsight,
    AstraLocationSummary,
    AstraSearchIntelligenceOutput,
    SearchAnalysisError,
    SearchIntelligenceAIAnalyzer,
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


def _fake_astra_output(status: str = "completed") -> AstraSearchIntelligenceOutput:
    return AstraSearchIntelligenceOutput(
        status=status,
        executive_summary="Observed metrics show rising plot search interest in OMR and Sriperumbudur.",
        high_demand_keywords=["plots in Chennai", "land for sale in Chennai"],
        high_interest_locations=["OMR", "Sriperumbudur"],
        growing_search_categories=["Residential Plots"],
        location_comparison=[
            AstraLocationSummary(
                location_name="OMR",
                observed_summary="Google Ads 2400 -> 3100; Trends 70 -> 88.",
                ai_interpretation="Growing exploratory interest; verify parcel supply.",
                has_sufficient_data=True,
            ),
            AstraLocationSummary(
                location_name="Chengalpattu",
                observed_summary="0 collected metrics.",
                ai_interpretation="Insufficient data for corridor evaluation.",
                has_sufficient_data=False,
            ),
        ],
        keyword_interpretations=[
            AstraKeywordInsight(
                keyword="plots in Chennai",
                location_name="OMR",
                demand_summary="Rising Google Ads monthly volume alongside rising Trends index.",
            )
        ],
        category_findings=["Residential Plots currently carry the strongest observed volume."],
        emerging_opportunities=["Investigate Sriperumbudur residential layout demand."],
        recommended_next_steps=["Collect missing metrics for remaining 10 corridors."],
        risks_and_limitations=["Search interest does not guarantee plot sales transactions."],
        data_coverage_note="2 of 12 monitored corridors have multi-period observations.",
        supporting_data_references=["keyword_metrics: google_ads_api, google_trends_unofficial"],
    )


class StubOpenAIClient:
    def __init__(self, *, response_obj=None, raise_err: Exception | None = None):
        self.response_obj = response_obj
        self.raise_err = raise_err
        self.calls: list[dict] = []

    def run_structured_web_search(self, **kwargs):
        self.calls.append(kwargs)
        if self.raise_err:
            raise self.raise_err
        return self.response_obj


def test_opportunity_score_weights_and_insufficient_data_guard():
    assert WEIGHT_DEMAND + WEIGHT_MOMENTUM + WEIGHT_COMPETITION + WEIGHT_COVERAGE == Decimal("1.00")

    # Single period -> insufficient -> None
    single = compute_opportunity_score(
        mean_monthly_searches=Decimal("4000"),
        mean_trend_interest=None,
        trend_direction=TrendDirection.INSUFFICIENT_DATA.value,
        competition_index=Decimal("30"),
        competition_level="LOW",
        distinct_period_count=1,
        confidence_score=Decimal("0.60"),
    )
    assert single.is_sufficient_data is False
    assert single.opportunity_score is None

    # Missing Ads volume & missing Trends -> None
    no_metrics = compute_opportunity_score(
        mean_monthly_searches=None,
        mean_trend_interest=None,
        trend_direction=TrendDirection.STABLE.value,
        competition_index=Decimal("50"),
        competition_level="MEDIUM",
        distinct_period_count=3,
        confidence_score=Decimal("0.50"),
    )
    assert no_metrics.is_sufficient_data is False
    assert no_metrics.opportunity_score is None

    # Rising Google Ads vs Trends-only fallback
    ads_rising = compute_opportunity_score(
        mean_monthly_searches=Decimal("3000"),
        mean_trend_interest=None,
        trend_direction=TrendDirection.RISING.value,
        competition_index=Decimal("40"),
        competition_level="MEDIUM",
        distinct_period_count=4,
        confidence_score=Decimal("0.82"),
    )
    trends_only = compute_opportunity_score(
        mean_monthly_searches=None,
        mean_trend_interest=Decimal("80"),
        trend_direction=TrendDirection.RISING.value,
        competition_index=None,
        competition_level=None,
        distinct_period_count=4,
        confidence_score=Decimal("0.52"),
    )
    assert ads_rising.is_sufficient_data is True and ads_rising.opportunity_score is not None
    assert trends_only.is_sufficient_data is True and trends_only.opportunity_score is not None
    assert ads_rising.opportunity_score > trends_only.opportunity_score
    assert "no absolute volume" in trends_only.explanation


def test_empty_metrics_returns_insufficient_data_without_calling_openai(db_session):
    stub = StubOpenAIClient()
    analyzer = SearchIntelligenceAIAnalyzer(
        settings=Settings(openai_api_key="sk-test", openai_model="gpt-6.2-astra"),
        openai_client=stub,
    )
    result = analyzer.analyze_and_persist(db_session, analysis_period="2026-11")
    assert result.status == "insufficient_data"
    assert len(stub.calls) == 0  # Never calls paid OpenAI API on empty DB
    assert result.report.confidence_score == Decimal("0.00")
    assert result.report.analysis_model == "deterministic-insufficient-data"
    assert result.keyword_analyses_saved == 0


def test_successful_mixed_source_astra_analysis_and_retry_dedup(db_session):
    now = datetime.now(timezone.utc)
    kw_omr = db_session.query(KeywordMaster).filter_by(keyword="plots in Chennai").one()
    kw_sri = db_session.query(KeywordMaster).filter_by(keyword="land for sale in Chennai").one()
    kw_dtcp = db_session.query(KeywordMaster).filter_by(keyword="DTCP approved plots in Chennai").one()
    loc_omr = db_session.query(MonitoredLocation).filter_by(name="OMR").one()
    loc_sri = db_session.query(MonitoredLocation).filter_by(name="Sriperumbudur").one()

    # Mixed sources: Google Ads (2 periods) + Google Trends (2 periods) for OMR;
    # single period for Sriperumbudur (insufficient); missing volume/trends for DTCP
    db_session.add_all(
        [
            KeywordMetric(
                keyword_id=kw_omr.id,
                location_id=loc_omr.id,
                search_period="2026-10",
                average_monthly_searches=2400,
                competition_level="MEDIUM",
                competition_index=Decimal("55.00"),
                trend_interest=None,
                source_type=SearchSourceType.GOOGLE_ADS_API.value,
                provenance="Google Ads v26",
                collected_at=now,
            ),
            KeywordMetric(
                keyword_id=kw_omr.id,
                location_id=loc_omr.id,
                search_period="2026-11",
                average_monthly_searches=3100,
                competition_level="MEDIUM",
                competition_index=Decimal("58.00"),
                trend_interest=None,
                source_type=SearchSourceType.GOOGLE_ADS_API.value,
                provenance="Google Ads v26",
                collected_at=now,
            ),
            KeywordMetric(
                keyword_id=kw_omr.id,
                location_id=loc_omr.id,
                search_period="2026-10",
                average_monthly_searches=None,
                trend_interest=Decimal("70.00"),
                source_type=SearchSourceType.GOOGLE_TRENDS_UNOFFICIAL.value,
                provenance="Unofficial Trends",
                collected_at=now,
            ),
            KeywordMetric(
                keyword_id=kw_omr.id,
                location_id=loc_omr.id,
                search_period="2026-11",
                average_monthly_searches=None,
                trend_interest=Decimal("88.00"),
                source_type=SearchSourceType.GOOGLE_TRENDS_UNOFFICIAL.value,
                provenance="Unofficial Trends",
                collected_at=now,
            ),
            KeywordMetric(
                keyword_id=kw_sri.id,
                location_id=loc_sri.id,
                search_period="2026-11",
                average_monthly_searches=1800,
                competition_level="LOW",
                competition_index=Decimal("32.00"),
                source_type=SearchSourceType.GOOGLE_ADS_API.value,
                provenance="Google Ads v26 (Sriperumbudur single period)",
                collected_at=now,
            ),
            KeywordMetric(
                keyword_id=kw_dtcp.id,
                location_id=loc_omr.id,
                search_period="2026-11",
                average_monthly_searches=None,
                competition_level="HIGH",
                trend_interest=None,
                source_type=SearchSourceType.GOOGLE_ADS_API.value,
                provenance="Google Ads v26 (no volume)",
                collected_at=now,
            ),
        ]
    )
    db_session.commit()

    stub = StubOpenAIClient(
        response_obj=StructuredWebResponse(
            parsed=_fake_astra_output(),
            model="gpt-6.2-astra",
            input_tokens=1450,
            output_tokens=620,
            total_tokens=2070,
        )
    )
    analyzer = SearchIntelligenceAIAnalyzer(
        settings=Settings(openai_api_key="sk-test", openai_model="gpt-6.2-astra"),
        openai_client=stub,
    )

    res1 = analyzer.analyze_and_persist(db_session, analysis_period="2026-10..2026-11")
    assert res1.status == "completed"
    assert res1.keyword_analyses_saved == 3
    assert res1.keyword_analyses_updated == 0
    assert stub.calls[0]["enable_web_search"] is False
    assert res1.token_usage is not None and res1.token_usage.total_tokens == 2070
    assert res1.report.key_findings["token_usage"]["total_tokens"] == 2070

    # OMR has rising trend & valid opportunity score; Sriperumbudur (1 period) & DTCP (no vol) have None
    omr_row = (
        db_session.query(KeywordTrendAnalysis)
        .filter_by(keyword_id=kw_omr.id, location_id=loc_omr.id)
        .one()
    )
    sri_row = (
        db_session.query(KeywordTrendAnalysis)
        .filter_by(keyword_id=kw_sri.id, location_id=loc_sri.id)
        .one()
    )
    dtcp_row = (
        db_session.query(KeywordTrendAnalysis)
        .filter_by(keyword_id=kw_dtcp.id, location_id=loc_omr.id)
        .one()
    )
    assert omr_row.trend_direction == TrendDirection.RISING.value
    assert omr_row.opportunity_score is not None
    assert sri_row.trend_direction == TrendDirection.INSUFFICIENT_DATA.value
    assert sri_row.opportunity_score is None
    assert dtcp_row.opportunity_score is None

    # Retry for same period updates in place without duplicating rows
    res2 = analyzer.analyze_and_persist(db_session, analysis_period="2026-10..2026-11")
    assert res2.keyword_analyses_saved == 0
    assert res2.keyword_analyses_updated == 3
    assert db_session.query(KeywordTrendAnalysis).count() == 3
    assert db_session.query(SearchIntelligenceReport).count() == 1


def test_invalid_model_output_and_openai_error_handling(db_session):
    now = datetime.now(timezone.utc)
    kw_omr = db_session.query(KeywordMaster).filter_by(keyword="plots in Chennai").one()
    loc_omr = db_session.query(MonitoredLocation).filter_by(name="OMR").one()
    db_session.add(
        KeywordMetric(
            keyword_id=kw_omr.id,
            location_id=loc_omr.id,
            search_period="2026-11",
            average_monthly_searches=2000,
            source_type=SearchSourceType.GOOGLE_ADS_API.value,
            provenance="Google Ads v26",
            collected_at=now,
        )
    )
    db_session.commit()

    # Invalid unparsed payload
    bad_stub = StubOpenAIClient(response_obj=StructuredWebResponse(parsed={"wrong": "shape"}))
    bad_analyzer = SearchIntelligenceAIAnalyzer(
        settings=Settings(openai_api_key="sk-test"), openai_client=bad_stub
    )
    with pytest.raises(SearchAnalysisError) as exc_bad:
        bad_analyzer.analyze_and_persist(db_session)
    assert exc_bad.value.status_code == 502
    assert db_session.query(SearchIntelligenceReport).count() == 0

    # Upstream OpenAIResearchError propagation
    err_stub = StubOpenAIClient(raise_err=OpenAIResearchError("Rate limit", status_code=429))
    err_analyzer = SearchIntelligenceAIAnalyzer(
        settings=Settings(openai_api_key="sk-test"), openai_client=err_stub
    )
    with pytest.raises(SearchAnalysisError) as exc_rl:
        err_analyzer.analyze_and_persist(db_session)
    assert exc_rl.value.status_code == 429
