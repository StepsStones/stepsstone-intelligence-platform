"""Phase 6.3 Automatic Individual, Consolidated & PDF Report Orchestrator."""

import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, get_settings
from app.models.automation import (
    AutomationConsolidatedReport,
    AutomationExecution,
    AutomationProjectReportLink,
    AutomationSchedule,
)
from app.models.enums import (
    AutomationExecutionStatus,
    AutomationStage,
    AutomationStepStatus,
    BudgetRequestStatus,
    BulkJobItemStatus,
    VerificationStatus,
)
from app.models.infrastructure import (
    AIAnalysis,
    InfrastructureProject,
    MonitoredLocation,
    ProjectLocationMapping,
    ProjectStatusHistory,
    ResearchRun,
)
from app.models.research_engine import BulkResearchJobItem, ProjectTender
from app.services.automation.budget_service import (
    check_budget_before_execution,
    record_budget_usage,
)
from app.services.automation.orchestration_service import get_or_init_schedule
from app.services.automation.research_runner import FULL_RESEARCH_CATEGORIES, _set_step_state
from app.services.intelligence.business_impact_service import (
    build_location_impact_analysis,
    build_portfolio_intelligence_overview,
    build_project_business_impact,
    is_generic_authority_portal,
    is_project_specific_official_source,
    is_secondary_news_source,
)
from app.services.intelligence.report_generator import (
    REPORT_DISCLAIMER,
    AdaptiveProjectReportEngine,
    GeneratedAdaptiveReport,
)
from app.services.intelligence.report_versioning import persist_versioned_report
from app.services.reports.pdf_service import (
    generate_consolidated_management_pdf,
    generate_project_report_pdf,
)
from app.services.research.openai_client import OpenAIResponsesClient

logger = logging.getLogger(__name__)

BACKEND_ROOT = Path(__file__).resolve().parents[3]


def resolve_reports_storage_root(settings: Optional[Settings] = None) -> Path:
    """Resolve and create local storage root for Phase 6.3 generated PDFs."""
    cfg = settings or get_settings()
    raw = Path(cfg.reports_storage_dir or "generated_reports")
    root = raw if raw.is_absolute() else (BACKEND_ROOT / raw)
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def _safe_resolve_pdf_path(raw_path: Optional[str], settings: Optional[Settings] = None) -> Path:
    """Validate stored PDF path stays strictly inside configured storage root."""
    if not raw_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="PDF file path not recorded.")
    root = resolve_reports_storage_root(settings)
    target = Path(raw_path).resolve()
    if not target.is_relative_to(root):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Stored PDF path is outside configured reports storage boundary.",
        )
    if not target.exists() or not target.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Generated PDF artifact was not found on disk.",
        )
    return target


def _compute_digest_from_fields(
    *,
    executive_summary: str,
    verified_facts: list[Any],
    ai_assessments: list[Any],
    missing_gaps: list[Any],
    sections: list[Any],
    verification_score: Any,
    recommended_status: Any,
) -> str:
    payload = {
        "executive_summary": executive_summary,
        "verified_facts": verified_facts,
        "ai_assessments": ai_assessments,
        "missing_information_gaps": missing_gaps,
        "sections": sections,
        "verification_score": verification_score,
        "recommended_verification_status": recommended_status,
    }
    encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _digest_generated_report(report: GeneratedAdaptiveReport) -> str:
    pvs = (report.report_metadata or {}).get("project_verification_summary") or {}
    return _compute_digest_from_fields(
        executive_summary=report.executive_summary,
        verified_facts=list(report.verified_facts or []),
        ai_assessments=list(report.ai_assessments or []),
        missing_gaps=list(report.missing_information_gaps or []),
        sections=list(report.sections or []),
        verification_score=pvs.get("verification_score"),
        recommended_status=pvs.get("recommended_verification_status"),
    )


def _digest_persisted_analysis(analysis: AIAnalysis) -> Optional[str]:
    if not analysis.sections_json or not analysis.report_metadata:
        return None
    pvs = (analysis.report_metadata or {}).get("project_verification_summary") or {}
    return _compute_digest_from_fields(
        executive_summary=analysis.executive_summary,
        verified_facts=list(analysis.verified_facts or []),
        ai_assessments=list(analysis.ai_assessments or []),
        missing_gaps=list(analysis.missing_information_gaps or []),
        sections=list(analysis.sections_json or []),
        verification_score=pvs.get("verification_score"),
        recommended_status=pvs.get("recommended_verification_status"),
    )


def identify_execution_target_projects(
    db: Session,
    execution: AutomationExecution,
) -> tuple[list[int], set[int], set[int], list[ProjectStatusHistory]]:
    """Collect newly discovered & materially updated project IDs from an automation execution."""
    new_ids: set[int] = set()
    updated_ids: set[int] = set()
    status_history_rows: list[ProjectStatusHistory] = []

    if execution.research_run_id is not None:
        status_history_rows = list(
            db.scalars(
                select(ProjectStatusHistory)
                .where(ProjectStatusHistory.research_run_id == execution.research_run_id)
                .order_by(ProjectStatusHistory.changed_at.asc(), ProjectStatusHistory.id.asc())
            ).all()
        )
        for sh in status_history_rows:
            if sh.previous_status is None:
                new_ids.add(sh.project_id)
            else:
                updated_ids.add(sh.project_id)

        run_touched = list(
            db.scalars(
                select(InfrastructureProject.id).where(
                    InfrastructureProject.latest_research_run_id == execution.research_run_id
                )
            ).all()
        )
        for pid in run_touched:
            if pid not in new_ids:
                updated_ids.add(pid)

    if execution.bulk_job_id is not None:
        bulk_pids = list(
            db.scalars(
                select(BulkResearchJobItem.project_id).where(
                    BulkResearchJobItem.bulk_job_id == execution.bulk_job_id,
                    BulkResearchJobItem.status == BulkJobItemStatus.COMPLETED.value,
                )
            ).all()
        )
        for pid in bulk_pids:
            if pid not in new_ids:
                updated_ids.add(pid)

    # Preserve deterministic order: newly discovered first, then updated
    ordered_ids = sorted(new_ids) + sorted(pid for pid in updated_ids if pid not in new_ids)
    return ordered_ids, new_ids, updated_ids, status_history_rows


