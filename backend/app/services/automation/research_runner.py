"""Phase 6.2 Automatic Infrastructure Research Runner integrated with Phase 6.1 & Phase 5 services."""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, estimate_openai_cost_usd, get_settings
from app.db.session import SessionLocal
from app.models.automation import (
    AutomationExecution,
    AutomationExecutionStep,
    AutomationSchedule,
)
from app.models.enums import (
    AutomationExecutionStatus,
    AutomationStage,
    AutomationStepStatus,
    BudgetRequestStatus,
    BulkFilterMode,
    BulkJobItemStatus,
    BulkJobStatus,
    ClaimRelationship,
    ClaimVerificationOutcome,
    EmailDeliveryStatus,
    InfrastructureCategory,
    ResearchRunStatus,
    RunScope,
    TriggerType,
    VerificationStatus,
)
from app.models.infrastructure import (
    InfrastructureProject,
    InfrastructureSource,
    MonitoredLocation,
    ResearchRun,
)
from app.models.research_engine import (
    BulkResearchJob,
    BulkResearchJobItem,
    ProjectEvidenceClaim,
)
from app.services.automation.budget_service import (
    check_budget_before_execution,
    record_budget_usage,
)
from app.services.automation.orchestration_service import (
    WORKFLOW_KEY_DEFAULT,
    compute_exponential_backoff_seconds,
    get_or_init_schedule,
)
from app.services.intelligence.deduplication import ProjectPersistenceService
from app.services.intelligence.enrichment_service import (
    ProjectEnrichmentService,
    compute_project_completeness,
)
from app.services.intelligence.evidence_verification_service import (
    classify_source_tier,
    compute_syndication_group,
)
from app.services.research.bulk_queue_service import select_eligible_projects
from app.services.research.category_research_strategy import get_category_strategy
from app.services.research.deep_research_agent import DeepProjectResearchAgent
from app.services.research.deep_research_orchestrator import classify_research_error
from app.services.research.extraction_validator import (
    ValidatedInfrastructureProject,
    validate_extracted_projects,
)
from app.services.research.openai_client import (
    CitedSource,
    OpenAIResearchError,
    OpenAIResponsesClient,
)
from app.services.research.web_research_agent import (
    InfrastructureWebResearchAgent,
    chunk_locations,
)

logger = logging.getLogger(__name__)

# Complete 13 Chennai infrastructure research categories
FULL_RESEARCH_CATEGORIES: tuple[str, ...] = (
    InfrastructureCategory.METRO_RAIL.value,
    InfrastructureCategory.HIGHWAY.value,
    InfrastructureCategory.ROAD_FLYOVER.value,
    InfrastructureCategory.RAILWAY.value,
    InfrastructureCategory.AIRPORT.value,
    InfrastructureCategory.PORT_LOGISTICS.value,
    InfrastructureCategory.INDUSTRIAL_PARKS.value,
    InfrastructureCategory.IT_PARKS.value,
    InfrastructureCategory.WATER_INFRASTRUCTURE.value,
    InfrastructureCategory.GOVERNMENT_PROJECT.value,
    InfrastructureCategory.URBAN_DEVELOPMENT.value,
    InfrastructureCategory.BRIDGES_CONNECTIVITY.value,
    InfrastructureCategory.TRANSPORT_CONNECTIVITY.value,
)


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _sum_optional_ints(values: list[Optional[int]]) -> Optional[int]:
    present = [v for v in values if v is not None]
    return sum(present) if present else None


def _get_step(execution: AutomationExecution, stage_name: str) -> Optional[AutomationExecutionStep]:
    return next((s for s in execution.steps if s.step_name == stage_name), None)


def _set_step_state(
    db: Session,
    execution: AutomationExecution,
    stage_name: str,
    status_val: str,
    *,
    attempt_delta: int = 0,
    input_tokens: Optional[int] = None,
    output_tokens: Optional[int] = None,
    total_tokens: Optional[int] = None,
    cost_usd: Optional[Decimal] = None,
    details: Optional[dict[str, Any]] = None,
    error_message: Optional[str] = None,
) -> None:
    step = _get_step(execution, stage_name)
    if step is None:
        return
    now = datetime.now(timezone.utc)
    if status_val == AutomationStepStatus.RUNNING.value and step.started_at is None:
        step.started_at = now
    if attempt_delta:
        step.attempt_count += attempt_delta
    step.status = status_val
    if status_val in (
        AutomationStepStatus.COMPLETED.value,
        AutomationStepStatus.FAILED.value,
        AutomationStepStatus.SKIPPED.value,
        AutomationStepStatus.BUDGET_BLOCKED.value,
    ):
        step.completed_at = now
    if input_tokens is not None:
        step.input_tokens = input_tokens
    if output_tokens is not None:
        step.output_tokens = output_tokens
    if total_tokens is not None:
        step.total_tokens = total_tokens
    if cost_usd is not None:
        step.cost_usd = cost_usd
    if details is not None:
        step.details_json = details
    if error_message is not None:
        step.error_message = error_message[:1500]
    db.flush()


@dataclass
class ResearchPlanData:
    """Structured Chennai research execution plan across monitored locations & categories."""

    workflow_key: str
    monitored_locations: list[str]
    categories: list[str]
    discovery_batches: list[dict[str, Any]]
    existing_project_targets: list[dict[str, Any]]
    include_discovery: bool
    include_existing_updates: bool
    estimated_paid_operations: int
    generated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "workflow_key": self.workflow_key,
            "monitored_locations": self.monitored_locations,
            "categories": self.categories,
            "discovery_batches": self.discovery_batches,
            "existing_project_targets": [
                {
                    **item,
                    "last_deep_research_at": (
                        item["last_deep_research_at"].isoformat()
                        if item.get("last_deep_research_at")
                        else None
                    ),
                }
                for item in self.existing_project_targets
            ],
            "include_discovery": self.include_discovery,
            "include_existing_updates": self.include_existing_updates,
            "estimated_paid_operations": self.estimated_paid_operations,
            "generated_at": self.generated_at.isoformat(),
        }


