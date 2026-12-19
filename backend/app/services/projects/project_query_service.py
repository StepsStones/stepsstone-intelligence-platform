"""Read, search, filter, and summary queries for infrastructure projects."""

import math
from datetime import date
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models.enums import (
    GeographicImpactClassification,
    ProjectStatus,
    TenderLifecycleStatus,
    VerificationStatus,
)
from app.models.infrastructure import (
    AIAnalysis,
    InfrastructureProject,
    MonitoredLocation,
    ProjectLocationMapping,
    ResearchRun,
)
from app.models.research_engine import ProjectTender
from app.schemas.project import (
    AIAnalysisRead,
    CategoryCount,
    DashboardSummaryResponse,
    EvaluatedClaimAuditRead,
    EvaluatedSourceAuditRead,
    InfrastructureProjectDetail,
    InfrastructureProjectListItem,
    InfrastructureSourceRead,
    LocationCount,
    PaginatedProjectsResponse,
    ProjectBusinessImpactRead,
    ProjectEvidenceClaimRead,
    ProjectLifecycleEventRead,
    ProjectLocationMappingRead,
    ProjectMediaRead,
    ProjectStatusHistoryRead,
    ProjectTenderRead,
    ReportComparisonResponse,
    VerificationAuditResponse,
)
from app.services.intelligence.business_impact_service import build_project_business_impact
from app.services.intelligence.evidence_verification_service import (
    SOURCE_TIER_LABELS,
    EvidenceVerificationService,
)
from app.services.intelligence.lifecycle_change_detector import LifecycleChangeDetector
from app.services.intelligence.location_intelligence import evaluate_project_geography
from app.services.intelligence.report_generator import AdaptiveProjectReportEngine
from app.services.intelligence.report_versioning import (
    compare_report_versions,
    persist_versioned_report,
)
from app.services.intelligence.tender_lifecycle_service import TenderLifecycleService
from app.services.reports.pdf_service import generate_project_report_pdf
from app.services.research.category_research_strategy import detect_missing_project_fields

GEOGRAPHIC_IMPACT_EXACT_ALIASES: dict[str, str] = {
    "direct scope": GeographicImpactClassification.DIRECT_SCOPE.value,
    "direct": GeographicImpactClassification.DIRECT_SCOPE.value,
    "indirect corridor association": GeographicImpactClassification.INDIRECT_CORRIDOR.value,
    "corridor association": GeographicImpactClassification.INDIRECT_CORRIDOR.value,
    "corridor": GeographicImpactClassification.INDIRECT_CORRIDOR.value,
    "nearby - confirmed": GeographicImpactClassification.NEARBY_CONFIRMED.value,
    "nearby confirmed": GeographicImpactClassification.NEARBY_CONFIRMED.value,
    "nearby - unconfirmed": GeographicImpactClassification.NEARBY_UNCONFIRMED.value,
    "nearby unconfirmed": GeographicImpactClassification.NEARBY_UNCONFIRMED.value,
    "nearby": GeographicImpactClassification.NEARBY_UNCONFIRMED.value,
    "no established relationship": GeographicImpactClassification.NO_ESTABLISHED_RELATIONSHIP.value,
}

# Documented backward-compatibility mapping ONLY for pre-Phase-2 rows where
# ProjectLocationMapping.impact_classification IS NULL.
# Note: legacy 'nearby' rows were historically unconfirmed corridor adjacencies and
# therefore map strictly to 'Nearby – Unconfirmed', NEVER to 'Nearby – Confirmed'.
LEGACY_RELEVANCE_COMPAT_MAP: dict[str, Optional[str]] = {
    GeographicImpactClassification.DIRECT_SCOPE.value: "direct",
    GeographicImpactClassification.INDIRECT_CORRIDOR.value: "corridor",
    GeographicImpactClassification.NEARBY_UNCONFIRMED.value: "nearby",
    GeographicImpactClassification.NEARBY_CONFIRMED.value: None,
    GeographicImpactClassification.NO_ESTABLISHED_RELATIONSHIP.value: None,
}


