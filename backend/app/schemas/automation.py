"""Pydantic schemas for Phase 6.1 15-day automation foundation, scheduler, and budget APIs."""

from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator


def _redact_api_text(value: Any, info: ValidationInfo) -> Any:
    if isinstance(value, str) and value:
        ctx = info.context if isinstance(info.context, dict) else None
        cfg = ctx.get("settings") if ctx else None
        from app.services.automation.email_service import redact_secrets

        return redact_secrets(value, cfg)
    return value


class AutomationScheduleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    workflow_key: str
    workflow_name: str
    is_enabled: bool
    is_paused: bool
    interval_days: int
    cron_expression: Optional[str] = None
    scheduler_provider: str
    concurrency_limit: int
    max_projects_per_run: int
    monthly_budget_usd: Optional[Decimal] = None
    monthly_budget_inr: Optional[Decimal] = None
    usd_to_inr_rate: Optional[Decimal] = None
    per_execution_budget_usd: Optional[Decimal] = None
    per_execution_max_tokens: Optional[int] = None
    recipient_emails: list[str] = Field(default_factory=list)
    cc_emails: list[str] = Field(default_factory=list)
    n8n_workflow_active_verified: bool
    last_scheduled_at: Optional[datetime] = None
    last_execution_at: Optional[datetime] = None
    next_scheduled_at: Optional[datetime] = None
    last_execution_id: Optional[int] = None
    updated_by: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class AutomationConfigUpdateRequest(BaseModel):
    is_enabled: Optional[bool] = None
    interval_days: Optional[int] = Field(default=None, ge=1, le=90)
    cron_expression: Optional[str] = Field(default=None, max_length=100)
    concurrency_limit: Optional[int] = Field(default=None, ge=1, le=5)
    max_projects_per_run: Optional[int] = Field(default=None, ge=1, le=100)
    monthly_budget_usd: Optional[Decimal] = Field(default=None, ge=0)
    monthly_budget_inr: Optional[Decimal] = Field(default=None, ge=0)
    usd_to_inr_rate: Optional[Decimal] = Field(default=None, gt=0)
    per_execution_budget_usd: Optional[Decimal] = Field(default=None, ge=0)
    per_execution_max_tokens: Optional[int] = Field(default=None, ge=1000)
    recipient_emails: Optional[list[str]] = None
    cc_emails: Optional[list[str]] = None
    n8n_workflow_active_verified: Optional[bool] = None


class BudgetUsageLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    execution_id: Optional[int] = None
    research_run_id: Optional[int] = None
    operation_type: str
    provider: str
    model_name: Optional[str] = None
    request_status: str
    billing_month: str
    trigger_category: str = "automatic"
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    reasoning_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    web_search_calls: Optional[int] = None
    estimated_cost_usd: Optional[Decimal] = None
    estimated_cost_inr: Optional[Decimal] = None
    actual_cost_usd: Optional[Decimal] = None
    actual_cost_inr: Optional[Decimal] = None
    cost_source: str = "estimated_from_tokens"
    notes: Optional[str] = None
    recorded_at: datetime


class PreflightBudgetPreviewRead(BaseModel):
    allowed: bool = False
    reason: Optional[str] = None
    pricing_configured: bool = False
    pricing_configuration_status: str = "missing_or_zero"
    currency_conversion_status: str = "missing_or_invalid"
    model_name: str
    trigger_category: str = "manual"
    execution_budget_cap_inr: Optional[Decimal] = None
    safe_target_inr: Optional[Decimal] = None
    safety_reserve_pct: Decimal = Decimal("0.10")
    input_token_limit: Optional[int] = None
    output_token_limit: Optional[int] = None
    web_search_call_limit: Optional[int] = None
    base_input_tokens: int = 0
    estimated_max_usd: Optional[Decimal] = None
    estimated_max_inr: Optional[Decimal] = None
    cost_breakdown: dict[str, str] = Field(default_factory=dict)
    scope_adjusted: bool = False
    selected_locations_count: int = 0
    schedule_paused: bool = False
    active_execution_in_flight: bool = False
    openai_configured: bool = False


