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
    Security,
    status,
)
from fastapi.security import APIKeyHeader
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.schemas.search_intelligence import (
    KeywordCreateRequest,
    KeywordDetailResponse,
    KeywordRead,
    KeywordResearchRunRead,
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
)
from app.services.search_intelligence import query_service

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
    q: Optional[str] = Query(default=None, description="Search keyword text or description"),
    category: Optional[str] = Query(default=None, description="Filter by keyword category"),
    location_id: Optional[int] = Query(default=None, ge=1, description="Filter by monitored location ID"),
    is_active: Optional[bool] = Query(default=None, description="Filter active/inactive keywords"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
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
