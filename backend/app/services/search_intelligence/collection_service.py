"""Keyword metric collection service coordinating Google Ads and Google Trends adapters."""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.seed_keywords import normalize_keyword
from app.models.infrastructure import MonitoredLocation
from app.models.search_intelligence import KeywordMaster, KeywordMetric
from app.services.search_intelligence.adapters.base import (
    AdapterError,
    BaseKeywordPlannerAdapter,
    BaseTrendsAdapter,
    GoogleAdsKeywordMetricResult,
    GoogleAdsKeywordRequest,
    GoogleTrendsKeywordResult,
    GoogleTrendsRequest,
)
from app.services.search_intelligence.adapters.google_ads_adapter import GoogleAdsAdapter
from app.services.search_intelligence.adapters.google_trends_adapter import GoogleTrendsAdapter

logger = logging.getLogger(__name__)

# Official Google Ads geoTargetConstant resource IDs for Chennai / Tamil Nadu / India.
# Defaults to Chennai (1007809) when a corridor-specific geo constant is unavailable.
DEFAULT_CHENNAI_GEO_TARGET = "geoTargetConstants/1007809"
TAMIL_NADU_GEO_TARGET = "geoTargetConstants/20469"
INDIA_GEO_TARGET = "geoTargetConstants/2356"

LOCATION_GEO_TARGETS: dict[str, str] = {
    "poonamallee": DEFAULT_CHENNAI_GEO_TARGET,
    "sriperumbudur": TAMIL_NADU_GEO_TARGET,
    "oragadam": TAMIL_NADU_GEO_TARGET,
    "chengalpattu": TAMIL_NADU_GEO_TARGET,
    "tambaram": DEFAULT_CHENNAI_GEO_TARGET,
    "ecr": DEFAULT_CHENNAI_GEO_TARGET,
    "omr": DEFAULT_CHENNAI_GEO_TARGET,
    "kattupakkam": DEFAULT_CHENNAI_GEO_TARGET,
    "porur": DEFAULT_CHENNAI_GEO_TARGET,
    "sunguvarchatram": TAMIL_NADU_GEO_TARGET,
    "maraimalai nagar": TAMIL_NADU_GEO_TARGET,
    "guduvanchery": TAMIL_NADU_GEO_TARGET,
}


@dataclass
class ProviderCollectionResult:
    """Outcome summary for a single external provider inside a collection run."""

    provider: str
    status: str  # "completed", "disabled", "failed"
    metrics_saved: int = 0
    duplicates_skipped: int = 0
    error_message: Optional[str] = None


@dataclass
class CollectionExecutionSummary:
    """Combined outcome across enabled external search data providers."""

    total_metrics_saved: int = 0
    total_duplicates_skipped: int = 0
    providers_attempted: list[str] = field(default_factory=list)
    provider_results: list[ProviderCollectionResult] = field(default_factory=list)


def resolve_geo_target_for_location(location: MonitoredLocation) -> str:
    """Return Google Ads geoTargetConstant for a monitored Chennai corridor."""
    return LOCATION_GEO_TARGETS.get(location.normalized_name, DEFAULT_CHENNAI_GEO_TARGET)