def normalize_geographic_impact_filter(raw_value: str) -> str:
    """Resolve an exact geographic_impact filter string using normalized exact matching (no substrings)."""
    normalized = " ".join(
        raw_value.replace("–", "-").replace("—", "-").replace("_", " ").strip().lower().split()
    )
    resolved = GEOGRAPHIC_IMPACT_EXACT_ALIASES.get(normalized)
    if resolved is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Invalid geographic_impact filter '{raw_value}'. "
                f"Allowed values: {[e.value for e in GeographicImpactClassification]}."
            ),
        )
    return resolved


def _to_list_item(project: InfrastructureProject) -> InfrastructureProjectListItem:
    latest_analysis = next((a for a in project.ai_analyses if a.is_latest), None)
    if latest_analysis is None and project.ai_analyses:
        latest_analysis = project.ai_analyses[0]

    sources = list(project.sources or [])
    claims = list(project.evidence_claims or [])
    tenders = list(project.tenders or [])
    audit = EvidenceVerificationService().audit_project(
        project=project,
        sources=sources,
        claims=claims,
        tenders_count=len(tenders),
    )
    tender_summary = TenderLifecycleService.build_project_tender_summary(tenders)

    return InfrastructureProjectListItem(
        id=project.id,
        project_name=project.project_name,
        category=project.category,
        description=project.description,
        announcing_authority=project.announcing_authority,
        announcement_date=project.announcement_date,
        expected_completion_date=project.expected_completion_date,
        status=project.status,
        estimated_cost=project.estimated_cost,
        primary_location=project.primary_location,
        district=project.district,
        nearby_growth_corridors=project.nearby_growth_corridors,
        verification_status=project.verification_status,
        first_researched_at=project.first_researched_at,
        last_researched_at=project.last_researched_at,
        source_count=len(sources),
        primary_source_url=sources[0].source_url if sources else None,
        has_ai_analysis=latest_analysis is not None,
        confidence_level=latest_analysis.confidence_level if latest_analysis else None,
        verification_score=audit.verification_score,
        recommended_verification_status=audit.recommended_verification_status,
        latest_tender_status=tender_summary["latest_tender_status"],
        latest_tender_id=tender_summary["latest_tender_id"],
        has_cancelled_tender=bool(tender_summary["has_cancelled_or_annulled_tender"]),
        has_retendered=bool(tender_summary["has_retendered"]),
        has_conflicting_claims=bool(project.has_conflicting_claims or audit.conflicting_claims_count > 0),
        official_sources_count=audit.official_sources_count + audit.tender_portal_sources_count,
        secondary_sources_count=audit.independent_news_count + audit.secondary_aggregator_count,
        verified_official_tenders_count=int(tender_summary["verified_official_tenders_count"]),
        unverified_secondary_leads_count=int(tender_summary["unverified_secondary_leads_count"]),
    )


