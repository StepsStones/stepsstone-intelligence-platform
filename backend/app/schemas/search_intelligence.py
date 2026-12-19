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
    is_active: bool = Field(default=True)


class KeywordUpdateRequest(BaseModel):
    keyword: Optional[str] = Field(default=None, min_length=2, max_length=255)
    category: Optional[str] = Field(default=None, min_length=2, max_length=120)
    description: Optional[str] = Field(default=None, max_length=1000)
    location_id: Optional[int] = Field(default=None, ge=1)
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
    is_active: bool
    metric_count: int = 0
    latest_search_volume: Optional[int] = None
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
    location_id: int
    location_name: str
    research_run_id: Optional[int] = None
    search_period: str
    average_monthly_searches: Optional[int] = None
    competition_level: Optional[str] = None
    competition_index: Optional[Decimal] = None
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
