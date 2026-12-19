"""Pydantic schemas for infrastructure research runs, deep research, bulk jobs & Control Centre."""

from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import BulkFilterMode, TriggerType
from app.schemas.project import InfrastructureProjectListItem


class ResearchRunRequest(BaseModel):
    """Payload to start a corridor-level infrastructure research execution."""

    locations: Optional[list[str]] = Field(
        default=None,
        description="Optional subset of monitored locations. Defaults to all active locations.",
    )
    categories: Optional[list[str]] = Field(
        default=None,
        description="Optional infrastructure categories to focus the web search on.",
    )
    trigger_type: TriggerType = Field(default=TriggerType.MANUAL)
    idempotency_key: Optional[str] = Field(
        default=None,
        max_length=128,
        description="Optional key to prevent duplicate runs from retries or n8n webhooks.",
    )
    background: bool = Field(
        default=False,
        description="When true, executes research asynchronously and returns immediately.",
    )


class ResearchRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trigger_type: str
    run_scope: str = "corridor_discovery"
    target_project_id: Optional[int] = None
    bulk_job_id: Optional[int] = None
    bulk_filter: Optional[str] = None
    status: str
    target_locations: Optional[list[str]] = None
    search_queries: Optional[list[str]] = None
    model_used: Optional[str] = None
    projects_discovered: int
    projects_created: int
    projects_updated: int
    duplicates_skipped: int
    new_facts_found: int = 0
    facts_updated: int = 0
    conflicting_claims_count: int = 0
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    estimated_cost_usd: Optional[Decimal] = None
    retry_count: int = 0
    error_message: Optional[str] = None
    error_category: Optional[str] = None
    idempotency_key: Optional[str] = None
    started_at: datetime
    completed_at: Optional[datetime] = None


class LatestResearchResponse(BaseModel):
    latest_run: Optional[ResearchRunRead] = None
    projects: list[InfrastructureProjectListItem] = Field(default_factory=list)


class ProjectDeepResearchRequest(BaseModel):
    """Payload to trigger targeted Deep Research for an existing project."""

    trigger_type: TriggerType = Field(default=TriggerType.MANUAL)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)
    background: bool = Field(default=True)
    allow_concurrent: bool = Field(default=False)
    use_ai_report: bool = Field(default=True)


class ProjectDeepResearchResponse(BaseModel):
    """Response returned when triggering Deep Research for one project."""

    run: ResearchRunRead
    project_id: int
    report_id: Optional[int] = None
    message: str


class BulkResearchCreateRequest(BaseModel):
    """Payload to enqueue a bounded, durable bulk research job."""

    trigger_type: TriggerType = Field(default=TriggerType.MANUAL)
    filter_mode: BulkFilterMode = Field(default=BulkFilterMode.INCOMPLETE_INFO)
    project_ids: Optional[list[int]] = Field(
        default=None,
        description="Optional explicit subset of project IDs (overrides filter_mode).",
    )
    concurrency_limit: Optional[int] = Field(default=None, ge=1, le=5)
    max_projects_cap: Optional[int] = Field(default=None, ge=1, le=100)
    max_total_tokens: Optional[int] = Field(default=None, ge=1000)
    stale_days: int = Field(default=15, ge=1, le=90)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)
    start_immediately: bool = Field(
        default=True,
        description="When true, spawns the durable background worker thread immediately.",
    )


class BulkResearchJobItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    bulk_job_id: int
    project_id: int
    research_run_id: Optional[int] = None
    status: str
    attempt_count: int
    max_attempts: int
    last_error: Optional[str] = None
    next_retry_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


class BulkResearchJobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trigger_type: str
    filter_mode: str
    status: str
    concurrency_limit: int
    max_projects_cap: int
    max_total_tokens: Optional[int] = None
    total_projects: int
    completed_projects: int
    failed_projects: int
    skipped_projects: int
    total_tokens: int
    estimated_cost_usd: Optional[Decimal] = None
    model_used: Optional[str] = None
    idempotency_key: Optional[str] = None
    worker_instance_id: Optional[str] = None
    error_summary: Optional[str] = None
    heartbeat_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    paused_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_at: datetime
    items: list[BulkResearchJobItemRead] = Field(default_factory=list)


class CategoryCoverageRead(BaseModel):
    category: str
    total_projects: int
    deep_researched_projects: int
    verified_projects: int
    avg_completeness_score: Optional[float] = None


class LocationCoverageRead(BaseModel):
    location_id: int
    location_name: str
    mapped_projects: int
    deep_researched_projects: int
    direct_scope_count: int


class RecentErrorRead(BaseModel):
    run_id: int
    target_project_id: Optional[int] = None
    run_scope: str
    error_category: str
    error_message: str
    started_at: datetime


class ControlCentreResponse(BaseModel):
    total_projects: int
    projects_researched: int
    projects_requiring_updates: int
    projects_with_incomplete_evidence: int
    newly_discovered_projects: int
    projects_with_conflicting_claims: int
    total_research_runs: int
    successful_runs: int
    failed_runs: int
    running_runs: int
    projects_created_total: int = 0
    projects_updated_total: int = 0
    officially_verified_projects: int = 0
    secondary_supported_projects: int = 0
    evidence_verification_coverage_pct: float = 0.0
    tender_events_count: int = 0
    cancelled_tenders_count: int = 0
    retendered_tenders_count: int = 0
    conflicting_claims_total: int = 0
    missing_sources_projects_count: int = 0
    verification_discrepancy_projects_count: int = 0
    pending_bulk_jobs: int
    active_bulk_jobs: int
    paused_bulk_jobs: int
    completed_bulk_jobs: int
    failed_bulk_jobs: int
    latest_research_at: Optional[datetime] = None
    latest_deep_research_at: Optional[datetime] = None
    latest_bulk_job_at: Optional[datetime] = None
    scheduled_interval_days: int
    schedule_active_verified: bool
    next_advisory_schedule_at: Optional[datetime] = None
    total_input_tokens: Optional[int] = None
    total_output_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    token_usage_available: bool = False
    estimated_cost_usd: Optional[Decimal] = None
    cost_rates_configured: bool
    projects_with_direct_scope: int = 0
    projects_with_unverified_coordinates: int = 0
    chainage_mismatch_projects_count: int = 0
    verified_coordinates_mappings_count: int = 0
    category_coverage: list[CategoryCoverageRead] = Field(default_factory=list)
    location_coverage: list[LocationCoverageRead] = Field(default_factory=list)
    recent_errors: list[RecentErrorRead] = Field(default_factory=list)
    recent_runs: list[ResearchRunRead] = Field(default_factory=list)
    runs_page: int
    runs_total_pages: int
    recent_bulk_jobs: list[BulkResearchJobRead] = Field(default_factory=list)
    jobs_page: int
    jobs_total_pages: int


class N8nReportItemRead(BaseModel):
    project_id: int
    project_name: str
    category: Optional[str] = None
    status: Optional[str] = None
    verification_status: Optional[str] = None
    report_id: int
    version_number: int
    report_title: Optional[str] = None
    confidence_level: str
    confidence_score: Optional[float] = None
    total_tokens: Optional[int] = None
    estimated_cost_usd: Optional[Decimal] = None
    pdf_download_path: str
    created_at: datetime


class N8nReportsSummaryResponse(BaseModel):
    bulk_job_id: Optional[int] = None
    reports_count: int
    reports: list[N8nReportItemRead] = Field(default_factory=list)


class RecoverySummaryResponse(BaseModel):
    recovered_jobs: int
    recovered_items: int
    recovered_runs: int
    extra: dict[str, Any] = Field(default_factory=dict)