def list_projects(
    db: Session,
    *,
    q: Optional[str] = None,
    location: Optional[str] = None,
    category: Optional[str] = None,
    project_status: Optional[str] = None,
    verification_status: Optional[str] = None,
    tender_status: Optional[str] = None,
    geographic_impact: Optional[str] = None,
    announcement_date_from: Optional[date] = None,
    announcement_date_to: Optional[date] = None,
    page: int = 1,
    page_size: int = 20,
    sort_by: str = "last_researched_at",
    sort_order: str = "desc",
) -> PaginatedProjectsResponse:
    """Search, filter, and paginate infrastructure projects."""
    stmt = select(InfrastructureProject).options(
        selectinload(InfrastructureProject.sources),
        selectinload(InfrastructureProject.ai_analyses),
        selectinload(InfrastructureProject.evidence_claims),
        selectinload(InfrastructureProject.tenders),
    )

    if q and q.strip():
        term = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                InfrastructureProject.project_name.ilike(term),
                InfrastructureProject.description.ilike(term),
                InfrastructureProject.announcing_authority.ilike(term),
                InfrastructureProject.primary_location.ilike(term),
                InfrastructureProject.district.ilike(term),
            )
        )

    canonical_geo = (
        normalize_geographic_impact_filter(geographic_impact)
        if geographic_impact and geographic_impact.strip()
        else None
    )

    if location and location.strip() and canonical_geo is None:
        loc_term = location.strip()
        loc_pattern = f"%{loc_term}%"
        mapped_project_ids = (
            select(ProjectLocationMapping.project_id)
            .join(MonitoredLocation, ProjectLocationMapping.location_id == MonitoredLocation.id)
            .where(MonitoredLocation.name.ilike(loc_pattern))
        )
        stmt = stmt.where(
            or_(
                InfrastructureProject.primary_location.ilike(loc_pattern),
                InfrastructureProject.id.in_(mapped_project_ids),
            )
        )

    if category and category.strip():
        stmt = stmt.where(InfrastructureProject.category.ilike(f"%{category.strip()}%"))

    if project_status and project_status.strip():
        stmt = stmt.where(InfrastructureProject.status == project_status.strip().lower())

    if verification_status and verification_status.strip():
        stmt = stmt.where(
            InfrastructureProject.verification_status == verification_status.strip().lower()
        )

    if tender_status and tender_status.strip():
        ts_val = tender_status.strip()
        if ts_val == TenderLifecycleStatus.NOT_PUBLISHED.value:
            tendered_ids = select(ProjectTender.project_id)
            explicit_np_ids = select(ProjectTender.project_id).where(
                ProjectTender.tender_status == ts_val
            )
            stmt = stmt.where(
                or_(
                    InfrastructureProject.id.not_in(tendered_ids),
                    InfrastructureProject.id.in_(explicit_np_ids),
                )
            )
        else:
            matching_tender_ids = select(ProjectTender.project_id).where(
                ProjectTender.tender_status.ilike(ts_val)
            )
            stmt = stmt.where(InfrastructureProject.id.in_(matching_tender_ids))

    if canonical_geo is not None:
        loc_filter_clause = None
        if location and location.strip():
            loc_pattern = f"%{location.strip()}%"
            loc_filter_clause = MonitoredLocation.name.ilike(loc_pattern)

        if canonical_geo == GeographicImpactClassification.NO_ESTABLISHED_RELATIONSHIP.value:
            # Explicit 'No Established Relationship' mapping OR zero established mappings in other 4 tiers
            established_tiers = [
                GeographicImpactClassification.DIRECT_SCOPE.value,
                GeographicImpactClassification.INDIRECT_CORRIDOR.value,
                GeographicImpactClassification.NEARBY_CONFIRMED.value,
                GeographicImpactClassification.NEARBY_UNCONFIRMED.value,
            ]
            est_cond = or_(
                ProjectLocationMapping.impact_classification.in_(established_tiers),
                ProjectLocationMapping.impact_classification.is_(None),
            )
            established_q = select(ProjectLocationMapping.project_id)
            if loc_filter_clause is not None:
                established_q = established_q.join(
                    MonitoredLocation, ProjectLocationMapping.location_id == MonitoredLocation.id
                ).where(loc_filter_clause, est_cond)
            else:
                established_q = established_q.where(est_cond)

            explicit_none_q = select(ProjectLocationMapping.project_id).where(
                ProjectLocationMapping.impact_classification
                == GeographicImpactClassification.NO_ESTABLISHED_RELATIONSHIP.value
            )
            if loc_filter_clause is not None:
                explicit_none_q = explicit_none_q.join(
                    MonitoredLocation, ProjectLocationMapping.location_id == MonitoredLocation.id
                ).where(loc_filter_clause)

            stmt = stmt.where(
                or_(
                    InfrastructureProject.id.in_(explicit_none_q),
                    InfrastructureProject.id.not_in(established_q),
                )
            )
        else:
            legacy_rel = LEGACY_RELEVANCE_COMPAT_MAP.get(canonical_geo)
            geo_cond = ProjectLocationMapping.impact_classification == canonical_geo
            if legacy_rel is not None:
                geo_cond = or_(
                    geo_cond,
                    ProjectLocationMapping.impact_classification.is_(None)
                    & (ProjectLocationMapping.relevance_type == legacy_rel),
                )

            geo_proj_q = select(ProjectLocationMapping.project_id)
            if loc_filter_clause is not None:
                geo_proj_q = geo_proj_q.join(
                    MonitoredLocation, ProjectLocationMapping.location_id == MonitoredLocation.id
                ).where(loc_filter_clause, geo_cond)
            else:
                geo_proj_q = geo_proj_q.where(geo_cond)

            stmt = stmt.where(InfrastructureProject.id.in_(geo_proj_q))

    if announcement_date_from:
        stmt = stmt.where(InfrastructureProject.announcement_date >= announcement_date_from)

    if announcement_date_to:
        stmt = stmt.where(InfrastructureProject.announcement_date <= announcement_date_to)

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = int(db.scalar(count_stmt) or 0)

    sort_column_map = {
        "last_researched_at": InfrastructureProject.last_researched_at,
        "announcement_date": InfrastructureProject.announcement_date,
        "project_name": InfrastructureProject.project_name,
        "created_at": InfrastructureProject.created_at,
    }
    sort_col = sort_column_map.get(sort_by, InfrastructureProject.last_researched_at)
    order_fn = asc if sort_order.lower() == "asc" else desc

    stmt = (
        stmt.order_by(order_fn(sort_col), desc(InfrastructureProject.id))
        .offset((page - 1) * page_size)
        .limit(page_size)
    )

    projects = list(db.scalars(stmt).all())
    items = [_to_list_item(p) for p in projects]
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1

    return PaginatedProjectsResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def _build_verification_audit_response(
    project: InfrastructureProject,
) -> VerificationAuditResponse:
    audit = EvidenceVerificationService().audit_project(
        project=project,
        sources=list(project.sources or []),
        claims=list(project.evidence_claims or []),
        tenders_count=len(project.tenders or []),
    )
    return VerificationAuditResponse(
        project_id=audit.project_id,
        stored_verification_status=audit.stored_verification_status,
        recommended_verification_status=audit.recommended_verification_status,
        status_discrepancy_detected=audit.status_discrepancy_detected,
        status_discrepancy_note=audit.status_discrepancy_note,
        verification_score=audit.verification_score,
        verification_score_rationale=audit.verification_score_rationale,
        verification_breakdown=audit.verification_breakdown,
        disclaimer=audit.disclaimer,
        official_sources_count=audit.official_sources_count,
        tender_portal_sources_count=audit.tender_portal_sources_count,
        independent_news_count=audit.independent_news_count,
        syndicated_news_count=audit.syndicated_news_count,
        secondary_aggregator_count=audit.secondary_aggregator_count,
        unverified_sources_count=audit.unverified_sources_count,
        verified_claims_count=audit.verified_claims_count,
        secondary_claims_count=audit.secondary_claims_count,
        conflicting_claims_count=audit.conflicting_claims_count,
        unverified_claims_count=audit.unverified_claims_count,
        evaluated_sources=[EvaluatedSourceAuditRead(**s.__dict__) for s in audit.evaluated_sources],
        evaluated_claims=[EvaluatedClaimAuditRead(**c.__dict__) for c in audit.evaluated_claims],
        notes=audit.notes,
    )


