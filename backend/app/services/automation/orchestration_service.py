"""Phase 6.1 durable workflow orchestration, overlap lock, retry backoff, and restart recovery."""

import logging
import socket
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, get_settings
from app.db.session import SessionLocal
from app.models.automation import (
    AutomationEmailDelivery,
    AutomationExecution,
    AutomationExecutionStep,
    AutomationSchedule,
)
from app.models.enums import (
    AutomationExecutionStatus,
    AutomationStage,
    AutomationStepStatus,
    AutomationTriggerSource,
    BudgetRequestStatus,
    EmailDeliveryStatus,
)
from app.schemas.automation import AutomationConfigUpdateRequest
from app.services.automation.budget_service import (
    check_budget_before_execution,
    effective_single_execution_budget_inr,
    get_monthly_spend_summary,
    record_budget_usage,
)

logger = logging.getLogger(__name__)

WORKFLOW_KEY_DEFAULT = "infrastructure_15day_cycle"
LEGACY_NON_ROLLING_CRON = "0 2 */15 * *"

ACTIVE_EXECUTION_STATES = (
    AutomationExecutionStatus.SCHEDULED.value,
    AutomationExecutionStatus.QUEUED.value,
    AutomationExecutionStatus.RUNNING.value,
)

ORDERED_WORKFLOW_STAGES: tuple[str, ...] = (
    AutomationStage.SCHEDULER.value,
    AutomationStage.DISCOVERY.value,
    AutomationStage.EVIDENCE_VALIDATION.value,
    AutomationStage.DATABASE_UPDATE.value,
    AutomationStage.REPORT_GENERATION.value,
    AutomationStage.CONSOLIDATED_REPORT.value,
    AutomationStage.EMAIL_DELIVERY.value,
)


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def compute_exponential_backoff_seconds(
    retry_count: int,
    *,
    base_seconds: int = 60,
    max_cap_seconds: int = 3600,
) -> int:
    """Compute bounded exponential retry delay in seconds."""
    exponent = max(0, retry_count)
    return min(max_cap_seconds, base_seconds * (2**exponent))


def compute_next_run_at(
    *,
    interval_days: int = 15,
    last_run_at: Optional[datetime] = None,
    existing_next_run_at: Optional[datetime] = None,
    hour_utc: int = 2,
    minute_utc: int = 0,
    now: Optional[datetime] = None,
) -> datetime:
    """Compute timezone-aware UTC next_run_at for exact rolling N-day cadence."""
    ref_now = _as_utc(now) or datetime.now(timezone.utc)
    days = max(1, int(interval_days))

    anchor = _as_utc(last_run_at)
    if anchor is not None:
        candidate = anchor.replace(hour=hour_utc, minute=minute_utc, second=0, microsecond=0) + timedelta(
            days=days
        )
        while candidate <= ref_now:
            candidate += timedelta(days=days)
        return candidate

    existing = _as_utc(existing_next_run_at)
    if existing is not None:
        if existing > ref_now:
            return existing
        candidate = existing
        while candidate <= ref_now:
            candidate += timedelta(days=days)
        return candidate

    slot = ref_now.replace(hour=hour_utc, minute=minute_utc, second=0, microsecond=0)
    if slot <= ref_now:
        slot += timedelta(days=days)
    return slot


def reconcile_schedule_next_run(
    db: Session,
    *,
    schedule: AutomationSchedule,
    settings: Optional[Settings] = None,
    now: Optional[datetime] = None,
    commit: bool = False,
) -> bool:
    """Normalize legacy non-rolling cron and persist timezone-aware next_scheduled_at without activating."""
    cfg = settings or get_settings()
    ref_now = _as_utc(now) or datetime.now(timezone.utc)
    changed = False

    if (schedule.cron_expression or "").strip() == LEGACY_NON_ROLLING_CRON:
        schedule.cron_expression = None
        changed = True

    existing_next = _as_utc(schedule.next_scheduled_at)
    if existing_next is None or existing_next <= ref_now:
        last_anchor = schedule.last_execution_at or schedule.last_scheduled_at
        schedule.next_scheduled_at = compute_next_run_at(
            interval_days=schedule.interval_days,
            last_run_at=last_anchor,
            existing_next_run_at=existing_next,
            hour_utc=cfg.automation_schedule_hour_utc,
            minute_utc=cfg.automation_schedule_minute_utc,
            now=ref_now,
        )
        changed = True

    if changed and commit:
        db.commit()
        db.refresh(schedule)
    return changed


