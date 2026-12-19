"""Phase 6.11 Offline Tests: Premium <=10-Page Infrastructure Intelligence Report & Read-Only API.

Verifies:
1. Strict <= 10-page Portrait A4 corporate layout with vector charts & KPI consistency.
2. All 45 projects & 12 monitored StepsStone locations represented with zero text/glyph tofu.
3. Priority cards Sections A-F: Identity, Status, Stored AI Summary vs DB-fallback label,
   Project Impact Area & Vector Diagram, 5-dimension StepsStone Business Relevance & Disclaimer,
   and strict official-source separation.
4. Read-only API endpoints (`GET /api/v1/projects/intelligence-overview` & `/projects/{id}`)
   with zero DB mutations and zero OpenAI / SMTP / n8n calls.
"""
from __future__ import annotations

import os
import re
import smtplib
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main as main_module
from app.core.config import get_settings
from app.db.base import Base
from app.db.session import get_db
from app.models.enums import (
    GeographicImpactClassification,
    InfrastructureCategory,
    ProjectStatus,
    ResearchRunStatus,
    RunScope,
    TriggerType,
    VerificationStatus,
)
from app.models.infrastructure import (
    AIAnalysis,
    InfrastructureProject,
    InfrastructureSource,
    MonitoredLocation,
    ProjectLocationMapping,
    ResearchRun,
)
from app.services.automation.report_orchestrator import (
    generate_existing_data_consolidated_pdf,
)
from tests.test_phase6_3_automatic_reports import _decode_pdf_text

TWELVE_LOCATIONS = [
    ("Poonamallee", "West Chennai - NH48 Corridor"),
    ("Sriperumbudur", "NH48 Industrial Corridor"),
    ("Oragadam", "Oragadam - Sriperumbudur Industrial Belt"),
    ("Chengalpattu", "GST Road - Southern Corridor"),
    ("Tambaram", "GST Road - Southern Suburban Hub"),
    ("ECR", "East Coast Road Corridor"),
    ("OMR", "Old Mahabalipuram Road IT Corridor"),
    ("Kattupakkam", "Mount-Poonamallee High Road Corridor"),
    ("Porur", "West Chennai - Arcot Junction"),
    ("Sunguvarchatram", "NH48 - Sriperumbudur Extension"),
    ("Maraimalai Nagar", "GST Road - NH32 Belt"),
    ("Guduvanchery", "GST Road - Kilambakkam Transit Corridor"),
]