class BudgetSummaryRead(BaseModel):
    billing_month: str
    monthly_budget_usd: Optional[Decimal] = None
    monthly_budget_inr: Optional[Decimal] = None
    per_execution_budget_usd: Optional[Decimal] = None
    usd_to_inr_rate: Optional[Decimal] = None
    spent_usd: Decimal
    spent_inr: Optional[Decimal] = None
    remaining_usd: Optional[Decimal] = None
    remaining_inr: Optional[Decimal] = None
    total_tokens_this_month: int = 0
    tracked_requests_count: int = 0
    succeeded_requests_count: int = 0
    failed_requests_count: int = 0
    incomplete_requests_count: int = 0
    blocked_requests_count: int = 0
    is_budget_exhausted: bool = False
    budget_exhaustion_reason: Optional[str] = None
    cap_limitation_note: str
    single_execution_budget_inr: Optional[Decimal] = None
    automatic_monthly_budget_inr: Optional[Decimal] = None
    automatic_spent_inr: Optional[Decimal] = None
    automatic_remaining_inr: Optional[Decimal] = None
    manual_spent_inr: Optional[Decimal] = None
    manual_requests_count: int = 0
    pricing_configured: bool = False


class AutomationExecutionStepRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    execution_id: int
    step_name: str
    step_order: int
    status: str
    attempt_count: int
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    cost_usd: Optional[Decimal] = None
    details_json: Optional[dict[str, Any]] = None
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    @field_validator("error_message", mode="before")
    @classmethod
    def _sanitize_error_message(cls, v: Any, info: ValidationInfo) -> Any:
        return _redact_api_text(v, info)


class AutomationEmailDeliveryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    execution_id: Optional[int] = None
    delivery_classification: str = "scheduled_automation"
    recipient_email: Optional[str] = None
    recipient_type: str = "to"
    subject: Optional[str] = None
    delivery_status: str
    attempt_count: int
    idempotency_key: Optional[str] = None
    provider_message_id: Optional[str] = None
    attachment_path: Optional[str] = None
    attached_files_json: list[dict[str, Any]] = Field(default_factory=list)
    attachment_total_bytes: Optional[int] = None
    links_fallback_used: bool = False
    report_links_json: list[dict[str, Any]] = Field(default_factory=list)
    provider_response_json: Optional[dict[str, Any]] = None
    error_category: Optional[str] = None
    error_message: Optional[str] = None
    last_attempt_at: Optional[datetime] = None
    next_retry_at: Optional[datetime] = None
    sent_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    @field_validator("error_message", mode="before")
    @classmethod
    def _sanitize_error_message(cls, v: Any, info: ValidationInfo) -> Any:
        return _redact_api_text(v, info)


class EmailReadinessSummaryRead(BaseModel):
    smtp_enabled: bool
    configured: bool
    smtp_host: Optional[str] = None
    smtp_port: int
    security_mode: str
    smtp_auth_configured: bool
    from_email: Optional[str] = None
    from_email_configured: bool
    from_name: str
    configured_to_emails: list[str] = Field(default_factory=list)
    configured_cc_emails: list[str] = Field(default_factory=list)
    configured_recipient_count: int
    configured_cc_count: int
    invalid_recipients_count: int
    max_attachment_bytes: int
    max_individual_attachments: int
    issues: list[str] = Field(default_factory=list)


class AutomationEmailDeliverySummaryResponse(BaseModel):
    execution_id: int
    execution_uid: str
    execution_status: str
    email_delivery_status: str
    email_step_status: str
    configured_recipient_count: int = 0
    configured_cc_count: int = 0
    sent_count: int = 0
    failed_count: int = 0
    pending_count: int = 0
    last_attempt_at: Optional[datetime] = None
    latest_error_message: Optional[str] = None
    consolidated_pdf_attached: bool = False
    links_fallback_used: bool = False
    consolidated_pdf_status: str = "unavailable"
    readiness: EmailReadinessSummaryRead
    deliveries: list[AutomationEmailDeliveryRead] = Field(default_factory=list)