def build_research_plan(
    db: Session,
    *,
    schedule: Optional[AutomationSchedule] = None,
    workflow_key: str = WORKFLOW_KEY_DEFAULT,
    categories: Optional[list[str]] = None,
    project_ids: Optional[list[int]] = None,
    stale_days: int = 15,
    include_discovery: bool = True,
    include_existing_updates: bool = True,
    max_projects_cap: Optional[int] = None,
    settings: Optional[Settings] = None,
) -> ResearchPlanData:
    """Build deterministic discovery & existing-project refresh plan across all 12 locations."""
    cfg = settings or get_settings()
    sched = schedule or get_or_init_schedule(db, workflow_key=workflow_key, settings=cfg)

    locations = list(
        db.scalars(
            select(MonitoredLocation.name)
            .where(MonitoredLocation.is_active.is_(True))
            .order_by(MonitoredLocation.priority.asc(), MonitoredLocation.name.asc())
        ).all()
    )

    selected_categories = (
        [c.strip() for c in categories if c and c.strip()]
        if categories
        else list(FULL_RESEARCH_CATEGORIES)
    )

    discovery_batches: list[dict[str, Any]] = []
    if include_discovery and locations:
        loc_chunks = chunk_locations(locations, batch_size=4)
        # Rotate primary strategy focus cleanly across location chunks while covering all categories
        for idx, chunk in enumerate(loc_chunks, start=1):
            strategy_cat = selected_categories[(idx - 1) % len(selected_categories)]
            strat = get_category_strategy(strategy_cat)
            discovery_batches.append(
                {
                    "batch_index": idx,
                    "locations": chunk,
                    "categories": selected_categories,
                    "authoritative_organizations": list(strat.authoritative_organizations),
                    "preferred_domains": list(strat.preferred_domains),
                }
            )

    existing_targets: list[dict[str, Any]] = []
    if include_existing_updates:
        cap = max_projects_cap or sched.max_projects_per_run or cfg.bulk_research_default_max_projects
        filter_mode = (
            BulkFilterMode.ALL
            if project_ids
            else BulkFilterMode.NOT_RESEARCHED_RECENTLY
        )
        eligible = select_eligible_projects(
            db,
            filter_mode=filter_mode,
            project_ids=project_ids,
            stale_days=stale_days,
            max_projects_cap=cap,
        )
        for proj in eligible:
            existing_targets.append(
                {
                    "project_id": proj.id,
                    "project_name": proj.project_name,
                    "category": proj.category,
                    "status": proj.status,
                    "completeness_score": proj.completeness_score,
                    "last_deep_research_at": proj.last_deep_research_at,
                }
            )

    est_ops = len(discovery_batches) + len(existing_targets)
    return ResearchPlanData(
        workflow_key=sched.workflow_key,
        monitored_locations=locations,
        categories=selected_categories,
        discovery_batches=discovery_batches,
        existing_project_targets=existing_targets,
        include_discovery=include_discovery,
        include_existing_updates=include_existing_updates,
        estimated_paid_operations=est_ops,
    )