class AutomationReportOrchestrator:
    """Generates individual & consolidated reports + PDFs idempotently after Phase 6.2."""

    def __init__(
        self,
        *,
        settings: Optional[Settings] = None,
        openai_client_factory: Optional[Callable[[], OpenAIResponsesClient]] = None,
    ):
        self.settings = settings or get_settings()
        self.openai_client_factory = openai_client_factory

    def _get_engine(self, *, use_ai: bool) -> AdaptiveProjectReportEngine:
        client = (
            self.openai_client_factory()
            if (use_ai and self.openai_client_factory is not None)
            else None
        )
        return AdaptiveProjectReportEngine(client=client, settings=self.settings)

    def _export_individual_pdf(
        self,
        db: Session,
        *,
        storage_root: Path,
        execution_id: int,
        project: InfrastructureProject,
        analysis: AIAnalysis,
    ) -> tuple[str, int]:
        exec_dir = storage_root / f"execution_{execution_id}"
        exec_dir.mkdir(parents=True, exist_ok=True)
        pdf_bytes = generate_project_report_pdf(
            project=project,
            report=analysis,
            sources=list(project.sources),
            claims=list(project.evidence_claims),
            media_items=list(project.media_items),
            location_mappings=list(project.location_mappings),
        )
        pdf_path = exec_dir / f"project_{project.id}_v{analysis.version_number}.pdf"
        pdf_path.write_bytes(pdf_bytes)
        return str(pdf_path), len(pdf_bytes)

    def _build_consolidated_payload(
        self,
        db: Session,
        *,
        execution: AutomationExecution,
        target_projects: list[InfrastructureProject],
        new_ids: set[int],
        updated_ids: set[int],
        status_history_rows: list[ProjectStatusHistory],
        report_links: list[AutomationProjectReportLink],
    ) -> tuple[str, str, dict[str, Any], dict[str, int]]:
        """Assemble management-grade consolidated Chennai Infrastructure Intelligence payload."""
        single_telemetry = (execution.execution_summary or {}).get("single_request_telemetry") or {}
        coverage_report = (execution.execution_summary or {}).get("coverage_report") or {}
        eff_cost_inr = execution.actual_cost_inr or execution.estimated_cost_inr
        exec_cap_inr = execution.budget_cap_inr
        rem_exec_inr = (
            max(0, float(exec_cap_inr) - float(eff_cost_inr))
            if exec_cap_inr is not None and eff_cost_inr is not None
            else (float(exec_cap_inr) if exec_cap_inr is not None else None)
        )
        budget_usage_section = {
            "trigger_category": execution.trigger_category,
            "budget_scope": execution.budget_scope,
            "astra_requests_used": execution.astra_requests_used,
            "web_search_tool_calls": execution.web_search_tool_calls,
            "input_tokens": execution.input_tokens,
            "output_tokens": execution.output_tokens,
            "reasoning_tokens": execution.reasoning_tokens,
            "total_tokens": execution.total_tokens,
            "estimated_cost_inr": str(execution.estimated_cost_inr) if execution.estimated_cost_inr is not None else None,
            "actual_reported_cost_inr": str(execution.actual_cost_inr) if execution.actual_cost_inr is not None else None,
            "cost_is_estimated": bool(execution.cost_is_estimated),
            "budget_cap_inr": str(exec_cap_inr) if exec_cap_inr is not None else None,
            "remaining_execution_budget_inr": f"{rem_exec_inr:.2f}" if rem_exec_inr is not None else None,
            "coverage_completeness": single_telemetry.get("coverage_completeness", "partial"),
            "research_date_window": single_telemetry.get("research_date_window"),
        }
        sched_dt = execution.scheduled_for or execution.started_at or datetime.now(timezone.utc)
        period_label = f"{sched_dt.strftime('%Y-%m-%d')} (15-Day Cycle #{execution.id})"
        exec_summary = (
            f"Execution {execution.execution_uid} ({execution.trigger_category}, Astra requests: {execution.astra_requests_used}) "
            f"evaluated StepsStone's monitored Chennai corridors across 12 locations ({len(new_ids)} newly discovered, "
            f"{len(updated_ids)} materially updated, "
            f"{sum(1 for sh in status_history_rows if sh.previous_status and sh.previous_status != sh.new_status)} status transitions). "
            f"Generated {sum(1 for lnk in report_links if lnk.report_status == 'generated')} new individual report version(s), "
            f"skipped {sum(1 for lnk in report_links if lnk.report_status == 'skipped_unchanged')} unchanged project(s), and "
            f"flagged {sum(1 for lnk in report_links if lnk.report_status == 'failed')} failed report(s). "
            f"{REPORT_DISCLAIMER}"
        )
        return _assemble_management_report_payload(
            db,
            execution=execution,
            target_projects=target_projects,
            new_ids=new_ids,
            updated_ids=updated_ids,
            status_history_rows=status_history_rows,
            report_title=f"StepsStone Consolidated Chennai Infrastructure Intelligence Report — {period_label}",
            period_label=period_label,
            executive_summary=exec_summary,
            budget_and_api_usage=budget_usage_section,
            extra_limitations=list(coverage_report.get("research_limitations") or []),
            report_mode="automation_cycle",
        )

    def generate_reports_for_execution(
        self,
        db: Session,
        *,
        execution_id: int,
        use_ai: bool = False,
        retry_failed_only: bool = False,
        fail_project_ids: Optional[set[int]] = None,
        auto_send_email: bool = True,
        email_transport: Any = None,
    ) -> AutomationExecution:
        """Generate idempotent individual & consolidated reports + PDFs for a research execution."""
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

        if execution.status == AutomationExecutionStatus.CANCELLED.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Execution #{execution_id} is cancelled; cannot generate reports.",
            )

        schedule: AutomationSchedule = get_or_init_schedule(
            db, workflow_key=execution.workflow_key, settings=self.settings
        )
        storage_root = resolve_reports_storage_root(self.settings)

        target_ids, new_ids, updated_ids, status_history_rows = identify_execution_target_projects(
            db, execution
        )

        execution.current_stage = AutomationStage.REPORT_GENERATION.value
        _set_step_state(
            db,
            execution,
            AutomationStage.REPORT_GENERATION.value,
            AutomationStepStatus.RUNNING.value,
        )
        db.commit()

        engine = self._get_engine(use_ai=use_ai)
        existing_links: dict[int, AutomationProjectReportLink] = {
            link.project_id: link for link in execution.project_report_links
        }

        generated_cnt = 0
        skipped_cnt = 0
        failed_cnt = 0
        failures: list[str] = []
        budget_stopped_reason: Optional[str] = None

        for pid in target_ids:
            db.refresh(execution)
            if execution.status == AutomationExecutionStatus.CANCELLED.value:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Execution #{execution_id} cancelled mid-report generation.",
                )

            existing_link = existing_links.get(pid)
            if retry_failed_only and existing_link and existing_link.report_status != "failed":
                if existing_link.report_status == "generated":
                    generated_cnt += 1
                elif existing_link.report_status == "skipped_unchanged":
                    skipped_cnt += 1
                continue

            # Strict idempotency: if already processed for this execution and PDF exists on disk, reuse it
            if (
                existing_link is not None
                and existing_link.report_status in ("generated", "skipped_unchanged")
                and existing_link.pdf_file_path
                and Path(existing_link.pdf_file_path).exists()
            ):
                if existing_link.report_status == "generated":
                    generated_cnt += 1
                else:
                    skipped_cnt += 1
                continue

            if use_ai:
                allowed, stop_reason, _ = check_budget_before_execution(
                    db, schedule=schedule, settings=self.settings
                )
                if not allowed:
                    budget_stopped_reason = stop_reason or "Monthly/execution budget exhausted."
                    record_budget_usage(
                        db,
                        operation_type="report_ai",
                        request_status=BudgetRequestStatus.BLOCKED_BUDGET,
                        execution_id=execution.id,
                        research_run_id=execution.research_run_id,
                        model_name=self.settings.openai_model,
                        notes=budget_stopped_reason,
                    )
                    failures.append(f"Project #{pid}: {budget_stopped_reason}")
                    failed_cnt += 1
                    break

            link = existing_link
            if link is None:
                link = AutomationProjectReportLink(
                    execution_id=execution.id,
                    project_id=pid,
                    report_status="pending",
                )
                db.add(link)
                db.flush()
                existing_links[pid] = link

            try:
                if fail_project_ids and pid in fail_project_ids:
                    raise RuntimeError(f"Simulated report generation failure for project #{pid}.")

                proj = db.scalar(
                    select(InfrastructureProject)
                    .where(InfrastructureProject.id == pid)
                    .options(
                        selectinload(InfrastructureProject.sources),
                        selectinload(InfrastructureProject.location_mappings).selectinload(
                            ProjectLocationMapping.location
                        ),
                        selectinload(InfrastructureProject.evidence_claims),
                        selectinload(InfrastructureProject.media_items),
                        selectinload(InfrastructureProject.ai_analyses),
                        selectinload(InfrastructureProject.tenders).selectinload(ProjectTender.history),
                    )
                )
                if not proj:
                    raise ValueError(f"Project #{pid} not found.")

                generated = engine.generate_report(db, project_id=pid, use_ai=use_ai)
                if use_ai and (generated.total_tokens is not None or generated.estimated_cost_usd is not None):
                    record_budget_usage(
                        db,
                        operation_type="report_ai",
                        request_status=BudgetRequestStatus.SUCCEEDED,
                        execution_id=execution.id,
                        research_run_id=execution.research_run_id,
                        model_name=generated.model_used or self.settings.openai_model,
                        input_tokens=generated.input_tokens,
                        output_tokens=generated.output_tokens,
                        total_tokens=generated.total_tokens,
                        actual_cost_usd=generated.estimated_cost_usd,
                        usd_to_inr_rate=schedule.usd_to_inr_rate,
                        notes=f"Individual report for project #{pid}",
                    )

                digest = _digest_generated_report(generated)
                latest_existing = db.scalar(
                    select(AIAnalysis)
                    .where(AIAnalysis.project_id == pid)
                    .order_by(AIAnalysis.version_number.desc(), AIAnalysis.id.desc())
                    .limit(1)
                )
                existing_digest = (
                    _digest_persisted_analysis(latest_existing) if latest_existing else None
                )

                if latest_existing is not None and existing_digest == digest:
                    # Do NOT create duplicate version when underlying report content is unchanged
                    analysis_row = latest_existing
                    link.report_status = "skipped_unchanged"
                    skipped_cnt += 1
                else:
                    analysis_row = persist_versioned_report(
                        db,
                        project_id=pid,
                        report=generated,
                        research_run_id=execution.research_run_id,
                    )
                    link.report_status = "generated"
                    generated_cnt += 1

                pdf_path, pdf_size = self._export_individual_pdf(
                    db,
                    storage_root=storage_root,
                    execution_id=execution.id,
                    project=proj,
                    analysis=analysis_row,
                )
                link.ai_analysis_id = analysis_row.id
                link.version_number = analysis_row.version_number
                link.content_digest = digest
                link.pdf_file_path = pdf_path
                link.pdf_size_bytes = pdf_size
                link.error_message = None
                db.commit()
            except Exception as exc:
                db.rollback()
                # Re-fetch link after rollback cleanly
                link = db.scalar(
                    select(AutomationProjectReportLink).where(
                        AutomationProjectReportLink.execution_id == execution.id,
                        AutomationProjectReportLink.project_id == pid,
                    )
                )
                if link is None:
                    link = AutomationProjectReportLink(
                        execution_id=execution.id,
                        project_id=pid,
                    )
                    db.add(link)
                link.report_status = "failed"
                link.error_message = f"{type(exc).__name__}: {str(exc)[:400]}"
                db.commit()
                failed_cnt += 1
                failures.append(f"Project #{pid}: {link.error_message}")

        # Reload links & execution cleanly
        execution = db.scalar(
            select(AutomationExecution)
            .where(AutomationExecution.id == execution_id)
            .options(
                selectinload(AutomationExecution.steps),
                selectinload(AutomationExecution.project_report_links),
                selectinload(AutomationExecution.consolidated_report),
            )
        )
        assert execution is not None

        ind_step_status = (
            AutomationStepStatus.FAILED.value
            if failed_cnt > 0 and generated_cnt == 0 and skipped_cnt == 0
            else AutomationStepStatus.COMPLETED.value
        )
        _set_step_state(
            db,
            execution,
            AutomationStage.REPORT_GENERATION.value,
            ind_step_status,
            attempt_delta=1,
            details={
                "target_projects": len(target_ids),
                "generated_count": generated_cnt,
                "skipped_unchanged_count": skipped_cnt,
                "failed_count": failed_cnt,
                "errors": failures,
            },
            error_message="; ".join(failures)[:1200] if failures else None,
        )

        # ---------------- STAGE 6: CONSOLIDATED MANAGEMENT REPORT & PDF ----------------
        execution.current_stage = AutomationStage.CONSOLIDATED_REPORT.value
        _set_step_state(
            db,
            execution,
            AutomationStage.CONSOLIDATED_REPORT.value,
            AutomationStepStatus.RUNNING.value,
        )
        db.commit()

        cons_record = execution.consolidated_report
        need_consolidated = (
            cons_record is None
            or cons_record.generation_status != "completed"
            or not cons_record.pdf_file_path
            or not Path(cons_record.pdf_file_path).exists()
        )
        if not retry_failed_only or need_consolidated or failed_cnt == 0:
            try:
                target_projects = (
                    list(
                        db.scalars(
                            select(InfrastructureProject)
                            .where(InfrastructureProject.id.in_(target_ids))
                            .options(
                                selectinload(InfrastructureProject.sources),
                                selectinload(InfrastructureProject.location_mappings).selectinload(
                                    ProjectLocationMapping.location
                                ),
                                selectinload(InfrastructureProject.evidence_claims),
                                selectinload(InfrastructureProject.tenders),
                                selectinload(InfrastructureProject.status_history),
                                selectinload(InfrastructureProject.ai_analyses),
                            )
                            .order_by(InfrastructureProject.id.asc())
                        ).all()
                    )
                    if target_ids
                    else []
                )
                title, period_label, payload, counts = self._build_consolidated_payload(
                    db,
                    execution=execution,
                    target_projects=target_projects,
                    new_ids=new_ids,
                    updated_ids=updated_ids,
                    status_history_rows=status_history_rows,
                    report_links=list(execution.project_report_links),
                )
                pdf_projects = payload.pop("_pdf_projects_orm", None) or target_projects
                cons_pdf_bytes = generate_consolidated_management_pdf(
                    projects=pdf_projects,
                    management_summary=payload,
                )
                exec_dir = storage_root / f"execution_{execution.id}"
                exec_dir.mkdir(parents=True, exist_ok=True)
                cons_pdf_path = exec_dir / f"consolidated_execution_{execution.id}.pdf"
                cons_pdf_path.write_bytes(cons_pdf_bytes)

                if cons_record is None:
                    cons_record = AutomationConsolidatedReport(
                        execution_id=execution.id,
                        research_run_id=execution.research_run_id,
                        report_title=title,
                        research_period_label=period_label,
                        executive_summary=payload["executive_summary"],
                        report_payload=payload,
                        projects_covered_count=counts["projects_covered_count"],
                        new_projects_count=counts["new_projects_count"],
                        updated_projects_count=counts["updated_projects_count"],
                        status_changes_count=counts["status_changes_count"],
                        conflicts_count=counts["conflicts_count"],
                        pdf_file_path=str(cons_pdf_path),
                        pdf_size_bytes=len(cons_pdf_bytes),
                        generation_status="completed",
                        generated_at=datetime.now(timezone.utc),
                    )
                    db.add(cons_record)
                else:
                    cons_record.report_title = title
                    cons_record.research_period_label = period_label
                    cons_record.executive_summary = payload["executive_summary"]
                    cons_record.report_payload = payload
                    cons_record.projects_covered_count = counts["projects_covered_count"]
                    cons_record.new_projects_count = counts["new_projects_count"]
                    cons_record.updated_projects_count = counts["updated_projects_count"]
                    cons_record.status_changes_count = counts["status_changes_count"]
                    cons_record.conflicts_count = counts["conflicts_count"]
                    cons_record.pdf_file_path = str(cons_pdf_path)
                    cons_record.pdf_size_bytes = len(cons_pdf_bytes)
                    cons_record.generation_status = "completed"
                    cons_record.error_message = None
                    cons_record.generated_at = datetime.now(timezone.utc)

                execution.consolidated_report_pdf_path = str(cons_pdf_path)
                _set_step_state(
                    db,
                    execution,
                    AutomationStage.CONSOLIDATED_REPORT.value,
                    AutomationStepStatus.COMPLETED.value,
                    attempt_delta=1,
                    details={
                        "pdf_file_path": str(cons_pdf_path),
                        "pdf_size_bytes": len(cons_pdf_bytes),
                        "projects_covered": counts["projects_covered_count"],
                    },
                )
            except Exception as exc:
                err_msg = f"{type(exc).__name__}: {str(exc)[:400]}"
                if cons_record is None:
                    cons_record = AutomationConsolidatedReport(
                        execution_id=execution.id,
                        research_run_id=execution.research_run_id,
                        report_title=f"Consolidated Report (Execution #{execution.id})",
                        executive_summary="Consolidated report generation failed.",
                        report_payload={},
                        generation_status="failed",
                        error_message=err_msg,
                    )
                    db.add(cons_record)
                else:
                    cons_record.generation_status = "failed"
                    cons_record.error_message = err_msg
                _set_step_state(
                    db,
                    execution,
                    AutomationStage.CONSOLIDATED_REPORT.value,
                    AutomationStepStatus.FAILED.value,
                    attempt_delta=1,
                    error_message=err_msg,
                )
                failures.append(f"Consolidated report: {err_msg}")

        execution.reports_generated = generated_cnt
        execution.execution_summary = {
            **(execution.execution_summary or {}),
            "phase": "6.3_reports_generated",
            "reports_generated": generated_cnt,
            "reports_skipped_unchanged": skipped_cnt,
            "reports_failed": failed_cnt,
            "consolidated_report_status": cons_record.generation_status if cons_record else "failed",
            "consolidated_report_pdf_path": execution.consolidated_report_pdf_path,
        }
        if budget_stopped_reason:
            execution.budget_exhausted = True
            execution.budget_stop_reason = budget_stopped_reason
            execution.status = AutomationExecutionStatus.BUDGET_EXHAUSTED.value
        elif failed_cnt > 0 or (cons_record and cons_record.generation_status == "failed"):
            execution.status = AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value
            execution.error_message = "; ".join(failures)[:1500]
        elif execution.status in (
            AutomationExecutionStatus.QUEUED.value,
            AutomationExecutionStatus.RUNNING.value,
        ) or (
            retry_failed_only
            and execution.status == AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value
            and execution.error_category not in ("partial_research_failure", "research_failure")
        ):
            execution.status = AutomationExecutionStatus.COMPLETED.value
            execution.error_message = None

        db.commit()

        cons_ok = cons_record is not None and cons_record.generation_status == "completed"
        if auto_send_email and not budget_stopped_reason and cons_ok:
            from app.services.automation.email_service import AutomationEmailDeliveryService

            return AutomationEmailDeliveryService(
                settings=self.settings,
                transport=email_transport,
            ).deliver_for_execution(
                db,
                execution_id=execution.id,
                retry_failed_only=retry_failed_only,
                require_enabled=False,
            )

        _set_step_state(
            db,
            execution,
            AutomationStage.EMAIL_DELIVERY.value,
            AutomationStepStatus.SKIPPED.value,
            details={
                "reason": (
                    "Skipped due to consolidated report failure or budget stop."
                    if (budget_stopped_reason or not cons_ok)
                    else "Automatic email delivery disabled for this call."
                )
            },
        )
        db.commit()

        return db.scalar(
            select(AutomationExecution)
            .where(AutomationExecution.id == execution.id)
            .options(
                selectinload(AutomationExecution.steps),
                selectinload(AutomationExecution.project_report_links),
                selectinload(AutomationExecution.consolidated_report),
                selectinload(AutomationExecution.email_deliveries),
            )
        ) or execution


