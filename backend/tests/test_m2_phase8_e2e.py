"""Module 2 – End-to-End Integration & Validation test suite (no real paid API calls)."""

import json
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from openai import APITimeoutError, RateLimitError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.seed import seed_default_locations
from app.db.seed_keywords import seed_default_keywords
from app.db.session import get_db
from app.main import create_app
from app.models.enums import ProjectStatus, VerificationStatus
from app.models.infrastructure import InfrastructureProject, MonitoredLocation
from app.models.search_enums import SearchSourceType, TrendDirection
from app.models.search_intelligence import (
    KeywordMaster,
    KeywordMetric,
    KeywordTrendAnalysis,
    SearchIntelligenceReport,
)
from app.services.research.openai_client import OpenAIResearchError, OpenAIResponsesClient
from app.services.search_intelligence.adapters import (
    AdapterError,
    GoogleAdsAdapter,
    GoogleAdsKeywordRequest,
)
from app.services.search_intelligence.search_ai_analyzer import (
    AstraKeywordInsight,
    AstraLocationSummary,
    AstraSearchIntelligenceOutput,
)

PHASE8_SECRET = "phase8-test-webhook-secret"


@pytest.fixture()
def phase8_api_env():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    with TestingSession() as db:
        seed_default_locations(db)
        seed_default_keywords(db)
        db.add(
            InfrastructureProject(
                project_name="Phase 8 Preserved Module 1 Corridor Project",
                normalized_name="phase 8 preserved module 1 corridor project",
                category="Highway",
                status=ProjectStatus.ONGOING.value,
                verification_status=VerificationStatus.VERIFIED.value,
                dedup_fingerprint="phase8_preserved_module1_fp_001",
                primary_location="OMR",
                district="Chennai",
            )
        )
        db.commit()

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    test_settings = Settings(
        openai_api_key="sk-phase8-test-secret",
        openai_model="gpt-6.2-astra",
        n8n_webhook_secret=PHASE8_SECRET,
        google_trends_provider="disabled",
    )

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings
    client = TestClient(app)

    yield client, TestingSession, test_settings, app

    app.dependency_overrides.clear()
    engine.dispose()