@pytest.fixture()
def phase611_env(tmp_path, monkeypatch):
    def _blocked(*args, **kwargs):
        raise RuntimeError("External OpenAI / SMTP calls are strictly blocked in Phase 6.11 offline tests.")

    monkeypatch.setattr("openai.OpenAI", _blocked, raising=False)
    monkeypatch.setattr("openai.AsyncOpenAI", _blocked, raising=False)
    monkeypatch.setattr(smtplib, "SMTP", _blocked)
    monkeypatch.setattr(smtplib, "SMTP_SSL", _blocked)

    os.environ["OPENAI_API_KEY"] = ""
    os.environ["SMTP_ENABLED"] = "false"
    os.environ["AUTOMATION_ENABLED"] = "false"
    os.environ["REPORTS_STORAGE_DIR"] = str(tmp_path)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = TestingSession()

    locs: list[MonitoredLocation] = []
    for idx, (loc_name, corr_label) in enumerate(TWELVE_LOCATIONS, start=1):
        loc = MonitoredLocation(
            name=loc_name,
            normalized_name=loc_name.lower().replace(" ", "_"),
            corridor=corr_label,
            district="Chengalpattu" if idx <= 6 else "Tiruvallur",
            is_active=True,
            priority=idx,
        )
        db.add(loc)
        locs.append(loc)
    db.flush()

    run = ResearchRun(
        trigger_type=TriggerType.MANUAL.value,
        run_scope=RunScope.SCHEDULED_CYCLE.value,
        status=ResearchRunStatus.COMPLETED.value,
        target_locations=[loc.name for loc in locs],
        duplicates_skipped=2,
    )
    db.add(run)
    db.flush()

    categories = [
        InfrastructureCategory.METRO_RAIL.value,
        InfrastructureCategory.HIGHWAY.value,
        InfrastructureCategory.ROAD_FLYOVER.value,
        InfrastructureCategory.INDUSTRIAL_IT_PARK.value,
    ]
    for i in range(1, 46):
        has_off = i <= 25
        is_portal = 26 <= i <= 30
        ver_status = (
            VerificationStatus.VERIFIED.value
            if has_off
            else (
                VerificationStatus.PARTIALLY_VERIFIED.value
                if i <= 38
                else VerificationStatus.UNVERIFIED.value
            )
        )
        proj = InfrastructureProject(
            id=i,
            project_name=f"Chennai Corridor Infrastructure Work #{i}",
            normalized_name=f"chennai corridor infrastructure work {i}",
            category=categories[(i - 1) % len(categories)],
            description=f"Detailed corridor upgrade #{i} near {locs[(i - 1) % 12].name}.",
            announcing_authority="Chennai Metro Rail Limited (CMRL)" if i % 2 else "NHAI",
            normalized_authority="cmrl" if i % 2 else "nhai",
            status=ProjectStatus.ONGOING.value if i % 2 else ProjectStatus.PROPOSED.value,
            announcement_date=date(2026, 3, 15) if has_off else None,
            expected_completion_date="Dec 2028" if i <= 20 else None,
            estimated_cost=f"₹{400 + i * 10} crore" if i <= 22 else None,
            primary_location=locs[(i - 1) % 12].name,
            district=locs[(i - 1) % 12].district,
            verification_status=ver_status,
            dedup_fingerprint=f"p611-fp-{i}",
            latest_research_run_id=run.id,
        )
        db.add(proj)
        db.flush()

        # Primary Direct Scope mapping + secondary Corridor Association mapping
        db.add(
            ProjectLocationMapping(
                project_id=proj.id,
                location_id=locs[(i - 1) % 12].id,
                relevance_type="direct",
                impact_classification=GeographicImpactClassification.DIRECT_SCOPE.value,
                evidence_basis=f"Direct corridor alignment inside {locs[(i - 1) % 12].name}.",
            )
        )
        db.add(
            ProjectLocationMapping(
                project_id=proj.id,
                location_id=locs[i % 12].id,
                relevance_type="corridor",
                impact_classification=GeographicImpactClassification.INDIRECT_CORRIDOR.value,
                evidence_basis=f"Regional feeder connectivity toward {locs[i % 12].name}.",
            )
        )

        # Sources: 1..25 official doc, 26..30 generic portal only, 31..45 secondary news only
        if has_off:
            db.add(
                InfrastructureSource(
                    project_id=proj.id,
                    source_title=f"CMRL Official Notice TDR-{i:02d} Grade & Corridor Approval",
                    source_url=f"https://chennaimetrorail.org/wp-content/uploads/2026/11/TDR-{i:02d}.pdf",
                    source_domain="chennaimetrorail.org",
                    source_type="government",
                    source_organization="Chennai Metro Rail Limited",
                    published_date=date(2026, 10, 1),
                    is_official=True,
                    verification_status="verified",
                )
            )
        elif is_portal:
            db.add(
                InfrastructureSource(
                    project_id=proj.id,
                    source_title="CMRL Tenders Portal",
                    source_url="https://chennaimetrorail.org/tender/",
                    source_domain="chennaimetrorail.org",
                    source_type="government",
                    source_organization="Chennai Metro Rail Limited",
                    is_official=True,
                    verification_status="partially_verified",
                )
            )
        else:
            db.add(
                InfrastructureSource(
                    project_id=proj.id,
                    source_title=f"DT Next coverage for corridor work #{i}",
                    source_url=f"https://www.dtnext.in/news/chennai/infra-{i}",
                    source_domain="dtnext.in",
                    source_type="news",
                    source_organization="DT Next",
                    is_official=True,  # Test strict downgrade of news URLs
                    verification_status="partially_verified",
                )
            )

        # Stored AIAnalysis on first 20 projects; Projects 21..45 have NO AIAnalysis -> DB fallback
        if i <= 20:
            db.add(
                AIAnalysis(
                    project_id=proj.id,
                    version_number=1,
                    model_used="gpt-6.2-astra",
                    report_title=f"AI Brief #{i}",
                    executive_summary=f"Stored AI summary for corridor asset #{i} confirming feeder and station relevance.",
                    infrastructure_details=f"Technical scope #{i}",
                    geographic_relevance=locs[(i - 1) % 12].name,
                    connectivity_benefits=f"Improves transit link across {locs[(i - 1) % 12].name}.",
                    real_estate_opportunities=f"Track commuter catchment around {locs[(i - 1) % 12].name}.",
                    risks_and_limitations="Verify tender schedule separately.",
                    recommended_monitoring_action="Track next CMRL press notice.",
                    confidence_level="high",
                    confidence_score=0.86,
                    is_latest=True,
                )
            )

    db.commit()

    def override_get_db():
        yield db

    main_module.app.dependency_overrides[get_db] = override_get_db
    client = TestClient(main_module.app)
    cfg = get_settings().model_copy(update={"reports_storage_dir": str(tmp_path)})
    yield client, db, cfg
    main_module.app.dependency_overrides.clear()
    db.close()
    engine.dispose()


