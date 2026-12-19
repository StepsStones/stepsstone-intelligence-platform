"""Phase 6.7 Single-Request Astra Research Engine with strict ₹50/trigger budget enforcement."""

import json
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, get_settings
from app.models.automation import AutomationExecution, AutomationSchedule
from app.models.enums import (
    AutomationExecutionStatus,
    AutomationStage,
    AutomationStepStatus,
    BudgetRequestStatus,
    ClaimVerificationOutcome,
    EmailDeliveryStatus,
    ResearchRunStatus,
    RunScope,
    TenderLifecycleStatus,
    TriggerType,
    VerificationStatus,
)
from app.models.infrastructure import (
    InfrastructureProject,
    InfrastructureSource,
    MonitoredLocation,
    ProjectLocationMapping,
    ResearchRun,
)
from app.models.research_engine import ProjectTender
from app.services.automation.budget_service import (
    _effective_fx_rate,
    calculate_token_and_tool_cost,
    effective_single_execution_budget_inr,
    plan_single_request_budget,
    record_budget_usage,
)
from app.services.intelligence.deduplication import (
    ProjectPersistenceService,
    compute_dedup_fingerprint,
    find_existing_project,
)
from app.services.intelligence.evidence_verification_service import classify_source_tier
from app.services.research.deep_research_orchestrator import classify_research_error
from app.services.research.extraction_validator import validate_extracted_projects
from app.services.research.openai_client import (
    CitedSource,
    OpenAIResearchError,
    OpenAIResponsesClient,
)
from app.services.research.web_research_agent import RawDiscoveredProject

logger = logging.getLogger(__name__)


class SingleRequestProjectItem(BaseModel):
    """Structured per-project discovery/update record returned by the single Astra request."""

    project_name: str
    category: str
    announcing_authority: Optional[str] = None
    official_source_url: Optional[str] = None
    supporting_source_urls: list[str] = Field(default_factory=list)
    source_title: Optional[str] = None
    source_publication_date: Optional[str] = None
    announcement_date: Optional[str] = None
    project_status: str = "proposed"
    tender_status: Optional[str] = None
    estimated_project_cost: Optional[str] = None
    expected_completion_date: Optional[str] = None
    exact_location: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    description: Optional[str] = None
    latest_development: Optional[str] = None
    evidence_verification_level: Optional[str] = None
    direct_impact_locations: list[str] = Field(default_factory=list)
    nearby_corridor_associations: list[str] = Field(default_factory=list)
    estimated_connectivity_impact: Optional[str] = None
    potential_real_estate_impact: Optional[str] = None
    confidence_score: Optional[float] = None
    missing_information: list[str] = Field(default_factory=list)
    matched_existing_project_id: Optional[int] = None
    is_duplicate_finding: bool = False


class LocationCoverageReportItem(BaseModel):
    """Location-level research coverage reported inside the single Astra output."""

    location_name: str
    coverage_status: str = "partial"  # researched | partial | no_new_updates | unverified
    projects_found: int = 0
    notes: Optional[str] = None


class CategoryCoverageReportItem(BaseModel):
    """Category-level research coverage reported inside the single Astra output."""

    category: str
    coverage_status: str = "partial"
    projects_found: int = 0
    notes: Optional[str] = None


class SingleRequestResearchResult(BaseModel):
    """Strict structured JSON schema returned by the single Phase 6.7 Astra call."""

    projects: list[SingleRequestProjectItem] = Field(default_factory=list)
    location_coverage: list[LocationCoverageReportItem] = Field(default_factory=list)
    category_coverage: list[CategoryCoverageReportItem] = Field(default_factory=list)
    new_project_names: list[str] = Field(default_factory=list)
    updated_project_names: list[str] = Field(default_factory=list)
    duplicate_findings: list[str] = Field(default_factory=list)
    conflicting_evidence: list[str] = Field(default_factory=list)
    unverified_findings: list[str] = Field(default_factory=list)
    sources_searched: list[str] = Field(default_factory=list)
    research_limitations: list[str] = Field(default_factory=list)
    coverage_completeness: str = "partial"  # partial | broad_summary