def get_project_detail(db: Session, project_id: int) -> InfrastructureProjectDetail:
    """Return complete project details with sources, location mappings, history, and AI analysis."""
    stmt = (
        select(InfrastructureProject)
        .where(InfrastructureProject.id == project_id)
        .options(
            selectinload(InfrastructureProject.sources),
            selectinload(InfrastructureProject.location_mappings).selectinload(
                ProjectLocationMapping.location
            ),
            selectinload(InfrastructureProject.status_history),
            selectinload(InfrastructureProject.ai_analyses),
            selectinload(InfrastructureProject.evidence_claims),
            selectinload(InfrastructureProject.media_items),
            selectinload(InfrastructureProject.tenders).selectinload(ProjectTender.history),
            selectinload(InfrastructureProject.lifecycle_events),
        )
    )
    project = db.scalar(stmt)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Infrastructure project {project_id} not found.",
        )

    base = _to_list_item(project)
    latest_analysis = next((a for a in project.ai_analyses if a.is_latest), None)
    if latest_analysis is None and project.ai_analyses:
        latest_analysis = project.ai_analyses[0]

    audit_resp = _build_verification_audit_response(project)
    eval_src_by_id = {es.source_id: es for es in audit_resp.evaluated_sources if es.source_id is not None}

    enriched_sources: list[InfrastructureSourceRead] = []
    for s in project.sources:
        es = eval_src_by_id.get(s.id)
        sr = InfrastructureSourceRead.model_validate(s)
        if es:
            sr.source_tier = es.source_tier
            sr.source_tier_label = es.source_tier_label
            sr.syndication_group = es.syndication_group
            sr.is_syndicated_copy = es.is_syndicated_copy
        elif sr.source_tier:
            sr.source_tier_label = SOURCE_TIER_LABELS.get(sr.source_tier, sr.source_tier)
        enriched_sources.append(sr)

    tender_texts = [
        f"{t.tender_title} {t.cancellation_reason or ''} {t.award_status or ''}"
        for t in project.tenders
    ]
    geo_eval = evaluate_project_geography(db, project=project, tender_texts=tender_texts)
    geo_by_loc_id = {gm.location_id: gm for gm in geo_eval.all_12_classifications}

    mappings = []
    for m in project.location_mappings:
        gm = geo_by_loc_id.get(m.location_id)
        mappings.append(
            ProjectLocationMappingRead(
                id=m.id,
                location_id=m.location_id,
                location_name=m.location.name if m.location else "",
                corridor=m.location.corridor if m.location else None,
                relevance_type=m.relevance_type,
                distance_note=m.distance_note,
                impact_summary=m.impact_summary,
                impact_classification=m.impact_classification or (gm.impact_classification if gm else None),
                evidence_basis=m.evidence_basis or (gm.evidence_basis if gm else None),
                coordinates_verified=bool(m.coordinates_verified),
                chainage_range=m.chainage_range or (gm.chainage_range if gm else None),
                chainage_consistency_status=m.chainage_consistency_status
                or (gm.chainage_consistency_status if gm else None),
                chainage_notes=m.chainage_notes or (gm.chainage_notes if gm else None),
                geographic_confidence=m.geographic_confidence or (gm.geographic_confidence if gm else None),
                validation_rules_applied=m.validation_rules_applied
                or (gm.validation_rules_applied if gm else None),
            )
        )

    derived_events = LifecycleChangeDetector().derive_events_from_existing_records(
        project=project,
        claims=list(project.evidence_claims),
        status_history=list(project.status_history),
        persisted_events=list(project.lifecycle_events),
    )
    lifecycle_reads = [
        ProjectLifecycleEventRead(
            event_type=ev.event_type,
            previous_value=ev.previous_value,
            new_value=ev.new_value,
            event_summary=ev.event_summary,
            event_date=ev.event_date,
            source_url=ev.source_url,
            source_tier=ev.source_tier,
            verification_outcome=ev.verification_outcome,
            is_inferred=False,
            recorded_at=ev.recorded_at,
        )
        for ev in derived_events
    ]
    missing_alerts = detect_missing_project_fields(project)
    if not project.sources:
        missing_alerts.append("no verified sources attached")
    if not project.tenders:
        missing_alerts.append("no linked official tender record tracked")
    if audit_resp.status_discrepancy_detected and audit_resp.status_discrepancy_note:
        missing_alerts.append(audit_resp.status_discrepancy_note)

    tender_reads: list[ProjectTenderRead] = []
    for t in project.tenders:
        tr = ProjectTenderRead.model_validate(t)
        is_off_tender = TenderLifecycleService.is_official_tender_verification(t.verification_outcome)
        tr.is_official_tender_record = is_off_tender
        tr.is_unverified_lead = not is_off_tender
        tender_reads.append(tr)

    business_impact_data = build_project_business_impact(project, latest_ai=latest_analysis)

    return InfrastructureProjectDetail(
        **base.model_dump(),
        connectivity_benefits=project.connectivity_benefits,
        real_estate_impact=project.real_estate_impact,
        latest_research_run_id=project.latest_research_run_id,
        deep_research_count=project.deep_research_count or 0,
        last_deep_research_at=project.last_deep_research_at,
        completeness_score=project.completeness_score,
        latest_lifecycle_event=project.latest_lifecycle_event
        or (lifecycle_reads[0].event_summary[:220] if lifecycle_reads else None),
        created_at=project.created_at,
        updated_at=project.updated_at,
        sources=enriched_sources,
        location_mappings=mappings,
        status_history=[ProjectStatusHistoryRead.model_validate(h) for h in project.status_history],
        evidence_claims=[ProjectEvidenceClaimRead.model_validate(c) for c in project.evidence_claims],
        media_items=[ProjectMediaRead.model_validate(m) for m in project.media_items],
        tenders=tender_reads,
        lifecycle_events=lifecycle_reads,
        verification_audit=audit_resp,
        missing_information_alerts=missing_alerts,
        latest_ai_analysis=(
            AIAnalysisRead.model_validate(latest_analysis) if latest_analysis else None
        ),
        business_impact=ProjectBusinessImpactRead(**business_impact_data),
    )


