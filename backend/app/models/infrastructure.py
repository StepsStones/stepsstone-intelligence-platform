"""SQLAlchemy ORM models for Infrastructure Intelligence (Module 1)."""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Optional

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
    ConfidenceLevel,
    ProjectStatus,
    RelevanceType,
    ResearchRunStatus,
    RunScope,
    TriggerType,
    VerificationStatus,
)

if TYPE_CHECKING:
    from app.models.research_engine import (
        ProjectEvidenceClaim,
        ProjectLifecycleEvent,
        ProjectMedia,
        ProjectTender,
    )

JSONType = JSON().with_variant(JSONB, "postgresql")


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class MonitoredLocation(Base):
    """Configurable Chennai & growth-corridor locations monitored for infrastructure impact."""

    __tablename__ = "monitored_locations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False, unique=True, index=True)
    normalized_name: Mapped[str] = mapped_column(
        String(150), nullable=False, unique=True, index=True
    )
    district: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    corridor: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    latitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    longitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    project_mappings: Mapped[list["ProjectLocationMapping"]] = relationship(
        back_populates="location",
        cascade="all, delete-orphan",
    )


class ResearchRun(Base):
    """Audit record for manual, scheduled, or n8n-triggered research executions."""

    __tablename__ = "research_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trigger_type: Mapped[str] = mapped_column(
        String(50), nullable=False, default=TriggerType.MANUAL.value
    )
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default=ResearchRunStatus.RUNNING.value, index=True
    )
    target_locations: Mapped[Optional[list[str]]] = mapped_column(JSONType, nullable=True)
    search_queries: Mapped[Optional[list[str]]] = mapped_column(JSONType, nullable=True)
    model_used: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    projects_discovered: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    projects_created: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    projects_updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicates_skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_category: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(
        String(128), nullable=True, unique=True, index=True
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, index=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Additive Deep Research & Cost/Token Tracking fields
    run_scope: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default=RunScope.CORRIDOR_DISCOVERY.value,
        server_default=RunScope.CORRIDOR_DISCOVERY.value,
        index=True,
    )
    target_project_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("infrastructure_projects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    bulk_job_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("bulk_research_jobs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    bulk_filter: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    new_facts_found: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    facts_updated: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    conflicting_claims_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    input_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    estimated_cost_usd: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 6), nullable=True)
    retry_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    retry_log: Mapped[Optional[list[dict[str, Any]]]] = mapped_column(JSONType, nullable=True)


