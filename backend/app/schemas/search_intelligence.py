"""Pydantic v2 request and response schemas for Module 2 (Search Intelligence API)."""

from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class KeywordCreateRequest(BaseModel):
    keyword: str = Field(..., min_length=2, max_length=255)
    category: str = Field(..., min_length=2, max_length=120)
    description: Optional[str] = Field(default=None, max_length=1000)
    location_id: Optional[int] = Field(default=None, ge=1)
    keyword_type: Optional[str] = Field(default="city_wide", max_length=40)
    search_intent: Optional[str] = Field(default="property_discovery", max_length=50)
    competitor_brand: Optional[str] = Field(default=None, max_length=120)
    target_geo_constant: Optional[str] = Field(default=None, max_length=64)
    language_constant: Optional[str] = Field(default="languageConstants/1000", max_length=64)
    priority: Optional[str] = Field(default="medium", pattern="^(high|medium|low)$")
    is_active: bool = Field(default=True)


class KeywordUpdateRequest(BaseModel):
    keyword: Optional[str] = Field(default=None, min_length=2, max_length=255)
    category: Optional[str] = Field(default=None, min_length=2, max_length=120)
    description: Optional[str] = Field(default=None, max_length=1000)
    location_id: Optional[int] = Field(default=None, ge=1)
    keyword_type: Optional[str] = Field(default=None, max_length=40)
    search_intent: Optional[str] = Field(default=None, max_length=50)
    competitor_brand: Optional[str] = Field(default=None, max_length=120)
    priority: Optional[str] = Field(default=None, pattern="^(high|medium|low)$")
    is_active: Optional[bool] = None


class KeywordRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    keyword: str
    normalized_keyword: str
    category: str
    description: Optional[str] = None
    location_id: Optional[int] = None
    location_name: Optional[str] = None
    keyword_type: str = "city_wide"
    search_intent: str = "property_discovery"
    competitor_brand: Optional[str] = None
    target_geo_constant: Optional[str] = None
    language_constant: str = "languageConstants/1000"
    priority: str = "medium"
    collection_status: str = "pending"
    is_close_variant: bool = False
    canonical_keyword: Optional[str] = None
    is_active: bool
    metric_count: int = 0
    latest_search_volume: Optional[int] = None
    avg_monthly_searches: Optional[float] = None
    observed_period_growth_pct: Optional[float] = None
    latest_competition_level: Optional[str] = None
    latest_trend_interest: Optional[Decimal] = None
    latest_trend_direction: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class PaginatedKeywordsResponse(BaseModel):
    items: list[KeywordRead]
    total: int
    page: int
    page_size: int
    total_pages: int


class KeywordMetricRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    keyword_id: int
    keyword: str
    category: str
    location_id: Optional[int] = None
    location_name: Optional[str] = None
    research_run_id: Optional[int] = None
    search_period: str
    average_monthly_searches: Optional[int] = None
    google_reported_avg_searches: Optional[int] = None
    competition_level: Optional[str] = None
    competition_index: Optional[Decimal] = None
    low_top_of_page_bid_micros: Optional[int] = None
    high_top_of_page_bid_micros: Optional[int] = None
    currency_code: Optional[str] = None
    geo_scope: Optional[str] = None
    geo_target_constant: Optional[str] = None
    language_constant: Optional[str] = None
    search_network: Optional[str] = None
    is_snapshot_estimate: bool = True
    trend_interest: Optional[Decimal] = None
    source_type: str
    provenance: str
    collected_at: datetime
    created_at: datetime


class PaginatedMetricsResponse(BaseModel):
    items: list[KeywordMetricRead]
    total: int
    page: int
    page_size: int
    total_pages: int


class KeywordTrendAnalysisRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    keyword_id: int
    location_id: Optional[int] = None
    location_name: Optional[str] = None
    research_run_id: Optional[int] = None
    analysis_period: str
    demand_summary: str
    trend_direction: str
    opportunity_score: Optional[Decimal] = None
    confidence_score: Optional[Decimal] = None
    analysis_model: Optional[str] = None
    generated_at: datetime


class KeywordDetailResponse(KeywordRead):
    recent_metrics: list[KeywordMetricRead] = Field(default_factory=list)
    trend_analyses: list[KeywordTrendAnalysisRead] = Field(default_factory=list)


class SearchLocationSummaryRead(BaseModel):
    location_id: int
    location_name: str
    district: Optional[str] = None
    corridor: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    tracked_keyword_count: int
    metric_record_count: int
    distinct_periods: list[str] = Field(default_factory=list)
    max_monthly_searches: Optional[int] = None
    mean_monthly_searches: Optional[Decimal] = None
    mean_trend_interest: Optional[Decimal] = None
    rising_keyword_count: int
    declining_keyword_count: int
    stable_keyword_count: int
    insufficient_keyword_count: int
    trend_direction: str
    opportunity_score: Optional[Decimal] = None
    confidence_score: Decimal
    score_explanation: str
    top_keywords: list[str] = Field(default_factory=list)


class KeywordResearchRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trigger_type: str
    execution_status: str
    source_types: Optional[list[str]] = None
    started_at: datetime
    completed_at: Optional[datetime] = None
    total_keywords: int
    total_locations: int
    total_metrics_collected: int
    error_message: Optional[str] = None
    idempotency_key: Optional[str] = None
    created_at: datetime


class PaginatedRunsResponse(BaseModel):
    items: list[KeywordResearchRunRead]
    total: int
    page: int
    page_size: int
    total_pages: int