def resolve_research_date_window(
    db: Session,
    *,
    schedule: Optional[AutomationSchedule],
    settings: Optional[Settings] = None,
    now: Optional[datetime] = None,
    exclude_execution_id: Optional[int] = None,
) -> dict[str, Any]:
    """Determine 15-day research date window from last successful execution, explicit initial date, or interval fallback."""
    cfg = settings or get_settings()
    ref_now = now or datetime.now(timezone.utc)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)

    wf_key = schedule.workflow_key if schedule else "infrastructure_15day_cycle"
    stmt = select(AutomationExecution).where(
        AutomationExecution.workflow_key == wf_key,
        AutomationExecution.status.in_(
            [
                AutomationExecutionStatus.COMPLETED.value,
                AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value,
            ]
        ),
        AutomationExecution.completed_at.is_not(None),
    )
    if exclude_execution_id is not None:
        stmt = stmt.where(AutomationExecution.id != exclude_execution_id)

    prev_exec = db.scalar(
        stmt.order_by(desc(AutomationExecution.completed_at), desc(AutomationExecution.id)).limit(1)
    )

    prev_dt: Optional[datetime] = None
    prev_exec_id: Optional[int] = None
    if prev_exec is not None and prev_exec.completed_at is not None:
        prev_dt = prev_exec.completed_at
        prev_exec_id = prev_exec.id
    elif schedule is not None and schedule.last_execution_at is not None:
        prev_dt = schedule.last_execution_at
        prev_exec_id = schedule.last_execution_id

    if prev_dt is not None:
        if prev_dt.tzinfo is None:
            prev_dt = prev_dt.replace(tzinfo=timezone.utc)
        source = "previous_successful_execution"
        start_dt = prev_dt
    elif cfg.single_request_initial_since_date and cfg.single_request_initial_since_date.strip():
        raw_init = cfg.single_request_initial_since_date.strip()
        try:
            parsed = datetime.strptime(raw_init, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            start_dt = parsed
            source = "configured_initial_date"
        except ValueError:
            days = max(1, int(schedule.interval_days if schedule else cfg.automation_schedule_interval_days))
            start_dt = ref_now - timedelta(days=days)
            source = f"interval_fallback_{days}d"
    else:
        days = max(1, int(schedule.interval_days if schedule else cfg.automation_schedule_interval_days))
        start_dt = ref_now - timedelta(days=days)
        source = f"interval_fallback_{days}d"

    return {
        "window_start": start_dt.date().isoformat(),
        "window_end": ref_now.date().isoformat(),
        "window_start_iso": start_dt.isoformat(),
        "window_end_iso": ref_now.isoformat(),
        "source": source,
        "previous_execution_id": prev_exec_id,
    }


def build_single_request_research_prompt(
    *,
    monitored_locations: list[str],
    categories: list[str],
    existing_projects: list[InfrastructureProject],
    max_output_tokens: int,
    max_tool_calls: int,
    budget_cap_inr: Decimal,
    max_existing_projects: int = 45,
    date_window: Optional[dict[str, Any]] = None,
) -> tuple[str, str]:
    """Construct instructions + user prompt for one consolidated Chennai infrastructure research pass."""
    instructions = (
        "You are an official infrastructure intelligence analyst for Chennai Metropolitan Area "
        "real-estate corridors (StepsStone Promoters). Return ONLY evidence-backed infrastructure "
        "findings strictly conforming to the required JSON schema. NEVER fabricate URLs, dates, "
        "costs, tender IDs, progress percentages, or coordinates. Set unavailable fields to null "
        "or list them in missing_information. Prioritize primary official sources (gov.in, nic.in, "
        "tn.gov.in, chennaimetrorail.org, nhai.gov.in, sr.indianrailways.gov.in, tenders.gov.in, "
        "aai.aero, chennaiport.gov.in, sipcot.tn.gov.in, elcot.in, tidco.com, pib.gov.in). "
        "Do NOT treat syndicated copies of the same article as independent verification. "
        "Clearly distinguish partial coverage from exhaustive coverage given the single-request constraint."
    )

    existing_lines = [
        f"- #{p.id}: {p.project_name} [{p.category}] | status={p.status} | loc={p.primary_location or 'N/A'} | cost={p.estimated_cost or 'unknown'}"
        for p in existing_projects[: max(0, max_existing_projects)]
    ]
    existing_block = "\n".join(existing_lines) if existing_lines else "None tracked yet."

    window_block = ""
    if date_window:
        window_block = (
            f"RESEARCH DATE WINDOW:\n"
            f"From {date_window['window_start']} to {date_window['window_end']} "
            f"(anchor={date_window['source']})\n\n"
        )

    user_prompt = (
        f"Conduct ONE consolidated web-search research sweep within budget cap INR {budget_cap_inr} "
        f"(limit max_output_tokens={max_output_tokens}, max web_search calls={max_tool_calls}).\n\n"
        f"{window_block}"
        f"MONITORED LOCATIONS (ALL 12):\n{', '.join(monitored_locations)}\n\n"
        f"INFRASTRUCTURE CATEGORIES (ALL {len(categories)}):\n{', '.join(categories)}\n\n"
        "RESEARCH PRIORITIES:\n"
        "- New infrastructure announcements and government-approved projects\n"
        "- Projects entering tender stage, tender awards, work orders, cancellations, delays, revisions\n"
        "- Construction commencement and ongoing progress updates\n"
        "- Metro, suburban rail, national/state highways, flyovers, bridges, airports, ports, SIPCOT/IT parks, water/drainage\n\n"
        "EXISTING DATABASE PROJECTS TO REFRESH IF MATERIAL UPDATES EXIST:\n"
        f"{existing_block}\n\n"
        "For every project return source URLs, publication date, project & tender status, location impact "
        "(direct vs nearby corridor), connectivity & real-estate impact, confidence score, and missing_information. "
        "Also populate location_coverage across all 12 locations, category_coverage across all 13 categories, "
        "duplicate_findings, conflicting_evidence, unverified_findings, sources_searched, and honest research_limitations."
    )
    return instructions, user_prompt


def recover_partial_projects_from_text(raw_text: Optional[str]) -> list[SingleRequestProjectItem]:
    """Safely parse complete project objects from truncated/malformed JSON without calling Astra again."""
    if not raw_text or not raw_text.strip():
        return []

    # First try full JSON dict extraction if outer text has prose framing
    stripped = raw_text.strip()
    start_idx = stripped.find("{")
    if start_idx == -1:
        return []
    candidate = stripped[start_idx:]
    try:
        full_obj = SingleRequestResearchResult.model_validate_json(candidate)
        return list(full_obj.projects)
    except (ValidationError, ValueError, json.JSONDecodeError):
        pass

    # Incremental brace scan inside "projects": [ ... ]
    proj_key_idx = candidate.find('"projects"')
    if proj_key_idx == -1:
        return []
    arr_start = candidate.find("[", proj_key_idx)
    if arr_start == -1:
        return []

    recovered: list[SingleRequestProjectItem] = []
    depth = 0
    in_string = False
    escaped = False
    obj_start: Optional[int] = None

    for idx in range(arr_start + 1, len(candidate)):
        ch = candidate[idx]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue

        if ch == '"':
            in_string = True
            continue
        if ch == "{":
            if depth == 0:
                obj_start = idx
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and obj_start is not None:
                    snippet = candidate[obj_start : idx + 1]
                    try:
                        item = SingleRequestProjectItem.model_validate_json(snippet)
                        if item.project_name.strip():
                            recovered.append(item)
                    except (ValidationError, ValueError, json.JSONDecodeError):
                        pass
                    obj_start = None
        elif ch == "]" and depth == 0:
            break

    return recovered


def _valid_chennai_coord(lat: Optional[float], lon: Optional[float]) -> bool:
    if lat is None or lon is None:
        return False
    return 12.4 <= lat <= 13.6 and 79.4 <= lon <= 80.7


def _map_to_raw_discovered(item: SingleRequestProjectItem) -> Optional[RawDiscoveredProject]:
    src_url = (item.official_source_url or "").strip()
    if not src_url and item.supporting_source_urls:
        src_url = item.supporting_source_urls[0].strip()
    if not src_url:
        return None

    primary_loc = (
        item.exact_location
        or (item.direct_impact_locations[0] if item.direct_impact_locations else None)
    )
    desc_parts = [p.strip() for p in (item.description, item.latest_development) if p and p.strip()]
    evidence_txt = item.latest_development or item.description
    is_off = False
    if item.official_source_url:
        _, _, _, is_off, _ = classify_source_tier(item.official_source_url)

    return RawDiscoveredProject(
        project_name=item.project_name.strip(),
        category=item.category,
        description=" ".join(desc_parts) if desc_parts else None,
        announcing_authority=item.announcing_authority,
        announcement_date=item.announcement_date,
        expected_completion_date=item.expected_completion_date,
        status=item.project_status,
        estimated_cost=item.estimated_project_cost,
        relevant_location=primary_loc,
        nearby_growth_corridors=list(item.nearby_corridor_associations),
        source_title=item.source_title or item.project_name.strip(),
        source_url=src_url,
        published_date=item.source_publication_date,
        supporting_evidence=evidence_txt,
        is_verified_source=is_off,
    )


def _attach_supporting_urls_and_metadata(
    db: Session,
    *,
    project: InfrastructureProject,
    item: SingleRequestProjectItem,
    research_run_id: int,
) -> int:
    """Attach supporting URLs, validated coordinates, and independent tender status safely."""
    added_sources = 0
    existing_urls = {
        u
        for u in db.scalars(
            select(InfrastructureSource.source_url).where(
                InfrastructureSource.project_id == project.id
            )
        ).all()
        if u
    }
    for url in item.supporting_source_urls:
        clean = (url or "").strip()
        if not clean or clean in existing_urls:
            continue
        parsed = urlparse(clean)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            continue
        domain = parsed.netloc.lower().removeprefix("www.")
        if any(bad in domain for bad in ("example.com", "example.org", "localhost")):
            continue
        src_type, ver_status, tier, is_off, _ = classify_source_tier(clean)
        db.add(
            InfrastructureSource(
                project_id=project.id,
                research_run_id=research_run_id,
                source_title=item.source_title or f"Supporting source ({domain})",
                source_url=clean,
                source_domain=domain,
                source_type=src_type,
                source_tier=tier,
                is_official=is_off,
                verification_status=ver_status,
            )
        )
        existing_urls.add(clean)
        added_sources += 1

    if item.potential_real_estate_impact and not project.real_estate_impact:
        project.real_estate_impact = item.potential_real_estate_impact[:4000]
    if item.estimated_connectivity_impact and not project.connectivity_benefits:
        project.connectivity_benefits = item.estimated_connectivity_impact[:4000]

    # Store tender status independently of project status without inventing tender IDs
    if item.tender_status:
        t_clean = item.tender_status.strip().lower()
        t_map = {
            "not published": TenderLifecycleStatus.NOT_PUBLISHED.value,
            "published": TenderLifecycleStatus.PUBLISHED.value,
            "corrigendum issued": TenderLifecycleStatus.CORRIGENDUM_ISSUED.value,
            "bid submission closed": TenderLifecycleStatus.BID_SUBMISSION_CLOSED.value,
            "under evaluation": TenderLifecycleStatus.UNDER_EVALUATION.value,
            "awarded": TenderLifecycleStatus.AWARDED.value,
            "cancelled": TenderLifecycleStatus.CANCELLED.value,
            "annulled": TenderLifecycleStatus.ANNULLED.value,
            "re-tendered": TenderLifecycleStatus.RE_TENDERED.value,
        }
        mapped_t = t_map.get(t_clean)
        if mapped_t and mapped_t != TenderLifecycleStatus.NOT_PUBLISHED.value:
            existing_tender = db.scalar(
                select(ProjectTender).where(ProjectTender.project_id == project.id).limit(1)
            )
            if existing_tender is None:
                db.add(
                    ProjectTender(
                        project_id=project.id,
                        issuing_authority=item.announcing_authority or project.announcing_authority,
                        tender_title=project.project_name,
                        tender_status=mapped_t,
                        source_evidence_url=item.official_source_url,
                        verification_outcome=(
                            ClaimVerificationOutcome.OFFICIALLY_VERIFIED.value
                            if item.official_source_url
                            else ClaimVerificationOutcome.SINGLE_SECONDARY_REPORT.value
                        ),
                    )
                )

    # Record impact classification & validated Chennai coords on location mappings
    loc_rows = list(
        db.scalars(
            select(ProjectLocationMapping)
            .where(ProjectLocationMapping.project_id == project.id)
            .options(selectinload(ProjectLocationMapping.location))
        ).all()
    )
    coords_valid = _valid_chennai_coord(item.latitude, item.longitude)
    has_official_url = bool(item.official_source_url and classify_source_tier(item.official_source_url)[3])
    direct_set = {name.strip().lower() for name in item.direct_impact_locations if name.strip()}
    for m in loc_rows:
        loc_name = m.location.name.lower() if m.location else ""
        if loc_name in direct_set and m.impact_classification != "Direct Scope":
            m.impact_classification = "Direct Scope"
            m.relevance_type = "direct"
        if coords_valid and (loc_name in direct_set or m.relevance_type == "direct"):
            if has_official_url:
                m.coordinates_verified = True
            coord_note = f"Coords ({item.latitude:.5f}, {item.longitude:.5f})"
            if not m.evidence_basis:
                m.evidence_basis = coord_note
            elif "Coords (" not in m.evidence_basis:
                m.evidence_basis = f"{m.evidence_basis}; {coord_note}"[:500]

    db.flush()
    return added_sources


class SingleRequestResearchEngine:
    """Executes one consolidated GPT-6.2 Astra request inside strict ₹50/trigger budget controls."""

    def __init__(
        self,
        *,
        settings: Optional[Settings] = None,
        openai_client_factory: Optional[Callable[[], OpenAIResponsesClient]] = None,
    ):
        self.settings = settings or get_settings()
        self.openai_client_factory = openai_client_factory

    def _build_client(self) -> OpenAIResponsesClient:
        if self.openai_client_factory is not None:
            return self.openai_client_factory()
        return OpenAIResponsesClient(settings=self.settings)

    def execute_single_request_cycle(
        self,
        db: Session,
        *,
        execution: AutomationExecution,
        schedule: AutomationSchedule,
        categories: Optional[list[str]] = None,
        monitored_location_names: Optional[list[str]] = None,
    ) -> AutomationExecution:
        """Run preflight INR cap check, execute AT MOST 1 Astra request, persist findings, never retry."""
        from app.services.automation.research_runner import (
            FULL_RESEARCH_CATEGORIES,
            _set_step_state,
        )

        now = datetime.now(timezone.utc)
        # Strict single-request guard: never allow a 2nd Responses API request on the same trigger
        if (execution.astra_requests_used or 0) >= 1:
            msg = (
                f"Execution #{execution.id} already consumed {execution.astra_requests_used} Astra request; "
                "Phase 8 strictly forbids a 2nd Responses API request per trigger."
            )
            execution.status = AutomationExecutionStatus.FAILED.value
            execution.error_category = "single_request_limit_reached"
            execution.error_message = msg
            execution.completed_at = now
            db.commit()
            return execution

        execution.max_retries = 0
        execution.retry_count = 0
        date_window = resolve_research_date_window(
            db,
            schedule=schedule,
            settings=self.settings,
            now=now,
            exclude_execution_id=execution.id,
        )

        locs = monitored_location_names or list(
            db.scalars(
                select(MonitoredLocation.name)
                .where(MonitoredLocation.is_active.is_(True))
                .order_by(MonitoredLocation.priority.asc(), MonitoredLocation.name.asc())
            ).all()
        )
        cats = [c.strip() for c in categories if c and c.strip()] if categories else list(FULL_RESEARCH_CATEGORIES)
        existing_projects = list(
            db.scalars(
                select(InfrastructureProject).order_by(InfrastructureProject.id.asc())
            ).all()
        )

        exec_cap_inr = effective_single_execution_budget_inr(schedule, self.settings)
        execution.budget_cap_inr = exec_cap_inr

        # STRICT PREFLIGHT TOKEN & COST PLANNING:
        # Compute complete transmitted input tokens (instructions + user_prompt + JSON schema +
        # web-search snippet reserve), output+reasoning tokens (not double-counted), and web-search tool calls.
        # Compact existing-project context if needed so total worst-case cost stays safely <= ₹45 INR.
        budget_plan: dict[str, Any] = {}
        instructions = ""
        user_prompt = ""
        chosen_cap = 45
        for proj_cap in (45, 15, 5, 0):
            cand_inst, cand_prompt = build_single_request_research_prompt(
                monitored_locations=locs,
                categories=cats,
                existing_projects=existing_projects,
                max_output_tokens=self.settings.single_request_max_output_tokens,
                max_tool_calls=self.settings.single_request_max_tool_calls,
                budget_cap_inr=exec_cap_inr,
                max_existing_projects=proj_cap,
                date_window=date_window,
            )
            cand_plan = plan_single_request_budget(
                db,
                schedule=schedule,
                trigger_category=execution.trigger_category,
                instructions=cand_inst,
                user_prompt=cand_prompt,
                response_schema=SingleRequestResearchResult,
                settings=self.settings,
            )
            budget_plan = cand_plan
            instructions = cand_inst
            user_prompt = cand_prompt
            chosen_cap = proj_cap
            if cand_plan.get("allowed"):
                break

        if budget_plan.get("allowed"):
            final_out = int(budget_plan["output_token_limit"])
            final_ws = int(budget_plan["web_search_call_limit"])
            if (
                final_out != self.settings.single_request_max_output_tokens
                or final_ws != self.settings.single_request_max_tool_calls
            ):
                instructions, user_prompt = build_single_request_research_prompt(
                    monitored_locations=locs,
                    categories=cats,
                    existing_projects=existing_projects,
                    max_output_tokens=final_out,
                    max_tool_calls=final_ws,
                    budget_cap_inr=exec_cap_inr,
                    max_existing_projects=chosen_cap,
                    date_window=date_window,
                )
            budget_plan["compacted_existing_projects_limit"] = chosen_cap
            if chosen_cap < len(existing_projects[:45]):
                budget_plan["scope_adjusted"] = True

        # Ensure Module 1 ResearchRun audit record exists
        run = ResearchRun(
            trigger_type=(
                TriggerType.N8N_WEBHOOK.value
                if execution.trigger_source == "n8n_scheduler"
                else TriggerType.MANUAL.value
            ),
            run_scope=RunScope.SCHEDULED_CYCLE.value,
            status=ResearchRunStatus.RUNNING.value,
            target_locations=locs,
            model_used=budget_plan.get("model_name") or self.settings.openai_model,
            search_queries=[f"single_request_12loc_13cat ({len(locs)} locs, {len(cats)} cats)"],
            idempotency_key=f"auto-run-{execution.execution_uid}",
        )
        db.add(run)
        db.flush()
        execution.research_run_id = run.id
        execution.model_name = budget_plan.get("model_name") or self.settings.openai_model
        execution.input_token_limit = budget_plan.get("input_token_limit")
        execution.output_token_limit = budget_plan.get("output_token_limit")
        execution.web_search_call_limit = budget_plan.get("web_search_call_limit")
        execution.estimated_max_cost_inr = budget_plan.get("estimated_max_inr")
        execution.status = AutomationExecutionStatus.RUNNING.value
        execution.current_stage = AutomationStage.DISCOVERY.value
        execution.heartbeat_at = now
        db.commit()

        allowed = bool(budget_plan.get("allowed"))
        block_reason = budget_plan.get("reason")
        if not allowed:
            execution.astra_requests_used = 0
            execution.status = AutomationExecutionStatus.BUDGET_EXHAUSTED.value
            execution.budget_exhausted = True
            execution.budget_stop_reason = block_reason
            execution.error_category = "budget_exhausted"
            execution.error_message = block_reason
            execution.estimated_cost_usd = budget_plan.get("estimated_max_usd")
            execution.estimated_cost_inr = budget_plan.get("estimated_max_inr")
            execution.cost_is_estimated = True
            execution.completed_at = datetime.now(timezone.utc)
            execution.email_delivery_status = EmailDeliveryStatus.SKIPPED_DISABLED.value
            execution.execution_summary = {
                **(execution.execution_summary or {}),
                "single_request_mode": True,
                "single_request_telemetry": {
                    "trigger_id": execution.execution_uid,
                    "execution_mode": "single_request",
                    "trigger_category": execution.trigger_category,
                    "budget_scope": execution.budget_scope,
                    "model_name": execution.model_name,
                    "hard_budget_inr": str(budget_plan.get("hard_budget_inr", exec_cap_inr)),
                    "safe_ceiling_inr": str(budget_plan.get("safe_target_inr") or "45.00"),
                    "safety_reserve_inr": str(budget_plan.get("safety_reserve_inr", "5.00")),
                    "pricing_configuration_status": budget_plan.get("pricing_configuration_status", "missing_or_zero"),
                    "currency_conversion_status": budget_plan.get("currency_conversion_status", "missing_or_invalid"),
                    "preflight_result": budget_plan.get("preflight_result", "blocked"),
                    "astra_requests_used": 0,
                    "retry_count": 0,
                    "hosted_web_search_max": execution.web_search_call_limit,
                    "input_token_limit": execution.input_token_limit,
                    "output_token_limit": execution.output_token_limit,
                    "web_search_call_limit": execution.web_search_call_limit,
                    "web_search_tool_calls": 0,
                    "input_tokens": None,
                    "output_tokens": None,
                    "reasoning_tokens": None,
                    "total_tokens": None,
                    "estimated_max_cost_inr": (
                        str(execution.estimated_max_cost_inr)
                        if execution.estimated_max_cost_inr is not None
                        else None
                    ),
                    "estimated_max_inr": (
                        str(execution.estimated_max_cost_inr)
                        if execution.estimated_max_cost_inr is not None
                        else None
                    ),
                    "estimated_cost_inr": (
                        str(execution.estimated_cost_inr)
                        if execution.estimated_cost_inr is not None
                        else None
                    ),
                    "actual_reported_cost_inr": None,
                    "budget_cap_inr": str(exec_cap_inr),
                    "safe_target_inr": (
                        str(budget_plan.get("safe_target_inr"))
                        if budget_plan.get("safe_target_inr") is not None
                        else None
                    ),
                    "remaining_execution_budget_inr": str(exec_cap_inr),
                    "budget_stop_reason": block_reason,
                    "final_execution_status": AutomationExecutionStatus.BUDGET_EXHAUSTED.value,
                    "failure_or_block_reason": block_reason,
                    "research_date_window": date_window,
                    "cost_is_estimated": True,
                    "cost_breakdown": {
                        k: str(v) for k, v in (budget_plan.get("cost_breakdown") or {}).items()
                    },
                    "coverage_completeness": "not_started_budget_blocked",
                },
            }
            _set_step_state(
                db,
                execution,
                AutomationStage.DISCOVERY.value,
                AutomationStepStatus.BUDGET_BLOCKED.value,
                error_message=block_reason,
                details={
                    "preflight_plan": {
                        "input_token_limit": execution.input_token_limit,
                        "output_token_limit": execution.output_token_limit,
                        "web_search_call_limit": execution.web_search_call_limit,
                        "estimated_max_inr": str(execution.estimated_max_cost_inr),
                    }
                },
            )
            run.status = ResearchRunStatus.FAILED.value
            run.error_message = block_reason
            run.completed_at = execution.completed_at
            db.commit()

            record_budget_usage(
                db,
                operation_type="single_request_preflight",
                request_status=BudgetRequestStatus.BLOCKED_BUDGET,
                execution_id=execution.id,
                research_run_id=run.id,
                model_name=execution.model_name or self.settings.openai_model,
                trigger_category=execution.trigger_category,
                estimated_cost_usd=budget_plan.get("estimated_max_usd"),
                estimated_cost_inr=budget_plan.get("estimated_max_inr"),
                cost_source="estimated_from_tokens",
                notes=block_reason,
            )
            return execution

        # Mark 1 Astra request strictly BEFORE executing call; allow_retries=False prevents duplicate billing
        _set_step_state(
            db,
            execution,
            AutomationStage.SCHEDULER.value,
            AutomationStepStatus.COMPLETED.value,
            attempt_delta=1,
            details={
                "single_request_mode": True,
                "locations": len(locs),
                "categories": len(cats),
                "input_token_limit": execution.input_token_limit,
                "output_token_limit": execution.output_token_limit,
                "web_search_call_limit": execution.web_search_call_limit,
                "estimated_max_cost_inr": str(execution.estimated_max_cost_inr),
            },
        )
        _set_step_state(
            db,
            execution,
            AutomationStage.DISCOVERY.value,
            AutomationStepStatus.RUNNING.value,
            attempt_delta=1,
        )
        execution.astra_requests_used = 1
        db.commit()

        client = self._build_client()
        parsed_result: Optional[SingleRequestResearchResult] = None
        recovered_items: list[SingleRequestProjectItem] = []
        citations: list[CitedSource] = []
        call_error_cat: Optional[str] = None
        call_error_msg: Optional[str] = None
        in_tok: Optional[int] = None
        out_tok: Optional[int] = None
        reason_tok: Optional[int] = None
        tot_tok: Optional[int] = None
        ws_calls: Optional[int] = None
        reported_usd: Optional[Decimal] = None
        model_used = self.settings.openai_model

        try:
            resp = client.run_structured_web_search(
                instructions=instructions,
                user_prompt=user_prompt,
                response_schema=SingleRequestResearchResult,
                enable_web_search=True,
                max_output_tokens=int(execution.output_token_limit or self.settings.single_request_max_output_tokens),
                max_tool_calls=int(execution.web_search_call_limit or self.settings.single_request_max_tool_calls),
                search_context_size=self.settings.single_request_search_context_size,
                reasoning_effort=self.settings.single_request_reasoning_effort,
                allow_retries=False,
            )
            parsed_result = resp.parsed
            citations = list(resp.citations or [])
            in_tok = resp.input_tokens
            out_tok = resp.output_tokens
            reason_tok = resp.reasoning_tokens
            tot_tok = resp.total_tokens
            ws_calls = resp.web_search_calls
            reported_usd = resp.reported_cost_usd
            model_used = resp.model or model_used
        except OpenAIResearchError as exc:
            call_error_cat, _, call_error_msg = classify_research_error(exc)
            in_tok = exc.input_tokens
            out_tok = exc.output_tokens
            reason_tok = exc.reasoning_tokens
            tot_tok = exc.total_tokens
            ws_calls = exc.web_search_calls
            reported_usd = exc.reported_cost_usd
            model_used = exc.model or model_used
            citations = list(exc.citations or [])
            recovered_items = recover_partial_projects_from_text(exc.raw_text)
        except Exception as exc:
            call_error_cat, _, call_error_msg = classify_research_error(exc)

        fx_rate = _effective_fx_rate(schedule, self.settings)
        cost_calc = calculate_token_and_tool_cost(
            input_tokens=in_tok,
            output_tokens=out_tok,
            reasoning_tokens=reason_tok,
            web_search_calls=ws_calls,
            fx_rate=fx_rate,
            settings=self.settings,
            reported_cost_usd=reported_usd,
        )

        execution.model_name = model_used
        execution.input_tokens = in_tok
        execution.output_tokens = out_tok
        execution.reasoning_tokens = reason_tok
        execution.total_tokens = tot_tok
        execution.web_search_tool_calls = ws_calls
        execution.estimated_cost_usd = cost_calc["estimated_cost_usd"]
        execution.estimated_cost_inr = cost_calc["estimated_cost_inr"]
        execution.actual_cost_usd = cost_calc["actual_reported_cost_usd"]
        execution.actual_cost_inr = cost_calc["actual_reported_cost_inr"]
        execution.cost_is_estimated = cost_calc["cost_is_estimated"]

        req_status = BudgetRequestStatus.SUCCEEDED
        if call_error_cat is not None:
            req_status = (
                BudgetRequestStatus.INCOMPLETE
                if "incomplete" in call_error_cat or "truncated" in call_error_cat
                else BudgetRequestStatus.FAILED
            )

        record_budget_usage(
            db,
            operation_type="single_request_research",
            request_status=req_status,
            execution_id=execution.id,
            research_run_id=run.id,
            model_name=model_used,
            trigger_category=execution.trigger_category,
            input_tokens=in_tok,
            output_tokens=out_tok,
            reasoning_tokens=reason_tok,
            total_tokens=tot_tok,
            web_search_calls=ws_calls,
            estimated_cost_usd=cost_calc["estimated_cost_usd"],
            estimated_cost_inr=cost_calc["estimated_cost_inr"],
            actual_cost_usd=cost_calc["actual_reported_cost_usd"],
            actual_cost_inr=cost_calc["actual_reported_cost_inr"],
            usd_to_inr_rate=fx_rate,
            cost_source=cost_calc["cost_source"],
            notes=(
                f"trigger_id={execution.execution_uid} | mode=single_request | hard_cap_inr={exec_cap_inr} | "
                f"safe_ceiling_inr={budget_plan.get('safe_target_inr')} | pricing={budget_plan.get('pricing_configuration_status')} | "
                f"fx={budget_plan.get('currency_conversion_status')} | preflight={budget_plan.get('preflight_result', 'allowed')} | "
                f"requests=1 | retries=0 | ws_max={execution.web_search_call_limit} | status={req_status.value}"
                + (f" | recovered_partial={len(recovered_items)}" if call_error_cat else "")
            ),
        )

        # If total failure with nothing recoverable, fail cleanly WITHOUT retry
        if parsed_result is None and not recovered_items:
            _set_step_state(
                db,
                execution,
                AutomationStage.DISCOVERY.value,
                AutomationStepStatus.FAILED.value,
                input_tokens=in_tok,
                output_tokens=out_tok,
                total_tokens=tot_tok,
                cost_usd=cost_calc["actual_reported_cost_usd"] or cost_calc["estimated_cost_usd"],
                error_message=call_error_msg,
            )
            _set_step_state(
                db,
                execution,
                AutomationStage.EVIDENCE_VALIDATION.value,
                AutomationStepStatus.SKIPPED.value,
            )
            _set_step_state(
                db,
                execution,
                AutomationStage.DATABASE_UPDATE.value,
                AutomationStepStatus.FAILED.value,
                error_message="No valid project items recovered from Astra response.",
            )
            execution.status = AutomationExecutionStatus.FAILED.value
            execution.error_category = call_error_cat or "single_request_failed"
            execution.error_message = call_error_msg
            execution.completed_at = datetime.now(timezone.utc)
            execution.execution_summary = {
                **(execution.execution_summary or {}),
                "single_request_mode": True,
                "single_request_telemetry": {
                    "trigger_id": execution.execution_uid,
                    "execution_mode": "single_request",
                    "trigger_category": execution.trigger_category,
                    "budget_scope": execution.budget_scope,
                    "model_name": execution.model_name,
                    "hard_budget_inr": str(budget_plan.get("hard_budget_inr", exec_cap_inr)),
                    "safe_ceiling_inr": str(budget_plan.get("safe_target_inr") or "45.00"),
                    "safety_reserve_inr": str(budget_plan.get("safety_reserve_inr", "5.00")),
                    "pricing_configuration_status": budget_plan.get("pricing_configuration_status", "configured"),
                    "currency_conversion_status": budget_plan.get("currency_conversion_status", "configured"),
                    "preflight_result": budget_plan.get("preflight_result", "allowed"),
                    "astra_requests_used": 1,
                    "retry_count": 0,
                    "hosted_web_search_max": execution.web_search_call_limit,
                    "web_search_tool_calls": ws_calls,
                    "input_tokens": in_tok,
                    "output_tokens": out_tok,
                    "reasoning_tokens": reason_tok,
                    "total_tokens": tot_tok,
                    "estimated_max_cost_inr": str(execution.estimated_max_cost_inr) if execution.estimated_max_cost_inr is not None else None,
                    "actual_reported_cost_inr": str(cost_calc["actual_reported_cost_inr"]) if cost_calc["actual_reported_cost_inr"] is not None else None,
                    "final_execution_status": execution.status,
                    "failure_or_block_reason": call_error_msg,
                    "research_date_window": date_window,
                },
            }
            run.status = ResearchRunStatus.FAILED.value
            run.error_message = call_error_msg
            run.completed_at = execution.completed_at
            db.commit()
            return execution

        # Build effective project item list from full structured parse or partial recovery
        items_to_process = (
            list(parsed_result.projects) if parsed_result is not None else recovered_items
        )
        effective_cost_inr = cost_calc["actual_reported_cost_inr"] or cost_calc["estimated_cost_inr"]
        rem_exec_inr = (
            max(Decimal("0.00"), exec_cap_inr - effective_cost_inr).quantize(Decimal("0.01"))
            if effective_cost_inr is not None
            else exec_cap_inr
        )

        _set_step_state(
            db,
            execution,
            AutomationStage.DISCOVERY.value,
            (
                AutomationStepStatus.FAILED.value
                if call_error_cat
                else AutomationStepStatus.COMPLETED.value
            ),
            input_tokens=in_tok,
            output_tokens=out_tok,
            total_tokens=tot_tok,
            cost_usd=cost_calc["actual_reported_cost_usd"] or cost_calc["estimated_cost_usd"],
            details={
                "astra_requests_used": 1,
                "web_search_tool_calls": ws_calls,
                "raw_items_returned": len(items_to_process),
                "partial_recovered": bool(call_error_cat and recovered_items),
            },
            error_message=call_error_msg,
        )

        # Stage 3: Evidence validation (mapping each item via validate_extracted_projects)
        execution.current_stage = AutomationStage.EVIDENCE_VALIDATION.value
        raw_mapped: list[tuple[SingleRequestProjectItem, RawDiscoveredProject]] = []
        skipped_invalid = 0
        for it in items_to_process:
            if it.is_duplicate_finding:
                continue
            mapped = _map_to_raw_discovered(it)
            if mapped is None:
                skipped_invalid += 1
                continue
            raw_mapped.append((it, mapped))

        validation_report = validate_extracted_projects(
            [m for _, m in raw_mapped],
            citations=citations,
        )
        valid_by_url_name = {
            (" ".join(v.project_name.lower().split()), v.source_url): v
            for v in validation_report.valid_projects
        }

        _set_step_state(
            db,
            execution,
            AutomationStage.EVIDENCE_VALIDATION.value,
            AutomationStepStatus.COMPLETED.value,
            attempt_delta=1,
            details={
                "valid_candidates": len(validation_report.valid_projects),
                "rejected_count": validation_report.rejected_count + skipped_invalid,
                "rejection_reasons": validation_report.rejection_reasons,
            },
        )

        # Stage 4: Transactional persistence preserving verified facts & conflicts
        execution.current_stage = AutomationStage.DATABASE_UPDATE.value
        _set_step_state(
            db,
            execution,
            AutomationStage.DATABASE_UPDATE.value,
            AutomationStepStatus.RUNNING.value,
        )
        db.commit()

        from app.services.automation.research_runner import AutomationResearchRunner

        helper_runner = AutomationResearchRunner(settings=self.settings)
        persistence = ProjectPersistenceService(analyzer=None)  # NEVER call Astra for reports

        created_cnt = 0
        updated_cnt = 0
        dup_cnt = sum(1 for it in items_to_process if it.is_duplicate_finding)
        sources_cnt = 0
        persist_errors: list[str] = []
        partial_ver_projects: list[str] = []
        missing_info_items: list[dict[str, Any]] = []

        for orig_item, raw_proj in raw_mapped:
            norm_key = (
                " ".join(raw_proj.project_name.lower().split()),
                raw_proj.source_url,
            )
            candidate = valid_by_url_name.get(norm_key)
            if candidate is None:
                continue
            try:
                with db.begin_nested():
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
                    extra_src = _attach_supporting_urls_and_metadata(
                        db,
                        project=outcome.project,
                        item=orig_item,
                        research_run_id=run.id,
                    )
                    helper_runner._annotate_source_tiers_and_conflicts(
                        db,
                        project=outcome.project,
                        candidate=candidate,
                        action=outcome.action,
                        prev_snapshot=prev_snap,
                        research_run_id=run.id,
                    )
                    sources_cnt += 1 + extra_src
                    if outcome.action == "created":
                        created_cnt += 1
                    elif outcome.action == "updated":
                        updated_cnt += 1
                    else:
                        dup_cnt += 1

                    if outcome.project.verification_status != VerificationStatus.VERIFIED.value:
                        partial_ver_projects.append(outcome.project.project_name)
                    if orig_item.missing_information:
                        missing_info_items.append(
                            {
                                "project_name": outcome.project.project_name,
                                "missing_fields": list(orig_item.missing_information),
                            }
                        )
                db.commit()
            except Exception as exc:
                persist_errors.append(f"{orig_item.project_name[:60]}: {str(exc)[:120]}")
                db.commit()

        # Reconcile coverage summaries cleanly across all 12 locations & 13 categories
        covered_locs = (
            [lc.model_dump() for lc in parsed_result.location_coverage]
            if parsed_result and parsed_result.location_coverage
            else [
                {
                    "location_name": loc,
                    "coverage_status": "partial",
                    "projects_found": sum(
                        1
                        for it in items_to_process
                        if loc.lower()
                        in (
                            (it.exact_location or "").lower()
                            + " "
                            + " ".join(it.direct_impact_locations).lower()
                            + " "
                            + " ".join(it.nearby_corridor_associations).lower()
                        )
                    ),
                    "notes": "Single-request sweep; verify local records independently.",
                }
                for loc in locs
            ]
        )
        covered_cats = (
            [cc.model_dump() for cc in parsed_result.category_coverage]
            if parsed_result and parsed_result.category_coverage
            else [
                {
                    "category": cat,
                    "coverage_status": "partial",
                    "projects_found": sum(
                        1 for it in items_to_process if it.category.lower() == cat.lower()
                    ),
                    "notes": "Single-request sweep; not exhaustive across sub-tenders.",
                }
                for cat in cats
            ]
        )

        # Partial completeness check
        if parsed_result is not None and not call_error_cat:
            coverage_state = (
                parsed_result.coverage_completeness
                if parsed_result.coverage_completeness in ("partial", "broad_summary")
                else "partial"
            )
            # Single Astra request over 12 locations x 13 categories is inherently partial unless confirmed complete
            if len(items_to_process) == 0 or len(partial_ver_projects) > 0:
                coverage_state = "partial"
        else:
            coverage_state = "partial"

        limitations = list(parsed_result.research_limitations) if parsed_result else []
        if call_error_cat:
            limitations.append(
                f"Astra returned incomplete/malformed response ({call_error_cat}); "
                f"{len(recovered_items)} project(s) safely recovered without issuing a retry."
            )
        if not limitations:
            limitations.append(
                "Single Astra request execution covers top developments across 12 locations and 13 categories "
                "within a ₹50 budget ceiling; coverage is inherently partial and omits unindexed local tenders."
            )

        execution.projects_discovered = len(validation_report.valid_projects)
        execution.projects_created = created_cnt
        execution.projects_updated = updated_cnt
        execution.duplicates_skipped = dup_cnt
        execution.sources_collected = sources_cnt
        execution.completed_at = datetime.now(timezone.utc)

        has_partial_err = bool(call_error_cat or persist_errors)
        execution.status = (
            AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value
            if has_partial_err
            else AutomationExecutionStatus.COMPLETED.value
        )
        if call_error_cat:
            execution.error_category = call_error_cat
            execution.error_message = call_error_msg

        execution.execution_summary = {
            **(execution.execution_summary or {}),
            "single_request_mode": True,
            "single_request_telemetry": {
                "trigger_id": execution.execution_uid,
                "execution_mode": "single_request",
                "trigger_category": execution.trigger_category,
                "budget_scope": execution.budget_scope,
                "model_name": execution.model_name,
                "hard_budget_inr": str(budget_plan.get("hard_budget_inr", exec_cap_inr)),
                "safe_ceiling_inr": str(budget_plan.get("safe_target_inr") or "45.00"),
                "safety_reserve_inr": str(budget_plan.get("safety_reserve_inr", "5.00")),
                "pricing_configuration_status": budget_plan.get("pricing_configuration_status", "configured"),
                "currency_conversion_status": budget_plan.get("currency_conversion_status", "configured"),
                "preflight_result": budget_plan.get("preflight_result", "allowed"),
                "astra_requests_used": 1,
                "retry_count": 0,
                "hosted_web_search_max": execution.web_search_call_limit,
                "input_token_limit": execution.input_token_limit,
                "output_token_limit": execution.output_token_limit,
                "web_search_call_limit": execution.web_search_call_limit,
                "web_search_tool_calls": ws_calls,
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "reasoning_tokens": reason_tok,
                "total_tokens": tot_tok,
                "estimated_max_cost_inr": (
                    str(execution.estimated_max_cost_inr)
                    if execution.estimated_max_cost_inr is not None
                    else None
                ),
                "estimated_cost_usd": str(cost_calc["estimated_cost_usd"]) if cost_calc["estimated_cost_usd"] is not None else None,
                "estimated_cost_inr": str(cost_calc["estimated_cost_inr"]) if cost_calc["estimated_cost_inr"] is not None else None,
                "actual_reported_cost_usd": str(cost_calc["actual_reported_cost_usd"]) if cost_calc["actual_reported_cost_usd"] is not None else None,
                "actual_reported_cost_inr": str(cost_calc["actual_reported_cost_inr"]) if cost_calc["actual_reported_cost_inr"] is not None else None,
                "cost_is_estimated": cost_calc["cost_is_estimated"],
                "cost_source": cost_calc["cost_source"],
                "budget_cap_inr": str(exec_cap_inr),
                "safe_target_inr": (
                    str(budget_plan.get("safe_target_inr"))
                    if budget_plan.get("safe_target_inr") is not None
                    else None
                ),
                "remaining_execution_budget_inr": str(rem_exec_inr),
                "budget_stop_reason": execution.budget_stop_reason,
                "final_execution_status": execution.status,
                "failure_or_block_reason": call_error_msg,
                "research_date_window": date_window,
                "scope_adjusted": bool(budget_plan.get("scope_adjusted")),
                "cost_breakdown": {
                    k: str(v) for k, v in (budget_plan.get("cost_breakdown") or {}).items()
                },
                "coverage_completeness": coverage_state,
                "partially_verified_count": len(partial_ver_projects),
                "partially_verified_projects": partial_ver_projects,
                "missing_information": missing_info_items,
            },
            "coverage_report": {
                "monitored_locations_12": covered_locs,
                "categories_13": covered_cats,
                "research_date_window": date_window,
                "conflicting_evidence": list(parsed_result.conflicting_evidence) if parsed_result else [],
                "unverified_findings": list(parsed_result.unverified_findings) if parsed_result else [],
                "sources_searched": list(parsed_result.sources_searched) if parsed_result else [c.url for c in citations],
                "research_limitations": limitations,
            },
        }

        _set_step_state(
            db,
            execution,
            AutomationStage.DATABASE_UPDATE.value,
            AutomationStepStatus.COMPLETED.value,
            attempt_delta=1,
            details={
                "created": created_cnt,
                "updated": updated_cnt,
                "duplicates_skipped": dup_cnt,
                "sources_collected": sources_cnt,
                "partially_verified": len(partial_ver_projects),
                "persist_errors": persist_errors,
            },
        )

        # Keep ResearchRun synchronized
        run.projects_discovered = execution.projects_discovered
        run.projects_created = created_cnt
        run.projects_updated = updated_cnt
        run.duplicates_skipped = dup_cnt
        run.status = (
            ResearchRunStatus.COMPLETED_WITH_ERRORS.value
            if has_partial_err
            else ResearchRunStatus.COMPLETED.value
        )
        run.error_message = call_error_msg
        run.completed_at = execution.completed_at

        schedule.last_execution_at = execution.completed_at
        schedule.last_execution_id = execution.id
        db.commit()

        # Reload with relationships cleanly
        return (
            db.scalar(
                select(AutomationExecution)
                .where(AutomationExecution.id == execution.id)
                .options(
                    selectinload(AutomationExecution.steps),
                    selectinload(AutomationExecution.email_deliveries),
                    selectinload(AutomationExecution.project_report_links),
                    selectinload(AutomationExecution.consolidated_report),
                )
            )
            or execution
        )
