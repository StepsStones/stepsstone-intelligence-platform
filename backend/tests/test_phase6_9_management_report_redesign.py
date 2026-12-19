"""Phase 6.9 Offline Acceptance Tests: Management Report PDF & Email Redesign (0 Astra / 0 Real Email)."""

import smtplib
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.seed import seed_default_locations
from app.db.session import get_db
from app.main import create_app
from app.models.enums import (
    AutomationTriggerSource,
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
    ProjectStatusHistory,
    ResearchRun,
)
from app.services.automation.email_service import (
    AutomationEmailDeliveryService,
    build_management_email_message,
)
from app.services.automation.orchestration_service import (
    get_or_init_schedule,
    trigger_automation_execution,
)
from app.services.automation.report_orchestrator import (
    AutomationReportOrchestrator,
    generate_existing_data_consolidated_pdf,
)
from app.services.intelligence.deduplication import compute_dedup_fingerprint
from tests.test_phase6_3_automatic_reports import _decode_pdf_text


@pytest.fixture()
def phase69_env(tmp_path, monkeypatch):
    def _forbid(*args, **kwargs):
        raise AssertionError("Real external OpenAI/SMTP call strictly forbidden in Phase 6.9 tests!")

    monkeypatch.setattr("openai.OpenAI", _forbid)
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

    # Seed 45 projects across all 12 locations with mixed official/secondary/missing sources,
    # rupee figures (₹993 Crore -> Rs. 993 Crore), and status transition history.
    shared_url = "https://pib.gov.in/PressReleasePage.aspx?PRID=2262619"
    for idx in range(1, 46):
        loc = locs[(idx - 1) % len(locs)]
        has_off = idx % 3 != 0
        p = InfrastructureProject(
            project_name=f"Chennai Corridor Infrastructure Project #{idx:02d}",
            normalized_name=f"chennai corridor infrastructure project {idx}",
            category=InfrastructureCategory.METRO_RAIL.value if idx % 2 else InfrastructureCategory.HIGHWAY.value,
            description=f"Multi-modal corridor improvement serving {loc.name} growth node.",
            announcing_authority="CMRL" if idx % 2 else "NHAI",
            announcement_date=date(2025, 10, 15) if idx % 4 != 0 else None,
            expected_completion_date="December 2028" if idx % 5 != 0 else None,
            status=ProjectStatus.ONGOING.value if idx % 2 else ProjectStatus.PROPOSED.value,
            estimated_cost=f"₹{500 + idx * 10} crore" if idx % 6 != 0 else None,
            primary_location=loc.name,
            district="Chengalpattu",
            connectivity_benefits=f"Reduces peak commute across {loc.name} feeder junctions.",
            real_estate_impact=f"Improves transit accessibility near {loc.name}.",
            verification_status=(
                VerificationStatus.VERIFIED.value
                if has_off
                else VerificationStatus.PARTIALLY_VERIFIED.value
            ),
            dedup_fingerprint=compute_dedup_fingerprint(
                f"Chennai Corridor Infrastructure Project #{idx:02d}", "CMRL", loc.name, None
            ),
        )
        db.add(p)
        db.flush()
        db.add(
            ProjectLocationMapping(
                project_id=p.id,
                location_id=loc.id,
                relevance_type="direct",
                impact_classification="Direct Scope",
                evidence_basis=f"Directly aligned through {loc.name}.",
            )
        )
        if has_off:
            url = shared_url if idx in (1, 2) else f"https://chennaimetrorail.org/press/release-{idx}.pdf"
            db.add(
                InfrastructureSource(
                    project_id=p.id,
                    source_title=f"Official Agency Brief #{idx} (₹{993 + idx} Crore)",
                    source_url=url,
                    source_domain="pib.gov.in" if idx in (1, 2) else "chennaimetrorail.org",
                    source_organization="PIB" if idx in (1, 2) else "CMRL",
                    source_type="government",
                    is_official=True,
                    published_date=date(2026, 11, 10),
                    verification_status=VerificationStatus.UNVERIFIED.value,
                )
            )
        else:
            db.add(
                InfrastructureSource(
                    project_id=p.id,
                    source_title=f"DT Next Report on Project #{idx}",
                    source_url=f"https://www.dtnext.in/news/chennai/proj-{idx}",
                    source_domain="dtnext.in",
                    source_organization="DT Next",
                    source_type="news",
                    is_official=False,
                    verification_status=VerificationStatus.UNVERIFIED.value,
                )
            )
        if idx == 1:
            db.add(
                ProjectStatusHistory(
                    project_id=p.id,
                    previous_status=ProjectStatus.PROPOSED.value,
                    new_status=ProjectStatus.ONGOING.value,
                    change_summary="Contract awarded and construction commenced.",
                )
            )
    db.commit()

    cfg = Settings(
        openai_api_key="sk-offline-p69",
        openai_model="gpt-6.2-astra",
        n8n_webhook_secret="p69-n8n-secret",
        automation_admin_api_key="p69-admin-secret",
        automation_enabled=False,
        smtp_enabled=True,
        smtp_host="smtp.test.internal",
        smtp_port=587,
        smtp_use_tls=True,
        smtp_use_ssl=False,
        smtp_username="mailer@test.internal",
        smtp_password="secret-password",
        smtp_from_email="mailer@test.internal",
        smtp_from_name="StepsStone Intelligence Platform",
        automation_to_emails="md@stepsstone.local",
        public_api_base_url="http://localhost:8000/api/v1",
        reports_storage_dir=str(tmp_path / "p69_pdfs"),
    )
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: cfg
    client = TestClient(app)
    yield client, db, cfg, locs, tmp_path
    db.close()