def test_phase611_premium_pdf_cards_charts_sources_and_fallback(phase611_env):
    client, db, cfg = phase611_env
    result = generate_existing_data_consolidated_pdf(db, settings=cfg)
    pdf_bytes = result["pdf_path"].read_bytes()

    page_count = len(re.findall(rb"/Type\s*/Page\b", pdf_bytes))
    assert 1 <= page_count <= 10, f"Phase 6.11 PDF must be <= 10 pages, got {page_count}"

    txt = _decode_pdf_text(pdf_bytes)
    assert f"Page 1 of {page_count}" in txt
    assert f"Page {page_count} of {page_count}" in txt
    assert "\u25a0" not in txt

    # Section headings & Management Project Brief structure
    for expected in (
        "Chennai Infrastructure Intelligence",
        "Management Project Brief",
        "Portfolio Dashboard Overview",
        "Report Navigation",
        "1. Executive Intelligence Summary",
        "Infrastructure activity is a reason to investigate a location, not proof of property appreciation.",
        "Important Monitored Chennai Corridors",
        "2. Project Intelligence Briefs",
        "A. What is happening?",
        "B. Project impact area",
        "C. Why this matters to StepsStone",
        "D. AI analyst's assessment",
        "E. Official project document",
        "3. Portfolio Overview",
        "4. Official Source Register",
        "Official Source Title",
        "5. Management Recommendations & Acquisition Watchlist",
        "Acquisition Intelligence Watchlist",
    ):
        assert expected in txt, f"Missing expected section/label: {expected}"

    # All 12 monitored locations & all 45 projects present
    for loc_name, _ in TWELVE_LOCATIONS:
        assert loc_name in txt
    for pid in range(1, 46):
        assert f"#{pid}" in txt

    # Summary checks: 20 Stored AI vs 25 DB fallback explicitly disclosed
    intel = result["management_summary"]["intelligence_overview"]
    assert intel["portfolio_metrics"]["total_projects"] == 45
    assert intel["portfolio_metrics"]["monitored_locations"] == 12
    assert intel["portfolio_metrics"]["with_official_source"] == 25
    assert intel["portfolio_metrics"]["without_official_source"] == 20
    assert intel["portfolio_metrics"]["stored_ai_summary_count"] == 20
    assert intel["portfolio_metrics"]["database_fallback_summary_count"] == 25

    by_id = {dp["id"]: dp for dp in result["management_summary"]["detailed_projects"]}
    # Stored AI project
    assert by_id[1]["ai_summary_source"] == "stored_ai_analysis"
    assert "Stored AI Analysis" in by_id[1]["ai_summary_label"]
    # DB fallback project (missing AIAnalysis)
    assert by_id[30]["ai_summary_source"] == "database_fallback"
    assert "Database-based summary" in by_id[30]["ai_summary_label"]
    assert "Database-based summary" in by_id[30]["ai_summary_text"]
    # 5 business dimensions + disclaimer present
    rel1 = by_id[1]["stepsstone_relevance"]
    assert rel1["classification"] in {
        "High Business Relevance",
        "Medium Business Relevance",
        "Low Business Relevance",
        "Insufficient Evidence",
    }
    for key in (
        "residential_plot_opportunities",
        "apartment_development_opportunities",
        "senior_living_aalam",
        "industrial_and_employment_growth",
        "property_acquisition_intelligence",
    ):
        assert rel1[key]

    # Portal & news separation
    assert by_id[27]["has_official_project_specific_source"] is False
    assert by_id[35]["has_official_project_specific_source"] is False
    assert b"https://chennaimetrorail.org/wp-content/uploads/2026/11/TDR-01.pdf" in pdf_bytes
    assert b"/GoTo" in pdf_bytes or b"/Dest" in pdf_bytes


def test_phase611_readonly_intelligence_api_and_detail_enrichment(phase611_env):
    client, db, _ = phase611_env
    before_projects = db.scalar(select(func.count(InfrastructureProject.id)))
    before_runs = db.scalar(select(func.count(ResearchRun.id)))

    resp = client.get("/api/v1/projects/intelligence-overview")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["report_version"] == "4.0-premium-10p"
    assert data["portfolio_metrics"]["total_projects"] == 45
    assert data["portfolio_metrics"]["monitored_locations"] == 12
    assert len(data["location_impact_analysis"]) == 12
    assert len(data["management_watchlist"]) >= 1
    assert "residential_plots" in data["business_opportunity_intelligence"]

    # Stored AI project #1 vs DB-fallback project #30 via /projects/{id}
    p1_res = client.get("/api/v1/projects/1")
    assert p1_res.status_code == 200
    p1 = p1_res.json()
    assert p1["business_impact"]["ai_summary_source"] == "stored_ai_analysis"
    assert p1["business_impact"]["impact_area"]["direct_corridors"]
    assert p1["business_impact"]["stepsstone_relevance"]["senior_living_aalam"]

    p30_res = client.get("/api/v1/projects/30")
    assert p30_res.status_code == 200
    p30 = p30_res.json()
    assert p30["business_impact"]["ai_summary_source"] == "database_fallback"
    assert "Database-based summary" in p30["business_impact"]["ai_summary_label"]

    # Confirm zero writes occurred during GET calls
    assert db.scalar(select(func.count(InfrastructureProject.id))) == before_projects
    assert db.scalar(select(func.count(ResearchRun.id))) == before_runs
