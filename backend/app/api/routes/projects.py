"""API routes for infrastructure projects, dashboard metrics, and AI analyses."""

from datetime import date
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.routes.research import require_n8n_webhook_auth
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.schemas.project import (
    AIAnalysisRead,
    DashboardSummaryResponse,
    InfrastructureIntelligenceOverviewResponse,
    InfrastructureProjectDetail,
    PaginatedProjectsResponse,
    ProjectLifecycleEventRead,
    ProjectTenderRead,
    ProjectTenderUpsertRequest,
    ReportComparisonResponse,
    ReportGenerateRequest,
    VerificationAuditResponse,
)
from app.schemas.research import (
    ProjectDeepResearchRequest,
    ProjectDeepResearchResponse,
    ResearchRunRead,
)
from app.services.automation.security_service import require_automation_admin
from app.services.intelligence.tender_lifecycle_service import (
    TenderLifecycleService,
    TenderUpsertPayload,
)
from app.services.projects import project_query_service
from app.services.research.deep_research_orchestrator import start_project_deep_research

router = APIRouter(prefix="/projects", tags=["Infrastructure Projects"])


@router.get(
    "/summary",
    response_model=DashboardSummaryResponse,
    summary="Get dashboard summary metrics",
)
def get_projects_summary(db: Session = Depends(get_db)) -> DashboardSummaryResponse:
    """Return aggregate infrastructure project counts by status, category, and location."""
    return project_query_service.get_dashboard_summary(db)


@router.get(
    "/intelligence-overview",
    response_model=InfrastructureIntelligenceOverviewResponse,
    summary="Get read-only Phase 6.11 portfolio, 12-location, and StepsStone business intelligence overview",
)
def get_intelligence_overview(
    db: Session = Depends(get_db),
) -> InfrastructureIntelligenceOverviewResponse:
    """Return strictly read-only intelligence overview, location impact profiles, charts, and watchlist."""
    return InfrastructureIntelligenceOverviewResponse(
        **project_query_service.get_intelligence_overview(db)
    )