def _persist_metric_if_new(
    db: Session,
    *,
    keyword_id: int,
    location_id: Optional[int],
    research_run_id: Optional[int],
    search_period: str,
    average_monthly_searches: Optional[int],
    google_reported_avg_searches: Optional[int] = None,
    competition_level: Optional[str],
    competition_index,
    low_top_of_page_bid_micros: Optional[int] = None,
    high_top_of_page_bid_micros: Optional[int] = None,
    currency_code: Optional[str] = None,
    geo_scope: Optional[str] = None,
    geo_target_constant: Optional[str] = None,
    language_constant: Optional[str] = None,
    search_network: Optional[str] = None,
    is_snapshot_estimate: bool = True,
    trend_interest,
    source_type: str,
    provenance: str,
    collected_at: datetime,
) -> bool:
    """Insert a KeywordMetric unless (keyword_id, location_id, search_period, source_type) exists."""
    loc_filter = (
        KeywordMetric.location_id.is_(None)
        if location_id is None
        else (KeywordMetric.location_id == location_id)
    )
    existing = db.scalar(
        select(KeywordMetric).where(
            KeywordMetric.keyword_id == keyword_id,
            loc_filter,
            KeywordMetric.search_period == search_period,
            KeywordMetric.source_type == source_type,
        )
    )
    if existing is not None:
        updated = False
        if existing.low_top_of_page_bid_micros is None and low_top_of_page_bid_micros is not None:
            existing.low_top_of_page_bid_micros = low_top_of_page_bid_micros
            updated = True
        if existing.high_top_of_page_bid_micros is None and high_top_of_page_bid_micros is not None:
            existing.high_top_of_page_bid_micros = high_top_of_page_bid_micros
            updated = True
        if existing.google_reported_avg_searches is None and google_reported_avg_searches is not None:
            existing.google_reported_avg_searches = google_reported_avg_searches
            updated = True
        if existing.geo_target_constant is None and geo_target_constant is not None:
            existing.geo_target_constant = geo_target_constant
            updated = True
        if existing.language_constant is None and language_constant is not None:
            existing.language_constant = language_constant
            updated = True
        if existing.search_network is None and search_network is not None:
            existing.search_network = search_network
            updated = True
        if existing.currency_code is None and currency_code is not None:
            existing.currency_code = currency_code
            updated = True
        if updated:
            db.flush()
        return False

    db.add(
        KeywordMetric(
            keyword_id=keyword_id,
            location_id=location_id,
            research_run_id=research_run_id,
            search_period=search_period,
            average_monthly_searches=average_monthly_searches,
            google_reported_avg_searches=google_reported_avg_searches,
            competition_level=competition_level,
            competition_index=competition_index,
            low_top_of_page_bid_micros=low_top_of_page_bid_micros,
            high_top_of_page_bid_micros=high_top_of_page_bid_micros,
            currency_code=currency_code,
            geo_scope=geo_scope,
            geo_target_constant=geo_target_constant,
            language_constant=language_constant,
            search_network=search_network,
            is_snapshot_estimate=is_snapshot_estimate,
            trend_interest=trend_interest,
            source_type=source_type,
            provenance=provenance[:255],
            collected_at=collected_at,
        )
    )
    db.flush()
    return True


