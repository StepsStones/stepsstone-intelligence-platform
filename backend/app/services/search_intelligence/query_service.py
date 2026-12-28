"""Query, CRUD, and background-job orchestration helpers for Module 2 API routes."""

import logging
import math
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import BackgroundTasks, HTTPException, status
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.seed_keywords import normalize_keyword
from app.db.session import SessionLocal
from app.models.infrastructure import MonitoredLocation
from app.models.search_enums import KeywordRunStatus
from app.models.search_intelligence import (
    KeywordMaster,
    KeywordMetric,
    KeywordResearchRun,
    KeywordTrendAnalysis,
    SearchIntelligenceReport,
)
from app.schemas.search_intelligence import (
    KeywordCreateRequest,
    KeywordDetailResponse,
    KeywordMetricRead,
    KeywordRead,
    KeywordResearchRunRead,
    KeywordTrendAnalysisRead,
    KeywordUpdateRequest,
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
    TokenUsageRead,
)
from app.services.search_intelligence.collection_service import KeywordMetricCollectionService
from app.services.search_intelligence.keyword_service import (
    get_active_keywords,
    get_active_locations,
)
from app.services.search_intelligence.opportunity_scoring import aggregate_search_dataset
from app.services.search_intelligence.research_orchestrator import (
    ConcurrentKeywordRunError,
    KeywordResearchOrchestrator,
)
from app.services.search_intelligence.search_ai_analyzer import (
    SearchAnalysisError,
    SearchIntelligenceAIAnalyzer,
)

logger = logging.getLogger(__name__)


def _to_keyword_read(db: Session, kw: KeywordMaster) -> KeywordRead:
    loc_name = kw.location.name if kw.location else None
    metric_count = int(
        db.scalar(select(func.count(KeywordMetric.id)).where(KeywordMetric.keyword_id == kw.id))
        or 0
    )
    latest_vol_metric = db.scalar(
        select(KeywordMetric)
        .where(
            KeywordMetric.keyword_id == kw.id,
            KeywordMetric.average_monthly_searches.is_not(None),
        )
        .order_by(desc(KeywordMetric.search_period), desc(KeywordMetric.collected_at))
        .limit(1)
    )
    latest_trend_metric = db.scalar(
        select(KeywordMetric)
        .where(
            KeywordMetric.keyword_id == kw.id,
            KeywordMetric.trend_interest.is_not(None),
        )
        .order_by(desc(KeywordMetric.search_period), desc(KeywordMetric.collected_at))
        .limit(1)
    )
    latest_analysis = db.scalar(
        select(KeywordTrendAnalysis)
        .where(KeywordTrendAnalysis.keyword_id == kw.id)
        .order_by(desc(KeywordTrendAnalysis.generated_at))
        .limit(1)
    )
    valid_monthly_count = int(
        db.scalar(
            select(func.count(KeywordMetric.id)).where(
                KeywordMetric.keyword_id == kw.id,
                KeywordMetric.search_period != "rolling_12m",
                KeywordMetric.average_monthly_searches.is_not(None),
            )
        )
        or 0
    )
    if metric_count == 0:
        collection_status = "pending"
    elif valid_monthly_count == 0:
        collection_status = "unavailable"
    else:
        latest_collected = (
            latest_vol_metric.collected_at if latest_vol_metric else None
        )
        if latest_collected is not None:
            now_utc = datetime.now(timezone.utc)
            col_utc = (
                latest_collected.replace(tzinfo=timezone.utc)
                if latest_collected.tzinfo is None
                else latest_collected.astimezone(timezone.utc)
            )
            age_days = (now_utc - col_utc).days
            collection_status = "stale" if age_days > 45 else "collected"
        else:
            collection_status = "collected"

    monthly_vols_rows = db.scalars(
        select(KeywordMetric.average_monthly_searches)
        .where(
            KeywordMetric.keyword_id == kw.id,
            KeywordMetric.search_period != "rolling_12m",
            KeywordMetric.average_monthly_searches.is_not(None),
        )
        .order_by(asc(KeywordMetric.search_period))
    ).all()
    avg_monthly_val: Optional[float] = None
    growth_pct_val: Optional[float] = None
    if monthly_vols_rows:
        valid_vols = [int(v) for v in monthly_vols_rows if v is not None]
        if valid_vols:
            avg_monthly_val = round(sum(valid_vols) / len(valid_vols), 1)
            if len(valid_vols) >= 2 and valid_vols[0] > 0:
                growth_pct_val = round(((valid_vols[-1] - valid_vols[0]) / valid_vols[0]) * 100.0, 1)

    return KeywordRead(
        id=kw.id,
        keyword=kw.keyword,
        normalized_keyword=kw.normalized_keyword,
        category=kw.category,
        description=kw.description,
        location_id=kw.location_id,
        location_name=loc_name,
        keyword_type=kw.keyword_type,
        search_intent=kw.search_intent,
        competitor_brand=kw.competitor_brand,
        target_geo_constant=kw.target_geo_constant,
        language_constant=kw.language_constant,
        priority=kw.priority,
        collection_status=collection_status,
        is_close_variant=kw.is_close_variant,
        canonical_keyword=kw.canonical_keyword,
        is_active=kw.is_active,
        metric_count=metric_count,
        latest_search_volume=(
            latest_vol_metric.average_monthly_searches if latest_vol_metric else None
        ),
        avg_monthly_searches=avg_monthly_val,
        observed_period_growth_pct=growth_pct_val,
        latest_competition_level=(
            latest_vol_metric.competition_level if latest_vol_metric else None
        ),
        latest_trend_interest=(
            latest_trend_metric.trend_interest if latest_trend_metric else None
        ),
        latest_trend_direction=(
            latest_analysis.trend_direction if latest_analysis else None
        ),
        created_at=kw.created_at,
        updated_at=kw.updated_at,
    )


