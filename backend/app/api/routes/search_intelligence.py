"""FastAPI routes for Module 2 (Google Search Data Intelligence AI)."""

import hmac
import logging
from typing import Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Response,
    Security,
    status,
)
from fastapi.security import APIKeyHeader
from sqlalchemy.orm import Session

from app.core.auth import require_admin_user, require_authenticated_user
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.infrastructure import MonitoredLocation
from app.schemas.search_intelligence import (
    GoogleAdsHistoricalMetricsRequest,
    GoogleAdsHistoricalMetricsResponse,
    GoogleAdsKeywordIdeasRequest,
    GoogleAdsKeywordIdeasResponse,
    GoogleAdsKeywordResultRead,
    GoogleAdsStatusResponse,
    KeywordCreateRequest,
    KeywordDetailResponse,
    KeywordRead,
    KeywordResearchRunRead,
    KeywordUpdateRequest,
    MonthlySearchVolumeRead,
    PaginatedKeywordsResponse,
    PaginatedMetricsResponse,
    PaginatedReportsResponse,
    PaginatedRunsResponse,
    SearchAnalysisRunRequest,
    SearchAnalysisRunResponse,
    SearchLocationSummaryRead,
    SearchReportRead,
    SearchResearchStartRequest,
    SearchSummaryResponse,
)
from app.services.search_intelligence import analytics_service, query_service
from app.services.search_intelligence.adapters.base import (
    AdapterError,
    GoogleAdsKeywordMetricResult,
    GoogleAdsKeywordRequest,
)
from app.services.search_intelligence.adapters.google_ads_adapter import GoogleAdsAdapter
from app.services.search_intelligence.collection_service import (
    DEFAULT_CHENNAI_GEO_TARGET,
    persist_google_ads_results,
    resolve_geo_target_for_location,
)

logger = logging.getLogger(__name__)

webhook_secret_scheme = APIKeyHeader(
    name="X-N8N-Webhook-Secret",
    auto_error=False,
    description="Shared authorization secret configured via N8N_WEBHOOK_SECRET in .env.",
)


def require_search_trigger_auth(
    provided_secret: Optional[str] = Security(webhook_secret_scheme),
    settings: Settings = Depends(get_settings),
) -> None:
    """Protect paid Google Ads / OpenAI trigger endpoints using N8N_WEBHOOK_SECRET."""
    expected = (settings.n8n_webhook_secret or "").strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Trigger authorization is not configured. Set N8N_WEBHOOK_SECRET in .env "
                "before invoking paid search collection or AI analysis endpoints."
            ),
        )
    if not provided_secret or not hmac.compare_digest(provided_secret, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-N8N-Webhook-Secret header.",
        )


router = APIRouter(
    prefix="/search-intelligence",
    tags=["Module 2: Search Intelligence"],
    dependencies=[Depends(require_authenticated_user)],
)


# ---------------------------------------------------------------------------
# Dashboard & Metrics
# ---------------------------------------------------------------------------


@router.get(
    "/summary",
    response_model=SearchSummaryResponse,
    summary="Get Module 2 search intelligence summary",
)
def get_summary(db: Session = Depends(get_db)) -> SearchSummaryResponse:
    """Return tracked keyword counts, metrics volume, source breakdown, and latest run/report."""
    return query_service.get_search_summary(db)