def persist_google_ads_results(
    db: Session,
    results: list[GoogleAdsKeywordMetricResult],
    *,
    location: Optional[MonitoredLocation],
    research_run_id: Optional[int] = None,
    geo_target_constant: Optional[str] = None,
    language_constant: Optional[str] = None,
    search_network: Optional[str] = None,
    currency_code: Optional[str] = None,
    default_category: str = "Residential Plots",
) -> tuple[int, int, int]:
    """Persist Google Ads results cleanly, preserving city-wide vs corridor scope.

    When location is None, metrics are stored with location_id=None and geo_scope='city_wide'
    so generic Chennai keywords never contaminate a specific corridor.
    Returns (keywords_created, metrics_saved, duplicates_skipped).
    """
    now = datetime.now(timezone.utc)
    existing_kws = {
        kw.normalized_keyword: kw for kw in db.scalars(select(KeywordMaster)).all()
    }
    keywords_created = 0
    saved = 0
    skipped = 0

    for item in results:
        clean_kw = " ".join(item.keyword.strip().split())
        if not clean_kw:
            continue
        norm = normalize_keyword(clean_kw)
        kw_obj = existing_kws.get(norm)
        if kw_obj is None:
            kw_type = "corridor_specific" if location is not None else "city_wide"
            kw_obj = KeywordMaster(
                keyword=clean_kw,
                normalized_keyword=norm,
                category=default_category,
                description=(
                    f"Discovered via Google Ads Keyword Research for {location.name}."
                    if location is not None
                    else "Discovered via Google Ads Keyword Research (city-wide Chennai scope)."
                ),
                location_id=location.id if location is not None else None,
                keyword_type=kw_type,
                is_active=True,
            )
            db.add(kw_obj)
            db.flush()
            existing_kws[norm] = kw_obj
            keywords_created += 1

        # Respect existing city-wide keywords: never attribute them to a specific corridor
        target_loc_id = location.id if (location is not None and kw_obj.location_id is not None) else (
            kw_obj.location_id if kw_obj.location_id is not None else None
        )
        geo_scope = "corridor_specific" if target_loc_id is not None else "city_wide"

        if item.monthly_volumes:
            for mv in item.monthly_volumes:
                inserted = _persist_metric_if_new(
                    db,
                    keyword_id=kw_obj.id,
                    location_id=target_loc_id,
                    research_run_id=research_run_id,
                    search_period=mv.search_period,
                    average_monthly_searches=mv.monthly_searches,
                    google_reported_avg_searches=item.average_monthly_searches,
                    competition_level=item.competition_level,
                    competition_index=item.competition_index,
                    low_top_of_page_bid_micros=item.low_top_of_page_bid_micros,
                    high_top_of_page_bid_micros=item.high_top_of_page_bid_micros,
                    currency_code=currency_code,
                    geo_scope=geo_scope,
                    geo_target_constant=geo_target_constant,
                    language_constant=language_constant,
                    search_network=search_network,
                    is_snapshot_estimate=True,
                    trend_interest=None,
                    source_type=item.source_type,
                    provenance=item.provenance,
                    collected_at=now,
                )
                if inserted:
                    saved += 1
                else:
                    skipped += 1
        else:
            inserted = _persist_metric_if_new(
                db,
                keyword_id=kw_obj.id,
                location_id=target_loc_id,
                research_run_id=research_run_id,
                search_period="rolling_12m",
                average_monthly_searches=item.average_monthly_searches,
                google_reported_avg_searches=item.average_monthly_searches,
                competition_level=item.competition_level,
                competition_index=item.competition_index,
                low_top_of_page_bid_micros=item.low_top_of_page_bid_micros,
                high_top_of_page_bid_micros=item.high_top_of_page_bid_micros,
                currency_code=currency_code,
                geo_scope=geo_scope,
                geo_target_constant=geo_target_constant,
                language_constant=language_constant,
                search_network=search_network,
                is_snapshot_estimate=True,
                trend_interest=None,
                source_type=item.source_type,
                provenance=item.provenance,
                collected_at=now,
            )
            if inserted:
                saved += 1
            else:
                skipped += 1

    return keywords_created, saved, skipped


def _target_keywords_for_location(
    keywords: list[KeywordMaster],
    location: MonitoredLocation,
) -> list[KeywordMaster]:
    """Select location-linked keywords matching this location plus general keywords."""
    return [
        kw
        for kw in keywords
        if kw.location_id is None or kw.location_id == location.id
    ]


