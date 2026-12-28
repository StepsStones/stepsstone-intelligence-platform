"""Deterministic search-metric aggregation and transparent opportunity scoring for Module 2."""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.infrastructure import MonitoredLocation
from app.models.search_enums import SearchSourceType, TrendDirection
from app.models.search_intelligence import KeywordMaster, KeywordMetric

# Transparent opportunity-scoring weights (must sum to 1.00)
WEIGHT_DEMAND = Decimal("0.40")
WEIGHT_MOMENTUM = Decimal("0.25")
WEIGHT_COMPETITION = Decimal("0.15")
WEIGHT_COVERAGE = Decimal("0.20")

SOURCE_RELIABILITY_WEIGHTS: dict[str, Decimal] = {
    SearchSourceType.GOOGLE_ADS_API.value: Decimal("0.40"),
    SearchSourceType.GOOGLE_TRENDS_OFFICIAL.value: Decimal("0.30"),
    SearchSourceType.GOOGLE_TRENDS_UNOFFICIAL.value: Decimal("0.20"),
}

MIN_PERIODS_FOR_TREND = 2
MIN_CONFIDENCE_FOR_SCORE = Decimal("0.35")


@dataclass
class OpportunityScoreBreakdown:
    """Transparent quantitative breakdown separated from AI interpretation."""

    opportunity_score: Optional[Decimal]  # 0-100 only when sufficient data exists, else None
    confidence_score: Decimal  # 0.00-1.00
    demand_component: Optional[Decimal]
    momentum_component: Optional[Decimal]
    competition_component: Optional[Decimal]
    coverage_component: Decimal
    is_sufficient_data: bool
    explanation: str


@dataclass
class KeywordLocationStats:
    """Aggregated observed metrics for a (keyword, location) pair."""

    keyword_id: int
    keyword: str
    category: str
    location_id: Optional[int]
    location_name: str
    source_types: list[str]
    provenance_notes: list[str]
    distinct_periods: list[str]
    latest_avg_monthly_searches: Optional[int]
    mean_avg_monthly_searches: Optional[Decimal]
    google_reported_avg_searches: Optional[int] = None
    volume_change_pct: Optional[Decimal] = None
    latest_trend_interest: Optional[Decimal] = None
    mean_trend_interest: Optional[Decimal] = None
    trend_point_delta: Optional[Decimal] = None
    latest_competition_level: Optional[str] = None
    latest_competition_index: Optional[Decimal] = None
    trend_direction: str = TrendDirection.INSUFFICIENT_DATA.value
    score_breakdown: Optional[OpportunityScoreBreakdown] = None
    keyword_type: str = "city_wide"
    geo_scope: Optional[str] = None
    geo_target_constant: Optional[str] = None
    language_constant: Optional[str] = None
    currency_code: Optional[str] = None
    observed_period_growth_pct: Optional[Decimal] = None
    mom_growth_pct: Optional[Decimal] = None
    three_month_change_pct: Optional[Decimal] = None
    yoy_growth_pct: Optional[Decimal] = None
    is_low_volume_volatile: bool = False
    latest_low_bid_micros: Optional[int] = None
    latest_high_bid_micros: Optional[int] = None
    last_collected_at: Optional[str] = None


@dataclass
class LocationDemandSummary:
    """Aggregated observed demand metrics for one of the monitored Chennai corridors."""

    location_id: int
    location_name: str
    district: Optional[str]
    corridor: Optional[str]
    tracked_keyword_count: int
    metric_record_count: int
    distinct_periods: list[str]
    max_monthly_searches: Optional[int]
    mean_monthly_searches: Optional[Decimal]
    mean_trend_interest: Optional[Decimal]
    rising_keyword_count: int
    declining_keyword_count: int
    stable_keyword_count: int
    insufficient_keyword_count: int
    trend_direction: str
    opportunity_score: Optional[Decimal]
    confidence_score: Decimal
    score_explanation: str
    top_keywords: list[str] = field(default_factory=list)


@dataclass
class CategoryDemandSummary:
    """Observed search-demand breakdown by keyword category."""

    category: str
    keyword_count: int
    metric_record_count: int
    mean_monthly_searches: Optional[Decimal]
    mean_trend_interest: Optional[Decimal]
    has_sufficient_data: bool


