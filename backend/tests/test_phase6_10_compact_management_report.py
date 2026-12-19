"""Phase 6.10 Offline Acceptance Tests: Compact <=10-Page Management PDF & Source Rules."""

import re
import smtplib
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.seed import seed_default_locations
from app.db.session import get_db
from app.main import create_app
from app.models.automation import AutomationExecution
from app.models.enums import (
    InfrastructureCategory,
    ProjectStatus,
    VerificationStatus,
)
from app.models.infrastructure import (
    AIAnalysis,
    InfrastructureProject,
    InfrastructureSource,
    MonitoredLocation,
    ProjectLocationMapping,
    ProjectStatusHistory,
)
from app.services.automation.report_orchestrator import (
    generate_existing_data_consolidated_pdf,
    is_project_specific_official_source,
)
from app.services.intelligence.deduplication import compute_dedup_fingerprint
from tests.test_phase6_3_automatic_reports import _decode_pdf_text


@pytest.fixture()
def phase610_env(tmp_path, monkeypatch):
    def _forbid(*args, **kwargs):
        raise AssertionError("External OpenAI/SMTP calls are strictly forbidden in Phase 6.10 tests!")

    monkeypatch.setattr("openai.OpenAI", _forbid)
    monkeypatch.setattr("openai.AsyncOpenAI", _forbid)
    monkeypatch.setattr(smtplib, "SMTP", _forbid)
    monkeypatch.setattr(smtplib, "SMTP_SSL", _forbid)

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSession()
    seed_default_locations(db)
    locs = list(db.scalars(select(MonitoredLocation).order_by(MonitoredLocation.id.asc())).all())

    # Seed realistic 45-project portfolio across all 12 locations mixing:
    # - genuine project-specific official docs (idx % 3 == 1 -> 15 projects, plus extra official multi-source)
    # - generic authority homepages (idx % 6 == 2 -> treated as NOT project-specific)
    # - secondary news sources (idx % 3 == 0, including one erroneously flagged is_official=True to test guard)
    # - missing sources completely (idx == 45)
    for idx in range(1, 46):
        loc = locs[(idx - 1) % len(locs)]
        p = InfrastructureProject(
            project_name=f"Chennai Growth Node Project #{idx:02d} near {loc.name}",
            normalized_name=f"chennai growth node project {idx} {loc.name.lower()}",
            category=(
                InfrastructureCategory.METRO_RAIL.value
                if idx % 3 == 1
                else (
                    InfrastructureCategory.HIGHWAY.value
                    if idx % 3 == 2
                    else InfrastructureCategory.WATER_INFRASTRUCTURE.value
                )
            ),
            description=f"Multi-corridor mobility and utility expansion project serving {loc.name}.",
            announcing_authority="CMRL" if idx % 2 else "NHAI",
            announcement_date=date(2026, 2, 10) if idx % 4 != 0 else None,
            expected_completion_date="Dec 2028" if idx % 5 != 0 else None,
            status=ProjectStatus.ONGOING.value if idx % 2 else ProjectStatus.PROPOSED.value,
            estimated_cost=f"₹{450 + idx * 15} crore" if idx % 6 != 0 else None,
            primary_location=loc.name,
            district="Chengalpattu",
            connectivity_benefits=f"Strengthens road/rail link around {loc.name}.",
            real_estate_impact=f"Improves regional transit access near {loc.name}.",
            verification_status=(
                VerificationStatus.VERIFIED.value
                if idx % 3 == 1
                else (
                    VerificationStatus.PARTIALLY_VERIFIED.value
                    if idx % 5 == 0
                    else VerificationStatus.UNVERIFIED.value
                )
            ),
            dedup_fingerprint=compute_dedup_fingerprint(f"Proj #{idx}", "CMRL", loc.name, None),
        )
        db.add(p)
        db.flush()
        db.add(
            ProjectLocationMapping(
                project_id=p.id,
                location_id=loc.id,
                relevance_type="direct",
                impact_classification="Direct Scope",
                evidence_basis=f"Direct alignment in {loc.name}.",
            )
        )
        if idx == 1:
            db.add(
                ProjectStatusHistory(
                    project_id=p.id,
                    previous_status=ProjectStatus.PROPOSED.value,
                    new_status=ProjectStatus.ONGOING.value,
                    change_summary="Tender awarded and civil works started.",
                )
            )
            db.add(
                AIAnalysis(
                    project_id=p.id,
                    version_number=1,
                    report_title="Preserved Historical V1",
                    executive_summary="Historical report preserved intact.",
                    infrastructure_details="Historical details",
                    geographic_relevance=loc.name,
                    connectivity_benefits="Transit link",
                    real_estate_opportunities="Monitor",
                    risks_and_limitations="None",
                    recommended_monitoring_action="Track",
                    confidence_level="high",
                    confidence_score=0.92,
                    is_latest=True,
                )
            )

        if idx == 45:
            continue
        elif idx % 6 == 2:
            # Generic authority portal URLs -> MUST NOT pass as project-specific official source
            portal_url = (
                "https://chennaimetrorail.org/tender/"
                if idx % 12 == 2
                else "https://sipcotweb.tn.gov.in/Sector"
            )
            portal_title = (
                "Tender | CMRL - Welcome to Chennai Metro Rail"
                if idx % 12 == 2
                else "SIPCOT | State Industries Promotion Corporation of Tamil Nadu"
            )
            db.add(
                InfrastructureSource(
                    project_id=p.id,
                    source_title=portal_title,
                    source_url=portal_url,
                    source_domain="chennaimetrorail.org" if idx % 12 == 2 else "sipcotweb.tn.gov.in",
                    source_organization="CMRL" if idx % 12 == 2 else "SIPCOT",
                    source_type="government",
                    is_official=True,
                    verification_status=VerificationStatus.UNVERIFIED.value,
                )
            )
        elif idx % 3 == 0:
            # News domain (plus test idx==6 erroneously flagged is_official=True -> must be treated as Secondary)
            db.add(
                InfrastructureSource(
                    project_id=p.id,
                    source_title=f"DT Next Report: Corridor Project #{idx}",
                    source_url=f"https://www.dtnext.in/news/chennai/project-{idx}",
                    source_domain="dtnext.in",
                    source_organization="DT Next",
                    source_type="news",
                    is_official=(idx == 6),
                    verification_status=VerificationStatus.UNVERIFIED.value,
                )
            )
        else:
            # Genuine project-specific official government/agency announcement
            db.add(
                InfrastructureSource(
                    project_id=p.id,
                    source_title=f"CMRL Official Notice TDR-{idx:02d} (₹{500 + idx} Crore)",
                    source_url=f"https://chennaimetrorail.org/wp-content/uploads/2026/11/TDR-{idx:02d}.pdf",
                    source_domain="chennaimetrorail.org",
                    source_organization="CMRL",
                    source_type="government",
                    is_official=True,
                    published_date=date(2026, 11, 5),
                    verification_status=VerificationStatus.VERIFIED.value,
                )
            )
    db.commit()

    cfg = Settings(
        openai_api_key="",
        openai_model="gpt-6.2-astra",
        n8n_webhook_secret="p610-n8n-secret",
        automation_admin_api_key="p610-admin-secret",
        automation_enabled=False,
        smtp_enabled=False,
        reports_storage_dir=str(tmp_path / "p610_pdfs"),
    )
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: cfg
    client = TestClient(app)
    yield client, db, cfg
    db.close()


