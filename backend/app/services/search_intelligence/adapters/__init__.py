"""Replaceable external search data source adapters (Google Ads & Google Trends)."""

from app.services.search_intelligence.adapters.base import (
    AdapterError,
    BaseKeywordPlannerAdapter,
    BaseTrendsAdapter,
    GoogleAdsKeywordMetricResult,
    GoogleAdsKeywordRequest,
    GoogleTrendsKeywordResult,
    GoogleTrendsRequest,
    MonthlySearchVolume,
    TrendsDataPoint,
)
from app.services.search_intelligence.adapters.google_ads_adapter import GoogleAdsAdapter
from app.services.search_intelligence.adapters.google_trends_adapter import GoogleTrendsAdapter

__all__ = [
    "AdapterError",
    "BaseKeywordPlannerAdapter",
    "BaseTrendsAdapter",
    "GoogleAdsAdapter",
    "GoogleAdsKeywordMetricResult",
    "GoogleAdsKeywordRequest",
    "GoogleTrendsAdapter",
    "GoogleTrendsKeywordResult",
    "GoogleTrendsRequest",
    "MonthlySearchVolume",
    "TrendsDataPoint",
]