def test_phase69_consolidated_pdf_45_projects_12_locations_links_and_toc(phase69_env):
    client, db, cfg, _, _ = phase69_env
    result = generate_existing_data_consolidated_pdf(db, settings=cfg)

    assert result["projects_count"] == 45
    assert result["locations_count"] == 12
    pdf_bytes = result["pdf_path"].read_bytes()
    assert pdf_bytes.startswith(b"%PDF-1.4")
    # Clickable PDF external URIs and internal Table of Contents GoTo destinations
    assert b"/Subtype /Link" in pdf_bytes
    assert b"/URI" in pdf_bytes
    assert b"/GoTo" in pdf_bytes or b"/Dest" in pdf_bytes
    assert b"https://chennaimetrorail.org/press/release-4.pdf" in pdf_bytes

    txt = _decode_pdf_text(pdf_bytes)
    assert "Report Navigation" in txt
    assert "Executive Intelligence Summary" in txt
    assert "Important Monitored Chennai Corridors" in txt
    assert "Project Intelligence Briefs" in txt
    assert "Official Source Title" in txt
    assert "Issuing Authority" in txt
    assert "Official Source Register" in txt
    assert "No project-specific official document recorded." in txt or "Official project-specific document unavailable in current records." in txt
    assert "Management Recommendations & Acquisition Watchlist" in txt
    # Rupee sign cleanly normalized so zero tofu black square appears
    assert "Rs. " in txt
    assert "\u25a0" not in txt
    # All 12 locations present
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

    # Source deduplication in evidence register: shared PIB URL grouped for #1 and #2
    regs = result["management_summary"]["source_references"]
    shared_entry = next(r for r in regs if "PRID=2262619" in r["url"])
    assert shared_entry["project_ids"] == [1, 2]

    # Dashboard exposes portfolio_report_summary metadata
    dash = client.get("/api/v1/automation/dashboard").json()
    prs = dash["reports_overview"]["portfolio_report_summary"]
    assert prs["projects_covered"] == 45
    assert prs["locations_covered"] == 12
    assert prs["report_version"] == "4.0-premium-10p"
    assert prs["source_links_total"] == 45
    assert prs["official_sources_total"] == 30
    assert prs["projects_missing_official_source"] == 15