def get_intelligence_overview(db: Session) -> dict:
    """Return read-only Phase 6.11 portfolio overview, 12-location impact analysis, and watchlist."""
    from app.services.automation.report_orchestrator import (
        build_read_only_intelligence_overview,
    )

    return build_read_only_intelligence_overview(db)


def get_project_verification_audit(db: Session, project_id: int) -> VerificationAuditResponse:
    project = db.scalar(
        select(InfrastructureProject)
        .where(InfrastructureProject.id == project_id)
        .options(
            selectinload(InfrastructureProject.sources),
            selectinload(InfrastructureProject.evidence_claims),
            selectinload(InfrastructureProject.tenders),
        )
    )
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Infrastructure project {project_id} not found.",
        )
    return _build_verification_audit_response(project)


def get_project_analyses(db: Session, project_id: int) -> list[AIAnalysisRead]:
    """Return all AI analyses for a project, latest first."""
    project = db.get(InfrastructureProject, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Infrastructure project {project_id} not found.",
        )

    rows = db.scalars(
        select(AIAnalysis)
        .where(AIAnalysis.project_id == project_id)
        .order_by(AIAnalysis.version_number.desc(), AIAnalysis.created_at.desc())
    ).all()
    return [AIAnalysisRead.model_validate(r) for r in rows]