class SearchResearchStartRequest(BaseModel):
    trigger_type: str = Field(default="manual", pattern="^(manual|scheduled|n8n_webhook)$")
    location_names: Optional[list[str]] = None
    keyword_ids: Optional[list[int]] = None
    categories: Optional[list[str]] = None
    include_google_ads: bool = Field(default=True)
    include_google_trends: bool = Field(default=True)
    include_keyword_ideas: bool = Field(default=False)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)
    background: bool = Field(default=True)


class SearchReportRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    research_run_id: Optional[int] = None
    report_title: str
    report_period: str
    executive_summary: str
    key_findings: Optional[dict[str, Any]] = None
    recommendations: Optional[list[str]] = None
    confidence_score: Optional[Decimal] = None
    analysis_model: Optional[str] = None
    generated_at: datetime


class PaginatedReportsResponse(BaseModel):
    items: list[SearchReportRead]
    total: int
    page: int
    page_size: int
    total_pages: int


class SearchSummaryResponse(BaseModel):
    total_keywords: int
    active_keywords: int
    monitored_locations_count: int
    total_metrics_collected: int
    high_interest_keywords_count: int
    latest_research_run: Optional[KeywordResearchRunRead] = None
    latest_report: Optional[SearchReportRead] = None
    source_breakdown: dict[str, int] = Field(default_factory=dict)


class SearchAnalysisRunRequest(BaseModel):
    research_run_id: Optional[int] = Field(default=None, ge=1)
    analysis_period: Optional[str] = Field(default=None, max_length=50)
    location_names: Optional[list[str]] = None
    keyword_ids: Optional[list[int]] = None
    report_title: Optional[str] = Field(default=None, max_length=300)


class TokenUsageRead(BaseModel):
    model: Optional[str] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    total_tokens: Optional[int] = None


class SearchAnalysisRunResponse(BaseModel):
    status: str
    report_id: int
    report_title: str
    report_period: str
    confidence_score: Optional[Decimal] = None
    analysis_model: Optional[str] = None
    keyword_analyses_saved: int
    keyword_analyses_updated: int
    token_usage: Optional[TokenUsageRead] = None


# ---------------------------------------------------------------------------
# Google Ads REST API v26 Status & Direct Keyword Research Schemas
# ---------------------------------------------------------------------------


class GoogleAdsStatusResponse(BaseModel):
    configured: bool
    api_version: str
    customer_id_masked: Optional[str] = None
    developer_token_configured: bool
    mcc_login_customer_id_configured: bool
    access_token_cached: bool
    access_token_expires_in_seconds: Optional[int] = None
    read_only_mode: bool = True


class MonthlySearchVolumeRead(BaseModel):
    year: int
    month: int
    search_period: str
    monthly_searches: Optional[int] = None


class GoogleAdsKeywordResultRead(BaseModel):
    keyword: str
    close_variants: list[str] = Field(default_factory=list)
    average_monthly_searches: Optional[int] = None
    competition_level: Optional[str] = None
    competition_index: Optional[Decimal] = None
    low_top_of_page_bid_micros: Optional[int] = None
    high_top_of_page_bid_micros: Optional[int] = None
    monthly_volumes: list[MonthlySearchVolumeRead] = Field(default_factory=list)
    source_type: str
    provenance: str


class GoogleAdsKeywordIdeasRequest(BaseModel):
    keywords: list[str] = Field(..., min_length=1, max_length=20)
    location_id: Optional[int] = Field(
        default=None,
        ge=1,
        description="Optional monitored Chennai location ID to resolve geo target & persist against.",
    )
    geo_target_constants: Optional[list[str]] = Field(
        default=None,
        description="Override Google Ads geo target constants (defaults to location geo or Chennai).",
    )
    language_constant: str = Field(default="languageConstants/1000")
    keyword_plan_network: str = Field(default="GOOGLE_SEARCH")
    include_adult_keywords: bool = Field(default=False)
    page_size: int = Field(default=25, ge=1, le=1000)
    page_token: Optional[str] = None
    max_pages: int = Field(default=1, ge=1, le=10)
    persist: bool = Field(
        default=False,
        description="When true, persist returned keyword ideas and monthly metrics into PostgreSQL.",
    )


class GoogleAdsKeywordIdeasResponse(BaseModel):
    items: list[GoogleAdsKeywordResultRead]
    next_page_token: Optional[str] = None
    total_returned: int
    geo_target_constants: list[str]
    keyword_created: Optional[bool] = None
    keywords_created: int = 0
    metrics_saved: int = 0
    duplicates_skipped: int = 0
    research_run_id: Optional[int] = None


class GoogleAdsHistoricalMetricsRequest(BaseModel):
    keywords: list[str] = Field(..., min_length=1, max_length=200)
    location_id: Optional[int] = Field(
        default=None,
        ge=1,
        description="Optional monitored Chennai location ID to resolve geo target & persist against.",
    )
    geo_target_constants: Optional[list[str]] = None
    language_constant: str = Field(default="languageConstants/1000")
    keyword_plan_network: str = Field(default="GOOGLE_SEARCH")
    persist: bool = Field(
        default=False,
        description="When true, persist returned historical metrics into PostgreSQL.",
    )


class GoogleAdsHistoricalMetricsResponse(BaseModel):
    items: list[GoogleAdsKeywordResultRead]
    total_returned: int
    geo_target_constants: list[str]
    keyword_created: Optional[bool] = None
    keywords_created: int = 0
    metrics_saved: int = 0
    duplicates_skipped: int = 0
    research_run_id: Optional[int] = None