class AutomationResearchRunner:
    """Executes Phase 6.2 automated discovery + existing project updates inside strict Phase 6.1 controls."""

    def __init__(
        self,
        *,
        session_factory: Callable[[], Session] = SessionLocal,
        settings: Optional[Settings] = None,
        openai_client_factory: Optional[Callable[[], OpenAIResponsesClient]] = None,
    ):
        self.session_factory = session_factory
        self.settings = settings or get_settings()
        self.openai_client_factory = openai_client_factory

    def _build_openai_client(self) -> OpenAIResponsesClient:
        if self.openai_client_factory is not None:
            return self.openai_client_factory()
        return OpenAIResponsesClient(settings=self.settings)

    def _check_budget_and_halt_status(
        self,
        db: Session,
        *,
        execution: AutomationExecution,
        schedule: AutomationSchedule,
        exec_spent_usd: Decimal,
        exec_tokens_used: int,
        operation_label: str,
    ) -> Optional[str]:
        """Return stop reason if cancelled, timed out, or monthly/execution budget exhausted."""
        db.refresh(execution)
        if execution.status == AutomationExecutionStatus.CANCELLED.value:
            return f"Execution #{execution.id} cancelled before {operation_label}."

        now = datetime.now(timezone.utc)
        started_ref = _as_utc(execution.started_at or execution.created_at)
        if started_ref and (now - started_ref).total_seconds() > execution.timeout_seconds:
            return f"Execution #{execution.id} exceeded timeout ({execution.timeout_seconds}s)."

        if (
            schedule.per_execution_max_tokens is not None
            and exec_tokens_used >= schedule.per_execution_max_tokens
        ):
            return (
                f"Per-execution token budget exhausted ({exec_tokens_used} >= "
                f"{schedule.per_execution_max_tokens})."
            )

        if (
            schedule.per_execution_budget_usd is not None
            and exec_spent_usd >= Decimal(schedule.per_execution_budget_usd)
        ):
            return (
                f"Per-execution USD budget exhausted ({exec_spent_usd} >= "
                f"{schedule.per_execution_budget_usd})."
            )

        allowed, reason, _ = check_budget_before_execution(
            db,
            schedule=schedule,
            settings=self.settings,
        )
        if not allowed:
            return reason or "Monthly budget ceiling exhausted."
        return None

    def _annotate_source_tiers_and_conflicts(
        self,
        db: Session,
        *,
        project: InfrastructureProject,
        candidate: ValidatedInfrastructureProject,
        action: str,
        prev_snapshot: dict[str, Any],
        research_run_id: int,
    ) -> tuple[int, int]:
        """Attach Phase 5 source tier/syndication metadata & preserve conflicting claims."""
        sources_list = list(
            db.scalars(
                select(InfrastructureSource).where(InfrastructureSource.project_id == project.id)
            ).all()
        )
        anchors: list[dict[str, Any]] = []
        for src in sources_list:
            _, _, tier, is_off, _ = classify_source_tier(src.source_url)
            src.source_tier = tier
            src.is_official = is_off
            if not is_off:
                syn_gid, is_syn_copy = compute_syndication_group(
                    title=src.source_title,
                    excerpt=src.supporting_evidence,
                    published_date=src.published_date,
                    existing_anchors=anchors,
                )
                src.syndication_group = syn_gid
                src.is_syndicated_copy = is_syn_copy
                if syn_gid and not is_syn_copy:
                    anchors.append(
                        {
                            "syndication_group": syn_gid,
                            "title": src.source_title,
                            "excerpt": src.supporting_evidence,
                            "published_date": src.published_date,
                        }
                    )

        conflicts_recorded = 0
        # Preserve conflicting metadata estimates from separate sources rather than losing history
        if action in ("updated", "skipped_duplicate"):
            conflict_checks = (
                ("budget", "estimated_cost", candidate.estimated_cost),
                ("timeline", "expected_completion_date", candidate.expected_completion_date),
                ("status", "status", candidate.status),
            )
            existing_claims = list(
                db.scalars(
                    select(ProjectEvidenceClaim).where(
                        ProjectEvidenceClaim.project_id == project.id
                    )
                ).all()
            )
            for claim_cat, field_key, incoming_val in conflict_checks:
                old_val = prev_snapshot.get(field_key)
                if (
                    incoming_val
                    and old_val
                    and str(old_val).strip().lower() != str(incoming_val).strip().lower()
                ):
                    group_id = f"conflict-run{research_run_id}-p{project.id}-{claim_cat}"
                    already_logged = any(
                        c.conflict_group == group_id and c.extracted_value == str(incoming_val)
                        for c in existing_claims
                    )
                    if not already_logged:
                        _, _, tier, is_off, _ = classify_source_tier(candidate.source_url)
                        outcome = (
                            ClaimVerificationOutcome.OFFICIALLY_VERIFIED.value
                            if is_off
                            else ClaimVerificationOutcome.CONFLICTING.value
                        )
                        # Record prior baseline claim if not already captured
                        if not any(
                            c.conflict_group == group_id and c.extracted_value == str(old_val)
                            for c in existing_claims
                        ):
                            base_url = prev_snapshot.get("source_url") or candidate.source_url
                            _, _, base_tier, base_off, _ = classify_source_tier(base_url)
                            db.add(
                                ProjectEvidenceClaim(
                                    project_id=project.id,
                                    research_run_id=research_run_id,
                                    claim_category=claim_cat,
                                    claim_text=f"Prior recorded {field_key}: {old_val}",
                                    extracted_value=str(old_val)[:500],
                                    source_url=base_url,
                                    source_tier=base_tier,
                                    verification_status=(
                                        VerificationStatus.VERIFIED.value
                                        if base_off
                                        else VerificationStatus.PARTIALLY_VERIFIED.value
                                    ),
                                    relationship_type=ClaimRelationship.SUPPORTING.value,
                                    verification_outcome=(
                                        ClaimVerificationOutcome.OFFICIALLY_VERIFIED.value
                                        if base_off
                                        else ClaimVerificationOutcome.CONFLICTING.value
                                    ),
                                    is_conflicting=True,
                                    conflict_group=group_id,
                                    conflict_explanation=f"Conflicting {field_key} claim recorded across sources.",
                                )
                            )
                        db.add(
                            ProjectEvidenceClaim(
                                project_id=project.id,
                                research_run_id=research_run_id,
                                claim_category=claim_cat,
                                claim_text=f"Discovered {field_key}: {incoming_val}",
                                extracted_value=str(incoming_val)[:500],
                                source_url=candidate.source_url,
                                source_tier=tier,
                                verification_status=(
                                    VerificationStatus.VERIFIED.value
                                    if is_off
                                    else VerificationStatus.PARTIALLY_VERIFIED.value
                                ),
                                relationship_type=ClaimRelationship.CONTRADICTING.value,
                                verification_outcome=outcome,
                                is_conflicting=True,
                                conflict_group=group_id,
                                conflict_explanation=(
                                    f"Discrepancy vs stored {field_key} ('{old_val}' vs '{incoming_val}'); preserved both claims."
                                ),
                            )
                        )
                        project.has_conflicting_claims = True
                        conflicts_recorded += 1

        # Never leave single-news projects promoted to VERIFIED
        has_official = any(s.is_official for s in sources_list)
        if project.verification_status == VerificationStatus.VERIFIED.value and not has_official:
            project.verification_status = (
                VerificationStatus.PARTIALLY_VERIFIED.value
                if any(s.source_type == "news" for s in sources_list)
                else VerificationStatus.UNVERIFIED.value
            )
        project.completeness_score = compute_project_completeness(project, has_official)
        db.flush()
        return len(sources_list), conflicts_recorded

    def execute_single_request_cycle(
        self,
        db: Session,
        *,
        execution: AutomationExecution,
        schedule: AutomationSchedule,
        categories: Optional[list[str]] = None,
        monitored_location_names: Optional[list[str]] = None,
    ) -> AutomationExecution:
        """Run Phase 6.7 strictly single-request research cycle within ₹50/trigger budget."""
        from app.services.automation.single_request_engine import SingleRequestResearchEngine

        engine = SingleRequestResearchEngine(
            settings=self.settings,
            openai_client_factory=self.openai_client_factory,
        )
        return engine.execute_single_request_cycle(
            db,
            execution=execution,
            schedule=schedule,
            categories=categories,
            monitored_location_names=monitored_location_names,
        )

    def execute_plan_for_execution(
        self,
        db: Session,
        *,
        execution: AutomationExecution,
        schedule: AutomationSchedule,
        categories: Optional[list[str]] = None,
        project_ids: Optional[list[int]] = None,
        stale_days: int = 15,
        include_discovery: bool = True,
        include_existing_updates: bool = True,
    ) -> AutomationExecution:
        """Execute discovery -> validation -> DB updates -> project refresh within strict guards."""
        now = datetime.now(timezone.utc)
        plan = build_research_plan(
            db,
            schedule=schedule,
            workflow_key=execution.workflow_key,
            categories=categories,
            project_ids=project_ids,
            stale_days=stale_days,
            include_discovery=include_discovery,
            include_existing_updates=include_existing_updates,
            max_projects_cap=schedule.max_projects_per_run,
            settings=self.settings,
        )

        # Ensure Module 1 ResearchRun exists for audit provenance
        run = ResearchRun(
            trigger_type=(
                TriggerType.N8N_WEBHOOK.value
                if execution.trigger_source == "n8n_scheduler"
                else TriggerType.MANUAL.value
            ),
            run_scope=RunScope.SCHEDULED_CYCLE.value,
            status=ResearchRunStatus.RUNNING.value,
            target_locations=plan.monitored_locations,
            model_used=self.settings.openai_model,
            idempotency_key=f"auto-run-{execution.execution_uid}",
        )
        db.add(run)
        db.flush()

        execution.research_run_id = run.id
        execution.status = AutomationExecutionStatus.RUNNING.value
        execution.current_stage = AutomationStage.DISCOVERY.value
        execution.heartbeat_at = now
        execution.execution_summary = {
            **(execution.execution_summary or {}),
            "research_plan": plan.to_dict(),
        }
        _set_step_state(
            db,
            execution,
            AutomationStage.SCHEDULER.value,
            AutomationStepStatus.COMPLETED.value,
            attempt_delta=1,
            details={"plan_batches": len(plan.discovery_batches), "existing_targets": len(plan.existing_project_targets)},
        )
        db.commit()

        in_tokens_list: list[Optional[int]] = []
        out_tokens_list: list[Optional[int]] = []
        tot_tokens_list: list[Optional[int]] = []
        exec_spent_usd = Decimal("0")
        exec_tokens_used = 0
        raw_discovered = []
        all_citations: list[CitedSource] = []
        queries_executed: list[str] = []
        batch_errors: list[str] = []
        stopped_reason: Optional[str] = None
        stopped_for_budget = False
        discovery_attempts = 0
        retryable_failure_seen = False

        # Construct client lazily only if paid operations will actually be invoked
        client: Optional[OpenAIResponsesClient] = None
        if plan.discovery_batches or plan.existing_project_targets:
            client = self._build_openai_client()

        # ---------------- STAGE 2: CATEGORY & LOCATION DISCOVERY ----------------
        if plan.discovery_batches and client is not None:
            _set_step_state(
                db,
                execution,
                AutomationStage.DISCOVERY.value,
                AutomationStepStatus.RUNNING.value,
            )
            db.commit()
            web_agent = InfrastructureWebResearchAgent(client=client)

            for batch in plan.discovery_batches:
                halt = self._check_budget_and_halt_status(
                    db,
                    execution=execution,
                    schedule=schedule,
                    exec_spent_usd=exec_spent_usd,
                    exec_tokens_used=exec_tokens_used,
                    operation_label=f"discovery batch {batch['batch_index']}",
                )
                if halt:
                    stopped_reason = halt
                    stopped_for_budget = "budget" in halt.lower() or "ceiling" in halt.lower()
                    if stopped_for_budget:
                        record_budget_usage(
                            db,
                            operation_type="discovery",
                            request_status=BudgetRequestStatus.BLOCKED_BUDGET,
                            execution_id=execution.id,
                            research_run_id=run.id,
                            model_name=self.settings.openai_model,
                            notes=halt,
                        )
                    break

                discovery_attempts += 1
                projects_b, prompt_b, cites_b, b_in, b_out, b_tot, err_b = (
                    web_agent.research_batch_with_usage(
                        batch["locations"],
                        categories=batch["categories"],
                        allow_retries=False,  # Prevent duplicate billable requests on paid Astra calls
                    )
                )
                queries_executed.append(prompt_b)
                b_cost = estimate_openai_cost_usd(b_in, b_out, settings=self.settings)

                in_tokens_list.append(b_in)
                out_tokens_list.append(b_out)
                tot_tokens_list.append(b_tot)
                if b_tot:
                    exec_tokens_used += b_tot
                if b_cost is not None:
                    exec_spent_usd += b_cost

                req_status = BudgetRequestStatus.SUCCEEDED
                if err_b is not None:
                    cat_err, retryable_err, safe_msg = classify_research_error(err_b)
                    retryable_failure_seen = retryable_failure_seen or retryable_err
                    req_status = (
                        BudgetRequestStatus.INCOMPLETE
                        if "incomplete" in cat_err or "truncated" in cat_err
                        else BudgetRequestStatus.FAILED
                    )
                    batch_errors.append(f"Batch {batch['batch_index']} ({cat_err}): {safe_msg}")
                else:
                    raw_discovered.extend(projects_b)
                    all_citations.extend(cites_b)

                record_budget_usage(
                    db,
                    operation_type="discovery",
                    request_status=req_status,
                    execution_id=execution.id,
                    research_run_id=run.id,
                    model_name=self.settings.openai_model,
                    input_tokens=b_in,
                    output_tokens=b_out,
                    total_tokens=b_tot,
                    actual_cost_usd=b_cost,
                    usd_to_inr_rate=schedule.usd_to_inr_rate,
                    notes=f"Batch {batch['batch_index']} ({', '.join(batch['locations'])})",
                )
                execution.heartbeat_at = datetime.now(timezone.utc)
                db.commit()

            disc_status = (
                AutomationStepStatus.BUDGET_BLOCKED.value
                if stopped_for_budget and not raw_discovered
                else AutomationStepStatus.FAILED.value
                if (batch_errors and not raw_discovered)
                else AutomationStepStatus.COMPLETED.value
            )
            _set_step_state(
                db,
                execution,
                AutomationStage.DISCOVERY.value,
                disc_status,
                attempt_delta=discovery_attempts,
                input_tokens=_sum_optional_ints(in_tokens_list),
                output_tokens=_sum_optional_ints(out_tokens_list),
                total_tokens=_sum_optional_ints(tot_tokens_list),
                cost_usd=exec_spent_usd if exec_spent_usd > 0 else None,
                details={
                    "batches_planned": len(plan.discovery_batches),
                    "batches_attempted": discovery_attempts,
                    "raw_projects_returned": len(raw_discovered),
                    "batch_errors": batch_errors,
                },
                error_message="; ".join(batch_errors) if batch_errors else None,
            )
        else:
            _set_step_state(
                db,
                execution,
                AutomationStage.DISCOVERY.value,
                AutomationStepStatus.SKIPPED.value,
                details={"reason": "No discovery batches requested."},
            )

        # ---------------- STAGE 3: EVIDENCE VALIDATION ----------------
        execution.current_stage = AutomationStage.EVIDENCE_VALIDATION.value
        validation_report = validate_extracted_projects(raw_discovered, citations=all_citations)
        valid_candidates = validation_report.valid_projects
        _set_step_state(
            db,
            execution,
            AutomationStage.EVIDENCE_VALIDATION.value,
            AutomationStepStatus.COMPLETED.value if plan.include_discovery else AutomationStepStatus.SKIPPED.value,
            attempt_delta=1 if plan.include_discovery else 0,
            details={
                "valid_candidates": len(valid_candidates),
                "rejected_count": validation_report.rejected_count,
                "rejection_reasons": validation_report.rejection_reasons,
            },
        )
        execution.projects_discovered = len(valid_candidates)
        run.projects_discovered = len(valid_candidates)
        run.search_queries = queries_executed or None
        db.commit()

        # ---------------- STAGE 4: DATABASE UPDATES & EXISTING PROJECT REFRESH ----------------
        execution.current_stage = AutomationStage.DATABASE_UPDATE.value
        _set_step_state(
            db,
            execution,
            AutomationStage.DATABASE_UPDATE.value,
            AutomationStepStatus.RUNNING.value,
        )
        db.commit()

        persistence = ProjectPersistenceService(analyzer=None)  # Do NOT invoke Phase 6.3 report engine
        created_count = 0
        updated_count = 0
        dup_count = 0
        sources_count = 0
        conflicts_count = 0
        new_facts_total = 0
        facts_updated_total = 0

        # 4A. Persist validated discovery items safely inside per-candidate savepoints
        for candidate in valid_candidates:
            try:
                with db.begin_nested():
                    # Capture pre-upsert snapshot if existing match will be updated
                    from app.services.intelligence.deduplication import (
                        compute_dedup_fingerprint,
                        find_existing_project,
                    )

                    fp = compute_dedup_fingerprint(
                        candidate.project_name,
                        candidate.announcing_authority,
                        candidate.primary_location,
                        candidate.announcement_date,
                    )
                    pre_match = find_existing_project(db, candidate, fp)
                    prev_snap: dict[str, Any] = {}
                    if pre_match is not None:
                        first_src = db.scalar(
                            select(InfrastructureSource.source_url).where(
                                InfrastructureSource.project_id == pre_match.id
                            )
                        )
                        prev_snap = {
                            "estimated_cost": pre_match.estimated_cost,
                            "expected_completion_date": pre_match.expected_completion_date,
                            "status": pre_match.status,
                            "source_url": first_src,
                        }

                    outcome = persistence.upsert_project(db, candidate, research_run_id=run.id)
                    src_total, conf_added = self._annotate_source_tiers_and_conflicts(
                        db,
                        project=outcome.project,
                        candidate=candidate,
                        action=outcome.action,
                        prev_snapshot=prev_snap,
                        research_run_id=run.id,
                    )
                    conflicts_count += conf_added
                    if outcome.action == "created":
                        created_count += 1
                        sources_count += 1
                    elif outcome.action == "updated":
                        updated_count += 1
                        sources_count += 1
                        facts_updated_total += 1
                    else:
                        dup_count += 1
                db.commit()
            except Exception as exc:
                batch_errors.append(
                    f"Candidate '{candidate.project_name[:80]}' rolled back cleanly: {type(exc).__name__}: {str(exc)[:180]}"
                )
                db.commit()

        # 4B. Refresh targeted existing projects via durable BulkResearchJob + DeepProjectResearchAgent
        target_ids = [t["project_id"] for t in plan.existing_project_targets]
        if plan.include_existing_updates and target_ids and client is not None and not stopped_reason:
            conc = min(
                max(1, schedule.concurrency_limit),
                self.settings.deep_research_max_concurrent,
            )
            bulk_job = BulkResearchJob(
                trigger_type=run.trigger_type,
                filter_mode=(
                    BulkFilterMode.ALL.value
                    if project_ids
                    else BulkFilterMode.NOT_RESEARCHED_RECENTLY.value
                ),
                status=BulkJobStatus.RUNNING.value,
                concurrency_limit=conc,
                max_projects_cap=len(target_ids),
                max_total_tokens=schedule.per_execution_max_tokens,
                total_projects=len(target_ids),
                model_used=self.settings.openai_model,
                idempotency_key=f"auto-exec-{execution.id}-updates",
                heartbeat_at=datetime.now(timezone.utc),
                started_at=datetime.now(timezone.utc),
            )
            db.add(bulk_job)
            db.flush()

            job_items: list[BulkResearchJobItem] = []
            for pid in target_ids:
                item = BulkResearchJobItem(
                    bulk_job_id=bulk_job.id,
                    project_id=pid,
                    status=BulkJobItemStatus.PENDING.value,
                    attempt_count=0,
                    max_attempts=1,  # Prevent duplicate billable paid retries automatically
                )
                db.add(item)
                job_items.append(item)
            execution.bulk_job_id = bulk_job.id
            db.commit()

            deep_agent = DeepProjectResearchAgent(client=client, settings=self.settings)
            enrich_svc = ProjectEnrichmentService()

            for item in job_items:
                halt = self._check_budget_and_halt_status(
                    db,
                    execution=execution,
                    schedule=schedule,
                    exec_spent_usd=exec_spent_usd,
                    exec_tokens_used=exec_tokens_used,
                    operation_label=f"project #{item.project_id} update",
                )
                if halt:
                    stopped_reason = halt
                    stopped_for_budget = "budget" in halt.lower() or "ceiling" in halt.lower()
                    if stopped_for_budget:
                        record_budget_usage(
                            db,
                            operation_type="project_deep_research",
                            request_status=BudgetRequestStatus.BLOCKED_BUDGET,
                            execution_id=execution.id,
                            research_run_id=run.id,
                            model_name=self.settings.openai_model,
                            notes=halt,
                        )
                    break

                proj = db.scalar(
                    select(InfrastructureProject)
                    .where(InfrastructureProject.id == item.project_id)
                    .options(
                        selectinload(InfrastructureProject.sources),
                        selectinload(InfrastructureProject.evidence_claims),
                    )
                )
                if proj is None:
                    item.status = BulkJobItemStatus.SKIPPED.value
                    bulk_job.skipped_projects += 1
                    db.commit()
                    continue

                item.status = BulkJobItemStatus.RUNNING.value
                item.attempt_count += 1
                item.started_at = datetime.now(timezone.utc)
                db.commit()

                try:
                    deep_out = deep_agent.research_project(
                        proj,
                        existing_sources=list(proj.sources),
                        existing_claims=list(proj.evidence_claims),
                        monitored_location_names=plan.monitored_locations,
                        max_output_tokens=self.settings.deep_research_max_output_tokens,
                        max_tool_calls=self.settings.deep_research_max_tool_calls,
                        allow_retries=False,
                    )
                    in_tokens_list.append(deep_out.input_tokens)
                    out_tokens_list.append(deep_out.output_tokens)
                    tot_tokens_list.append(deep_out.total_tokens)
                    if deep_out.total_tokens:
                        exec_tokens_used += deep_out.total_tokens
                    if deep_out.estimated_cost_usd is not None:
                        exec_spent_usd += deep_out.estimated_cost_usd

                    record_budget_usage(
                        db,
                        operation_type="project_deep_research",
                        request_status=BudgetRequestStatus.SUCCEEDED,
                        execution_id=execution.id,
                        research_run_id=run.id,
                        model_name=deep_out.model_used or self.settings.openai_model,
                        input_tokens=deep_out.input_tokens,
                        output_tokens=deep_out.output_tokens,
                        total_tokens=deep_out.total_tokens,
                        actual_cost_usd=deep_out.estimated_cost_usd,
                        usd_to_inr_rate=schedule.usd_to_inr_rate,
                        notes=f"Project #{proj.id} existing refresh",
                    )

                    with db.begin_nested():
                        enr = enrich_svc.apply_deep_research(
                            db,
                            project=proj,
                            deep_output=deep_out,
                            research_run_id=run.id,
                        )
                        sources_count += enr.new_sources_added
                        new_facts_total += enr.new_facts_found
                        facts_updated_total += enr.facts_updated
                        conflicts_count += enr.conflicting_claims_count
                        if enr.new_sources_added or enr.facts_updated or enr.new_facts_found:
                            updated_count += 1
                        else:
                            dup_count += 1

                    item.status = BulkJobItemStatus.COMPLETED.value
                    item.completed_at = datetime.now(timezone.utc)
                    bulk_job.completed_projects += 1
                    bulk_job.total_tokens += int(deep_out.total_tokens or 0)
                    bulk_job.heartbeat_at = datetime.now(timezone.utc)
                    db.commit()
                except OpenAIResearchError as exc:
                    cat_err, retryable_err, safe_msg = classify_research_error(exc)
                    retryable_failure_seen = retryable_failure_seen or retryable_err
                    b_cost = estimate_openai_cost_usd(
                        exc.input_tokens, exc.output_tokens, settings=self.settings
                    )
                    in_tokens_list.append(exc.input_tokens)
                    out_tokens_list.append(exc.output_tokens)
                    tot_tokens_list.append(exc.total_tokens)
                    if exc.total_tokens:
                        exec_tokens_used += exc.total_tokens
                    if b_cost is not None:
                        exec_spent_usd += b_cost

                    req_st = (
                        BudgetRequestStatus.INCOMPLETE
                        if "incomplete" in cat_err or "truncated" in cat_err
                        else BudgetRequestStatus.FAILED
                    )
                    record_budget_usage(
                        db,
                        operation_type="project_deep_research",
                        request_status=req_st,
                        execution_id=execution.id,
                        research_run_id=run.id,
                        model_name=self.settings.openai_model,
                        input_tokens=exc.input_tokens,
                        output_tokens=exc.output_tokens,
                        total_tokens=exc.total_tokens,
                        actual_cost_usd=b_cost,
                        usd_to_inr_rate=schedule.usd_to_inr_rate,
                        notes=f"Project #{proj.id} failed ({cat_err})",
                    )
                    item.status = BulkJobItemStatus.FAILED.value
                    item.last_error = safe_msg[:1000]
                    item.completed_at = datetime.now(timezone.utc)
                    bulk_job.failed_projects += 1
                    batch_errors.append(f"Project #{proj.id} ({cat_err}): {safe_msg}")
                    db.commit()
                except Exception as exc:
                    db.rollback()
                    item = db.get(BulkResearchJobItem, item.id) or item
                    item.status = BulkJobItemStatus.FAILED.value
                    item.last_error = f"{type(exc).__name__}: {str(exc)[:300]}"
                    item.completed_at = datetime.now(timezone.utc)
                    bulk_job.failed_projects += 1
                    batch_errors.append(f"Project #{item.project_id} DB error rolled back: {item.last_error}")
                    db.commit()

            bulk_job.completed_at = datetime.now(timezone.utc)
            if stopped_for_budget or bulk_job.failed_projects:
                bulk_job.status = (
                    BulkJobStatus.COMPLETED_WITH_ERRORS.value
                    if bulk_job.completed_projects > 0
                    else BulkJobStatus.FAILED.value
                )
            else:
                bulk_job.status = BulkJobStatus.COMPLETED.value

        # Finalize ResearchRun & AutomationExecution counts accurately
        total_in = _sum_optional_ints(in_tokens_list)
        total_out = _sum_optional_ints(out_tokens_list)
        total_tok = _sum_optional_ints(tot_tokens_list)
        final_cost_usd = estimate_openai_cost_usd(total_in, total_out, settings=self.settings)
        final_cost_inr: Optional[Decimal] = None
        if final_cost_usd is not None and schedule.usd_to_inr_rate is not None:
            final_cost_inr = (final_cost_usd * Decimal(schedule.usd_to_inr_rate)).quantize(
                Decimal("0.01")
            )

        run.projects_created = created_count
        run.projects_updated = updated_count
        run.duplicates_skipped = dup_count
        run.new_facts_found = new_facts_total
        run.facts_updated = facts_updated_total
        run.conflicting_claims_count = conflicts_count
        run.input_tokens = total_in
        run.output_tokens = total_out
        run.total_tokens = total_tok
        run.estimated_cost_usd = final_cost_usd
        run.completed_at = datetime.now(timezone.utc)

        execution.projects_created = created_count
        execution.projects_updated = updated_count
        execution.duplicates_skipped = dup_count
        execution.sources_collected = sources_count
        execution.input_tokens = total_in
        execution.output_tokens = total_out
        execution.total_tokens = total_tok
        execution.actual_cost_usd = final_cost_usd
        execution.actual_cost_inr = final_cost_inr
        execution.completed_at = datetime.now(timezone.utc)
        execution.heartbeat_at = execution.completed_at

        if stopped_reason and "cancelled" in stopped_reason.lower():
            execution.status = AutomationExecutionStatus.CANCELLED.value
            execution.error_category = "cancelled"
            execution.error_message = stopped_reason
            run.status = ResearchRunStatus.FAILED.value
            run.error_message = stopped_reason
        elif stopped_for_budget:
            execution.status = AutomationExecutionStatus.BUDGET_EXHAUSTED.value
            execution.budget_exhausted = True
            execution.budget_stop_reason = stopped_reason
            execution.error_category = "budget_exhausted"
            execution.error_message = stopped_reason
            run.status = (
                ResearchRunStatus.COMPLETED_WITH_ERRORS.value
                if (created_count or updated_count)
                else ResearchRunStatus.FAILED.value
            )
            run.error_message = stopped_reason
        elif stopped_reason and "timeout" in stopped_reason.lower():
            execution.status = AutomationExecutionStatus.FAILED.value
            execution.error_category = "execution_timeout"
            execution.error_message = stopped_reason
            run.status = ResearchRunStatus.FAILED.value
            run.error_message = stopped_reason
        elif batch_errors:
            had_partial_success = (created_count + updated_count) > 0
            execution.status = (
                AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value
                if had_partial_success
                else AutomationExecutionStatus.FAILED.value
            )
            execution.error_category = "partial_research_failure" if had_partial_success else "research_failure"
            execution.error_message = "; ".join(batch_errors)[:1500]
            if retryable_failure_seen and execution.retry_count < execution.max_retries:
                from datetime import timedelta

                delay = compute_exponential_backoff_seconds(
                    execution.retry_count,
                    base_seconds=self.settings.automation_retry_backoff_seconds,
                )
                execution.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
            run.status = (
                ResearchRunStatus.COMPLETED_WITH_ERRORS.value
                if had_partial_success
                else ResearchRunStatus.FAILED.value
            )
            run.error_message = execution.error_message
        else:
            execution.status = AutomationExecutionStatus.COMPLETED.value
            run.status = ResearchRunStatus.COMPLETED.value

        db_step_status = (
            AutomationStepStatus.FAILED.value
            if execution.status == AutomationExecutionStatus.FAILED.value and (created_count + updated_count) == 0
            else AutomationStepStatus.COMPLETED.value
        )
        _set_step_state(
            db,
            execution,
            AutomationStage.DATABASE_UPDATE.value,
            db_step_status,
            attempt_delta=1,
            details={
                "projects_discovered": execution.projects_discovered,
                "projects_created": created_count,
                "projects_updated": updated_count,
                "duplicates_skipped": dup_count,
                "sources_collected": sources_count,
                "conflicts_preserved": conflicts_count,
            },
            error_message=execution.error_message,
        )

        # Preserve downstream stages cleanly deferred for Phase 6.3 / 6.4
        for deferred_stage in (
            AutomationStage.REPORT_GENERATION.value,
            AutomationStage.CONSOLIDATED_REPORT.value,
            AutomationStage.EMAIL_DELIVERY.value,
        ):
            _set_step_state(
                db,
                execution,
                deferred_stage,
                AutomationStepStatus.DEFERRED_NEXT_PHASE.value,
                details={"awaiting_phase": "6.3_or_6.4"},
            )

        execution.execution_summary = {
            **(execution.execution_summary or {}),
            "phase": "6.2_research_runner",
            "projects_discovered": execution.projects_discovered,
            "projects_created": created_count,
            "projects_updated": updated_count,
            "duplicates_skipped": dup_count,
            "sources_collected": sources_count,
            "conflicts_preserved": conflicts_count,
            "research_run_id": run.id,
            "bulk_job_id": execution.bulk_job_id,
            "reports_generated": 0,
            "email_delivery": "deferred_to_phase_6_4",
        }
        db.commit()
        return db.scalar(
            select(AutomationExecution)
            .where(AutomationExecution.id == execution.id)
            .options(
                selectinload(AutomationExecution.steps),
                selectinload(AutomationExecution.email_deliveries),
            )
        ) or execution

    def retry_failed_research(
        self,
        db: Session,
        *,
        execution_id: int,
    ) -> AutomationExecution:
        """Safely retry ONLY failed research tasks for an execution, respecting retry limits & idempotency."""
        execution = db.scalar(
            select(AutomationExecution)
            .where(AutomationExecution.id == execution_id)
            .options(
                selectinload(AutomationExecution.steps),
                selectinload(AutomationExecution.email_deliveries),
                selectinload(AutomationExecution.project_report_links),
                selectinload(AutomationExecution.consolidated_report),
            )
        )
        if not execution:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Automation execution #{execution_id} not found.",
            )

        if execution.status in (
            AutomationExecutionStatus.CANCELLED.value,
            AutomationExecutionStatus.RUNNING.value,
            AutomationExecutionStatus.QUEUED.value,
            AutomationExecutionStatus.SCHEDULED.value,
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Execution #{execution_id} is '{execution.status}' and cannot retry research.",
            )
        if execution.astra_requests_used >= 1 or bool(
            (execution.execution_summary or {}).get("single_request_mode")
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Execution #{execution_id} already used its single Astra request allocation "
                    f"({execution.astra_requests_used}/1). Phase 6.7 prohibits paid retries."
                ),
            )
        if execution.budget_exhausted or execution.status == AutomationExecutionStatus.BUDGET_EXHAUSTED.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Execution stopped due to budget exhaustion; increase ceilings before retrying.",
            )
        if execution.retry_count >= execution.max_retries:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Retry limit reached for execution #{execution_id} "
                    f"({execution.retry_count}/{execution.max_retries})."
                ),
            )

        disc_step = _get_step(execution, AutomationStage.DISCOVERY.value)
        db_step = _get_step(execution, AutomationStage.DATABASE_UPDATE.value)

        failed_items: list[BulkResearchJobItem] = []
        bulk_job: Optional[BulkResearchJob] = None
        if execution.bulk_job_id is not None:
            bulk_job = db.get(BulkResearchJob, execution.bulk_job_id)
            if bulk_job is not None:
                failed_items = list(
                    db.scalars(
                        select(BulkResearchJobItem)
                        .where(
                            BulkResearchJobItem.bulk_job_id == bulk_job.id,
                            BulkResearchJobItem.status.in_(
                                [
                                    BulkJobItemStatus.FAILED.value,
                                    BulkJobItemStatus.PENDING.value,
                                    BulkJobItemStatus.RUNNING.value,
                                ]
                            ),
                        )
                        .order_by(BulkResearchJobItem.id.asc())
                    ).all()
                )

        needs_discovery_retry = bool(
            disc_step and disc_step.status == AutomationStepStatus.FAILED.value
        )
        needs_db_retry = bool(
            failed_items
            or (db_step and db_step.status == AutomationStepStatus.FAILED.value and not execution.bulk_job_id)
        )
        if not needs_discovery_retry and not needs_db_retry:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Execution #{execution_id} has no failed research tasks to retry; "
                    "completed steps are not repeated."
                ),
            )

        if not self.settings.openai_configured:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="OPENAI_API_KEY is not configured on backend.",
            )

        schedule = get_or_init_schedule(db, workflow_key=execution.workflow_key, settings=self.settings)
        allowed, stop_reason, _ = check_budget_before_execution(
            db, schedule=schedule, settings=self.settings
        )
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=stop_reason or "Monthly/execution API budget ceiling exhausted.",
            )

        execution.retry_count += 1
        execution.next_retry_at = None
        execution.heartbeat_at = datetime.now(timezone.utc)
        db.commit()

        # Case A: If discovery stage failed completely and nothing succeeded yet, run scoped plan cleanly
        if needs_discovery_retry and not failed_items:
            plan_meta = (execution.execution_summary or {}).get("research_plan") or {}
            cats = plan_meta.get("categories") if isinstance(plan_meta, dict) else None
            return self.execute_plan_for_execution(
                db,
                execution=execution,
                schedule=schedule,
                categories=cats,
                include_discovery=True,
                include_existing_updates=bool(
                    plan_meta.get("include_existing_updates", False)
                    if isinstance(plan_meta, dict)
                    else False
                ),
            )

        # Case B: Targeted retry of ONLY failed BulkResearchJobItem rows (never repeats completed items)
        client = self._build_openai_client()
        deep_agent = DeepProjectResearchAgent(client=client, settings=self.settings)
        enrich_svc = ProjectEnrichmentService()
        monitored_names = [
            loc.name
            for loc in db.scalars(
                select(MonitoredLocation)
                .where(MonitoredLocation.is_active.is_(True))
                .order_by(MonitoredLocation.priority.asc(), MonitoredLocation.name.asc())
            ).all()
        ]
        run = db.get(ResearchRun, execution.research_run_id) if execution.research_run_id else None

        retry_errors: list[str] = []
        new_in: list[Optional[int]] = []
        new_out: list[Optional[int]] = []
        new_tot: list[Optional[int]] = []
        extra_spent_usd = Decimal("0")
        added_updates = 0
        added_sources = 0
        added_conflicts = 0

        for item in failed_items:
            halt = self._check_budget_and_halt_status(
                db,
                execution=execution,
                schedule=schedule,
                exec_spent_usd=extra_spent_usd,
                exec_tokens_used=sum(t for t in new_tot if t is not None),
                operation_label=f"retry project #{item.project_id}",
            )
            if halt:
                retry_errors.append(halt)
                break

            proj = db.scalar(
                select(InfrastructureProject)
                .where(InfrastructureProject.id == item.project_id)
                .options(
                    selectinload(InfrastructureProject.sources),
                    selectinload(InfrastructureProject.evidence_claims),
                )
            )
            if proj is None:
                item.status = BulkJobItemStatus.SKIPPED.value
                if bulk_job:
                    bulk_job.failed_projects = max(0, bulk_job.failed_projects - 1)
                    bulk_job.skipped_projects += 1
                db.commit()
                continue

            was_failed = item.status == BulkJobItemStatus.FAILED.value
            item.status = BulkJobItemStatus.RUNNING.value
            item.attempt_count += 1
            item.started_at = datetime.now(timezone.utc)
            db.commit()

            try:
                deep_out = deep_agent.research_project(
                    proj,
                    existing_sources=list(proj.sources),
                    existing_claims=list(proj.evidence_claims),
                    monitored_location_names=monitored_names,
                    max_output_tokens=self.settings.deep_research_max_output_tokens,
                    max_tool_calls=self.settings.deep_research_max_tool_calls,
                    allow_retries=False,
                )
                new_in.append(deep_out.input_tokens)
                new_out.append(deep_out.output_tokens)
                new_tot.append(deep_out.total_tokens)
                if deep_out.estimated_cost_usd is not None:
                    extra_spent_usd += deep_out.estimated_cost_usd

                record_budget_usage(
                    db,
                    operation_type="project_deep_research_retry",
                    request_status=BudgetRequestStatus.SUCCEEDED,
                    execution_id=execution.id,
                    research_run_id=execution.research_run_id,
                    model_name=deep_out.model_used or self.settings.openai_model,
                    input_tokens=deep_out.input_tokens,
                    output_tokens=deep_out.output_tokens,
                    total_tokens=deep_out.total_tokens,
                    actual_cost_usd=deep_out.estimated_cost_usd,
                    usd_to_inr_rate=schedule.usd_to_inr_rate,
                    notes=f"Retry project #{proj.id} (exec retry #{execution.retry_count})",
                )

                with db.begin_nested():
                    enr = enrich_svc.apply_deep_research(
                        db,
                        project=proj,
                        deep_output=deep_out,
                        research_run_id=execution.research_run_id,
                    )
                    added_sources += enr.new_sources_added
                    added_conflicts += enr.conflicting_claims_count
                    if enr.new_sources_added or enr.facts_updated or enr.new_facts_found:
                        added_updates += 1

                item.status = BulkJobItemStatus.COMPLETED.value
                item.last_error = None
                item.completed_at = datetime.now(timezone.utc)
                if bulk_job:
                    if was_failed:
                        bulk_job.failed_projects = max(0, bulk_job.failed_projects - 1)
                    bulk_job.completed_projects += 1
                    bulk_job.total_tokens += int(deep_out.total_tokens or 0)
                db.commit()
            except Exception as exc:
                safe_msg = f"{type(exc).__name__}: {str(exc)[:300]}"
                item.status = BulkJobItemStatus.FAILED.value
                item.last_error = safe_msg
                item.completed_at = datetime.now(timezone.utc)
                retry_errors.append(f"Project #{proj.id}: {safe_msg}")
                record_budget_usage(
                    db,
                    operation_type="project_deep_research_retry",
                    request_status=BudgetRequestStatus.FAILED,
                    execution_id=execution.id,
                    research_run_id=execution.research_run_id,
                    model_name=self.settings.openai_model,
                    notes=f"Retry failed project #{proj.id}: {safe_msg[:120]}",
                )
                db.commit()

        add_in = _sum_optional_ints(new_in)
        add_out = _sum_optional_ints(new_out)
        add_tot = _sum_optional_ints(new_tot)
        if add_in is not None:
            execution.input_tokens = (execution.input_tokens or 0) + add_in
        if add_out is not None:
            execution.output_tokens = (execution.output_tokens or 0) + add_out
        if add_tot is not None:
            execution.total_tokens = (execution.total_tokens or 0) + add_tot
        if extra_spent_usd > 0:
            execution.actual_cost_usd = (execution.actual_cost_usd or Decimal("0")) + extra_spent_usd
            if schedule.usd_to_inr_rate is not None:
                execution.actual_cost_inr = (
                    execution.actual_cost_usd * Decimal(schedule.usd_to_inr_rate)
                ).quantize(Decimal("0.01"))

        execution.projects_updated += added_updates
        execution.sources_collected += added_sources
        execution.completed_at = datetime.now(timezone.utc)

        if bulk_job:
            bulk_job.status = (
                BulkJobStatus.COMPLETED.value
                if bulk_job.failed_projects == 0
                else BulkJobStatus.COMPLETED_WITH_ERRORS.value
            )
            bulk_job.completed_at = execution.completed_at

        if retry_errors:
            execution.status = AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value
            execution.error_category = "partial_research_failure"
            execution.error_message = "; ".join(retry_errors)[:1500]
            _set_step_state(
                db,
                execution,
                AutomationStage.DATABASE_UPDATE.value,
                AutomationStepStatus.COMPLETED.value,
                attempt_delta=1,
                error_message=execution.error_message,
            )
        else:
            has_downstream_failures = any(
                lnk.report_status == "failed" for lnk in (execution.project_report_links or [])
            ) or execution.email_delivery_status in (
                EmailDeliveryStatus.FAILED.value,
                EmailDeliveryStatus.PARTIAL_FAILURE.value,
            )
            execution.status = (
                AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value
                if has_downstream_failures
                else AutomationExecutionStatus.COMPLETED.value
            )
            if not has_downstream_failures:
                execution.error_category = None
                execution.error_message = None
            else:
                execution.error_category = "downstream_pending_or_failed"
            _set_step_state(
                db,
                execution,
                AutomationStage.DATABASE_UPDATE.value,
                AutomationStepStatus.COMPLETED.value,
                attempt_delta=1,
                error_message=None,
            )
            if run:
                run.status = ResearchRunStatus.COMPLETED.value
                run.error_message = None

        db.commit()
        return db.scalar(
            select(AutomationExecution)
            .where(AutomationExecution.id == execution.id)
            .options(
                selectinload(AutomationExecution.steps),
                selectinload(AutomationExecution.email_deliveries),
                selectinload(AutomationExecution.project_report_links),
                selectinload(AutomationExecution.consolidated_report),
            )
        ) or execution