def get_or_init_schedule(
    db: Session,
    *,
    workflow_key: str = WORKFLOW_KEY_DEFAULT,
    settings: Optional[Settings] = None,
) -> AutomationSchedule:
    """Load persistent workflow schedule configuration or create safe defaults from env."""
    cfg = settings or get_settings()
    schedule = db.scalar(
        select(AutomationSchedule).where(AutomationSchedule.workflow_key == workflow_key)
    )
    if schedule is not None:
        reconcile_schedule_next_run(db, schedule=schedule, settings=cfg, commit=True)
        return schedule

    cron_val = (cfg.automation_cron_expression or "").strip() or None
    if cron_val == LEGACY_NON_ROLLING_CRON:
        cron_val = None

    initial_next = compute_next_run_at(
        interval_days=cfg.automation_schedule_interval_days,
        hour_utc=cfg.automation_schedule_hour_utc,
        minute_utc=cfg.automation_schedule_minute_utc,
    )

    schedule = AutomationSchedule(
        workflow_key=workflow_key,
        workflow_name="StepsStone 15-Day Infrastructure Intelligence Workflow",
        is_enabled=cfg.automation_enabled,
        is_paused=False,
        interval_days=cfg.automation_schedule_interval_days,
        cron_expression=cron_val,
        scheduler_provider="n8n",
        concurrency_limit=cfg.deep_research_max_concurrent,
        max_projects_per_run=cfg.bulk_research_default_max_projects,
        monthly_budget_usd=(
            Decimal(str(cfg.automation_monthly_budget_usd))
            if cfg.automation_monthly_budget_usd is not None
            else None
        ),
        monthly_budget_inr=(
            Decimal(str(cfg.automation_monthly_budget_inr))
            if cfg.automation_monthly_budget_inr is not None
            else None
        ),
        usd_to_inr_rate=(
            Decimal(str(cfg.automation_usd_to_inr_rate))
            if cfg.automation_usd_to_inr_rate is not None
            else None
        ),
        per_execution_budget_usd=(
            Decimal(str(cfg.automation_execution_budget_usd))
            if cfg.automation_execution_budget_usd is not None
            else None
        ),
        per_execution_max_tokens=cfg.bulk_research_default_token_budget,
        recipient_emails=cfg.automation_to_list,
        cc_emails=cfg.automation_cc_list,
        next_scheduled_at=initial_next,
        n8n_workflow_active_verified=False,
    )
    db.add(schedule)
    db.commit()
    db.refresh(schedule)
    return schedule


def _load_execution_full(db: Session, execution_id: int) -> AutomationExecution:
    loaded = db.scalar(
        select(AutomationExecution)
        .where(AutomationExecution.id == execution_id)
        .options(
            selectinload(AutomationExecution.steps),
            selectinload(AutomationExecution.email_deliveries),
            selectinload(AutomationExecution.project_report_links),
            selectinload(AutomationExecution.consolidated_report),
        )
    )
    if not loaded:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Automation execution #{execution_id} not found.",
        )
    return loaded