class AutomationEmailHistoryResponse(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[AutomationEmailDeliveryRead] = Field(default_factory=list)


class AutomationTestEmailRequest(BaseModel):
    idempotency_key: Optional[str] = Field(default=None, max_length=128)


class AutomationTestEmailResponse(BaseModel):
    delivery: AutomationEmailDeliveryRead
    duplicate_prevented: bool = False
    pdf_filename: str
    pdf_size_bytes: int
    pdf_sha256: str
    astra_calls_executed: int = 0
    message: str


class AutomationProjectReportLinkRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    execution_id: int
    project_id: int
    ai_analysis_id: Optional[int] = None
    version_number: Optional[int] = None
    report_status: str
    content_digest: Optional[str] = None
    pdf_file_path: Optional[str] = None
    pdf_size_bytes: Optional[int] = None
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class AutomationConsolidatedReportRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    execution_id: int
    research_run_id: Optional[int] = None
    report_title: str
    research_period_label: Optional[str] = None
    executive_summary: str
    report_payload: dict[str, Any] = Field(default_factory=dict)
    projects_covered_count: int = 0
    new_projects_count: int = 0
    updated_projects_count: int = 0
    status_changes_count: int = 0
    conflicts_count: int = 0
    pdf_file_path: Optional[str] = None
    pdf_size_bytes: Optional[int] = None
    generation_status: str
    error_message: Optional[str] = None
    generated_at: datetime
    created_at: datetime
    updated_at: datetime


class AutomationReportGenerateRequest(BaseModel):
    use_ai: bool = Field(
        default=False,
        description="Deterministic grounded report generation when false; GPT-6.2 Astra narrative when true.",
    )
    retry_failed_only: bool = False
    send_email: bool = Field(
        default=True,
        description="Automatically deliver briefing emails after consolidated PDF succeeds when SMTP_ENABLED=true.",
    )


class AutomationReportSummaryResponse(BaseModel):
    execution_id: int
    execution_uid: str
    execution_status: str
    report_generation_step_status: str
    consolidated_report_step_status: str
    reports_generated_count: int = 0
    reports_skipped_unchanged_count: int = 0
    reports_failed_count: int = 0
    consolidated_report: Optional[AutomationConsolidatedReportRead] = None
    consolidated_pdf_download_path: Optional[str] = None
    individual_reports: list[AutomationProjectReportLinkRead] = Field(default_factory=list)


class AutomationExecutionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    execution_uid: str
    workflow_key: str
    trigger_source: str
    trigger_category: str = "automatic"
    budget_scope: str = "automatic_monthly"
    idempotency_key: Optional[str] = None
    status: str
    current_stage: str
    scheduled_for: Optional[datetime] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    heartbeat_at: Optional[datetime] = None
    lock_owner: Optional[str] = None
    timeout_seconds: int
    retry_count: int
    max_retries: int
    next_retry_at: Optional[datetime] = None
    research_run_id: Optional[int] = None
    bulk_job_id: Optional[int] = None
    projects_discovered: int
    projects_created: int
    projects_updated: int
    duplicates_skipped: int
    sources_collected: int
    reports_generated: int
    consolidated_report_pdf_path: Optional[str] = None
    email_delivery_status: str
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    reasoning_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    astra_requests_used: int = 0
    web_search_tool_calls: Optional[int] = None
    model_name: Optional[str] = None
    input_token_limit: Optional[int] = None
    output_token_limit: Optional[int] = None
    web_search_call_limit: Optional[int] = None
    estimated_max_cost_inr: Optional[Decimal] = None
    estimated_cost_usd: Optional[Decimal] = None
    estimated_cost_inr: Optional[Decimal] = None
    actual_cost_usd: Optional[Decimal] = None
    actual_cost_inr: Optional[Decimal] = None
    cost_is_estimated: bool = True
    budget_cap_usd: Optional[Decimal] = None
    budget_cap_inr: Optional[Decimal] = None
    budget_exhausted: bool
    budget_stop_reason: Optional[str] = None
    config_snapshot: Optional[dict[str, Any]] = None
    execution_summary: Optional[dict[str, Any]] = None
    error_category: Optional[str] = None
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    steps: list[AutomationExecutionStepRead] = Field(default_factory=list)
    email_deliveries: list[AutomationEmailDeliveryRead] = Field(default_factory=list)
    project_report_links: list[AutomationProjectReportLinkRead] = Field(default_factory=list)
    consolidated_report: Optional[AutomationConsolidatedReportRead] = None

    @field_validator("error_message", mode="before")
    @classmethod
    def _sanitize_error_message(cls, v: Any, info: ValidationInfo) -> Any:
        return _redact_api_text(v, info)


class ResearchPlanBatchRead(BaseModel):
    batch_index: int
    locations: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    authoritative_organizations: list[str] = Field(default_factory=list)
    preferred_domains: list[str] = Field(default_factory=list)


class ResearchPlanProjectTargetRead(BaseModel):
    project_id: int
    project_name: str
    category: str
    status: str
    completeness_score: Optional[float] = None
    last_deep_research_at: Optional[datetime] = None


class ResearchPlanRead(BaseModel):
    workflow_key: str
    monitored_locations: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    discovery_batches: list[ResearchPlanBatchRead] = Field(default_factory=list)
    existing_project_targets: list[ResearchPlanProjectTargetRead] = Field(default_factory=list)
    include_discovery: bool = True
    include_existing_updates: bool = True
    estimated_paid_operations: int = 0
    generated_at: datetime


class AutomationTriggerRequest(BaseModel):
    execution_uid: Optional[str] = Field(default=None, max_length=64)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)
    scheduled_for: Optional[datetime] = None
    workflow_key: str = Field(default="infrastructure_15day_cycle", max_length=80)
    dry_run: bool = Field(
        default=True,
        description="When true (Phase 6.1 checkpoint), records scheduler checkpoint without invoking Astra discovery/updates.",
    )
    execute_research: bool = Field(
        default=False,
        description="When true (or dry_run=false), runs Phase 6.2 discovery & existing-project research pipeline.",
    )
    include_discovery: bool = True
    include_existing_updates: bool = True
    locations: Optional[list[str]] = None
    categories: Optional[list[str]] = None
    project_ids: Optional[list[int]] = None
    stale_days: int = Field(default=15, ge=1, le=90)
    background: bool = False
    generate_reports: bool = False
    use_ai_reports: bool = False
    send_email: bool = True
    notes: Optional[str] = Field(default=None, max_length=500)