def get_project_report_pdf_path(
    db: Session,
    *,
    execution_id: int,
    project_id: int,
    settings: Optional[Settings] = None,
) -> tuple[Path, str]:
    link = db.scalar(
        select(AutomationProjectReportLink).where(
            AutomationProjectReportLink.execution_id == execution_id,
            AutomationProjectReportLink.project_id == project_id,
        )
    )
    if not link:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No report link for project #{project_id} in execution #{execution_id}.",
        )
    path = _safe_resolve_pdf_path(link.pdf_file_path, settings=settings)
    filename = f"stepsstone_exec_{execution_id}_project_{project_id}_v{link.version_number or 1}.pdf"
    return path, filename


_is_secondary_news_source = is_secondary_news_source
_is_generic_authority_portal = is_generic_authority_portal


def _assemble_management_report_payload(
    db: Session,
    *,
    execution: Optional[AutomationExecution],
    target_projects: list[InfrastructureProject],
    new_ids: set[int],
    updated_ids: set[int],
    status_history_rows: list[ProjectStatusHistory],
    report_title: str,
    period_label: str,
    executive_summary: str,
    budget_and_api_usage: Optional[dict[str, Any]] = None,
    extra_limitations: Optional[list[str]] = None,
    report_mode: str = "existing_data_snapshot",
) -> tuple[str, str, dict[str, Any], dict[str, int]]:
    """Shared deterministic Phase 6.9 payload builder for all 12 locations & detailed projects."""
    now = datetime.now(timezone.utc)
    locations = list(
        db.scalars(
            select(MonitoredLocation)
            .where(MonitoredLocation.is_active.is_(True))
            .order_by(MonitoredLocation.priority.asc(), MonitoredLocation.name.asc())
        ).all()
    )
    all_projects = list(
        db.scalars(
            select(InfrastructureProject)
            .options(
                selectinload(InfrastructureProject.sources),
                selectinload(InfrastructureProject.location_mappings).selectinload(
                    ProjectLocationMapping.location
                ),
                selectinload(InfrastructureProject.evidence_claims),
                selectinload(InfrastructureProject.tenders),
                selectinload(InfrastructureProject.status_history),
                selectinload(InfrastructureProject.ai_analyses),
            )
            .order_by(InfrastructureProject.id.asc())
        ).all()
    )
    proj_by_id = {p.id: p for p in all_projects}

    snapshot_dates = [
        dt
        for p in all_projects
        for dt in (p.last_researched_at, p.updated_at, p.created_at)
        if dt is not None
    ]
    latest_snapshot_dt = max(snapshot_dates) if snapshot_dates else now
    snapshot_date_str = latest_snapshot_dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    report_date_str = now.strftime("%Y-%m-%d")

    audit_pool = target_projects if (execution is not None and target_projects) else all_projects
    verified_cnt = sum(1 for p in audit_pool if p.verification_status == VerificationStatus.VERIFIED.value)
    partial_cnt = sum(1 for p in audit_pool if p.verification_status == VerificationStatus.PARTIALLY_VERIFIED.value)
    unver_cnt = sum(1 for p in audit_pool if p.verification_status == VerificationStatus.UNVERIFIED.value)

    # 1. Location-wise intelligence across all 12 monitored locations (Phase 6.11 shared engine)
    project_impacts_by_id: dict[int, dict[str, Any]] = {
        p.id: build_project_business_impact(p) for p in all_projects
    }
    monitored_locations_12: list[dict[str, Any]] = []
    corridor_developments: list[str] = []
    real_estate_implications: list[dict[str, Any]] = []
    for loc in locations:
        loc_profile = build_location_impact_analysis(loc, all_projects, project_impacts_by_id)
        loc_profile["cycle_updates_count"] = sum(
            1 for it in loc_profile["projects"] if it["project_id"] in new_ids or it["project_id"] in updated_ids
        )
        monitored_locations_12.append(loc_profile)
        if loc_profile["direct_scope_count"] > 0:
            corridor_developments.append(
                f"{loc.name} ({loc.corridor or 'Chennai Corridor'}): {loc_profile['summary']}"
            )
            real_estate_implications.append(
                {
                    "corridor": loc.name,
                    "implication": loc_profile["location_impact_narrative"],
                    "confidence": "Medium" if loc_profile["direct_scope_count"] >= 2 else "Low",
                }
            )

    # 2. Category findings
    target_id_set = {p.id for p in target_projects}
    cat_findings: list[dict[str, Any]] = []
    for cat_name in FULL_RESEARCH_CATEGORIES:
        cat_projs = [p for p in all_projects if p.category == cat_name]
        cat_cycle = [p for p in cat_projs if p.id in target_id_set]
        if cat_projs or cat_cycle:
            ver_cnt = sum(1 for p in cat_projs if p.verification_status == VerificationStatus.VERIFIED.value)
            sample_names = "; ".join(f"{p.project_name} ({p.status})" for p in (cat_cycle or cat_projs)[:3])
            cat_findings.append(
                {
                    "category": cat_name,
                    "total_projects": len(cat_projs),
                    "verified_projects": ver_cnt,
                    "cycle_updates": len(cat_cycle),
                    "highlights": f"{len(cat_projs)} tracked ({ver_cnt} verified) — e.g. {sample_names}",
                }
            )

    # 3. Detailed per-project intelligence (Sections A-F for EVERY project)
    detailed_projects: list[dict[str, Any]] = []
    evidence_register_map: dict[str, dict[str, Any]] = {}
    missing_official_projects: list[dict[str, Any]] = []
    incomplete_records: list[dict[str, Any]] = []
    conflicts_list: list[dict[str, Any]] = []
    official_src_cnt = 0
    secondary_src_cnt = 0

    for p in audit_pool:
        cycle_tag = (
            "Newly Discovered"
            if p.id in new_ids
            else ("Materially Updated" if p.id in updated_ids else "Tracked Portfolio")
        )
        # Sources prioritized: Official project-specific -> Official general portal -> Secondary
        ordered_sources = sorted(
            list(p.sources),
            key=lambda s: (
                0
                if is_project_specific_official_source(s)
                else (
                    1
                    if (s.is_official and not _is_secondary_news_source(s.source_url, s.source_domain, s.source_type))
                    else 2
                ),
                s.id,
            ),
        )
        proj_sources_payload: list[dict[str, Any]] = []
        specific_official_sources: list[dict[str, Any]] = []
        generic_portal_sources: list[dict[str, Any]] = []
        secondary_sources_list: list[dict[str, Any]] = []
        has_specific_official = False
        first_official_url: Optional[str] = None
        first_official_title: Optional[str] = None
        for src in ordered_sources:
            is_news = _is_secondary_news_source(src.source_url, src.source_domain, src.source_type)
            is_spec_off = is_project_specific_official_source(src)
            is_gen = _is_generic_authority_portal(src.source_url, src.source_title)
            eff_is_official = bool(src.is_official and not is_news)
            if eff_is_official:
                official_src_cnt += 1
                if is_spec_off:
                    has_specific_official = True
                    if first_official_url is None:
                        first_official_url = src.source_url
                        first_official_title = (src.source_title or "").strip()
            else:
                secondary_src_cnt += 1

            cls_label = (
                "Official"
                if is_spec_off
                else (
                    "Official (General Portal)"
                    if (eff_is_official and is_gen)
                    else ("Official (Unverified Title)" if eff_is_official else "Secondary News")
                )
            )
            src_dict = {
                "id": src.id,
                "organization": src.source_organization or src.source_domain or "Unknown Organization",
                "title": (src.source_title or src.source_domain or "Source Link").strip(),
                "classification": cls_label,
                "is_official": eff_is_official,
                "is_project_specific_official": is_spec_off,
                "is_generic_portal": is_gen,
                "verification_status": src.verification_status or VerificationStatus.UNVERIFIED.value,
                "published_date": src.published_date.isoformat() if src.published_date else None,
                "url": src.source_url,
                "is_syndicated_copy": bool(src.is_syndicated_copy),
            }
            proj_sources_payload.append(src_dict)
            if is_spec_off:
                specific_official_sources.append(src_dict)
            elif eff_is_official:
                generic_portal_sources.append(src_dict)
            else:
                secondary_sources_list.append(src_dict)

            norm_u = (src.source_url or "").strip()
            if norm_u:
                reg = evidence_register_map.get(norm_u)
                if reg is None:
                    evidence_register_map[norm_u] = {
                        "domain": src.source_domain,
                        "organization": src.source_organization or src.source_domain or "Unknown",
                        "source_tier": "official" if eff_is_official else "secondary",
                        "classification": cls_label,
                        "is_project_specific_official": is_spec_off,
                        "verification_status": src.verification_status or VerificationStatus.UNVERIFIED.value,
                        "is_syndicated_copy": bool(src.is_syndicated_copy),
                        "title": (src.source_title or src.source_domain or "Source").strip(),
                        "url": norm_u,
                        "project_ids": [p.id],
                    }
                elif p.id not in reg["project_ids"]:
                    reg["project_ids"].append(p.id)

        if not has_specific_official:
            missing_official_projects.append(
                {
                    "project_id": p.id,
                    "project_name": p.project_name,
                    "verification_status": p.verification_status,
                    "reason": (
                        "Generic authority homepage only (not project-specific)"
                        if generic_portal_sources
                        else (
                            "Secondary news source(s) only"
                            if secondary_sources_list
                            else "No source URL stored"
                        )
                    ),
                    "note": "Official project-specific source not available.",
                }
            )

        # Location relevance details (Section E)
        direct_locs: list[str] = []
        corridor_locs: list[str] = []
        nearby_locs: list[str] = []
        loc_map_details: list[dict[str, Any]] = []
        for m in p.location_mappings:
            loc_name = m.location.name if m.location else f"Location #{m.location_id}"
            cls = m.impact_classification or (
                "Direct Scope" if (m.relevance_type or "").lower() == "direct" else "Corridor Association"
            )
            low_cls = cls.lower()
            if "direct" in low_cls and "indirect" not in low_cls:
                direct_locs.append(loc_name)
            elif "nearby" in low_cls:
                nearby_locs.append(loc_name)
            else:
                corridor_locs.append(loc_name)
            loc_map_details.append(
                {
                    "location_name": loc_name,
                    "classification": cls,
                    "distance_note": m.distance_note,
                    "impact_summary": m.impact_summary,
                }
            )

        # Status history & progress (Section C)
        transitions = [
            f"{sh.previous_status or 'initial'} -> {sh.new_status}"
            + (f" ({sh.changed_at.strftime('%Y-%m-%d')})" if sh.changed_at else "")
            + (f": {sh.change_summary}" if sh.change_summary else "")
            for sh in (p.status_history or [])
            if sh.previous_status is not None and sh.previous_status != sh.new_status
        ]
        last_update_dt = p.last_deep_research_at or p.last_researched_at or p.updated_at

        # Financials (Section D)
        tender_vals = [
            f"{t.award_value or t.tender_value} ({t.tender_status})"
            for t in (p.tenders or [])
            if t.award_value or t.tender_value
        ]
        approved_claim = next(
            (
                c.extracted_value or c.claim_text
                for c in (p.evidence_claims or [])
                if "approved" in (c.claim_category or "").lower() and c.verification_status == VerificationStatus.VERIFIED.value
            ),
            None,
        )
        latest_ai = next((a for a in (p.ai_analyses or []) if a.is_latest), None) or (
            p.ai_analyses[0] if p.ai_analyses else None
        )

        # Incomplete & conflicting audit flags
        missing_fields = [
            lbl
            for lbl, val in (
                ("Estimated Cost", p.estimated_cost),
                ("Expected Completion", p.expected_completion_date),
                ("Announcement Date", p.announcement_date),
                ("Responsible Authority", p.announcing_authority),
            )
            if not val
        ]
        if missing_fields or not has_specific_official:
            incomplete_records.append(
                {
                    "project_id": p.id,
                    "project_name": p.project_name,
                    "missing_fields": missing_fields + ([] if has_specific_official else ["Official Project-Specific Source"]),
                }
            )
        for cl in p.evidence_claims:
            if cl.is_conflicting:
                conflicts_list.append(
                    {
                        "project_id": p.id,
                        "project_name": p.project_name,
                        "summary": f"{cl.claim_category}: {cl.claim_text} ({cl.conflict_explanation or 'conflict preserved'}).",
                    }
                )
        if missing_fields:
            conflicts_list.append(
                {
                    "project_id": p.id,
                    "project_name": p.project_name,
                    "summary": f"Missing verified metadata: {', '.join(missing_fields)}.",
                }
            )

        previous_status = next(
            (
                sh.previous_status
                for sh in (p.status_history or [])
                if sh.previous_status is not None and sh.previous_status != sh.new_status
            ),
            None,
        )
        confidence_label = (
            f"{latest_ai.confidence_level} ({int(round(latest_ai.confidence_score * 100))}%)"
            if (latest_ai and getattr(latest_ai, "confidence_score", None) is not None)
            else (latest_ai.confidence_level if latest_ai else "Unassessed")
        )
        priority_tuple = (
            0 if p.id in new_ids else 1,
            0 if transitions else 1,
            0 if (has_specific_official and p.verification_status == VerificationStatus.VERIFIED.value) else 1,
            -len(direct_locs),
            0 if p.id in updated_ids else 1,
            0 if not (missing_fields or p.has_conflicting_claims) else 1,
            p.id,
        )

        imp_entry = project_impacts_by_id.get(p.id) or build_project_business_impact(p, latest_ai=latest_ai)
        detailed_projects.append(
            {
                "id": p.id,
                "project_name": p.project_name,
                "category": p.category,
                "cycle_tag": cycle_tag,
                "primary_location": p.primary_location or "Not specified",
                "district": p.district or "Not specified",
                "related_corridors": direct_locs + corridor_locs + nearby_locs,
                "announcing_authority": p.announcing_authority or "Not specified in stored records",
                "description": p.description or (latest_ai.infrastructure_details if latest_ai else None) or "No detailed technical description stored.",
                "status": p.status,
                "previous_status": previous_status,
                "verification_status": p.verification_status,
                "confidence_label": confidence_label,
                "last_updated": last_update_dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if last_update_dt else "Unavailable",
                "announcement_date": p.announcement_date.isoformat() if p.announcement_date else "Not available",
                "expected_completion_date": p.expected_completion_date or "Not available",
                "latest_progress": p.latest_lifecycle_event or (p.status_history[0].change_summary if p.status_history else None) or "No separate progress milestone logged",
                "status_transitions": transitions,
                "estimated_cost": p.estimated_cost or "Not available",
                "approved_budget": approved_claim or "Not separately recorded",
                "tender_value": "; ".join(tender_vals) if tender_vals else "No linked tender award/value recorded",
                "funding_authority": p.announcing_authority or "Not separately attributed",
                "financial_source": first_official_url or (ordered_sources[0].source_url if ordered_sources else None),
                "direct_locations": direct_locs,
                "corridor_associations": corridor_locs,
                "nearby_locations": nearby_locs,
                "location_mapping_details": loc_map_details,
                "connectivity_benefits": p.connectivity_benefits or "Not separately recorded in database.",
                "real_estate_relevance": p.real_estate_impact or (
                    f"Corridor accessibility link to {', '.join(direct_locs or corridor_locs[:2])}; parcel-level verification required."
                    if (direct_locs or corridor_locs)
                    else "Not established in stored records."
                ),
                "has_conflicting_claims": bool(p.has_conflicting_claims),
                "has_official_project_specific_source": has_specific_official,
                "official_source_title": first_official_title or "Official project-specific source not available.",
                "official_source_url": first_official_url,
                "official_source_authority": imp_entry.get("official_source_authority"),
                "official_source_date": imp_entry.get("official_source_date"),
                "official_source_classification": imp_entry.get("official_source_classification"),
                "official_source_verification": imp_entry.get("official_source_verification"),
                "official_sources": specific_official_sources,
                "generic_portal_sources": generic_portal_sources,
                "secondary_sources": secondary_sources_list,
                "missing_fields": missing_fields,
                "sources": proj_sources_payload,
                "ai_summary_source": imp_entry["ai_summary_source"],
                "ai_summary_label": imp_entry["ai_summary_label"],
                "ai_summary_text": imp_entry["ai_summary_text"],
                "ai_analyst_assessment": imp_entry["ai_analyst_assessment"],
                "impact_area": imp_entry["impact_area"],
                "stepsstone_relevance": imp_entry["stepsstone_relevance"],
                "next_milestone": imp_entry["next_milestone"],
                "_priority_tuple": priority_tuple,
            }
        )

    detailed_projects.sort(key=lambda x: x.pop("_priority_tuple"))

    # 4. Page 2 Management Highlights (strictly factual, zero invented priority scores)
    major_developments = [
        {
            "project_id": dp["id"],
            "project_name": dp["project_name"],
            "category": dp["category"],
            "status": dp["status"],
            "verification_status": dp["verification_status"],
            "authority": dp["announcing_authority"],
            "estimated_cost": dp["estimated_cost"],
            "direct_locations": dp["direct_locations"],
            "official_source_title": dp["official_source_title"],
            "official_source_url": dp["official_source_url"],
            "summary": (
                f"{dp['category']} | Status: {dp['status']} | Authority: {dp['announcing_authority']} | "
                f"Cost: {dp['estimated_cost']}"
            ),
        }
        for dp in sorted(
            detailed_projects,
            key=lambda x: (
                0 if x["status"] in ("completed", "ongoing") else 1,
                0 if x["has_official_project_specific_source"] else 1,
                -len(x["direct_locations"]),
                x["id"],
            ),
        )[:8]
    ]
    attention_required = [
        {
            "project_id": dp["id"],
            "project_name": dp["project_name"],
            "reason": (
                "Conflicting claims recorded"
                if dp["has_conflicting_claims"]
                else (
                    "Unverified verification status"
                    if dp["verification_status"] == VerificationStatus.UNVERIFIED.value
                    else (
                        "Missing official project-specific source"
                        if not dp["has_official_project_specific_source"]
                        else "Incomplete timeline/budget fields"
                    )
                )
            ),
        }
        for dp in detailed_projects
        if (
            dp["has_conflicting_claims"]
            or dp["verification_status"] != VerificationStatus.VERIFIED.value
            or not dp["has_official_project_specific_source"]
        )
    ][:15]

    newly_discovered = [
        {
            "project_id": p.id,
            "project_name": p.project_name,
            "category": p.category,
            "verification_status": p.verification_status,
            "summary": f"{p.category} | {p.primary_location or 'Chennai'} | Cost: {p.estimated_cost or 'Not available'} | Source verification: {p.verification_status}.",
        }
        for p in target_projects
        if p.id in new_ids
    ]
    updated_projects = [
        {
            "project_id": p.id,
            "project_name": p.project_name,
            "category": p.category,
            "verification_status": p.verification_status,
            "summary": f"{p.category} | Status: {p.status} | Completion: {p.expected_completion_date or 'Not available'} | Verification: {p.verification_status}.",
        }
        for p in target_projects
        if p.id in updated_ids and p.id not in new_ids
    ]
    status_changes = [
        {
            "project_id": sh.project_id,
            "project_name": proj_by_id[sh.project_id].project_name if sh.project_id in proj_by_id else f"Project #{sh.project_id}",
            "previous_status": sh.previous_status,
            "new_status": sh.new_status,
            "change_summary": sh.change_summary or f"{sh.previous_status} -> {sh.new_status}",
        }
        for sh in status_history_rows
        if sh.previous_status is not None and sh.previous_status != sh.new_status
    ]

    limitations = list(extra_limitations or [])
    if not limitations:
        limitations = [
            REPORT_DISCLAIMER,
            "Official source verification status is preserved strictly from database evidence; government domains are never auto-marked verified without evidence checks.",
            f"{len(missing_official_projects)} project(s) currently lack a project-specific official government/agency URL in the stored database.",
            f"{len(incomplete_records)} of {len(audit_pool)} tracked project(s) have incomplete financial, announcement, or completion metadata.",
        ]

    email_highlights = [
        f"#{m['project_id']} {m['project_name']} — {m['summary']}"
        for m in major_developments[:4]
    ]

    latest_run_row = db.scalar(
        select(ResearchRun).order_by(ResearchRun.started_at.desc(), ResearchRun.id.desc())
    )
    sched_row = db.scalar(
        select(AutomationSchedule).order_by(AutomationSchedule.id.asc())
    )
    failed_runs_cnt = len(
        list(
            db.scalars(
                select(ResearchRun.id).where(ResearchRun.status == "failed")
            ).all()
        )
    )
    intelligence_overview = build_portfolio_intelligence_overview(
        locations=locations,
        all_projects=all_projects,
        detailed_projects=detailed_projects,
        location_analyses=monitored_locations_12,
        new_ids=new_ids,
        updated_ids=updated_ids,
        status_changes=status_changes,
        last_research_at=(
            (latest_run_row.completed_at or latest_run_row.started_at).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            if latest_run_row
            else snapshot_date_str
        ),
        next_scheduled_at=(
            sched_row.next_scheduled_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            if (sched_row and sched_row.is_enabled and not sched_row.is_paused and sched_row.next_scheduled_at)
            else None
        ),
        duplicates_skipped=(
            execution.duplicates_skipped
            if execution is not None
            else (latest_run_row.duplicates_skipped if latest_run_row else 0)
        ),
        failed_research_tasks=failed_runs_cnt,
    )

    source_refs = list(evidence_register_map.values())
    payload: dict[str, Any] = {
        "report_title": report_title,
        "report_version": "4.0-premium-10p",
        "execution_date": now.strftime("%Y-%m-%d %H:%M UTC"),
        "generated_at": now.strftime("%Y-%m-%d %H:%M UTC"),
        "report_date": report_date_str,
        "data_snapshot_date": snapshot_date_str,
        "research_period": period_label,
        "report_mode": report_mode,
        "executive_summary": executive_summary,
        "budget_and_api_usage": budget_and_api_usage,
        "intelligence_overview": intelligence_overview,
        "coverage_summary": {
            "execution_uid": execution.execution_uid if execution else "stored-data-snapshot",
            "status": execution.status if execution else "deterministic_existing_data_snapshot",
            "locations_covered": len(locations),
            "projects_covered": len(audit_pool),
            "new_projects": len(newly_discovered),
            "updated_projects": len(updated_projects),
            "status_changes": len(status_changes),
            "total_unique_sources": len(source_refs),
        },
        "verification_summary": {
            "verified_count": verified_cnt,
            "partially_verified_count": partial_cnt,
            "unverified_count": unver_cnt,
            "official_sources_count": official_src_cnt,
            "secondary_sources_count": secondary_src_cnt,
            "projects_missing_official_source": len(missing_official_projects),
            "conflicts_count": sum(1 for p in audit_pool for c in p.evidence_claims if c.is_conflicting),
            "incomplete_projects_count": len(incomplete_records),
        },
        "management_highlights": {
            "major_developments": major_developments,
            "attention_required": attention_required,
            "email_highlights": email_highlights,
        },
        "monitored_locations_12": monitored_locations_12,
        "category_findings": cat_findings,
        "newly_discovered_projects": newly_discovered,
        "updated_projects": updated_projects,
        "status_changes": status_changes,
        "detailed_projects": detailed_projects,
        "missing_official_projects": missing_official_projects,
        "incomplete_project_records": incomplete_records,
        "conflicting_and_incomplete_info": conflicts_list[:50],
        "corridor_developments": corridor_developments,
        "real_estate_implications": real_estate_implications,
        "research_limitations": limitations,
        "source_references": source_refs,
        "_pdf_projects_orm": audit_pool,
    }
    counts = {
        "projects_covered_count": len(audit_pool),
        "new_projects_count": len(newly_discovered),
        "updated_projects_count": len(updated_projects),
        "status_changes_count": len(status_changes),
        "conflicts_count": payload["verification_summary"]["conflicts_count"],
    }
    return payload["report_title"], period_label, payload, counts