class KeywordMetricCollectionService:
    """Collects search metrics via replaceable Google Ads & Trends adapters and persists them."""

    def __init__(
        self,
        *,
        settings: Optional[Settings] = None,
        google_ads_adapter: Optional[BaseKeywordPlannerAdapter] = None,
        google_trends_adapter: Optional[BaseTrendsAdapter] = None,
    ):
        self.settings = settings or get_settings()
        self.google_ads_adapter = google_ads_adapter or GoogleAdsAdapter(settings=self.settings)
        self.google_trends_adapter = google_trends_adapter or GoogleTrendsAdapter(
            settings=self.settings
        )

    def collect_all(
        self,
        db: Session,
        *,
        keywords: list[KeywordMaster],
        locations: list[MonitoredLocation],
        research_run_id: Optional[int] = None,
        include_google_ads: bool = True,
        include_google_trends: bool = True,
        include_keyword_ideas: bool = False,
        language_constant: str = "languageConstants/1000",
    ) -> CollectionExecutionSummary:
        """Execute collection across active keywords and locations without inventing metrics."""
        summary = CollectionExecutionSummary()

        if include_google_ads:
            summary.providers_attempted.append("google_ads_api")
            ads_res = self._collect_from_google_ads(
                db,
                keywords=keywords,
                locations=locations,
                research_run_id=research_run_id,
                include_keyword_ideas=include_keyword_ideas,
                language_constant=language_constant,
            )
            summary.provider_results.append(ads_res)
            summary.total_metrics_saved += ads_res.metrics_saved
            summary.total_duplicates_skipped += ads_res.duplicates_skipped

        if include_google_trends:
            trends_provider = (self.settings.google_trends_provider or "disabled").strip().lower()
            if trends_provider == "disabled":
                summary.provider_results.append(
                    ProviderCollectionResult(
                        provider="google_trends",
                        status="disabled",
                        error_message="Google Trends provider is disabled (GOOGLE_TRENDS_PROVIDER=disabled).",
                    )
                )
            else:
                summary.providers_attempted.append(trends_provider)
                trends_res = self._collect_from_google_trends(
                    db,
                    keywords=keywords,
                    locations=locations,
                    research_run_id=research_run_id,
                )
                summary.provider_results.append(trends_res)
                summary.total_metrics_saved += trends_res.metrics_saved
                summary.total_duplicates_skipped += trends_res.duplicates_skipped

        return summary

    def _collect_from_google_ads(
        self,
        db: Session,
        *,
        keywords: list[KeywordMaster],
        locations: list[MonitoredLocation],
        research_run_id: Optional[int],
        include_keyword_ideas: bool,
        language_constant: str,
    ) -> ProviderCollectionResult:
        saved = 0
        skipped = 0
        now = datetime.now(timezone.utc)
        kw_by_norm = {kw.normalized_keyword: kw for kw in keywords}

        # Group locations by geoTargetConstant so identical geo constants are queried cleanly
        locs_by_geo: dict[str, list[MonitoredLocation]] = {}
        for loc in locations:
            geo = resolve_geo_target_for_location(loc)
            locs_by_geo.setdefault(geo, []).append(loc)

        try:
            for geo_constant, geo_locs in locs_by_geo.items():
                # Collect distinct keywords relevant to this geo group
                seen_kw_ids: set[int] = set()
                group_kws: list[KeywordMaster] = []
                for loc in geo_locs:
                    for kw in _target_keywords_for_location(keywords, loc):
                        if kw.id not in seen_kw_ids:
                            seen_kw_ids.add(kw.id)
                            group_kws.append(kw)

                if not group_kws:
                    continue

                req = GoogleAdsKeywordRequest(
                    keywords=[kw.keyword for kw in group_kws],
                    geo_target_constants=[geo_constant],
                    language_constant=language_constant,
                )
                results: list[GoogleAdsKeywordMetricResult] = (
                    self.google_ads_adapter.get_historical_metrics(req)
                )
                if include_keyword_ideas:
                    idea_seed = GoogleAdsKeywordRequest(
                        keywords=[kw.keyword for kw in group_kws[:20]],
                        geo_target_constants=[geo_constant],
                        language_constant=language_constant,
                    )
                    results.extend(self.google_ads_adapter.generate_keyword_ideas(idea_seed))

                for item in results:
                    matched_kw = kw_by_norm.get(normalize_keyword(item.keyword))
                    if matched_kw is None:
                        continue

                    target_locs = (
                        [loc for loc in geo_locs if loc.id == matched_kw.location_id]
                        if matched_kw.location_id is not None
                        else geo_locs
                    )
                    for loc in target_locs:
                        if item.monthly_volumes:
                            for mv in item.monthly_volumes:
                                inserted = _persist_metric_if_new(
                                    db,
                                    keyword_id=matched_kw.id,
                                    location_id=loc.id,
                                    research_run_id=research_run_id,
                                    search_period=mv.search_period,
                                    average_monthly_searches=mv.monthly_searches,
                                    competition_level=item.competition_level,
                                    competition_index=item.competition_index,
                                    low_top_of_page_bid_micros=item.low_top_of_page_bid_micros,
                                    high_top_of_page_bid_micros=item.high_top_of_page_bid_micros,
                                    trend_interest=None,
                                    source_type=item.source_type,
                                    provenance=item.provenance,
                                    collected_at=now,
                                )
                                if inserted:
                                    saved += 1
                                else:
                                    skipped += 1
                        else:
                            inserted = _persist_metric_if_new(
                                db,
                                keyword_id=matched_kw.id,
                                location_id=loc.id,
                                research_run_id=research_run_id,
                                search_period="rolling_12m",
                                average_monthly_searches=item.average_monthly_searches,
                                competition_level=item.competition_level,
                                competition_index=item.competition_index,
                                low_top_of_page_bid_micros=item.low_top_of_page_bid_micros,
                                high_top_of_page_bid_micros=item.high_top_of_page_bid_micros,
                                trend_interest=None,
                                source_type=item.source_type,
                                provenance=item.provenance,
                                collected_at=now,
                            )
                            if inserted:
                                saved += 1
                            else:
                                skipped += 1

            return ProviderCollectionResult(
                provider="google_ads_api",
                status="completed",
                metrics_saved=saved,
                duplicates_skipped=skipped,
            )
        except AdapterError as exc:
            logger.warning("Google Ads collection failed (%s): %s", exc.code, exc.message)
            return ProviderCollectionResult(
                provider="google_ads_api",
                status="failed",
                metrics_saved=saved,
                duplicates_skipped=skipped,
                error_message=exc.message,
            )

    def _collect_from_google_trends(
        self,
        db: Session,
        *,
        keywords: list[KeywordMaster],
        locations: list[MonitoredLocation],
        research_run_id: Optional[int],
    ) -> ProviderCollectionResult:
        saved = 0
        skipped = 0
        now = datetime.now(timezone.utc)
        kw_by_norm = {kw.normalized_keyword: kw for kw in keywords}

        # Google Trends supports up to 5 comparison keywords per request
        batches = [keywords[i : i + 5] for i in range(0, len(keywords), 5)]
        try:
            for batch in batches:
                req = GoogleTrendsRequest(
                    keywords=[kw.keyword for kw in batch],
                    geo=self.settings.google_trends_geo,
                    timeframe="today 12-m",
                )
                results: list[GoogleTrendsKeywordResult] = (
                    self.google_trends_adapter.fetch_interest_over_time(req)
                )
                for item in results:
                    matched_kw = kw_by_norm.get(normalize_keyword(item.keyword))
                    if matched_kw is None:
                        continue

                    target_locs = (
                        [loc for loc in locations if loc.id == matched_kw.location_id]
                        if matched_kw.location_id is not None
                        else locations
                    )
                    for loc in target_locs:
                        if item.series:
                            for pt in item.series:
                                inserted = _persist_metric_if_new(
                                    db,
                                    keyword_id=matched_kw.id,
                                    location_id=loc.id,
                                    research_run_id=research_run_id,
                                    search_period=pt.search_period,
                                    average_monthly_searches=None,
                                    competition_level=None,
                                    competition_index=None,
                                    trend_interest=pt.relative_interest,
                                    source_type=item.source_type,
                                    provenance=item.provenance,
                                    collected_at=now,
                                )
                                if inserted:
                                    saved += 1
                                else:
                                    skipped += 1
                        else:
                            inserted = _persist_metric_if_new(
                                db,
                                keyword_id=matched_kw.id,
                                location_id=loc.id,
                                research_run_id=research_run_id,
                                search_period=item.timeframe,
                                average_monthly_searches=None,
                                competition_level=None,
                                competition_index=None,
                                trend_interest=item.latest_relative_interest,
                                source_type=item.source_type,
                                provenance=item.provenance,
                                collected_at=now,
                            )
                            if inserted:
                                saved += 1
                            else:
                                skipped += 1

            return ProviderCollectionResult(
                provider="google_trends",
                status="completed",
                metrics_saved=saved,
                duplicates_skipped=skipped,
            )
        except AdapterError as exc:
            if exc.code == "provider_disabled":
                return ProviderCollectionResult(
                    provider="google_trends",
                    status="disabled",
                    error_message=exc.message,
                )
            logger.warning("Google Trends collection failed (%s): %s", exc.code, exc.message)
            return ProviderCollectionResult(
                provider="google_trends",
                status="failed",
                metrics_saved=saved,
                duplicates_skipped=skipped,
                error_message=exc.message,
            )