class AutomationTriggerResponse(BaseModel):
    execution: AutomationExecutionRead
    duplicate_prevented: bool = False
    schedule_next_at: Optional[datetime] = None
    message: str


class AutomationStatusResponse(BaseModel):
    schedule: AutomationScheduleRead
    budget: BudgetSummaryRead
    active_execution: Optional[AutomationExecutionRead] = None
    latest_execution: Optional[AutomationExecutionRead] = None
    security_readiness: dict[str, bool] = Field(default_factory=dict)
    email_readiness: Optional[EmailReadinessSummaryRead] = None
    phase_status: str = "phase_6_5_control_dashboard_ready"


class AutomationExecutionListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[AutomationExecutionRead] = Field(default_factory=list)


class AutomationRecoveryResponse(BaseModel):
    recovered_executions: int
    timed_out_executions: int
    recovered_steps: int


class AutomationPauseRequest(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=100)


class AutomationOverviewRead(BaseModel):
    overall_status: str
    current_execution_status: Optional[str] = None
    last_execution_at: Optional[datetime] = None
    next_scheduled_at: Optional[datetime] = None
    next_run_at: Optional[datetime] = None
    scheduling_mode: str = "rolling_interval_utc"
    interval_days: int
    is_enabled: bool
    is_paused: bool
    pause_reason: Optional[str] = None
    total_executions: int = 0
    completed_executions: int = 0
    completed_with_errors_executions: int = 0
    failed_executions: int = 0
    running_executions: int = 0
    cancelled_executions: int = 0


