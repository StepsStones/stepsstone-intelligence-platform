"""SQLAlchemy ORM models for Module 2 (Google Search Data Intelligence AI)."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import (
    JSON,
    BigInteger,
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
from app.models.infrastructure import MonitoredLocation
from app.models.search_enums import KeywordRunStatus, TrendDirection

JSONType = JSON().with_variant(JSONB, "postgresql")


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class KeywordMaster(Base):
    """Tracked real-estate and infrastructure search keywords across Chennai corridors."""

    __tablename__ = "keyword_master"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    keyword: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    normalized_keyword: Mapped[str] = mapped_column(
        String(255), nullable=False, unique=True, index=True
    )
    category: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    location_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("monitored_locations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    keyword_type: Mapped[str] = mapped_column(
        String(40), nullable=False, default="city_wide", index=True
    )
    search_intent: Mapped[str] = mapped_column(
        String(50), nullable=False, default="property_discovery", index=True
    )
    competitor_brand: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    target_geo_constant: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, index=True
    )
    language_constant: Mapped[str] = mapped_column(
        String(64), nullable=False, default="languageConstants/1000"
    )
    priority: Mapped[str] = mapped_column(
        String(20), nullable=False, default="medium", index=True
    )
    is_close_variant: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    canonical_keyword: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    location: Mapped[Optional["MonitoredLocation"]] = relationship()
    metrics: Mapped[list["KeywordMetric"]] = relationship(
        back_populates="keyword_ref",
        order_by="KeywordMetric.collected_at.desc()",
    )
    trend_analyses: Mapped[list["KeywordTrendAnalysis"]] = relationship(
        back_populates="keyword_ref",
        order_by="KeywordTrendAnalysis.generated_at.desc()",
    )


class KeywordResearchRun(Base):
    """Audit trail for Module 2 keyword metric collection executions."""

    __tablename__ = "keyword_research_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trigger_type: Mapped[str] = mapped_column(String(50), nullable=False, default="manual")
    execution_status: Mapped[str] = mapped_column(
        String(50), nullable=False, default=KeywordRunStatus.RUNNING.value, index=True
    )
    source_types: Mapped[Optional[list[str]]] = mapped_column(JSONType, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, index=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    total_keywords: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_locations: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_metrics_collected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(
        String(128), nullable=True, unique=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class KeywordMetric(Base):
    """Historical search volume, competition, and relative trend metrics per keyword & location."""

    __tablename__ = "keyword_metrics"
    __table_args__ = (
        UniqueConstraint(
            "keyword_id",
            "location_id",
            "search_period",
            "source_type",
            name="uq_keyword_metric_period_source",
        ),
        Index("ix_keyword_metrics_loc_period", "location_id", "search_period"),
        Index(
            "uq_keyword_metric_citywide_period_source",
            "keyword_id",
            "search_period",
            "source_type",
            unique=True,
            postgresql_where=text("location_id IS NULL"),
            sqlite_where=text("location_id IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    keyword_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("keyword_master.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    location_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("monitored_locations.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    research_run_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("keyword_research_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    search_period: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    average_monthly_searches: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    google_reported_avg_searches: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    competition_level: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    competition_index: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 2), nullable=True)
    low_top_of_page_bid_micros: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    high_top_of_page_bid_micros: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    currency_code: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    geo_scope: Mapped[Optional[str]] = mapped_column(String(30), nullable=True, index=True)
    geo_target_constant: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    language_constant: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    search_network: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    is_snapshot_estimate: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    trend_interest: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 2), nullable=True)
    source_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    provenance: Mapped[str] = mapped_column(String(255), nullable=False)
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    keyword_ref: Mapped["KeywordMaster"] = relationship(back_populates="metrics")
    location: Mapped[Optional["MonitoredLocation"]] = relationship()


class KeywordTrendAnalysis(Base):
    """AI-generated demand and trend interpretation per keyword and optional location."""

    __tablename__ = "keyword_trend_analysis"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    keyword_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("keyword_master.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    location_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("monitored_locations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    research_run_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("keyword_research_runs.id", ondelete="SET NULL"), nullable=True
    )
    analysis_period: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    demand_summary: Mapped[str] = mapped_column(Text, nullable=False)
    trend_direction: Mapped[str] = mapped_column(
        String(30), nullable=False, default=TrendDirection.INSUFFICIENT_DATA.value
    )
    opportunity_score: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2), nullable=True)
    confidence_score: Mapped[Optional[Decimal]] = mapped_column(Numeric(4, 2), nullable=True)
    analysis_model: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, index=True
    )

    keyword_ref: Mapped["KeywordMaster"] = relationship(back_populates="trend_analyses")
    location: Mapped[Optional["MonitoredLocation"]] = relationship()


class SearchIntelligenceReport(Base):
    """Periodic executive search-demand intelligence reports across Chennai growth corridors."""

    __tablename__ = "search_intelligence_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    research_run_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("keyword_research_runs.id", ondelete="SET NULL"), nullable=True
    )
    report_title: Mapped[str] = mapped_column(String(300), nullable=False)
    report_period: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    executive_summary: Mapped[str] = mapped_column(Text, nullable=False)
    key_findings: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType, nullable=True)
    recommendations: Mapped[Optional[list[str]]] = mapped_column(JSONType, nullable=True)
    confidence_score: Mapped[Optional[Decimal]] = mapped_column(Numeric(4, 2), nullable=True)
    analysis_model: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, index=True
    )


class CompetitorBrand(Base):
    """Configurable own-brand and competitor developer watchlist for Module 2."""

    __tablename__ = "competitor_brands"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False, unique=True)
    normalized_name: Mapped[str] = mapped_column(String(150), nullable=False, unique=True)
    is_own_brand: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    segment_focus: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    website_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    source_reference: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(40), nullable=False, default="unverified"
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    projects: Mapped[list["CompetitorProject"]] = relationship(
        back_populates="brand",
        cascade="all, delete-orphan",
    )


class CompetitorProject(Base):
    """Verified competitor project record associated with a brand, location & category."""

    __tablename__ = "competitor_projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    brand_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("competitor_brands.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_name: Mapped[str] = mapped_column(String(255), nullable=False)
    location_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("monitored_locations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    property_category: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    associated_keywords: Mapped[Optional[list[str]]] = mapped_column(JSONType, nullable=True)
    website_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    source_reference: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(40), nullable=False, default="unverified"
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    brand: Mapped["CompetitorBrand"] = relationship(back_populates="projects")
    location: Mapped[Optional["MonitoredLocation"]] = relationship()