@dataclass
class AggregatedSearchDataset:
    """Complete factual dataset passed to GPT-6.2 Astra for interpretation."""

    analysis_period: str
    total_metrics: int
    total_keywords_with_data: int
    total_locations_with_data: int
    source_types_present: list[str]
    keyword_location_stats: list[KeywordLocationStats]
    location_summaries: list[LocationDemandSummary]
    category_summaries: list[CategoryDemandSummary]


def _compute_confidence(
    *,
    source_types: set[str],
    distinct_period_count: int,
    has_volume: bool,
    has_competition: bool,
    has_trends: bool,
    geo_target_constant: Optional[str] = None,
    completeness_ratio: Optional[float] = None,
) -> Decimal:
    if not source_types or distinct_period_count == 0:
        return Decimal("0.00")

    src_score = max(
        (SOURCE_RELIABILITY_WEIGHTS.get(st, Decimal("0.15")) for st in source_types),
        default=Decimal("0.00"),
    )

    if distinct_period_count >= 6:
        depth_score = Decimal("0.30")
    elif distinct_period_count >= 3:
        depth_score = Decimal("0.22")
    elif distinct_period_count == 2:
        depth_score = Decimal("0.14")
    else:
        depth_score = Decimal("0.06")

    completeness = Decimal("0.00")
    if has_volume:
        completeness += Decimal("0.12")
    if has_competition:
        completeness += Decimal("0.08")
    if has_trends:
        completeness += Decimal("0.10")

    total = min(Decimal("1.00"), src_score + depth_score + completeness)

    # Apply honest geographic-specificity & monthly-completeness adjustments when provided
    if completeness_ratio is not None:
        ratio = max(0.0, min(1.0, completeness_ratio))
        total = total * Decimal(str(round(0.55 + 0.45 * ratio, 4)))
    if geo_target_constant == "geoTargetConstants/20469":
        # State-level geo is broader than Chennai city geo; reflect lower locality specificity
        total = total - Decimal("0.08")

    return max(Decimal("0.00"), min(Decimal("1.00"), total)).quantize(Decimal("0.01"))


def _determine_trend_from_series(
    metrics: list[KeywordMetric],
) -> tuple[str, Optional[Decimal], Optional[Decimal]]:
    """Compute trend_direction strictly within comparable same-source chronological series.

    Never mixes Google Ads/CSV monthly volume with Google Trends 0-100 relative interest.
    Returns: (trend_direction, volume_change_pct, trend_point_delta)
    """
    # 1. Prefer Google Ads absolute volume series if >= 2 periods exist
    vol_by_source: dict[str, list[tuple[str, int]]] = {}
    for m in metrics:
        if m.average_monthly_searches is not None:
            vol_by_source.setdefault(m.source_type, []).append(
                (m.search_period, m.average_monthly_searches)
            )

    best_vol_series: list[tuple[str, int]] = []
    for st in (SearchSourceType.GOOGLE_ADS_API.value,):
        series = sorted(vol_by_source.get(st, []), key=lambda x: x[0])
        if len(series) >= MIN_PERIODS_FOR_TREND:
            best_vol_series = series
            break

    vol_change_pct: Optional[Decimal] = None
    vol_direction: Optional[str] = None
    if len(best_vol_series) >= MIN_PERIODS_FOR_TREND:
        first_val = best_vol_series[0][1]
        last_val = best_vol_series[-1][1]
        if first_val > 0:
            vol_change_pct = (
                Decimal(last_val - first_val) / Decimal(first_val) * Decimal("100")
            ).quantize(Decimal("0.01"))
            if vol_change_pct >= Decimal("10.00"):
                vol_direction = TrendDirection.RISING.value
            elif vol_change_pct <= Decimal("-10.00"):
                vol_direction = TrendDirection.DECLINING.value
            else:
                vol_direction = TrendDirection.STABLE.value
        elif last_val > 0:
            vol_direction = TrendDirection.RISING.value

    # 2. Check Google Trends relative 0-100 series within same source
    trends_by_source: dict[str, list[tuple[str, Decimal]]] = {}
    for m in metrics:
        if m.trend_interest is not None:
            trends_by_source.setdefault(m.source_type, []).append(
                (m.search_period, Decimal(str(m.trend_interest)))
            )

    best_trends_series: list[tuple[str, Decimal]] = []
    for st in (
        SearchSourceType.GOOGLE_TRENDS_OFFICIAL.value,
        SearchSourceType.GOOGLE_TRENDS_UNOFFICIAL.value,
    ):
        series = sorted(trends_by_source.get(st, []), key=lambda x: x[0])
        if len(series) >= MIN_PERIODS_FOR_TREND:
            best_trends_series = series
            break

    trend_delta: Optional[Decimal] = None
    trends_direction: Optional[str] = None
    if len(best_trends_series) >= MIN_PERIODS_FOR_TREND:
        trend_delta = (best_trends_series[-1][1] - best_trends_series[0][1]).quantize(Decimal("0.01"))
        if trend_delta >= Decimal("8.00"):
            trends_direction = TrendDirection.RISING.value
        elif trend_delta <= Decimal("-8.00"):
            trends_direction = TrendDirection.DECLINING.value
        else:
            trends_direction = TrendDirection.STABLE.value

    direction = vol_direction or trends_direction or TrendDirection.INSUFFICIENT_DATA.value
    return direction, vol_change_pct, trend_delta


