"""Orchestrator for individual project Deep Research, enrichment, versioning, and error tracking."""

import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable, Optional

from fastapi import BackgroundTasks, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, estimate_openai_cost_usd, get_settings
from app.db.session import SessionLocal
from app.models.enums import ResearchRunStatus, RunScope, TriggerType
from app.models.infrastructure import InfrastructureProject, MonitoredLocation, ResearchRun
from app.services.intelligence.enrichment_service import ProjectEnrichmentService
from app.services.intelligence.report_generator import AdaptiveProjectReportEngine
from app.services.intelligence.report_versioning import persist_versioned_report
from app.services.research.deep_research_agent import DeepProjectResearchAgent
from app.services.research.openai_client import OpenAIResearchError, OpenAIResponsesClient

logger = logging.getLogger(__name__)

RETRYABLE_HTTP_CODES = {408, 429, 500, 502, 503, 504}


def classify_research_error(exc: Exception) -> tuple[str, bool, str]:
    """Classify failure into (error_category, is_retryable, safe_message)."""
    if isinstance(exc, OpenAIResearchError):
        code = exc.status_code
        if exc.error_category and exc.error_category != "openai_research_error":
            return exc.error_category, code in RETRYABLE_HTTP_CODES and exc.error_category in {
                "rate_limit",
                "timeout",
                "upstream_api_error",
            }, exc.message
        if code == 429:
            return "rate_limit", True, exc.message
        if code == 504:
            return "timeout", True, exc.message
        if code == 502:
            return "upstream_api_error", True, exc.message
        if code == 401:
            return "authentication_error", False, exc.message
        if code == 400:
            return "bad_request", False, exc.message
        if code == 503:
            return "configuration_error", False, exc.message
        return f"openai_http_{code}", code in RETRYABLE_HTTP_CODES, exc.message

    if isinstance(exc, (TimeoutError, ConnectionError)):
        return "network_timeout", True, str(exc)

    return "internal_error", False, f"{type(exc).__name__}: {str(exc)[:300]}"


def _sum_optional_ints(*vals: Optional[int]) -> Optional[int]:
    present = [v for v in vals if v is not None]
    return sum(present) if present else None


def _run_background_project_deep_research(
    run_id: int,
    project_id: int,
    use_ai_report: bool,
    settings: Settings,
) -> None:
    """Execute individual project Deep Research cleanly in an independent DB session."""
    with SessionLocal() as db:
        run = db.get(ResearchRun, run_id)
        if not run:
            return
        try:
            execute_single_project_deep_research(
                db,
                run=run,
                project_id=project_id,
                use_ai_report=use_ai_report,
                settings=settings,
            )
        except Exception as exc:  # pragma: no cover - captured via DB status
            logger.warning(
                "Background project deep research failed (run_id=%s, project_id=%s): %s",
                run_id,
                project_id,
                exc,
            )


