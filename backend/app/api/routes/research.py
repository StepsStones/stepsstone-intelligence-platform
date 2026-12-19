"""API routes for infrastructure research runs, bulk jobs, Control Centre & n8n webhooks."""

import hmac
from datetime import datetime
from typing import Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Header,
    HTTPException,
    Query,
    Security,
    status,
)
from fastapi.security import APIKeyHeader
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, get_settings
from app.db.session import SessionLocal, get_db
from app.models.enums import TriggerType
from app.models.research_engine import BulkResearchJob
from app.schemas.research import (
    BulkResearchCreateRequest,
    BulkResearchJobRead,
    ControlCentreResponse,
    LatestResearchResponse,
    N8nReportsSummaryResponse,
    ProjectDeepResearchRequest,
    ProjectDeepResearchResponse,
    RecoverySummaryResponse,
    ResearchRunRead,
    ResearchRunRequest,
)
from app.services.research import orchestrator
from app.services.research.bulk_queue_service import BulkResearchQueueService
from app.services.research.control_centre_service import (
    get_control_centre_metrics,
    get_n8n_reports_summary,
)
from app.services.research.deep_research_orchestrator import start_project_deep_research

router = APIRouter(prefix="/research", tags=["Infrastructure Research"])

n8n_secret_header = APIKeyHeader(
    name="X-N8N-Webhook-Secret",
    auto_error=False,
    description="Shared secret configured in backend N8N_WEBHOOK_SECRET.",
)


def require_n8n_webhook_auth(
    provided_secret: Optional[str] = Security(n8n_secret_header),
    settings: Settings = Depends(get_settings),
) -> None:
    """Enforce constant-time N8N_WEBHOOK_SECRET verification (fail closed when unset)."""
    expected = (settings.n8n_webhook_secret or "").strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="N8N_WEBHOOK_SECRET is not configured in backend .env.",
        )
    if not provided_secret or not hmac.compare_digest(provided_secret, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-N8N-Webhook-Secret header.",
        )


def _bulk_queue_service(settings: Settings) -> BulkResearchQueueService:
    # Use SessionLocal directly (or monkeypatched SessionLocal in tests)
    return BulkResearchQueueService(session_factory=SessionLocal, settings=settings)


@router.post(
    "/run",
    response_model=ResearchRunRead,
    status_code=status.HTTP_200_OK,
    summary="Start infrastructure research",
)
def trigger_research_run(
    background_tasks: BackgroundTasks,
    payload: ResearchRunRequest = ResearchRunRequest(),
    x_n8n_secret: Optional[str] = Header(default=None, alias="X-N8N-Webhook-Secret"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ResearchRunRead:
    """Trigger a manual or n8n-scheduled corridor infrastructure research run."""
    if settings.single_request_research_enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Legacy multi-request /api/v1/research/run is disabled while "
                "SINGLE_REQUEST_RESEARCH_ENABLED=true. Use /api/v1/automation/executions/start."
            ),
        )
    if payload.trigger_type == TriggerType.N8N_WEBHOOK and settings.n8n_webhook_secret:
        if not x_n8n_secret or not hmac.compare_digest(x_n8n_secret, settings.n8n_webhook_secret):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid n8n webhook secret.",
            )

    return orchestrator.start_research_run(db, payload, background_tasks=background_tasks)