def test_m2_empty_state_csv_removal_and_live_e2e_workflow(phase8_api_env, monkeypatch):
    """Verify CSV endpoint removal, clean uncollected state, and mocked live API -> Astra -> Module 1 preservation."""
    client, TestingSession, _, _ = phase8_api_env

    # 1. Verify CSV endpoint is removed and clean initial state shows configuration only
    assert client.post("/api/v1/search-intelligence/import/csv").status_code in (404, 405)
    empty_summary = client.get("/api/v1/search-intelligence/summary").json()
    assert empty_summary["total_keywords"] == 28
    assert empty_summary["monitored_locations_count"] == 12
    assert empty_summary["total_metrics_collected"] == 0
    assert empty_summary["source_breakdown"] == {}
    assert empty_summary["latest_report"] is None

    # 2. Seed mocked live Google Ads API observations (2 periods OMR + 1 period Chengalpattu)
    now = datetime.now(timezone.utc)
    with TestingSession() as db:
        kw_omr = db.query(KeywordMaster).filter_by(keyword="plots in Chennai").one()
        kw_cheng = db.query(KeywordMaster).filter_by(keyword="plots for sale in Chennai").one()
        loc_omr = db.query(MonitoredLocation).filter_by(name="OMR").one()
        loc_cheng = db.query(MonitoredLocation).filter_by(name="Chengalpattu").one()
        db.add_all(
            [
                KeywordMetric(
                    keyword_id=kw_omr.id,
                    location_id=loc_omr.id,
                    search_period="2026-09",
                    average_monthly_searches=2100,
                    competition_level="MEDIUM",
                    competition_index=Decimal("55.00"),
                    source_type=SearchSourceType.GOOGLE_ADS_API.value,
                    provenance="Mock Google Ads v26 Keyword Planner",
                    collected_at=now,
                ),
                KeywordMetric(
                    keyword_id=kw_omr.id,
                    location_id=loc_omr.id,
                    search_period="2026-10",
                    average_monthly_searches=2600,
                    competition_level="MEDIUM",
                    competition_index=Decimal("58.00"),
                    source_type=SearchSourceType.GOOGLE_ADS_API.value,
                    provenance="Mock Google Ads v26 Keyword Planner",
                    collected_at=now,
                ),
                KeywordMetric(
                    keyword_id=kw_omr.id,
                    location_id=loc_omr.id,
                    search_period="2026-11",
                    average_monthly_searches=3100,
                    competition_level="HIGH",
                    competition_index=Decimal("68.00"),
                    source_type=SearchSourceType.GOOGLE_ADS_API.value,
                    provenance="Mock Google Ads v26 Keyword Planner",
                    collected_at=now,
                ),
                KeywordMetric(
                    keyword_id=kw_cheng.id,
                    location_id=loc_cheng.id,
                    search_period="2026-11",
                    average_monthly_searches=720,
                    competition_level="LOW",
                    competition_index=Decimal("28.00"),
                    source_type=SearchSourceType.GOOGLE_ADS_API.value,
                    provenance="Mock Google Ads v26 Keyword Planner",
                    collected_at=now,
                ),
            ]
        )
        db.commit()

    # 3. Capture prompt sent to GPT-6.2 Astra and validate grounded structured output
    captured_calls: list[dict] = []

    class DeterministicPhase8MockAstraClient:
        def run_structured_web_search(self, **kwargs):
            captured_calls.append(kwargs)
            prompt_text = kwargs["user_prompt"]
            payload = json.loads(prompt_text.split("DATASET JSON:\n", 1)[1])
            assert payload["total_metrics"] == 4
            assert payload["source_types_present"] == ["google_ads_api"]

            # Verify Chengalpattu (1 period) has null opportunity_score in prompt JSON
            cheng = next(
                loc for loc in payload["locations"] if loc["location_name"] == "Chengalpattu"
            )
            assert cheng["distinct_periods"] == ["2026-11"]
            assert cheng["opportunity_score_0_to_100"] is None

            return SimpleNamespace(
                parsed=AstraSearchIntelligenceOutput(
                    status="completed",
                    executive_summary=(
                        "Mock live Google Ads evaluation confirms rising OMR plot search volume "
                        "from 2026-09 to 2026-11, while Chengalpattu remains insufficient data."
                    ),
                    high_demand_keywords=["plots in Chennai"],
                    high_interest_locations=["OMR"],
                    growing_search_categories=["Residential Plots"],
                    location_comparison=[
                        AstraLocationSummary(
                            location_name="OMR",
                            observed_summary="Google Ads volume rose from 2100 to 3100 on 'plots in Chennai'.",
                            ai_interpretation="Multi-period upward momentum in IT corridor plots.",
                            has_sufficient_data=True,
                        ),
                        AstraLocationSummary(
                            location_name="Chengalpattu",
                            observed_summary="Single 2026-11 observation (720 searches); <2 periods.",
                            ai_interpretation="Insufficient multi-period data for score or trend inference.",
                            has_sufficient_data=False,
                        ),
                    ],
                    keyword_interpretations=[
                        AstraKeywordInsight(
                            keyword="plots in Chennai",
                            location_name="OMR",
                            demand_summary="Observed monthly searches climbed +47.6% across 2026-09..2026-11.",
                        )
                    ],
                    category_findings=["Residential Plots lead observed volume."],
                    emerging_opportunities=["Monitor OMR plotted demand alongside enquiry conversion."],
                    recommended_next_steps=["Collect >=2 historical periods across remaining corridors."],
                    risks_and_limitations=["10 of 12 monitored locations have 0 collected metrics."],
                    data_coverage_note="2 of 12 monitored corridors covered (1 multi-period, 1 single-period).",
                    supporting_data_references=["google_ads_api: 4 rows"],
                ),
                model="gpt-6.2-astra",
                input_tokens=1200,
                output_tokens=420,
                total_tokens=1620,
            )

    monkeypatch.setattr(
        "app.services.search_intelligence.search_ai_analyzer.OpenAIResponsesClient",
        lambda *a, **kw: DeterministicPhase8MockAstraClient(),
    )

    ai_res = client.post(
        "/api/v1/search-intelligence/analysis/run",
        json={
            "analysis_period": "2026-09..2026-11",
            "report_title": "Mock Live Search Demand Report",
        },
        headers={"X-N8N-Webhook-Secret": PHASE8_SECRET},
    )
    assert ai_res.status_code == 200
    ai_body = ai_res.json()
    assert ai_body["status"] == "completed"
    assert ai_body["analysis_model"] == "gpt-6.2-astra"
    assert ai_body["keyword_analyses_saved"] == 2
    assert ai_body["token_usage"]["total_tokens"] == 1620
    assert captured_calls[0]["enable_web_search"] is False

    # 4. Verify persisted opportunity scores & insufficient-data guards
    with TestingSession() as db:
        analyses = db.query(KeywordTrendAnalysis).all()
        assert len(analyses) == 2
        omr_kw = db.query(KeywordMaster).filter_by(keyword="plots in Chennai").one()
        cheng_kw = db.query(KeywordMaster).filter_by(keyword="plots for sale in Chennai").one()
        loc_omr = db.query(MonitoredLocation).filter_by(name="OMR").one()
        loc_cheng = db.query(MonitoredLocation).filter_by(name="Chengalpattu").one()

        omr_ta = (
            db.query(KeywordTrendAnalysis)
            .filter_by(keyword_id=omr_kw.id, location_id=loc_omr.id)
            .one()
        )
        cheng_ta = (
            db.query(KeywordTrendAnalysis)
            .filter_by(keyword_id=cheng_kw.id, location_id=loc_cheng.id)
            .one()
        )
        assert omr_ta.trend_direction == TrendDirection.RISING.value
        assert omr_ta.opportunity_score is not None
        assert cheng_ta.trend_direction == TrendDirection.INSUFFICIENT_DATA.value
        assert cheng_ta.opportunity_score is None
        assert db.query(SearchIntelligenceReport).count() == 1

    # 5. Retrieve report & dashboard APIs and assert Module 1 untouched
    summary = client.get("/api/v1/search-intelligence/summary").json()
    assert summary["total_keywords"] == 28
    assert summary["monitored_locations_count"] == 12
    assert summary["total_metrics_collected"] == 4
    assert summary["source_breakdown"] == {"google_ads_api": 4}
    assert summary["latest_report"]["id"] == ai_body["report_id"]

    latest = client.get("/api/v1/search-intelligence/reports/latest").json()
    assert latest["key_findings"]["token_usage"]["total_tokens"] == 1620
    assert latest["key_findings"]["status"] == "completed"

    locs = client.get("/api/v1/search-intelligence/locations").json()
    assert len(locs) == 12
    cheng_summary = next(item for item in locs if item["location_name"] == "Chengalpattu")
    assert cheng_summary["opportunity_score"] is None
    assert cheng_summary["trend_direction"] == "insufficient_data"

    # Module 1 projects & locations intact
    m1_summary = client.get("/api/v1/projects/summary").json()
    assert m1_summary["total_projects"] == 1
    assert len(client.get("/api/v1/locations").json()) == 12