def get_automation_status_snapshot(
    db: Session,
    *,
    workflow_key: str = WORKFLOW_KEY_DEFAULT,
    settings: Optional[Settings] = None,
) -> dict:
    """Assemble safe read-only Automation Control Centre snapshot (zero secrets exposed)."""
    cfg = settings or get_settings()
    schedule = get_or_init_schedule(db, workflow_key=workflow_key, settings=cfg)
    budget = get_monthly_spend_summary(db, schedule=schedule, settings=cfg)

    active_exec = db.scalar(
        select(AutomationExecution)
        .where(
            AutomationExecution.workflow_key == workflow_key,
            AutomationExecution.status.in_(ACTIVE_EXECUTION_STATES),
        )
        .options(
            selectinload(AutomationExecution.steps),
            selectinload(AutomationExecution.email_deliveries),
            selectinload(AutomationExecution.project_report_links),
            selectinload(AutomationExecution.consolidated_report),
        )
        .order_by(desc(AutomationExecution.id))
        .limit(1)
    )
    latest_exec = db.scalar(
        select(AutomationExecution)
        .where(AutomationExecution.workflow_key == workflow_key)
        .options(
            selectinload(AutomationExecution.steps),
            selectinload(AutomationExecution.email_deliveries),
            selectinload(AutomationExecution.project_report_links),
            selectinload(AutomationExecution.consolidated_report),
        )
        .order_by(desc(AutomationExecution.created_at), desc(AutomationExecution.id))
        .limit(1)
    )

    from app.services.automation.email_service import validate_smtp_configuration

    email_readiness = validate_smtp_configuration(cfg, schedule=schedule, require_recipients=True)

    return {
        "schedule": schedule,
        "budget": budget,
        "active_execution": active_exec,
        "latest_execution": latest_exec,
        "security_readiness": {
            "n8n_secret_configured": bool((cfg.n8n_webhook_secret or "").strip()),
            "n8n_rotation_secret_configured": bool((cfg.n8n_webhook_secret_previous or "").strip()),
            "hmac_signing_configured": bool((cfg.n8n_hmac_signing_secret or "").strip()),
            "admin_key_configured": bool((cfg.automation_admin_api_key or "").strip()),
            "smtp_enabled": bool(cfg.smtp_enabled),
            "smtp_configured": bool(email_readiness["configured"]),
        },
        "email_readiness": email_readiness,
        "phase_status": "phase_6_7_single_request_research",
    }