def generate_existing_data_consolidated_pdf(
    db: Session,
    *,
    settings: Optional[Settings] = None,
) -> dict[str, Any]:
    """Build a deterministic consolidated PDF strictly from existing PostgreSQL data (0 Astra calls)."""
    cfg = settings or get_settings()
    now = datetime.now(timezone.utc)
    all_projects = list(
        db.scalars(
            select(InfrastructureProject)
            .options(
                selectinload(InfrastructureProject.sources),
                selectinload(InfrastructureProject.location_mappings).selectinload(
                    ProjectLocationMapping.location
                ),
                selectinload(InfrastructureProject.evidence_claims),
                selectinload(InfrastructureProject.tenders),
                selectinload(InfrastructureProject.status_history),
                selectinload(InfrastructureProject.ai_analyses),
            )
            .order_by(InfrastructureProject.id.asc())
        ).all()
    )
    status_rows = list(
        db.scalars(
            select(ProjectStatusHistory).order_by(ProjectStatusHistory.changed_at.desc())
        ).all()
    )
    _, _, payload, counts = _assemble_management_report_payload(
        db,
        execution=None,
        target_projects=all_projects,
        new_ids=set(),
        updated_ids=set(),
        status_history_rows=status_rows,
        report_title="Chennai Infrastructure Intelligence Report",
        period_label=f"Stored Portfolio Snapshot ({now.strftime('%Y-%m-%d')})",
        executive_summary=(
            f"Deterministic Chennai Infrastructure Intelligence Report prepared for StepsStone Promoters Pvt. Ltd. "
            f"management using strictly stored database evidence covering {len(all_projects)} tracked project(s) "
            f"across 12 monitored growth corridors. Zero GPT-6.2 Astra / OpenAI API calls were executed during "
            f"report assembly. {REPORT_DISCLAIMER}"
        ),
        budget_and_api_usage=None,
        report_mode="existing_data_snapshot",
    )
    pdf_projects = payload.pop("_pdf_projects_orm", None) or all_projects
    pdf_bytes = generate_consolidated_management_pdf(
        management_summary=payload,
        projects=pdf_projects,
    )
    storage_root = resolve_reports_storage_root(cfg)
    test_dir = storage_root / "test_email"
    test_dir.mkdir(parents=True, exist_ok=True)
    filename = "stepsstone_consolidated_existing_data_test.pdf"
    pdf_path = (test_dir / filename).resolve()
    pdf_path.write_bytes(pdf_bytes)
    sha256_hex = hashlib.sha256(pdf_bytes).hexdigest()

    return {
        "pdf_path": pdf_path,
        "filename": filename,
        "size_bytes": len(pdf_bytes),
        "sha256": sha256_hex,
        "projects_count": counts["projects_covered_count"],
        "locations_count": payload["coverage_summary"]["locations_covered"],
        "management_summary": payload,
    }