def generate_and_persist_project_report(
    db: Session,
    *,
    project_id: int,
    use_ai: bool = True,
) -> AIAnalysisRead:
    """Generate a new category-adaptive versioned report for an existing project."""
    project = db.get(InfrastructureProject, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Infrastructure project {project_id} not found.",
        )

    engine = AdaptiveProjectReportEngine()
    generated = engine.generate_report(db, project_id=project_id, use_ai=use_ai)
    persisted = persist_versioned_report(
        db,
        project_id=project_id,
        report=generated,
        research_run_id=project.latest_research_run_id,
    )
    return AIAnalysisRead.model_validate(persisted)


def compare_project_reports(
    db: Session,
    *,
    project_id: int,
    from_version: int,
    to_version: int,
) -> ReportComparisonResponse:
    """Compare two preserved report versions for a project."""
    project = db.get(InfrastructureProject, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Infrastructure project {project_id} not found.",
        )

    from_rep = db.scalar(
        select(AIAnalysis).where(
            AIAnalysis.project_id == project_id,
            AIAnalysis.version_number == from_version,
        )
    )
    to_rep = db.scalar(
        select(AIAnalysis).where(
            AIAnalysis.project_id == project_id,
            AIAnalysis.version_number == to_version,
        )
    )
    if not from_rep or not to_rep:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Requested report versions ({from_version}, {to_version}) not found for project {project_id}.",
        )

    diff = compare_report_versions(from_rep, to_rep)
    return ReportComparisonResponse(
        project_id=diff.project_id,
        from_version=diff.from_version,
        to_version=diff.to_version,
        from_report_id=diff.from_report_id,
        to_report_id=diff.to_report_id,
        newly_discovered_information=diff.newly_discovered_information,
        updated_project_facts=diff.updated_project_facts,
        changed_geographic_classifications=diff.changed_geographic_classifications,
        new_sources=diff.new_sources,
        new_conflicting_claims=diff.new_conflicting_claims,
        removed_or_unavailable_information=diff.removed_or_unavailable_information,
        ai_assessment_changes=diff.ai_assessment_changes,
    )