@router.get(
    "/latest",
    response_model=LatestResearchResponse,
    summary="Get latest research results",
)
def get_latest_research(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> LatestResearchResponse:
    """Return the most recent research run and its discovered/updated projects."""
    return orchestrator.get_latest_research_results(db, limit=limit)


@router.get(
    "/runs",
    response_model=list[ResearchRunRead],
    summary="Get research run history",
)
def get_research_history(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[ResearchRunRead]:
    """Return historical research runs ordered newest first."""
    return orchestrator.list_research_runs(db, limit=limit, offset=offset)


@router.get(
    "/runs/{run_id}",
    response_model=ResearchRunRead,
    summary="Get research run details",
)
def get_research_run_by_id(
    run_id: int,
    db: Session = Depends(get_db),
) -> ResearchRunRead:
    """Return status and metrics for a specific research run."""
    return orchestrator.get_research_run(db, run_id)


# ---------------------------------------------------------------------------
# Phase 4: Durable Bulk Research Queue
# ---------------------------------------------------------------------------


@router.post(
    "/bulk",
    response_model=BulkResearchJobRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Create a bounded, durable bulk research job",
)
def create_bulk_research_job(
    payload: BulkResearchCreateRequest = BulkResearchCreateRequest(),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> BulkResearchJobRead:
    """Enqueue eligible projects into PostgreSQL bulk_research_jobs and start bounded worker."""
    if settings.single_request_research_enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Legacy multi-project bulk queue /api/v1/research/bulk is disabled while "
                "SINGLE_REQUEST_RESEARCH_ENABLED=true."
            ),
        )
    svc = _bulk_queue_service(settings)
    job = svc.create_bulk_job(
        db,
        trigger_type=payload.trigger_type,
        filter_mode=payload.filter_mode,
        project_ids=payload.project_ids,
        concurrency_limit=payload.concurrency_limit,
        max_projects_cap=payload.max_projects_cap,
        max_total_tokens=payload.max_total_tokens,
        stale_days=payload.stale_days,
        idempotency_key=payload.idempotency_key,
    )
    if payload.start_immediately and job.status == "queued":
        svc.spawn_worker_thread(job.id)
    loaded = db.scalar(
        select(BulkResearchJob)
        .where(BulkResearchJob.id == job.id)
        .options(selectinload(BulkResearchJob.items))
    )
    return BulkResearchJobRead.model_validate(loaded or job)


@router.get(
    "/bulk",
    response_model=list[BulkResearchJobRead],
    summary="List bulk research jobs",
)
def list_bulk_research_jobs(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[BulkResearchJobRead]:
    rows = list(
        db.scalars(
            select(BulkResearchJob)
            .options(selectinload(BulkResearchJob.items))
            .order_by(desc(BulkResearchJob.created_at), desc(BulkResearchJob.id))
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return [BulkResearchJobRead.model_validate(r) for r in rows]


@router.get(
    "/bulk/{job_id}",
    response_model=BulkResearchJobRead,
    summary="Get bulk research job progress and items",
)
def get_bulk_research_job(
    job_id: int,
    db: Session = Depends(get_db),
) -> BulkResearchJobRead:
    job = db.scalar(
        select(BulkResearchJob)
        .where(BulkResearchJob.id == job_id)
        .options(selectinload(BulkResearchJob.items))
    )
    if not job:
        raise HTTPException(status_code=404, detail=f"Bulk job {job_id} not found.")
    return BulkResearchJobRead.model_validate(job)


@router.post(
    "/bulk/{job_id}/pause",
    response_model=BulkResearchJobRead,
    summary="Pause a running/queued bulk research job",
)
def pause_bulk_research_job(
    job_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> BulkResearchJobRead:
    job = _bulk_queue_service(settings).pause_job(db, job_id)
    return BulkResearchJobRead.model_validate(job)


@router.post(
    "/bulk/{job_id}/resume",
    response_model=BulkResearchJobRead,
    summary="Resume a paused or interrupted bulk research job",
)
def resume_bulk_research_job(
    job_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> BulkResearchJobRead:
    if settings.single_request_research_enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Resuming multi-project bulk jobs is disabled while "
                "SINGLE_REQUEST_RESEARCH_ENABLED=true."
            ),
        )
    job = _bulk_queue_service(settings).resume_job(db, job_id, spawn_worker=True)
    return BulkResearchJobRead.model_validate(job)


@router.post(
    "/bulk/{job_id}/cancel",
    response_model=BulkResearchJobRead,
    summary="Cancel a bulk research job cleanly",
)
def cancel_bulk_research_job(
    job_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> BulkResearchJobRead:
    job = _bulk_queue_service(settings).cancel_job(db, job_id)
    return BulkResearchJobRead.model_validate(job)


@router.post(
    "/recover",
    response_model=RecoverySummaryResponse,
    summary="Recover stale interrupted research runs and bulk jobs",
)
def trigger_recovery(
    auto_resume: bool = Query(default=True),
    settings: Settings = Depends(get_settings),
) -> RecoverySummaryResponse:
    res = _bulk_queue_service(settings).recover_interrupted_jobs(auto_resume=auto_resume)
    return RecoverySummaryResponse(**res)


# ---------------------------------------------------------------------------
# Phase 4: Infrastructure Research Control Centre
# ---------------------------------------------------------------------------


@router.get(
    "/control-centre",
    response_model=ControlCentreResponse,
    summary="Get Research Control Centre operational KPIs, coverage, and cost telemetry",
)
def get_research_control_centre(
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    runs_page: int = Query(default=1, ge=1),
    runs_page_size: int = Query(default=10, ge=1, le=50),
    jobs_page: int = Query(default=1, ge=1),
    jobs_page_size: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ControlCentreResponse:
    data = get_control_centre_metrics(
        db,
        date_from=date_from,
        date_to=date_to,
        runs_page=runs_page,
        runs_page_size=runs_page_size,
        jobs_page=jobs_page,
        jobs_page_size=jobs_page_size,
        settings=settings,
    )
    return ControlCentreResponse.model_validate(data)


# ---------------------------------------------------------------------------
# Phase 4: Backend-Only Secure n8n Integration Endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/n8n/projects/{project_id}/deep-research",
    response_model=ProjectDeepResearchResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Secure n8n webhook to trigger individual project Deep Research",
    dependencies=[Depends(require_n8n_webhook_auth)],
)
def n8n_trigger_project_deep_research(
    project_id: int,
    background_tasks: BackgroundTasks,
    payload: ProjectDeepResearchRequest = ProjectDeepResearchRequest(
        trigger_type=TriggerType.N8N_WEBHOOK
    ),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ProjectDeepResearchResponse:
    run, report_id = start_project_deep_research(
        db,
        project_id=project_id,
        trigger_type=TriggerType.N8N_WEBHOOK,
        idempotency_key=payload.idempotency_key,
        background=payload.background,
        allow_concurrent=payload.allow_concurrent,
        use_ai_report=payload.use_ai_report,
        background_tasks=background_tasks,
        settings=settings,
    )
    return ProjectDeepResearchResponse(
        run=ResearchRunRead.model_validate(run),
        project_id=project_id,
        report_id=report_id,
        message=f"n8n Deep Research run #{run.id} status: {run.status}.",
    )


@router.post(
    "/n8n/bulk",
    response_model=BulkResearchJobRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Secure n8n webhook to schedule/start a bounded bulk research job",
    dependencies=[Depends(require_n8n_webhook_auth)],
)
def n8n_create_bulk_research(
    payload: BulkResearchCreateRequest = BulkResearchCreateRequest(
        trigger_type=TriggerType.N8N_WEBHOOK
    ),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> BulkResearchJobRead:
    if settings.single_request_research_enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Legacy n8n multi-project bulk trigger /api/v1/research/n8n/bulk is disabled "
                "while SINGLE_REQUEST_RESEARCH_ENABLED=true."
            ),
        )
    svc = _bulk_queue_service(settings)
    job = svc.create_bulk_job(
        db,
        trigger_type=TriggerType.N8N_WEBHOOK,
        filter_mode=payload.filter_mode,
        project_ids=payload.project_ids,
        concurrency_limit=payload.concurrency_limit,
        max_projects_cap=payload.max_projects_cap,
        max_total_tokens=payload.max_total_tokens,
        stale_days=payload.stale_days,
        idempotency_key=payload.idempotency_key,
    )
    if payload.start_immediately and job.status == "queued":
        svc.spawn_worker_thread(job.id)
    loaded = db.scalar(
        select(BulkResearchJob)
        .where(BulkResearchJob.id == job.id)
        .options(selectinload(BulkResearchJob.items))
    )
    return BulkResearchJobRead.model_validate(loaded or job)


@router.get(
    "/n8n/bulk/{job_id}",
    response_model=BulkResearchJobRead,
    summary="Secure n8n polling endpoint for bulk job progress",
    dependencies=[Depends(require_n8n_webhook_auth)],
)
def n8n_get_bulk_job_status(
    job_id: int,
    db: Session = Depends(get_db),
) -> BulkResearchJobRead:
    return get_bulk_research_job(job_id, db)


@router.get(
    "/n8n/reports/summary",
    response_model=N8nReportsSummaryResponse,
    summary="Secure n8n endpoint to fetch completed reports & PDF download paths",
    dependencies=[Depends(require_n8n_webhook_auth)],
)
def n8n_get_reports_summary(
    bulk_job_id: Optional[int] = Query(default=None, ge=1),
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> N8nReportsSummaryResponse:
    data = get_n8n_reports_summary(db, bulk_job_id=bulk_job_id, limit=limit)
    return N8nReportsSummaryResponse.model_validate(data)