@router.get(
    "/keywords",
    response_model=PaginatedKeywordsResponse,
    summary="List, search, and filter tracked keywords",
)
def list_keywords(
    q: Optional[str] = Query(default=None, description="Search keyword text, brand, or description"),
    category: Optional[str] = Query(default=None, description="Filter by keyword category"),
    location_id: Optional[int] = Query(default=None, ge=1, description="Filter by monitored location ID"),
    is_active: Optional[bool] = Query(default=None, description="Filter active/inactive keywords"),
    keyword_type: Optional[str] = Query(default=None, description="city_wide, corridor_specific, own_brand, competitor_branded"),
    search_intent: Optional[str] = Query(default=None, description="Buyer search intent filter"),
    competitor_brand: Optional[str] = Query(default=None, description="Brand filter"),
    priority: Optional[str] = Query(default=None, pattern="^(high|medium|low)$"),
    collection_status: Optional[str] = Query(
        default=None, pattern="^(collected|unavailable|pending|stale|failed)$"
    ),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    sort_by: str = Query(
        default="keyword",
        pattern="^(keyword|category|created_at|updated_at)$",
    ),
    sort_order: str = Query(default="asc", pattern="^(asc|desc)$"),
    db: Session = Depends(get_db),
) -> PaginatedKeywordsResponse:
    """Return paginated tracked keywords with latest observed metrics."""
    return query_service.list_keywords(
        db,
        q=q,
        category=category,
        location_id=location_id,
        is_active=is_active,
        keyword_type=keyword_type,
        search_intent=search_intent,
        competitor_brand=competitor_brand,
        priority=priority,
        collection_status=collection_status,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.post(
    "/keywords",
    response_model=KeywordRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a tracked keyword",
)
def create_keyword(
    payload: KeywordCreateRequest,
    db: Session = Depends(get_db),
) -> KeywordRead:
    """Create a new keyword in keyword_master."""
    return query_service.create_keyword(db, payload)


@router.patch(
    "/keywords/{keyword_id}",
    response_model=KeywordRead,
    summary="Update or activate/deactivate a tracked keyword",
)
def update_keyword(
    keyword_id: int,
    payload: KeywordUpdateRequest,
    db: Session = Depends(get_db),
) -> KeywordRead:
    """Update keyword text, category, location link, or active state."""
    return query_service.update_keyword(db, keyword_id, payload)


@router.get(
    "/keywords/{keyword_id}",
    response_model=KeywordDetailResponse,
    summary="Get keyword details, metrics, and trend analyses",
)
def get_keyword_detail(
    keyword_id: int,
    db: Session = Depends(get_db),
) -> KeywordDetailResponse:
    """Return detailed metric history and trend analyses for a tracked keyword."""
    return query_service.get_keyword_detail(db, keyword_id)


@router.get(
    "/locations",
    response_model=list[SearchLocationSummaryRead],
    summary="Get search demand summary across monitored locations",
)
def list_search_locations(db: Session = Depends(get_db)) -> list[SearchLocationSummaryRead]:
    """Compare observed search demand, trend direction, and opportunity scores across corridors."""
    return query_service.list_search_locations(db)


@router.get(
    "/locations/{location_id}/keywords",
    summary="Get ranked keywords and demand metrics for a specific monitored location",
)
def get_location_keyword_ranking(
    location_id: int,
    q: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    sort_by: str = Query(default="avg_monthly_searches", pattern="^(avg_monthly_searches|latest_month_searches|growth_pct|keyword)$"),
    sort_order: str = Query(default="desc", pattern="^(asc|desc)$"),
    db: Session = Depends(get_db),
) -> dict:
    """Return PostgreSQL-verified keyword ranking for a selected Chennai corridor."""
    from sqlalchemy import select
    from app.models.search_intelligence import KeywordMaster, KeywordMetric
    from app.services.search_intelligence.analytics_service import (
        CORRIDOR_GEO_METADATA,
        GEO_TARGET_NAMES,
    )

    loc = db.get(MonitoredLocation, location_id)
    if loc is None:
        raise HTTPException(status_code=404, detail=f"Monitored location {location_id} not found.")

    kws = list(
        db.scalars(
            select(KeywordMaster).where(
                KeywordMaster.location_id == location_id,
                KeywordMaster.is_active.is_(True),
            )
        ).all()
    )
    kw_ids = [k.id for k in kws]
    metrics_by_kw: dict[int, list[KeywordMetric]] = {}
    if kw_ids:
        for m in db.scalars(
            select(KeywordMetric)
            .where(KeywordMetric.keyword_id.in_(kw_ids))
            .order_by(KeywordMetric.search_period.asc())
        ).all():
            metrics_by_kw.setdefault(m.keyword_id, []).append(m)

    available_rows: list[dict] = []
    unavailable_rows: list[dict] = []

    for kw in kws:
        if q and q.strip() and q.strip().lower() not in kw.keyword.lower():
            continue
        if category and category.strip() and kw.category.lower() != category.strip().lower():
            continue

        ms = metrics_by_kw.get(kw.id, [])
        monthly = [
            m for m in ms if m.search_period != "rolling_12m" and m.average_monthly_searches is not None
        ]
        monthly.sort(key=lambda x: x.search_period)

        latest_m = monthly[-1] if monthly else (ms[-1] if ms else None)
        g_avgs = [m.google_reported_avg_searches for m in ms if m.google_reported_avg_searches is not None]
        google_avg = g_avgs[-1] if g_avgs else None

        if not monthly:
            unavailable_rows.append(
                {
                    "keyword_id": kw.id,
                    "keyword": kw.keyword,
                    "category": kw.category,
                    "keyword_type": kw.keyword_type,
                    "search_intent": kw.search_intent,
                    "competitor_brand": kw.competitor_brand,
                    "avg_monthly_searches": None,
                    "google_reported_avg_searches": google_avg,
                    "latest_month_searches": None,
                    "latest_period": None,
                    "growth_pct": None,
                    "mom_growth_pct": None,
                    "trend": "unavailable",
                    "competition_level": latest_m.competition_level if latest_m else None,
                    "currency_code": latest_m.currency_code if latest_m else None,
                    "low_bid_micros": latest_m.low_top_of_page_bid_micros if latest_m else None,
                    "high_bid_micros": latest_m.high_top_of_page_bid_micros if latest_m else None,
                    "last_updated": latest_m.collected_at.isoformat() if latest_m and latest_m.collected_at else None,
                    "is_low_volume_volatile": False,
                }
            )
            continue

        vols = [m.average_monthly_searches or 0 for m in monthly]
        calc_avg = round(sum(vols) / len(vols), 1)
        first_v = vols[0]
        last_v = vols[-1]
        prev_v = vols[-2] if len(vols) >= 2 else None
        growth_pct = round(((last_v - first_v) / first_v) * 100.0, 1) if first_v > 0 else None
        mom_pct = round(((last_v - prev_v) / prev_v) * 100.0, 1) if (prev_v is not None and prev_v > 0) else None

        if growth_pct is None:
            trend = "steady"
        elif growth_pct >= 10.0:
            trend = "rising"
        elif growth_pct <= -10.0:
            trend = "declining"
        else:
            trend = "steady"

        available_rows.append(
            {
                "keyword_id": kw.id,
                "keyword": kw.keyword,
                "category": kw.category,
                "keyword_type": kw.keyword_type,
                "search_intent": kw.search_intent,
                "competitor_brand": kw.competitor_brand,
                "avg_monthly_searches": calc_avg,
                "google_reported_avg_searches": google_avg,
                "latest_month_searches": last_v,
                "latest_period": monthly[-1].search_period,
                "growth_pct": growth_pct,
                "mom_growth_pct": mom_pct,
                "trend": trend,
                "competition_level": monthly[-1].competition_level,
                "currency_code": monthly[-1].currency_code,
                "low_bid_micros": monthly[-1].low_top_of_page_bid_micros,
                "high_bid_micros": monthly[-1].high_top_of_page_bid_micros,
                "last_updated": monthly[-1].collected_at.isoformat() if monthly[-1].collected_at else None,
                "is_low_volume_volatile": bool(first_v < 100 and growth_pct is not None),
                "sparkline": vols,
                "sparkline_periods": [m.search_period for m in monthly],
            }
        )

    reverse = sort_order == "desc"
    sort_key_map = {
        "avg_monthly_searches": lambda r: (r["avg_monthly_searches"] is not None, r["avg_monthly_searches"] or -1),
        "latest_month_searches": lambda r: (r["latest_month_searches"] is not None, r["latest_month_searches"] or -1),
        "growth_pct": lambda r: (r["growth_pct"] is not None, r["growth_pct"] if r["growth_pct"] is not None else -99999),
        "keyword": lambda r: r["keyword"].lower(),
    }
    available_rows.sort(key=sort_key_map[sort_by], reverse=reverse)
    for idx, row in enumerate(available_rows, start=1):
        row["rank"] = idx

    # Aggregate 12-month location trend (generic property keywords, excluding unavailable)
    monthly_bucket: dict[str, list[int]] = {}
    cat_bucket: dict[str, list[int]] = {}
    for row_kw in kws:
        if row_kw.keyword_type == "competitor_branded":
            continue
        for m in metrics_by_kw.get(row_kw.id, []):
            if m.search_period != "rolling_12m" and m.average_monthly_searches is not None:
                monthly_bucket.setdefault(m.search_period, []).append(m.average_monthly_searches)
                cat_bucket.setdefault(row_kw.category, []).append(m.average_monthly_searches)

    location_trend = [
        {"period": p, "avg_searches": round(sum(vs) / len(vs), 1), "total_searches": sum(vs)}
        for p, vs in sorted(monthly_bucket.items())
    ]
    category_breakdown = sorted(
        [
            {"category": c, "avg_monthly_searches": round(sum(vs) / len(vs), 1), "total_volume": sum(vs)}
            for c, vs in cat_bucket.items()
        ],
        key=lambda x: x["avg_monthly_searches"],
        reverse=True,
    )

    # Fetch relevant Module 1 infrastructure developments (read-only)
    from app.models.infrastructure import InfrastructureProject, ProjectLocationMapping
    infra_rows = db.execute(
        select(InfrastructureProject.id, InfrastructureProject.project_name, InfrastructureProject.category, InfrastructureProject.status)
        .join(ProjectLocationMapping, ProjectLocationMapping.project_id == InfrastructureProject.id)
        .where(ProjectLocationMapping.location_id == location_id)
        .limit(5)
    ).all()

    geo_meta = CORRIDOR_GEO_METADATA.get(loc.normalized_name, {})
    geo_const = geo_meta.get("geo_target", "geoTargetConstants/1007809")

    return {
        "location_id": loc.id,
        "location_name": loc.name,
        "district": loc.district,
        "corridor": loc.corridor,
        "latitude": loc.latitude,
        "longitude": loc.longitude,
        "search_audience": GEO_TARGET_NAMES.get(geo_const, geo_const),
        "geo_target_constant": geo_const,
        "ranked_keywords": available_rows,
        "unavailable_keywords": unavailable_rows,
        "most_searched": available_rows[0] if available_rows else None,
        "location_trend": location_trend,
        "category_breakdown": category_breakdown,
        "infrastructure_projects": [
            {"id": r.id, "project_name": r.project_name, "category": r.category, "status": r.status}
            for r in infra_rows
        ],
        "categories_available": sorted({k.category for k in kws}),
    }


@router.get(
    "/metrics",
    response_model=PaginatedMetricsResponse,
    summary="Query collected keyword metrics",
)
def list_metrics(
    keyword_id: Optional[int] = Query(default=None, ge=1),
    location_id: Optional[int] = Query(default=None, ge=1),
    source_type: Optional[str] = Query(default=None),
    search_period: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None, description="Search keyword, location, or provenance"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    sort_by: str = Query(
        default="search_period",
        pattern="^(search_period|average_monthly_searches|trend_interest|collected_at)$",
    ),
    sort_order: str = Query(default="desc", pattern="^(asc|desc)$"),
    db: Session = Depends(get_db),
) -> PaginatedMetricsResponse:
    """Return paginated historical keyword metrics with provenance and filtering."""
    return query_service.list_metrics(
        db,
        keyword_id=keyword_id,
        location_id=location_id,
        source_type=source_type,
        search_period=search_period,
        q=q,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
    )


# ---------------------------------------------------------------------------
# AI Reports
# ---------------------------------------------------------------------------


@router.get(
    "/reports/latest",
    response_model=Optional[SearchReportRead],
    summary="Get latest search intelligence report",
)
def get_latest_report(db: Session = Depends(get_db)) -> Optional[SearchReportRead]:
    """Return the most recently generated search intelligence report, or null if none exist."""
    return query_service.get_latest_report(db)


@router.get(
    "/reports",
    response_model=PaginatedReportsResponse,
    summary="List search intelligence reports",
)
def list_reports(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> PaginatedReportsResponse:
    """Return paginated search intelligence reports ordered newest first."""
    return query_service.list_reports(db, page=page, page_size=page_size)


@router.get(
    "/reports/{report_id}",
    response_model=SearchReportRead,
    summary="Get search intelligence report details",
)
def get_report(
    report_id: int,
    db: Session = Depends(get_db),
) -> SearchReportRead:
    """Return full executive summary, structured findings, and recommendations for a report."""
    return query_service.get_report_by_id(db, report_id)


# ---------------------------------------------------------------------------
# Research Execution
# ---------------------------------------------------------------------------


@router.post(
    "/research/start",
    response_model=KeywordResearchRunRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start Module 2 keyword collection run",
    dependencies=[Depends(require_search_trigger_auth)],
)
def start_search_research(
    background_tasks: BackgroundTasks,
    payload: SearchResearchStartRequest = SearchResearchStartRequest(),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> KeywordResearchRunRead:
    """Start a protected keyword metric collection run (background by default)."""
    logger.info(
        "Starting Module 2 research run (trigger=%s, background=%s, ads=%s, trends=%s)",
        payload.trigger_type,
        payload.background,
        payload.include_google_ads,
        payload.include_google_trends,
    )
    return query_service.start_research_run(
        db,
        payload,
        background_tasks=background_tasks,
        settings=settings,
    )


@router.get(
    "/research/runs",
    response_model=PaginatedRunsResponse,
    summary="List keyword research runs",
)
def list_research_runs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> PaginatedRunsResponse:
    """Return paginated keyword research run audit history."""
    return query_service.list_research_runs(db, page=page, page_size=page_size)


@router.get(
    "/research/runs/{run_id}",
    response_model=KeywordResearchRunRead,
    summary="Get keyword research run status",
)
def get_research_run(
    run_id: int,
    db: Session = Depends(get_db),
) -> KeywordResearchRunRead:
    """Return execution status, counts, and error details for a research run."""
    return query_service.get_research_run(db, run_id)


# ---------------------------------------------------------------------------
# AI Analysis
# ---------------------------------------------------------------------------


@router.post(
    "/analysis/run",
    response_model=SearchAnalysisRunResponse,
    summary="Run GPT-6.2 Astra search intelligence analysis",
    dependencies=[Depends(require_search_trigger_auth)],
)
def run_search_analysis(
    payload: SearchAnalysisRunRequest = SearchAnalysisRunRequest(),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> SearchAnalysisRunResponse:
    """Trigger GPT-6.2 Astra analysis on collected metrics (handles insufficient data cleanly)."""
    logger.info(
        "Running Module 2 AI analysis (research_run_id=%s, period=%s)",
        payload.research_run_id,
        payload.analysis_period,
    )
    return query_service.run_ai_analysis(db, payload, settings=settings)


# ---------------------------------------------------------------------------
# Google Ads REST API v26 Direct Keyword Research (Read-Only)
# ---------------------------------------------------------------------------


def _resolve_location_and_geos(
    db: Session,
    *,
    location_id: Optional[int],
    geo_target_constants: Optional[list[str]],
) -> tuple[Optional[MonitoredLocation], list[str]]:
    location: Optional[MonitoredLocation] = None
    if location_id is not None:
        location = db.get(MonitoredLocation, location_id)
        if location is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Monitored location {location_id} not found.",
            )

    if geo_target_constants:
        geos = [g.strip() for g in geo_target_constants if g and g.strip()]
    elif location is not None:
        geos = [resolve_geo_target_for_location(location)]
    else:
        geos = [DEFAULT_CHENNAI_GEO_TARGET]

    return location, geos


def _to_google_ads_result_read(item: GoogleAdsKeywordMetricResult) -> GoogleAdsKeywordResultRead:
    return GoogleAdsKeywordResultRead(
        keyword=item.keyword,
        close_variants=item.close_variants,
        average_monthly_searches=item.average_monthly_searches,
        competition_level=item.competition_level,
        competition_index=item.competition_index,
        low_top_of_page_bid_micros=item.low_top_of_page_bid_micros,
        high_top_of_page_bid_micros=item.high_top_of_page_bid_micros,
        monthly_volumes=[
            MonthlySearchVolumeRead(
                year=mv.year,
                month=mv.month,
                search_period=mv.search_period,
                monthly_searches=mv.monthly_searches,
            )
            for mv in item.monthly_volumes
        ],
        source_type=item.source_type,
        provenance=item.provenance,
    )


@router.get(
    "/google-ads/status",
    response_model=GoogleAdsStatusResponse,
    summary="Get non-secret Google Ads REST API v26 connection status",
)
def get_google_ads_status(
    settings: Settings = Depends(get_settings),
) -> GoogleAdsStatusResponse:
    """Return Google Ads configuration and OAuth token cache status without exposing secrets."""
    adapter = GoogleAdsAdapter(settings=settings)
    return GoogleAdsStatusResponse(**adapter.get_connection_status())


@router.post(
    "/google-ads/keyword-ideas",
    response_model=GoogleAdsKeywordIdeasResponse,
    summary="Generate Chennai/locality-wise keyword ideas via Google Ads API v26",
)
def generate_google_ads_keyword_ideas(
    payload: GoogleAdsKeywordIdeasRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> GoogleAdsKeywordIdeasResponse:
    """Read-only KeywordPlanIdeaService.generateKeywordIdeas with pagination and optional DB persistence."""
    location, geos = _resolve_location_and_geos(
        db,
        location_id=payload.location_id,
        geo_target_constants=payload.geo_target_constants,
    )
    adapter = GoogleAdsAdapter(settings=settings)
    req = GoogleAdsKeywordRequest(
        keywords=[k.strip() for k in payload.keywords if k.strip()],
        geo_target_constants=geos,
        language_constant=payload.language_constant,
        keyword_plan_network=payload.keyword_plan_network,
        include_adult_keywords=payload.include_adult_keywords,
        page_size=payload.page_size,
        page_token=payload.page_token,
        max_pages=payload.max_pages,
    )

    try:
        all_results: list[GoogleAdsKeywordMetricResult] = []
        next_token: Optional[str] = req.page_token
        pages_fetched = 0
        while pages_fetched < req.max_pages:
            page_req = req.model_copy(update={"page_token": next_token, "max_pages": 1})
            page_items, next_token = adapter.generate_keyword_ideas_page(page_req)
            all_results.extend(page_items)
            pages_fetched += 1
            if not next_token:
                break
    except AdapterError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    keywords_created = 0
    metrics_saved = 0
    duplicates_skipped = 0
    research_run_id: Optional[int] = None
    if payload.persist:
        from datetime import datetime, timezone
        from app.models.search_enums import KeywordRunStatus
        from app.models.search_intelligence import KeywordResearchRun

        now_utc = datetime.now(timezone.utc)
        run = KeywordResearchRun(
            trigger_type="keyword_ideas_api",
            execution_status=KeywordRunStatus.COMPLETED.value,
            source_types=["google_ads_api"],
            started_at=now_utc,
            completed_at=now_utc,
            total_keywords=len(req.keywords),
            total_locations=1 if location is not None else 0,
            total_metrics_collected=0,
        )
        db.add(run)
        db.flush()
        research_run_id = run.id
        if all_results:
            keywords_created, metrics_saved, duplicates_skipped = persist_google_ads_results(
                db,
                all_results,
                location=location,
                research_run_id=research_run_id,
                geo_target_constant=",".join(geos),
                language_constant=payload.language_constant,
                search_network=payload.keyword_plan_network,
            )
            run.total_metrics_collected = metrics_saved
        db.commit()

    return GoogleAdsKeywordIdeasResponse(
        items=[_to_google_ads_result_read(r) for r in all_results],
        next_page_token=next_token,
        total_returned=len(all_results),
        geo_target_constants=geos,
        keywords_created=keywords_created,
        metrics_saved=metrics_saved,
        duplicates_skipped=duplicates_skipped,
        research_run_id=research_run_id,
    )


@router.post(
    "/google-ads/historical-metrics",
    response_model=GoogleAdsHistoricalMetricsResponse,
    summary="Fetch Chennai/locality-wise historical keyword metrics via Google Ads API v26",
)
def get_google_ads_historical_metrics(
    payload: GoogleAdsHistoricalMetricsRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> GoogleAdsHistoricalMetricsResponse:
    """Read-only KeywordPlanIdeaService.generateKeywordHistoricalMetrics with optional DB persistence."""
    location, geos = _resolve_location_and_geos(
        db,
        location_id=payload.location_id,
        geo_target_constants=payload.geo_target_constants,
    )
    adapter = GoogleAdsAdapter(settings=settings)
    req = GoogleAdsKeywordRequest(
        keywords=[k.strip() for k in payload.keywords if k.strip()],
        geo_target_constants=geos,
        language_constant=payload.language_constant,
        keyword_plan_network=payload.keyword_plan_network,
    )

    try:
        results = adapter.get_historical_metrics(req)
    except AdapterError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    keywords_created = 0
    metrics_saved = 0
    duplicates_skipped = 0
    research_run_id: Optional[int] = None
    if payload.persist:
        from datetime import datetime, timezone
        from app.models.search_enums import KeywordRunStatus
        from app.models.search_intelligence import KeywordResearchRun

        now_utc = datetime.now(timezone.utc)
        run = KeywordResearchRun(
            trigger_type="historical_metrics_api",
            execution_status=KeywordRunStatus.COMPLETED.value,
            source_types=["google_ads_api"],
            started_at=now_utc,
            completed_at=now_utc,
            total_keywords=len(req.keywords),
            total_locations=1 if location is not None else 0,
            total_metrics_collected=0,
        )
        db.add(run)
        db.flush()
        research_run_id = run.id
        if results:
            keywords_created, metrics_saved, duplicates_skipped = persist_google_ads_results(
                db,
                results,
                location=location,
                research_run_id=research_run_id,
                geo_target_constant=",".join(geos),
                language_constant=payload.language_constant,
                search_network=payload.keyword_plan_network,
            )
            run.total_metrics_collected = metrics_saved
        db.commit()

    return GoogleAdsHistoricalMetricsResponse(
        items=[_to_google_ads_result_read(r) for r in results],
        total_returned=len(results),
        geo_target_constants=geos,
        keywords_created=keywords_created,
        metrics_saved=metrics_saved,
        duplicates_skipped=duplicates_skipped,
        research_run_id=research_run_id,
    )


# ---------------------------------------------------------------------------
# Module 2 Upgraded Analytics, Deterministic Insights, Estimate & Export
# ---------------------------------------------------------------------------


@router.get(
    "/analytics/overview",
    summary="Server-side executive overview KPIs, trends, coverage, and geo scopes",
)
def get_executive_overview(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Return full, untruncated server-side metrics for Tab 1 (Executive Overview)."""
    return analytics_service.build_executive_overview(db, settings=settings)


@router.get(
    "/analytics/trends",
    summary="Server-side filtered monthly search trends (supports >1,000 records)",
)
def get_filtered_trends(
    category: Optional[str] = Query(default=None),
    location_id: Optional[int] = Query(default=None, ge=0, description="0 = city-wide Chennai"),
    keyword_type: Optional[str] = Query(default=None),
    date_from: Optional[str] = Query(default=None, description="YYYY-MM"),
    date_to: Optional[str] = Query(default=None, description="YYYY-MM"),
    db: Session = Depends(get_db),
) -> dict:
    """Return untruncated monthly search trends aggregated directly in PostgreSQL."""
    return analytics_service.build_filtered_monthly_trends(
        db,
        category=category,
        location_id=location_id,
        keyword_type=keyword_type,
        date_from=date_from,
        date_to=date_to,
    )


@router.post(
    "/collection/batch-start",
    summary="Execute confirmed Collect All Keywords batch run (auth protected)",
    dependencies=[Depends(require_search_trigger_auth)],
)
def start_confirmed_batch_collection(
    confirmed: bool = Query(default=False, description="Must be true to execute"),
    only_uncollected: bool = Query(default=True),
    batch_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Protected batch collection endpoint requiring explicit confirmation and webhook secret."""
    from dataclasses import asdict
    from app.services.search_intelligence.batch_collection_service import (
        run_confirmed_batch_collection,
    )

    try:
        report = run_confirmed_batch_collection(
            db,
            confirmed=confirmed,
            only_uncollected=only_uncollected,
            batch_size=batch_size,
            settings=settings,
        )
        return asdict(report)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get(
    "/insights/deterministic",
    summary="Deterministic zero-cost market insights from verified PostgreSQL metrics",
)
def get_deterministic_insights(
    db: Session = Depends(get_db),
) -> dict:
    """Generate evidence-grounded observations without executing any paid AI request."""
    return analytics_service.build_deterministic_insights(db)


@router.post(
    "/collection/estimate",
    summary="Dry-run request count estimate for Collect All Keywords",
)
def estimate_collection_batches(
    batch_size: int = Query(default=20, ge=1, le=100),
    only_uncollected: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict:
    """Return estimated Google Ads API batch count without making external API calls."""
    return analytics_service.estimate_bulk_collection(
        db,
        batch_size=batch_size,
        only_uncollected=only_uncollected,
    )


@router.get(
    "/competitors",
    summary="DB-backed competitor brand watchlist & StepsStone brand visibility analysis",
)
def list_competitors(
    db: Session = Depends(get_db),
) -> dict:
    """Return DB-backed StepsStone & competitor intelligence matched against collected metrics."""
    from app.services.search_intelligence.competitor_service import (
        build_competitor_intelligence_snapshot,
    )

    return build_competitor_intelligence_snapshot(db)


@router.post(
    "/competitors/brands",
    status_code=status.HTTP_201_CREATED,
    summary="Add a competitor brand (auth protected)",
    dependencies=[Depends(require_search_trigger_auth)],
)
def create_competitor_brand(
    payload: dict,
    db: Session = Depends(get_db),
) -> dict:
    """Create a verified competitor brand record."""
    from app.models.search_intelligence import CompetitorBrand

    name = " ".join(str(payload.get("name") or "").strip().split())
    if not name:
        raise HTTPException(status_code=400, detail="Brand name is required.")
    norm = name.lower()
    if db.query(CompetitorBrand).filter_by(normalized_name=norm).first():
        raise HTTPException(status_code=409, detail=f"Brand '{name}' already exists.")
    brand = CompetitorBrand(
        name=name,
        normalized_name=norm,
        is_own_brand=bool(payload.get("is_own_brand", False)),
        segment_focus=payload.get("segment_focus"),
        website_url=payload.get("website_url"),
        source_reference=payload.get("source_reference"),
        verification_status=str(payload.get("verification_status") or "unverified"),
        is_active=True,
    )
    db.add(brand)
    db.commit()
    db.refresh(brand)
    return {"id": brand.id, "name": brand.name, "is_active": brand.is_active}


@router.patch(
    "/competitors/brands/{brand_id}",
    summary="Update or activate/deactivate a competitor brand (auth protected)",
    dependencies=[Depends(require_search_trigger_auth)],
)
def update_competitor_brand(
    brand_id: int,
    payload: dict,
    db: Session = Depends(get_db),
) -> dict:
    from app.models.search_intelligence import CompetitorBrand

    brand = db.get(CompetitorBrand, brand_id)
    if not brand:
        raise HTTPException(status_code=404, detail="Competitor brand not found.")
    for field in ("segment_focus", "website_url", "source_reference", "verification_status", "is_active"):
        if field in payload:
            setattr(brand, field, payload[field])
    db.commit()
    db.refresh(brand)
    return {"id": brand.id, "name": brand.name, "is_active": brand.is_active}


@router.post(
    "/competitors/projects",
    status_code=status.HTTP_201_CREATED,
    summary="Add a verified competitor project (auth protected)",
    dependencies=[Depends(require_search_trigger_auth)],
)
def create_competitor_project(
    payload: dict,
    db: Session = Depends(get_db),
) -> dict:
    from app.models.search_intelligence import CompetitorBrand, CompetitorProject

    brand_id = payload.get("brand_id")
    project_name = " ".join(str(payload.get("project_name") or "").strip().split())
    if not brand_id or not project_name:
        raise HTTPException(status_code=400, detail="brand_id and project_name are required.")
    if not db.get(CompetitorBrand, int(brand_id)):
        raise HTTPException(status_code=404, detail="Competitor brand not found.")
    proj = CompetitorProject(
        brand_id=int(brand_id),
        project_name=project_name,
        location_id=payload.get("location_id"),
        property_category=payload.get("property_category"),
        associated_keywords=payload.get("associated_keywords"),
        website_url=payload.get("website_url"),
        source_reference=payload.get("source_reference"),
        verification_status=str(payload.get("verification_status") or "unverified"),
        is_active=True,
    )
    db.add(proj)
    db.commit()
    db.refresh(proj)
    return {"id": proj.id, "project_name": proj.project_name, "brand_id": proj.brand_id}


# ---------------------------------------------------------------------------
# Custom Keyword Research Workflow (Reuses GoogleAdsAdapter & Audit Runs)
# ---------------------------------------------------------------------------


def _normalize_custom_keywords(raw_keywords: list[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in raw_keywords:
        for part in str(raw or "").replace("\n", ",").split(","):
            norm = " ".join(part.strip().split())
            if not norm:
                continue
            key = norm.lower()
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(norm)
    return cleaned


def _summarize_metric_rows(keyword_text: str, metrics: list) -> dict:
    monthly = [
        m
        for m in metrics
        if m.search_period != "rolling_12m" and m.average_monthly_searches is not None
    ]
    monthly.sort(key=lambda x: x.search_period)
    latest = monthly[-1] if monthly else (metrics[-1] if metrics else None)
    if not monthly:
        return {
            "keyword": keyword_text,
            "avg_monthly_searches": None,
            "google_reported_avg_searches": getattr(latest, "google_reported_avg_searches", None) if latest else None,
            "latest_month_searches": None,
            "latest_period": None,
            "observed_period_growth_pct": None,
            "mom_growth_pct": None,
            "competition_level": latest.competition_level if latest else None,
            "competition_index": float(latest.competition_index) if latest and latest.competition_index is not None else None,
            "low_top_of_page_bid_micros": latest.low_top_of_page_bid_micros if latest else None,
            "high_top_of_page_bid_micros": latest.high_top_of_page_bid_micros if latest else None,
            "currency_code": latest.currency_code if latest else None,
            "source_type": latest.source_type if latest else None,
            "last_updated": latest.collected_at.isoformat() if latest and latest.collected_at else None,
            "monthly_search_volumes": [],
        }

    vols = [m.average_monthly_searches for m in monthly if m.average_monthly_searches is not None]
    calc_avg = round(sum(vols) / len(vols), 1) if vols else None
    first_v = vols[0]
    last_v = vols[-1]
    prev_v = vols[-2] if len(vols) >= 2 else None
    growth = round(((last_v - first_v) / first_v) * 100.0, 1) if first_v > 0 else None
    mom = round(((last_v - prev_v) / prev_v) * 100.0, 1) if (prev_v is not None and prev_v > 0) else None
    g_avgs = [m.google_reported_avg_searches for m in metrics if m.google_reported_avg_searches is not None]

    return {
        "keyword": keyword_text,
        "avg_monthly_searches": calc_avg,
        "google_reported_avg_searches": g_avgs[-1] if g_avgs else None,
        "latest_month_searches": last_v,
        "latest_period": monthly[-1].search_period,
        "observed_period_growth_pct": growth,
        "mom_growth_pct": mom,
        "competition_level": monthly[-1].competition_level,
        "competition_index": float(monthly[-1].competition_index) if monthly[-1].competition_index is not None else None,
        "low_top_of_page_bid_micros": monthly[-1].low_top_of_page_bid_micros,
        "high_top_of_page_bid_micros": monthly[-1].high_top_of_page_bid_micros,
        "currency_code": monthly[-1].currency_code,
        "source_type": monthly[-1].source_type,
        "last_updated": monthly[-1].collected_at.isoformat() if monthly[-1].collected_at else None,
        "monthly_search_volumes": [
            {"period": m.search_period, "monthly_searches": m.average_monthly_searches}
            for m in monthly
        ],
    }


def _summarize_adapter_result(res: GoogleAdsKeywordMetricResult) -> dict:
    vols = sorted(res.monthly_volumes, key=lambda v: v.search_period)
    valid_vols = [v.monthly_searches for v in vols if v.monthly_searches is not None]
    calc_avg = round(sum(valid_vols) / len(valid_vols), 1) if valid_vols else None
    first_v = valid_vols[0] if valid_vols else None
    last_v = valid_vols[-1] if valid_vols else None
    prev_v = valid_vols[-2] if len(valid_vols) >= 2 else None
    growth = round(((last_v - first_v) / first_v) * 100.0, 1) if (first_v and first_v > 0 and last_v is not None) else None
    mom = round(((last_v - prev_v) / prev_v) * 100.0, 1) if (prev_v and prev_v > 0 and last_v is not None) else None

    return {
        "keyword": res.keyword,
        "avg_monthly_searches": calc_avg if calc_avg is not None else res.average_monthly_searches,
        "google_reported_avg_searches": res.average_monthly_searches,
        "latest_month_searches": last_v,
        "latest_period": vols[-1].search_period if vols else None,
        "observed_period_growth_pct": growth,
        "mom_growth_pct": mom,
        "competition_level": res.competition_level,
        "competition_index": float(res.competition_index) if res.competition_index is not None else None,
        "low_top_of_page_bid_micros": res.low_top_of_page_bid_micros,
        "high_top_of_page_bid_micros": res.high_top_of_page_bid_micros,
        "currency_code": "INR",
        "source_type": "google_ads_api",
        "last_updated": None,
        "monthly_search_volumes": [
            {"period": v.search_period, "monthly_searches": v.monthly_searches}
            for v in vols
        ],
    }


@router.post(
    "/custom-keywords/check-cache",
    summary="Validate custom keywords and check PostgreSQL cache before calling Google Ads",
)
def check_custom_keywords_cache(
    payload: dict,
    db: Session = Depends(get_db),
) -> dict:
    """Return cached PostgreSQL metrics vs. keywords requiring a Google Ads API call."""
    from sqlalchemy import select
    from app.models.search_intelligence import KeywordMaster, KeywordMetric
    from app.services.search_intelligence.analytics_service import GEO_TARGET_NAMES

    raw = payload.get("keywords") or []
    if isinstance(raw, str):
        raw = [raw]
    keywords = _normalize_custom_keywords(raw)
    if not keywords:
        raise HTTPException(status_code=400, detail="Enter at least one valid keyword.")

    geo_const = str(payload.get("geo_target_constant") or DEFAULT_CHENNAI_GEO_TARGET).strip()
    if geo_const not in GEO_TARGET_NAMES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported geographic target constant: {geo_const}",
        )

    norms = [k.lower() for k in keywords]
    existing_kws = {
        k.normalized_keyword: k
        for k in db.scalars(
            select(KeywordMaster).where(KeywordMaster.normalized_keyword.in_(norms))
        ).all()
    }
    kw_ids = [k.id for k in existing_kws.values()]
    metrics_by_kw: dict[int, list[KeywordMetric]] = {}
    if kw_ids:
        for m in db.scalars(
            select(KeywordMetric).where(KeywordMetric.keyword_id.in_(kw_ids))
        ).all():
            metrics_by_kw.setdefault(m.keyword_id, []).append(m)

    cached: list[dict] = []
    existing_pending: list[str] = []
    new_keywords: list[str] = []

    for kw_text in keywords:
        existing = existing_kws.get(kw_text.lower())
        if existing:
            ms = metrics_by_kw.get(existing.id, [])
            summary = _summarize_metric_rows(existing.keyword, ms)
            if summary["monthly_search_volumes"]:
                cached.append(
                    {
                        **summary,
                        "keyword_id": existing.id,
                        "category": existing.category,
                        "location_id": existing.location_id,
                        "geo_target_constant": existing.target_geo_constant or geo_const,
                        "search_audience": GEO_TARGET_NAMES.get(
                            existing.target_geo_constant or geo_const, geo_const
                        ),
                        "from_cache": True,
                        "is_tracked": True,
                    }
                )
            else:
                existing_pending.append(existing.keyword)
        else:
            new_keywords.append(kw_text)

    needs_api = existing_pending + new_keywords
    proposed_ops = 1 if needs_api else 0

    return {
        "normalized_keywords": keywords,
        "geo_target_constant": geo_const,
        "search_audience": GEO_TARGET_NAMES[geo_const],
        "cached": cached,
        "existing_pending": existing_pending,
        "new_keywords": new_keywords,
        "proposed_api_operations": proposed_ops,
        "requires_confirmation": proposed_ops > 0,
    }


@router.post(
    "/custom-keywords/research",
    summary="Execute confirmed read-only Google Ads research for custom keywords (Admin only)",
    dependencies=[Depends(require_admin_user)],
)
def research_custom_keywords(
    payload: dict,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Run read-only Google Ads Keyword Planner lookup after explicit user confirmation."""
    from datetime import datetime, timezone
    from app.models.search_enums import KeywordRunStatus
    from app.models.search_intelligence import KeywordResearchRun
    from app.services.search_intelligence.analytics_service import GEO_TARGET_NAMES

    if not payload.get("confirmed"):
        raise HTTPException(
            status_code=400,
            detail="Explicit confirmation is required before executing a Google Ads API request.",
        )

    raw = payload.get("keywords") or []
    if isinstance(raw, str):
        raw = [raw]
    keywords = _normalize_custom_keywords(raw)
    if not keywords:
        raise HTTPException(status_code=400, detail="Enter at least one valid keyword.")

    geo_const = str(payload.get("geo_target_constant") or DEFAULT_CHENNAI_GEO_TARGET).strip()
    if geo_const not in GEO_TARGET_NAMES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported geographic target constant: {geo_const}",
        )

    include_related = bool(payload.get("include_related", False))
    adapter = GoogleAdsAdapter(settings=settings)
    now_utc = datetime.now(timezone.utc)

    run = KeywordResearchRun(
        trigger_type="custom_keyword_research",
        execution_status=KeywordRunStatus.RUNNING.value,
        source_types=["google_ads_api"],
        started_at=now_utc,
        total_keywords=len(keywords),
        total_locations=1 if payload.get("location_id") else 0,
        total_metrics_collected=0,
    )
    db.add(run)
    db.flush()

    try:
        hist_req = GoogleAdsKeywordRequest(
            keywords=keywords,
            geo_target_constants=[geo_const],
            language_constant="languageConstants/1000",
            keyword_plan_network="GOOGLE_SEARCH",
        )
        hist_results = adapter.get_historical_metrics(hist_req)
        related_results: list[GoogleAdsKeywordMetricResult] = []
        if include_related:
            ideas_req = GoogleAdsKeywordRequest(
                keywords=keywords[:10],
                geo_target_constants=[geo_const],
                language_constant="languageConstants/1000",
                keyword_plan_network="GOOGLE_SEARCH",
                page_size=25,
                max_pages=1,
            )
            related_results, _ = adapter.generate_keyword_ideas_page(ideas_req)

        run.execution_status = KeywordRunStatus.COMPLETED.value
        run.completed_at = datetime.now(timezone.utc)
        run.total_metrics_collected = len(hist_results)
        db.commit()
    except AdapterError as exc:
        run.execution_status = KeywordRunStatus.FAILED.value
        run.completed_at = datetime.now(timezone.utc)
        run.error_summary = str(exc.message)[:500]
        db.commit()
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    search_audience = GEO_TARGET_NAMES[geo_const]
    return {
        "research_run_id": run.id,
        "geo_target_constant": geo_const,
        "search_audience": search_audience,
        "results": [
            {
                **_summarize_adapter_result(r),
                "geo_target_constant": geo_const,
                "search_audience": search_audience,
                "from_cache": False,
                "is_tracked": False,
            }
            for r in hist_results
        ],
        "related_suggestions": [
            {
                **_summarize_adapter_result(r),
                "geo_target_constant": geo_const,
                "search_audience": search_audience,
            }
            for r in related_results
            if r.keyword.lower() not in {k.lower() for k in keywords}
        ],
    }


@router.post(
    "/custom-keywords/save",
    status_code=status.HTTP_201_CREATED,
    summary="Save selected custom keywords (and optional metrics) into PostgreSQL (Admin only)",
    dependencies=[Depends(require_admin_user)],
)
def save_custom_keywords(
    payload: dict,
    db: Session = Depends(get_db),
) -> dict:
    """Persist approved custom keywords without duplicating existing keyword_master entries."""
    from datetime import datetime, timezone
    from sqlalchemy import select
    from app.models.search_intelligence import KeywordMaster, KeywordMetric
    from app.services.search_intelligence.analytics_service import GEO_TARGET_NAMES

    items = payload.get("items") or []
    if not items:
        raise HTTPException(status_code=400, detail="No keywords selected to save.")

    saved_keywords: list[dict] = []
    skipped_duplicates: list[str] = []
    metrics_saved = 0

    for item in items:
        raw_kw = " ".join(str(item.get("keyword") or "").strip().split())
        if not raw_kw:
            continue
        norm = raw_kw.lower()
        category = str(item.get("category") or "General Property").strip()
        location_id = item.get("location_id")
        geo_const = str(item.get("geo_target_constant") or DEFAULT_CHENNAI_GEO_TARGET).strip()
        if geo_const not in GEO_TARGET_NAMES:
            geo_const = DEFAULT_CHENNAI_GEO_TARGET
        intent = str(item.get("search_intent") or "property_discovery").strip()

        existing = db.scalar(
            select(KeywordMaster).where(KeywordMaster.normalized_keyword == norm)
        )
        if existing:
            skipped_duplicates.append(raw_kw)
            kw_row = existing
        else:
            kw_row = KeywordMaster(
                keyword=raw_kw,
                normalized_keyword=norm,
                category=category,
                description="Custom keyword added via Search Intelligence",
                location_id=int(location_id) if location_id else None,
                keyword_type="corridor_specific" if location_id else "city_wide",
                search_intent=intent,
                target_geo_constant=geo_const,
                language_constant="languageConstants/1000",
                priority="medium",
                is_active=True,
            )
            db.add(kw_row)
            db.flush()
            saved_keywords.append(
                {
                    "id": kw_row.id,
                    "keyword": kw_row.keyword,
                    "category": kw_row.category,
                    "location_id": kw_row.location_id,
                    "status": "collected" if item.get("monthly_search_volumes") else "pending",
                }
            )

        # Save optional researched monthly metrics without duplicating existing periods
        monthly_vols = item.get("monthly_search_volumes") or []
        if monthly_vols:
            now_utc = datetime.now(timezone.utc)
            existing_periods = set(
                db.scalars(
                    select(KeywordMetric.search_period).where(
                        KeywordMetric.keyword_id == kw_row.id
                    )
                ).all()
            )
            for mv in monthly_vols:
                period = str(mv.get("period") or "").strip()
                if not period or period in existing_periods:
                    continue
                db.add(
                    KeywordMetric(
                        keyword_id=kw_row.id,
                        location_id=kw_row.location_id,
                        search_period=period,
                        average_monthly_searches=mv.get("monthly_searches"),
                        google_reported_avg_searches=item.get("google_reported_avg_searches"),
                        competition_level=item.get("competition_level"),
                        competition_index=item.get("competition_index"),
                        low_top_of_page_bid_micros=item.get("low_top_of_page_bid_micros"),
                        high_top_of_page_bid_micros=item.get("high_top_of_page_bid_micros"),
                        currency_code=item.get("currency_code") or "INR",
                        geo_scope=GEO_TARGET_NAMES.get(geo_const, geo_const),
                        geo_target_constant=geo_const,
                        language_constant="languageConstants/1000",
                        search_network="GOOGLE_SEARCH",
                        source_type="google_ads_api",
                        provenance="custom_keyword_research",
                        collected_at=now_utc,
                    )
                )
                existing_periods.add(period)
                metrics_saved += 1

    db.commit()
    return {
        "saved_count": len(saved_keywords),
        "skipped_duplicates": skipped_duplicates,
        "metrics_saved": metrics_saved,
        "saved_keywords": saved_keywords,
    }


@router.get(
    "/export/report.pdf",
    summary="Download Consolidated Executive PDF Report (StepsStone branded)",
)
def export_consolidated_pdf(
    db: Session = Depends(get_db),
) -> Response:
    """Generate and stream the consolidated Search & Market Intelligence PDF report."""
    from datetime import datetime, timezone

    try:
        from app.services.search_intelligence.export_service import (
            generate_consolidated_pdf_bytes,
        )

        pdf_bytes = generate_consolidated_pdf_bytes(db)
    except ImportError as exc:
        logger.exception("PDF export dependency missing: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="PDF export dependency (reportlab) is not installed on the running backend environment.",
        ) from exc
    except Exception as exc:
        logger.exception("Failed to generate PDF report: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to generate Executive PDF report. Please check backend logs.",
        ) from exc

    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    filename = f"StepsStone_Executive_Report_{date_str}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get(
    "/export/report.xlsx",
    summary="Download 11-sheet Excel Management Report",
)
def export_management_excel(
    db: Session = Depends(get_db),
) -> Response:
    """Generate and stream the 11-sheet formula-injection-safe Excel workbook."""
    from datetime import datetime, timezone

    try:
        from app.services.search_intelligence.export_service import (
            generate_management_excel_bytes,
        )

        xlsx_bytes = generate_management_excel_bytes(db)
    except ImportError as exc:
        logger.exception("Excel export dependency missing: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Excel export dependency (openpyxl) is not installed in the running backend "
                "Python environment. Restart uvicorn using the project backend/.venv."
            ),
        ) from exc
    except Exception as exc:
        logger.exception("Failed to generate Excel workbook: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to generate Excel report. Please check backend logs.",
        ) from exc

    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    filename = f"StepsStone_Search_Intelligence_{date_str}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


# ---------------------------------------------------------------------------
# Phase F — Search Intelligence Automation & Report Delivery (Disabled Default)
# ---------------------------------------------------------------------------


@router.get(
    "/automation/status",
    summary="Read-only Search Intelligence 15-day automation status",
)
def get_search_automation_status_route(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    from app.services.search_intelligence.automation_service import (
        get_search_automation_status,
    )

    return get_search_automation_status(db, settings=settings)


@router.post(
    "/automation/preview",
    summary="Dry-run preflight, freshness & collection estimate (zero external calls)",
)
def preview_search_automation(
    db: Session = Depends(get_db),
) -> dict:
    from app.services.search_intelligence.automation_service import (
        build_email_summary,
        check_monthly_freshness,
    )
    from datetime import datetime, timezone

    est = analytics_service.estimate_bulk_collection(db, batch_size=20, only_uncollected=True)
    freshness = check_monthly_freshness(db)
    subject, body = build_email_summary(db, datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    return {
        "freshness": freshness,
        "estimate": est,
        "email_preview": {"subject": subject, "body": body},
    }


@router.post(
    "/automation/schedule/enable",
    summary="Enable Search Intelligence 15-day schedule (auth protected)",
    dependencies=[Depends(require_search_trigger_auth)],
)
def enable_search_schedule(db: Session = Depends(get_db)) -> dict:
    from app.services.search_intelligence.automation_service import set_search_schedule_enabled

    sched = set_search_schedule_enabled(db, enabled=True)
    return {
        "workflow_key": sched.workflow_key,
        "is_enabled": sched.is_enabled,
        "is_paused": sched.is_paused,
        "next_run_at": sched.next_scheduled_at.isoformat() if sched.next_scheduled_at else None,
    }


@router.post(
    "/automation/schedule/pause",
    summary="Pause Search Intelligence 15-day schedule (auth protected)",
    dependencies=[Depends(require_search_trigger_auth)],
)
def pause_search_schedule(db: Session = Depends(get_db)) -> dict:
    from app.services.search_intelligence.automation_service import set_search_schedule_enabled

    sched = set_search_schedule_enabled(db, enabled=False)
    return {
        "workflow_key": sched.workflow_key,
        "is_enabled": sched.is_enabled,
        "is_paused": sched.is_paused,
        "next_run_at": None,
    }


@router.post(
    "/automation/run",
    summary="Trigger Search Intelligence automation pipeline (auth protected, dry_run default)",
    dependencies=[Depends(require_search_trigger_auth)],
)
def trigger_search_automation_run(
    payload: dict = {},
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    from dataclasses import asdict
    from app.services.search_intelligence.automation_service import (
        run_search_automation_pipeline,
    )

    res = run_search_automation_pipeline(
        db,
        dry_run=bool(payload.get("dry_run", True)),
        generate_reports=bool(payload.get("generate_reports", True)),
        send_email=bool(payload.get("send_email", False)),
        recipients=payload.get("recipients"),
        include_excel=bool(payload.get("include_excel", True)),
        settings=settings,
    )
    return asdict(res)


@router.get(
    "/export/metrics.csv",
    summary="Export collected keyword metrics as CSV (UTF-8 BOM)",
)
def export_metrics_csv(
    db: Session = Depends(get_db),
) -> Response:
    """Download collected keyword metrics as RFC-4180 UTF-8 BOM CSV with formula-injection protection."""
    from datetime import datetime, timezone

    try:
        csv_body = "\ufeff" + analytics_service.export_keywords_metrics_csv(db)
    except Exception as exc:
        logger.exception("Failed to generate CSV export: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to generate CSV export. Please check backend logs.",
        ) from exc

    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    filename = f"StepsStone_Keyword_Data_{date_str}.csv"
    return Response(
        content=csv_body.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