def start_project_deep_research(
    db: Session,
    *,
    project_id: int,
    trigger_type: TriggerType = TriggerType.MANUAL,
    idempotency_key: Optional[str] = None,
    background: bool = True,
    allow_concurrent: bool = False,
    use_ai_report: bool = True,
    bulk_job_id: Optional[int] = None,
    bulk_filter: Optional[str] = None,
    background_tasks: Optional[BackgroundTasks] = None,
    settings: Optional[Settings] = None,
    openai_client: Optional[OpenAIResponsesClient] = None,
    session_factory: Callable[[], Session] = SessionLocal,
) -> tuple[ResearchRun, Optional[int]]:
    """Create and execute (or enqueue) a targeted Deep Research run for one project."""
    cfg = settings or get_settings()

    project = db.get(InfrastructureProject, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Infrastructure project {project_id} not found.",
        )

    if idempotency_key:
        existing_run = db.scalar(
            select(ResearchRun).where(ResearchRun.idempotency_key == idempotency_key)
        )
        if existing_run is not None:
            logger.info(
                "Returning existing deep research run #%s for idempotency_key=%s",
                existing_run.id,
                idempotency_key,
            )
            latest_report_id = next(
                (a.id for a in project.ai_analyses if a.research_run_id == existing_run.id),
                None,
            )
            return existing_run, latest_report_id

    if not allow_concurrent:
        stale_cutoff = datetime.now(timezone.utc) - timedelta(
            seconds=cfg.bulk_research_stale_seconds
        )
        active_run = db.scalar(
            select(ResearchRun)
            .where(
                ResearchRun.run_scope == RunScope.PROJECT_DEEP_RESEARCH.value,
                ResearchRun.target_project_id == project_id,
                ResearchRun.status == ResearchRunStatus.RUNNING.value,
                ResearchRun.started_at >= stale_cutoff,
            )
            .limit(1)
        )
        if active_run is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Deep research run #{active_run.id} is already running for project #{project_id}."
                ),
            )

    if not cfg.openai_configured and openai_client is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OPENAI_API_KEY is not configured in backend .env.",
        )

    run = ResearchRun(
        trigger_type=trigger_type.value,
        run_scope=RunScope.PROJECT_DEEP_RESEARCH.value,
        target_project_id=project_id,
        bulk_job_id=bulk_job_id,
        bulk_filter=bulk_filter,
        status=ResearchRunStatus.RUNNING.value,
        target_locations=[project.primary_location] if project.primary_location else None,
        model_used=cfg.openai_model,
        idempotency_key=idempotency_key,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    if background and background_tasks is not None:
        background_tasks.add_task(
            _run_background_project_deep_research,
            run.id,
            project_id,
            use_ai_report,
            cfg,
        )
        return run, None

    report_id = execute_single_project_deep_research(
        db,
        run=run,
        project_id=project_id,
        use_ai_report=use_ai_report,
        settings=cfg,
        openai_client=openai_client,
    )
    return run, report_id


def execute_single_project_deep_research(
    db: Session,
    *,
    run: ResearchRun,
    project_id: int,
    use_ai_report: bool = True,
    max_total_tokens: Optional[int] = None,
    settings: Optional[Settings] = None,
    openai_client: Optional[OpenAIResponsesClient] = None,
    retry_log: Optional[list[dict[str, Any]]] = None,
) -> Optional[int]:
    """Run Phase 2 Deep Research -> Enrichment -> Phase 3 Versioned Report for a single project."""
    cfg = settings or get_settings()
    try:
        stmt = (
            select(InfrastructureProject)
            .where(InfrastructureProject.id == project_id)
            .options(
                selectinload(InfrastructureProject.sources),
                selectinload(InfrastructureProject.evidence_claims),
            )
        )
        project = db.scalar(stmt)
        if not project:
            raise ValueError(f"Infrastructure project {project_id} not found.")

        location_names = list(
            db.scalars(
                select(MonitoredLocation.name)
                .where(MonitoredLocation.is_active.is_(True))
                .order_by(MonitoredLocation.priority.asc(), MonitoredLocation.name.asc())
            ).all()
        )

        client = openai_client or OpenAIResponsesClient(settings=cfg)
        agent = DeepProjectResearchAgent(client=client, settings=cfg)
        deep_kwargs: dict[str, Any] = {
            "existing_sources": list(project.sources),
            "existing_claims": list(project.evidence_claims),
            "monitored_location_names": location_names,
        }
        if max_total_tokens is not None:
            deep_kwargs["max_output_tokens"] = min(
                cfg.deep_research_max_output_tokens,
                max(1000, max_total_tokens - 2500),
            )
            deep_kwargs["max_tool_calls"] = cfg.deep_research_max_tool_calls

        deep_out = agent.research_project(project, **deep_kwargs)

        enrichment = ProjectEnrichmentService().apply_deep_research(
            db,
            project=project,
            deep_output=deep_out,
            research_run_id=run.id,
        )

        allow_ai_report = use_ai_report
        report_max_output: Optional[int] = None
        if max_total_tokens is not None and deep_out.total_tokens is not None:
            remaining_budget = max_total_tokens - deep_out.total_tokens
            if remaining_budget <= 0:
                logger.warning(
                    "Deep Research call for project #%s consumed %s tokens (budget=%s); halting without 2nd AI call.",
                    project.id,
                    deep_out.total_tokens,
                    max_total_tokens,
                )
                allow_ai_report = False
            elif remaining_budget < 3000:
                logger.info(
                    "Skipping 2nd LLM report call for project #%s: remaining token budget (%s) below 3000 safety floor; using deterministic grounded report.",
                    project.id,
                    remaining_budget,
                )
                allow_ai_report = False
            else:
                report_max_output = min(1800, remaining_budget - 1500)

        report_engine = AdaptiveProjectReportEngine(client=client, settings=cfg)
        generated_report = report_engine.generate_report(
            db,
            project_id=project.id,
            use_ai=allow_ai_report,
            max_output_tokens=report_max_output,
        )

        # Sum tokens and calculate cost cleanly without fabricating prices when rates are 0
        in_tok = _sum_optional_ints(deep_out.input_tokens, generated_report.input_tokens)
        out_tok = _sum_optional_ints(deep_out.output_tokens, generated_report.output_tokens)
        tot_tok = _sum_optional_ints(deep_out.total_tokens, generated_report.total_tokens)
        total_cost: Optional[Decimal] = estimate_openai_cost_usd(in_tok, out_tok, settings=cfg)

        persisted_report = persist_versioned_report(
            db,
            project_id=project.id,
            report=generated_report,
            research_run_id=run.id,
        )

        run.search_queries = deep_out.extraction.research_queries_executed or [deep_out.prompt_used]
        run.model_used = deep_out.model_used or cfg.openai_model
        run.projects_discovered = 1
        run.projects_updated = 1 if (enrichment.facts_updated or enrichment.new_sources_added) else 0
        run.duplicates_skipped = 0 if run.projects_updated else 1
        run.new_facts_found = enrichment.new_facts_found
        run.facts_updated = enrichment.facts_updated
        run.conflicting_claims_count = enrichment.conflicting_claims_count
        run.input_tokens = in_tok
        run.output_tokens = out_tok
        run.total_tokens = tot_tok
        run.estimated_cost_usd = total_cost
        if retry_log:
            run.retry_log = retry_log
            run.retry_count = max(0, len(retry_log) - 1)
        run.status = ResearchRunStatus.COMPLETED.value
        run.error_message = None
        run.error_category = None
        run.completed_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(run)
        logger.info(
            "Deep research completed (run_id=%s, project_id=%s, report_v=%s, tokens=%s)",
            run.id,
            project_id,
            persisted_report.version_number,
            tot_tok,
        )
        return persisted_report.id

    except Exception as exc:
        err_cat, is_retryable, safe_msg = classify_research_error(exc)
        logger.warning(
            "Deep research failed (run_id=%s, project_id=%s, category=%s, retryable=%s): %s",
            run.id,
            project_id,
            err_cat,
            is_retryable,
            safe_msg,
        )
        db.rollback()
        failed_run = db.get(ResearchRun, run.id)
        if failed_run:
            failed_run.status = ResearchRunStatus.FAILED.value
            failed_run.error_category = err_cat
            failed_run.error_message = safe_msg
            if isinstance(exc, OpenAIResearchError):
                failed_run.model_used = exc.model or failed_run.model_used
                failed_run.input_tokens = exc.input_tokens
                failed_run.output_tokens = exc.output_tokens
                failed_run.total_tokens = exc.total_tokens
                failed_run.estimated_cost_usd = estimate_openai_cost_usd(
                    exc.input_tokens, exc.output_tokens, settings=cfg
                )
            if retry_log:
                failed_run.retry_log = retry_log
                failed_run.retry_count = max(0, len(retry_log) - 1)
            failed_run.completed_at = datetime.now(timezone.utc)
            db.commit()
        raise