def run_execution_in_background(
    execution_id: int,
    *,
    locations: Optional[list[str]] = None,
    categories: Optional[list[str]] = None,
    project_ids: Optional[list[int]] = None,
    stale_days: int = 15,
    include_discovery: bool = True,
    include_existing_updates: bool = True,
    generate_reports: bool = False,
    use_ai_reports: bool = False,
    send_email: bool = True,
    settings: Optional[Settings] = None,
) -> None:
    """Execute Phase 6.7 single-request (or legacy) pipeline safely inside independent worker session."""
    cfg = settings or get_settings()
    with SessionLocal() as db:
        execution = db.scalar(
            select(AutomationExecution)
            .where(AutomationExecution.id == execution_id)
            .options(selectinload(AutomationExecution.steps))
        )
        if not execution:
            return
        schedule = get_or_init_schedule(db, workflow_key=execution.workflow_key, settings=cfg)
        runner = AutomationResearchRunner(session_factory=SessionLocal, settings=cfg)
        if not cfg.single_request_research_enabled:
            execution.status = AutomationExecutionStatus.FAILED.value
            execution.completed_at = datetime.now(timezone.utc)
            execution.error_summary = (
                "Legacy multi-request batch mode is disabled under Phase 8 strict single-request ₹50 budget policy."
            )
            db.commit()
            return
        finished = runner.execute_single_request_cycle(
            db,
            execution=execution,
            schedule=schedule,
            categories=categories,
            monitored_location_names=locations,
        )
        effective_ai_reports = False
        if generate_reports and finished.status in (
            AutomationExecutionStatus.COMPLETED.value,
            AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value,
        ):
            from app.services.automation.report_orchestrator import AutomationReportOrchestrator

            AutomationReportOrchestrator(settings=cfg).generate_reports_for_execution(
                db,
                execution_id=finished.id,
                use_ai=effective_ai_reports,
                auto_send_email=send_email,
            )