def get_search_summary(db: Session) -> SearchSummaryResponse:
    total_keywords = int(db.scalar(select(func.count(KeywordMaster.id))) or 0)
    active_keywords = int(
        db.scalar(select(func.count(KeywordMaster.id)).where(KeywordMaster.is_active.is_(True)))
        or 0
    )
    monitored_count = int(
        db.scalar(
            select(func.count(MonitoredLocation.id)).where(MonitoredLocation.is_active.is_(True))
        )
        or 0
    )
    total_metrics = int(db.scalar(select(func.count(KeywordMetric.id))) or 0)

    # Keywords with observed average monthly searches >= 1000 or rising trend interest >= 70
    high_kw_ids = set(
        db.scalars(
            select(KeywordMetric.keyword_id)
            .where(
                or_(
                    KeywordMetric.average_monthly_searches >= 1000,
                    KeywordMetric.trend_interest >= 70,
                )
            )
            .distinct()
        ).all()
    )

    src_rows = db.execute(
        select(KeywordMetric.source_type, func.count(KeywordMetric.id)).group_by(
            KeywordMetric.source_type
        )
    ).all()
    source_breakdown = {row[0]: int(row[1]) for row in src_rows}

    latest_run = db.scalar(
        select(KeywordResearchRun).order_by(desc(KeywordResearchRun.started_at)).limit(1)
    )
    latest_report = db.scalar(
        select(SearchIntelligenceReport)
        .order_by(desc(SearchIntelligenceReport.generated_at))
        .limit(1)
    )

    return SearchSummaryResponse(
        total_keywords=total_keywords,
        active_keywords=active_keywords,
        monitored_locations_count=monitored_count,
        total_metrics_collected=total_metrics,
        high_interest_keywords_count=len(high_kw_ids),
        latest_research_run=(
            KeywordResearchRunRead.model_validate(latest_run) if latest_run else None
        ),
        latest_report=(
            SearchReportRead.model_validate(latest_report) if latest_report else None
        ),
        source_breakdown=source_breakdown,
    )


