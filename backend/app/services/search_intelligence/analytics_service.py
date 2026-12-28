"""Deterministic server-side analytics, insights, batch estimation & CSV export for Module 2."""

import csv
import io
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.infrastructure import MonitoredLocation
from app.models.search_enums import KeywordRunStatus, SearchSourceType, TrendDirection
from app.models.search_intelligence import KeywordMaster, KeywordMetric, KeywordResearchRun
from app.services.search_intelligence.adapters.google_ads_adapter import GoogleAdsAdapter
from app.services.search_intelligence.collection_service import (
    DEFAULT_CHENNAI_GEO_TARGET,
    TAMIL_NADU_GEO_TARGET,
    resolve_geo_target_for_location,
)
from app.services.search_intelligence.opportunity_scoring import aggregate_search_dataset

# Verified initial competitor watchlist for StepsStone Promoters Pvt. Ltd.
DEFAULT_COMPETITOR_BRANDS: list[dict[str, Any]] = [
    {"name": "StepsStone", "is_own_brand": True, "segment": "Plots & Residential"},
    {"name": "Casagrand", "is_own_brand": False, "segment": "Apartments, Villas & Plots"},
    {"name": "G Square", "is_own_brand": False, "segment": "Plotted Developments"},
    {"name": "Radiance Realty", "is_own_brand": False, "segment": "Apartments & Villas"},
    {"name": "LML Homes", "is_own_brand": False, "segment": "Apartments & Villas"},
    {"name": "Harmony", "is_own_brand": False, "segment": "Residential Developments"},
    {"name": "Shriram Properties", "is_own_brand": False, "segment": "Apartments & Plotted"},
    {"name": "TVS Emerald", "is_own_brand": False, "segment": "Apartments & Villas"},
    {"name": "Puravankara", "is_own_brand": False, "segment": "Apartments & Plotted"},
]

# Human-readable names for Google Ads geoTargetConstants used in this platform
GEO_TARGET_NAMES: dict[str, str] = {
    "geoTargetConstants/1007809": "Chennai, Tamil Nadu, India (City Geo)",
    "geoTargetConstants/20469": "Tamil Nadu, India (State Geo)",
    "geoTargetConstants/2356": "India (Country Geo)",
}

# Explicit geographic-scope metadata for the 12 monitored Chennai corridors.
# Note: Google Ads API does not expose standalone city-level geoTargetConstants
# for every suburban corridor; we document the supported target scope honestly.
CORRIDOR_GEO_METADATA: dict[str, dict[str, Any]] = {
    "poonamallee": {"geo_target": DEFAULT_CHENNAI_GEO_TARGET, "scope_label": "Chennai (City Geo) + corridor keywords", "is_direct_geo": False},
    "sriperumbudur": {"geo_target": TAMIL_NADU_GEO_TARGET, "scope_label": "Tamil Nadu (State Geo) + corridor keywords", "is_direct_geo": False},
    "oragadam": {"geo_target": TAMIL_NADU_GEO_TARGET, "scope_label": "Tamil Nadu (State Geo) + corridor keywords", "is_direct_geo": False},
    "chengalpattu": {"geo_target": TAMIL_NADU_GEO_TARGET, "scope_label": "Tamil Nadu (State Geo) + corridor keywords", "is_direct_geo": False},
    "tambaram": {"geo_target": DEFAULT_CHENNAI_GEO_TARGET, "scope_label": "Chennai (City Geo) + corridor keywords", "is_direct_geo": False},
    "ecr": {"geo_target": DEFAULT_CHENNAI_GEO_TARGET, "scope_label": "Chennai (City Geo) + corridor keywords", "is_direct_geo": False},
    "omr": {"geo_target": DEFAULT_CHENNAI_GEO_TARGET, "scope_label": "Chennai (City Geo) + corridor keywords", "is_direct_geo": False},
    "kattupakkam": {"geo_target": DEFAULT_CHENNAI_GEO_TARGET, "scope_label": "Chennai (City Geo) + corridor keywords", "is_direct_geo": False},
    "porur": {"geo_target": DEFAULT_CHENNAI_GEO_TARGET, "scope_label": "Chennai (City Geo) + corridor keywords", "is_direct_geo": False},
    "sunguvarchatram": {"geo_target": TAMIL_NADU_GEO_TARGET, "scope_label": "Tamil Nadu (State Geo) + corridor keywords", "is_direct_geo": False},
    "maraimalai nagar": {"geo_target": TAMIL_NADU_GEO_TARGET, "scope_label": "Tamil Nadu (State Geo) + corridor keywords", "is_direct_geo": False},
    "guduvanchery": {"geo_target": TAMIL_NADU_GEO_TARGET, "scope_label": "Tamil Nadu (State Geo) + corridor keywords", "is_direct_geo": False},
}