class InfrastructureProject(Base):
    """Extracted government/major infrastructure project around Chennai growth corridors."""

    __tablename__ = "infrastructure_projects"
    __table_args__ = (
        UniqueConstraint("dedup_fingerprint", name="uq_infrastructure_projects_dedup_fingerprint"),
        Index("ix_projects_name_authority", "normalized_name", "normalized_authority"),
        Index("ix_projects_status_verification", "status", "verification_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_name: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    normalized_name: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    announcing_authority: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, index=True
    )
    normalized_authority: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, index=True
    )
    announcement_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)
    expected_completion_date: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default=ProjectStatus.PROPOSED.value, index=True
    )
    estimated_cost: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    primary_location: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, index=True)
    district: Mapped[Optional[str]] = mapped_column(String(120), nullable=True, index=True)
    nearby_growth_corridors: Mapped[Optional[list[str]]] = mapped_column(JSONType, nullable=True)
    connectivity_benefits: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    real_estate_impact: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(50), nullable=False, default=VerificationStatus.UNVERIFIED.value, index=True
    )
    dedup_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    latest_research_run_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("research_runs.id", ondelete="SET NULL"), nullable=True
    )
    first_researched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    last_researched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )
    deep_research_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    last_deep_research_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    completeness_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    has_conflicting_claims: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    verification_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    verification_score_rationale: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    verification_breakdown: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)
    latest_lifecycle_event: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    sources: Mapped[list["InfrastructureSource"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="InfrastructureSource.retrieved_at.desc()",
    )
    location_mappings: Mapped[list["ProjectLocationMapping"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
    )
    status_history: Mapped[list["ProjectStatusHistory"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="ProjectStatusHistory.changed_at.desc()",
    )
    ai_analyses: Mapped[list["AIAnalysis"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="AIAnalysis.created_at.desc()",
    )
    evidence_claims: Mapped[list["ProjectEvidenceClaim"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="ProjectEvidenceClaim.created_at.desc()",
    )
    media_items: Mapped[list["ProjectMedia"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="ProjectMedia.retrieved_at.desc()",
    )
    tenders: Mapped[list["ProjectTender"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="ProjectTender.updated_at.desc()",
    )
    lifecycle_events: Mapped[list["ProjectLifecycleEvent"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="ProjectLifecycleEvent.recorded_at.desc()",
    )


class InfrastructureSource(Base):
    """Original source URLs and metadata preserved for auditability and verification."""

    __tablename__ = "infrastructure_sources"
    __table_args__ = (
        UniqueConstraint("project_id", "source_url", name="uq_project_source_url"),
        Index("ix_sources_url", "source_url"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("infrastructure_projects.id", ondelete="CASCADE"), nullable=False
    )
    research_run_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("research_runs.id", ondelete="SET NULL"), nullable=True
    )
    source_title: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    source_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    source_domain: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    source_type: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    is_official: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    published_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    source_organization: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default=VerificationStatus.UNVERIFIED.value,
        server_default=VerificationStatus.UNVERIFIED.value,
    )
    source_tier: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    syndication_group: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    is_syndicated_copy: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    supporting_evidence: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    confidence_assessment: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)

    project: Mapped["InfrastructureProject"] = relationship(back_populates="sources")


class ProjectLocationMapping(Base):
    """Maps infrastructure projects to monitored StepsStone target locations."""

    __tablename__ = "project_location_mapping"
    __table_args__ = (
        UniqueConstraint("project_id", "location_id", name="uq_project_location"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("infrastructure_projects.id", ondelete="CASCADE"), nullable=False
    )
    location_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("monitored_locations.id", ondelete="CASCADE"), nullable=False
    )
    relevance_type: Mapped[str] = mapped_column(
        String(50), nullable=False, default=RelevanceType.DIRECT.value
    )
    distance_note: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    impact_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    impact_classification: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    evidence_basis: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    coordinates_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    chainage_range: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    chainage_consistency_status: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    chainage_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    geographic_confidence: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    validation_rules_applied: Mapped[Optional[list[str]]] = mapped_column(JSONType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    project: Mapped["InfrastructureProject"] = relationship(back_populates="location_mappings")
    location: Mapped["MonitoredLocation"] = relationship(back_populates="project_mappings")


class ProjectStatusHistory(Base):
    """Tracks changes in project status, verification state, and key fields across runs."""

    __tablename__ = "project_status_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("infrastructure_projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    research_run_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("research_runs.id", ondelete="SET NULL"), nullable=True
    )
    previous_status: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    new_status: Mapped[str] = mapped_column(String(50), nullable=False)
    previous_verification_status: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    new_verification_status: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    change_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    changed_fields: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)
    source_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, index=True
    )

    project: Mapped["InfrastructureProject"] = relationship(back_populates="status_history")


class AIAnalysis(Base):
    """Structured AI intelligence analysis for verified infrastructure projects."""

    __tablename__ = "ai_analysis"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("infrastructure_projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    research_run_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("research_runs.id", ondelete="SET NULL"), nullable=True
    )
    executive_summary: Mapped[str] = mapped_column(Text, nullable=False)
    infrastructure_details: Mapped[str] = mapped_column(Text, nullable=False)
    geographic_relevance: Mapped[str] = mapped_column(Text, nullable=False)
    connectivity_benefits: Mapped[str] = mapped_column(Text, nullable=False)
    real_estate_opportunities: Mapped[str] = mapped_column(Text, nullable=False)
    risks_and_limitations: Mapped[str] = mapped_column(Text, nullable=False)
    recommended_monitoring_action: Mapped[str] = mapped_column(Text, nullable=False)
    verified_facts: Mapped[Optional[list[str]]] = mapped_column(JSONType, nullable=True)
    ai_assessments: Mapped[Optional[list[str]]] = mapped_column(JSONType, nullable=True)
    confidence_level: Mapped[str] = mapped_column(
        String(30), nullable=False, default=ConfidenceLevel.MEDIUM.value
    )
    confidence_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    confidence_rationale: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    disclaimer: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=(
            "Confidence indicator reflects source quality and completeness only and is not a "
            "guarantee of project completion, timeline, or real-estate price appreciation."
        ),
    )
    model_used: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    is_latest: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    version_number: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    report_title: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    sections_json: Mapped[Optional[list[dict[str, Any]]]] = mapped_column(JSONType, nullable=True)
    missing_information_gaps: Mapped[Optional[list[str]]] = mapped_column(JSONType, nullable=True)
    report_metadata: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)
    input_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    estimated_cost_usd: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 6), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    project: Mapped["InfrastructureProject"] = relationship(back_populates="ai_analyses")
