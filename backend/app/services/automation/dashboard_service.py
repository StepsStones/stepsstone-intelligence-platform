"""Phase 6.5 Central Automation Control Centre read-only dashboard aggregation service."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, get_settings
from app.models.automation import (
    ApiBudgetUsageLog,
    AutomationEmailDelivery,
    AutomationExecution,
    AutomationExecutionStep,
    AutomationProjectReportLink,
    AutomationSchedule,
)
from app.models.enums import (
    AutomationExecutionStatus,
    AutomationStepStatus,
    AutomationTriggerSource,
    BulkJobItemStatus,
    EmailDeliveryStatus,
    ResearchRunStatus,
    VerificationStatus,
)
from app.models.infrastructure import (
    InfrastructureProject,
    MonitoredLocation,
    ProjectLocationMapping,
    ResearchRun,
)
from app.models.research_engine import BulkResearchJobItem
from app.services.automation.budget_service import (
    effective_single_execution_budget_inr,
    get_monthly_spend_summary,
    plan_single_request_budget,
)
from app.services.automation.email_service import redact_secrets, validate_smtp_configuration
from app.services.automation.orchestration_service import (
    ACTIVE_EXECUTION_STATES,
    WORKFLOW_KEY_DEFAULT,
    get_or_init_schedule,
)
from app.services.automation.report_orchestrator import is_project_specific_official_source
from app.services.automation.research_runner import FULL_RESEARCH_CATEGORIES


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _compute_duration_seconds(exec_row: AutomationExecution) -> Optional[float]:
    start = _as_utc(exec_row.started_at)
    if start is None:
        return None
    end = _as_utc(exec_row.completed_at) or datetime.now(timezone.utc)
    return round(max(0.0, (end - start).total_seconds()), 2)


def _derive_overall_status(
    schedule: AutomationSchedule,
    active_exec: Optional[AutomationExecution],
) -> str:
    if active_exec is not None:
        return "running"
    if schedule.is_paused:
        return "paused"
    if schedule.is_enabled:
        return "active"
    return "disabled"


def _derive_pause_reason(schedule: AutomationSchedule) -> Optional[str]:
    if not schedule.is_paused:
        return None
    upd = (schedule.updated_by or "").strip()
    if ":" in upd:
        return upd.split(":", 1)[1].strip() or f"Paused by {upd}"
    return f"Schedule paused ({upd})" if upd else "Schedule paused by administrator"


def _build_n8n_readiness(
    db: Session,
    *,
    schedule: AutomationSchedule,
    settings: Settings,
) -> dict[str, Any]:
    secret_ok = bool((settings.n8n_webhook_secret or "").strip())
    rot_ok = bool((settings.n8n_webhook_secret_previous or "").strip())
    hmac_ok = bool((settings.n8n_hmac_signing_secret or "").strip())
    admin_ok = bool((settings.automation_admin_api_key or "").strip())

    last_ok_exec = db.scalar(
        select(AutomationExecution)
        .where(
            AutomationExecution.workflow_key == schedule.workflow_key,
            AutomationExecution.trigger_source == AutomationTriggerSource.N8N_SCHEDULER.value,
            AutomationExecution.status.in_(
                [
                    AutomationExecutionStatus.COMPLETED.value,
                    AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value,
                ]
            ),
        )
        .order_by(desc(AutomationExecution.created_at), desc(AutomationExecution.id))
        .limit(1)
    )
    last_fail_exec = db.scalar(
        select(AutomationExecution)
        .where(
            AutomationExecution.workflow_key == schedule.workflow_key,
            AutomationExecution.trigger_source == AutomationTriggerSource.N8N_SCHEDULER.value,
            AutomationExecution.status.in_(
                [
                    AutomationExecutionStatus.FAILED.value,
                    AutomationExecutionStatus.BUDGET_EXHAUSTED.value,
                ]
            ),
        )
        .order_by(desc(AutomationExecution.created_at), desc(AutomationExecution.id))
        .limit(1)
    )

    newer_fail = bool(
        last_fail_exec is not None
        and (
            last_ok_exec is None
            or (_as_utc(last_fail_exec.created_at) or datetime.min.replace(tzinfo=timezone.utc))
            > (_as_utc(last_ok_exec.created_at) or datetime.min.replace(tzinfo=timezone.utc))
        )
    )

    if not secret_ok:
        activation_status = "not_configured"
        activation_label = "Not Configured"
        note = "N8N_WEBHOOK_SECRET is not set on backend. Webhook triggers remain locked (503)."
    elif newer_fail:
        activation_status = "connection_error"
        activation_label = "Connection / Trigger Error"
        note = (
            f"Most recent n8n webhook execution (#{last_fail_exec.id}) ended with error: "
            f"{redact_secrets(last_fail_exec.error_message or last_fail_exec.status, settings)[:240]}"
        )
    elif schedule.is_enabled and not schedule.is_paused and schedule.n8n_workflow_active_verified:
        activation_status = "active_and_verified"
        activation_label = "Active and Verified"
        note = "n8n webhook secret configured, schedule enabled, and workflow activation verified."
    else:
        activation_status = "configured_but_inactive"
        activation_label = "Configured but Inactive"
        note = (
            "Backend webhook security is configured, but live n8n scheduling is inactive/paused or "
            "not yet verified in n8n."
        )

    return {
        "activation_status": activation_status,
        "activation_label": activation_label,
        "status_note": note,
        "webhook_endpoint": f"{settings.api_v1_prefix.rstrip('/')}/automation/n8n/schedule-trigger",
        "poll_endpoint": f"{settings.api_v1_prefix.rstrip('/')}/automation/n8n/executions/{{execution_id}}",
        "webhook_secret_configured": secret_ok,
        "rotation_secret_configured": rot_ok,
        "hmac_signing_configured": hmac_ok,
        "admin_key_configured": admin_ok,
        "auth_status": "configured" if secret_ok else "not_configured",
        "expected_interval_days": schedule.interval_days,
        "scheduling_mode": "rolling_interval_utc",
        "cron_is_exact_rolling_interval": False,
        "schedule_description": (
            f"Rolling {schedule.interval_days}-day UTC schedule tracked via persisted next_run_at "
            f"(fixed cron DOM '*/15' is not used because month lengths vary 28–31 days)."
        ),
        "cron_expression": schedule.cron_expression,
        "next_scheduled_at": schedule.next_scheduled_at,
        "next_run_at": schedule.next_scheduled_at,
        "n8n_workflow_active_verified": bool(schedule.n8n_workflow_active_verified),
        "last_successful_trigger_at": last_ok_exec.created_at if last_ok_exec else None,
        "last_successful_execution_id": last_ok_exec.id if last_ok_exec else None,
        "last_failed_trigger_at": last_fail_exec.created_at if last_fail_exec else None,
        "last_failed_execution_id": last_fail_exec.id if last_fail_exec else None,
        "last_failed_reason": (
            redact_secrets(last_fail_exec.error_message or "", settings)[:300]
            if last_fail_exec and last_fail_exec.error_message
            else None
        ),
    }


def get_automation_control_centre_dashboard(
    db: Session,
    *,
    workflow_key: str = WORKFLOW_KEY_DEFAULT,
    execution_limit: int = 25,
    settings: Optional[Settings] = None,
) -> dict[str, Any]:
    """Assemble full read-only Phase 6.5 Automation Control Centre dashboard state."""
    cfg = settings or get_settings()
    schedule = get_or_init_schedule(db, workflow_key=workflow_key, settings=cfg)
    budget = get_monthly_spend_summary(db, schedule=schedule, settings=cfg)
    email_readiness = validate_smtp_configuration(cfg, schedule=schedule, require_recipients=True)

    # Load executions
    all_execs = list(
        db.scalars(
            select(AutomationExecution)
            .where(AutomationExecution.workflow_key == workflow_key)
            .options(
                selectinload(AutomationExecution.steps),
                selectinload(AutomationExecution.email_deliveries),
                selectinload(AutomationExecution.project_report_links),
                selectinload(AutomationExecution.consolidated_report),
            )
            .order_by(desc(AutomationExecution.created_at), desc(AutomationExecution.id))
            .limit(max(50, execution_limit))
        ).all()
    )
    active_exec = next(
        (ex for ex in all_execs if ex.status in ACTIVE_EXECUTION_STATES),
        None,
    )
    latest_exec = all_execs[0] if all_execs else None

    total_exec_count = int(
        db.scalar(
            select(func.count(AutomationExecution.id)).where(
                AutomationExecution.workflow_key == workflow_key
            )
        )
        or 0
    )
    status_counts = {
        row[0]: int(row[1])
        for row in db.execute(
            select(AutomationExecution.status, func.count(AutomationExecution.id))
            .where(AutomationExecution.workflow_key == workflow_key)
            .group_by(AutomationExecution.status)
        ).all()
    }

    overview = {
        "overall_status": _derive_overall_status(schedule, active_exec),
        "current_execution_status": (active_exec or latest_exec).status if (active_exec or latest_exec) else None,
        "last_execution_at": schedule.last_execution_at or (latest_exec.started_at if latest_exec else None),
        "next_scheduled_at": schedule.next_scheduled_at,
        "next_run_at": schedule.next_scheduled_at,
        "scheduling_mode": "rolling_interval_utc",
        "interval_days": schedule.interval_days,
        "is_enabled": schedule.is_enabled,
        "is_paused": schedule.is_paused,
        "pause_reason": _derive_pause_reason(schedule),
        "total_executions": total_exec_count,
        "completed_executions": status_counts.get(AutomationExecutionStatus.COMPLETED.value, 0),
        "completed_with_errors_executions": status_counts.get(
            AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value, 0
        ),
        "failed_executions": (
            status_counts.get(AutomationExecutionStatus.FAILED.value, 0)
            + status_counts.get(AutomationExecutionStatus.BUDGET_EXHAUSTED.value, 0)
        ),
        "running_executions": (
            status_counts.get(AutomationExecutionStatus.RUNNING.value, 0)
            + status_counts.get(AutomationExecutionStatus.QUEUED.value, 0)
            + status_counts.get(AutomationExecutionStatus.SCHEDULED.value, 0)
        ),
        "cancelled_executions": status_counts.get(AutomationExecutionStatus.CANCELLED.value, 0),
    }

    # Section C: 12 Locations & 13 Categories research monitoring
    locations = list(
        db.scalars(
            select(MonitoredLocation).order_by(
                MonitoredLocation.priority.asc(), MonitoredLocation.name.asc()
            )
        ).all()
    )
    projects = list(
        db.scalars(
            select(InfrastructureProject).options(
                selectinload(InfrastructureProject.location_mappings),
                selectinload(InfrastructureProject.sources),
            )
        ).all()
    )
    proj_by_id = {p.id: p for p in projects}

    mappings = list(db.scalars(select(ProjectLocationMapping)).all())
    mappings_by_loc: dict[int, list[ProjectLocationMapping]] = {}
    for m in mappings:
        mappings_by_loc.setdefault(m.location_id, []).append(m)

    location_coverage: list[dict[str, Any]] = []
    for loc in locations:
        loc_maps = mappings_by_loc.get(loc.id, [])
        linked_ids = {m.project_id for m in loc_maps}
        linked_projects = [proj_by_id[pid] for pid in linked_ids if pid in proj_by_id]
        verified_cnt = sum(
            1 for p in linked_projects if p.verification_status == VerificationStatus.VERIFIED.value
        )
        partial_cnt = sum(
            1
            for p in linked_projects
            if p.verification_status == VerificationStatus.PARTIALLY_VERIFIED.value
        )
        unverified_cnt = len(linked_projects) - verified_cnt - partial_cnt
        direct_cnt = sum(
            1
            for m in loc_maps
            if (m.relevance_type or "").lower() == "direct"
            or "direct" in (m.impact_classification or "").lower()
        )
        last_dates = [p.last_researched_at for p in linked_projects if p.last_researched_at]
        location_coverage.append(
            {
                "location_id": loc.id,
                "location_name": loc.name,
                "district": loc.district,
                "corridor": loc.corridor,
                "is_active": loc.is_active,
                "total_projects": len(linked_projects),
                "verified_projects": verified_cnt,
                "partially_verified_projects": partial_cnt,
                "unverified_projects": unverified_cnt,
                "direct_scope_projects": direct_cnt,
                "last_researched_at": max(last_dates) if last_dates else None,
            }
        )

    projects_by_cat: dict[str, list[InfrastructureProject]] = {}
    for p in projects:
        projects_by_cat.setdefault(p.category, []).append(p)

    category_coverage: list[dict[str, Any]] = []
    seen_cats: set[str] = set()
    ordered_cats = list(FULL_RESEARCH_CATEGORIES) + [
        c for c in sorted(projects_by_cat.keys()) if c not in FULL_RESEARCH_CATEGORIES
    ]
    for cat in ordered_cats:
        if cat in seen_cats:
            continue
        seen_cats.add(cat)
        c_projs = projects_by_cat.get(cat, [])
        last_dates = [p.last_researched_at for p in c_projs if p.last_researched_at]
        in_plan = cat in FULL_RESEARCH_CATEGORIES
        category_coverage.append(
            {
                "category": cat,
                "in_active_research_plan": in_plan,
                "category_role": "Active Research Plan" if in_plan else "Legacy DB Category",
                "total_projects": len(c_projs),
                "verified_projects": sum(
                    1 for p in c_projs if p.verification_status == VerificationStatus.VERIFIED.value
                ),
                "incomplete_projects": sum(
                    1
                    for p in c_projs
                    if p.estimated_cost is None
                    or p.expected_completion_date is None
                    or p.announcement_date is None
                ),
                "conflicting_claims_projects": sum(
                    1 for p in c_projs if p.has_conflicting_claims
                ),
                "last_researched_at": max(last_dates) if last_dates else None,
            }
        )

    # Failed or incomplete research tasks
    failed_steps = list(
        db.scalars(
            select(AutomationExecutionStep)
            .where(
                AutomationExecutionStep.status.in_(
                    [AutomationStepStatus.FAILED.value, AutomationStepStatus.BUDGET_BLOCKED.value]
                )
            )
            .order_by(desc(AutomationExecutionStep.updated_at))
            .limit(15)
        ).all()
    )
    failed_bulk_items = list(
        db.scalars(
            select(BulkResearchJobItem)
            .where(BulkResearchJobItem.status == BulkJobItemStatus.FAILED.value)
            .order_by(desc(BulkResearchJobItem.updated_at))
            .limit(15)
        ).all()
    )
    failed_runs = list(
        db.scalars(
            select(ResearchRun)
            .where(
                ResearchRun.status.in_(
                    [ResearchRunStatus.FAILED.value, ResearchRunStatus.COMPLETED_WITH_ERRORS.value]
                )
            )
            .order_by(desc(ResearchRun.started_at))
            .limit(10)
        ).all()
    )

    failed_tasks: list[dict[str, Any]] = []
    for st in failed_steps:
        failed_tasks.append(
            {
                "task_type": "execution_step",
                "task_scope": "automation",
                "execution_id": st.execution_id,
                "task_label": f"Exec #{st.execution_id} step '{st.step_name}'",
                "status": st.status,
                "error_message": redact_secrets(st.error_message or "", cfg)[:300] or None,
                "occurred_at": st.updated_at,
            }
        )
    for bi in failed_bulk_items:
        failed_tasks.append(
            {
                "task_type": "bulk_project_item",
                "task_scope": "automation",
                "execution_id": None,
                "task_label": f"Bulk job #{bi.bulk_job_id} project #{bi.project_id}",
                "status": bi.status,
                "error_message": redact_secrets(bi.last_error or "", cfg)[:300] or None,
                "occurred_at": bi.updated_at,
            }
        )
    for rr in failed_runs:
        failed_tasks.append(
            {
                "task_type": "research_run",
                "task_scope": "historical_module1",
                "execution_id": None,
                "task_label": f"Module 1 ResearchRun #{rr.id} ({rr.run_scope})",
                "status": rr.status,
                "error_message": redact_secrets(rr.error_message or "", cfg)[:300] or None,
                "occurred_at": rr.started_at,
            }
        )
    failed_tasks.sort(
        key=lambda t: _as_utc(t.get("occurred_at")) or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )

    research_totals = {
        "monitored_locations_count": len(locations),
        "planner_categories_count": len(FULL_RESEARCH_CATEGORIES),
        "populated_categories_count": sum(1 for c in category_coverage if c["total_projects"] > 0),
        "categories_count": len(category_coverage),
        "total_projects": len(projects),
        "officially_verified_projects": sum(
            1 for p in projects if p.verification_status == VerificationStatus.VERIFIED.value
        ),
        "partially_verified_projects": sum(
            1
            for p in projects
            if p.verification_status == VerificationStatus.PARTIALLY_VERIFIED.value
        ),
        "unverified_projects": sum(
            1 for p in projects if p.verification_status == VerificationStatus.UNVERIFIED.value
        ),
        "automation_projects_discovered": sum(e.projects_discovered for e in all_execs),
        "automation_projects_created": sum(e.projects_created for e in all_execs),
        "automation_projects_updated": sum(e.projects_updated for e in all_execs),
        "automation_duplicates_skipped": sum(e.duplicates_skipped for e in all_execs),
        "failed_tasks_count": len(failed_tasks),
    }

    # Section D: Execution history enriched with duration & email/report counts
    execution_history_items: list[dict[str, Any]] = []
    for ex in all_execs[:execution_limit]:
        deliveries = list(ex.email_deliveries or [])
        links = list(ex.project_report_links or [])
        execution_history_items.append(
            {
                "execution": ex,
                "duration_seconds": _compute_duration_seconds(ex),
                "emails_sent_count": sum(
                    1 for d in deliveries if d.delivery_status == EmailDeliveryStatus.SENT.value
                ),
                "emails_failed_count": sum(
                    1 for d in deliveries if d.delivery_status == EmailDeliveryStatus.FAILED.value
                ),
                "individual_reports_count": sum(
                    1 for lnk in links if lnk.report_status in ("generated", "skipped_unchanged")
                ),
                "consolidated_pdf_ready": bool(
                    (ex.consolidated_report and ex.consolidated_report.pdf_file_path)
                    or ex.consolidated_report_pdf_path
                ),
            }
        )

    # Section E: Recent Reports Overview (Phase 6.3 reuse)
    recent_links = list(
        db.scalars(
            select(AutomationProjectReportLink)
            .order_by(desc(AutomationProjectReportLink.created_at), desc(AutomationProjectReportLink.id))
            .limit(20)
        ).all()
    )
    individual_reports_overview = [
        {
            "id": lnk.id,
            "execution_id": lnk.execution_id,
            "project_id": lnk.project_id,
            "project_name": (
                proj_by_id[lnk.project_id].project_name
                if lnk.project_id in proj_by_id
                else f"Project #{lnk.project_id}"
            ),
            "version_number": lnk.version_number,
            "report_status": lnk.report_status,
            "pdf_ready": bool(lnk.pdf_file_path),
            "pdf_size_bytes": lnk.pdf_size_bytes,
            "generated_at": lnk.created_at,
            "download_path": (
                f"/automation/executions/{lnk.execution_id}/reports/projects/{lnk.project_id}/pdf"
                if lnk.pdf_file_path
                else None
            ),
            "error_message": redact_secrets(lnk.error_message or "", cfg)[:240]
            if lnk.error_message
            else None,
        }
        for lnk in recent_links
    ]
    consolidated_reports_overview = [
        ex.consolidated_report
        for ex in all_execs
        if ex.consolidated_report is not None
    ][:10]

    # Section F: Email delivery monitoring summary
    latest_deliveries = list(latest_exec.email_deliveries or []) if latest_exec else []
    latest_sent = sum(
        1 for d in latest_deliveries if d.delivery_status == EmailDeliveryStatus.SENT.value
    )
    latest_failed_rows = [
        d for d in latest_deliveries if d.delivery_status == EmailDeliveryStatus.FAILED.value
    ]
    latest_attempts = [
        d.last_attempt_at or d.sent_at
        for d in latest_deliveries
        if (d.last_attempt_at or d.sent_at)
    ]
    email_step = (
        next((s for s in latest_exec.steps if s.step_name == "email_delivery"), None)
        if latest_exec
        else None
    )
    safe_email_err = (
        redact_secrets(latest_failed_rows[-1].error_message or "", cfg)[:400]
        if latest_failed_rows and latest_failed_rows[-1].error_message
        else (
            redact_secrets(email_step.error_message or "", cfg)[:400]
            if email_step and email_step.error_message
            else None
        )
    )
    test_email_rows = list(
        db.scalars(
            select(AutomationEmailDelivery)
            .where(AutomationEmailDelivery.delivery_classification == "email_delivery_test")
            .order_by(desc(AutomationEmailDelivery.created_at), desc(AutomationEmailDelivery.id))
            .limit(5)
        ).all()
    )
    email_monitoring = {
        "readiness": email_readiness,
        "latest_execution_id": latest_exec.id if latest_exec else None,
        "latest_delivery_status": (
            latest_exec.email_delivery_status if latest_exec else EmailDeliveryStatus.NOT_STARTED.value
        ),
        "latest_sent_count": latest_sent,
        "latest_failed_count": len(latest_failed_rows),
        "last_delivery_at": max(latest_attempts) if latest_attempts else None,
        "safe_error_message": safe_email_err,
        "latest_test_delivery": test_email_rows[0] if test_email_rows else None,
        "test_deliveries": test_email_rows,
    }

    # Section G: Budget monitoring + current execution usage + recent logs
    usage_source = active_exec or latest_exec
    usage_cap_inr = (
        Decimal(usage_source.budget_cap_inr)
        if usage_source and usage_source.budget_cap_inr is not None
        else budget.get("single_execution_budget_inr")
    )
    usage_eff_inr = (
        Decimal(usage_source.actual_cost_inr)
        if usage_source and usage_source.actual_cost_inr is not None
        else (
            Decimal(usage_source.estimated_cost_inr)
            if usage_source and usage_source.estimated_cost_inr is not None
            else None
        )
    )
    rem_exec_inr = (
        max(Decimal("0.00"), usage_cap_inr - usage_eff_inr).quantize(Decimal("0.01"))
        if usage_cap_inr is not None and usage_eff_inr is not None
        else usage_cap_inr
    )
    from app.services.automation.single_request_engine import (
        SingleRequestResearchResult,
        build_single_request_research_prompt,
    )

    preflight_preview: dict[str, Any] = {}
    locs_names = [loc.name for loc in locations]
    cats_list = list(FULL_RESEARCH_CATEGORIES)
    ordered_projects = sorted(projects, key=lambda p: p.id)
    exec_cap_preview = effective_single_execution_budget_inr(schedule, cfg)
    for proj_cap in (45, 15, 5, 0):
        cand_inst, cand_prompt = build_single_request_research_prompt(
            monitored_locations=locs_names,
            categories=cats_list,
            existing_projects=ordered_projects,
            max_output_tokens=cfg.single_request_max_output_tokens,
            max_tool_calls=cfg.single_request_max_tool_calls,
            budget_cap_inr=exec_cap_preview,
            max_existing_projects=proj_cap,
        )
        cand_plan = plan_single_request_budget(
            db,
            schedule=schedule,
            trigger_category="manual",
            instructions=cand_inst,
            user_prompt=cand_prompt,
            response_schema=SingleRequestResearchResult,
            settings=cfg,
        )
        preflight_preview = cand_plan
        if cand_plan.get("allowed"):
            break
    preflight_preview["cost_breakdown"] = {
        k: str(v) for k, v in (preflight_preview.get("cost_breakdown") or {}).items()
    }

    current_execution_usage = {
        "execution_id": usage_source.id if usage_source else None,
        "execution_uid": usage_source.execution_uid if usage_source else None,
        "execution_status": usage_source.status if usage_source else None,
        "trigger_category": usage_source.trigger_category if usage_source else None,
        "model_name": (
            (usage_source.model_name if usage_source else None) or cfg.openai_model
        ),
        "astra_requests_used": usage_source.astra_requests_used if usage_source else None,
        "input_token_limit": (
            usage_source.input_token_limit
            if usage_source and usage_source.input_token_limit is not None
            else preflight_preview.get("input_token_limit")
        ),
        "output_token_limit": (
            usage_source.output_token_limit
            if usage_source and usage_source.output_token_limit is not None
            else preflight_preview.get("output_token_limit")
        ),
        "web_search_call_limit": (
            usage_source.web_search_call_limit
            if usage_source and usage_source.web_search_call_limit is not None
            else preflight_preview.get("web_search_call_limit")
        ),
        "web_search_tool_calls": usage_source.web_search_tool_calls if usage_source else None,
        "input_tokens": usage_source.input_tokens if usage_source else None,
        "output_tokens": usage_source.output_tokens if usage_source else None,
        "reasoning_tokens": usage_source.reasoning_tokens if usage_source else None,
        "total_tokens": usage_source.total_tokens if usage_source else None,
        "estimated_max_cost_inr": (
            Decimal(usage_source.estimated_max_cost_inr)
            if usage_source and usage_source.estimated_max_cost_inr is not None
            else preflight_preview.get("estimated_max_inr")
        ),
        "estimated_cost_inr": (
            Decimal(usage_source.estimated_cost_inr)
            if usage_source and usage_source.estimated_cost_inr is not None
            else None
        ),
        "actual_cost_usd": (
            Decimal(usage_source.actual_cost_usd)
            if usage_source and usage_source.actual_cost_usd is not None
            else None
        ),
        "actual_cost_inr": (
            Decimal(usage_source.actual_cost_inr)
            if usage_source and usage_source.actual_cost_inr is not None
            else None
        ),
        "cost_is_estimated": bool(usage_source.cost_is_estimated) if usage_source else True,
        "budget_cap_inr": usage_cap_inr,
        "remaining_execution_budget_inr": rem_exec_inr,
        "budget_stop_reason": (
            usage_source.budget_stop_reason
            if usage_source and usage_source.budget_stop_reason
            else (None if preflight_preview.get("allowed") else preflight_preview.get("reason"))
        ),
    }
    recent_budget_logs = list(
        db.scalars(
            select(ApiBudgetUsageLog)
            .order_by(desc(ApiBudgetUsageLog.recorded_at), desc(ApiBudgetUsageLog.id))
            .limit(12)
        ).all()
    )

    n8n_integration = _build_n8n_readiness(db, schedule=schedule, settings=cfg)

    # Historical Module 1 ResearchRuns (strictly separated from Phase 6 AutomationExecutions)
    linked_exec_by_run: dict[int, int] = {
        row[1]: row[0]
        for row in db.execute(
            select(AutomationExecution.id, AutomationExecution.research_run_id).where(
                AutomationExecution.research_run_id.is_not(None)
            )
        ).all()
    }
    all_research_runs = list(
        db.scalars(
            select(ResearchRun).order_by(desc(ResearchRun.started_at), desc(ResearchRun.id)).limit(50)
        ).all()
    )
    historical_research_runs = {
        "total_runs": len(all_research_runs),
        "completed_runs": sum(
            1 for r in all_research_runs if r.status == ResearchRunStatus.COMPLETED.value
        ),
        "failed_runs": sum(
            1
            for r in all_research_runs
            if r.status in (ResearchRunStatus.FAILED.value, ResearchRunStatus.COMPLETED_WITH_ERRORS.value)
        ),
        "running_runs": sum(1 for r in all_research_runs if r.status == ResearchRunStatus.RUNNING.value),
        "projects_discovered_total": sum(r.projects_discovered for r in all_research_runs),
        "projects_created_total": sum(r.projects_created for r in all_research_runs),
        "projects_updated_total": sum(r.projects_updated for r in all_research_runs),
        "runs": [
            {
                "id": r.id,
                "trigger_type": r.trigger_type,
                "run_scope": r.run_scope,
                "status": r.status,
                "projects_discovered": r.projects_discovered,
                "projects_created": r.projects_created,
                "projects_updated": r.projects_updated,
                "duplicates_skipped": r.duplicates_skipped,
                "started_at": r.started_at,
                "completed_at": r.completed_at,
                "error_message": redact_secrets(r.error_message or "", cfg)[:300]
                if r.error_message
                else None,
                "is_automation_linked": r.id in linked_exec_by_run,
                "linked_automation_execution_id": linked_exec_by_run.get(r.id),
            }
            for r in all_research_runs
        ],
    }

    # Explicit 5-domain Configuration Readiness distinguishing configured/unconfigured/disabled/verified
    sent_email_deliveries_cnt = int(
        db.scalar(
            select(func.count(AutomationEmailDelivery.id)).where(
                AutomationEmailDelivery.delivery_status == EmailDeliveryStatus.SENT.value
            )
        )
        or 0
    )
    if not cfg.smtp_enabled:
        smtp_state = "disabled"
        if email_readiness["configured"]:
            smtp_detail = (
                f"SMTP_ENABLED=false. Configured {email_readiness['from_email']} -> "
                f"{email_readiness['configured_recipient_count']} TO recipient(s) via AUTOMATION_TO_EMAILS; delivery safely disabled."
            )
        else:
            smtp_detail = (
                f"SMTP_ENABLED=false; configuration incomplete: {'; '.join(email_readiness['issues'])}"
            )
    elif not email_readiness["configured"]:
        smtp_state = "unconfigured"
        smtp_detail = "; ".join(email_readiness["issues"])
    elif sent_email_deliveries_cnt > 0:
        smtp_state = "verified"
        smtp_detail = (
            f"SMTP enabled & verified ({sent_email_deliveries_cnt} delivered email record(s)) from {email_readiness['from_email']}."
        )
    else:
        smtp_state = "configured"
        smtp_detail = (
            f"SMTP enabled & configured ({email_readiness['from_email']} -> {email_readiness['configured_recipient_count']} TO via AUTOMATION_TO_EMAILS); no live delivery sent yet."
        )

    if not n8n_integration["webhook_secret_configured"]:
        n8n_state = "unconfigured"
        n8n_detail = "N8N_WEBHOOK_SECRET is unset; scheduler webhook triggers are fail-closed (503)."
    elif n8n_integration["activation_status"] == "active_and_verified":
        n8n_state = "verified"
        n8n_detail = "Webhook secret configured and live n8n workflow activation verified."
    else:
        n8n_state = "configured"
        n8n_detail = "Webhook secret configured; live n8n scheduling remains inactive/unverified."

    if budget["monthly_budget_usd"] is not None or budget["monthly_budget_inr"] is not None:
        m_budget_state = "configured"
        m_budget_detail = (
            f"Monthly limit: "
            f"{'$' + str(budget['monthly_budget_usd']) if budget['monthly_budget_usd'] is not None else 'USD unset'} / "
            f"{'₹' + str(budget['monthly_budget_inr']) if budget['monthly_budget_inr'] is not None else 'INR unset'}."
        )
    else:
        m_budget_state = "unconfigured"
        m_budget_detail = "AUTOMATION_MONTHLY_BUDGET_USD / INR are not set (no artificial default applied)."

    if budget["per_execution_budget_usd"] is not None:
        e_budget_state = "configured"
        e_budget_detail = f"Per-execution spending cap configured at ${budget['per_execution_budget_usd']} USD."
    else:
        e_budget_state = "unconfigured"
        e_budget_detail = "AUTOMATION_EXECUTION_BUDGET_USD is not set."

    if schedule.is_paused:
        sched_state = "disabled"
        sched_detail = f"Schedule paused ({_derive_pause_reason(schedule)}); rolling {schedule.interval_days}-day next_run_at preserved."
    elif not schedule.is_enabled:
        sched_state = "disabled"
        sched_detail = (
            f"Rolling {schedule.interval_days}-day UTC schedule persisted (next_run_at set), "
            "automation currently disabled (AUTOMATION_ENABLED=false)."
        )
    elif schedule.n8n_workflow_active_verified and schedule.next_scheduled_at is not None:
        sched_state = "verified"
        sched_detail = f"Rolling {schedule.interval_days}-day schedule active & verified in n8n."
    elif schedule.next_scheduled_at is not None:
        sched_state = "configured"
        sched_detail = f"Rolling {schedule.interval_days}-day UTC schedule enabled with persisted next_run_at."
    else:
        sched_state = "unconfigured"
        sched_detail = "Schedule next_run_at not initialized."

    configuration_readiness = [
        {"key": "smtp", "label": "SMTP Email Delivery", "state": smtp_state, "detail": smtp_detail},
        {"key": "n8n_webhook_secret", "label": "n8n Webhook Secret", "state": n8n_state, "detail": n8n_detail},
        {"key": "monthly_api_budget", "label": "Monthly API Budget", "state": m_budget_state, "detail": m_budget_detail},
        {"key": "per_execution_api_budget", "label": "Per-Execution API Budget", "state": e_budget_state, "detail": e_budget_detail},
        {"key": "schedule_configuration", "label": "15-Day Rolling Schedule", "state": sched_state, "detail": sched_detail},
    ]

    latest_cons = consolidated_reports_overview[0] if consolidated_reports_overview else None
    source_links_total = sum(len(p.sources or []) for p in projects)
    official_sources_total = sum(
        sum(1 for s in (p.sources or []) if is_project_specific_official_source(s))
        for p in projects
    )
    projects_with_official = sum(
        1 for p in projects if any(is_project_specific_official_source(s) for s in (p.sources or []))
    )
    projects_missing_official = len(projects) - projects_with_official
    latest_test_dlv = test_email_rows[0] if test_email_rows else None
    eff_pdf_size = (
        latest_cons.pdf_size_bytes
        if latest_cons and latest_cons.pdf_size_bytes
        else (latest_test_dlv.attachment_total_bytes if latest_test_dlv else None)
    )
    eff_report_date = (
        latest_cons.generated_at
        if latest_cons
        else (latest_test_dlv.sent_at or latest_test_dlv.created_at if latest_test_dlv else None)
    )
    eff_gen_status = (
        latest_cons.generation_status
        if latest_cons
        else ("ready_test_snapshot" if latest_test_dlv and latest_test_dlv.attachment_total_bytes else "snapshot_ready")
    )
    eff_email_status = (
        latest_exec.email_delivery_status
        if latest_exec
        else (latest_test_dlv.delivery_status if latest_test_dlv else EmailDeliveryStatus.NOT_STARTED.value)
    )
    portfolio_report_summary = {
        "report_title": (
            latest_cons.report_title
            if latest_cons
            else "Chennai Infrastructure Intelligence Report (Stored Snapshot)"
        ),
        "report_date": eff_report_date,
        "projects_covered": (
            latest_cons.projects_covered_count if latest_cons else len(projects)
        ),
        "locations_covered": len(locations),
        "report_version": (
            str((latest_cons.report_payload or {}).get("report_version") or "4.0-premium-10p")
            if latest_cons
            else "4.0-premium-10p"
        ),
        "pdf_size_bytes": eff_pdf_size,
        "generation_status": eff_gen_status,
        "email_delivery_status": eff_email_status,
        "source_links_total": source_links_total,
        "official_sources_total": official_sources_total,
        "projects_with_official_source": projects_with_official,
        "projects_missing_official_source": projects_missing_official,
        "download_path": (
            f"/automation/executions/{latest_cons.execution_id}/reports/consolidated/pdf"
            if latest_cons and latest_cons.pdf_file_path
            else None
        ),
    }

    return {
        "generated_at": datetime.now(timezone.utc),
        "phase_status": "phase_6_7_single_request_research",
        "configuration_readiness": configuration_readiness,
        "overview": overview,
        "schedule": schedule,
        "research_monitoring": {
            "totals": research_totals,
            "locations": location_coverage,
            "categories": category_coverage,
            "failed_tasks": failed_tasks,
        },
        "executions_history": execution_history_items,
        "historical_research_runs": historical_research_runs,
        "failed_executions": [
            item
            for item in execution_history_items
            if item["execution"].status
            in (
                AutomationExecutionStatus.FAILED.value,
                AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value,
                AutomationExecutionStatus.BUDGET_EXHAUSTED.value,
            )
        ],
        "reports_overview": {
            "consolidated_reports": consolidated_reports_overview,
            "individual_reports": individual_reports_overview,
            "portfolio_report_summary": portfolio_report_summary,
        },
        "email_monitoring": email_monitoring,
        "budget_monitoring": {
            "summary": budget,
            "current_execution_usage": current_execution_usage,
            "preflight_preview": preflight_preview,
            "recent_logs": recent_budget_logs,
        },
        "n8n_integration": n8n_integration,
    }
