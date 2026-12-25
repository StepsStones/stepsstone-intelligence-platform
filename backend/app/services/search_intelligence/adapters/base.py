"""Typed schemas, exceptions, and replaceable base interfaces for search data adapters."""

from abc import ABC, abstractmethod
from decimal import Decimal
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.models.search_enums import SearchSourceType


class AdapterError(Exception):
    """Typed exception raised by external search data adapters without leaking secrets."""

    def __init__(
        self,
        message: str,
        *,
        provider: str,
        code: str = "adapter_error",
        status_code: int = 502,
        retryable: bool = False,
    ):
        super().__init__(message)
        self.message = message
        self.provider = provider
        self.code = code
        self.status_code = status_code
        self.retryable = retryable


class MonthlySearchVolume(BaseModel):
    """Single month breakdown from Google Ads historical search metrics."""

    year: int
    month: int
    search_period: str
    monthly_searches: Optional[int] = None


class GoogleAdsKeywordRequest(BaseModel):
    """Typed request for Google Ads KeywordPlanIdeaService."""

    keywords: list[str] = Field(..., min_length=1, max_length=200)
    geo_target_constants: list[str] = Field(
        default_factory=lambda: ["geoTargetConstants/2356"],
        description="Google Ads geo target resource names (default 2356 = India; Chennai = 1007809).",
    )
    language_constant: str = Field(default="languageConstants/1000")
    keyword_plan_network: str = Field(default="GOOGLE_SEARCH")
    include_adult_keywords: bool = Field(default=False)
    page_size: int = Field(default=100, ge=1, le=10000)
    page_token: Optional[str] = Field(
        default=None,
        description="Optional nextPageToken from a previous generateKeywordIdeas response.",
    )
    max_pages: int = Field(
        default=1,
        ge=1,
        le=20,
        description="Maximum pages to follow when paginating generateKeywordIdeas.",
    )


class GoogleAdsKeywordMetricResult(BaseModel):
    """Normalized Google Ads Keyword Planner result preserving raw fields and provenance."""

    keyword: str
    close_variants: list[str] = Field(default_factory=list)
    average_monthly_searches: Optional[int] = None
    competition_level: Optional[str] = None
    competition_index: Optional[Decimal] = None
    low_top_of_page_bid_micros: Optional[int] = None
    high_top_of_page_bid_micros: Optional[int] = None
    monthly_volumes: list[MonthlySearchVolume] = Field(default_factory=list)
    source_type: str = Field(default=SearchSourceType.GOOGLE_ADS_API.value)
    provenance: str
    raw_payload: Optional[dict[str, Any]] = None


class GoogleTrendsRequest(BaseModel):
    """Typed request for relative search-interest queries."""

    keywords: list[str] = Field(..., min_length=1, max_length=5)
    geo: str = Field(default="IN-TN", description="ISO-3166-2 region code (e.g., IN-TN).")
    timeframe: str = Field(default="today 12-m")


class TrendsDataPoint(BaseModel):
    """Single normalized 0-100 relative interest point (NOT absolute search volume)."""

    search_period: str
    relative_interest: Optional[Decimal] = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    is_partial: Optional[bool] = None


class GoogleTrendsKeywordResult(BaseModel):
    """Normalized relative-interest response keeping 0-100 values separate from search volume."""

    keyword: str
    geo: str
    timeframe: str
    latest_relative_interest: Optional[Decimal] = Field(
        default=None, ge=Decimal("0"), le=Decimal("100")
    )
    average_relative_interest: Optional[Decimal] = Field(
        default=None, ge=Decimal("0"), le=Decimal("100")
    )
    series: list[TrendsDataPoint] = Field(default_factory=list)
    source_type: str
    provenance: str
    is_official_api: bool
    note: str = Field(
        default="Normalized 0-100 relative interest within query window; not absolute search volume."
    )


class BaseKeywordPlannerAdapter(ABC):
    """Abstract interface for keyword planner / absolute search-volume adapters."""

    @abstractmethod
    def generate_keyword_ideas(
        self, request: GoogleAdsKeywordRequest
    ) -> list[GoogleAdsKeywordMetricResult]:
        """Retrieve keyword ideas and available search-volume/competition metrics."""

    @abstractmethod
    def get_historical_metrics(
        self, request: GoogleAdsKeywordRequest
    ) -> list[GoogleAdsKeywordMetricResult]:
        """Retrieve historical metrics for an explicit list of seed keywords."""


class BaseTrendsAdapter(ABC):
    """Abstract replaceable interface for search-trend interest adapters."""

    @abstractmethod
    def fetch_interest_over_time(
        self, request: GoogleTrendsRequest
    ) -> list[GoogleTrendsKeywordResult]:
        """Retrieve normalized relative-interest series for keywords."""