def _safe_csv_cell(value: Any) -> str:
    """Neutralize spreadsheet formula injection characters."""
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def build_executive_overview(
    db: Session,
    *,
    settings: Optional[Settings] = None,
) -> dict[str, Any]:
    """Compute complete server-side executive KPIs and trends without truncation."""
    cfg = settings or get_settings()
    adapter = GoogleAdsAdapter(settings=cfg)
    ads_status = adapter.get_connection_status()

    trends_configured = (cfg.google_trends_provider or "disabled").strip().lower() != "disabled"

    total_keywords = int(db.scalar(select(func.count(KeywordMaster.id))) or 0)
    active_keywords = int(
        db.scalar(select(func.count(KeywordMaster.id)).where(KeywordMaster.is_active.is_(True)))
        or 0
    )
    total_metric_records = int(db.scalar(select(func.count(KeywordMetric.id))) or 0)
    total_corridors = int(
        db.scalar(
            select(func.count(MonitoredLocation.id)).where(MonitoredLocation.is_active.is_(True))
        )
        or 0
    )

    keywords_with_data = int(
        db.scalar(select(func.count(func.distinct(KeywordMetric.keyword_id)))) or 0
    )
    corridors_with_data = int(
        db.scalar(
            select(func.count(func.distinct(KeywordMetric.location_id))).where(
                KeywordMetric.location_id.is_not(None)
            )
        )
        or 0
    )
    city_wide_keywords_with_data = int(
        db.scalar(
            select(func.count(func.distinct(KeywordMetric.keyword_id))).where(
                KeywordMetric.location_id.is_(None)
            )
        )
        or 0
    )
    coverage_pct = (
        round((keywords_with_data / active_keywords) * 100.0, 1) if active_keywords > 0 else 0.0
    )

    latest_completed_run = db.scalar(
        select(KeywordResearchRun)
        .where(
            KeywordResearchRun.execution_status.in_(
                [KeywordRunStatus.COMPLETED.value, KeywordRunStatus.COMPLETED_WITH_ERRORS.value]
            )
        )
        .order_by(desc(KeywordResearchRun.completed_at), desc(KeywordResearchRun.id))
        .limit(1)
    )
    latest_collected_at = db.scalar(select(func.max(KeywordMetric.collected_at)))

    dataset = aggregate_search_dataset(db)

    # Top 10 valid generic property keywords (excludes competitor-branded & own-brand terms)
    top_property_keywords = [
        {
            "keyword_id": s.keyword_id,
            "keyword": s.keyword,
            "category": s.category,
            "location_name": s.location_name,
            "geo_target_constant": s.geo_target_constant,
            "avg_monthly_searches": round(float(s.mean_avg_monthly_searches), 1)
            if s.mean_avg_monthly_searches is not None
            else None,
            "google_reported_avg_searches": s.google_reported_avg_searches,
            "latest_month_searches": s.latest_avg_monthly_searches,
            "observed_period_growth_pct": float(s.observed_period_growth_pct)
            if s.observed_period_growth_pct is not None
            else None,
            "trend_direction": s.trend_direction,
            "is_low_volume_volatile": s.is_low_volume_volatile,
        }
        for s in dataset.keyword_location_stats
        if s.keyword_type not in ("competitor_branded", "own_brand")
        and s.mean_avg_monthly_searches is not None
    ]
    top_property_keywords.sort(key=lambda x: x["avg_monthly_searches"] or 0.0, reverse=True)

    # Filter rising/declining property lists to exclude competitor-branded terms
    rising_kws = [
        {
            "keyword_id": s.keyword_id,
            "keyword": s.keyword,
            "category": s.category,
            "keyword_type": s.keyword_type,
            "location_name": s.location_name,
            "geo_scope": s.geo_scope,
            "latest_avg_monthly_searches": s.latest_avg_monthly_searches,
            "google_reported_avg_searches": s.google_reported_avg_searches,
            "calculated_mean_monthly_searches": float(s.mean_avg_monthly_searches)
            if s.mean_avg_monthly_searches is not None
            else None,
            "volume_change_pct": float(s.volume_change_pct) if s.volume_change_pct is not None else None,
            "observed_period_growth_pct": float(s.observed_period_growth_pct)
            if s.observed_period_growth_pct is not None
            else None,
            "mom_growth_pct": float(s.mom_growth_pct) if s.mom_growth_pct is not None else None,
            "three_month_change_pct": float(s.three_month_change_pct) if s.three_month_change_pct is not None else None,
            "yoy_growth_pct": float(s.yoy_growth_pct) if s.yoy_growth_pct is not None else None,
            "is_low_volume_volatile": s.is_low_volume_volatile,
        }
        for s in dataset.keyword_location_stats
        if s.trend_direction == TrendDirection.RISING.value
        and s.keyword_type not in ("competitor_branded", "own_brand")
    ]
    rising_kws.sort(key=lambda x: x["observed_period_growth_pct"] or 0.0, reverse=True)

    declining_kws = [
        {
            "keyword_id": s.keyword_id,
            "keyword": s.keyword,
            "category": s.category,
            "keyword_type": s.keyword_type,
            "location_name": s.location_name,
            "geo_scope": s.geo_scope,
            "latest_avg_monthly_searches": s.latest_avg_monthly_searches,
            "google_reported_avg_searches": s.google_reported_avg_searches,
            "calculated_mean_monthly_searches": float(s.mean_avg_monthly_searches)
            if s.mean_avg_monthly_searches is not None
            else None,
            "volume_change_pct": float(s.volume_change_pct) if s.volume_change_pct is not None else None,
            "observed_period_growth_pct": float(s.observed_period_growth_pct)
            if s.observed_period_growth_pct is not None
            else None,
            "mom_growth_pct": float(s.mom_growth_pct) if s.mom_growth_pct is not None else None,
            "three_month_change_pct": float(s.three_month_change_pct) if s.three_month_change_pct is not None else None,
            "yoy_growth_pct": float(s.yoy_growth_pct) if s.yoy_growth_pct is not None else None,
            "is_low_volume_volatile": s.is_low_volume_volatile,
        }
        for s in dataset.keyword_location_stats
        if s.trend_direction == TrendDirection.DECLINING.value
        and s.keyword_type not in ("competitor_branded", "own_brand")
    ]
    declining_kws.sort(key=lambda x: x["observed_period_growth_pct"] or 0.0)

    # Monthly trend series aggregated server-side across ALL Google Ads records
    monthly_rows = db.execute(
        select(
            KeywordMetric.search_period,
            func.avg(KeywordMetric.average_monthly_searches).label("avg_searches"),
            func.sum(KeywordMetric.average_monthly_searches).label("total_searches"),
            func.count(func.distinct(KeywordMetric.keyword_id)).label("keyword_count"),
        )
        .where(
            KeywordMetric.source_type == SearchSourceType.GOOGLE_ADS_API.value,
            KeywordMetric.average_monthly_searches.is_not(None),
        )
        .group_by(KeywordMetric.search_period)
        .order_by(KeywordMetric.search_period.asc())
    ).all()

    monthly_trends = [
        {
            "search_period": row.search_period,
            "avg_monthly_searches": round(float(row.avg_searches), 1) if row.avg_searches is not None else None,
            "total_monthly_searches": int(row.total_searches) if row.total_searches is not None else 0,
            "keyword_count": int(row.keyword_count),
        }
        for row in monthly_rows
    ]

    top_categories = sorted(
        [
            {
                "category": c.category,
                "keyword_count": c.keyword_count,
                "metric_record_count": c.metric_record_count,
                "mean_monthly_searches": float(c.mean_monthly_searches)
                if c.mean_monthly_searches is not None
                else None,
                "has_sufficient_data": c.has_sufficient_data,
            }
            for c in dataset.category_summaries
        ],
        key=lambda x: (x["mean_monthly_searches"] is not None, x["mean_monthly_searches"] or -1),
        reverse=True,
    )

    # Precompute corridor generic vs competitor-branded demand directly from PostgreSQL
    corridor_split_rows = db.execute(
        select(
            KeywordMetric.location_id,
            func.count(func.distinct(KeywordMetric.keyword_id)).label("collected_kws"),
            func.avg(KeywordMetric.average_monthly_searches)
            .filter(KeywordMaster.keyword_type != "competitor_branded")
            .label("generic_mean"),
            func.avg(KeywordMetric.average_monthly_searches)
            .filter(KeywordMaster.keyword_type == "competitor_branded")
            .label("competitor_mean"),
            func.avg(KeywordMetric.average_monthly_searches).label("combined_mean"),
            func.max(KeywordMetric.collected_at).label("last_collected_at"),
        )
        .join(KeywordMaster, KeywordMetric.keyword_id == KeywordMaster.id)
        .where(KeywordMetric.location_id.is_not(None))
        .group_by(KeywordMetric.location_id)
    ).all()
    split_by_loc = {r.location_id: r for r in corridor_split_rows}

    assigned_kw_rows = db.execute(
        select(KeywordMaster.location_id, func.count(KeywordMaster.id).label("cnt"))
        .where(KeywordMaster.is_active.is_(True), KeywordMaster.location_id.is_not(None))
        .group_by(KeywordMaster.location_id)
    ).all()
    assigned_by_loc = {r.location_id: int(r.cnt) for r in assigned_kw_rows}

    stale_cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    stale_records = int(
        db.scalar(
            select(func.count(KeywordMetric.id)).where(KeywordMetric.collected_at < stale_cutoff)
        )
        or 0
    )
    unavailable_keywords = int(
        db.scalar(
            select(func.count(func.distinct(KeywordMetric.keyword_id))).where(
                KeywordMetric.keyword_id.not_in(
                    select(KeywordMetric.keyword_id)
                    .where(KeywordMetric.average_monthly_searches.is_not(None))
                    .distinct()
                )
            )
        )
        or 0
    )
    geo_coverage_pct = (
        round((corridors_with_data / total_corridors) * 100.0, 1) if total_corridors > 0 else 0.0
    )

    corridors_with_sufficient_data = []
    for loc in dataset.location_summaries:
        split = split_by_loc.get(loc.location_id)
        assigned_total = assigned_by_loc.get(loc.location_id, 0)
        collected_cnt = int(split.collected_kws) if split else 0
        cov_pct = round((collected_cnt / assigned_total) * 100.0, 1) if assigned_total > 0 else 0.0
        gen_mean = (
            round(float(split.generic_mean), 2)
            if split and split.generic_mean is not None
            else None
        )
        comp_mean = (
            round(float(split.competitor_mean), 2)
            if split and split.competitor_mean is not None
            else None
        )
        comb_mean = (
            round(float(split.combined_mean), 2)
            if split and split.combined_mean is not None
            else None
        )
        is_ranked = bool(collected_cnt >= 2 and cov_pct >= 20.0 and gen_mean is not None)
        if collected_cnt == 0:
            unranked_reason = "No metrics collected yet for this corridor."
            data_status = "Pending"
        elif collected_cnt < 2:
            unranked_reason = "Requires at least 2 collected keywords for ranking."
            data_status = "Insufficient Data"
        elif cov_pct < 20.0:
            unranked_reason = f"Coverage {cov_pct}% is below 20% comparability threshold."
            data_status = "Insufficient Data"
        else:
            unranked_reason = None
            data_status = "Collected"

        corridors_with_sufficient_data.append(
            {
                "location_id": loc.location_id,
                "location_name": loc.location_name,
                "district": loc.district,
                "corridor": loc.corridor,
                "assigned_keyword_count": assigned_total,
                "tracked_keyword_count": loc.tracked_keyword_count,
                "collected_keyword_count": collected_cnt,
                "data_coverage_pct": cov_pct,
                "metric_record_count": loc.metric_record_count,
                "generic_mean_monthly_searches": gen_mean,
                "competitor_mean_monthly_searches": comp_mean,
                "mean_monthly_searches": comb_mean,
                "trend_direction": loc.trend_direction,
                "opportunity_score": float(loc.opportunity_score)
                if loc.opportunity_score is not None
                else None,
                "confidence_score": float(loc.confidence_score),
                "score_explanation": loc.score_explanation,
                "is_ranked": is_ranked,
                "unranked_reason": unranked_reason,
                "data_status": data_status,
                "last_collected_at": (
                    split.last_collected_at.isoformat()
                    if split and split.last_collected_at
                    else None
                ),
                "geo_scope": CORRIDOR_GEO_METADATA.get(
                    loc.location_name.strip().lower(),
                    {
                        "geo_target": DEFAULT_CHENNAI_GEO_TARGET,
                        "scope_label": "Chennai (City Geo) + corridor keywords",
                        "is_direct_geo": False,
                    },
                ),
            }
        )

    return {
        "total_keywords": total_keywords,
        "active_keywords": active_keywords,
        "keywords_with_data": keywords_with_data,
        "keywords_awaiting_collection": max(0, active_keywords - keywords_with_data),
        "data_coverage_pct": coverage_pct,
        "total_metric_records": total_metric_records,
        "total_corridors": total_corridors,
        "corridors_with_data": corridors_with_data,
        "city_wide_keywords_with_data": city_wide_keywords_with_data,
        "rising_keywords_count": len(rising_kws),
        "declining_keywords_count": len(declining_kws),
        "rising_keywords": rising_kws[:10],
        "declining_keywords": declining_kws[:10],
        "top_property_keywords": top_property_keywords[:10],
        "top_categories": top_categories,
        "monthly_trends": monthly_trends,
        "corridors": corridors_with_sufficient_data,
        "google_ads_status": ads_status,
        "google_trends_configured": trends_configured,
        "latest_successful_collection_at": (
            latest_completed_run.completed_at.isoformat()
            if latest_completed_run and latest_completed_run.completed_at
            else (latest_collected_at.isoformat() if latest_collected_at else None)
        ),
        "analysis_period": dataset.analysis_period,
        "data_quality": {
            "collected_keywords": keywords_with_data,
            "pending_keywords": max(0, active_keywords - keywords_with_data),
            "failed_keywords": 0,
            "unavailable_keywords": unavailable_keywords,
            "stale_records": stale_records,
            "historical_completeness_pct": coverage_pct,
            "geographic_coverage_pct": geo_coverage_pct,
            "sufficient_for_market_conclusions": bool(coverage_pct >= 60.0 and corridors_with_data >= 6),
            "readiness_notice": (
                "Current dataset is sufficient for broad corridor comparison."
                if (coverage_pct >= 60.0 and corridors_with_data >= 6)
                else "Insufficient coverage for comprehensive Chennai market conclusions: collect remaining pending keywords across all 12 corridors."
            ),
        },
        "scoring_weights": {
            "demand_magnitude": 0.40,
            "trend_momentum": 0.25,
            "competition_favorability": 0.15,
            "data_coverage_confidence": 0.20,
        },
    }