def list_keywords(
    db: Session,
    *,
    q: Optional[str] = None,
    category: Optional[str] = None,
    location_id: Optional[int] = None,
    is_active: Optional[bool] = None,
    keyword_type: Optional[str] = None,
    search_intent: Optional[str] = None,
    competitor_brand: Optional[str] = None,
    priority: Optional[str] = None,
    collection_status: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    sort_by: str = "keyword",
    sort_order: str = "asc",
) -> PaginatedKeywordsResponse:
    stmt = select(KeywordMaster)
    if q and q.strip():
        term = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                KeywordMaster.keyword.ilike(term),
                KeywordMaster.category.ilike(term),
                KeywordMaster.description.ilike(term),
                KeywordMaster.competitor_brand.ilike(term),
            )
        )
    if category and category.strip():
        stmt = stmt.where(KeywordMaster.category.ilike(f"%{category.strip()}%"))
    if location_id is not None:
        stmt = stmt.where(KeywordMaster.location_id == location_id)
    if is_active is not None:
        stmt = stmt.where(KeywordMaster.is_active.is_(is_active))
    if keyword_type and keyword_type.strip():
        stmt = stmt.where(KeywordMaster.keyword_type == keyword_type.strip())
    if search_intent and search_intent.strip():
        stmt = stmt.where(KeywordMaster.search_intent == search_intent.strip())
    if competitor_brand and competitor_brand.strip():
        stmt = stmt.where(KeywordMaster.competitor_brand.ilike(f"%{competitor_brand.strip()}%"))
    if priority and priority.strip():
        stmt = stmt.where(KeywordMaster.priority == priority.strip())
    if collection_status in ("collected", "unavailable", "pending", "stale", "failed"):
        any_metric_sub = select(KeywordMetric.keyword_id).distinct()
        valid_monthly_sub = (
            select(KeywordMetric.keyword_id)
            .where(
                KeywordMetric.search_period != "rolling_12m",
                KeywordMetric.average_monthly_searches.is_not(None),
            )
            .distinct()
        )
        if collection_status == "pending":
            stmt = stmt.where(KeywordMaster.id.not_in(any_metric_sub))
        elif collection_status == "unavailable":
            stmt = stmt.where(
                KeywordMaster.id.in_(any_metric_sub),
                KeywordMaster.id.not_in(valid_monthly_sub),
            )
        elif collection_status == "collected":
            stmt = stmt.where(KeywordMaster.id.in_(valid_monthly_sub))
        elif collection_status == "stale":
            stale_cutoff = datetime.now(timezone.utc) - timedelta(days=45)
            fresh_sub = (
                select(KeywordMetric.keyword_id)
                .where(
                    KeywordMetric.search_period != "rolling_12m",
                    KeywordMetric.average_monthly_searches.is_not(None),
                    KeywordMetric.collected_at >= stale_cutoff,
                )
                .distinct()
            )
            stmt = stmt.where(
                KeywordMaster.id.in_(valid_monthly_sub),
                KeywordMaster.id.not_in(fresh_sub),
            )
        elif collection_status == "failed":
            stmt = stmt.where(KeywordMaster.id == -1)  # No per-keyword failed state stored yet

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    sort_col = {
        "keyword": KeywordMaster.keyword,
        "category": KeywordMaster.category,
        "created_at": KeywordMaster.created_at,
        "updated_at": KeywordMaster.updated_at,
    }.get(sort_by, KeywordMaster.keyword)
    order_fn = desc if sort_order.lower() == "desc" else asc

    rows = list(
        db.scalars(
            stmt.order_by(order_fn(sort_col), asc(KeywordMaster.id))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    return PaginatedKeywordsResponse(
        items=[_to_keyword_read(db, r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def get_keyword_detail(db: Session, keyword_id: int) -> KeywordDetailResponse:
    kw = db.get(KeywordMaster, keyword_id)
    if not kw:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Keyword {keyword_id} not found.",
        )
    base = _to_keyword_read(db, kw)
    metrics_rows = db.scalars(
        select(KeywordMetric)
        .where(KeywordMetric.keyword_id == keyword_id)
        .order_by(desc(KeywordMetric.search_period), desc(KeywordMetric.collected_at))
        .limit(100)
    ).all()
    loc_map = {
        loc.id: loc.name for loc in db.scalars(select(MonitoredLocation)).all()
    }
    metrics = [
        KeywordMetricRead(
            id=m.id,
            keyword_id=m.keyword_id,
            keyword=kw.keyword,
            category=kw.category,
            location_id=m.location_id,
            location_name=loc_map.get(m.location_id) if m.location_id is not None else "Chennai (City-Wide)",
            research_run_id=m.research_run_id,
            search_period=m.search_period,
            average_monthly_searches=m.average_monthly_searches,
            google_reported_avg_searches=m.google_reported_avg_searches,
            competition_level=m.competition_level,
            competition_index=m.competition_index,
            low_top_of_page_bid_micros=m.low_top_of_page_bid_micros,
            high_top_of_page_bid_micros=m.high_top_of_page_bid_micros,
            currency_code=m.currency_code,
            geo_scope=m.geo_scope,
            geo_target_constant=m.geo_target_constant,
            language_constant=m.language_constant,
            search_network=m.search_network,
            is_snapshot_estimate=m.is_snapshot_estimate,
            trend_interest=m.trend_interest,
            source_type=m.source_type,
            provenance=m.provenance,
            collected_at=m.collected_at,
            created_at=m.created_at,
        )
        for m in metrics_rows
    ]
    analyses_rows = db.scalars(
        select(KeywordTrendAnalysis)
        .where(KeywordTrendAnalysis.keyword_id == keyword_id)
        .order_by(desc(KeywordTrendAnalysis.generated_at))
        .limit(20)
    ).all()
    analyses = [
        KeywordTrendAnalysisRead(
            id=a.id,
            keyword_id=a.keyword_id,
            location_id=a.location_id,
            location_name=loc_map.get(a.location_id) if a.location_id else None,
            research_run_id=a.research_run_id,
            analysis_period=a.analysis_period,
            demand_summary=a.demand_summary,
            trend_direction=a.trend_direction,
            opportunity_score=a.opportunity_score,
            confidence_score=a.confidence_score,
            analysis_model=a.analysis_model,
            generated_at=a.generated_at,
        )
        for a in analyses_rows
    ]
    return KeywordDetailResponse(
        **base.model_dump(),
        recent_metrics=metrics,
        trend_analyses=analyses,
    )


def create_keyword(db: Session, payload: KeywordCreateRequest) -> KeywordRead:
    clean_kw = " ".join(payload.keyword.strip().split())
    norm = normalize_keyword(clean_kw)
    if db.scalar(select(KeywordMaster).where(KeywordMaster.normalized_keyword == norm)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Keyword '{clean_kw}' already exists.",
        )
    if payload.location_id is not None and not db.get(MonitoredLocation, payload.location_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Monitored location {payload.location_id} not found.",
        )
    kw = KeywordMaster(
        keyword=clean_kw,
        normalized_keyword=norm,
        category=payload.category.strip(),
        description=payload.description.strip() if payload.description else None,
        location_id=payload.location_id,
        keyword_type=payload.keyword_type or ("corridor_specific" if payload.location_id else "city_wide"),
        search_intent=payload.search_intent or "property_discovery",
        competitor_brand=payload.competitor_brand.strip() if payload.competitor_brand else None,
        target_geo_constant=payload.target_geo_constant,
        language_constant=payload.language_constant or "languageConstants/1000",
        priority=payload.priority or "medium",
        is_active=payload.is_active,
    )
    db.add(kw)
    db.commit()
    db.refresh(kw)
    return _to_keyword_read(db, kw)


def update_keyword(db: Session, keyword_id: int, payload: KeywordUpdateRequest) -> KeywordRead:
    kw = db.get(KeywordMaster, keyword_id)
    if not kw:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Keyword {keyword_id} not found.",
        )
    data = payload.model_dump(exclude_unset=True)
    if "keyword" in data and data["keyword"] is not None:
        clean_kw = " ".join(data["keyword"].strip().split())
        norm = normalize_keyword(clean_kw)
        conflict = db.scalar(
            select(KeywordMaster).where(
                KeywordMaster.normalized_keyword == norm,
                KeywordMaster.id != keyword_id,
            )
        )
        if conflict:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Another keyword '{clean_kw}' already exists.",
            )
        kw.keyword = clean_kw
        kw.normalized_keyword = norm
        data.pop("keyword")

    if "location_id" in data and data["location_id"] is not None:
        if not db.get(MonitoredLocation, data["location_id"]):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Monitored location {data['location_id']} not found.",
            )

    for k, v in data.items():
        if isinstance(v, str):
            v = v.strip() or None
        setattr(kw, k, v)

    db.commit()
    db.refresh(kw)
    return _to_keyword_read(db, kw)


def list_search_locations(db: Session) -> list[SearchLocationSummaryRead]:
    dataset = aggregate_search_dataset(db)
    coords_by_id = {
        row.id: (row.latitude, row.longitude)
        for row in db.scalars(select(MonitoredLocation)).all()
    }
    return [
        SearchLocationSummaryRead(
            location_id=loc.location_id,
            location_name=loc.location_name,
            district=loc.district,
            corridor=loc.corridor,
            latitude=coords_by_id.get(loc.location_id, (None, None))[0],
            longitude=coords_by_id.get(loc.location_id, (None, None))[1],
            tracked_keyword_count=loc.tracked_keyword_count,
            metric_record_count=loc.metric_record_count,
            distinct_periods=loc.distinct_periods,
            max_monthly_searches=loc.max_monthly_searches,
            mean_monthly_searches=loc.mean_monthly_searches,
            mean_trend_interest=loc.mean_trend_interest,
            rising_keyword_count=loc.rising_keyword_count,
            declining_keyword_count=loc.declining_keyword_count,
            stable_keyword_count=loc.stable_keyword_count,
            insufficient_keyword_count=loc.insufficient_keyword_count,
            trend_direction=loc.trend_direction,
            opportunity_score=loc.opportunity_score,
            confidence_score=loc.confidence_score,
            score_explanation=loc.score_explanation,
            top_keywords=loc.top_keywords,
        )
        for loc in dataset.location_summaries
    ]


def list_metrics(
    db: Session,
    *,
    keyword_id: Optional[int] = None,
    location_id: Optional[int] = None,
    source_type: Optional[str] = None,
    search_period: Optional[str] = None,
    q: Optional[str] = None,
    page: int = 1,
    page_size: int = 25,
    sort_by: str = "search_period",
    sort_order: str = "desc",
) -> PaginatedMetricsResponse:
    stmt = (
        select(
            KeywordMetric,
            KeywordMaster.keyword,
            KeywordMaster.category,
            MonitoredLocation.name.label("location_name"),
        )
        .join(KeywordMaster, KeywordMetric.keyword_id == KeywordMaster.id)
        .outerjoin(MonitoredLocation, KeywordMetric.location_id == MonitoredLocation.id)
    )
    if keyword_id is not None:
        stmt = stmt.where(KeywordMetric.keyword_id == keyword_id)
    if location_id is not None:
        stmt = stmt.where(KeywordMetric.location_id == location_id)
    if source_type and source_type.strip():
        stmt = stmt.where(KeywordMetric.source_type == source_type.strip())
    if search_period and search_period.strip():
        stmt = stmt.where(KeywordMetric.search_period == search_period.strip())
    if q and q.strip():
        term = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                KeywordMaster.keyword.ilike(term),
                MonitoredLocation.name.ilike(term),
                KeywordMetric.provenance.ilike(term),
            )
        )

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    sort_col = {
        "search_period": KeywordMetric.search_period,
        "average_monthly_searches": KeywordMetric.average_monthly_searches,
        "trend_interest": KeywordMetric.trend_interest,
        "collected_at": KeywordMetric.collected_at,
    }.get(sort_by, KeywordMetric.search_period)
    order_fn = asc if sort_order.lower() == "asc" else desc

    rows = db.execute(
        stmt.order_by(order_fn(sort_col), desc(KeywordMetric.id))
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    items = [
        KeywordMetricRead(
            id=metric.id,
            keyword_id=metric.keyword_id,
            keyword=kw_text,
            category=kw_cat,
            location_id=metric.location_id,
            location_name=loc_name or "Chennai (City-Wide)",
            research_run_id=metric.research_run_id,
            search_period=metric.search_period,
            average_monthly_searches=metric.average_monthly_searches,
            google_reported_avg_searches=metric.google_reported_avg_searches,
            competition_level=metric.competition_level,
            competition_index=metric.competition_index,
            low_top_of_page_bid_micros=metric.low_top_of_page_bid_micros,
            high_top_of_page_bid_micros=metric.high_top_of_page_bid_micros,
            currency_code=metric.currency_code,
            geo_scope=metric.geo_scope,
            geo_target_constant=metric.geo_target_constant,
            language_constant=metric.language_constant,
            search_network=metric.search_network,
            is_snapshot_estimate=metric.is_snapshot_estimate,
            trend_interest=metric.trend_interest,
            source_type=metric.source_type,
            provenance=metric.provenance,
            collected_at=metric.collected_at,
            created_at=metric.created_at,
        )
        for metric, kw_text, kw_cat, loc_name in rows
    ]
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    return PaginatedMetricsResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def list_reports(db: Session, *, page: int = 1, page_size: int = 20) -> PaginatedReportsResponse:
    stmt = select(SearchIntelligenceReport)
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = list(
        db.scalars(
            stmt.order_by(
                desc(SearchIntelligenceReport.generated_at), desc(SearchIntelligenceReport.id)
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    return PaginatedReportsResponse(
        items=[SearchReportRead.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def get_latest_report(db: Session) -> Optional[SearchReportRead]:
    report = db.scalar(
        select(SearchIntelligenceReport)
        .order_by(desc(SearchIntelligenceReport.generated_at), desc(SearchIntelligenceReport.id))
        .limit(1)
    )
    return SearchReportRead.model_validate(report) if report else None


def get_report_by_id(db: Session, report_id: int) -> SearchReportRead:
    report = db.get(SearchIntelligenceReport, report_id)
    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Search intelligence report {report_id} not found.",
        )
    return SearchReportRead.model_validate(report)


def _execute_collection_in_background(
    run_id: int,
    *,
    location_names: Optional[list[str]],
    keyword_ids: Optional[list[int]],
    categories: Optional[list[str]],
    include_google_ads: bool,
    include_google_trends: bool,
    include_keyword_ideas: bool,
    settings: Settings,
) -> None:
    """Execute Module 2 collection in an independent DB session."""
    with SessionLocal() as db:
        run = db.get(KeywordResearchRun, run_id)
        if not run:
            return
        try:
            keywords = get_active_keywords(db, keyword_ids=keyword_ids, categories=categories)
            locations = get_active_locations(db, location_names=location_names)
            if not keywords or not locations:
                run.execution_status = KeywordRunStatus.FAILED.value
                run.error_message = (
                    "No active keywords or monitored locations available for collection."
                )
                run.completed_at = datetime.now(timezone.utc)
                db.commit()
                return

            service = KeywordMetricCollectionService(settings=settings)
            exec_summary = service.collect_all(
                db,
                keywords=keywords,
                locations=locations,
                research_run_id=run_id,
                include_google_ads=include_google_ads,
                include_google_trends=include_google_trends,
                include_keyword_ideas=include_keyword_ideas,
            )

            run.total_metrics_collected = exec_summary.total_metrics_saved
            failed = [p for p in exec_summary.provider_results if p.status == "failed"]
            completed = [p for p in exec_summary.provider_results if p.status == "completed"]
            disabled = [p for p in exec_summary.provider_results if p.status == "disabled"]
            errors = [f"{p.provider}: {p.error_message}" for p in failed if p.error_message]

            if not completed and failed:
                run.execution_status = KeywordRunStatus.FAILED.value
                run.error_message = "; ".join(errors)
            elif failed:
                run.execution_status = KeywordRunStatus.COMPLETED_WITH_ERRORS.value
                run.error_message = "; ".join(errors)
            elif not completed and disabled:
                run.execution_status = KeywordRunStatus.FAILED.value
                run.error_message = "; ".join(
                    p.error_message or f"{p.provider} is disabled" for p in disabled
                )
            else:
                run.execution_status = KeywordRunStatus.COMPLETED.value
                run.error_message = None

            run.completed_at = datetime.now(timezone.utc)
            db.commit()
        except Exception as exc:
            logger.exception("Background keyword collection run #%s failed: %s", run_id, exc)
            db.rollback()
            failed_run = db.get(KeywordResearchRun, run_id)
            if failed_run is not None:
                failed_run.execution_status = KeywordRunStatus.FAILED.value
                failed_run.error_message = "Collection execution failed; check server logs."
                failed_run.completed_at = datetime.now(timezone.utc)
                db.commit()


def start_research_run(
    db: Session,
    payload: SearchResearchStartRequest,
    *,
    background_tasks: Optional[BackgroundTasks] = None,
    settings: Optional[Settings] = None,
) -> KeywordResearchRunRead:
    cfg = settings or get_settings()

    if payload.idempotency_key:
        existing = db.scalar(
            select(KeywordResearchRun).where(
                KeywordResearchRun.idempotency_key == payload.idempotency_key
            )
        )
        if existing is not None:
            return KeywordResearchRunRead.model_validate(existing)

    if payload.background and background_tasks is not None:
        stale_cutoff = datetime.now(timezone.utc) - timedelta(minutes=30)
        active_run = db.scalar(
            select(KeywordResearchRun)
            .where(
                KeywordResearchRun.execution_status == KeywordRunStatus.RUNNING.value,
                KeywordResearchRun.started_at >= stale_cutoff,
            )
            .limit(1)
        )
        if active_run is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Keyword research run #{active_run.id} is already running "
                    f"(started at {active_run.started_at.isoformat()})."
                ),
            )

        keywords = get_active_keywords(
            db, keyword_ids=payload.keyword_ids, categories=payload.categories
        )
        locations = get_active_locations(db, location_names=payload.location_names)
        enabled_sources: list[str] = []
        if payload.include_google_ads:
            enabled_sources.append("google_ads_api")
        if payload.include_google_trends and (
            (cfg.google_trends_provider or "disabled").strip().lower() != "disabled"
        ):
            enabled_sources.append(cfg.google_trends_provider.strip().lower())

        run = KeywordResearchRun(
            trigger_type=payload.trigger_type,
            execution_status=KeywordRunStatus.RUNNING.value,
            source_types=enabled_sources,
            started_at=datetime.now(timezone.utc),
            total_keywords=len(keywords),
            total_locations=len(locations),
            total_metrics_collected=0,
            idempotency_key=payload.idempotency_key,
        )
        db.add(run)
        db.commit()
        db.refresh(run)

        background_tasks.add_task(
            _execute_collection_in_background,
            run.id,
            location_names=payload.location_names,
            keyword_ids=payload.keyword_ids,
            categories=payload.categories,
            include_google_ads=payload.include_google_ads,
            include_google_trends=payload.include_google_trends,
            include_keyword_ideas=payload.include_keyword_ideas,
            settings=cfg,
        )
        return KeywordResearchRunRead.model_validate(run)

    # Synchronous path reusing Phase 4 KeywordResearchOrchestrator directly
    orchestrator = KeywordResearchOrchestrator(settings=cfg)
    try:
        run = orchestrator.start_collection_run(
            db,
            trigger_type=payload.trigger_type,
            location_names=payload.location_names,
            keyword_ids=payload.keyword_ids,
            categories=payload.categories,
            idempotency_key=payload.idempotency_key,
            include_google_ads=payload.include_google_ads,
            include_google_trends=payload.include_google_trends,
            include_keyword_ideas=payload.include_keyword_ideas,
        )
        return KeywordResearchRunRead.model_validate(run)
    except ConcurrentKeywordRunError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


def list_research_runs(db: Session, *, page: int = 1, page_size: int = 20) -> PaginatedRunsResponse:
    stmt = select(KeywordResearchRun)
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = list(
        db.scalars(
            stmt.order_by(desc(KeywordResearchRun.started_at), desc(KeywordResearchRun.id))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    return PaginatedRunsResponse(
        items=[KeywordResearchRunRead.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def get_research_run(db: Session, run_id: int) -> KeywordResearchRunRead:
    run = db.get(KeywordResearchRun, run_id)
    if not run:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Keyword research run {run_id} not found.",
        )
    return KeywordResearchRunRead.model_validate(run)


def run_ai_analysis(
    db: Session,
    payload: SearchAnalysisRunRequest,
    *,
    settings: Optional[Settings] = None,
) -> SearchAnalysisRunResponse:
    cfg = settings or get_settings()
    if payload.research_run_id is not None:
        run = db.get(KeywordResearchRun, payload.research_run_id)
        if not run:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Keyword research run {payload.research_run_id} not found.",
            )

    analyzer = SearchIntelligenceAIAnalyzer(settings=cfg)
    try:
        result = analyzer.analyze_and_persist(
            db,
            analysis_period=payload.analysis_period,
            location_names=payload.location_names,
            keyword_ids=payload.keyword_ids,
            research_run_id=payload.research_run_id,
            report_title=payload.report_title,
        )
    except SearchAnalysisError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    return SearchAnalysisRunResponse(
        status=result.status,
        report_id=result.report.id,
        report_title=result.report.report_title,
        report_period=result.report.report_period,
        confidence_score=result.report.confidence_score,
        analysis_model=result.report.analysis_model,
        keyword_analyses_saved=result.keyword_analyses_saved,
        keyword_analyses_updated=result.keyword_analyses_updated,
        token_usage=(
            TokenUsageRead(
                model=result.token_usage.model,
                input_tokens=result.token_usage.input_tokens,
                output_tokens=result.token_usage.output_tokens,
                total_tokens=result.token_usage.total_tokens,
            )
            if result.token_usage
            else None
        ),
    )