def build_read_only_intelligence_overview(db: Session) -> dict[str, Any]:
    """Read-only Phase 6.11 portfolio overview, 12-location impact & watchlist (0 writes, 0 Astra)."""
    now = datetime.now(timezone.utc)
    all_projects = list(
        db.scalars(
            select(InfrastructureProject)
            .options(
                selectinload(InfrastructureProject.sources),
                selectinload(InfrastructureProject.location_mappings).selectinload(
                    ProjectLocationMapping.location
                ),
                selectinload(InfrastructureProject.evidence_claims),
                selectinload(InfrastructureProject.tenders),
                selectinload(InfrastructureProject.status_history),
                selectinload(InfrastructureProject.ai_analyses),
            )
            .order_by(InfrastructureProject.id.asc())
        ).all()
    )
    status_rows = list(
        db.scalars(
            select(ProjectStatusHistory).order_by(ProjectStatusHistory.changed_at.desc())
        ).all()
    )
    _, _, payload, _ = _assemble_management_report_payload(
        db,
        execution=None,
        target_projects=all_projects,
        new_ids=set(),
        updated_ids=set(),
        status_history_rows=status_rows,
        report_title="Chennai Infrastructure Intelligence Report",
        period_label=f"Stored Portfolio Snapshot ({now.strftime('%Y-%m-%d')})",
        executive_summary="",
        budget_and_api_usage=None,
        report_mode="existing_data_snapshot",
    )
    payload.pop("_pdf_projects_orm", None)
    intel = dict(payload.get("intelligence_overview") or {})
    intel["report_version"] = "4.0-premium-10p"
    intel["location_impact_analysis"] = payload.get("monitored_locations_12") or []
    return intel


def get_consolidated_report_pdf_path(
    db: Session,
    *,
    execution_id: int,
    settings: Optional[Settings] = None,
) -> tuple[Path, str]:
    cons = db.scalar(
        select(AutomationConsolidatedReport).where(
            AutomationConsolidatedReport.execution_id == execution_id
        )
    )
    if not cons:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No consolidated report found for execution #{execution_id}.",
        )
    path = _safe_resolve_pdf_path(cons.pdf_file_path, settings=settings)
    filename = f"stepsstone_consolidated_infrastructure_exec_{execution_id}.pdf"
    return path, filename
