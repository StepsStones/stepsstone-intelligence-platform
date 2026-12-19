"""Control Centre operational telemetry, coverage, token/cost ledger, and n8n report summary."""

import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.enums import (
    BulkJobStatus,
    ResearchRunStatus,
    RunScope,
    TenderLifecycleStatus,
    TriggerType,
)
from app.models.infrastructure import (
    AIAnalysis,
    InfrastructureProject,
    MonitoredLocation,
    ProjectLocationMapping,
    ResearchRun,
)
from app.models.research_engine import (
    BulkResearchJob,
    ProjectEvidenceClaim,
    ProjectTender,
    TenderStatusHistory,
)
from app.services.intelligence.evidence_verification_service import EvidenceVerificationService


def get_control_centre_metrics(
    db: Session,
    *,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    runs_page: int = 1,
    runs_page_size: int = 10,
    jobs_page: int = 1,
    jobs_page_size: int = 10,
    settings: Optional[Settings] = None,
) -> dict[str, Any]:
    """Build real-time operational observability metrics without leaking credentials."""
    cfg = settings or get_settings()
    now = datetime.now(timezone.utc)
    stale_cutoff = now - timedelta(days=cfg.research_interval_days)

    # 1. Project coverage counts
    total_projects = int(db.scalar(select(func.count(InfrastructureProject.id))) or 0)
    projects_researched = int(
        db.scalar(
            select(func.count(InfrastructureProject.id)).where(
                InfrastructureProject.deep_research_count > 0
            )
        )
        or 0
    )
    projects_requiring_updates = int(
        db.scalar(
            select(func.count(InfrastructureProject.id)).where(
                or_(
                    InfrastructureProject.last_deep_research_at.is_(None),
                    InfrastructureProject.last_deep_research_at < stale_cutoff,
                )
            )
        )
        or 0
    )
    projects_incomplete = int(
        db.scalar(
            select(func.count(InfrastructureProject.id)).where(
                or_(
                    InfrastructureProject.completeness_score.is_(None),
                    InfrastructureProject.completeness_score < 0.75,
                    InfrastructureProject.estimated_cost.is_(None),
                    InfrastructureProject.expected_completion_date.is_(None),
                )
            )
        )
        or 0
    )
    newly_discovered_projects = int(
        db.scalar(
            select(func.count(InfrastructureProject.id)).where(
                InfrastructureProject.status == "new"
            )
        )
        or 0
    )
    projects_with_conflicts = int(
        db.scalar(
            select(func.count(InfrastructureProject.id)).where(
                InfrastructureProject.has_conflicting_claims.is_(True)
            )
        )
        or 0
    )

    # 2. Research runs breakdown & token/cost ledger (optional date window)
    run_stmt = select(ResearchRun)
    if date_from:
        run_stmt = run_stmt.where(ResearchRun.started_at >= date_from)
    if date_to:
        run_stmt = run_stmt.where(ResearchRun.started_at <= date_to)

    run_status_rows = db.execute(
        select(ResearchRun.status, func.count(ResearchRun.id))
        .where(*([ResearchRun.started_at >= date_from] if date_from else []))
        .where(*([ResearchRun.started_at <= date_to] if date_to else []))
        .group_by(ResearchRun.status)
    ).all()
    run_counts = {row[0]: int(row[1]) for row in run_status_rows}
    total_runs = sum(run_counts.values())

    token_row = db.execute(
        select(
            func.sum(ResearchRun.input_tokens),
            func.count(ResearchRun.input_tokens),
            func.sum(ResearchRun.output_tokens),
            func.count(ResearchRun.output_tokens),
            func.sum(ResearchRun.total_tokens),
            func.count(ResearchRun.total_tokens),
            func.sum(ResearchRun.estimated_cost_usd),
            func.count(ResearchRun.estimated_cost_usd),
        )
        .where(*([ResearchRun.started_at >= date_from] if date_from else []))
        .where(*([ResearchRun.started_at <= date_to] if date_to else []))
    ).one()

    in_count = int(token_row[1] or 0)
    out_count = int(token_row[3] or 0)
    tot_count = int(token_row[5] or 0)
    known_cost_count = int(token_row[7] or 0)

    # Preserve SQL NULL as None so unavailable telemetry is never misrepresented as zero
    total_in_tokens: Optional[int] = int(token_row[0] or 0) if in_count > 0 else None
    total_out_tokens: Optional[int] = int(token_row[2] or 0) if out_count > 0 else None
    total_tokens: Optional[int] = int(token_row[4] or 0) if tot_count > 0 else None
    token_usage_available = bool(in_count > 0 or out_count > 0 or tot_count > 0)
    estimated_cost_usd: Optional[Decimal] = (
        Decimal(str(token_row[6])).quantize(Decimal("0.000001"))
        if known_cost_count > 0 and token_row[6] is not None
        else None
    )

    # 3. Bulk research jobs summary
    bulk_rows = db.execute(
        select(BulkResearchJob.status, func.count(BulkResearchJob.id)).group_by(
            BulkResearchJob.status
        )
    ).all()
    bulk_counts = {row[0]: int(row[1]) for row in bulk_rows}

    # 4. Latest timestamps
    latest_run_at = db.scalar(select(func.max(ResearchRun.started_at)))
    latest_deep_at = db.scalar(
        select(func.max(ResearchRun.started_at)).where(
            ResearchRun.run_scope == RunScope.PROJECT_DEEP_RESEARCH.value
        )
    )
    latest_bulk_at = db.scalar(select(func.max(BulkResearchJob.created_at)))
    latest_scheduled_at = db.scalar(
        select(func.max(ResearchRun.started_at)).where(
            ResearchRun.trigger_type.in_(
                [TriggerType.SCHEDULED.value, TriggerType.N8N_WEBHOOK.value]
            )
        )
    )
    # Only project an advisory next schedule date if an automated/webhook schedule has actually executed
    next_advisory = (
        latest_scheduled_at + timedelta(days=cfg.research_interval_days)
        if latest_scheduled_at
        else None
    )

    # 5. Coverage by Category & Phase 5 Research Quality Indicators
    from sqlalchemy.orm import selectinload

    all_projects = list(
        db.scalars(
            select(InfrastructureProject).options(
                selectinload(InfrastructureProject.sources),
                selectinload(InfrastructureProject.evidence_claims),
                selectinload(InfrastructureProject.tenders),
                selectinload(InfrastructureProject.location_mappings).selectinload(
                    ProjectLocationMapping.location
                ),
            )
        ).all()
    )
    from app.models.enums import ChainageConsistencyStatus, GeographicImpactClassification
    from app.services.intelligence.location_intelligence import extract_chainage_validation

    verifier = EvidenceVerificationService()
    officially_verified_projects = 0
    secondary_supported_projects = 0
    missing_sources_projects_count = 0
    verification_discrepancy_projects_count = 0
    projects_with_audited_claims = 0
    projects_with_direct_scope = 0
    projects_with_unverified_coordinates = 0
    chainage_mismatch_projects_count = 0
    verified_coordinates_mappings_count = 0

    for proj in all_projects:
        if not proj.sources:
            missing_sources_projects_count += 1
        if proj.evidence_claims:
            projects_with_audited_claims += 1
        aud = verifier.audit_project(
            project=proj,
            sources=list(proj.sources),
            claims=list(proj.evidence_claims),
            tenders_count=len(proj.tenders),
        )
        if (aud.official_sources_count + aud.tender_portal_sources_count) > 0:
            officially_verified_projects += 1
        elif (aud.independent_news_count + aud.secondary_aggregator_count) > 0:
            secondary_supported_projects += 1
        if aud.status_discrepancy_detected:
            verification_discrepancy_projects_count += 1

        proj_maps = list(proj.location_mappings or [])
        has_direct = any(
            (m.impact_classification == GeographicImpactClassification.DIRECT_SCOPE.value)
            or (m.impact_classification is None and m.relevance_type == "direct")
            for m in proj_maps
        )
        if has_direct:
            projects_with_direct_scope += 1
        has_verified_coord = any(bool(m.coordinates_verified) for m in proj_maps)
        verified_coordinates_mappings_count += sum(1 for m in proj_maps if m.coordinates_verified)
        if proj_maps and not has_verified_coord:
            projects_with_unverified_coordinates += 1
        has_chainage_mismatch = any(
            m.chainage_consistency_status == ChainageConsistencyStatus.MISMATCH_FLAGGED.value
            for m in proj_maps
        )
        if not has_chainage_mismatch:
            named_locs = {m.location.normalized_name for m in proj_maps if m.location}
            ch = extract_chainage_validation(
                f"{proj.project_name} {proj.description or ''} {proj.primary_location or ''}",
                named_locs,
                tender_texts=[t.tender_title for t in (proj.tenders or [])],
            )
            has_chainage_mismatch = (
                ch.consistency_status == ChainageConsistencyStatus.MISMATCH_FLAGGED.value
            )
        if has_chainage_mismatch:
            chainage_mismatch_projects_count += 1

    evidence_verification_coverage_pct = (
        round((officially_verified_projects / total_projects) * 100.0, 1)
        if total_projects > 0
        else 0.0
    )

    run_totals_row = db.execute(
        select(
            func.sum(ResearchRun.projects_created),
            func.sum(ResearchRun.projects_updated),
        )
    ).one()
    projects_created_total = int(run_totals_row[0] or 0)
    projects_updated_total = int(run_totals_row[1] or 0)

    tender_events_count = int(db.scalar(select(func.count(TenderStatusHistory.id))) or 0)
    cancelled_tenders_count = int(
        db.scalar(
            select(func.count(ProjectTender.id)).where(
                ProjectTender.tender_status.in_(
                    [TenderLifecycleStatus.CANCELLED.value, TenderLifecycleStatus.ANNULLED.value]
                )
            )
        )
        or 0
    )
    retendered_tenders_count = int(
        db.scalar(
            select(func.count(ProjectTender.id)).where(
                or_(
                    ProjectTender.tender_status == TenderLifecycleStatus.RE_TENDERED.value,
                    ProjectTender.parent_tender_record_id.is_not(None),
                )
            )
        )
        or 0
    )
    conflicting_claims_total = int(
        db.scalar(
            select(func.count(ProjectEvidenceClaim.id)).where(
                ProjectEvidenceClaim.is_conflicting.is_(True)
            )
        )
        or 0
    )
    cat_agg: dict[str, dict[str, Any]] = {}
    for proj in all_projects:
        entry = cat_agg.setdefault(
            proj.category,
            {
                "category": proj.category,
                "total_projects": 0,
                "deep_researched_projects": 0,
                "verified_projects": 0,
                "completeness_sum": 0.0,
                "completeness_count": 0,
            },
        )
        entry["total_projects"] += 1
        if (proj.deep_research_count or 0) > 0:
            entry["deep_researched_projects"] += 1
        if proj.verification_status == "verified":
            entry["verified_projects"] += 1
        if proj.completeness_score is not None:
            entry["completeness_sum"] += proj.completeness_score
            entry["completeness_count"] += 1

    category_coverage = [
        {
            "category": e["category"],
            "total_projects": e["total_projects"],
            "deep_researched_projects": e["deep_researched_projects"],
            "verified_projects": e["verified_projects"],
            "avg_completeness_score": (
                round(e["completeness_sum"] / e["completeness_count"], 2)
                if e["completeness_count"] > 0
                else None
            ),
        }
        for e in sorted(cat_agg.values(), key=lambda x: x["total_projects"], reverse=True)
    ]

    # 6. Coverage by Monitored Location (all 12 corridors)
    locations = list(
        db.scalars(
            select(MonitoredLocation).order_by(
                MonitoredLocation.priority.asc(), MonitoredLocation.name.asc()
            )
        ).all()
    )
    loc_coverage = []
    for loc in locations:
        maps = list(
            db.scalars(
                select(ProjectLocationMapping).where(ProjectLocationMapping.location_id == loc.id)
            ).all()
        )
        proj_ids = [m.project_id for m in maps]
        researched_in_loc = sum(
            1 for p in all_projects if p.id in proj_ids and (p.deep_research_count or 0) > 0
        )
        direct_count = sum(
            1
            for m in maps
            if m.impact_classification == "Direct Scope" or m.relevance_type == "direct"
        )
        loc_coverage.append(
            {
                "location_id": loc.id,
                "location_name": loc.name,
                "mapped_projects": len(maps),
                "deep_researched_projects": researched_in_loc,
                "direct_scope_count": direct_count,
            }
        )

    # 7. Paginated runs, bulk jobs, and recent errors
    recent_runs = list(
        db.scalars(
            run_stmt.order_by(desc(ResearchRun.started_at), desc(ResearchRun.id))
            .offset((runs_page - 1) * runs_page_size)
            .limit(runs_page_size)
        ).all()
    )
    total_bulk_jobs = int(db.scalar(select(func.count(BulkResearchJob.id))) or 0)
    recent_bulk_jobs = list(
        db.scalars(
            select(BulkResearchJob)
            .order_by(desc(BulkResearchJob.created_at), desc(BulkResearchJob.id))
            .offset((jobs_page - 1) * jobs_page_size)
            .limit(jobs_page_size)
        ).all()
    )
    failed_runs = list(
        db.scalars(
            select(ResearchRun)
            .where(
                ResearchRun.status.in_(
                    [ResearchRunStatus.FAILED.value, ResearchRunStatus.COMPLETED_WITH_ERRORS.value]
                )
            )
            .order_by(desc(ResearchRun.started_at))
            .limit(10)
        ).all()
    )

    return {
        "total_projects": total_projects,
        "projects_researched": projects_researched,
        "projects_requiring_updates": projects_requiring_updates,
        "projects_with_incomplete_evidence": projects_incomplete,
        "newly_discovered_projects": newly_discovered_projects,
        "projects_with_conflicting_claims": projects_with_conflicts,
        "total_research_runs": total_runs,
        "successful_runs": run_counts.get(ResearchRunStatus.COMPLETED.value, 0)
        + run_counts.get(ResearchRunStatus.COMPLETED_WITH_ERRORS.value, 0),
        "failed_runs": run_counts.get(ResearchRunStatus.FAILED.value, 0),
        "running_runs": run_counts.get(ResearchRunStatus.RUNNING.value, 0),
        "projects_created_total": projects_created_total,
        "projects_updated_total": projects_updated_total,
        "officially_verified_projects": officially_verified_projects,
        "secondary_supported_projects": secondary_supported_projects,
        "evidence_verification_coverage_pct": evidence_verification_coverage_pct,
        "tender_events_count": tender_events_count,
        "cancelled_tenders_count": cancelled_tenders_count,
        "retendered_tenders_count": retendered_tenders_count,
        "conflicting_claims_total": conflicting_claims_total,
        "missing_sources_projects_count": missing_sources_projects_count,
        "verification_discrepancy_projects_count": verification_discrepancy_projects_count,
        "pending_bulk_jobs": bulk_counts.get(BulkJobStatus.QUEUED.value, 0),
        "active_bulk_jobs": bulk_counts.get(BulkJobStatus.RUNNING.value, 0),
        "paused_bulk_jobs": bulk_counts.get(BulkJobStatus.PAUSED.value, 0),
        "completed_bulk_jobs": bulk_counts.get(BulkJobStatus.COMPLETED.value, 0)
        + bulk_counts.get(BulkJobStatus.COMPLETED_WITH_ERRORS.value, 0),
        "failed_bulk_jobs": bulk_counts.get(BulkJobStatus.FAILED.value, 0),
        "latest_research_at": latest_run_at,
        "latest_deep_research_at": latest_deep_at,
        "latest_bulk_job_at": latest_bulk_at,
        "scheduled_interval_days": cfg.research_interval_days,
        "schedule_active_verified": False,
        "next_advisory_schedule_at": next_advisory,
        "total_input_tokens": total_in_tokens,
        "total_output_tokens": total_out_tokens,
        "total_tokens": total_tokens,
        "token_usage_available": token_usage_available,
        "estimated_cost_usd": estimated_cost_usd,
        "cost_rates_configured": (
            cfg.openai_input_cost_per_1m_usd > 0 or cfg.openai_output_cost_per_1m_usd > 0
        ),
        "projects_with_direct_scope": projects_with_direct_scope,
        "projects_with_unverified_coordinates": projects_with_unverified_coordinates,
        "chainage_mismatch_projects_count": chainage_mismatch_projects_count,
        "verified_coordinates_mappings_count": verified_coordinates_mappings_count,
        "category_coverage": category_coverage,
        "location_coverage": loc_coverage,
        "recent_errors": [
            {
                "run_id": r.id,
                "target_project_id": r.target_project_id,
                "run_scope": r.run_scope,
                "error_category": r.error_category or "execution_error",
                "error_message": r.error_message or "Unknown error",
                "started_at": r.started_at,
            }
            for r in failed_runs
        ],
        "recent_runs": recent_runs,
        "runs_page": runs_page,
        "runs_total_pages": max(1, math.ceil(total_runs / runs_page_size)) if total_runs else 1,
        "recent_bulk_jobs": recent_bulk_jobs,
        "jobs_page": jobs_page,
        "jobs_total_pages": max(1, math.ceil(total_bulk_jobs / jobs_page_size))
        if total_bulk_jobs
        else 1,
    }