def _compute_period_growth_metrics(
    metrics: list[KeywordMetric],
) -> tuple[Optional[Decimal], Optional[Decimal], Optional[Decimal]]:
    """Compute MoM, 3-month, and YoY growth strictly from Google Ads monthly series.

    Never treats missing periods as zero; returns None when comparable periods are absent.
    """
    monthly: dict[str, int] = {}
    for m in metrics:
        if (
            m.source_type == SearchSourceType.GOOGLE_ADS_API.value
            and m.average_monthly_searches is not None
            and len(m.search_period) == 7
            and m.search_period[4] == "-"
        ):
            monthly[m.search_period] = m.average_monthly_searches

    if len(monthly) < 2:
        return None, None, None

    sorted_periods = sorted(monthly.keys())
    latest_p = sorted_periods[-1]
    latest_val = monthly[latest_p]

    def _pct(curr: int, prev: Optional[int]) -> Optional[Decimal]:
        if prev is None or prev <= 0:
            return None
        return (Decimal(curr - prev) / Decimal(prev) * Decimal("100")).quantize(Decimal("0.01"))

    def _shift_month(ym: str, delta_months: int) -> str:
        y = int(ym[:4])
        mo = int(ym[5:7]) + delta_months
        while mo <= 0:
            mo += 12
            y -= 1
        while mo > 12:
            mo -= 12
            y += 1
        return f"{y:04d}-{mo:02d}"

    mom = _pct(latest_val, monthly.get(_shift_month(latest_p, -1)))
    three_mo = _pct(latest_val, monthly.get(_shift_month(latest_p, -3)))
    yoy = _pct(latest_val, monthly.get(_shift_month(latest_p, -12)))
    return mom, three_mo, yoy