def build_filtered_monthly_trends(
    db: Session,
    *,
    category: Optional[str] = None,
    location_id: Optional[int] = None,
    keyword_type: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
) -> dict[str, Any]:
    """Server-side filtered monthly search trend aggregation (handles >1,000+ rows cleanly)."""
    stmt = (
        select(
            KeywordMetric.search_period,
            func.avg(KeywordMetric.average_monthly_searches).label("avg_searches"),
            func.sum(KeywordMetric.average_monthly_searches).label("total_searches"),
            func.count(func.distinct(KeywordMetric.keyword_id)).label("keyword_count"),
        )
        .join(KeywordMaster, KeywordMetric.keyword_id == KeywordMaster.id)
        .where(
            KeywordMetric.source_type == SearchSourceType.GOOGLE_ADS_API.value,
            KeywordMetric.average_monthly_searches.is_not(None),
        )
    )
    if category and category.strip():
        stmt = stmt.where(KeywordMaster.category == category.strip())
    if location_id is not None:
        if location_id == 0:
            stmt = stmt.where(KeywordMetric.location_id.is_(None))
        else:
            stmt = stmt.where(KeywordMetric.location_id == location_id)
    if keyword_type and keyword_type.strip():
        stmt = stmt.where(KeywordMaster.keyword_type == keyword_type.strip())
    if date_from and date_from.strip():
        stmt = stmt.where(KeywordMetric.search_period >= date_from.strip())
    if date_to and date_to.strip():
        stmt = stmt.where(KeywordMetric.search_period <= date_to.strip())

    rows = db.execute(
        stmt.group_by(KeywordMetric.search_period).order_by(KeywordMetric.search_period.asc())
    ).all()

    points = []
    prev_avg: Optional[float] = None
    for row in rows:
        avg_val = round(float(row.avg_searches), 2) if row.avg_searches is not None else None
        mom = None
        if avg_val is not None and prev_avg is not None and prev_avg > 0:
            mom = round(((avg_val - prev_avg) / prev_avg) * 100.0, 2)
        points.append(
            {
                "search_period": row.search_period,
                "avg_monthly_searches": avg_val,
                "total_monthly_searches": int(row.total_searches) if row.total_searches is not None else 0,
                "keyword_count": int(row.keyword_count),
                "mom_growth_pct": mom,
            }
        )
        prev_avg = avg_val

    return {
        "series": points,
        "filters": {
            "category": category,
            "location_id": location_id,
            "keyword_type": keyword_type,
            "date_from": date_from,
            "date_to": date_to,
        },
        "value_basis": "Mean monthly search volume across valid collected keywords per month (missing months omitted, never zero-filled).",
    }