@router.get(
    "",
    response_model=PaginatedProjectsResponse,
    summary="List, search, and filter infrastructure projects",
)
def list_infrastructure_projects(
    q: Optional[str] = Query(default=None, description="Search project name, authority, or location"),
    location: Optional[str] = Query(default=None, description="Filter by location name"),
    category: Optional[str] = Query(default=None, description="Filter by infrastructure category"),
    status: Optional[str] = Query(
        default=None,
        description="Filter by status (new, ongoing, completed, proposed, awaiting_approval)",
    ),
    verification_status: Optional[str] = Query(
        default=None,
        description="Filter by verification status (verified, partially_verified, unverified)",
    ),
    tender_status: Optional[str] = Query(
        default=None,
        description="Filter by tender lifecycle status (e.g. Cancelled, Awarded, Re-Tendered, Not Published)",
    ),
    geographic_impact: Optional[str] = Query(
        default=None,
        description="Filter by StepsStone geographic impact tier (e.g. Direct Scope, Indirect Corridor Association)",
    ),
    announcement_date_from: Optional[date] = Query(default=None),
    announcement_date_to: Optional[date] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    sort_by: str = Query(
        default="last_researched_at",
        pattern="^(last_researched_at|announcement_date|project_name|created_at)$",
    ),
    sort_order: str = Query(default="desc", pattern="^(asc|desc)$"),
    db: Session = Depends(get_db),
) -> PaginatedProjectsResponse:
    """Search and filter infrastructure projects with pagination."""
    return project_query_service.list_projects(
        db,
        q=q,
        location=location,
        category=category,
        project_status=status,
        verification_status=verification_status,
        tender_status=tender_status,
        geographic_impact=geographic_impact,
        announcement_date_from=announcement_date_from,
        announcement_date_to=announcement_date_to,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.get(
    "/{project_id}",
    response_model=InfrastructureProjectDetail,
    summary="Get infrastructure project details",
)
def get_project_details(
    project_id: int,
    db: Session = Depends(get_db),
) -> InfrastructureProjectDetail:
    """Return full details, sources, location mappings, status history, and AI analysis."""
    return project_query_service.get_project_detail(db, project_id)


@router.get(
    "/{project_id}/analysis",
    response_model=list[AIAnalysisRead],
    summary="Get AI intelligence analysis for a project",
)
def get_project_analysis(
    project_id: int,
    db: Session = Depends(get_db),
) -> list[AIAnalysisRead]:
    """Return all AI intelligence analyses generated for a project, newest first."""
    return project_query_service.get_project_analyses(db, project_id)


@router.get(
    "/{project_id}/verification-audit",
    response_model=VerificationAuditResponse,
    summary="Get deterministic claim-level and project-level evidence verification audit",
)
def get_project_verification_audit(
    project_id: int,
    db: Session = Depends(get_db),
) -> VerificationAuditResponse:
    """Compute source tier breakdown, syndication flags, claim outcomes, and transparent score."""
    return project_query_service.get_project_verification_audit(db, project_id)


@router.get(
    "/{project_id}/tenders",
    response_model=list[ProjectTenderRead],
    summary="List tender lifecycle records and transition history for a project",
)
def list_project_tenders(
    project_id: int,
    db: Session = Depends(get_db),
) -> list[ProjectTenderRead]:
    """Return tracked tenders for an infrastructure project, strictly decoupled from project status."""
    detail = project_query_service.get_project_detail(db, project_id)
    return detail.tenders


@router.post(
    "/{project_id}/tenders",
    response_model=ProjectTenderRead,
    status_code=201,
    summary="Record or update a tender lifecycle milestone for a project",
    dependencies=[Depends(require_n8n_webhook_auth)],
)
def upsert_project_tender(
    project_id: int,
    payload: ProjectTenderUpsertRequest,
    db: Session = Depends(get_db),
) -> ProjectTenderRead:
    """Record tender publication, corrigenda, award, cancellation, or re-tender cleanly."""
    from fastapi import HTTPException

    try:
        tender = TenderLifecycleService().record_or_update_tender(
            db,
            project_id=project_id,
            payload=TenderUpsertPayload(**payload.model_dump()),
        )
        db.commit()
        db.refresh(tender)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ProjectTenderRead.model_validate(tender)


@router.get(
    "/{project_id}/lifecycle-events",
    response_model=list[ProjectLifecycleEventRead],
    summary="List evidence-backed project lifecycle change events",
)
def list_project_lifecycle_events(
    project_id: int,
    db: Session = Depends(get_db),
) -> list[ProjectLifecycleEventRead]:
    """Return structured milestone transitions derived from stored evidence and history."""
    detail = project_query_service.get_project_detail(db, project_id)
    return detail.lifecycle_events


@router.post(
    "/{project_id}/deep-research",
    response_model=ProjectDeepResearchResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Trigger targeted Deep Research for an individual project",
    dependencies=[Depends(require_automation_admin)],
)
def trigger_project_deep_research(
    project_id: int,
    background_tasks: BackgroundTasks,
    payload: ProjectDeepResearchRequest = ProjectDeepResearchRequest(),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ProjectDeepResearchResponse:
    """Execute GPT-6.2 Astra Deep Research, enrichment, and versioned report for one project."""
    run, report_id = start_project_deep_research(
        db,
        project_id=project_id,
        trigger_type=payload.trigger_type,
        idempotency_key=payload.idempotency_key,
        background=payload.background,
        allow_concurrent=payload.allow_concurrent,
        use_ai_report=payload.use_ai_report,
        background_tasks=background_tasks,
        settings=settings,
    )
    msg = (
        f"Deep research run #{run.id} started in the background for project #{project_id}."
        if run.status == "running"
        else f"Deep research run #{run.id} {run.status} for project #{project_id}."
    )
    return ProjectDeepResearchResponse(
        run=ResearchRunRead.model_validate(run),
        project_id=project_id,
        report_id=report_id,
        message=msg,
    )


@router.post(
    "/{project_id}/reports/generate",
    response_model=AIAnalysisRead,
    status_code=status.HTTP_201_CREATED,
    summary="Generate and persist a new versioned adaptive project report",
)
def generate_project_report(
    project_id: int,
    payload: ReportGenerateRequest = ReportGenerateRequest(),
    db: Session = Depends(get_db),
) -> AIAnalysisRead:
    """Generate a category-adapted versioned report from stored project evidence."""
    return project_query_service.generate_and_persist_project_report(
        db, project_id=project_id, use_ai=payload.use_ai
    )


@router.get(
    "/{project_id}/reports/compare",
    response_model=ReportComparisonResponse,
    summary="Compare two historical report versions",
)
def compare_project_report_versions(
    project_id: int,
    from_version: int = Query(..., ge=1),
    to_version: int = Query(..., ge=1),
    db: Session = Depends(get_db),
) -> ReportComparisonResponse:
    """Compare verified facts, locations, sources, conflicts, and AI assessments across versions."""
    return project_query_service.compare_project_reports(
        db,
        project_id=project_id,
        from_version=from_version,
        to_version=to_version,
    )


@router.get(
    "/{project_id}/reports/latest/pdf",
    summary="Download latest project intelligence report as PDF",
)
def download_latest_project_report_pdf(
    project_id: int,
    db: Session = Depends(get_db),
) -> Response:
    """Render the latest intelligence report for a project as a downloadable PDF."""
    pdf_bytes, filename = project_query_service.export_project_report_pdf(
        db, project_id=project_id
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/{project_id}/reports/{report_id}/pdf",
    summary="Download a specific report version as PDF",
)
def download_project_report_pdf_by_id(
    project_id: int,
    report_id: int,
    db: Session = Depends(get_db),
) -> Response:
    """Render a specific historical report version for a project as a downloadable PDF."""
    pdf_bytes, filename = project_query_service.export_project_report_pdf(
        db, project_id=project_id, report_id=report_id
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