def trigger_automation_execution(
    db: Session,
    *,
    trigger_source: AutomationTriggerSource,
    workflow_key: str = WORKFLOW_KEY_DEFAULT,
    execution_uid: Optional[str] = None,
    idempotency_key: Optional[str] = None,
    scheduled_for: Optional[datetime] = None,
    estimated_cost_usd: Optional[Decimal] = None,
    notes: Optional[str] = None,
    queued_for_execution: bool = False,
    settings: Optional[Settings] = None,
) -> tuple[AutomationExecution, bool, Optional[datetime], str]:
    """Validate idempotency, pause/overlap guards & budget, then persist durable Phase 6.1 run."""
    cfg = settings or get_settings()
    schedule = get_or_init_schedule(db, workflow_key=workflow_key, settings=cfg)
    now = datetime.now(timezone.utc)

    # 1. Idempotency check
    cleaned_idem = idempotency_key.strip() if idempotency_key else None
    if cleaned_idem:
        existing = db.scalar(
            select(AutomationExecution)
            .where(AutomationExecution.idempotency_key == cleaned_idem)
            .options(
                selectinload(AutomationExecution.steps),
                selectinload(AutomationExecution.email_deliveries),
            )
        )
        if existing is not None:
            return (
                existing,
                True,
                schedule.next_scheduled_at,
                f"Duplicate request prevented cleanly by idempotency_key '{cleaned_idem}'.",
            )

    # 2. Schedule enabled/paused guard
    if schedule.is_paused:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Automation schedule is currently paused. Resume automation before triggering.",
        )
    if trigger_source == AutomationTriggerSource.N8N_SCHEDULER and not schedule.is_enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Automation schedule is disabled. Enable automation in config before scheduled triggers.",
        )

    # 3. Overlap guard — prevent concurrent active/unfinished scheduled executions
    in_flight = db.scalar(
        select(AutomationExecution).where(
            AutomationExecution.workflow_key == workflow_key,
            AutomationExecution.status.in_(ACTIVE_EXECUTION_STATES),
            AutomationExecution.completed_at.is_(None),
        )
    )
    if in_flight is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Execution #{in_flight.id} ({in_flight.execution_uid}) is already active "
                f"with status '{in_flight.status}'. Overlapping runs are blocked."
            ),
        )

    uid = (execution_uid or f"exec-{uuid.uuid4().hex[:16]}").strip()
    sched_ts = scheduled_for or now
    next_run_ts = compute_next_run_at(
        interval_days=schedule.interval_days,
        last_run_at=sched_ts,
        hour_utc=cfg.automation_schedule_hour_utc,
        minute_utc=cfg.automation_schedule_minute_utc,
        now=now,
    )
    lock_owner = f"{socket.gethostname()}-phase6"

    trig_cat = (
        "automatic"
        if trigger_source == AutomationTriggerSource.N8N_SCHEDULER
        else "manual"
    )
    bud_scope = "automatic_monthly" if trig_cat == "automatic" else "manual_isolated"
    exec_cap_inr = effective_single_execution_budget_inr(schedule, cfg)

    # 4. Budget pre-flight check (mandatory API cost control)
    allowed, stop_reason, budget_summary = check_budget_before_execution(
        db,
        schedule=schedule,
        estimated_cost_usd=estimated_cost_usd,
        trigger_category=trig_cat,
        settings=cfg,
    )

    if not allowed:
        exhausted_exec = AutomationExecution(
            execution_uid=uid,
            workflow_key=workflow_key,
            trigger_source=trigger_source.value,
            trigger_category=trig_cat,
            budget_scope=bud_scope,
            idempotency_key=cleaned_idem,
            status=AutomationExecutionStatus.BUDGET_EXHAUSTED.value,
            current_stage=AutomationStage.SCHEDULER.value,
            scheduled_for=sched_ts,
            started_at=now,
            completed_at=now,
            heartbeat_at=now,
            lock_owner=lock_owner,
            timeout_seconds=cfg.automation_execution_timeout_seconds,
            retry_count=0,
            max_retries=cfg.automation_retry_max_attempts,
            email_delivery_status=EmailDeliveryStatus.SKIPPED_DISABLED.value,
            model_name=cfg.openai_model,
            budget_cap_usd=budget_summary.get("per_execution_budget_usd")
            or budget_summary.get("monthly_budget_usd"),
            budget_cap_inr=exec_cap_inr,
            budget_exhausted=True,
            budget_stop_reason=stop_reason,
            error_category="budget_exhausted",
            error_message=stop_reason,
            config_snapshot={
                "interval_days": schedule.interval_days,
                "phase": "6.7",
                "trigger_category": trig_cat,
                "budget_scope": bud_scope,
                "notes": notes,
            },
        )
        db.add(exhausted_exec)
        db.flush()

        for order_idx, stage_name in enumerate(ORDERED_WORKFLOW_STAGES, start=1):
            st = (
                AutomationStepStatus.BUDGET_BLOCKED.value
                if stage_name == AutomationStage.DISCOVERY.value
                else AutomationStepStatus.SKIPPED.value
            )
            db.add(
                AutomationExecutionStep(
                    execution_id=exhausted_exec.id,
                    step_name=stage_name,
                    step_order=order_idx,
                    status=st,
                    started_at=now if stage_name == AutomationStage.SCHEDULER.value else None,
                    completed_at=now,
                    error_message=stop_reason if st == AutomationStepStatus.BUDGET_BLOCKED.value else None,
                )
            )
        db.commit()

        record_budget_usage(
            db,
            operation_type="scheduler_preflight",
            request_status=BudgetRequestStatus.BLOCKED_BUDGET,
            execution_id=exhausted_exec.id,
            provider="openai",
            model_name=cfg.openai_model,
            trigger_category=trig_cat,
            notes=stop_reason,
        )
        schedule.last_scheduled_at = sched_ts
        schedule.next_scheduled_at = next_run_ts
        schedule.last_execution_at = now
        schedule.last_execution_id = exhausted_exec.id
        db.commit()

        logger.warning(
            "Blocked automation execution uid=%s due to budget limit: %s",
            uid,
            stop_reason,
        )
        return (
            _load_execution_full(db, exhausted_exec.id),
            False,
            next_run_ts,
            f"Execution #{exhausted_exec.id} stopped cleanly: {stop_reason}",
        )

    # 5. Persist execution header (COMPLETED checkpoint in Phase 6.1 dry-run; QUEUED when Phase 6.7/6.2 runs)
    execution = AutomationExecution(
        execution_uid=uid,
        workflow_key=workflow_key,
        trigger_source=trigger_source.value,
        trigger_category=trig_cat,
        budget_scope=bud_scope,
        idempotency_key=cleaned_idem,
        status=(
            AutomationExecutionStatus.QUEUED.value
            if queued_for_execution
            else AutomationExecutionStatus.COMPLETED.value
        ),
        current_stage=AutomationStage.SCHEDULER.value,
        scheduled_for=sched_ts,
        started_at=now,
        completed_at=None if queued_for_execution else now,
        heartbeat_at=now,
        lock_owner=lock_owner,
        timeout_seconds=cfg.automation_execution_timeout_seconds,
        retry_count=0,
        max_retries=cfg.automation_retry_max_attempts,
        email_delivery_status=(
            EmailDeliveryStatus.NOT_STARTED.value
            if schedule.recipient_emails
            else EmailDeliveryStatus.SKIPPED_NO_RECIPIENTS.value
        ),
        model_name=cfg.openai_model,
        budget_cap_usd=budget_summary.get("per_execution_budget_usd")
        or budget_summary.get("monthly_budget_usd"),
        budget_cap_inr=exec_cap_inr,
        budget_exhausted=False,
        config_snapshot={
            "interval_days": schedule.interval_days,
            "concurrency_limit": schedule.concurrency_limit,
            "max_projects_per_run": schedule.max_projects_per_run,
            "single_request_mode": bool(cfg.single_request_research_enabled),
            "trigger_category": trig_cat,
            "budget_scope": bud_scope,
            "phase": "6.7" if queued_for_execution else "6.1",
            "paid_calls_executed": False,
            "notes": notes,
        },
        execution_summary={
            "phase": "6.2_queued" if queued_for_execution else "6.1_foundation",
            "scheduler_checkpoint": "recorded",
            "discovery_engine": "queued" if queued_for_execution else "deferred_to_phase_6_2",
            "reporting_engine": "deferred_to_phase_6_3",
            "email_delivery": "deferred_to_phase_6_4",
        },
    )
    db.add(execution)
    db.flush()

    for order_idx, stage_name in enumerate(ORDERED_WORKFLOW_STAGES, start=1):
        is_sched = stage_name == AutomationStage.SCHEDULER.value
        is_phase62 = stage_name in (
            AutomationStage.DISCOVERY.value,
            AutomationStage.EVIDENCE_VALIDATION.value,
            AutomationStage.DATABASE_UPDATE.value,
        )
        step_status = (
            AutomationStepStatus.COMPLETED.value
            if is_sched
            else (
                AutomationStepStatus.PENDING.value
                if (queued_for_execution and is_phase62)
                else AutomationStepStatus.DEFERRED_NEXT_PHASE.value
            )
        )
        db.add(
            AutomationExecutionStep(
                execution_id=execution.id,
                step_name=stage_name,
                step_order=order_idx,
                status=step_status,
                attempt_count=1 if is_sched else 0,
                started_at=now if is_sched else None,
                completed_at=now if is_sched else None,
                details_json=(
                    {"phase": "6.2" if queued_for_execution else "6.1"}
                    if is_sched
                    else {"awaiting_phase": stage_name}
                ),
            )
        )

    schedule.last_scheduled_at = sched_ts
    schedule.last_execution_at = now
    schedule.next_scheduled_at = next_run_ts
    schedule.last_execution_id = execution.id
    db.commit()

    logger.info(
        "Recorded automation execution id=%s uid=%s trigger=%s queued=%s.",
        execution.id,
        execution.execution_uid,
        trigger_source.value,
        queued_for_execution,
    )
    msg = (
        f"Phase 6.2 research execution #{execution.id} ({execution.execution_uid}) queued."
        if queued_for_execution
        else (
            f"Phase 6.1 automation execution #{execution.id} ({execution.execution_uid}) "
            "accepted and recorded cleanly without paid AI/email execution."
        )
    )
    return (
        _load_execution_full(db, execution.id),
        False,
        next_run_ts,
        msg,
    )