def build_deterministic_insights(db: Session) -> dict[str, Any]:
    """Generate transparent, zero-cost Market Insights strictly from verified PostgreSQL metrics."""
    overview = build_executive_overview(db)
    dataset = aggregate_search_dataset(db)

    observations: list[str] = []
    if overview["total_metric_records"] == 0:
        observations.append(
            "No live search metrics have been collected yet. Run Keyword Research or Collect All Keywords to populate insights."
        )
    else:
        observations.append(
            f"Coverage snapshot: {overview['keywords_with_data']} of {overview['active_keywords']} active keywords "
            f"({overview['data_coverage_pct']}%) have collected metrics ({overview['total_metric_records']} monthly records)."
        )
        observations.append(
            f"Corridor coverage: {overview['corridors_with_data']} of {overview['total_corridors']} monitored Chennai corridors have live records."
        )
        if overview["rising_keywords_count"] > 0:
            top_r = overview["rising_keywords"][0]
            pct = f"+{top_r['volume_change_pct']}%" if top_r["volume_change_pct"] is not None else "rising"
            observations.append(
                f"Top rising keyword: '{top_r['keyword']}' ({pct} over observed period, latest {top_r['latest_avg_monthly_searches']} monthly searches)."
            )
        if overview["declining_keywords_count"] > 0:
            top_d = overview["declining_keywords"][0]
            pct = f"{top_d['volume_change_pct']}%" if top_d["volume_change_pct"] is not None else "declining"
            observations.append(
                f"Softening keyword: '{top_d['keyword']}' ({pct} over observed period)."
            )

    # Google Ads Advertising Competition opportunities (paid auction competition — NOT organic SEO difficulty)
    advertising_opportunities = [
        {
            "keyword": s.keyword,
            "category": s.category,
            "keyword_type": s.keyword_type,
            "location_name": s.location_name,
            "geo_scope": s.geo_scope,
            "mean_monthly_searches": float(s.mean_avg_monthly_searches)
            if s.mean_avg_monthly_searches is not None
            else None,
            "google_reported_avg_searches": s.google_reported_avg_searches,
            "competition_level": s.latest_competition_level,
            "competition_index": float(s.latest_competition_index)
            if s.latest_competition_index is not None
            else None,
            "competition_basis": "Google Ads Advertising Competition (snapshot auction estimate, not organic SEO difficulty)",
            "trend_direction": s.trend_direction,
            "is_low_volume_volatile": s.is_low_volume_volatile,
            "currency_code": s.currency_code,
            "low_bid_amount": round(s.latest_low_bid_micros / 1_000_000, 2)
            if s.latest_low_bid_micros is not None
            else None,
            "high_bid_amount": round(s.latest_high_bid_micros / 1_000_000, 2)
            if s.latest_high_bid_micros is not None
            else None,
        }
        for s in dataset.keyword_location_stats
        if (s.mean_avg_monthly_searches or Decimal("0")) > 0
        and (s.latest_competition_level in ("LOW", "MEDIUM", None))
    ]
    advertising_opportunities.sort(
        key=lambda x: (x["mean_monthly_searches"] or 0.0, -(x["competition_index"] or 50.0)),
        reverse=True,
    )

    # Row-weighted segment demand indicators computed directly from raw valid DB observations (NEVER averaging means!)
    segment_map = {
        "residential_plots": ("Residential Plots", "Approved Plots", "Residential Land"),
        "apartments": ("Apartments & Flats",),
        "villas": ("Villas", "Gated Communities"),
        "senior_living": ("Senior Living",),
        "competitor_branded": ("Competitor Branded",),
    }
    raw_seg_rows = db.execute(
        select(
            KeywordMaster.category,
            func.count(KeywordMetric.id).label("rec_count"),
            func.sum(KeywordMetric.average_monthly_searches).label("vol_sum"),
            func.count(KeywordMetric.average_monthly_searches).label("vol_count"),
        )
        .join(KeywordMetric, KeywordMetric.keyword_id == KeywordMaster.id)
        .group_by(KeywordMaster.category)
    ).all()
    raw_by_cat = {r.category: r for r in raw_seg_rows}

    segments: dict[str, Any] = {}
    for key, cats in segment_map.items():
        matching = [c for c in dataset.category_summaries if c.category in cats]
        total_kw = sum(c.keyword_count for c in matching)
        total_rec = sum(int(raw_by_cat[cat].rec_count) for cat in cats if cat in raw_by_cat)
        vol_sum = sum(int(raw_by_cat[cat].vol_sum or 0) for cat in cats if cat in raw_by_cat)
        vol_cnt = sum(int(raw_by_cat[cat].vol_count or 0) for cat in cats if cat in raw_by_cat)
        segments[key] = {
            "keyword_count": total_kw,
            "metric_record_count": total_rec,
            "mean_monthly_searches": round(vol_sum / vol_cnt, 2) if vol_cnt > 0 else None,
            "status": "collected" if total_rec > 0 else "awaiting_collection",
        }

    limitations = [
        "Google Ads search volumes reflect historical estimates for the targeted geography and are not confirmed buyer demand or sales forecasts.",
        "Generic Chennai keywords should not be treated as exclusive demand for a single corridor.",
        "Zero reported volume differs from missing/uncollected data; uncollected keywords are never treated as zero.",
        "Infrastructure developments are not claimed to cause search growth without verified supporting evidence.",
    ]
    if not overview["google_trends_configured"]:
        limitations.append("Google Trends provider is not configured (GOOGLE_TRENDS_PROVIDER=disabled); relative 0-100 interest is hidden.")
    if overview["data_coverage_pct"] < 100.0:
        limitations.append(
            f"{overview['keywords_awaiting_collection']} active keyword(s) are still awaiting metric collection."
        )

    return {
        "mode": "deterministic",
        "analysis_period": dataset.analysis_period,
        "observations": observations,
        "rising_keywords": overview["rising_keywords"],
        "declining_keywords": overview["declining_keywords"],
        "high_interest_categories": [c for c in overview["top_categories"] if c["metric_record_count"] > 0],
        "advertising_opportunities": advertising_opportunities[:15],
        "segments": segments,
        "limitations": limitations,
        "disclaimer": (
            "Generated deterministically from verified PostgreSQL metrics with zero AI API usage. "
            "Run AI Analysis explicitly only when authorized under budget controls."
        ),
    }