def test_phase69_management_email_redesign_and_execution_report_preservation(phase69_env):
    client, db, cfg, locs, _ = phase69_env
    get_or_init_schedule(db, settings=cfg)

    p1 = db.scalar(select(InfrastructureProject).where(InfrastructureProject.id == 1))
    db.add(
        AIAnalysis(
            project_id=p1.id,
            version_number=1,
            report_title="Preserved V1",
            executive_summary="Must remain intact.",
            infrastructure_details="Details",
            geographic_relevance="Poonamallee",
            connectivity_benefits="Transit",
            real_estate_opportunities="Monitor",
            risks_and_limitations="None",
            recommended_monitoring_action="Track",
            is_latest=True,
        )
    )
    run = ResearchRun(
        trigger_type=TriggerType.MANUAL.value,
        run_scope=RunScope.SCHEDULED_CYCLE.value,
        status=ResearchRunStatus.COMPLETED.value,
        target_locations=[loc_item.name for loc_item in locs],
    )
    db.add(run)
    db.flush()
    p1.latest_research_run_id = run.id
    db.commit()

    execution, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="p69-exec-1",
        queued_for_execution=True,
        settings=cfg,
    )
    execution.research_run_id = run.id
    db.commit()

    captured_mails: list[dict] = []

    class FakeTransport:
        def send_message(self, message, *, from_addr, to_addrs, settings):
            body = "\n".join(
                p.get_content() for p in message.walk() if p.get_content_maintype() == "text"
            )
            captured_mails.append(
                {
                    "subject": str(message["Subject"]),
                    "body": body,
                    "attachments": [a.get_filename() for a in message.iter_attachments()],
                }
            )
            return {"status_code": 250, "server_reply": "OK"}

    done = AutomationReportOrchestrator(settings=cfg).generate_reports_for_execution(
        db,
        execution_id=execution.id,
        use_ai=False,
        auto_send_email=True,
        email_transport=FakeTransport(),
    )
    assert done.consolidated_report is not None
    assert (
        done.consolidated_report.generation_status == "completed"
    ), done.consolidated_report.error_message
    assert (
        done.email_delivery_status == "sent"
    ), (done.status, done.error_category, done.error_message)
    assert len(captured_mails) == 1
    mail = captured_mails[0]
    assert mail["subject"].startswith("StepsStone | Chennai Infrastructure Intelligence Report | ")
    assert "Dear StepsStone Management Team" in mail["body"]
    assert "https://stepsstone.in/" in mail["body"]
    assert f"stepsstone_consolidated_exec_{execution.id}.pdf" in mail["attachments"]
    assert str(execution.consolidated_report.pdf_file_path) not in mail["body"]

    # Preserved historical AIAnalysis v1 -> v2 created alongside
    versions = list(
        db.scalars(
            select(AIAnalysis)
            .where(AIAnalysis.project_id == p1.id)
            .order_by(AIAnalysis.version_number.asc())
        ).all()
    )
    assert [v.version_number for v in versions] == [1, 2]
    assert versions[0].executive_summary == "Must remain intact."
    assert versions[0].is_latest is False
    assert versions[1].is_latest is True

    # Ensure build_management_email_message handles empty links safely
    msg, subj = build_management_email_message(
        execution=done,
        consolidated=done.consolidated_report,
        to_addr="md@stepsstone.local",
        recipient_type="to",
        all_to_addrs=["md@stepsstone.local"],
        all_cc_addrs=[],
        attached=[],
        report_links=[],
        links_fallback_used=False,
        settings=cfg,
    )
    plain_part = msg.get_body(preferencelist=("plain",))
    html_part = msg.get_body(preferencelist=("html",))
    assert "StepsStone | Chennai Infrastructure Intelligence Report |" in subj
    assert plain_part is not None and "https://stepsstone.in/" in plain_part.get_content()
    assert html_part is not None and "https://stepsstone.in/" in html_part.get_content()
    assert AutomationEmailDeliveryService(settings=cfg) is not None
