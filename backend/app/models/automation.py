"""Phase 6.1 SQLAlchemy models for 15-day automation foundation, execution tracking & budget control."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import (
    AutomationExecutionStatus,
    AutomationStage,
    AutomationStepStatus,
    AutomationTriggerSource,
    BudgetRequestStatus,
    EmailDeliveryStatus,
)

JSONType = JSON().with_variant(JSONB, "postgresql")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AutomationSchedule(Base):
    """Persistent scheduler configuration, pause/enable state, and budget caps."""

    __tablename__ = "automation_schedules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workflow_key: Mapped[str] = mapped_column(
        String(80),
        nullable=False,
        unique=True,
        default="infrastructure_15day_cycle",
        index=True,
    )
    workflow_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        default="StepsStone 15-Day Infrastructure Intelligence Workflow",
    )
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_paused: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    interval_days: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    cron_expression: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, default=None
    )
    scheduler_provider: Mapped[str] = mapped_column(String(50), nullable=False, default="n8n")
    concurrency_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    max_projects_per_run: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    monthly_budget_usd: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 4), nullable=True)
    monthly_budget_inr: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2), nullable=True)
    usd_to_inr_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 4), nullable=True)
    per_execution_budget_usd: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 4), nullable=True
    )
    per_execution_max_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    recipient_emails: Mapped[list[str]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    cc_emails: Mapped[list[str]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    n8n_workflow_active_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    last_scheduled_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_execution_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    next_scheduled_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_execution_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    updated_by: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class AutomationExecution(Base):
    """Durable workflow execution record with idempotency, lock ownership, retries & costs."""

    __tablename__ = "automation_executions"
    __table_args__ = (
        Index("ix_auto_exec_workflow_status", "workflow_key", "status"),
        Index("ix_auto_exec_started_at", "started_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_uid: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )
    workflow_key: Mapped[str] = mapped_column(
        String(80), nullable=False, default="infrastructure_15day_cycle", index=True
    )
    trigger_source: Mapped[str] = mapped_column(
        String(50), nullable=False, default=AutomationTriggerSource.N8N_SCHEDULER.value
    )
    trigger_category: Mapped[str] = mapped_column(
        String(30), nullable=False, default="automatic", server_default=text("'automatic'")
    )
    budget_scope: Mapped[str] = mapped_column(
        String(40), nullable=False, default="automatic_monthly", server_default=text("'automatic_monthly'")
    )
    idempotency_key: Mapped[Optional[str]] = mapped_column(
        String(128), nullable=True, unique=True, index=True
    )
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default=AutomationExecutionStatus.SCHEDULED.value, index=True
    )
    current_stage: Mapped[str] = mapped_column(
        String(50), nullable=False, default=AutomationStage.SCHEDULER.value
    )
    scheduled_for: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    heartbeat_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    lock_owner: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=1800)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    next_retry_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    research_run_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("research_runs.id", ondelete="SET NULL"), nullable=True
    )
    bulk_job_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("bulk_research_jobs.id", ondelete="SET NULL"), nullable=True
    )
    projects_discovered: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    projects_created: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    projects_updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicates_skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sources_collected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reports_generated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    consolidated_report_pdf_path: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True
    )
    email_delivery_status: Mapped[str] = mapped_column(
        String(50), nullable=False, default=EmailDeliveryStatus.NOT_STARTED.value
    )
    model_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    input_token_limit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    output_token_limit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    web_search_call_limit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    input_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    reasoning_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    astra_requests_used: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    web_search_tool_calls: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    estimated_max_cost_inr: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2), nullable=True)
    estimated_cost_usd: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 6), nullable=True)
    estimated_cost_inr: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2), nullable=True)
    actual_cost_usd: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 6), nullable=True)
    actual_cost_inr: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2), nullable=True)
    cost_is_estimated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    budget_cap_usd: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 4), nullable=True)
    budget_cap_inr: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2), nullable=True)
    budget_exhausted: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    budget_stop_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    config_snapshot: Mapped[Optional[dict]] = mapped_column(JSONType, nullable=True)
    execution_summary: Mapped[Optional[dict]] = mapped_column(JSONType, nullable=True)
    error_category: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    steps: Mapped[list["AutomationExecutionStep"]] = relationship(
        back_populates="execution",
        cascade="all, delete-orphan",
        order_by="AutomationExecutionStep.step_order.asc()",
    )
    budget_logs: Mapped[list["ApiBudgetUsageLog"]] = relationship(
        back_populates="execution",
        order_by="ApiBudgetUsageLog.id.asc()",
    )
    email_deliveries: Mapped[list["AutomationEmailDelivery"]] = relationship(
        back_populates="execution",
        cascade="all, delete-orphan",
        order_by="AutomationEmailDelivery.id.asc()",
    )
    project_report_links: Mapped[list["AutomationProjectReportLink"]] = relationship(
        back_populates="execution",
        cascade="all, delete-orphan",
        order_by="AutomationProjectReportLink.id.asc()",
    )
    consolidated_report: Mapped[Optional["AutomationConsolidatedReport"]] = relationship(
        back_populates="execution",
        cascade="all, delete-orphan",
        uselist=False,
    )


class AutomationExecutionStep(Base):
    """Per-stage step tracking inside an automation execution."""

    __tablename__ = "automation_execution_steps"
    __table_args__ = (
        UniqueConstraint("execution_id", "step_name", name="uq_auto_exec_step_name"),
        Index("ix_auto_step_exec_status", "execution_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("automation_executions.id", ondelete="CASCADE"), nullable=False
    )
    step_name: Mapped[str] = mapped_column(String(60), nullable=False)
    step_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default=AutomationStepStatus.PENDING.value
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    input_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    cost_usd: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 6), nullable=True)
    details_json: Mapped[Optional[dict]] = mapped_column(JSONType, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    execution: Mapped["AutomationExecution"] = relationship(back_populates="steps")


class ApiBudgetUsageLog(Base):
    """Durable monthly spend & token ledger recording all paid/blocked/failed requests."""

    __tablename__ = "api_budget_usage_logs"
    __table_args__ = (Index("ix_budget_month_status", "billing_month", "request_status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("automation_executions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    research_run_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("research_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    operation_type: Mapped[str] = mapped_column(String(80), nullable=False)
    provider: Mapped[str] = mapped_column(String(50), nullable=False, default="openai")
    model_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    request_status: Mapped[str] = mapped_column(
        String(50), nullable=False, default=BudgetRequestStatus.SUCCEEDED.value
    )
    billing_month: Mapped[str] = mapped_column(String(7), nullable=False, index=True)
    trigger_category: Mapped[str] = mapped_column(
        String(30), nullable=False, default="automatic", server_default=text("'automatic'")
    )
    input_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    reasoning_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    web_search_calls: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    estimated_cost_usd: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 6), nullable=True)
    estimated_cost_inr: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2), nullable=True)
    actual_cost_usd: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 6), nullable=True)
    actual_cost_inr: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2), nullable=True)
    cost_source: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default="estimated_from_tokens",
        server_default=text("'estimated_from_tokens'"),
    )
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, index=True
    )

    execution: Mapped[Optional["AutomationExecution"]] = relationship(back_populates="budget_logs")


class AutomationEmailDelivery(Base):
    """Email delivery ledger supporting duplicate protection, attachment metadata & safe retries."""

    __tablename__ = "automation_email_deliveries"
    __table_args__ = (
        UniqueConstraint("execution_id", "recipient_email", name="uq_auto_email_exec_recipient"),
        Index("ix_auto_email_exec_status", "execution_id", "delivery_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("automation_executions.id", ondelete="CASCADE"), nullable=True, index=True
    )
    delivery_classification: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default="scheduled_automation",
        server_default=text("'scheduled_automation'"),
        index=True,
    )
    recipient_email: Mapped[Optional[str]] = mapped_column(String(320), nullable=True)
    recipient_type: Mapped[str] = mapped_column(String(20), nullable=False, default="to")
    subject: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    delivery_status: Mapped[str] = mapped_column(
        String(50), nullable=False, default=EmailDeliveryStatus.PENDING.value
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    idempotency_key: Mapped[Optional[str]] = mapped_column(
        String(128), nullable=True, unique=True, index=True
    )
    provider_message_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    attachment_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    attached_files_json: Mapped[list[dict]] = mapped_column(JSONType, nullable=False, default=list)
    attachment_total_bytes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    links_fallback_used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    report_links_json: Mapped[list[dict]] = mapped_column(JSONType, nullable=False, default=list)
    provider_response_json: Mapped[Optional[dict]] = mapped_column(JSONType, nullable=True)
    error_category: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_attempt_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    next_retry_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    execution: Mapped[Optional["AutomationExecution"]] = relationship(back_populates="email_deliveries")


class AutomationProjectReportLink(Base):
    """Idempotent per-execution link to generated individual project AIAnalysis & PDF files."""

    __tablename__ = "automation_project_report_links"
    __table_args__ = (
        UniqueConstraint("execution_id", "project_id", name="uq_auto_proj_report_exec_proj"),
        Index("ix_auto_proj_report_status", "execution_id", "report_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("automation_executions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("infrastructure_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ai_analysis_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("ai_analysis.id", ondelete="SET NULL"), nullable=True
    )
    version_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    report_status: Mapped[str] = mapped_column(String(50), nullable=False, default="pending")
    content_digest: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    pdf_file_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    pdf_size_bytes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    execution: Mapped["AutomationExecution"] = relationship(back_populates="project_report_links")


class AutomationConsolidatedReport(Base):
    """Consolidated Chennai Infrastructure Intelligence management report per execution."""

    __tablename__ = "automation_consolidated_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("automation_executions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    research_run_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("research_runs.id", ondelete="SET NULL"), nullable=True
    )
    report_title: Mapped[str] = mapped_column(String(500), nullable=False)
    research_period_label: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    executive_summary: Mapped[str] = mapped_column(Text, nullable=False)
    report_payload: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    projects_covered_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new_projects_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_projects_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status_changes_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    conflicts_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pdf_file_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    pdf_size_bytes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    generation_status: Mapped[str] = mapped_column(String(50), nullable=False, default="completed")
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    execution: Mapped["AutomationExecution"] = relationship(back_populates="consolidated_report")
