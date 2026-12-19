"""Pydantic schemas for infrastructure projects, sources, analysis, and dashboard summaries."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class InfrastructureSourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_title: Optional[str] = None
    source_url: str
    source_domain: Optional[str] = None
    source_type: Optional[str] = None
    is_official: bool
    published_date: Optional[date] = None
    retrieved_at: datetime
    source_organization: Optional[str] = None
    verification_status: Optional[str] = None
    source_tier: Optional[str] = None
    source_tier_label: Optional[str] = None
    syndication_group: Optional[str] = None
    is_syndicated_copy: bool = False
    supporting_evidence: Optional[str] = None
    confidence_assessment: Optional[str] = None


class ProjectLocationMappingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    location_id: int
    location_name: str
    corridor: Optional[str] = None
    relevance_type: str
    distance_note: Optional[str] = None
    impact_summary: Optional[str] = None
    impact_classification: Optional[str] = None
    evidence_basis: Optional[str] = None
    coordinates_verified: bool = False
    chainage_range: Optional[str] = None
    chainage_consistency_status: Optional[str] = None
    chainage_notes: Optional[str] = None
    geographic_confidence: Optional[str] = None
    validation_rules_applied: Optional[list[str]] = None


class ProjectEvidenceClaimRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    claim_category: str
    claim_text: str
    extracted_value: Optional[str] = None
    source_organization: Optional[str] = None
    source_url: str
    publication_date: Optional[date] = None
    retrieved_at: datetime
    source_type: Optional[str] = None
    source_tier: Optional[str] = None
    verification_status: str
    relationship_type: str = "supporting"
    verification_outcome: str = "unverified_unavailable"
    supporting_evidence: Optional[str] = None
    confidence_assessment: Optional[str] = None
    confidence_score: Optional[float] = None
    confidence_rationale: Optional[str] = None
    syndication_group: Optional[str] = None
    is_independent_confirmation: bool = True
    is_conflicting: bool = False
    conflict_group: Optional[str] = None
    conflict_explanation: Optional[str] = None


class TenderStatusHistoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    previous_status: Optional[str] = None
    new_status: str
    event_type: str
    event_date: Optional[date] = None
    summary: Optional[str] = None
    source_url: Optional[str] = None
    source_tier: Optional[str] = None
    recorded_at: datetime


class ProjectTenderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    tender_id: Optional[str] = None
    tender_reference_number: Optional[str] = None
    tender_title: str
    issuing_authority: Optional[str] = None
    portal_name: Optional[str] = None
    portal_url: Optional[str] = None
    tender_status: str
    publication_date: Optional[date] = None
    bid_submission_deadline: Optional[date] = None
    tender_value: Optional[str] = None
    corrigenda_count: int = 0
    latest_corrigendum_date: Optional[date] = None
    technical_evaluation_date: Optional[date] = None
    financial_evaluation_date: Optional[date] = None
    award_status: Optional[str] = None
    contractor_name: Optional[str] = None
    award_value: Optional[str] = None
    cancellation_date: Optional[date] = None
    cancellation_reason: Optional[str] = None
    cancellation_document_url: Optional[str] = None
    retender_reference_id: Optional[str] = None
    parent_tender_record_id: Optional[int] = None
    source_evidence_url: Optional[str] = None
    source_tier: Optional[str] = None
    verification_outcome: Optional[str] = None
    is_official_tender_record: bool = False
    is_unverified_lead: bool = True
    last_verified_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    history: list[TenderStatusHistoryRead] = Field(default_factory=list)


class ProjectTenderUpsertRequest(BaseModel):
    tender_title: str = Field(..., min_length=3, max_length=500)
    tender_id: Optional[str] = Field(default=None, max_length=150)
    tender_reference_number: Optional[str] = Field(default=None, max_length=150)
    issuing_authority: Optional[str] = Field(default=None, max_length=255)
    portal_name: Optional[str] = Field(default=None, max_length=150)
    portal_url: Optional[str] = Field(default=None, max_length=2048)
    tender_status: str = Field(default="Published", max_length=50)
    publication_date: Optional[date] = None
    bid_submission_deadline: Optional[date] = None
    tender_value: Optional[str] = Field(default=None, max_length=255)
    corrigenda_count: int = Field(default=0, ge=0)
    latest_corrigendum_date: Optional[date] = None
    technical_evaluation_date: Optional[date] = None
    financial_evaluation_date: Optional[date] = None
    award_status: Optional[str] = Field(default=None, max_length=100)
    contractor_name: Optional[str] = Field(default=None, max_length=255)
    award_value: Optional[str] = Field(default=None, max_length=255)
    cancellation_date: Optional[date] = None
    cancellation_reason: Optional[str] = None
    cancellation_document_url: Optional[str] = Field(default=None, max_length=2048)
    retender_reference_id: Optional[str] = Field(default=None, max_length=150)
    parent_tender_record_id: Optional[int] = None
    source_evidence_url: Optional[str] = Field(default=None, max_length=2048)
    event_summary: Optional[str] = None
    event_date: Optional[date] = None


class ProjectLifecycleEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: Optional[int] = None
    project_id: Optional[int] = None
    event_type: str
    previous_value: Optional[str] = None
    new_value: Optional[str] = None
    event_summary: str
    event_date: Optional[date] = None
    source_url: Optional[str] = None
    source_tier: Optional[str] = None
    verification_outcome: Optional[str] = None
    is_inferred: bool = False
    recorded_at: Optional[datetime] = None


class EvaluatedSourceAuditRead(BaseModel):
    source_id: Optional[int] = None
    source_url: str
    source_domain: Optional[str] = None
    source_title: Optional[str] = None
    source_organization: Optional[str] = None
    source_tier: str
    source_tier_label: str
    is_official: bool
    subtype_note: str
    published_date: Optional[date] = None
    syndication_group: Optional[str] = None
    is_syndicated_copy: bool
    counts_as_independent: bool


class EvaluatedClaimAuditRead(BaseModel):
    claim_id: Optional[int] = None
    claim_category: str
    claim_text: str
    extracted_value: Optional[str] = None
    source_url: str
    source_organization: Optional[str] = None
    source_tier: str
    publication_date: Optional[date] = None
    retrieved_at: Optional[datetime] = None
    supporting_evidence: Optional[str] = None
    relationship_type: str
    verification_outcome: str
    is_conflicting: bool
    is_independent_confirmation: bool
    syndication_group: Optional[str] = None
    confidence_rationale: str


class VerificationAuditResponse(BaseModel):
    project_id: int
    stored_verification_status: str
    recommended_verification_status: str
    status_discrepancy_detected: bool
    status_discrepancy_note: Optional[str] = None
    verification_score: float
    verification_score_rationale: str
    verification_breakdown: dict[str, Any] = Field(default_factory=dict)
    disclaimer: str
    official_sources_count: int
    tender_portal_sources_count: int
    independent_news_count: int
    syndicated_news_count: int
    secondary_aggregator_count: int
    unverified_sources_count: int
    verified_claims_count: int
    secondary_claims_count: int
    conflicting_claims_count: int
    unverified_claims_count: int
    evaluated_sources: list[EvaluatedSourceAuditRead] = Field(default_factory=list)
    evaluated_claims: list[EvaluatedClaimAuditRead] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class ProjectMediaRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    media_url: str
    source_page_url: Optional[str] = None
    source_organization: Optional[str] = None
    title: Optional[str] = None
    media_type: str
    published_or_captured_date: Optional[date] = None
    verification_status: str
    is_verified: bool
    attribution_note: Optional[str] = None
    retrieved_at: datetime


class ProjectStatusHistoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    previous_status: Optional[str] = None
    new_status: str
    previous_verification_status: Optional[str] = None
    new_verification_status: Optional[str] = None
    change_summary: Optional[str] = None
    changed_fields: Optional[dict[str, Any]] = None
    source_url: Optional[str] = None
    changed_at: datetime


class AIAnalysisRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    research_run_id: Optional[int] = None
    executive_summary: str
    infrastructure_details: str
    geographic_relevance: str
    connectivity_benefits: str
    real_estate_opportunities: str
    risks_and_limitations: str
    recommended_monitoring_action: str
    verified_facts: Optional[list[str]] = None
    ai_assessments: Optional[list[str]] = None
    confidence_level: str
    confidence_score: Optional[float] = None
    confidence_rationale: Optional[str] = None
    disclaimer: str
    model_used: Optional[str] = None
    is_latest: bool
    version_number: int = 1
    report_title: Optional[str] = None
    sections_json: Optional[list[dict[str, Any]]] = None
    missing_information_gaps: Optional[list[str]] = None
    report_metadata: Optional[dict[str, Any]] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    estimated_cost_usd: Optional[Decimal] = None
    created_at: datetime


class InfrastructureProjectListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_name: str
    category: str
    description: Optional[str] = None
    announcing_authority: Optional[str] = None
    announcement_date: Optional[date] = None
    expected_completion_date: Optional[str] = None
    status: str
    estimated_cost: Optional[str] = None
    primary_location: Optional[str] = None
    district: Optional[str] = None
    nearby_growth_corridors: Optional[list[str]] = None
    verification_status: str
    first_researched_at: datetime
    last_researched_at: datetime
    source_count: int = 0
    primary_source_url: Optional[str] = None
    has_ai_analysis: bool = False
    confidence_level: Optional[str] = None
    verification_score: Optional[float] = None
    recommended_verification_status: Optional[str] = None
    latest_tender_status: Optional[str] = None
    latest_tender_id: Optional[str] = None
    has_cancelled_tender: bool = False
    has_retendered: bool = False
    has_conflicting_claims: bool = False
    official_sources_count: int = 0
    secondary_sources_count: int = 0
    verified_official_tenders_count: int = 0
    unverified_secondary_leads_count: int = 0


class InfrastructureProjectDetail(InfrastructureProjectListItem):
    connectivity_benefits: Optional[str] = None
    real_estate_impact: Optional[str] = None
    latest_research_run_id: Optional[int] = None
    deep_research_count: int = 0
    last_deep_research_at: Optional[datetime] = None
    completeness_score: Optional[float] = None
    latest_lifecycle_event: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    sources: list[InfrastructureSourceRead] = Field(default_factory=list)
    location_mappings: list[ProjectLocationMappingRead] = Field(default_factory=list)
    status_history: list[ProjectStatusHistoryRead] = Field(default_factory=list)
    evidence_claims: list[ProjectEvidenceClaimRead] = Field(default_factory=list)
    media_items: list[ProjectMediaRead] = Field(default_factory=list)
    tenders: list[ProjectTenderRead] = Field(default_factory=list)
    lifecycle_events: list[ProjectLifecycleEventRead] = Field(default_factory=list)
    verification_audit: Optional[VerificationAuditResponse] = None
    missing_information_alerts: list[str] = Field(default_factory=list)
    latest_ai_analysis: Optional[AIAnalysisRead] = None
    business_impact: Optional["ProjectBusinessImpactRead"] = None


class ReportGenerateRequest(BaseModel):
    """Parameters for generating a new versioned adaptive intelligence report."""

    use_ai: bool = Field(
        default=True,
        description="Use GPT-6.2 Astra to synthesize narrative sections from stored facts; falls back gracefully when false/unavailable.",
    )


class ReportComparisonResponse(BaseModel):
    """Structured diff comparing two historical report versions."""

    project_id: int
    from_version: int
    to_version: int
    from_report_id: int
    to_report_id: int
    newly_discovered_information: list[str] = Field(default_factory=list)
    updated_project_facts: list[dict[str, Any]] = Field(default_factory=list)
    changed_geographic_classifications: list[dict[str, Any]] = Field(default_factory=list)
    new_sources: list[dict[str, Any]] = Field(default_factory=list)
    new_conflicting_claims: list[dict[str, Any]] = Field(default_factory=list)
    removed_or_unavailable_information: list[str] = Field(default_factory=list)
    ai_assessment_changes: dict[str, Any] = Field(default_factory=dict)


class PaginatedProjectsResponse(BaseModel):
    items: list[InfrastructureProjectListItem]
    total: int
    page: int
    page_size: int
    total_pages: int


class CategoryCount(BaseModel):
    category: str
    count: int


class LocationCount(BaseModel):
    location: str
    count: int


class DashboardSummaryResponse(BaseModel):
    total_projects: int
    newly_announced_projects: int
    ongoing_projects: int
    completed_projects: int
    proposed_projects: int
    awaiting_approval_projects: int
    verified_projects: int
    unverified_projects: int
    by_category: list[CategoryCount]
    by_location: list[LocationCount]
    latest_run: Optional[dict[str, Any]] = None


class ProjectImpactAreaRead(BaseModel):
    primary_impact_location: str
    direct_corridors: list[str] = Field(default_factory=list)
    corridor_associations: list[str] = Field(default_factory=list)
    nearby_locations: list[str] = Field(default_factory=list)
    affected_places_and_nodes: str
    connectivity_impact: str
    geographic_evidence: list[str] = Field(default_factory=list)


class StepsStoneRelevanceRead(BaseModel):
    classification: str
    classification_rationale: str
    disclaimer: str
    residential_plot_opportunities: str
    apartment_development_opportunities: str
    senior_living_aalam: str
    industrial_and_employment_growth: str
    property_acquisition_intelligence: str


class ProjectBusinessImpactRead(BaseModel):
    project_id: int
    ai_summary_source: str
    ai_summary_label: str
    ai_summary_text: str
    ai_confidence_level: Optional[str] = None
    ai_confidence_score: Optional[float] = None
    impact_area: ProjectImpactAreaRead
    stepsstone_relevance: StepsStoneRelevanceRead
    next_milestone: str
    missing_fields: list[str] = Field(default_factory=list)
    has_official_project_specific_source: bool = False
    official_source_title: str = "Official project-specific source not available."
    official_source_url: Optional[str] = None


class LocationImpactProfileRead(BaseModel):
    location_id: Optional[int] = None
    location_name: str
    corridor: Optional[str] = None
    project_count: int = 0
    direct_scope_count: int = 0
    corridor_association_count: int = 0
    impact_dimensions: list[str] = Field(default_factory=list)
    status_breakdown: dict[str, int] = Field(default_factory=dict)
    category_breakdown: dict[str, int] = Field(default_factory=dict)
    important_authorities: list[str] = Field(default_factory=list)
    projects: list[dict[str, Any]] = Field(default_factory=list)
    official_sources: list[dict[str, Any]] = Field(default_factory=list)
    location_impact_narrative: str = ""
    summary: str = ""


class ManagementWatchlistItemRead(BaseModel):
    project_id: int
    project_name: str
    location: str
    current_status: str
    verification_status: str
    business_relevance: str
    why_it_matters: str
    next_milestone: str
    official_source_title: str
    official_source_url: Optional[str] = None


class InfrastructureIntelligenceOverviewResponse(BaseModel):
    section_title: str
    report_version: str = "4.0-premium-10p"
    portfolio_metrics: dict[str, Any] = Field(default_factory=dict)
    cycle_metrics: dict[str, Any] = Field(default_factory=dict)
    charts: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    location_impact_analysis: list[LocationImpactProfileRead] = Field(default_factory=list)
    growth_corridor_intelligence: list[str] = Field(default_factory=list)
    business_opportunity_intelligence: dict[str, Any] = Field(default_factory=dict)
    management_watchlist: list[ManagementWatchlistItemRead] = Field(default_factory=list)