def cancel_execution(
    db: Session,
    *,
    execution_id: int,
    updated_by: str = "admin",
) -> AutomationExecution:
    """Safely cancel an active or queued automation execution without deleting history."""
    execution = _load_execution_full(db, execution_id)
    if execution.status in (
        AutomationExecutionStatus.COMPLETED.value,
        AutomationExecutionStatus.CANCELLED.value,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Automation execution #{execution_id} is already '{execution.status}'.",
        )
    now = datetime.now(timezone.utc)
    execution.status = AutomationExecutionStatus.CANCELLED.value
    execution.completed_at = now
    execution.error_category = "cancelled"
    execution.error_message = f"Cancelled by {updated_by}."
    for step in execution.steps:
        if step.status in (
            AutomationStepStatus.PENDING.value,
            AutomationStepStatus.RUNNING.value,
        ):
            step.status = AutomationStepStatus.SKIPPED.value
            step.completed_at = now
            step.error_message = execution.error_message
    db.commit()
    return _load_execution_full(db, execution_id)


def pause_schedule(
    db: Session,
    *,
    workflow_key: str = WORKFLOW_KEY_DEFAULT,
    updated_by: str = "admin",
    reason: Optional[str] = None,
) -> AutomationSchedule:
    schedule = get_or_init_schedule(db, workflow_key=workflow_key)
    schedule.is_paused = True
    cleaned_reason = (reason or "").strip()
    schedule.updated_by = (
        f"{updated_by}: {cleaned_reason}"[:120] if cleaned_reason else updated_by
    )
    db.commit()
    db.refresh(schedule)
    return schedule