def export_project_report_pdf(
    db: Session,
    *,
    project_id: int,
    report_id: Optional[int] = None,
) -> tuple[bytes, str]:
    """Render a specific or latest project report version as management-ready PDF bytes."""
    stmt = (
        select(InfrastructureProject)
        .where(InfrastructureProject.id == project_id)
        .options(
            selectinload(InfrastructureProject.sources),
            selectinload(InfrastructureProject.location_mappings).selectinload(
                ProjectLocationMapping.location
            ),
            selectinload(InfrastructureProject.evidence_claims),
            selectinload(InfrastructureProject.media_items),
            selectinload(InfrastructureProject.ai_analyses),
        )
    )
    project = db.scalar(stmt)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Infrastructure project {project_id} not found.",
        )

    if report_id is not None:
        report = next((a for a in project.ai_analyses if a.id == report_id), None)
    else:
        report = next((a for a in project.ai_analyses if a.is_latest), None)
        if report is None and project.ai_analyses:
            report = project.ai_analyses[0]

    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No intelligence report found for project {project_id}.",
        )

    pdf_bytes = generate_project_report_pdf(
        project=project,
        report=report,
        sources=project.sources,
        claims=project.evidence_claims,
        media_items=project.media_items,
        location_mappings=project.location_mappings,
    )
    ver = getattr(report, "version_number", 1) or 1
    filename = f"stepsstone_project_{project.id}_report_v{ver}.pdf"
    return pdf_bytes, filename


def get_dashboard_summary(db: Session) -> DashboardSummaryResponse:
    """Aggregate real-time counts and breakdowns for the dashboard."""
    status_rows = db.execute(
        select(InfrastructureProject.status, func.count(InfrastructureProject.id)).group_by(
            InfrastructureProject.status
        )
    ).all()
    status_counts = {row[0]: int(row[1]) for row in status_rows}
    total_projects = sum(status_counts.values())

    ver_rows = db.execute(
        select(
            InfrastructureProject.verification_status,
            func.count(InfrastructureProject.id),
        ).group_by(InfrastructureProject.verification_status)
    ).all()
    ver_counts = {row[0]: int(row[1]) for row in ver_rows}

    cat_rows = db.execute(
        select(InfrastructureProject.category, func.count(InfrastructureProject.id))
        .group_by(InfrastructureProject.category)
        .order_by(func.count(InfrastructureProject.id).desc())
    ).all()
    by_category = [CategoryCount(category=row[0], count=int(row[1])) for row in cat_rows]

    loc_rows = db.execute(
        select(MonitoredLocation.name, func.count(ProjectLocationMapping.project_id))
        .join(ProjectLocationMapping, MonitoredLocation.id == ProjectLocationMapping.location_id)
        .group_by(MonitoredLocation.name)
        .order_by(func.count(ProjectLocationMapping.project_id).desc(), MonitoredLocation.name.asc())
    ).all()
    by_location = [LocationCount(location=row[0], count=int(row[1])) for row in loc_rows]

    latest_run = db.scalar(select(ResearchRun).order_by(ResearchRun.started_at.desc()).limit(1))
    latest_run_dict = None
    if latest_run:
        latest_run_dict = {
            "id": latest_run.id,
            "trigger_type": latest_run.trigger_type,
            "status": latest_run.status,
            "projects_discovered": latest_run.projects_discovered,
            "projects_created": latest_run.projects_created,
            "projects_updated": latest_run.projects_updated,
            "duplicates_skipped": latest_run.duplicates_skipped,
            "model_used": latest_run.model_used,
            "started_at": latest_run.started_at.isoformat(),
            "completed_at": latest_run.completed_at.isoformat() if latest_run.completed_at else None,
        }

    return DashboardSummaryResponse(
        total_projects=total_projects,
        newly_announced_projects=status_counts.get(ProjectStatus.NEW.value, 0),
        ongoing_projects=status_counts.get(ProjectStatus.ONGOING.value, 0),
        completed_projects=status_counts.get(ProjectStatus.COMPLETED.value, 0),
        proposed_projects=status_counts.get(ProjectStatus.PROPOSED.value, 0),
        awaiting_approval_projects=status_counts.get(ProjectStatus.AWAITING_APPROVAL.value, 0),
        verified_projects=ver_counts.get(VerificationStatus.VERIFIED.value, 0),
        unverified_projects=ver_counts.get(VerificationStatus.UNVERIFIED.value, 0),
        by_category=by_category,
        by_location=by_location,
        latest_run=latest_run_dict,
    )
