"""Additive ORM models for Dynamic Infrastructure Research Engine (evidence, media, bulk jobs)."""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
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
    BulkFilterMode,
    BulkJobItemStatus,
    BulkJobStatus,
    ClaimRelationship,
    ClaimVerificationOutcome,
    MediaType,
    TenderLifecycleStatus,
    TriggerType,
    VerificationStatus,
)

if TYPE_CHECKING:
    from app.models.infrastructure import InfrastructureProject

JSONType = JSON().with_variant(JSONB, "postgresql")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class BulkResearchJob(Base):
    """Persistent queue header for bulk infrastructure research with restart recovery."""

    __tablename__ = "bulk_research_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trigger_type: Mapped[str] = mapped_column(
        String(50), nullable=False, default=TriggerType.MANUAL.value
    )
    filter_mode: Mapped[str] = mapped_column(
        String(80), nullable=False, default=BulkFilterMode.ALL.value, index=True
    )
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default=BulkJobStatus.QUEUED.value, index=True
    )
    concurrency_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    max_projects_cap: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    total_projects: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_projects: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_projects: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped_projects: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_cost_usd: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 6), nullable=True, default=None
    )
    max_total_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    paused_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    model_used: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(
        String(128), nullable=True, unique=True, index=True
    )
    worker_instance_id: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    error_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    heartbeat_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, index=True
    )

    items: Mapped[list["BulkResearchJobItem"]] = relationship(
        back_populates="bulk_job",
        cascade="all, delete-orphan",
        order_by="BulkResearchJobItem.id.asc()",
    )


class BulkResearchJobItem(Base):
    """Per-project durable work item for retry handling and resume after restarts."""

    __tablename__ = "bulk_research_job_items"
    __table_args__ = (
        UniqueConstraint("bulk_job_id", "project_id", name="uq_bulk_job_project"),
        Index("ix_bulk_items_job_status", "bulk_job_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bulk_job_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("bulk_research_jobs.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("infrastructure_projects.id", ondelete="CASCADE"), nullable=False
    )
    research_run_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("research_runs.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default=BulkJobItemStatus.PENDING.value, index=True
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    next_retry_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    bulk_job: Mapped["BulkResearchJob"] = relationship(back_populates="items")


class ProjectEvidenceClaim(Base):
    """Claim-level factual evidence, attribution, and conflict tracking for each project."""

    __tablename__ = "project_evidence_claims"
    __table_args__ = (
        Index("ix_claims_project_category", "project_id", "claim_category"),
        Index("ix_claims_project_conflict", "project_id", "is_conflicting"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("infrastructure_projects.id", ondelete="CASCADE"), nullable=False
    )
    research_run_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("research_runs.id", ondelete="SET NULL"), nullable=True
    )
    source_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("infrastructure_sources.id", ondelete="SET NULL"), nullable=True
    )
    claim_category: Mapped[str] = mapped_column(String(80), nullable=False, default="general")
    claim_text: Mapped[str] = mapped_column(Text, nullable=False)
    extracted_value: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    source_organization: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    source_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    publication_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    source_type: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(50), nullable=False, default=VerificationStatus.UNVERIFIED.value, index=True
    )
    supporting_evidence: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    confidence_assessment: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    confidence_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_conflicting: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    conflict_group: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    conflict_explanation: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_tier: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    relationship_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default=ClaimRelationship.SUPPORTING.value,
        server_default=ClaimRelationship.SUPPORTING.value,
    )
    verification_outcome: Mapped[str] = mapped_column(
        String(60),
        nullable=False,
        default=ClaimVerificationOutcome.UNVERIFIED_UNAVAILABLE.value,
        server_default=ClaimVerificationOutcome.UNVERIFIED_UNAVAILABLE.value,
        index=True,
    )
    confidence_rationale: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    syndication_group: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    is_independent_confirmation: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, index=True
    )

    project: Mapped["InfrastructureProject"] = relationship(back_populates="evidence_claims")


class ProjectMedia(Base):
    """Discovered official photographs, designs, route maps, and diagrams with attribution."""

    __tablename__ = "project_media"
    __table_args__ = (
        UniqueConstraint("project_id", "media_url", name="uq_project_media_url"),
        Index("ix_project_media_project_type", "project_id", "media_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("infrastructure_projects.id", ondelete="CASCADE"), nullable=False
    )
    research_run_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("research_runs.id", ondelete="SET NULL"), nullable=True
    )
    media_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    source_page_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    source_organization: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    title: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    media_type: Mapped[str] = mapped_column(
        String(50), nullable=False, default=MediaType.GEOGRAPHICAL_MAP.value
    )
    published_or_captured_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(50), nullable=False, default=VerificationStatus.UNVERIFIED.value
    )
    is_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    attribution_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )

    project: Mapped["InfrastructureProject"] = relationship(back_populates="media_items")


class ProjectTender(Base):
    """Dedicated procurement & tender lifecycle tracking independent from project status."""

    __tablename__ = "project_tenders"
    __table_args__ = (
        Index("ix_project_tenders_project_status", "project_id", "tender_status"),
        Index("ix_project_tenders_tender_id", "tender_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("infrastructure_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tender_id: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    tender_reference_number: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    tender_title: Mapped[str] = mapped_column(String(500), nullable=False)
    issuing_authority: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    portal_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    portal_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    tender_status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default=TenderLifecycleStatus.UNKNOWN.value,
        server_default=TenderLifecycleStatus.UNKNOWN.value,
        index=True,
    )
    publication_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    bid_submission_deadline: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    tender_value: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    corrigenda_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    latest_corrigendum_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    technical_evaluation_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    financial_evaluation_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    award_status: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    contractor_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    award_value: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    cancellation_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    cancellation_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    cancellation_document_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    retender_reference_id: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    parent_tender_record_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("project_tenders.id", ondelete="SET NULL"), nullable=True
    )
    source_evidence_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    source_tier: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    verification_outcome: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    last_verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    project: Mapped["InfrastructureProject"] = relationship(back_populates="tenders")
    history: Mapped[list["TenderStatusHistory"]] = relationship(
        back_populates="tender",
        cascade="all, delete-orphan",
        order_by="TenderStatusHistory.recorded_at.desc()",
    )


class TenderStatusHistory(Base):
    """Immutable audit trail of tender state transitions independent of project status."""

    __tablename__ = "tender_status_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tender_record_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("project_tenders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("infrastructure_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    previous_status: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    new_status: Mapped[str] = mapped_column(String(50), nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False, default="status_update")
    event_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    source_tier: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, index=True
    )

    tender: Mapped["ProjectTender"] = relationship(back_populates="history")


class ProjectLifecycleEvent(Base):
    """Evidence-backed project milestone & change detection events across historical research runs."""

    __tablename__ = "project_lifecycle_events"
    __table_args__ = (
        Index("ix_lifecycle_events_project_type", "project_id", "event_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("infrastructure_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    research_run_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("research_runs.id", ondelete="SET NULL"), nullable=True
    )
    tender_record_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("project_tenders.id", ondelete="SET NULL"), nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    previous_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    new_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    event_summary: Mapped[str] = mapped_column(Text, nullable=False)
    event_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    source_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    source_tier: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    verification_outcome: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    is_inferred: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, index=True
    )

    project: Mapped["InfrastructureProject"] = relationship(back_populates="lifecycle_events")