def get_n8n_reports_summary(
    db: Session,
    *,
    bulk_job_id: Optional[int] = None,
    limit: int = 25,
) -> dict[str, Any]:
    """Return structured report metadata & PDF download paths for n8n downstream workflows."""
    stmt = select(AIAnalysis).where(AIAnalysis.is_latest.is_(True))
    if bulk_job_id is not None:
        run_ids = list(
            db.scalars(select(ResearchRun.id).where(ResearchRun.bulk_job_id == bulk_job_id)).all()
        )
        if run_ids:
            stmt = stmt.where(AIAnalysis.research_run_id.in_(run_ids))
        else:
            return {"bulk_job_id": bulk_job_id, "reports_count": 0, "reports": []}

    analyses = list(
        db.scalars(stmt.order_by(desc(AIAnalysis.created_at)).limit(limit)).all()
    )
    items: list[dict[str, Any]] = []
    for rep in analyses:
        proj = db.get(InfrastructureProject, rep.project_id)
        items.append(
            {
                "project_id": rep.project_id,
                "project_name": proj.project_name if proj else f"Project #{rep.project_id}",
                "category": proj.category if proj else None,
                "status": proj.status if proj else None,
                "verification_status": proj.verification_status if proj else None,
                "report_id": rep.id,
                "version_number": rep.version_number,
                "report_title": rep.report_title,
                "confidence_level": rep.confidence_level,
                "confidence_score": rep.confidence_score,
                "total_tokens": rep.total_tokens,
                "estimated_cost_usd": rep.estimated_cost_usd,
                "pdf_download_path": f"/api/v1/projects/{rep.project_id}/reports/{rep.id}/pdf",
                "created_at": rep.created_at,
            }
        )

    return {
        "bulk_job_id": bulk_job_id,
        "reports_count": len(items),
        "reports": items,
    }
