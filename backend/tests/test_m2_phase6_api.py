"""Module 2 – Phase 6 mocked FastAPI API tests for /api/v1/search-intelligence/*."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.seed import seed_default_locations
from app.db.seed_keywords import seed_default_keywords
from app.db.session import get_db
from app.main import create_app
from app.models.infrastructure import MonitoredLocation
from app.models.search_enums import KeywordRunStatus, SearchSourceType
from app.models.search_intelligence import KeywordMaster, KeywordMetric, KeywordResearchRun
from app.services.research.openai_client import OpenAIResearchError, StructuredWebResponse
from app.services.search_intelligence.collection_service import (
    CollectionExecutionSummary,
    ProviderCollectionResult,
)
from app.services.search_intelligence.search_ai_analyzer import (
    AstraKeywordInsight,
    AstraLocationSummary,
    AstraSearchIntelligenceOutput,
)

TEST_SECRET = "test-webhook-secret-999"


@pytest.fixture()
def api_env(monkeypatch):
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

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    test_settings = Settings(
        openai_api_key="sk-test-secret-key",
        openai_model="gpt-6.2-astra",
        n8n_webhook_secret=TEST_SECRET,
        google_ads_developer_token="ads-dev-secret-token",
        google_trends_provider="disabled",
    )

    # Ensure background tasks use the same isolated test SessionLocal
    monkeypatch.setattr("app.services.search_intelligence.query_service.SessionLocal", TestingSession)

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings

    client = TestClient(app)
    yield client, TestingSession, test_settings, app
    app.dependency_overrides.clear()
    engine.dispose()


def test_keywords_crud_pagination_filtering_and_summary(api_env):
    client, _, _, _ = api_env

    summary = client.get("/api/v1/search-intelligence/summary")
    assert summary.status_code == 200
    s_data = summary.json()
    assert s_data["total_keywords"] == 28
    assert s_data["active_keywords"] == 28
    assert s_data["monitored_locations_count"] == 12
    assert s_data["total_metrics_collected"] == 0

    # Pagination & category filtering
    page1 = client.get(
        "/api/v1/search-intelligence/keywords",
        params={"category": "Residential Plots", "page": 1, "page_size": 3},
    )
    assert page1.status_code == 200
    assert page1.json()["total"] == 4
    assert page1.json()["total_pages"] == 2
    assert len(page1.json()["items"]) == 3

    # Create + duplicate conflict + update location_id & is_active
    created = client.post(
        "/api/v1/search-intelligence/keywords",
        json={"keyword": "villa plots in OMR", "category": "Residential Plots"},
    )
    assert created.status_code == 201
    kw_id = created.json()["id"]
    assert created.json()["location_id"] is None

    dup = client.post(
        "/api/v1/search-intelligence/keywords",
        json={"keyword": "Villa Plots in OMR", "category": "Residential Plots"},
    )
    assert dup.status_code == 409

    patched = client.patch(
        f"/api/v1/search-intelligence/keywords/{kw_id}",
        json={"is_active": False, "location_id": 1},
    )
    assert patched.status_code == 200
    assert patched.json()["is_active"] is False
    assert patched.json()["location_id"] == 1

    # Reassign back to All Chennai Corridors (location_id=None)
    cleared = client.patch(
        f"/api/v1/search-intelligence/keywords/{kw_id}",
        json={"location_id": None},
    )
    assert cleared.status_code == 200
    assert cleared.json()["location_id"] is None

    detail = client.get(f"/api/v1/search-intelligence/keywords/{kw_id}")
    assert detail.status_code == 200
    assert detail.json()["keyword"] == "villa plots in OMR"
    assert client.get("/api/v1/search-intelligence/keywords/99999").status_code == 404


def test_csv_endpoint_removed_and_live_metrics_location_summary(api_env):
    client, TestingSession, _, _ = api_env

    # 1. Legacy CSV endpoint must not exist
    removed = client.post("/api/v1/search-intelligence/import/csv")
    assert removed.status_code in (404, 405)

    # 2. Seed two live Google Ads metric periods directly via ORM
    with TestingSession() as db:
        kw_omr = db.query(KeywordMaster).filter_by(keyword="plots in Chennai").one()
        loc_omr = db.query(MonitoredLocation).filter_by(name="OMR").one()
        db.add_all(
            [
                KeywordMetric(
                    keyword_id=kw_omr.id,
                    location_id=loc_omr.id,
                    search_period="2026-10",
                    average_monthly_searches=2400,
                    competition_level="MEDIUM",
                    competition_index=Decimal("52.00"),
                    source_type=SearchSourceType.GOOGLE_ADS_API.value,
                    provenance="Google Ads v26 Keyword Planner",
                ),
                KeywordMetric(
                    keyword_id=kw_omr.id,
                    location_id=loc_omr.id,
                    search_period="2026-11",
                    average_monthly_searches=3100,
                    competition_level="HIGH",
                    competition_index=Decimal("68.00"),
                    source_type=SearchSourceType.GOOGLE_ADS_API.value,
                    provenance="Google Ads v26 Keyword Planner",
                ),
            ]
        )
        db.commit()

    # Metrics query & filtering
    metrics = client.get(
        "/api/v1/search-intelligence/metrics",
        params={"source_type": SearchSourceType.GOOGLE_ADS_API.value, "q": "OMR"},
    )
    assert metrics.status_code == 200
    assert metrics.json()["total"] == 2

    # Locations endpoint compares all 12 corridors
    locs = client.get("/api/v1/search-intelligence/locations")
    assert locs.status_code == 200
    loc_list = locs.json()
    assert len(loc_list) == 12
    omr = next(loc for loc in loc_list if loc["location_name"] == "OMR")
    assert omr["metric_record_count"] == 2
    assert Decimal(str(omr["mean_monthly_searches"])) == Decimal("2750.00")


def test_trigger_authorization_and_secret_redaction(api_env):
    client, _, _, app = api_env

    # 1. Missing header -> 401
    unauth = client.post("/api/v1/search-intelligence/research/start", json={})
    assert unauth.status_code == 401

    # 2. Wrong header -> 401
    wrong = client.post(
        "/api/v1/search-intelligence/research/start",
        json={},
        headers={"X-N8N-Webhook-Secret": "wrong-secret"},
    )
    assert wrong.status_code == 401
    assert TEST_SECRET not in wrong.text

    # 3. Missing header on analysis/run -> 401
    unauth_ai = client.post("/api/v1/search-intelligence/analysis/run", json={})
    assert unauth_ai.status_code == 401

    # 4. Unconfigured N8N_WEBHOOK_SECRET in settings -> 503 fail closed
    app.dependency_overrides[get_settings] = lambda: Settings(n8n_webhook_secret="")
    unconfigured = client.post(
        "/api/v1/search-intelligence/research/start",
        json={},
        headers={"X-N8N-Webhook-Secret": TEST_SECRET},
    )
    assert unconfigured.status_code == 503


def test_research_start_background_idempotency_and_concurrency(api_env, monkeypatch):
    client, TestingSession, _, _ = api_env

    def fake_collect_all(self, db, **kwargs):
        return CollectionExecutionSummary(
            total_metrics_saved=3,
            total_duplicates_skipped=0,
            providers_attempted=["google_ads_api"],
            provider_results=[
                ProviderCollectionResult(provider="google_ads_api", status="completed", metrics_saved=3)
            ],
        )

    monkeypatch.setattr(
        "app.services.search_intelligence.collection_service.KeywordMetricCollectionService.collect_all",
        fake_collect_all,
    )

    headers = {"X-N8N-Webhook-Secret": TEST_SECRET}
    r1 = client.post(
        "/api/v1/search-intelligence/research/start",
        json={"location_names": ["OMR"], "idempotency_key": "api-cycle-1", "background": True},
        headers=headers,
    )
    assert r1.status_code == 202
    run_id = r1.json()["id"]

    # Background task completed under TestClient after response
    run_detail = client.get(f"/api/v1/search-intelligence/research/runs/{run_id}")
    assert run_detail.status_code == 200
    assert run_detail.json()["execution_status"] == KeywordRunStatus.COMPLETED.value
    assert run_detail.json()["total_metrics_collected"] == 3

    # Idempotency key returns same run
    r1_dup = client.post(
        "/api/v1/search-intelligence/research/start",
        json={"location_names": ["OMR"], "idempotency_key": "api-cycle-1", "background": True},
        headers=headers,
    )
    assert r1_dup.status_code == 202
    assert r1_dup.json()["id"] == run_id

    runs_list = client.get("/api/v1/search-intelligence/research/runs")
    assert runs_list.status_code == 200
    assert runs_list.json()["total"] == 1
    assert client.get("/api/v1/search-intelligence/research/runs/99999").status_code == 404

    # Concurrent run lock -> 409 Conflict
    with TestingSession() as db:
        db.add(KeywordResearchRun(execution_status=KeywordRunStatus.RUNNING.value))
        db.commit()

    conflict = client.post(
        "/api/v1/search-intelligence/research/start",
        json={"location_names": ["OMR"], "background": True},
        headers=headers,
    )
    assert conflict.status_code == 409


def test_analysis_run_insufficient_data_success_and_error_handling(api_env, monkeypatch):
    client, TestingSession, _, _ = api_env
    headers = {"X-N8N-Webhook-Secret": TEST_SECRET}

    # 1. Invalid research_run_id -> 404
    bad_run = client.post(
        "/api/v1/search-intelligence/analysis/run",
        json={"research_run_id": 99999},
        headers=headers,
    )
    assert bad_run.status_code == 404

    # 2. Insufficient data (empty metrics) -> 200 with status="insufficient_data"
    insuff = client.post(
        "/api/v1/search-intelligence/analysis/run",
        json={"analysis_period": "2026-11"},
        headers=headers,
    )
    assert insuff.status_code == 200
    assert insuff.json()["status"] == "insufficient_data"
    report_id = insuff.json()["report_id"]

    latest = client.get("/api/v1/search-intelligence/reports/latest")
    assert latest.status_code == 200
    assert latest.json()["id"] == report_id

    # 3. Seed live Google Ads metrics then run mocked Astra analysis
    with TestingSession() as db:
        kw_omr = db.query(KeywordMaster).filter_by(keyword="plots in Chennai").one()
        loc_omr = db.query(MonitoredLocation).filter_by(name="OMR").one()
        db.add_all(
            [
                KeywordMetric(
                    keyword_id=kw_omr.id,
                    location_id=loc_omr.id,
                    search_period="2026-10",
                    average_monthly_searches=2400,
                    competition_level="MEDIUM",
                    competition_index=Decimal("50.00"),
                    source_type=SearchSourceType.GOOGLE_ADS_API.value,
                    provenance="Google Ads v26",
                ),
                KeywordMetric(
                    keyword_id=kw_omr.id,
                    location_id=loc_omr.id,
                    search_period="2026-11",
                    average_monthly_searches=3100,
                    competition_level="MEDIUM",
                    competition_index=Decimal("55.00"),
                    source_type=SearchSourceType.GOOGLE_ADS_API.value,
                    provenance="Google Ads v26",
                ),
            ]
        )
        db.commit()

    class FakeClient:
        def run_structured_web_search(self, **kwargs):
            return StructuredWebResponse(
                parsed=AstraSearchIntelligenceOutput(
                    status="completed",
                    executive_summary="OMR plot demand metrics grew from 2400 to 3100 in CSV observations.",
                    high_demand_keywords=["plots in Chennai"],
                    high_interest_locations=["OMR"],
                    growing_search_categories=["Residential Plots"],
                    location_comparison=[
                        AstraLocationSummary(
                            location_name="OMR",
                            observed_summary="Google Ads volume 2400 -> 3100.",
                            ai_interpretation="Positive search momentum; verify land pipeline.",
                            has_sufficient_data=True,
                        )
                    ],
                    keyword_interpretations=[
                        AstraKeywordInsight(
                            keyword="plots in Chennai",
                            location_name="OMR",
                            demand_summary="Rising monthly search interest.",
                        )
                    ],
                    data_coverage_note="1 of 12 locations has CSV metrics.",
                ),
                model="gpt-6.2-astra",
                input_tokens=800,
                output_tokens=300,
                total_tokens=1100,
            )

    monkeypatch.setattr(
        "app.services.search_intelligence.search_ai_analyzer.OpenAIResponsesClient",
        lambda *a, **kw: FakeClient(),
    )

    ok_ai = client.post(
        "/api/v1/search-intelligence/analysis/run",
        json={"analysis_period": "2026-10..2026-11"},
        headers=headers,
    )
    assert ok_ai.status_code == 200
    assert ok_ai.json()["status"] == "completed"
    assert ok_ai.json()["token_usage"]["total_tokens"] == 1100

    reports = client.get("/api/v1/search-intelligence/reports")
    assert reports.status_code == 200
    assert reports.json()["total"] == 2
    assert client.get(f"/api/v1/search-intelligence/reports/{ok_ai.json()['report_id']}").status_code == 200
    assert client.get("/api/v1/search-intelligence/reports/99999").status_code == 404

    # 4. Upstream OpenAI error propagates clean HTTP status without leaking API key
    class FailClient:
        def run_structured_web_search(self, **kwargs):
            raise OpenAIResearchError("Upstream rate limit", status_code=429)

    monkeypatch.setattr(
        "app.services.search_intelligence.search_ai_analyzer.OpenAIResponsesClient",
        lambda *a, **kw: FailClient(),
    )
    err_ai = client.post(
        "/api/v1/search-intelligence/analysis/run",
        json={"analysis_period": "2026-12"},
        headers=headers,
    )
    assert err_ai.status_code == 429
    assert "sk-test-secret-key" not in err_ai.text