def compute_opportunity_score(
    *,
    mean_monthly_searches: Optional[Decimal],
    mean_trend_interest: Optional[Decimal],
    trend_direction: str,
    competition_index: Optional[Decimal],
    competition_level: Optional[str],
    distinct_period_count: int,
    confidence_score: Decimal,
) -> OpportunityScoreBreakdown:
    """Compute transparent 0-100 opportunity score ONLY when sufficient evidence exists."""
    has_demand_signal = mean_monthly_searches is not None or mean_trend_interest is not None
    is_sufficient = (
        distinct_period_count >= MIN_PERIODS_FOR_TREND
        and has_demand_signal
        and confidence_score >= MIN_CONFIDENCE_FOR_SCORE
        and trend_direction != TrendDirection.INSUFFICIENT_DATA.value
    )

    coverage_component = (confidence_score * Decimal("100") * WEIGHT_COVERAGE).quantize(
        Decimal("0.01")
    )

    if not is_sufficient:
        reasons = []
        if distinct_period_count < MIN_PERIODS_FOR_TREND:
            reasons.append(
                f"only {distinct_period_count} distinct period(s) collected (need >= {MIN_PERIODS_FOR_TREND})"
            )
        if not has_demand_signal:
            reasons.append("no search volume or relative trend interest available")
        if confidence_score < MIN_CONFIDENCE_FOR_SCORE:
            reasons.append(f"confidence {confidence_score} below threshold {MIN_CONFIDENCE_FOR_SCORE}")
        return OpportunityScoreBreakdown(
            opportunity_score=None,
            confidence_score=confidence_score,
            demand_component=None,
            momentum_component=None,
            competition_component=None,
            coverage_component=coverage_component,
            is_sufficient_data=False,
            explanation="Insufficient data for numeric opportunity score: " + "; ".join(reasons) + ".",
        )

    # 1. Demand magnitude (0-100 scaled * 0.40)
    if mean_monthly_searches is not None:
        # 5,000+ avg monthly searches for a local Chennai corridor term maps to 100
        demand_raw = min(Decimal("100"), (mean_monthly_searches / Decimal("5000")) * Decimal("100"))
        demand_basis = f"avg monthly searches {mean_monthly_searches}"
    else:
        assert mean_trend_interest is not None
        # Trends-only fallback: cap effective raw demand at 80% since absolute volume is unknown
        demand_raw = min(Decimal("80"), mean_trend_interest * Decimal("0.80"))
        demand_basis = f"trends relative interest {mean_trend_interest}/100 (no absolute volume)"
    demand_component = (demand_raw * WEIGHT_DEMAND).quantize(Decimal("0.01"))

    # 2. Trend momentum (0-100 * 0.25)
    momentum_map = {
        TrendDirection.RISING.value: Decimal("85"),
        TrendDirection.STABLE.value: Decimal("55"),
        TrendDirection.DECLINING.value: Decimal("25"),
    }
    momentum_raw = momentum_map.get(trend_direction, Decimal("50"))
    momentum_component = (momentum_raw * WEIGHT_MOMENTUM).quantize(Decimal("0.01"))

    # 3. Competition favorability (0-100 * 0.15) - lower competition leaves wider entry room
    if competition_index is not None:
        comp_raw = max(Decimal("0"), Decimal("100") - min(Decimal("100"), competition_index))
    elif competition_level:
        lvl_map = {"LOW": Decimal("80"), "MEDIUM": Decimal("55"), "HIGH": Decimal("30")}
        comp_raw = lvl_map.get(competition_level.upper(), Decimal("50"))
    else:
        comp_raw = Decimal("50")
    competition_component = (comp_raw * WEIGHT_COMPETITION).quantize(Decimal("0.01"))

    total_score = min(
        Decimal("100.00"),
        demand_component + momentum_component + competition_component + coverage_component,
    ).quantize(Decimal("0.01"))

    explanation = (
        f"Score {total_score}/100 = Demand({demand_component}/40 from {demand_basis}) + "
        f"Momentum({momentum_component}/25, {trend_direction}) + "
        f"Competition({competition_component}/15) + Coverage({coverage_component}/20, conf={confidence_score})."
    )
    return OpportunityScoreBreakdown(
        opportunity_score=total_score,
        confidence_score=confidence_score,
        demand_component=demand_component,
        momentum_component=momentum_component,
        competition_component=competition_component,
        coverage_component=coverage_component,
        is_sufficient_data=True,
        explanation=explanation,
    )


