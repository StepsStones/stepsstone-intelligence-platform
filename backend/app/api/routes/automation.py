"""Phase 6.1 FastAPI routes for 15-day automation foundation, n8n scheduler & budget control."""

from typing import Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Body,
    Depends,
    HTTPException,
    Query,
    Response,
    status,
)
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, get_settings
from app.db.session import SessionLocal, get_db
from app.models.automation import (
    ApiBudgetUsageLog,
    AutomationConsolidatedReport,
    AutomationEmailDelivery,
    AutomationExecution,
    AutomationProjectReportLink,
)
from app.models.enums import (
    AutomationExecutionStatus,
    AutomationStage,
    AutomationTriggerSource,
    EmailDeliveryStatus,
)
from app.models.infrastructure import AIAnalysis, InfrastructureProject, MonitoredLocation
from app.schemas.automation import (
    AutomationConfigUpdateRequest,
    AutomationConsolidatedReportRead,
    AutomationDashboardResponse,
    AutomationEmailDeliveryRead,
    AutomationEmailDeliverySummaryResponse,
    AutomationEmailHistoryResponse,
    AutomationExecutionListResponse,
    AutomationExecutionRead,
    AutomationPauseRequest,
    AutomationProjectReportLinkRead,
    AutomationRecoveryResponse,
    AutomationReportGenerateRequest,
    AutomationReportSummaryResponse,
    AutomationScheduleRead,
    AutomationStatusResponse,
    AutomationTestEmailRequest,
    AutomationTestEmailResponse,
    AutomationTriggerRequest,
    AutomationTriggerResponse,
    BudgetSummaryRead,
    BudgetUsageLogRead,
    EmailReadinessSummaryRead,
    PreflightBudgetPreviewRead,
    ResearchPlanRead,
)
from app.schemas.project import AIAnalysisRead
from app.services.automation.budget_service import (
    current_billing_month,
    get_monthly_spend_summary,
    plan_single_request_budget,
)
from app.services.automation.orchestration_service import (
    ACTIVE_EXECUTION_STATES,
    WORKFLOW_KEY_DEFAULT,
    cancel_execution,
    get_automation_status_snapshot,
    get_or_init_schedule,
    pause_schedule,
    recover_stale_executions,
    resume_schedule,
    trigger_automation_execution,
    update_schedule_config,
)
from app.services.automation.report_orchestrator import (
    AutomationReportOrchestrator,
    get_consolidated_report_pdf_path,
    get_project_report_pdf_path,
)
from app.services.automation.research_runner import (
    FULL_RESEARCH_CATEGORIES,
    AutomationResearchRunner,
    build_research_plan,
    run_execution_in_background,
)
from app.services.automation.single_request_engine import (
    SingleRequestResearchResult,
    build_single_request_research_prompt,
    resolve_research_date_window,
)
from app.services.automation.security_service import (
    require_automation_admin,
    require_automation_reader_or_n8n,
    require_n8n_scheduler_auth,
)

router = APIRouter(prefix="/automation", tags=["Automation Foundation"])


