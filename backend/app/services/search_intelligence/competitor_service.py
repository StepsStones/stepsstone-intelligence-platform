"""DB-backed Competitor Brand/Project management & StepsStone brand visibility analysis."""

from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.search_enums import SearchSourceType
from app.models.search_intelligence import (
    CompetitorBrand,
    CompetitorProject,
    KeywordMaster,
    KeywordMetric,
)
from app.services.search_intelligence.analytics_service import DEFAULT_COMPETITOR_BRANDS


def _norm(name: str) -> str:
    return " ".join(name.strip().lower().split())


def seed_default_competitor_brands(db: Session) -> int:
    """Idempotently seed the 9 verified competitor brands (zero fabricated projects)."""
    existing = set(db.scalars(select(CompetitorBrand.normalized_name)).all())
    inserted = 0
    for item in DEFAULT_COMPETITOR_BRANDS:
        raw_name = item["name"]
        display_name = "StepsStone Promoters" if raw_name == "StepsStone" else raw_name
        norm = _norm(raw_name)
        if norm in existing or _norm(display_name) in existing:
            continue
        db.add(
            CompetitorBrand(
                name=display_name,
                normalized_name=_norm(display_name),
                is_own_brand=bool(item.get("is_own_brand")),
                segment_focus=item.get("segment"),
                verification_status="verified",
                is_active=True,
            )
        )
        existing.add(_norm(display_name))
        inserted += 1
    if inserted:
        db.commit()
    return inserted