def aggregate_search_dataset(
    db: Session,
    *,
    analysis_period: Optional[str] = None,
    location_names: Optional[list[str]] = None,
    keyword_ids: Optional[list[int]] = None,
) -> AggregatedSearchDataset:
    """Query PostgreSQL metrics and build an exact factual summary across keywords & locations."""
    loc_stmt = select(MonitoredLocation).order_by(
        MonitoredLocation.priority.asc(), MonitoredLocation.name.asc()
    )
    if location_names:
        norm_targets = {n.strip().lower() for n in location_names if n.strip()}
        all_locs = [
            loc
            for loc in db.scalars(loc_stmt).all()
            if loc.normalized_name in norm_targets
        ]
    else:
        all_locs = list(db.scalars(loc_stmt).all())

    kw_stmt = select(KeywordMaster).order_by(KeywordMaster.category.asc(), KeywordMaster.keyword.asc())
    if keyword_ids:
        kw_stmt = kw_stmt.where(KeywordMaster.id.in_(keyword_ids))
    all_keywords = list(db.scalars(kw_stmt).all())

    metric_stmt = select(KeywordMetric).order_by(KeywordMetric.search_period.asc())
    if keyword_ids:
        metric_stmt = metric_stmt.where(KeywordMetric.keyword_id.in_(keyword_ids))
    if location_names and all_locs:
        metric_stmt = metric_stmt.where(
            KeywordMetric.location_id.in_([loc.id for loc in all_locs])
        )

    metrics = list(db.scalars(metric_stmt).all())

    kw_by_id = {k.id: k for k in all_keywords}
    loc_by_id = {loc.id: loc for loc in all_locs}

    all_periods = sorted({m.search_period for m in metrics})
    resolved_period = analysis_period or (
        f"{all_periods[0]}..{all_periods[-1]}"
        if len(all_periods) > 1
        else (all_periods[0] if all_periods else "no_data")
    )

    # Group metrics by (keyword_id, location_id) — preserving NULL location_id for city-wide keywords
    grouped: dict[tuple[int, Optional[int]], list[KeywordMetric]] = {}
    for m in metrics:
        if m.keyword_id not in kw_by_id:
            continue
        if m.location_id is not None and m.location_id not in loc_by_id:
            continue
        grouped.setdefault((m.keyword_id, m.location_id), []).append(m)

    kw_loc_stats: list[KeywordLocationStats] = []
    for (kw_id, loc_id), grp in grouped.items():
        kw = kw_by_id[kw_id]
        loc = loc_by_id.get(loc_id) if loc_id is not None else None
        loc_display_name = loc.name if loc is not None else "Chennai (City-Wide)"
        periods = sorted({m.search_period for m in grp})
        sources = sorted({m.source_type for m in grp})
        provenance_notes = sorted({m.provenance for m in grp})

        vols = [m.average_monthly_searches for m in grp if m.average_monthly_searches is not None]
        g_avgs = [m.google_reported_avg_searches for m in grp if m.google_reported_avg_searches is not None]
        trends = [Decimal(str(m.trend_interest)) for m in grp if m.trend_interest is not None]
        comp_indices = [
            Decimal(str(m.competition_index)) for m in grp if m.competition_index is not None
        ]
        comp_levels = [m.competition_level for m in grp if m.competition_level]
        currencies = [m.currency_code for m in grp if m.currency_code]
        geo_scopes = [m.geo_scope for m in grp if m.geo_scope]
        geo_targets = [m.geo_target_constant for m in grp if m.geo_target_constant]
        lang_consts = [m.language_constant for m in grp if m.language_constant]

        mean_vol = (
            (Decimal(sum(vols)) / Decimal(len(vols))).quantize(Decimal("0.01"))
            if vols
            else None
        )
        mean_trend = (
            (sum(trends) / Decimal(len(trends))).quantize(Decimal("0.01"))
            if trends
            else None
        )
        latest_comp_idx = comp_indices[-1] if comp_indices else None
        latest_comp_lvl = comp_levels[-1] if comp_levels else None

        direction, vol_pct, trend_delta = _determine_trend_from_series(grp)
        mom_pct, three_mo_pct, yoy_pct = _compute_period_growth_metrics(grp)
        # Flag low-volume volatility: Google Ads rounds small volumes to buckets of 10
        is_low_vol_volatile = bool(vols and vols[0] < 100 and vol_pct is not None)
        bid_lows = [m.low_top_of_page_bid_micros for m in grp if m.low_top_of_page_bid_micros is not None]
        bid_highs = [m.high_top_of_page_bid_micros for m in grp if m.high_top_of_page_bid_micros is not None]
        collected_ts = [m.collected_at.isoformat() for m in grp if m.collected_at is not None]
        conf = _compute_confidence(
            source_types=set(sources),
            distinct_period_count=len(periods),
            has_volume=bool(vols),
            has_competition=bool(comp_indices or comp_levels),
            has_trends=bool(trends),
        )
        breakdown = compute_opportunity_score(
            mean_monthly_searches=mean_vol,
            mean_trend_interest=mean_trend,
            trend_direction=direction,
            competition_index=latest_comp_idx,
            competition_level=latest_comp_lvl,
            distinct_period_count=len(periods),
            confidence_score=conf,
        )

        kw_loc_stats.append(
            KeywordLocationStats(
                keyword_id=kw.id,
                keyword=kw.keyword,
                category=kw.category,
                location_id=loc.id if loc is not None else None,
                location_name=loc_display_name,
                source_types=sources,
                provenance_notes=provenance_notes,
                distinct_periods=periods,
                latest_avg_monthly_searches=vols[-1] if vols else None,
                mean_avg_monthly_searches=mean_vol,
                google_reported_avg_searches=g_avgs[-1] if g_avgs else None,
                volume_change_pct=vol_pct,
                observed_period_growth_pct=vol_pct,
                latest_trend_interest=trends[-1] if trends else None,
                mean_trend_interest=mean_trend,
                trend_point_delta=trend_delta,
                latest_competition_level=latest_comp_lvl,
                latest_competition_index=latest_comp_idx,
                trend_direction=direction,
                score_breakdown=breakdown,
                keyword_type=kw.keyword_type,
                geo_scope=geo_scopes[-1] if geo_scopes else ("corridor_specific" if loc is not None else "city_wide"),
                geo_target_constant=geo_targets[-1] if geo_targets else None,
                language_constant=lang_consts[-1] if lang_consts else None,
                currency_code=currencies[-1] if currencies else None,
                mom_growth_pct=mom_pct,
                three_month_change_pct=three_mo_pct,
                yoy_growth_pct=yoy_pct,
                is_low_volume_volatile=is_low_vol_volatile,
                latest_low_bid_micros=bid_lows[-1] if bid_lows else None,
                latest_high_bid_micros=bid_highs[-1] if bid_highs else None,
                last_collected_at=max(collected_ts) if collected_ts else None,
            )
        )

    # Location summaries across all monitored locations (including those with 0 metrics)
    location_summaries: list[LocationDemandSummary] = []
    for loc in all_locs:
        loc_stats = [s for s in kw_loc_stats if s.location_id == loc.id]
        loc_metrics = [m for m in metrics if m.location_id == loc.id]
        loc_periods = sorted({m.search_period for m in loc_metrics})
        loc_sources = {m.source_type for m in loc_metrics}
        loc_vols = [
            m.average_monthly_searches for m in loc_metrics if m.average_monthly_searches is not None
        ]
        loc_trends = [
            Decimal(str(m.trend_interest)) for m in loc_metrics if m.trend_interest is not None
        ]

        rising = sum(1 for s in loc_stats if s.trend_direction == TrendDirection.RISING.value)
        declining = sum(1 for s in loc_stats if s.trend_direction == TrendDirection.DECLINING.value)
        stable = sum(1 for s in loc_stats if s.trend_direction == TrendDirection.STABLE.value)
        insuff = sum(
            1 for s in loc_stats if s.trend_direction == TrendDirection.INSUFFICIENT_DATA.value
        )

        if not loc_stats or (rising + declining + stable == 0):
            loc_dir = TrendDirection.INSUFFICIENT_DATA.value
        elif rising > declining and rising >= stable:
            loc_dir = TrendDirection.RISING.value
        elif declining > rising and declining >= stable:
            loc_dir = TrendDirection.DECLINING.value
        else:
            loc_dir = TrendDirection.STABLE.value

        loc_mean_vol = (
            (Decimal(sum(loc_vols)) / Decimal(len(loc_vols))).quantize(Decimal("0.01"))
            if loc_vols
            else None
        )
        loc_mean_trend = (
            (sum(loc_trends) / Decimal(len(loc_trends))).quantize(Decimal("0.01"))
            if loc_trends
            else None
        )
        loc_geos = [m.geo_target_constant for m in loc_metrics if m.geo_target_constant]
        primary_loc_geo = loc_geos[-1] if loc_geos else None
        loc_assigned_count = max(1, len(loc_stats))
        loc_with_monthly = len(
            {
                m.keyword_id
                for m in loc_metrics
                if m.search_period != "rolling_12m" and m.average_monthly_searches is not None
            }
        )
        loc_completeness_ratio = loc_with_monthly / loc_assigned_count if loc_stats else 0.0
        loc_conf = _compute_confidence(
            source_types=loc_sources,
            distinct_period_count=len(loc_periods),
            has_volume=bool(loc_vols),
            has_competition=any(
                m.competition_index is not None or m.competition_level for m in loc_metrics
            ),
            has_trends=bool(loc_trends),
            geo_target_constant=primary_loc_geo,
            completeness_ratio=loc_completeness_ratio if loc_stats else None,
        )
        loc_comp_idxs = [
            Decimal(str(m.competition_index))
            for m in loc_metrics
            if m.competition_index is not None
        ]
        loc_mean_comp = (
            (sum(loc_comp_idxs) / Decimal(len(loc_comp_idxs))).quantize(Decimal("0.01"))
            if loc_comp_idxs
            else None
        )
        loc_score = compute_opportunity_score(
            mean_monthly_searches=loc_mean_vol,
            mean_trend_interest=loc_mean_trend,
            trend_direction=loc_dir,
            competition_index=loc_mean_comp,
            competition_level=None,
            distinct_period_count=len(loc_periods),
            confidence_score=loc_conf,
        )

        ranked_kws = sorted(
            loc_stats,
            key=lambda s: (
                s.mean_avg_monthly_searches or Decimal("-1"),
                s.mean_trend_interest or Decimal("-1"),
            ),
            reverse=True,
        )
        location_summaries.append(
            LocationDemandSummary(
                location_id=loc.id,
                location_name=loc.name,
                district=loc.district,
                corridor=loc.corridor,
                tracked_keyword_count=len(loc_stats),
                metric_record_count=len(loc_metrics),
                distinct_periods=loc_periods,
                max_monthly_searches=max(loc_vols) if loc_vols else None,
                mean_monthly_searches=loc_mean_vol,
                mean_trend_interest=loc_mean_trend,
                rising_keyword_count=rising,
                declining_keyword_count=declining,
                stable_keyword_count=stable,
                insufficient_keyword_count=insuff,
                trend_direction=loc_dir,
                opportunity_score=loc_score.opportunity_score,
                confidence_score=loc_conf,
                score_explanation=loc_score.explanation,
                top_keywords=[s.keyword for s in ranked_kws[:5]],
            )
        )

    # Category summaries
    categories = sorted({k.category for k in all_keywords})
    category_summaries: list[CategoryDemandSummary] = []
    for cat in categories:
        cat_kw_ids = {k.id for k in all_keywords if k.category == cat}
        cat_metrics = [m for m in metrics if m.keyword_id in cat_kw_ids]
        cat_vols = [
            m.average_monthly_searches for m in cat_metrics if m.average_monthly_searches is not None
        ]
        cat_trends = [
            Decimal(str(m.trend_interest)) for m in cat_metrics if m.trend_interest is not None
        ]
        cat_periods = {m.search_period for m in cat_metrics}
        category_summaries.append(
            CategoryDemandSummary(
                category=cat,
                keyword_count=len(cat_kw_ids),
                metric_record_count=len(cat_metrics),
                mean_monthly_searches=(
                    (Decimal(sum(cat_vols)) / Decimal(len(cat_vols))).quantize(Decimal("0.01"))
                    if cat_vols
                    else None
                ),
                mean_trend_interest=(
                    (sum(cat_trends) / Decimal(len(cat_trends))).quantize(Decimal("0.01"))
                    if cat_trends
                    else None
                ),
                has_sufficient_data=len(cat_periods) >= MIN_PERIODS_FOR_TREND
                and (bool(cat_vols) or bool(cat_trends)),
            )
        )

    return AggregatedSearchDataset(
        analysis_period=resolved_period,
        total_metrics=len(metrics),
        total_keywords_with_data=len({s.keyword_id for s in kw_loc_stats}),
        total_locations_with_data=len({s.location_id for s in kw_loc_stats if s.location_id is not None}),
        source_types_present=sorted({m.source_type for m in metrics}),
        keyword_location_stats=kw_loc_stats,
        location_summaries=location_summaries,
        category_summaries=category_summaries,
    )
