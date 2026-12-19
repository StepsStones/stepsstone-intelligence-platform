"""Replaceable Google Trends provider adapter.

Access reality & provider transparency:
1. Official Google Trends API entered a gated, application-only Alpha in July 2025
   and is not publicly accessible without Google approval.
2. `pytrends` was officially archived in April 2025 and suffers from HTTP 429 blocks,
   cookie/consent changes, and retired endpoints.
3. All Trends relative-interest outputs are normalized 0-100 scores within a query
   window and must NEVER be stored or treated as absolute monthly search volume.
"""

import json
import logging
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

import httpx

from app.core.config import Settings, get_settings
from app.models.search_enums import SearchSourceType
from app.services.search_intelligence.adapters.base import (
    AdapterError,
    BaseTrendsAdapter,
    GoogleTrendsKeywordResult,
    GoogleTrendsRequest,
    TrendsDataPoint,
)

logger = logging.getLogger(__name__)

UNOFFICIAL_TRENDS_EXPLORE_URL = "https://trends.google.com/trends/api/explore"
UNOFFICIAL_TRENDS_MULTILINE_URL = "https://trends.google.com/trends/api/widgetdata/multiline"
SERPAPI_SEARCH_URL = "https://serpapi.com/search.json"


def _strip_xssi_prefix(text: str) -> str:
    """Google Trends web endpoints prepend `)]}',\\n` before JSON payloads."""
    stripped = text.lstrip()
    if stripped.startswith(")]}'"):
        newline_idx = stripped.find("\n")
        return stripped[newline_idx + 1 :] if newline_idx != -1 else stripped[4:]
    return stripped


def _to_interest_decimal(value: Any) -> Optional[Decimal]:
    if value is None or value == "":
        return None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if dec < Decimal("0") or dec > Decimal("100"):
        return None
    return dec


def _epoch_to_period(epoch_seconds: Any) -> Optional[str]:
    try:
        ts = int(epoch_seconds)
    except (TypeError, ValueError):
        return None
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    return dt.strftime("%Y-%m-%d")