def build_competitor_intelligence_snapshot(db: Session) -> dict[str, Any]:
    """Compute own-brand vs competitor-branded search intelligence strictly from PostgreSQL."""
    seed_default_competitor_brands(db)

    brands = list(
        db.scalars(select(CompetitorBrand).order_by(CompetitorBrand.is_own_brand.desc(), CompetitorBrand.name.asc())).all()
    )
    all_kws = list(db.scalars(select(KeywordMaster)).all())
    all_metrics = list(
        db.scalars(
            select(KeywordMetric).where(
                KeywordMetric.source_type == SearchSourceType.GOOGLE_ADS_API.value
            )
        ).all()
    )

    metrics_by_kw: dict[int, list[KeywordMetric]] = {}
    for m in all_metrics:
        metrics_by_kw.setdefault(m.keyword_id, []).append(m)

    brand_rows: list[dict[str, Any]] = []
    own_total_volume = 0
    comp_total_volume = 0
    own_comparable_geo = set()
    comp_comparable_geo = set()

    for b in brands:
        match_token = "stepsstone" if b.is_own_brand else b.name.lower().replace(" ", "")
        matched_kws = [
            kw
            for kw in all_kws
            if (kw.competitor_brand and _norm(kw.competitor_brand) in (b.normalized_name, match_token, b.name.lower().replace(" promoters", "").strip()))
            or match_token in kw.normalized_keyword.replace(" ", "")
        ]
        # Deduplicate by keyword id
        seen_ids = set()
        unique_kws = []
        for kw in matched_kws:
            if kw.id not in seen_ids:
                seen_ids.add(kw.id)
                unique_kws.append(kw)

        valid_monthly_vols: list[int] = []
        google_reported_avgs: list[int] = []
        comp_levels: list[str] = []
        geos: set[str] = set()
        monthly_by_period: dict[str, list[int]] = {}
        last_collected: Optional[str] = None
        kws_with_valid_data = 0

        for kw in unique_kws:
            kw_ms = metrics_by_kw.get(kw.id, [])
            kw_monthly = [
                m for m in kw_ms if m.search_period != "rolling_12m" and m.average_monthly_searches is not None
            ]
            if kw_monthly:
                kws_with_valid_data += 1
            for m in kw_ms:
                if m.geo_target_constant:
                    geos.add(m.geo_target_constant)
                if m.competition_level:
                    comp_levels.append(m.competition_level)
                if m.google_reported_avg_searches is not None:
                    google_reported_avgs.append(m.google_reported_avg_searches)
                if m.collected_at:
                    iso = m.collected_at.isoformat()
                    if last_collected is None or iso > last_collected:
                        last_collected = iso
            for m in kw_monthly:
                valid_monthly_vols.append(m.average_monthly_searches or 0)
                monthly_by_period.setdefault(m.search_period, []).append(m.average_monthly_searches or 0)

        sorted_periods = sorted(monthly_by_period.keys())
        mom_growth = None
        obs_growth = None
        latest_total = 0
        if sorted_periods:
            latest_p = sorted_periods[-1]
            latest_total = sum(monthly_by_period[latest_p])
            if len(sorted_periods) >= 2:
                prev_total = sum(monthly_by_period[sorted_periods[-2]])
                first_total = sum(monthly_by_period[sorted_periods[0]])
                if prev_total > 0:
                    mom_growth = round(((latest_total - prev_total) / prev_total) * 100.0, 2)
                if first_total > 0:
                    obs_growth = round(((latest_total - first_total) / first_total) * 100.0, 2)

        calc_avg = (
            round(sum(valid_monthly_vols) / len(valid_monthly_vols), 2)
            if valid_monthly_vols
            else None
        )
        g_avg = (
            round(sum(google_reported_avgs) / len(google_reported_avgs), 1)
            if google_reported_avgs
            else None
        )
        cov_pct = round((kws_with_valid_data / len(unique_kws)) * 100.0, 1) if unique_kws else 0.0
        primary_comp = max(set(comp_levels), key=comp_levels.count) if comp_levels else None

        if b.is_own_brand:
            own_total_volume += latest_total
            own_comparable_geo.update(geos)
        else:
            comp_total_volume += latest_total
            comp_comparable_geo.update(geos)

        # Confidence reflects real valid monthly coverage & period depth
        if not unique_kws or kws_with_valid_data == 0:
            conf = 0.0
        else:
            depth = min(1.0, len(sorted_periods) / 12.0)
            conf = round((0.40 + 0.30 * depth + 0.20 * (cov_pct / 100.0)), 2)

        brand_rows.append(
            {
                "id": b.id,
                "name": b.name,
                "is_own_brand": b.is_own_brand,
                "segment": b.segment_focus,
                "segment_focus": b.segment_focus,
                "website_url": b.website_url,
                "source_reference": b.source_reference,
                "verification_status": b.verification_status,
                "is_active": b.is_active,
                "project_count": len(b.projects),
                "tracked_keywords": [kw.keyword for kw in unique_kws],
                "tracked_keyword_count": len(unique_kws),
                "keywords_with_valid_data": kws_with_valid_data,
                "data_coverage_pct": cov_pct,
                "has_metrics": len(valid_monthly_vols) > 0,
                "google_reported_avg_searches": g_avg,
                "avg_monthly_searches": calc_avg,
                "calculated_avg_monthly_searches": calc_avg,
                "latest_period_total_searches": latest_total if sorted_periods else None,
                "mom_growth_pct": mom_growth,
                "observed_period_growth_pct": obs_growth,
                "advertising_competition": primary_comp,
                "geo_targets": sorted(geos),
                "confidence_score": conf,
                "last_collected_at": last_collected,
                "period_count": len(sorted_periods),
            }
        )

    combined_branded_total = own_total_volume + comp_total_volume
    share_comparable = bool(
        own_comparable_geo
        and comp_comparable_geo
        and own_comparable_geo == comp_comparable_geo
        and combined_branded_total > 0
    )
    own_branded_share_pct = (
        round((own_total_volume / combined_branded_total) * 100.0, 2)
        if share_comparable
        else None
    )

    return {
        "brands": brand_rows,
        "own_brand_summary": {
            "latest_total_branded_searches": own_total_volume if own_comparable_geo else None,
            "competitor_total_branded_searches": comp_total_volume if comp_comparable_geo else None,
            "share_of_observed_branded_searches_pct": own_branded_share_pct,
            "share_is_comparable": share_comparable,
            "geo_targets_own": sorted(own_comparable_geo),
            "geo_targets_competitors": sorted(comp_comparable_geo),
            "note": (
                "Share of observed branded Google search volume ONLY (NOT overall real-estate market share, "
                "revenue, sales, organic SEO rankings, or LLM recommendation visibility)."
            ),
        },
        "disclaimer": (
            "Branded search volume indicates online Google search interest only. "
            "It does not represent actual market share, sales performance, revenue, developer quality, "
            "or LLM recommendation ranking."
        ),
    }