def test_phase8_openai_client_retry_and_error_handling(monkeypatch):
    """Verify tenacity retries on transient errors and clean OpenAIResearchError mapping."""
    monkeypatch.setattr("time.sleep", lambda _s: None)

    req = httpx.Request("POST", "https://api.openai.com/v1/responses")
    resp_429 = httpx.Response(429, request=req)
    resp_timeout_calls = {"n": 0}

    class RetryThenSucceedClient:
        def __init__(self):
            self.responses = SimpleNamespace(create=self._create)

        def _create(self, **_kwargs):
            resp_timeout_calls["n"] += 1
            if resp_timeout_calls["n"] == 1:
                raise RateLimitError("Rate limited", response=resp_429, body=None)
            if resp_timeout_calls["n"] == 2:
                raise APITimeoutError(request=req)
            out_model = AstraSearchIntelligenceOutput(
                status="completed",
                executive_summary="Recovered after transient rate limit and timeout retries.",
                data_coverage_note="Retry test output.",
            )
            return SimpleNamespace(
                output_text=out_model.model_dump_json(),
                output=[],
                id="resp_retry_ok",
                model="gpt-6.2-astra",
                status="completed",
                incomplete_details=None,
                usage=SimpleNamespace(input_tokens=120, output_tokens=45, total_tokens=165),
            )

    client = OpenAIResponsesClient(
        settings=Settings(openai_api_key="sk-retry-secret", openai_model="gpt-6.2-astra", openai_max_retries=3),
        client=RetryThenSucceedClient(),
    )
    out = client.run_structured_web_search(
        instructions="Analyze metrics",
        user_prompt="Dataset",
        response_schema=AstraSearchIntelligenceOutput,
        enable_web_search=False,
    )
    assert resp_timeout_calls["n"] == 3
    assert out.total_tokens == 165

    # Exhausted rate limit raises OpenAIResearchError(429) without leaking API key
    class Always429Client:
        def __init__(self):
            self.responses = SimpleNamespace(create=lambda **_kw: (_ for _ in ()).throw(RateLimitError("429", response=resp_429, body=None)))

    fail_client = OpenAIResponsesClient(
        settings=Settings(openai_api_key="sk-never-leak-this", openai_max_retries=2),
        client=Always429Client(),
    )
    with pytest.raises(OpenAIResearchError) as exc_info:
        fail_client.run_structured_web_search(
            instructions="Analyze metrics",
            user_prompt="Dataset",
            response_schema=AstraSearchIntelligenceOutput,
            enable_web_search=False,
        )
    assert exc_info.value.status_code == 429
    assert "sk-never-leak-this" not in exc_info.value.message