def resume_schedule(
    db: Session,
    *,
    workflow_key: str = WORKFLOW_KEY_DEFAULT,
    updated_by: str = "admin",
) -> AutomationSchedule:
    schedule = get_or_init_schedule(db, workflow_key=workflow_key)
    schedule.is_paused = False
    schedule.updated_by = updated_by
    reconcile_schedule_next_run(db, schedule=schedule, commit=False)
    db.commit()
    db.refresh(schedule)
    return schedule


def update_schedule_config(
    db: Session,
    payload: AutomationConfigUpdateRequest,
    *,
    workflow_key: str = WORKFLOW_KEY_DEFAULT,
    updated_by: str = "admin",
) -> AutomationSchedule:
    from app.services.automation.email_service import parse_and_validate_recipients

    schedule = get_or_init_schedule(db, workflow_key=workflow_key)
    data = payload.model_dump(exclude_unset=True)
    if "recipient_emails" in data or "cc_emails" in data:
        raw_to = data.get("recipient_emails", schedule.recipient_emails or [])
        raw_cc = data.get("cc_emails", getattr(schedule, "cc_emails", None) or [])
        valid_to, valid_cc, invalid = parse_and_validate_recipients(raw_to or [], raw_cc or [])
        if invalid:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid recipient email address(es): {', '.join(invalid[:5])}",
            )
        if "recipient_emails" in data:
            data["recipient_emails"] = valid_to
        if "cc_emails" in data:
            data["cc_emails"] = valid_cc

    for field_name, val in data.items():
        if field_name == "cron_expression" and (val or "").strip() == LEGACY_NON_ROLLING_CRON:
            val = None
        setattr(schedule, field_name, val)
    schedule.updated_by = updated_by
    if payload.interval_days is not None:
        cfg = get_settings()
        schedule.next_scheduled_at = compute_next_run_at(
            interval_days=schedule.interval_days,
            last_run_at=schedule.last_scheduled_at or schedule.last_execution_at,
            hour_utc=cfg.automation_schedule_hour_utc,
            minute_utc=cfg.automation_schedule_minute_utc,
        )
    else:
        reconcile_schedule_next_run(db, schedule=schedule, commit=False)
    db.commit()
    db.refresh(schedule)
    return schedule