class GoogleTrendsAdapter(BaseTrendsAdapter):
    """Replaceable adapter supporting disabled, unofficial web, SerpApi, or future official API."""

    PROVIDER_NAME = "google_trends"

    def __init__(
        self,
        settings: Optional[Settings] = None,
        http_client: Optional[httpx.Client] = None,
    ):
        self.settings = settings or get_settings()
        self._http_client = http_client

    def _client_ctx(self) -> httpx.Client:
        if self._http_client is not None:
            return self._http_client
        return httpx.Client(
            timeout=float(self.settings.google_trends_timeout_seconds),
            headers={"User-Agent": "StepsStone-Intelligence/1.0"},
        )

    def fetch_interest_over_time(
        self, request: GoogleTrendsRequest
    ) -> list[GoogleTrendsKeywordResult]:
        provider = (self.settings.google_trends_provider or "disabled").strip().lower()

        if provider == "disabled":
            raise AdapterError(
                "Google Trends adapter is currently disabled (GOOGLE_TRENDS_PROVIDER=disabled). "
                "Official Google Trends API is in gated alpha; configure a supported provider or use CSV import.",
                provider=self.PROVIDER_NAME,
                code="provider_disabled",
                status_code=503,
            )

        if provider == SearchSourceType.GOOGLE_TRENDS_OFFICIAL.value:
            return self._fetch_official_alpha(request)

        if provider == SearchSourceType.GOOGLE_TRENDS_UNOFFICIAL.value:
            return self._fetch_unofficial_web(request)

        if provider == "serpapi":
            return self._fetch_serpapi(request)

        raise AdapterError(
            f"Unsupported GOOGLE_TRENDS_PROVIDER '{provider}'.",
            provider=self.PROVIDER_NAME,
            code="invalid_provider",
            status_code=400,
        )

    def _fetch_official_alpha(
        self, request: GoogleTrendsRequest
    ) -> list[GoogleTrendsKeywordResult]:
        if not self.settings.google_trends_api_key.strip():
            raise AdapterError(
                "Official Google Trends API (Alpha) requires approved access and GOOGLE_TRENDS_API_KEY.",
                provider=self.PROVIDER_NAME,
                code="missing_credentials",
                status_code=503,
            )
        raise AdapterError(
            "Official Google Trends Alpha endpoint contract is awaiting approved project onboarding.",
            provider=self.PROVIDER_NAME,
            code="not_implemented_for_alpha",
            status_code=501,
        )

    def _request_with_retries(
        self,
        client: httpx.Client,
        url: str,
        params: dict[str, Any],
    ) -> httpx.Response:
        attempts = max(1, self.settings.google_trends_max_retries + 1)
        last_error: Optional[AdapterError] = None

        for attempt in range(attempts):
            try:
                resp = client.get(url, params=params)
            except httpx.TimeoutException as exc:
                last_error = AdapterError(
                    "Google Trends provider request timed out.",
                    provider=self.PROVIDER_NAME,
                    code="timeout_error",
                    status_code=504,
                    retryable=True,
                )
                if attempt + 1 >= attempts:
                    raise last_error from exc
                time.sleep(min(4.0, 0.5 * (2**attempt)))
                continue
            except httpx.RequestError as exc:
                last_error = AdapterError(
                    f"Google Trends provider network error: {exc}",
                    provider=self.PROVIDER_NAME,
                    code="network_error",
                    status_code=504,
                    retryable=True,
                )
                if attempt + 1 >= attempts:
                    raise last_error from exc
                time.sleep(min(4.0, 0.5 * (2**attempt)))
                continue

            if resp.status_code == 200:
                return resp
            if resp.status_code == 429:
                last_error = AdapterError(
                    "Google Trends provider rate limit exceeded (HTTP 429).",
                    provider=self.PROVIDER_NAME,
                    code="rate_limited",
                    status_code=429,
                    retryable=True,
                )
                if attempt + 1 >= attempts:
                    raise last_error
                time.sleep(min(4.0, 0.5 * (2**attempt)))
                continue
            if resp.status_code in (401, 403):
                raise AdapterError(
                    f"Google Trends provider blocked or rejected request (HTTP {resp.status_code}).",
                    provider=self.PROVIDER_NAME,
                    code="access_denied",
                    status_code=resp.status_code,
                )
            if resp.status_code >= 500:
                last_error = AdapterError(
                    f"Google Trends provider upstream error (HTTP {resp.status_code}).",
                    provider=self.PROVIDER_NAME,
                    code="upstream_error",
                    status_code=502,
                    retryable=True,
                )
                if attempt + 1 >= attempts:
                    raise last_error
                time.sleep(min(4.0, 0.5 * (2**attempt)))
                continue

            raise AdapterError(
                f"Google Trends provider returned HTTP {resp.status_code}.",
                provider=self.PROVIDER_NAME,
                code="bad_response",
                status_code=502,
            )

        assert last_error is not None
        raise last_error

    def _fetch_unofficial_web(
        self, request: GoogleTrendsRequest
    ) -> list[GoogleTrendsKeywordResult]:
        """Fetch 0-100 relative interest via unofficial Google Trends web JSON endpoints."""
        geo = request.geo or self.settings.google_trends_geo
        req_payload = {
            "comparisonItem": [
                {"keyword": kw, "geo": geo, "time": request.timeframe} for kw in request.keywords
            ],
            "category": 0,
            "property": "",
        }
        owns_client = self._http_client is None
        client = self._client_ctx()
        try:
            explore_resp = self._request_with_retries(
                client,
                UNOFFICIAL_TRENDS_EXPLORE_URL,
                params={"hl": "en-US", "tz": "-330", "req": json.dumps(req_payload)},
            )
            try:
                explore_json = json.loads(_strip_xssi_prefix(explore_resp.text))
            except ValueError as exc:
                raise AdapterError(
                    "Invalid JSON received from unofficial Google Trends explore endpoint.",
                    provider=self.PROVIDER_NAME,
                    code="parse_error",
                    status_code=502,
                ) from exc

            timeseries_widget = next(
                (w for w in (explore_json.get("widgets") or []) if w.get("id") == "TIMESERIES"),
                None,
            )
            if not timeseries_widget or not timeseries_widget.get("token"):
                raise AdapterError(
                    "Unofficial Google Trends explore response did not include a TIMESERIES widget.",
                    provider=self.PROVIDER_NAME,
                    code="unavailable_data",
                    status_code=502,
                )

            multiline_resp = self._request_with_retries(
                client,
                UNOFFICIAL_TRENDS_MULTILINE_URL,
                params={
                    "hl": "en-US",
                    "tz": "-330",
                    "req": json.dumps(timeseries_widget["request"]),
                    "token": timeseries_widget["token"],
                },
            )
            try:
                multiline_json = json.loads(_strip_xssi_prefix(multiline_resp.text))
            except ValueError as exc:
                raise AdapterError(
                    "Invalid JSON received from unofficial Google Trends multiline endpoint.",
                    provider=self.PROVIDER_NAME,
                    code="parse_error",
                    status_code=502,
                ) from exc

            timeline = (multiline_json.get("default") or {}).get("timelineData") or []
            return self._build_results_from_timeline(
                request=request,
                geo=geo,
                timeline=timeline,
                source_type=SearchSourceType.GOOGLE_TRENDS_UNOFFICIAL.value,
                provenance=(
                    f"Unofficial Google Trends Web Endpoint (geo={geo}; timeframe={request.timeframe}; "
                    "0-100 relative index; NOT an official Google API)"
                ),
                is_official_api=False,
            )
        finally:
            if owns_client:
                client.close()

    def _fetch_serpapi(self, request: GoogleTrendsRequest) -> list[GoogleTrendsKeywordResult]:
        """Fetch 0-100 relative interest via third-party SerpApi Google Trends engine."""
        api_key = self.settings.google_trends_api_key.strip()
        if not api_key:
            raise AdapterError(
                "GOOGLE_TRENDS_API_KEY is required when GOOGLE_TRENDS_PROVIDER=serpapi.",
                provider=self.PROVIDER_NAME,
                code="missing_credentials",
                status_code=503,
            )

        geo = request.geo or self.settings.google_trends_geo
        owns_client = self._http_client is None
        client = self._client_ctx()
        try:
            resp = self._request_with_retries(
                client,
                SERPAPI_SEARCH_URL,
                params={
                    "engine": "google_trends",
                    "q": ",".join(request.keywords),
                    "geo": geo,
                    "data_type": "TIMESERIES",
                    "api_key": api_key,
                },
            )
            data = resp.json()
            timeline = ((data.get("interest_over_time") or {}).get("timeline_data")) or []
            results: list[GoogleTrendsKeywordResult] = []
            for idx, kw in enumerate(request.keywords):
                series: list[TrendsDataPoint] = []
                for point in timeline:
                    period = _epoch_to_period(point.get("timestamp")) or str(
                        point.get("date") or ""
                    )
                    values = point.get("values") or []
                    val_obj = values[idx] if idx < len(values) else {}
                    rel = _to_interest_decimal(val_obj.get("extracted_value"))
                    if period:
                        series.append(
                            TrendsDataPoint(
                                search_period=period,
                                relative_interest=rel,
                                is_partial=point.get("partial_data"),
                            )
                        )
                results.append(
                    self._summarize_series(
                        keyword=kw,
                        geo=geo,
                        timeframe=request.timeframe,
                        series=series,
                        source_type=SearchSourceType.GOOGLE_TRENDS_UNOFFICIAL.value,
                        provenance=(
                            f"SerpApi Google Trends Engine (geo={geo}; timeframe={request.timeframe}; "
                            "0-100 relative index; third-party provider, NOT official Google API)"
                        ),
                        is_official_api=False,
                    )
                )
            return results
        finally:
            if owns_client:
                client.close()

    def _build_results_from_timeline(
        self,
        *,
        request: GoogleTrendsRequest,
        geo: str,
        timeline: list[dict[str, Any]],
        source_type: str,
        provenance: str,
        is_official_api: bool,
    ) -> list[GoogleTrendsKeywordResult]:
        results: list[GoogleTrendsKeywordResult] = []
        for idx, kw in enumerate(request.keywords):
            series: list[TrendsDataPoint] = []
            for point in timeline:
                period = _epoch_to_period(point.get("time")) or str(
                    point.get("formattedAxisTime") or ""
                )
                has_data = point.get("hasData")
                values = point.get("value") or []
                raw_val = None
                if (has_data is None or (idx < len(has_data) and has_data[idx])) and idx < len(
                    values
                ):
                    raw_val = values[idx]
                if period:
                    series.append(
                        TrendsDataPoint(
                            search_period=period,
                            relative_interest=_to_interest_decimal(raw_val),
                            is_partial=point.get("isPartial"),
                        )
                    )
            results.append(
                self._summarize_series(
                    keyword=kw,
                    geo=geo,
                    timeframe=request.timeframe,
                    series=series,
                    source_type=source_type,
                    provenance=provenance,
                    is_official_api=is_official_api,
                )
            )
        return results

    @staticmethod
    def _summarize_series(
        *,
        keyword: str,
        geo: str,
        timeframe: str,
        series: list[TrendsDataPoint],
        source_type: str,
        provenance: str,
        is_official_api: bool,
    ) -> GoogleTrendsKeywordResult:
        non_null = [pt.relative_interest for pt in series if pt.relative_interest is not None]
        latest = non_null[-1] if non_null else None
        avg = (
            (sum(non_null) / Decimal(len(non_null))).quantize(Decimal("0.01"))
            if non_null
            else None
        )
        return GoogleTrendsKeywordResult(
            keyword=keyword,
            geo=geo,
            timeframe=timeframe,
            latest_relative_interest=latest,
            average_relative_interest=avg,
            series=series,
            source_type=source_type,
            provenance=provenance,
            is_official_api=is_official_api,
        )
