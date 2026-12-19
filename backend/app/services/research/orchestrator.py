"""Research run orchestration service (decoupled from FastAPI routes and ready for n8n)."""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import BackgroundTasks, HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models.enums import ResearchRunStatus
from app.models.infrastructure import InfrastructureProject, MonitoredLocation, ResearchRun
from app.schemas.research import LatestResearchResponse, ResearchRunRead, ResearchRunRequest
from app.services.intelligence.ai_analyzer import ProjectIntelligenceAnalyzer
from app.services.intelligence.deduplication import ProjectPersistenceService
from app.services.projects.project_query_service import _to_list_item
from app.services.research.extraction_validator import validate_extracted_projects
from app.services.research.openai_client import OpenAIResponsesClient
from app.services.research.web_research_agent import InfrastructureWebResearchAgent

logger = logging.getLogger(__name__)


def _resolve_target_locations(db: Session, requested_locations: Optional[list[str]]) -> list[str]:
    if requested_locations:
        cleaned = [" ".join(loc.strip().split()) for loc in requested_locations if loc.strip()]
        if cleaned:
            return cleaned

    active_names = list(
        db.scalars(
            select(MonitoredLocation.name)
            .where(MonitoredLocation.is_active.is_(True))
            .order_by(MonitoredLocation.priority.asc(), MonitoredLocation.name.asc())
        ).all()
    )
    return active_names


def _mark_run_failed(db: Session, run_id: int, exc: Exception) -> None:
    """Safely roll back any failed transaction and persist failed status on ResearchRun."""
    db.rollback()
    failed_run = db.get(ResearchRun, run_id)
    if failed_run:
        failed_run.status = ResearchRunStatus.FAILED.value
        failed_run.error_message = str(exc)
        failed_run.completed_at = datetime.now(timezone.utc)
        db.commit()


def _execute_run_in_background(run_id: int, categories: Optional[list[str]]) -> None:
    """Background worker using an independent database session."""
    with SessionLocal() as db:
        run = db.get(ResearchRun, run_id)
        if not run:
            return
        try:
            execute_research_pipeline(db, run, categories=categories)
        except Exception as exc:
            logger.exception("Background research run #%s failed: %s", run_id, exc)
            _mark_run_failed(db, run_id, exc)