def recover_stale_executions(
    db: Optional[Session] = None,
    *,
    settings: Optional[Settings] = None,
) -> dict[str, int]:
    """Recover abandoned running/timed-out automation executions after backend restart."""
    cfg = settings or get_settings()
    own_session = db is None
    sess = db or SessionLocal()
    now = datetime.now(timezone.utc)
    stale_cutoff = now - timedelta(seconds=cfg.automation_stale_heartbeat_seconds)
    recovered_executions = 0
    timed_out_executions = 0
    recovered_steps = 0

    try:
        candidates = list(
            sess.scalars(
                select(AutomationExecution).where(
                    AutomationExecution.status.in_(
                        [AutomationExecutionStatus.RUNNING.value, AutomationExecutionStatus.QUEUED.value]
                    ),
                    or_(
                        AutomationExecution.heartbeat_at.is_(None),
                        AutomationExecution.heartbeat_at < stale_cutoff,
                        AutomationExecution.started_at.is_not(None),
                    ),
                )
            ).all()
        )

        for exec_row in candidates:
            started_ref = _as_utc(exec_row.started_at or exec_row.created_at)
            hb_ref = _as_utc(exec_row.heartbeat_at)
            is_timed_out = bool(
                started_ref and (now - started_ref).total_seconds() > exec_row.timeout_seconds
            )
            is_stale_hb = bool(hb_ref is None or hb_ref < stale_cutoff)
            if not (is_timed_out or is_stale_hb):
                continue

            exec_row.status = AutomationExecutionStatus.FAILED.value
            exec_row.completed_at = now
            if is_timed_out:
                exec_row.error_category = "execution_timeout"
                exec_row.error_message = (
                    f"Automation execution exceeded timeout ({exec_row.timeout_seconds}s) and was safely failed."
                )
                timed_out_executions += 1
            else:
                exec_row.error_category = "worker_interrupted"
                exec_row.error_message = "Automation execution abandoned across backend restart."
                recovered_executions += 1

            if exec_row.retry_count < exec_row.max_retries:
                delay = compute_exponential_backoff_seconds(
                    exec_row.retry_count,
                    base_seconds=cfg.automation_retry_backoff_seconds,
                )
                exec_row.next_retry_at = now + timedelta(seconds=delay)

            running_steps = list(
                sess.scalars(
                    select(AutomationExecutionStep).where(
                        AutomationExecutionStep.execution_id == exec_row.id,
                        AutomationExecutionStep.status == AutomationStepStatus.RUNNING.value,
                    )
                ).all()
            )
            for st_row in running_steps:
                st_row.status = AutomationStepStatus.FAILED.value
                st_row.completed_at = now
                st_row.error_message = exec_row.error_message
                recovered_steps += 1

            pending_emails = list(
                sess.scalars(
                    select(AutomationEmailDelivery).where(
                        AutomationEmailDelivery.execution_id == exec_row.id,
                        AutomationEmailDelivery.delivery_status == EmailDeliveryStatus.PENDING.value,
                    )
                ).all()
            )
            if pending_emails:
                exec_row.email_delivery_status = EmailDeliveryStatus.FAILED.value
            for email_row in pending_emails:
                email_row.delivery_status = EmailDeliveryStatus.FAILED.value
                email_row.error_category = "worker_interrupted"
                email_row.error_message = (
                    "Email delivery interrupted across backend restart; eligible for retry."
                )
                email_row.next_retry_at = now + timedelta(
                    seconds=compute_exponential_backoff_seconds(
                        email_row.attempt_count,
                        base_seconds=cfg.automation_retry_backoff_seconds,
                    )
                )

        for sched in sess.scalars(select(AutomationSchedule)).all():
            reconcile_schedule_next_run(sess, schedule=sched, settings=cfg, now=now, commit=False)

        sess.commit()
        if recovered_executions or timed_out_executions:
            logger.info(
                "Automation startup recovery: stale=%s, timed_out=%s, steps=%s",
                recovered_executions,
                timed_out_executions,
                recovered_steps,
            )
        return {
            "recovered_executions": recovered_executions,
            "timed_out_executions": timed_out_executions,
            "recovered_steps": recovered_steps,
        }
    finally:
        if own_session:
            sess.close()