class ConfigurationReadinessItemRead(BaseModel):
    key: str
    label: str
    state: str  # configured | unconfigured | disabled | verified
    detail: str


class HistoricalResearchRunItemRead(BaseModel):
    id: int
    trigger_type: str
    run_scope: str
    status: str
    projects_discovered: int = 0
    projects_created: int = 0
    projects_updated: int = 0
    duplicates_skipped: int = 0
    started_at: datetime
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None
    is_automation_linked: bool = False
    linked_automation_execution_id: Optional[int] = None


class HistoricalResearchSectionRead(BaseModel):
    total_runs: int = 0
    completed_runs: int = 0
    failed_runs: int = 0
    running_runs: int = 0
    projects_discovered_total: int = 0
    projects_created_total: int = 0
    projects_updated_total: int = 0
    runs: list[HistoricalResearchRunItemRead] = Field(default_factory=list)


class LocationCoverageItemRead(BaseModel):
    location_id: int
    location_name: str
    district: Optional[str] = None
    corridor: Optional[str] = None
    is_active: bool
    total_projects: int = 0
    verified_projects: int = 0
    partially_verified_projects: int = 0
    unverified_projects: int = 0
    direct_scope_projects: int = 0
    last_researched_at: Optional[datetime] = None


class CategoryCoverageItemRead(BaseModel):
    category: str
    in_active_research_plan: bool = True
    category_role: str = "Active Research Plan"
    total_projects: int = 0
    verified_projects: int = 0
    incomplete_projects: int = 0
    conflicting_claims_projects: int = 0
    last_researched_at: Optional[datetime] = None


class FailedTaskItemRead(BaseModel):
    task_type: str
    task_scope: str = "automation"
    execution_id: Optional[int] = None
    task_label: str
    status: str
    error_message: Optional[str] = None
    occurred_at: Optional[datetime] = None


class ResearchMonitoringTotalsRead(BaseModel):
    monitored_locations_count: int = 0
    planner_categories_count: int = 13
    populated_categories_count: int = 0
    categories_count: int = 0
    total_projects: int = 0
    officially_verified_projects: int = 0
    partially_verified_projects: int = 0
    unverified_projects: int = 0
    automation_projects_discovered: int = 0
    automation_projects_created: int = 0
    automation_projects_updated: int = 0
    automation_duplicates_skipped: int = 0
    failed_tasks_count: int = 0


class ResearchMonitoringSectionRead(BaseModel):
    totals: ResearchMonitoringTotalsRead
    locations: list[LocationCoverageItemRead] = Field(default_factory=list)
    categories: list[CategoryCoverageItemRead] = Field(default_factory=list)
    failed_tasks: list[FailedTaskItemRead] = Field(default_factory=list)


class ExecutionHistoryEntryRead(BaseModel):
    execution: AutomationExecutionRead
    duration_seconds: Optional[float] = None
    emails_sent_count: int = 0
    emails_failed_count: int = 0
    individual_reports_count: int = 0
    consolidated_pdf_ready: bool = False


class ReportLinkDashboardItemRead(BaseModel):
    id: int
    execution_id: int
    project_id: int
    project_name: str
    version_number: Optional[int] = None
    report_status: str
    pdf_ready: bool = False
    pdf_size_bytes: Optional[int] = None
    generated_at: datetime
    download_path: Optional[str] = None
    error_message: Optional[str] = None


class PortfolioReportSummaryRead(BaseModel):
    report_title: str
    report_date: Optional[datetime] = None
    projects_covered: int = 0
    locations_covered: int = 12
    report_version: str = "2.0-management"
    pdf_size_bytes: Optional[int] = None
    generation_status: str = "not_generated"
    email_delivery_status: str = "not_started"
    source_links_total: int = 0
    official_sources_total: int = 0
    projects_with_official_source: int = 0
    projects_missing_official_source: int = 0
    download_path: Optional[str] = None


