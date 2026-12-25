"""Module 2 – Phase 3 mocked tests for Google Ads and Google Trends adapters."""

import json
from decimal import Decimal

import httpx
import pytest

from app.core.config import Settings
from app.models.search_enums import SearchSourceType
from app.services.search_intelligence.adapters import (
    AdapterError,
    GoogleAdsAdapter,
    GoogleAdsKeywordRequest,
    GoogleTrendsAdapter,
    GoogleTrendsRequest,
)


def _ads_settings(**overrides) -> Settings:
    defaults = {
        "google_ads_developer_token": "dev-token-secret-xyz",
        "google_ads_client_id": "client-id-123",
        "google_ads_client_secret": "client-secret-abc",
        "google_ads_refresh_token": "refresh-token-secret-999",
        "google_ads_customer_id": "123-456-7890",
        "google_ads_login_customer_id": "999-888-7777",
        "google_ads_api_version": "v26",
        "google_ads_max_retries": 1,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def test_google_ads_generate_keyword_ideas_and_historical_metrics():
    captured_requests: list[tuple[str, dict, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "oa2-access-tok", "expires_in": 3600})

        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append((str(request.url), dict(request.headers), body))

        if str(request.url).endswith(":generateKeywordIdeas"):
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "text": "plots in OMR",
                            "closeVariants": ["omr plots"],
                            "keywordIdeaMetrics": {
                                "avgMonthlySearches": "2900",
                                "competition": "HIGH",
                                "competitionIndex": 82,
                                "lowTopOfPageBidMicros": "12000000",
                                "highTopOfPageBidMicros": "45000000",
                                "monthlySearchVolumes": [
                                    {"year": "2026", "month": "OCTOBER", "monthlySearches": "2400"},
                                    {"year": "2026", "month": "NOVEMBER", "monthlySearches": "2900"},
                                ],
                            },
                        },
                        {
                            "text": "plots in Sunguvarchatram",
                            "keywordIdeaMetrics": {},
                        },
                    ]
                },
            )

        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "text": "DTCP approved plots",
                        "keywordMetrics": {
                            "avgMonthlySearches": 1600,
                            "competition": "MEDIUM",
                            "competitionIndex": 54,
                            "monthlySearchVolumes": [
                                {"year": "2026", "month": "NOVEMBER", "monthlySearches": 1600}
                            ],
                        },
                    }
                ]
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = GoogleAdsAdapter(settings=_ads_settings(), http_client=client)

    req = GoogleAdsKeywordRequest(
        keywords=["plots in OMR"],
        geo_target_constants=["geoTargetConstants/1007809"],
        language_constant="languageConstants/1000",
    )
    ideas = adapter.generate_keyword_ideas(req)
    assert len(ideas) == 2
    assert ideas[0].keyword == "plots in OMR"
    assert ideas[0].average_monthly_searches == 2900
    assert ideas[0].competition_level == "HIGH"
    assert ideas[0].competition_index == Decimal("82")
    assert ideas[0].monthly_volumes[0].search_period == "2026-10"
    assert ideas[0].source_type == SearchSourceType.GOOGLE_ADS_API.value
    assert "KeywordPlanIdeaService.generateKeywordIdeas" in ideas[0].provenance
    assert ideas[0].raw_payload is not None

    # Missing metrics preserved as None (never fabricated)
    assert ideas[1].average_monthly_searches is None
    assert ideas[1].competition_level is None
    assert ideas[1].competition_index is None

    # Verify normalized customer IDs & headers
    ideas_url, ideas_headers, _ = captured_requests[0]
    assert "/v26/customers/1234567890:generateKeywordIdeas" in ideas_url
    assert ideas_headers["developer-token"] == "dev-token-secret-xyz"
    assert ideas_headers["login-customer-id"] == "9998887777"
    assert ideas_headers["authorization"] == "Bearer oa2-access-tok"

    hist = adapter.get_historical_metrics(
        GoogleAdsKeywordRequest(keywords=["DTCP approved plots"])
    )
    assert len(hist) == 1
    assert hist[0].average_monthly_searches == 1600
    assert "generateKeywordHistoricalMetrics" in hist[0].provenance