def test_phase610_compact_10_page_pdf_source_validation_links_and_preservation(phase610_env):
    client, db, cfg = phase610_env

    # DB counts snapshot before generation
    before_projects = db.scalar(select(func.count(InfrastructureProject.id)))
    before_sources = db.scalar(select(func.count(InfrastructureSource.id)))
    before_analyses = db.scalar(select(func.count(AIAnalysis.id)))
    before_execs = db.scalar(select(func.count(AutomationExecution.id)))

    result = generate_existing_data_consolidated_pdf(db, settings=cfg)
    pdf_bytes = result["pdf_path"].read_bytes()
    assert pdf_bytes.startswith(b"%PDF-1.")

    # 1. Strict <= 10-page limit & Page X of Y numbering
    page_count = len(re.findall(rb"/Type\s*/Page\b", pdf_bytes))
    assert 1 <= page_count <= 10, f"Consolidated PDF must be <= 10 pages, got {page_count}"

    txt = _decode_pdf_text(pdf_bytes)
    assert f"Page 1 of {page_count}" in txt
    assert f"Page {page_count} of {page_count}" in txt
    assert "Rs. " in txt
    assert "\u25a0" not in txt

    # 2. All 12 monitored locations represented
    for loc_name in (
        "Poonamallee",
        "Sriperumbudur",
        "Oragadam",
        "Chengalpattu",
        "Tambaram",
        "ECR",
        "OMR",
        "Kattupakkam",
        "Porur",
        "Sunguvarchatram",
        "Maraimalai Nagar",
        "Guduvanchery",
    ):
        assert loc_name in txt

    # 3. All 45 projects represented in Sections 4 & 5
    for pid in range(1, 46):
        assert f"#{pid}" in txt, f"Project #{pid} missing from compact PDF"

    # 4. Mandatory project columns & Source Register columns
    for col_hdr in (
        "Project ID",
        "Project Name",
        "Project ID and Name",
        "Status",
        "Primary Location",
        "Impact Corridors",
        "Business Relevance",
        "Verification",
        "Official Source Title",
        "Issuing Authority",
        "Source Date",
        "Verification Status",
    ):
        assert col_hdr in txt, f"Required header {col_hdr!r} missing"

    # 5 & 9. Valid clickable official source hyperlinks & internal anchors
    uri_targets = [
        u.decode("latin-1", errors="ignore")
        for u in re.findall(rb"/URI\s*\(([^)]+)\)", pdf_bytes)
    ]
    assert len(uri_targets) >= 20
    assert "https://chennaimetrorail.org/wp-content/uploads/2026/11/TDR-01.pdf" in uri_targets
    assert "https://chennaimetrorail.org/wp-content/uploads/2026/11/TDR-07.pdf" in uri_targets
    assert b"/Subtype /Link" in pdf_bytes
    assert b"/GoTo" in pdf_bytes or b"/Dest" in pdf_bytes

    # 6, 7 & 8. Generic homepages and news sites NEVER promoted as official project-specific sources
    summary = result["management_summary"]
    by_id = {dp["id"]: dp for dp in summary["detailed_projects"]}

    # idx=1 -> genuine official document
    assert by_id[1]["has_official_project_specific_source"] is True
    assert "CMRL Official Notice TDR-01" in by_id[1]["official_source_title"]
    assert by_id[1]["previous_status"] == "proposed"

    # idx=2 -> generic portal URL (`chennaimetrorail.org/tender/`) must NOT qualify
    assert by_id[2]["has_official_project_specific_source"] is False
    assert by_id[2]["official_source_title"] == "Official project-specific source not available."
    assert by_id[2]["official_source_url"] is None
    assert len(by_id[2]["generic_portal_sources"]) == 1

    # idx=6 -> news outlet erroneously flagged is_official=True MUST be downgraded to Secondary News
    assert by_id[6]["has_official_project_specific_source"] is False
    assert by_id[6]["official_source_title"] == "Official project-specific source not available."
    assert len(by_id[6]["secondary_sources"]) == 1
    assert "Secondary News" in by_id[6]["secondary_sources"][0]["classification"]

    # idx=45 -> zero sources stored
    assert by_id[45]["has_official_project_specific_source"] is False
    assert by_id[45]["official_source_title"] == "Official project-specific source not available."
    assert "Official project-specific document unavailable in current records." in txt

    # Direct unit test of strict validator
    src_rows = list(db.scalars(select(InfrastructureSource)).all())
    bad_news = next(s for s in src_rows if "dtnext.in" in s.source_url and s.is_official)
    bad_portal = next(s for s in src_rows if s.source_url.endswith("/tender/"))
    good_doc = next(s for s in src_rows if "TDR-01.pdf" in s.source_url)
    assert is_project_specific_official_source(bad_news) is False
    assert is_project_specific_official_source(bad_portal) is False
    assert is_project_specific_official_source(good_doc) is True

    # 11. Historical AIAnalysis v1 preserved & accessible
    v1 = db.scalar(select(AIAnalysis).where(AIAnalysis.project_id == 1, AIAnalysis.version_number == 1))
    assert v1 is not None and v1.report_title == "Preserved Historical V1"

    # Dashboard preview summary reflects current accurate counts (excluding portals & news)
    dash = client.get("/api/v1/automation/dashboard").json()
    prs = dash["reports_overview"]["portfolio_report_summary"]
    assert prs["report_version"] == "4.0-premium-10p"
    assert prs["projects_covered"] == 45
    assert prs["locations_covered"] == 12
    assert prs["projects_with_official_source"] + prs["projects_missing_official_source"] == 45
    assert prs["projects_with_official_source"] == sum(
        1 for dp in summary["detailed_projects"] if dp["has_official_project_specific_source"]
    )

    # 12 & 15. DB integrity preserved and zero automation executions triggered
    assert db.scalar(select(func.count(InfrastructureProject.id))) == before_projects
    assert db.scalar(select(func.count(InfrastructureSource.id))) == before_sources
    assert db.scalar(select(func.count(AIAnalysis.id))) == before_analyses
    assert db.scalar(select(func.count(AutomationExecution.id))) == before_execs == 0
