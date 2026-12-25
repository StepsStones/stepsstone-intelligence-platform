"""Official Google Ads REST API adapter (KeywordPlanIdeaService) using httpx.

Note on Python 3.15 compatibility:
On Python 3.15, installing `google-ads` via pip backtracks due to grpcio/protobuf
resolver constraints down to `google-ads==22.0.0` (which targets legacy/retired API
versions). Using the official Google Ads REST API (`v26`) with standard OAuth 2.0
refresh-token authentication over `httpx` avoids fragile gRPC backtracking while
remaining 100% aligned with documented Google Ads API endpoints and headers.
"""

import hashlib
import logging
import threading
import time
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

import httpx

from app.core.config import Settings, get_settings
from app.models.search_enums import SearchSourceType
from app.services.search_intelligence.adapters.base import (
    AdapterError,
    BaseKeywordPlannerAdapter,
    GoogleAdsKeywordMetricResult,
    GoogleAdsKeywordRequest,
    MonthlySearchVolume,
)

logger = logging.getLogger(__name__)

OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_ADS_REST_BASE = "https://googleads.googleapis.com"
TOKEN_REFRESH_BUFFER_SECONDS = 30.0
MAX_RETRY_AFTER_SECONDS = 10.0

_TOKEN_CACHE_LOCK = threading.Lock()
_SHARED_TOKEN_CACHE: dict[str, tuple[str, float]] = {}

MONTH_MAP: dict[str, int] = {
    "JANUARY": 1,
    "FEBRUARY": 2,
    "MARCH": 3,
    "APRIL": 4,
    "MAY": 5,
    "JUNE": 6,
    "JULY": 7,
    "AUGUST": 8,
    "SEPTEMBER": 9,
    "OCTOBER": 10,
    "NOVEMBER": 11,
    "DECEMBER": 12,
}