def test_google_ads_missing_credentials_and_auth_redaction():
    adapter = GoogleAdsAdapter(
        settings=Settings(
            google_ads_client_id="",
            google_ads_client_secret="",
            google_ads_refresh_token="",
            google_ads_customer_id="",
        )
    )
    with pytest.raises(AdapterError) as exc:
        adapter.generate_keyword_ideas(GoogleAdsKeywordRequest(keywords=["plots in OMR"]))
    assert exc.value.code == "missing_credentials"
    assert exc.value.status_code == 503

    # Auth failure (401) must redact secrets from message
    def auth_fail_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={"error_description": "Bad refresh_token refresh-token-secret-999"},
        )

    fail_adapter = GoogleAdsAdapter(
        settings=_ads_settings(),
        http_client=httpx.Client(transport=httpx.MockTransport(auth_fail_handler)),
    )
    with pytest.raises(AdapterError) as exc_auth:
        fail_adapter.generate_keyword_ideas(GoogleAdsKeywordRequest(keywords=["plots in OMR"]))
    assert exc_auth.value.code == "authentication_error"
    assert exc_auth.value.status_code == 401
    assert "refresh-token-secret-999" not in exc_auth.value.message
    assert "[REDACTED]" in exc_auth.value.message


def test_google_ads_optional_dev_token_and_mcc_pagination_and_401_refresh():
    oauth_calls = {"count": 0}
    ads_calls: list[tuple[dict[str, str], dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            oauth_calls["count"] += 1
            return httpx.Response(
                200,
                json={"access_token": f"tok-{oauth_calls['count']}", "expires_in": 3600},
            )

        body = json.loads(request.content.decode("utf-8"))
        ads_calls.append((dict(request.headers), body))

        # Call 1 succeeds (caches tok-1); call 2 simulates server-side 401 on cached token -> refreshes to tok-2 & retries
        if len(ads_calls) == 2:
            return httpx.Response(401, json={"error": {"status": "UNAUTHENTICATED", "message": "Token expired"}})

        if "pageToken" not in body:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "text": "plots in OMR",
                            "keywordIdeaMetrics": {"avgMonthlySearches": 2400},
                        }
                    ],
                    "nextPageToken": "page-2-token",
                },
            )

        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "text": "villa plots in Navalur",
                        "keywordIdeaMetrics": {"avgMonthlySearches": 590},
                    }
                ]
            },
        )

    settings = _ads_settings(google_ads_developer_token="", google_ads_login_customer_id="")
    assert settings.google_ads_configured is True
    assert settings.google_ads_has_developer_token is False
    assert settings.google_ads_has_login_customer_id is False

    adapter = GoogleAdsAdapter(
        settings=settings,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    results = adapter.generate_keyword_ideas(
        GoogleAdsKeywordRequest(keywords=["plots in OMR"], page_size=1, max_pages=2)
    )
    assert [r.keyword for r in results] == ["plots in OMR", "villa plots in Navalur"]
    # Two OAuth calls: initial (tok-1) + one refresh after cached-token 401 (tok-2)
    assert oauth_calls["count"] == 2
    assert "developer-token" not in ads_calls[2][0]
    assert "login-customer-id" not in ads_calls[2][0]
    assert ads_calls[0][0]["authorization"] == "Bearer tok-1"
    assert ads_calls[2][0]["authorization"] == "Bearer tok-2"


def test_google_ads_permission_quota_and_timeout_errors(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _s: None)

    # 1. Permission error (403)
    def perm_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        return httpx.Response(
            403,
            json={"error": {"status": "PERMISSION_DENIED", "message": "CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION"}},
        )

    perm_adapter = GoogleAdsAdapter(
        settings=_ads_settings(),
        http_client=httpx.Client(transport=httpx.MockTransport(perm_handler)),
    )
    with pytest.raises(AdapterError) as exc_perm:
        perm_adapter.generate_keyword_ideas(GoogleAdsKeywordRequest(keywords=["plots in OMR"]))
    assert exc_perm.value.code == "permission_denied"
    assert exc_perm.value.status_code == 403

    # 2. Quota exhausted (429 after retries)
    calls = {"count": 0}

    def quota_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        calls["count"] += 1
        return httpx.Response(429, json={"error": {"status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded"}})

    quota_adapter = GoogleAdsAdapter(
        settings=_ads_settings(google_ads_max_retries=1),
        http_client=httpx.Client(transport=httpx.MockTransport(quota_handler)),
    )
    with pytest.raises(AdapterError) as exc_quota:
        quota_adapter.generate_keyword_ideas(GoogleAdsKeywordRequest(keywords=["plots in OMR"]))
    assert exc_quota.value.code == "quota_exceeded"
    assert exc_quota.value.status_code == 429
    assert calls["count"] == 2

    # 3. Timeout error
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        raise httpx.ReadTimeout("timed out")

    timeout_adapter = GoogleAdsAdapter(
        settings=_ads_settings(google_ads_max_retries=0),
        http_client=httpx.Client(transport=httpx.MockTransport(timeout_handler)),
    )
    with pytest.raises(AdapterError) as exc_to:
        timeout_adapter.generate_keyword_ideas(GoogleAdsKeywordRequest(keywords=["plots in OMR"]))
    assert exc_to.value.code == "timeout_error"
    assert exc_to.value.status_code == 504


def test_google_trends_disabled_and_unofficial_success_and_nulls():
    # Disabled by default
    disabled_adapter = GoogleTrendsAdapter(settings=Settings(google_trends_provider="disabled"))
    with pytest.raises(AdapterError) as exc_dis:
        disabled_adapter.fetch_interest_over_time(GoogleTrendsRequest(keywords=["plots in OMR"]))
    assert exc_dis.value.code == "provider_disabled"
    assert exc_dis.value.status_code == 503

    # Unofficial web JSON with XSSI prefix & missing point (hasData=False)
    def trends_handler(request: httpx.Request) -> httpx.Response:
        if "explore" in str(request.url):
            payload = {"widgets": [{"id": "TIMESERIES", "token": "tkn-1", "request": {"time": "today 12-m"}}]}
            return httpx.Response(200, text=")]}',\n" + json.dumps(payload))
        multiline = {
            "default": {
                "timelineData": [
                    {"time": "1762041600", "value": [64, 0], "hasData": [True, False], "isPartial": False},
                    {"time": "1764633600", "value": [88, 0], "hasData": [True, False], "isPartial": True},
                ]
            }
        }
        return httpx.Response(200, text=")]}',\n" + json.dumps(multiline))

    adapter = GoogleTrendsAdapter(
        settings=Settings(google_trends_provider="google_trends_unofficial"),
        http_client=httpx.Client(transport=httpx.MockTransport(trends_handler)),
    )
    results = adapter.fetch_interest_over_time(
        GoogleTrendsRequest(keywords=["plots in OMR", "plots in Sunguvarchatram"], geo="IN-TN")
    )
    assert len(results) == 2

    omr = results[0]
    assert omr.is_official_api is False
    assert omr.source_type == SearchSourceType.GOOGLE_TRENDS_UNOFFICIAL.value
    assert "NOT an official Google API" in omr.provenance
    assert omr.latest_relative_interest == Decimal("88")
    assert omr.average_relative_interest == Decimal("76.00")
    assert not hasattr(omr, "average_monthly_searches")

    # Missing data preserved as None (never converted to 0)
    sungu = results[1]
    assert sungu.latest_relative_interest is None
    assert sungu.average_relative_interest is None
    assert sungu.series[0].relative_interest is None


def test_google_trends_rate_limit_and_serpapi_provider(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _s: None)

    def rate_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="Too Many Requests")

    rl_adapter = GoogleTrendsAdapter(
        settings=Settings(google_trends_provider="google_trends_unofficial", google_trends_max_retries=1),
        http_client=httpx.Client(transport=httpx.MockTransport(rate_handler)),
    )
    with pytest.raises(AdapterError) as exc_rl:
        rl_adapter.fetch_interest_over_time(GoogleTrendsRequest(keywords=["plots in OMR"]))
    assert exc_rl.value.code == "rate_limited"
    assert exc_rl.value.status_code == 429

    # SerpApi third-party provider
    def serp_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "interest_over_time": {
                    "timeline_data": [
                        {"timestamp": "1764633600", "values": [{"extracted_value": 71}]}
                    ]
                }
            },
        )

    serp_adapter = GoogleTrendsAdapter(
        settings=Settings(google_trends_provider="serpapi", google_trends_api_key="serp-test-key"),
        http_client=httpx.Client(transport=httpx.MockTransport(serp_handler)),
    )
    res = serp_adapter.fetch_interest_over_time(GoogleTrendsRequest(keywords=["plots in OMR"]))
    assert len(res) == 1
    assert res[0].latest_relative_interest == Decimal("71")
    assert res[0].is_official_api is False
    assert "third-party provider" in res[0].provenance