def test_phase8_google_ads_readiness_token_refresh_and_redaction(monkeypatch):
    """Verify OAuth token refresh after expiry, secret redaction, and HTTP error mapping."""
    monkeypatch.setattr("time.sleep", lambda _s: None)
    oauth_calls = {"count": 0}
    clock = {"now": 100.0}
    monkeypatch.setattr("app.services.search_intelligence.adapters.google_ads_adapter.time.monotonic", lambda: clock["now"])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            oauth_calls["count"] += 1
            return httpx.Response(
                200,
                json={"access_token": f"access-tok-{oauth_calls['count']}", "expires_in": 60},
            )
        if oauth_calls["count"] == 1:
            return httpx.Response(
                200,
                json={"results": [{"text": "plots in OMR", "keywordIdeaMetrics": {"avgMonthlySearches": "2100"}}]},
            )
        # Simulate invalid secret leak attempt in upstream error
        return httpx.Response(
            401,
            json={"error": {"status": "UNAUTHENTICATED", "message": "Invalid developer_token dev-secret-123"}},
        )

    settings = Settings(
        google_ads_developer_token="dev-secret-123",
        google_ads_client_id="client-id-ok",
        google_ads_client_secret="client-secret-456",
        google_ads_refresh_token="refresh-secret-789",
        google_ads_customer_id="123-456-7890",
        google_ads_max_retries=0,
    )
    adapter = GoogleAdsAdapter(
        settings=settings,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    req = GoogleAdsKeywordRequest(keywords=["plots in OMR"])
    res1 = adapter.generate_keyword_ideas(req)
    assert len(res1) == 1
    assert oauth_calls["count"] == 1

    # Within expiry window (t=110 < 100+60-30): reuses cached token
    clock["now"] = 110.0
    adapter.generate_keyword_ideas(req)
    assert oauth_calls["count"] == 1

    # Past expiry threshold (t=140 >= 130): refreshes OAuth token, then redacts secret on 401 error
    clock["now"] = 140.0
    with pytest.raises(AdapterError) as exc_401:
        adapter.generate_keyword_ideas(req)
    assert oauth_calls["count"] == 2
    assert exc_401.value.status_code == 401
    assert "dev-secret-123" not in exc_401.value.message
    assert "[REDACTED]" in exc_401.value.message