def estimate_bulk_collection(
    db: Session,
    *,
    batch_size: int = 20,
    only_uncollected: bool = False,
) -> dict[str, Any]:
    """Return dry-run estimate for Collect All Keywords without calling Google Ads API."""
    safe_batch = max(1, min(100, batch_size))
    active_kws = list(
        db.scalars(
            select(KeywordMaster).where(KeywordMaster.is_active.is_(True)).order_by(KeywordMaster.id.asc())
        ).all()
    )
    collected_kw_ids = set(
        db.scalars(select(func.distinct(KeywordMetric.keyword_id))).all()
    )
    locations = {
        loc.id: loc for loc in db.scalars(select(MonitoredLocation)).all()
    }

    target_kws = [
        kw for kw in active_kws if (not only_uncollected or kw.id not in collected_kw_ids)
    ]

    by_geo: dict[str, int] = defaultdict(int)
    by_location: dict[str, int] = defaultdict(int)
    by_category: dict[str, int] = defaultdict(int)
    by_keyword_type: dict[str, int] = defaultdict(int)
    for kw in target_kws:
        if kw.location_id and kw.location_id in locations:
            loc = locations[kw.location_id]
            geo = kw.target_geo_constant or resolve_geo_target_for_location(loc)
            by_location[loc.name] += 1
        else:
            geo = kw.target_geo_constant or DEFAULT_CHENNAI_GEO_TARGET
            by_location["Chennai (City-Wide / Brand)"] += 1
        by_geo[geo] += 1
        by_category[kw.category] += 1
        by_keyword_type[kw.keyword_type] += 1

    estimated_requests = sum((cnt + safe_batch - 1) // safe_batch for cnt in by_geo.values())

    return {
        "total_active_keywords": len(active_kws),
        "already_collected_keywords": len([k for k in active_kws if k.id in collected_kw_ids]),
        "keywords_to_collect": len(target_kws),
        "only_uncollected": only_uncollected,
        "batch_size": safe_batch,
        "estimated_api_requests": estimated_requests,
        "expected_historical_records_max": len(target_kws) * 12,
        "geo_target_breakdown": {
            geo: {
                "name": GEO_TARGET_NAMES.get(geo, geo),
                "keyword_count": cnt,
            }
            for geo, cnt in by_geo.items()
        },
        "language_constant": "languageConstants/1000",
        "language_name": "English",
        "search_network": "GOOGLE_SEARCH",
        "by_location": dict(sorted(by_location.items(), key=lambda x: x[0])),
        "by_category": dict(sorted(by_category.items(), key=lambda x: x[0])),
        "by_keyword_type": dict(sorted(by_keyword_type.items(), key=lambda x: x[0])),
        "duplicate_and_close_variant_risks": (
            "Google Ads KeywordPlanIdeaService may merge or return close variants with identical "
            "rounded search volumes. Unique constraints (keyword_id, location_id/NULL, search_period, source_type) "
            "prevent duplicate DB rows."
        ),
        "cost_note": (
            "Read-only KeywordPlanIdeaService API operations do NOT incur Google Ads campaign advertising spend. "
            "They count only against Google Ads API daily operation quotas."
        ),
        "note": "Dry-run estimate only. No Google Ads API calls were executed.",
    }


def export_keywords_metrics_csv(db: Session) -> str:
    """Export collected keyword metrics as RFC-4180 CSV with formula-injection protection."""
    rows = db.execute(
        select(
            KeywordMaster.keyword,
            KeywordMaster.category,
            KeywordMaster.keyword_type,
            MonitoredLocation.name.label("location_name"),
            KeywordMetric.geo_scope,
            KeywordMetric.geo_target_constant,
            KeywordMetric.language_constant,
            KeywordMetric.search_period,
            KeywordMetric.average_monthly_searches,
            KeywordMetric.google_reported_avg_searches,
            KeywordMetric.competition_level,
            KeywordMetric.competition_index,
            KeywordMetric.low_top_of_page_bid_micros,
            KeywordMetric.high_top_of_page_bid_micros,
            KeywordMetric.currency_code,
            KeywordMetric.source_type,
            KeywordMetric.collected_at,
        )
        .join(KeywordMaster, KeywordMetric.keyword_id == KeywordMaster.id)
        .outerjoin(MonitoredLocation, KeywordMetric.location_id == MonitoredLocation.id)
        .order_by(KeywordMaster.keyword.asc(), KeywordMetric.search_period.desc())
    ).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Keyword",
            "Category",
            "Keyword Type",
            "Location",
            "Geo Scope",
            "Geo Target Constant",
            "Language Constant",
            "Search Period",
            "Monthly Searches",
            "Google Reported Avg Monthly Searches",
            "Google Ads Advertising Competition",
            "Competition Index",
            "Low Top Bid (Micros / 1M)",
            "High Top Bid (Micros / 1M)",
            "Currency Code",
            "Source",
            "Collected At",
        ]
    )
    for r in rows:
        low_bid = (
            f"{r.low_top_of_page_bid_micros / 1_000_000:.2f}"
            if r.low_top_of_page_bid_micros is not None
            else ""
        )
        high_bid = (
            f"{r.high_top_of_page_bid_micros / 1_000_000:.2f}"
            if r.high_top_of_page_bid_micros is not None
            else ""
        )
        writer.writerow(
            [
                _safe_csv_cell(r.keyword),
                _safe_csv_cell(r.category),
                _safe_csv_cell(r.keyword_type),
                _safe_csv_cell(r.location_name or "Chennai (City-Wide)"),
                _safe_csv_cell(r.geo_scope),
                _safe_csv_cell(r.geo_target_constant),
                _safe_csv_cell(r.language_constant),
                _safe_csv_cell(r.search_period),
                "" if r.average_monthly_searches is None else r.average_monthly_searches,
                "" if r.google_reported_avg_searches is None else r.google_reported_avg_searches,
                _safe_csv_cell(r.competition_level),
                "" if r.competition_index is None else r.competition_index,
                low_bid,
                high_bid,
                _safe_csv_cell(r.currency_code or ""),
                _safe_csv_cell(r.source_type),
                r.collected_at.isoformat() if r.collected_at else "",
            ]
        )
    return buf.getvalue()