@router.get(
    "/status",
    response_model=AutomationStatusResponse,
    summary="Get read-only 15-day automation scheduler, budget & latest execution status",
)
def get_automation_status(
    workflow_key: str = Query(default=WORKFLOW_KEY_DEFAULT, max_length=80),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AutomationStatusResponse:
    """Safe read-only status endpoint (never triggers AI calls or exposes secrets)."""
    snapshot = get_automation_status_snapshot(db, workflow_key=workflow_key, settings=settings)
    return AutomationStatusResponse.model_validate(snapshot, context={"settings": settings})


@router.get(
    "/dashboard",
    response_model=AutomationDashboardResponse,
    summary="Get Phase 6.5 Automation Control Centre aggregated dashboard telemetry (read-only)",
)
def get_automation_dashboard(
    workflow_key: str = Query(default=WORKFLOW_KEY_DEFAULT, max_length=80),
    execution_limit: int = Query(default=25, ge=1, le=50),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AutomationDashboardResponse:
    """Read-only central Automation Control Centre snapshot across Modules 1–2 and Phases 6.1–6.5."""
    from app.services.automation.dashboard_service import get_automation_control_centre_dashboard

    data = get_automation_control_centre_dashboard(
        db,
        workflow_key=workflow_key,
        execution_limit=execution_limit,
        settings=settings,
    )
    return AutomationDashboardResponse.model_validate(data, context={"settings": settings})


@router.get(
    "/executions",
    response_model=AutomationExecutionListResponse,
    summary="List durable 15-day automation execution history",
)
def list_automation_executions(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    trigger_source: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AutomationExecutionListResponse:
    """Paginated execution history with optional status and trigger-source filters."""
    stmt = select(AutomationExecution)
    count_stmt = select(func.count(AutomationExecution.id))

    if status_filter:
        stmt = stmt.where(AutomationExecution.status == status_filter)
        count_stmt = count_stmt.where(AutomationExecution.status == status_filter)
    if trigger_source:
        stmt = stmt.where(AutomationExecution.trigger_source == trigger_source)
        count_stmt = count_stmt.where(AutomationExecution.trigger_source == trigger_source)

    total = int(db.scalar(count_stmt) or 0)
    rows = list(
        db.scalars(
            stmt.options(
                selectinload(AutomationExecution.steps),
                selectinload(AutomationExecution.email_deliveries),
                selectinload(AutomationExecution.project_report_links),
                selectinload(AutomationExecution.consolidated_report),
            )
            .order_by(desc(AutomationExecution.created_at), desc(AutomationExecution.id))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return AutomationExecutionListResponse(
        total=total,
        page=page,
        page_size=page_size,
        items=[AutomationExecutionRead.model_validate(r, context={"settings": settings}) for r in rows],
    )


@router.get(
    "/executions/{execution_id}",
    response_model=AutomationExecutionRead,
    summary="Get full execution details, ordered stages, and email delivery state",
)
def get_automation_execution_detail(
    execution_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AutomationExecutionRead:
    row = db.scalar(
        select(AutomationExecution)
        .where(AutomationExecution.id == execution_id)
        .options(
            selectinload(AutomationExecution.steps),
            selectinload(AutomationExecution.email_deliveries),
            selectinload(AutomationExecution.project_report_links),
            selectinload(AutomationExecution.consolidated_report),
        )
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Automation execution #{execution_id} not found.",
        )
    return AutomationExecutionRead.model_validate(row, context={"settings": settings})


@router.get(
    "/budget",
    response_model=BudgetSummaryRead,
    summary="Get monthly USD/INR budget ceiling, spend, and remaining balance",
)
def get_automation_budget_summary(
    billing_month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> BudgetSummaryRead:
    schedule = get_or_init_schedule(db, settings=settings)
    summary = get_monthly_spend_summary(
        db,
        schedule=schedule,
        billing_month=billing_month or current_billing_month(),
        settings=settings,
    )
    return BudgetSummaryRead.model_validate(summary)


@router.get(
    "/budget/logs",
    response_model=list[BudgetUsageLogRead],
    summary="List API token & cost ledger entries (failed, incomplete, blocked, succeeded)",
)
def list_budget_usage_logs(
    billing_month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[BudgetUsageLogRead]:
    stmt = select(ApiBudgetUsageLog)
    if billing_month:
        stmt = stmt.where(ApiBudgetUsageLog.billing_month == billing_month)
    rows = list(
        db.scalars(
            stmt.order_by(desc(ApiBudgetUsageLog.recorded_at), desc(ApiBudgetUsageLog.id)).limit(limit)
        ).all()
    )
    return [BudgetUsageLogRead.model_validate(r) for r in rows]


def _handle_trigger(
    *,
    db: Session,
    background_tasks: BackgroundTasks,
    payload: AutomationTriggerRequest,
    trigger_source: AutomationTriggerSource,
    settings: Settings,
) -> AutomationTriggerResponse:
    run_research = bool(payload.execute_research or not payload.dry_run)
    if run_research and not settings.single_request_research_enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Multi-request batch automation mode (SINGLE_REQUEST_RESEARCH_ENABLED=false) "
                "is blocked by Phase 8 strict single-request ₹50 budget policy."
            ),
        )
    if run_research and not settings.openai_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OPENAI_API_KEY is not configured in backend .env.",
        )

    exec_row, dup, next_at, msg = trigger_automation_execution(
        db,
        trigger_source=trigger_source,
        workflow_key=payload.workflow_key,
        execution_uid=payload.execution_uid,
        idempotency_key=payload.idempotency_key,
        scheduled_for=payload.scheduled_for,
        notes=payload.notes,
        queued_for_execution=run_research,
        settings=settings,
    )

    if run_research and not dup and not exec_row.budget_exhausted:
        if payload.background:
            background_tasks.add_task(
                run_execution_in_background,
                exec_row.id,
                locations=payload.locations,
                categories=payload.categories,
                project_ids=payload.project_ids,
                stale_days=payload.stale_days,
                include_discovery=payload.include_discovery,
                include_existing_updates=payload.include_existing_updates,
                generate_reports=payload.generate_reports,
                use_ai_reports=payload.use_ai_reports,
                send_email=payload.send_email,
                settings=settings,
            )
            msg = f"Phase 6.2 execution #{exec_row.id} ({exec_row.execution_uid}) queued in background."
        else:
            schedule = get_or_init_schedule(db, workflow_key=payload.workflow_key, settings=settings)
            runner = AutomationResearchRunner(session_factory=SessionLocal, settings=settings)
            exec_row = runner.execute_single_request_cycle(
                db,
                execution=exec_row,
                schedule=schedule,
                categories=payload.categories,
                monitored_location_names=payload.locations,
            )
            effective_use_ai = False
            if payload.generate_reports and exec_row.status in (
                AutomationExecutionStatus.COMPLETED.value,
                AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value,
            ):
                exec_row = AutomationReportOrchestrator(settings=settings).generate_reports_for_execution(
                    db,
                    execution_id=exec_row.id,
                    use_ai=effective_use_ai,
                    auto_send_email=payload.send_email,
                )
            msg = (
                f"Execution #{exec_row.id} ({exec_row.execution_uid}) finished with "
                f"status '{exec_row.status}'."
            )

    return AutomationTriggerResponse(
        execution=AutomationExecutionRead.model_validate(exec_row),
        duplicate_prevented=dup,
        schedule_next_at=next_at,
        message=msg,
    )


@router.get(
    "/research-plan",
    response_model=ResearchPlanRead,
    summary="Preview the deterministic 12-location & category research plan (zero API calls)",
)
def get_automation_research_plan(
    workflow_key: str = Query(default=WORKFLOW_KEY_DEFAULT, max_length=80),
    include_discovery: bool = Query(default=True),
    include_existing_updates: bool = Query(default=True),
    stale_days: int = Query(default=15, ge=1, le=90),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ResearchPlanRead:
    schedule = get_or_init_schedule(db, workflow_key=workflow_key, settings=settings)
    plan = build_research_plan(
        db,
        schedule=schedule,
        workflow_key=workflow_key,
        stale_days=stale_days,
        include_discovery=include_discovery,
        include_existing_updates=include_existing_updates,
        settings=settings,
    )
    return ResearchPlanRead.model_validate(plan.to_dict())


@router.get(
    "/research-preflight",
    response_model=PreflightBudgetPreviewRead,
    summary="Read-only manual single-request Astra preflight budget & readiness preview (zero API calls)",
)
def preview_manual_research_preflight(
    workflow_key: str = Query(default=WORKFLOW_KEY_DEFAULT, max_length=80),
    locations: Optional[list[str]] = Query(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PreflightBudgetPreviewRead:
    """Inspect model, ₹50 budget ceiling, estimated cost, and guardrails before confirmation."""
    schedule = get_or_init_schedule(db, workflow_key=workflow_key, settings=settings)
    cleaned_locs = [loc.strip() for loc in (locations or []) if loc and loc.strip()]
    target_locs = cleaned_locs or list(
        db.scalars(
            select(MonitoredLocation.name)
            .where(MonitoredLocation.is_active.is_(True))
            .order_by(MonitoredLocation.priority.asc(), MonitoredLocation.name.asc())
        ).all()
    )
    existing_projects = list(
        db.scalars(select(InfrastructureProject).order_by(InfrastructureProject.id.asc())).all()
    )
    date_window = resolve_research_date_window(db, schedule=schedule, settings=settings)

    budget_plan: dict = {}
    for proj_cap in (45, 15, 5, 0):
        cand_inst, cand_prompt = build_single_request_research_prompt(
            monitored_locations=target_locs,
            categories=list(FULL_RESEARCH_CATEGORIES),
            existing_projects=existing_projects,
            max_output_tokens=settings.single_request_max_output_tokens,
            max_tool_calls=settings.single_request_max_tool_calls,
            budget_cap_inr=settings.single_request_execution_budget_inr,
            max_existing_projects=proj_cap,
            date_window=date_window,
        )
        cand_plan = plan_single_request_budget(
            db,
            schedule=schedule,
            trigger_category="manual",
            instructions=cand_inst,
            user_prompt=cand_prompt,
            response_schema=SingleRequestResearchResult,
            settings=settings,
        )
        budget_plan = cand_plan
        if cand_plan.get("allowed"):
            break

    in_flight = db.scalar(
        select(AutomationExecution.id).where(
            AutomationExecution.workflow_key == workflow_key,
            AutomationExecution.status.in_(ACTIVE_EXECUTION_STATES),
            AutomationExecution.completed_at.is_(None),
        )
    )
    is_paused = bool(schedule.is_paused)
    has_active = in_flight is not None
    openai_ok = bool(settings.openai_configured)
    admin_ok = bool((settings.automation_admin_api_key or "").strip())

    allowed = bool(budget_plan.get("allowed"))
    reason = budget_plan.get("reason")
    if not settings.single_request_research_enabled:
        allowed = False
        reason = "Single-request ₹50 budget mode is disabled (SINGLE_REQUEST_RESEARCH_ENABLED=false)."
    elif not openai_ok:
        allowed = False
        reason = "OPENAI_API_KEY is not configured in backend .env."
    elif not admin_ok:
        allowed = False
        reason = "AUTOMATION_ADMIN_API_KEY is not configured in backend .env."
    elif is_paused:
        allowed = False
        reason = "Automation schedule is currently paused. Resume automation before triggering."
    elif has_active:
        allowed = False
        reason = f"Execution #{in_flight} is already active. Overlapping runs are blocked."

    raw_breakdown = budget_plan.get("cost_breakdown") or {}
    return PreflightBudgetPreviewRead(
        allowed=allowed,
        reason=reason,
        pricing_configured=bool(budget_plan.get("pricing_configured")),
        pricing_configuration_status=str(
            budget_plan.get("pricing_configuration_status") or "missing_or_zero"
        ),
        currency_conversion_status=str(
            budget_plan.get("currency_conversion_status") or "missing_or_invalid"
        ),
        model_name=str(budget_plan.get("model_name") or settings.openai_model),
        trigger_category="manual",
        execution_budget_cap_inr=budget_plan.get("execution_budget_cap_inr"),
        safe_target_inr=budget_plan.get("safe_target_inr"),
        safety_reserve_pct=budget_plan.get("safety_reserve_pct", 0.10),
        input_token_limit=budget_plan.get("input_token_limit"),
        output_token_limit=budget_plan.get("output_token_limit"),
        web_search_call_limit=budget_plan.get("web_search_call_limit"),
        base_input_tokens=int(budget_plan.get("base_input_tokens") or 0),
        estimated_max_usd=budget_plan.get("estimated_max_usd"),
        estimated_max_inr=budget_plan.get("estimated_max_inr"),
        cost_breakdown={str(k): str(v) for k, v in raw_breakdown.items()},
        scope_adjusted=bool(budget_plan.get("scope_adjusted")),
        selected_locations_count=len(target_locs),
        schedule_paused=is_paused,
        active_execution_in_flight=has_active,
        openai_configured=openai_ok,
    )


@router.post(
    "/n8n/schedule-trigger",
    response_model=AutomationTriggerResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Secure n8n 15-day scheduler webhook trigger (supports secret rotation & HMAC)",
)
def n8n_schedule_trigger(
    background_tasks: BackgroundTasks,
    payload: AutomationTriggerRequest = AutomationTriggerRequest(),
    _auth_mode: str = Depends(require_n8n_scheduler_auth),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AutomationTriggerResponse:
    """Authenticate n8n scheduler trigger, enforce idempotency/overlap/budget, and optionally run research."""
    return _handle_trigger(
        db=db,
        background_tasks=background_tasks,
        payload=payload,
        trigger_source=AutomationTriggerSource.N8N_SCHEDULER,
        settings=settings,
    )


@router.get(
    "/n8n/executions/{execution_id}",
    response_model=AutomationExecutionRead,
    summary="Secure n8n execution polling endpoint",
    dependencies=[Depends(require_n8n_scheduler_auth)],
)
def n8n_poll_execution(
    execution_id: int,
    db: Session = Depends(get_db),
) -> AutomationExecutionRead:
    return get_automation_execution_detail(execution_id, db)


@router.post(
    "/executions/start",
    response_model=AutomationTriggerResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Administrator manual trigger for automation cycle",
    dependencies=[Depends(require_automation_admin)],
)
def admin_start_automation_execution(
    background_tasks: BackgroundTasks,
    payload: AutomationTriggerRequest = AutomationTriggerRequest(),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AutomationTriggerResponse:
    """Manual admin start (checkpoint when dry_run=true; Phase 6.2 research when execute_research=true)."""
    return _handle_trigger(
        db=db,
        background_tasks=background_tasks,
        payload=payload,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        settings=settings,
    )


@router.post(
    "/executions/{execution_id}/cancel",
    response_model=AutomationExecutionRead,
    summary="Safely cancel an active or queued automation execution (admin RBAC)",
)
def admin_cancel_execution(
    execution_id: int,
    role: str = Depends(require_automation_admin),
    db: Session = Depends(get_db),
) -> AutomationExecutionRead:
    row = cancel_execution(db, execution_id=execution_id, updated_by=role)
    return AutomationExecutionRead.model_validate(row)


# ---------------------------------------------------------------------------
# Phase 6.3: Automatic Individual & Consolidated Reports + PDF Endpoints
# ---------------------------------------------------------------------------


def _build_report_summary_response(execution: AutomationExecution) -> AutomationReportSummaryResponse:
    step_map = {s.step_name: s.status for s in execution.steps}
    links = list(execution.project_report_links or [])
    cons = execution.consolidated_report
    return AutomationReportSummaryResponse(
        execution_id=execution.id,
        execution_uid=execution.execution_uid,
        execution_status=execution.status,
        report_generation_step_status=step_map.get(AutomationStage.REPORT_GENERATION.value, "pending"),
        consolidated_report_step_status=step_map.get(AutomationStage.CONSOLIDATED_REPORT.value, "pending"),
        reports_generated_count=sum(1 for lnk in links if lnk.report_status == "generated"),
        reports_skipped_unchanged_count=sum(1 for lnk in links if lnk.report_status == "skipped_unchanged"),
        reports_failed_count=sum(1 for lnk in links if lnk.report_status == "failed"),
        consolidated_report=AutomationConsolidatedReportRead.model_validate(cons) if cons else None,
        consolidated_pdf_download_path=(
            f"/api/v1/automation/executions/{execution.id}/reports/consolidated/pdf"
            if cons and cons.pdf_file_path
            else None
        ),
        individual_reports=[AutomationProjectReportLinkRead.model_validate(lnk) for lnk in links],
    )


@router.post(
    "/executions/{execution_id}/reports/generate",
    response_model=AutomationReportSummaryResponse,
    summary="Generate idempotent individual & consolidated reports + PDFs for an execution",
    dependencies=[Depends(require_automation_admin)],
)
def trigger_execution_report_generation(
    execution_id: int,
    payload: AutomationReportGenerateRequest = AutomationReportGenerateRequest(),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AutomationReportSummaryResponse:
    exec_existing = db.get(AutomationExecution, execution_id)
    if (
        exec_existing is not None
        and payload.use_ai
        and (
            settings.single_request_research_enabled
            or exec_existing.astra_requests_used >= 1
            or bool((exec_existing.execution_summary or {}).get("single_request_mode"))
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Phase 6.7 prohibits extra Astra AI requests during report generation; set use_ai=false.",
        )
    execution = AutomationReportOrchestrator(settings=settings).generate_reports_for_execution(
        db,
        execution_id=execution_id,
        use_ai=payload.use_ai,
        retry_failed_only=payload.retry_failed_only,
        auto_send_email=payload.send_email,
    )
    return _build_report_summary_response(execution)


@router.post(
    "/executions/{execution_id}/reports/retry",
    response_model=AutomationReportSummaryResponse,
    summary="Safely retry failed individual or consolidated report steps for an execution",
    dependencies=[Depends(require_automation_admin)],
)
def retry_failed_execution_reports(
    execution_id: int,
    payload: AutomationReportGenerateRequest = AutomationReportGenerateRequest(),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AutomationReportSummaryResponse:
    exec_existing = db.get(AutomationExecution, execution_id)
    if (
        exec_existing is not None
        and payload.use_ai
        and (
            settings.single_request_research_enabled
            or exec_existing.astra_requests_used >= 1
            or bool((exec_existing.execution_summary or {}).get("single_request_mode"))
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Phase 6.7 prohibits extra Astra AI requests during report generation; set use_ai=false.",
        )
    execution = AutomationReportOrchestrator(settings=settings).generate_reports_for_execution(
        db,
        execution_id=execution_id,
        use_ai=payload.use_ai,
        retry_failed_only=True,
        auto_send_email=payload.send_email,
    )
    return _build_report_summary_response(execution)


@router.get(
    "/executions/{execution_id}/reports",
    response_model=AutomationReportSummaryResponse,
    summary="List individual reports and consolidated report status for an execution",
    dependencies=[Depends(require_automation_reader_or_n8n)],
)
def list_execution_reports(
    execution_id: int,
    db: Session = Depends(get_db),
) -> AutomationReportSummaryResponse:
    execution = db.scalar(
        select(AutomationExecution)
        .where(AutomationExecution.id == execution_id)
        .options(
            selectinload(AutomationExecution.steps),
            selectinload(AutomationExecution.project_report_links),
            selectinload(AutomationExecution.consolidated_report),
        )
    )
    if not execution:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Automation execution #{execution_id} not found.",
        )
    return _build_report_summary_response(execution)


@router.get(
    "/executions/{execution_id}/reports/projects/{project_id}",
    response_model=AIAnalysisRead,
    summary="Retrieve persisted individual project report generated during an execution",
    dependencies=[Depends(require_automation_reader_or_n8n)],
)
def get_execution_individual_report(
    execution_id: int,
    project_id: int,
    db: Session = Depends(get_db),
) -> AIAnalysisRead:
    link = db.scalar(
        select(AutomationProjectReportLink).where(
            AutomationProjectReportLink.execution_id == execution_id,
            AutomationProjectReportLink.project_id == project_id,
        )
    )
    if not link or not link.ai_analysis_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No generated report recorded for project #{project_id} in execution #{execution_id}.",
        )
    analysis = db.get(AIAnalysis, link.ai_analysis_id)
    if not analysis:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Linked AIAnalysis #{link.ai_analysis_id} not found.",
        )
    return AIAnalysisRead.model_validate(analysis)


@router.get(
    "/executions/{execution_id}/reports/consolidated",
    response_model=AutomationConsolidatedReportRead,
    summary="Retrieve consolidated Chennai Infrastructure Intelligence report for an execution",
    dependencies=[Depends(require_automation_reader_or_n8n)],
)
def get_execution_consolidated_report(
    execution_id: int,
    db: Session = Depends(get_db),
) -> AutomationConsolidatedReportRead:
    cons = db.scalar(
        select(AutomationConsolidatedReport).where(
            AutomationConsolidatedReport.execution_id == execution_id
        )
    )
    if not cons:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Consolidated report not found for execution #{execution_id}.",
        )
    return AutomationConsolidatedReportRead.model_validate(cons)


@router.get(
    "/executions/{execution_id}/reports/projects/{project_id}/pdf",
    summary="Download stored individual project PDF for an execution",
    dependencies=[Depends(require_automation_reader_or_n8n)],
)
def download_execution_project_pdf(
    execution_id: int,
    project_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    path, filename = get_project_report_pdf_path(
        db, execution_id=execution_id, project_id=project_id, settings=settings
    )
    return Response(
        content=path.read_bytes(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/executions/{execution_id}/reports/consolidated/pdf",
    summary="Download stored consolidated Chennai infrastructure PDF for an execution",
    dependencies=[Depends(require_automation_reader_or_n8n)],
)
def download_execution_consolidated_pdf(
    execution_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    path, filename = get_consolidated_report_pdf_path(
        db, execution_id=execution_id, settings=settings
    )
    return Response(
        content=path.read_bytes(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# Phase 6.4: Automatic Management Email Delivery Endpoints
# ---------------------------------------------------------------------------


def _build_email_summary_response(
    db: Session,
    execution: AutomationExecution,
    settings: Settings,
) -> AutomationEmailDeliverySummaryResponse:
    from app.services.automation.email_service import (
        redact_secrets,
        validate_smtp_configuration,
    )

    schedule = get_or_init_schedule(db, workflow_key=execution.workflow_key, settings=settings)
    readiness_dict = validate_smtp_configuration(
        settings, schedule=schedule, require_recipients=True
    )
    step_map = {s.step_name: s for s in execution.steps}
    email_step = step_map.get(AutomationStage.EMAIL_DELIVERY.value)
    deliveries = list(execution.email_deliveries or [])
    sent_cnt = sum(1 for d in deliveries if d.delivery_status == EmailDeliveryStatus.SENT.value)
    failed_rows = [d for d in deliveries if d.delivery_status == EmailDeliveryStatus.FAILED.value]
    pending_cnt = sum(1 for d in deliveries if d.delivery_status == EmailDeliveryStatus.PENDING.value)

    attempt_times = [d.last_attempt_at or d.sent_at for d in deliveries if (d.last_attempt_at or d.sent_at)]
    last_attempt = max(attempt_times) if attempt_times else None
    latest_err = (
        failed_rows[-1].error_message
        if failed_rows and failed_rows[-1].error_message
        else (email_step.error_message if email_step and email_step.error_message else None)
    )
    cons_attached = any(
        any(isinstance(att, dict) and att.get("kind") == "consolidated" for att in (d.attached_files_json or []))
        for d in deliveries
    )
    links_fallback = any(d.links_fallback_used for d in deliveries)
    cons = execution.consolidated_report
    if cons_attached:
        cons_pdf_status = "attached"
    elif links_fallback and cons and cons.pdf_file_path:
        cons_pdf_status = "link_fallback"
    elif cons and cons.pdf_file_path:
        cons_pdf_status = "ready_not_sent"
    else:
        cons_pdf_status = "unavailable"

    return AutomationEmailDeliverySummaryResponse(
        execution_id=execution.id,
        execution_uid=execution.execution_uid,
        execution_status=execution.status,
        email_delivery_status=execution.email_delivery_status,
        email_step_status=email_step.status if email_step else "pending",
        configured_recipient_count=int(readiness_dict["configured_recipient_count"]),
        configured_cc_count=int(readiness_dict["configured_cc_count"]),
        sent_count=sent_cnt,
        failed_count=len(failed_rows),
        pending_count=pending_cnt,
        last_attempt_at=last_attempt,
        latest_error_message=redact_secrets(latest_err, settings) if latest_err else None,
        consolidated_pdf_attached=cons_attached,
        links_fallback_used=links_fallback,
        consolidated_pdf_status=cons_pdf_status,
        readiness=EmailReadinessSummaryRead.model_validate(readiness_dict),
        deliveries=[AutomationEmailDeliveryRead.model_validate(d) for d in deliveries],
    )


@router.get(
    "/email/readiness",
    response_model=EmailReadinessSummaryRead,
    summary="Check SMTP & management recipient readiness without exposing credentials",
    dependencies=[Depends(require_automation_reader_or_n8n)],
)
def get_email_delivery_readiness(
    workflow_key: str = Query(default=WORKFLOW_KEY_DEFAULT, max_length=80),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> EmailReadinessSummaryRead:
    from app.services.automation.email_service import validate_smtp_configuration

    schedule = get_or_init_schedule(db, workflow_key=workflow_key, settings=settings)
    readiness = validate_smtp_configuration(settings, schedule=schedule, require_recipients=True)
    return EmailReadinessSummaryRead.model_validate(readiness)


@router.post(
    "/email/test",
    response_model=AutomationTestEmailResponse,
    summary="Send ONE system test email with a deterministic existing-data consolidated PDF (0 Astra calls)",
    dependencies=[Depends(require_automation_admin)],
)
def trigger_system_test_email(
    payload: Optional[AutomationTestEmailRequest] = Body(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AutomationTestEmailResponse:
    from app.services.automation.email_service import AutomationEmailDeliveryService

    req = payload or AutomationTestEmailRequest()
    record, duplicate_prevented, pdf_info = AutomationEmailDeliveryService(
        settings=settings
    ).deliver_test_email(db, idempotency_key=req.idempotency_key)
    return AutomationTestEmailResponse(
        delivery=AutomationEmailDeliveryRead.model_validate(record, context={"settings": settings}),
        duplicate_prevented=duplicate_prevented,
        pdf_filename=str(pdf_info["filename"]),
        pdf_size_bytes=int(pdf_info["size_bytes"]),
        pdf_sha256=str(pdf_info["sha256"]),
        astra_calls_executed=0,
        message=(
            "Idempotent test email already sent previously."
            if duplicate_prevented
            else f"Test email delivered to {record.recipient_email} with deterministic existing-data PDF (0 Astra calls)."
        ),
    )


@router.get(
    "/email/test-history",
    response_model=AutomationEmailHistoryResponse,
    summary="List system email delivery test records without execution clutter",
    dependencies=[Depends(require_automation_reader_or_n8n)],
)
def list_test_email_history(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AutomationEmailHistoryResponse:
    stmt = select(AutomationEmailDelivery).where(
        AutomationEmailDelivery.delivery_classification == "email_delivery_test"
    )
    count_stmt = select(func.count(AutomationEmailDelivery.id)).where(
        AutomationEmailDelivery.delivery_classification == "email_delivery_test"
    )
    total = int(db.scalar(count_stmt) or 0)
    rows = list(
        db.scalars(
            stmt.order_by(desc(AutomationEmailDelivery.updated_at), desc(AutomationEmailDelivery.id))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return AutomationEmailHistoryResponse(
        total=total,
        page=page,
        page_size=page_size,
        items=[AutomationEmailDeliveryRead.model_validate(r, context={"settings": settings}) for r in rows],
    )


@router.get(
    "/email/history",
    response_model=AutomationEmailHistoryResponse,
    summary="List paginated email delivery history across automation executions",
    dependencies=[Depends(require_automation_reader_or_n8n)],
)
def list_email_delivery_history(
    execution_id: Optional[int] = Query(default=None, ge=1),
    delivery_status: Optional[str] = Query(default=None, max_length=50),
    recipient_email: Optional[str] = Query(default=None, max_length=320),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> AutomationEmailHistoryResponse:
    stmt = select(AutomationEmailDelivery)
    count_stmt = select(func.count(AutomationEmailDelivery.id))
    if execution_id is not None:
        stmt = stmt.where(AutomationEmailDelivery.execution_id == execution_id)
        count_stmt = count_stmt.where(AutomationEmailDelivery.execution_id == execution_id)
    if delivery_status:
        stmt = stmt.where(AutomationEmailDelivery.delivery_status == delivery_status)
        count_stmt = count_stmt.where(AutomationEmailDelivery.delivery_status == delivery_status)
    if recipient_email:
        cleaned_email = recipient_email.strip().lower()
        stmt = stmt.where(AutomationEmailDelivery.recipient_email == cleaned_email)
        count_stmt = count_stmt.where(AutomationEmailDelivery.recipient_email == cleaned_email)

    total = int(db.scalar(count_stmt) or 0)
    rows = list(
        db.scalars(
            stmt.order_by(desc(AutomationEmailDelivery.updated_at), desc(AutomationEmailDelivery.id))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return AutomationEmailHistoryResponse(
        total=total,
        page=page,
        page_size=page_size,
        items=[AutomationEmailDeliveryRead.model_validate(r) for r in rows],
    )


@router.get(
    "/executions/{execution_id}/email",
    response_model=AutomationEmailDeliverySummaryResponse,
    summary="Get per-recipient email delivery status and safe error details for an execution",
    dependencies=[Depends(require_automation_reader_or_n8n)],
)
def get_execution_email_status(
    execution_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AutomationEmailDeliverySummaryResponse:
    execution = db.scalar(
        select(AutomationExecution)
        .where(AutomationExecution.id == execution_id)
        .options(
            selectinload(AutomationExecution.steps),
            selectinload(AutomationExecution.email_deliveries),
            selectinload(AutomationExecution.consolidated_report),
        )
    )
    if not execution:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Automation execution #{execution_id} not found.",
        )
    return _build_email_summary_response(db, execution, settings)


@router.post(
    "/executions/{execution_id}/email/send",
    response_model=AutomationEmailDeliverySummaryResponse,
    summary="Trigger idempotent management briefing email delivery using configured recipients only",
    dependencies=[Depends(require_automation_admin)],
)
def trigger_execution_email_delivery(
    execution_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AutomationEmailDeliverySummaryResponse:
    from app.services.automation.email_service import AutomationEmailDeliveryService

    execution = AutomationEmailDeliveryService(settings=settings).deliver_for_execution(
        db,
        execution_id=execution_id,
        retry_failed_only=False,
        require_enabled=True,
    )
    return _build_email_summary_response(db, execution, settings)


@router.post(
    "/executions/{execution_id}/email/retry",
    response_model=AutomationEmailDeliverySummaryResponse,
    summary="Retry ONLY failed email deliveries for an execution (never resends already sent emails)",
    dependencies=[Depends(require_automation_admin)],
)
def retry_failed_execution_emails(
    execution_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AutomationEmailDeliverySummaryResponse:
    from app.services.automation.email_service import AutomationEmailDeliveryService

    execution = AutomationEmailDeliveryService(settings=settings).deliver_for_execution(
        db,
        execution_id=execution_id,
        retry_failed_only=True,
        require_enabled=True,
    )
    return _build_email_summary_response(db, execution, settings)


@router.post(
    "/executions/{execution_id}/research/retry",
    response_model=AutomationExecutionRead,
    summary="Retry ONLY failed research tasks for an execution (respects retry limits & budget)",
    dependencies=[Depends(require_automation_admin)],
)
def retry_failed_execution_research(
    execution_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AutomationExecutionRead:
    execution = AutomationResearchRunner(session_factory=SessionLocal, settings=settings).retry_failed_research(
        db,
        execution_id=execution_id,
    )
    return AutomationExecutionRead.model_validate(execution)


@router.post(
    "/pause",
    response_model=AutomationScheduleRead,
    summary="Pause automated 15-day workflow scheduling (admin RBAC)",
)
def admin_pause_automation(
    payload: Optional[AutomationPauseRequest] = Body(default=None),
    role: str = Depends(require_automation_admin),
    db: Session = Depends(get_db),
) -> AutomationScheduleRead:
    schedule = pause_schedule(db, updated_by=role, reason=payload.reason if payload else None)
    return AutomationScheduleRead.model_validate(schedule)


@router.post(
    "/resume",
    response_model=AutomationScheduleRead,
    summary="Resume automated 15-day workflow scheduling (admin RBAC)",
)
def admin_resume_automation(
    role: str = Depends(require_automation_admin),
    db: Session = Depends(get_db),
) -> AutomationScheduleRead:
    schedule = resume_schedule(db, updated_by=role)
    return AutomationScheduleRead.model_validate(schedule)


@router.patch(
    "/config",
    response_model=AutomationScheduleRead,
    summary="Update scheduler interval, recipients & USD/INR budget ceilings (admin RBAC)",
)
def admin_update_automation_config(
    payload: AutomationConfigUpdateRequest,
    role: str = Depends(require_automation_admin),
    db: Session = Depends(get_db),
) -> AutomationScheduleRead:
    schedule = update_schedule_config(db, payload, updated_by=role)
    return AutomationScheduleRead.model_validate(schedule)


@router.post(
    "/recover",
    response_model=AutomationRecoveryResponse,
    summary="Recover stale/timed-out automation executions after backend restart (admin RBAC)",
    dependencies=[Depends(require_automation_admin)],
)
def admin_recover_automation(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AutomationRecoveryResponse:
    res = recover_stale_executions(db, settings=settings)
    return AutomationRecoveryResponse(**res)