def start_research_run(
    db: Session,
    request: ResearchRunRequest,
    background_tasks: Optional[BackgroundTasks] = None,
) -> ResearchRunRead:
    """Create and execute (or enqueue) an infrastructure research run with duplicate guards."""
    settings = get_settings()

    if request.idempotency_key:
        existing_key_run = db.scalar(
            select(ResearchRun).where(ResearchRun.idempotency_key == request.idempotency_key)
        )
        if existing_key_run:
            logger.info(
                "Returning existing research run %s for idempotency_key=%s",
                existing_key_run.id,
                request.idempotency_key,
            )
            return ResearchRunRead.model_validate(existing_key_run)

    # Prevent duplicate concurrent runs (stale runs older than 30 min are ignored)
    stale_cutoff = datetime.now(timezone.utc) - timedelta(minutes=30)
    active_run = db.scalar(
        select(ResearchRun)
        .where(
            ResearchRun.status == ResearchRunStatus.RUNNING.value,
            ResearchRun.started_at >= stale_cutoff,
        )
        .limit(1)
    )
    if active_run:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Research run #{active_run.id} is already running "
                f"(started at {active_run.started_at.isoformat()})."
            ),
        )

    if not settings.openai_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "OPENAI_API_KEY is not configured. Set OPENAI_API_KEY in .env to run "
                "AI infrastructure research."
            ),
        )

    target_locations = _resolve_target_locations(db, request.locations)
    if not target_locations:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active monitored locations configured for research.",
        )

    run = ResearchRun(
        trigger_type=request.trigger_type.value,
        status=ResearchRunStatus.RUNNING.value,
        target_locations=target_locations,
        model_used=settings.openai_model,
        idempotency_key=request.idempotency_key,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    run_id = run.id
    if request.background and background_tasks is not None:
        background_tasks.add_task(_execute_run_in_background, run_id, request.categories)
        return ResearchRunRead.model_validate(run)

    try:
        execute_research_pipeline(db, run, categories=request.categories)
    except Exception as exc:
        logger.exception("Research run #%s failed: %s", run_id, exc)
        _mark_run_failed(db, run_id, exc)
        run = db.get(ResearchRun, run_id) or run

    return ResearchRunRead.model_validate(run)


def execute_research_pipeline(
    db: Session,
    run: ResearchRun,
    categories: Optional[list[str]] = None,
    openai_client: Optional[OpenAIResponsesClient] = None,
) -> ResearchRun:
    """Execute the Phase 4-7 AI research, validation, dedup, and intelligence pipeline."""
    client = openai_client or OpenAIResponsesClient()
    agent = InfrastructureWebResearchAgent(client=client)
    analyzer = ProjectIntelligenceAnalyzer(client=client)
    persistence = ProjectPersistenceService(analyzer=analyzer)

    target_locations = run.target_locations or _resolve_target_locations(db, None)
    raw_projects, queries, citations, batch_errors = agent.research_locations(
        target_locations,
        categories=categories,
    )
    run.search_queries = queries

    validation_report = validate_extracted_projects(raw_projects, citations=citations)
    run.projects_discovered = len(validation_report.valid_projects)

    created = 0
    updated = 0
    skipped = 0
    for candidate in validation_report.valid_projects:
        outcome = persistence.upsert_project(db, candidate, research_run_id=run.id)
        if outcome.action == "created":
            created += 1
        elif outcome.action == "updated":
            updated += 1
        else:
            skipped += 1

    run.projects_created = created
    run.projects_updated = updated
    run.duplicates_skipped = skipped

    if batch_errors:
        run.status = ResearchRunStatus.COMPLETED_WITH_ERRORS.value
        run.error_message = "; ".join(batch_errors)
    else:
        run.status = ResearchRunStatus.COMPLETED.value

    run.completed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(run)
    return run


def list_research_runs(db: Session, limit: int = 25, offset: int = 0) -> list[ResearchRunRead]:
    """Return research run audit history ordered newest first."""
    rows = db.scalars(
        select(ResearchRun).order_by(desc(ResearchRun.started_at)).offset(offset).limit(limit)
    ).all()
    return [ResearchRunRead.model_validate(r) for r in rows]


def get_research_run(db: Session, run_id: int) -> ResearchRunRead:
    """Return a single research run by ID."""
    run = db.get(ResearchRun, run_id)
    if not run:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Research run {run_id} not found.",
        )
    return ResearchRunRead.model_validate(run)


def get_latest_research_results(db: Session, limit: int = 20) -> LatestResearchResponse:
    """Return the latest research run and the projects touched or discovered most recently."""
    latest_run = db.scalar(select(ResearchRun).order_by(desc(ResearchRun.started_at)).limit(1))
    if not latest_run:
        return LatestResearchResponse(latest_run=None, projects=[])

    projects = list(
        db.scalars(
            select(InfrastructureProject)
            .where(InfrastructureProject.latest_research_run_id == latest_run.id)
            .options(
                selectinload(InfrastructureProject.sources),
                selectinload(InfrastructureProject.ai_analyses),
            )
            .order_by(desc(InfrastructureProject.last_researched_at))
            .limit(limit)
        ).all()
    )
    if not projects:
        projects = list(
            db.scalars(
                select(InfrastructureProject)
                .options(
                    selectinload(InfrastructureProject.sources),
                    selectinload(InfrastructureProject.ai_analyses),
                )
                .order_by(desc(InfrastructureProject.last_researched_at))
                .limit(limit)
            ).all()
        )

    return LatestResearchResponse(
        latest_run=ResearchRunRead.model_validate(latest_run),
        projects=[_to_list_item(p) for p in projects],
    )