def _safe_int(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _safe_decimal(value: Any) -> Optional[Decimal]:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _parse_month(value: Any) -> Optional[int]:
    if isinstance(value, int) and 1 <= value <= 12:
        return value
    if isinstance(value, str):
        upper = value.strip().upper()
        if upper in MONTH_MAP:
            return MONTH_MAP[upper]
        if upper.isdigit():
            num = int(upper)
            if 1 <= num <= 12:
                return num
    return None


class GoogleAdsAdapter(BaseKeywordPlannerAdapter):
    """Official Google Ads REST API v26 adapter for KeywordPlanIdeaService.

    Strictly read-only: only calls generateKeywordIdeas and
    generateKeywordHistoricalMetrics. Never creates, modifies, or deletes campaigns.
    """

    PROVIDER_NAME = "google_ads_api"

    def __init__(
        self,
        settings: Optional[Settings] = None,
        http_client: Optional[httpx.Client] = None,
    ):
        self.settings = settings or get_settings()
        self._http_client = http_client
        self._cached_access_token: Optional[str] = None
        self._token_expires_at: float = 0.0

    def _token_cache_key(self) -> str:
        """Compute non-reversible cache key for shared OAuth token reuse."""
        raw = f"{self.settings.google_ads_client_id.strip()}:{self.settings.google_ads_refresh_token.strip()}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _read_cached_token(self, now: float) -> Optional[str]:
        if self._cached_access_token and now < (self._token_expires_at - TOKEN_REFRESH_BUFFER_SECONDS):
            return self._cached_access_token
        if self._http_client is not None:
            return None
        key = self._token_cache_key()
        with _TOKEN_CACHE_LOCK:
            entry = _SHARED_TOKEN_CACHE.get(key)
            if entry:
                token, expires_at = entry
                if now < (expires_at - TOKEN_REFRESH_BUFFER_SECONDS):
                    self._cached_access_token = token
                    self._token_expires_at = expires_at
                    return token
        return None

    def _store_cached_token(self, token: str, expires_at: float) -> None:
        self._cached_access_token = token
        self._token_expires_at = expires_at
        if self._http_client is not None:
            return
        key = self._token_cache_key()
        with _TOKEN_CACHE_LOCK:
            _SHARED_TOKEN_CACHE[key] = (token, expires_at)

    def _invalidate_cached_token(self) -> None:
        self._cached_access_token = None
        self._token_expires_at = 0.0
        if self._http_client is not None:
            return
        key = self._token_cache_key()
        with _TOKEN_CACHE_LOCK:
            _SHARED_TOKEN_CACHE.pop(key, None)

    def get_connection_status(self) -> dict[str, Any]:
        """Return non-secret Google Ads configuration and token-cache status."""
        now = time.monotonic()
        cached_token = self._read_cached_token(now)
        token_ttl = max(0, int(self._token_expires_at - now)) if cached_token else 0
        customer_id = self.settings.normalized_google_ads_customer_id
        masked_customer = (
            f"***{customer_id[-4:]}" if len(customer_id) >= 4 else ("configured" if customer_id else None)
        )
        return {
            "configured": self.settings.google_ads_configured,
            "api_version": self.settings.google_ads_api_version,
            "customer_id_masked": masked_customer,
            "developer_token_configured": self.settings.google_ads_has_developer_token,
            "mcc_login_customer_id_configured": self.settings.google_ads_has_login_customer_id,
            "access_token_cached": bool(cached_token),
            "access_token_expires_in_seconds": token_ttl if cached_token else None,
            "read_only_mode": True,
        }

    def _redact(self, text: str) -> str:
        """Scrub configured secrets from any message before logging or raising."""
        sanitized = text
        for secret in (
            self.settings.google_ads_developer_token,
            self.settings.google_ads_client_secret,
            self.settings.google_ads_refresh_token,
            self._cached_access_token or "",
        ):
            if secret and len(secret) > 3:
                sanitized = sanitized.replace(secret, "[REDACTED]")
        return sanitized

    def _require_configured(self) -> None:
        if not self.settings.google_ads_configured:
            raise AdapterError(
                "Google Ads API credentials are not fully configured in environment settings.",
                provider=self.PROVIDER_NAME,
                code="missing_credentials",
                status_code=503,
            )

    def _client_ctx(self) -> httpx.Client:
        if self._http_client is not None:
            return self._http_client
        return httpx.Client(timeout=float(self.settings.google_ads_timeout_seconds))

    def _get_access_token_with_meta(self, client: httpx.Client) -> tuple[str, bool]:
        now = time.monotonic()
        cached = self._read_cached_token(now)
        if cached:
            return cached, True

        logger.info("Refreshing Google Ads OAuth 2.0 access token via refresh token")
        try:
            resp = client.post(
                OAUTH_TOKEN_URL,
                data={
                    "client_id": self.settings.google_ads_client_id.strip(),
                    "client_secret": self.settings.google_ads_client_secret.strip(),
                    "refresh_token": self.settings.google_ads_refresh_token.strip(),
                    "grant_type": "refresh_token",
                },
            )
        except httpx.TimeoutException as exc:
            raise AdapterError(
                "Timed out while authenticating with Google OAuth 2.0.",
                provider=self.PROVIDER_NAME,
                code="timeout_error",
                status_code=504,
                retryable=True,
            ) from exc
        except httpx.RequestError as exc:
            raise AdapterError(
                self._redact(f"Network error during Google OAuth 2.0 token exchange: {exc}"),
                provider=self.PROVIDER_NAME,
                code="network_error",
                status_code=504,
                retryable=True,
            ) from exc

        if resp.status_code in (400, 401, 403):
            err_detail = self._extract_error_detail(resp)
            raise AdapterError(
                f"Google OAuth 2.0 authentication failed ({resp.status_code}): {err_detail}",
                provider=self.PROVIDER_NAME,
                code="authentication_error",
                status_code=401,
            )
        if resp.status_code >= 500:
            raise AdapterError(
                f"Google OAuth 2.0 service unavailable ({resp.status_code}).",
                provider=self.PROVIDER_NAME,
                code="oauth_upstream_error",
                status_code=502,
                retryable=True,
            )

        data = resp.json()
        access_token = data.get("access_token")
        if not access_token:
            raise AdapterError(
                "Google OAuth 2.0 response did not contain an access_token.",
                provider=self.PROVIDER_NAME,
                code="authentication_error",
                status_code=401,
            )

        expires_in = _safe_int(data.get("expires_in")) or 3600
        self._store_cached_token(access_token, now + expires_in)
        logger.info("Google Ads OAuth 2.0 access token cached (expires_in=%ds)", expires_in)
        return access_token, False

    def _get_access_token(self, client: httpx.Client) -> str:
        token, _ = self._get_access_token_with_meta(client)
        return token

    def _extract_error_detail(self, resp: httpx.Response) -> str:
        try:
            payload = resp.json()
        except ValueError:
            return self._redact(resp.text[:300])

        if isinstance(payload, dict):
            if "error_description" in payload:
                return self._redact(str(payload["error_description"]))
            err = payload.get("error")
            if isinstance(err, dict):
                status_name = err.get("status", "")
                msg = err.get("message", "")
                return self._redact(f"{status_name}: {msg}".strip(": "))
            if err:
                return self._redact(str(err))
        return self._redact(resp.text[:300])

    def _build_headers(self, access_token: str) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        }
        dev_token = self.settings.google_ads_developer_token.strip()
        if dev_token:
            headers["developer-token"] = dev_token
        login_id = self.settings.normalized_google_ads_login_customer_id
        if login_id:
            headers["login-customer-id"] = login_id
        return headers

    def _compute_backoff(self, attempt: int, resp: Optional[httpx.Response] = None) -> float:
        if resp is not None:
            retry_after = resp.headers.get("Retry-After")
            if retry_after:
                try:
                    return min(MAX_RETRY_AFTER_SECONDS, max(0.25, float(retry_after)))
                except ValueError:
                    pass
        return min(4.0, 0.5 * (2**attempt))

    def _post_with_retries(
        self,
        url: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        self._require_configured()
        attempts = max(1, self.settings.google_ads_max_retries + 1)
        refreshed_on_401 = False

        owns_client = self._http_client is None
        client = self._client_ctx()
        try:
            last_error: Optional[AdapterError] = None
            attempt = 0
            while attempt < attempts:
                used_cached_token = False
                try:
                    token, used_cached_token = self._get_access_token_with_meta(client)
                    resp = client.post(
                        url,
                        headers=self._build_headers(token),
                        json=payload,
                    )
                except AdapterError as exc:
                    last_error = exc
                    if not exc.retryable or attempt + 1 >= attempts:
                        raise
                    time.sleep(self._compute_backoff(attempt))
                    attempt += 1
                    continue
                except httpx.TimeoutException as exc:
                    last_error = AdapterError(
                        "Google Ads API request timed out.",
                        provider=self.PROVIDER_NAME,
                        code="timeout_error",
                        status_code=504,
                        retryable=True,
                    )
                    if attempt + 1 >= attempts:
                        raise last_error from exc
                    time.sleep(self._compute_backoff(attempt))
                    attempt += 1
                    continue
                except httpx.RequestError as exc:
                    last_error = AdapterError(
                        self._redact(f"Google Ads API network failure: {exc}"),
                        provider=self.PROVIDER_NAME,
                        code="network_error",
                        status_code=504,
                        retryable=True,
                    )
                    if attempt + 1 >= attempts:
                        raise last_error from exc
                    time.sleep(self._compute_backoff(attempt))
                    attempt += 1
                    continue

                if resp.status_code == 200:
                    return resp.json()

                detail = self._extract_error_detail(resp)
                if resp.status_code == 401:
                    self._invalidate_cached_token()
                    if used_cached_token and not refreshed_on_401:
                        refreshed_on_401 = True
                        logger.info("Google Ads API returned 401 for cached token; refreshing and retrying once")
                        continue
                    raise AdapterError(
                        f"Google Ads API authentication failed: {detail}",
                        provider=self.PROVIDER_NAME,
                        code="authentication_error",
                        status_code=401,
                    )
                if resp.status_code == 403:
                    raise AdapterError(
                        f"Google Ads API permission denied: {detail}",
                        provider=self.PROVIDER_NAME,
                        code="permission_denied",
                        status_code=403,
                    )
                if resp.status_code == 429:
                    last_error = AdapterError(
                        f"Google Ads API quota or rate limit exceeded: {detail}",
                        provider=self.PROVIDER_NAME,
                        code="quota_exceeded",
                        status_code=429,
                        retryable=True,
                    )
                    if attempt + 1 >= attempts:
                        raise last_error
                    wait_s = self._compute_backoff(attempt, resp)
                    logger.warning("Google Ads API rate-limited (429); retrying in %.2fs", wait_s)
                    time.sleep(wait_s)
                    attempt += 1
                    continue
                if resp.status_code >= 500:
                    last_error = AdapterError(
                        f"Google Ads API server error ({resp.status_code}): {detail}",
                        provider=self.PROVIDER_NAME,
                        code="upstream_error",
                        status_code=502,
                        retryable=True,
                    )
                    if attempt + 1 >= attempts:
                        raise last_error
                    time.sleep(self._compute_backoff(attempt))
                    attempt += 1
                    continue

                raise AdapterError(
                    f"Google Ads API rejected request ({resp.status_code}): {detail}",
                    provider=self.PROVIDER_NAME,
                    code="bad_request",
                    status_code=400,
                )

            assert last_error is not None
            raise last_error
        finally:
            if owns_client:
                client.close()

    def _parse_metric_block(
        self,
        keyword_text: str,
        metrics: Optional[dict[str, Any]],
        *,
        method: str,
        request: GoogleAdsKeywordRequest,
        close_variants: Optional[list[str]] = None,
        raw_item: Optional[dict[str, Any]] = None,
    ) -> GoogleAdsKeywordMetricResult:
        metrics = metrics or {}
        monthly_volumes: list[MonthlySearchVolume] = []
        for mv in metrics.get("monthlySearchVolumes") or []:
            year = _safe_int(mv.get("year"))
            month = _parse_month(mv.get("month"))
            if year and month:
                monthly_volumes.append(
                    MonthlySearchVolume(
                        year=year,
                        month=month,
                        search_period=f"{year:04d}-{month:02d}",
                        monthly_searches=_safe_int(mv.get("monthlySearches")),
                    )
                )

        comp_level = metrics.get("competition")
        if comp_level in ("UNSPECIFIED", "UNKNOWN", "", None):
            comp_level = None

        provenance = (
            f"Google Ads REST API {self.settings.google_ads_api_version} "
            f"(KeywordPlanIdeaService.{method}; geo={','.join(request.geo_target_constants)}; "
            f"lang={request.language_constant})"
        )

        return GoogleAdsKeywordMetricResult(
            keyword=keyword_text,
            close_variants=close_variants or [],
            average_monthly_searches=_safe_int(metrics.get("avgMonthlySearches")),
            competition_level=comp_level,
            competition_index=_safe_decimal(metrics.get("competitionIndex")),
            low_top_of_page_bid_micros=_safe_int(metrics.get("lowTopOfPageBidMicros")),
            high_top_of_page_bid_micros=_safe_int(metrics.get("highTopOfPageBidMicros")),
            monthly_volumes=monthly_volumes,
            source_type=SearchSourceType.GOOGLE_ADS_API.value,
            provenance=provenance,
            raw_payload=raw_item,
        )

    def generate_keyword_ideas_page(
        self, request: GoogleAdsKeywordRequest
    ) -> tuple[list[GoogleAdsKeywordMetricResult], Optional[str]]:
        """Call KeywordPlanIdeaService:generateKeywordIdeas for a single page."""
        customer_id = self.settings.normalized_google_ads_customer_id
        version = self.settings.google_ads_api_version
        url = f"{GOOGLE_ADS_REST_BASE}/{version}/customers/{customer_id}:generateKeywordIdeas"

        body: dict[str, Any] = {
            "language": request.language_constant,
            "geoTargetConstants": request.geo_target_constants,
            "keywordPlanNetwork": request.keyword_plan_network,
            "includeAdultKeywords": request.include_adult_keywords,
            "pageSize": request.page_size,
            "keywordSeed": {"keywords": request.keywords},
        }
        if request.page_token:
            body["pageToken"] = request.page_token

        data = self._post_with_retries(url, body)
        results: list[GoogleAdsKeywordMetricResult] = []
        for item in data.get("results") or []:
            kw_text = (item.get("text") or "").strip()
            if not kw_text:
                continue
            results.append(
                self._parse_metric_block(
                    kw_text,
                    item.get("keywordIdeaMetrics"),
                    method="generateKeywordIdeas",
                    request=request,
                    close_variants=list(item.get("closeVariants") or []),
                    raw_item=item,
                )
            )
        next_page_token = data.get("nextPageToken") or None
        return results, next_page_token

    def generate_keyword_ideas(
        self, request: GoogleAdsKeywordRequest
    ) -> list[GoogleAdsKeywordMetricResult]:
        """Call KeywordPlanIdeaService:generateKeywordIdeas via official REST API with pagination."""
        all_results: list[GoogleAdsKeywordMetricResult] = []
        page_token = request.page_token
        pages_fetched = 0
        max_pages = max(1, request.max_pages)

        while pages_fetched < max_pages:
            page_req = request.model_copy(update={"page_token": page_token, "max_pages": 1})
            page_results, next_token = self.generate_keyword_ideas_page(page_req)
            all_results.extend(page_results)
            pages_fetched += 1
            if not next_token:
                break
            page_token = next_token

        return all_results

    def get_historical_metrics(
        self, request: GoogleAdsKeywordRequest
    ) -> list[GoogleAdsKeywordMetricResult]:
        """Call KeywordPlanIdeaService:generateKeywordHistoricalMetrics via official REST API."""
        customer_id = self.settings.normalized_google_ads_customer_id
        version = self.settings.google_ads_api_version
        url = (
            f"{GOOGLE_ADS_REST_BASE}/{version}/customers/{customer_id}"
            ":generateKeywordHistoricalMetrics"
        )

        body: dict[str, Any] = {
            "keywords": request.keywords,
            "language": request.language_constant,
            "geoTargetConstants": request.geo_target_constants,
            "keywordPlanNetwork": request.keyword_plan_network,
        }

        data = self._post_with_retries(url, body)
        results: list[GoogleAdsKeywordMetricResult] = []
        for item in data.get("results") or []:
            kw_text = (item.get("text") or "").strip()
            if not kw_text:
                continue
            results.append(
                self._parse_metric_block(
                    kw_text,
                    item.get("keywordMetrics"),
                    method="generateKeywordHistoricalMetrics",
                    request=request,
                    close_variants=list(item.get("closeVariants") or []),
                    raw_item=item,
                )
            )
        return results