class ReportsOverviewSectionRead(BaseModel):
    consolidated_reports: list[AutomationConsolidatedReportRead] = Field(default_factory=list)
    individual_reports: list[ReportLinkDashboardItemRead] = Field(default_factory=list)
    portfolio_report_summary: Optional[PortfolioReportSummaryRead] = None


class EmailMonitoringSectionRead(BaseModel):
    readiness: EmailReadinessSummaryRead
    latest_execution_id: Optional[int] = None
    latest_delivery_status: str
    latest_sent_count: int = 0
    latest_failed_count: int = 0
    last_delivery_at: Optional[datetime] = None
    safe_error_message: Optional[str] = None
    latest_test_delivery: Optional[AutomationEmailDeliveryRead] = None
    test_deliveries: list[AutomationEmailDeliveryRead] = Field(default_factory=list)


class CurrentExecutionUsageRead(BaseModel):
    execution_id: Optional[int] = None
    execution_uid: Optional[str] = None
    execution_status: Optional[str] = None
    trigger_category: Optional[str] = None
    model_name: Optional[str] = None
    astra_requests_used: Optional[int] = None
    input_token_limit: Optional[int] = None
    output_token_limit: Optional[int] = None
    web_search_call_limit: Optional[int] = None
    web_search_tool_calls: Optional[int] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    reasoning_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    estimated_max_cost_inr: Optional[Decimal] = None
    estimated_cost_inr: Optional[Decimal] = None
    actual_cost_usd: Optional[Decimal] = None
    actual_cost_inr: Optional[Decimal] = None
    cost_is_estimated: bool = True
    budget_cap_inr: Optional[Decimal] = None
    remaining_execution_budget_inr: Optional[Decimal] = None
    budget_stop_reason: Optional[str] = None


class BudgetMonitoringSectionRead(BaseModel):
    summary: BudgetSummaryRead
    current_execution_usage: CurrentExecutionUsageRead
    preflight_preview: Optional[PreflightBudgetPreviewRead] = None
    recent_logs: list[BudgetUsageLogRead] = Field(default_factory=list)


class N8nIntegrationReadinessRead(BaseModel):
    activation_status: str
    activation_label: str
    status_note: str
    webhook_endpoint: str
    poll_endpoint: str
    webhook_secret_configured: bool
    rotation_secret_configured: bool
    hmac_signing_configured: bool
    admin_key_configured: bool
    auth_status: str
    expected_interval_days: int
    scheduling_mode: str = "rolling_interval_utc"
    cron_is_exact_rolling_interval: bool = False
    schedule_description: str = ""
    cron_expression: Optional[str] = None
    next_scheduled_at: Optional[datetime] = None
    next_run_at: Optional[datetime] = None
    n8n_workflow_active_verified: bool = False
    last_successful_trigger_at: Optional[datetime] = None
    last_successful_execution_id: Optional[int] = None
    last_failed_trigger_at: Optional[datetime] = None
    last_failed_execution_id: Optional[int] = None
    last_failed_reason: Optional[str] = None


class AutomationDashboardResponse(BaseModel):
    generated_at: datetime
    phase_status: str = "phase_6_7_single_request_research"
    configuration_readiness: list[ConfigurationReadinessItemRead] = Field(default_factory=list)
    overview: AutomationOverviewRead
    schedule: AutomationScheduleRead
    research_monitoring: ResearchMonitoringSectionRead
    executions_history: list[ExecutionHistoryEntryRead] = Field(default_factory=list)
    historical_research_runs: HistoricalResearchSectionRead = Field(
        default_factory=HistoricalResearchSectionRead
    )
    failed_executions: list[ExecutionHistoryEntryRead] = Field(default_factory=list)
    reports_overview: ReportsOverviewSectionRead
    email_monitoring: EmailMonitoringSectionRead
    budget_monitoring: BudgetMonitoringSectionRead
    n8n_integration: N8nIntegrationReadinessRead
