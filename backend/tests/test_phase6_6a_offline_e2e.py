"""Phase 6.6A Complete Offline End-to-End Automation Acceptance Test Suite.

Exercises the real orchestration, validation, deduplication, report, PDF, email,
budget, cancellation, recovery, and dashboard API stack strictly offline with
monkeypatched Astra/SMTP blocking and test-only isolated DB fixtures.
"""

import base64
import re
import smtplib
import zlib
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from email.message import EmailMessage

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
from app.models.automation import AutomationEmailDelivery
from app.models.enums import (
    AutomationExecutionStatus,
    AutomationTriggerSource,
    BulkFilterMode,
    BulkJobItemStatus,
    BulkJobStatus,
    EmailDeliveryStatus,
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
from app.models.research_engine import BulkResearchJob, BulkResearchJobItem
from app.services.automation.orchestration_service import (
    get_or_init_schedule,
    recover_stale_executions,
    trigger_automation_execution,
)
from app.services.automation.report_orchestrator import AutomationReportOrchestrator
from app.services.automation.research_runner import AutomationResearchRunner
from app.services.intelligence.deduplication import compute_dedup_fingerprint
from app.services.research.category_research_strategy import get_category_strategy
from app.services.research.deep_research_agent import (
    DeepProjectResearchAgent,
    DeepResearchExecutionOutput,
    DeepResearchExtractionResult,
    RawDiscoveredSource,
    RawExtractedClaim,
    UpdatedProjectMetadata,
)
from app.services.research.openai_client import (
    CitedSource,
    OpenAIResearchError,
    OpenAIResponsesClient,
)
from app.services.research.web_research_agent import RawDiscoveredProject, WebResearchBatchResult


def _decode_pdf_text(pdf_bytes: bytes) -> str:
    streams = re.findall(rb"stream[\r\n]+(.*?)endstream", pdf_bytes, re.DOTALL)
    chunks: list[str] = []
    for st in streams:
        raw = st.strip()
        if b"~>" in raw:
            raw = raw.split(b"~>")[0] + b"~>"
        try:
            dec = zlib.decompress(base64.a85decode(raw, adobe=True)).decode("latin-1", errors="replace")
            chunks.extend(re.findall(r"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*Tj", dec))
            for arr in re.findall(r"\[(.*?)\]\s*TJ", dec, re.DOTALL):
                chunks.append("".join(re.findall(r"\(([^()\\]*(?:\\.[^()\\]*)*)\)", arr)))
        except Exception:
            continue
    return " ".join(chunks)


class MockedOfflineSmtpTransport:
    """Offline SMTP mock blocking real connections and supporting scripted failure injection."""

    def __init__(self, fail_once_for: set[str] | None = None, permanent_fail_for: set[str] | None = None) -> None:
        self.calls: list[dict] = []
        self.fail_once_for = {e.lower() for e in (fail_once_for or set())}
        self.permanent_fail_for = {e.lower() for e in (permanent_fail_for or set())}

    def send_message(
        self,
        message: EmailMessage,
        *,
        from_addr: str,
        to_addrs: list[str],
        settings: Settings,
    ) -> dict:
        rcpt = to_addrs[0].lower()
        if rcpt in self.permanent_fail_for:
            raise smtplib.SMTPRecipientsRefused({rcpt: (550, b"5.1.1 Test recipient rejected")})
        if rcpt in self.fail_once_for:
            self.fail_once_for.remove(rcpt)
            raise TimeoutError(f"Simulated transient SMTP timeout for {rcpt}")

        self.calls.append(
            {
                "from_addr": from_addr,
                "to_addrs": list(to_addrs),
                "subject": str(message["Subject"]),
                "attachments": [
                    p.get_filename() for p in message.iter_attachments() if p.get_filename()
                ],
                "body": "\n".join(
                    p.get_content() for p in message.walk() if p.get_content_maintype() == "text"
                ),
            }
        )
        return {
            "provider": "mocked_offline_smtp",
            "status_code": 250,
            "server_reply": "2.0.0 OK (simulated offline)",
            "message_id": str(message.get("Message-ID") or "<sim-e2e@test.local>"),
        }


@pytest.fixture()
def phase66a_env(tmp_path, monkeypatch):
    def _forbid(*args, **kwargs):
        raise AssertionError("External network/paid API call attempted during Phase 6.6A offline test!")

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

    cfg = Settings(
        openai_api_key="sk-offline-p66a-mock",
        openai_model="gpt-6.2-astra",
        openai_input_cost_per_1m_usd=2.0,
        openai_output_cost_per_1m_usd=8.0,
        n8n_webhook_secret="p66a-n8n-secret",
        automation_admin_api_key="p66a-admin-secret",
        automation_enabled=False,
        automation_schedule_interval_days=15,
        automation_usd_to_inr_rate=84.0,
        reports_storage_dir=str(tmp_path / "p66a_reports"),
        smtp_enabled=True,
        smtp_host="smtp.offline.test",
        smtp_port=587,
        smtp_username="sender@test.local",
        smtp_password="OFFLINE-TEST-PASSWORD-SECRET",
        smtp_use_tls=True,
        smtp_use_ssl=False,
        smtp_from_email="sender@test.local",
        smtp_from_name="StepsStone E2E Acceptance",
        automation_to_emails="lead1@test.local, lead2@test.local",
        automation_cc_emails="audit@test.local",
        smtp_retry_max_attempts=0,
        smtp_retry_backoff_seconds=0.0,
    )

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: cfg
    client = TestClient(app)

    return client, db, cfg, tmp_path, app, monkeypatch


def _seed_baseline_projects(db):
    locs = list(db.scalars(select(MonitoredLocation)).all())
    old_run = ResearchRun(
        trigger_type=TriggerType.MANUAL.value,
        run_scope=RunScope.CORRIDOR_DISCOVERY.value,
        status=ResearchRunStatus.COMPLETED.value,
        target_locations=[loc.name for loc in locs],
        projects_discovered=3,
        projects_created=3,
    )
    db.add(old_run)
    db.flush()

    # 1. Existing project targeted for status transition & cost conflict + prior v1 analysis
    p_update = InfrastructureProject(
        project_name="Tambaram-Chengalpattu Third Track Rail Upgrade",
        normalized_name="tambaram chengalpattu third track rail upgrade",
        category=InfrastructureCategory.RAILWAY.value,
        announcing_authority="Southern Railway",
        status=ProjectStatus.PROPOSED.value,
        estimated_cost="₹750 crore",
        primary_location="Tambaram",
        district="Chengalpattu",
        verification_status=VerificationStatus.VERIFIED.value,
        latest_research_run_id=old_run.id,
        last_researched_at=datetime.now(timezone.utc) - timedelta(days=30),
        dedup_fingerprint=compute_dedup_fingerprint(
            "Tambaram-Chengalpattu Third Track Rail Upgrade", "Southern Railway", "Tambaram", None
        ),
    )
    # 2. Existing project that will return "no new info" cleanly
    p_nochange = InfrastructureProject(
        project_name="Porur Grade Separator Flyover",
        normalized_name="porur grade separator flyover",
        category=InfrastructureCategory.ROAD_FLYOVER.value,
        announcing_authority="TN Highways",
        status=ProjectStatus.COMPLETED.value,
        estimated_cost="₹120 crore",
        announcement_date=date(2022, 5, 1),
        primary_location="Porur",
        district="Chennai",
        verification_status=VerificationStatus.VERIFIED.value,
        latest_research_run_id=old_run.id,
        last_researched_at=datetime.now(timezone.utc) - timedelta(days=30),
        dedup_fingerprint=compute_dedup_fingerprint(
            "Porur Grade Separator Flyover", "TN Highways", "Porur", None
        ),
    )
    # 3. Existing project targeted for simulated provider failure during deep refresh
    p_fail = InfrastructureProject(
        project_name="Sunguvarchatram SIPCOT Water Reservoir",
        normalized_name="sunguvarchatram sipcot water reservoir",
        category=InfrastructureCategory.WATER_INFRASTRUCTURE.value,
        announcing_authority="TWAD Board",
        status=ProjectStatus.AWAITING_APPROVAL.value,
        primary_location="Sunguvarchatram",
        district="Kancheepuram",
        verification_status=VerificationStatus.UNVERIFIED.value,
        latest_research_run_id=old_run.id,
        last_researched_at=datetime.now(timezone.utc) - timedelta(days=30),
        dedup_fingerprint=compute_dedup_fingerprint(
            "Sunguvarchatram SIPCOT Water Reservoir", "TWAD Board", "Sunguvarchatram", None
        ),
    )
    db.add_all([p_update, p_nochange, p_fail])
    db.flush()

    for p, loc_name in ((p_update, "Tambaram"), (p_nochange, "Porur"), (p_fail, "Sunguvarchatram")):
        db.add(
            ProjectLocationMapping(
                project_id=p.id,
                location_id=next(loc.id for loc in locs if loc.name == loc_name),
                relevance_type="direct",
                impact_classification="Direct Scope",
                evidence_basis=f"Direct scope at {loc_name}.",
            )
        )
        db.add(
            InfrastructureSource(
                project_id=p.id,
                research_run_id=old_run.id,
                source_title=f"Baseline record for {p.project_name}",
                source_url=f"https://example.gov.in/base-{p.id}",
                source_domain="example.gov.in",
                source_type="government_portal",
                is_official=True,
                verification_status=VerificationStatus.VERIFIED.value,
            )
        )

    db.add(
        ProjectStatusHistory(
            project_id=p_update.id,
            research_run_id=old_run.id,
            previous_status=None,
            new_status=ProjectStatus.PROPOSED.value,
            change_summary="Initial baseline seed.",
        )
    )
    db.add(
        AIAnalysis(
            project_id=p_update.id,
            version_number=1,
            is_latest=True,
            report_title="Baseline V1 Report",
            executive_summary="Baseline v1 historical report summary (must never be overwritten).",
            infrastructure_details="Baseline details",
            geographic_relevance="Tambaram corridor",
            connectivity_benefits="Suburban rail access",
            real_estate_opportunities="Corridor monitoring",
            risks_and_limitations="Baseline unconfirmed cost",
            recommended_monitoring_action="Track Southern Railway releases",
            confidence_level="medium",
            disclaimer="Standard verification disclaimer.",
        )
    )
    db.commit()
    return locs, p_update, p_nochange, p_fail


def test_phase66a_complete_offline_e2e_workflow(phase66a_env, monkeypatch):
    client, db, cfg, tmp_path, _, _ = phase66a_env
    locs, p_update, p_nochange, p_fail = _seed_baseline_projects(db)
    schedule = get_or_init_schedule(db, settings=cfg)
    admin_hdrs = {"X-Automation-Admin-Key": "p66a-admin-secret", "X-Automation-Role": "admin"}
    viewer_hdrs = {"X-Automation-Admin-Key": "p66a-admin-secret", "X-Automation-Role": "viewer"}

    # Step 1: Verify research plan covers all 12 monitored locations
    plan_res = client.get("/api/v1/automation/research-plan").json()
    assert len(plan_res["monitored_locations"]) == 12
    assert len(plan_res["categories"]) == 13

    # Step 2: Mock Web Research batches covering:
    # - New official announcement (CMRL Poonamallee Depot)
    # - Existing update + status change + conflicting estimate (Tambaram-Chengalpattu)
    # - Syndicated duplicate news articles (same story on OMR)
    # - Single-source unverified news proposal (Kattupakkam Link Flyover)
    def mocked_web_batch(self, **kwargs):
        prompt = kwargs.get("user_prompt", "")
        if "Poonamallee" in prompt:
            return type(
                "Resp",
                (),
                {
                    "parsed": WebResearchBatchResult(
                        projects=[
                            RawDiscoveredProject(
                                project_name="Poonamallee CMRL Phase II Depot Expansion",
                                category=InfrastructureCategory.METRO_RAIL.value,
                                announcing_authority="Chennai Metro Rail Limited",
                                status=ProjectStatus.ONGOING.value,
                                estimated_cost="₹620 crore",
                                relevant_location="Poonamallee",
                                source_url="https://chennaimetrorail.org/poonamallee-depot-2026",
                                is_verified_source=True,
                            ),
                            RawDiscoveredProject(
                                project_name="Kattupakkam Arterial Junction Flyover Proposal",
                                category=InfrastructureCategory.ROAD_FLYOVER.value,
                                announcing_authority="TN Highways",
                                status=ProjectStatus.PROPOSED.value,
                                estimated_cost="₹185 crore",
                                relevant_location="Kattupakkam",
                                source_url="https://www.thehindu.com/kattupakkam-flyover-proposal",
                                is_verified_source=False,
                            ),
                            # Syndicated duplicate pair referencing identical project
                            RawDiscoveredProject(
                                project_name="Kattupakkam Arterial Junction Flyover Proposal",
                                category=InfrastructureCategory.ROAD_FLYOVER.value,
                                announcing_authority="TN Highways",
                                status=ProjectStatus.PROPOSED.value,
                                estimated_cost="₹185 crore",
                                relevant_location="Kattupakkam",
                                source_url="https://news-wire-syndicate.example.com/kattupakkam-flyover",
                                is_verified_source=False,
                            ),
                        ]
                    ),
                    "citations": [
                        CitedSource(url="https://chennaimetrorail.org/poonamallee-depot-2026"),
                        CitedSource(url="https://www.thehindu.com/kattupakkam-flyover-proposal"),
                    ],
                    "model": "gpt-6.2-astra",
                    "input_tokens": 900,
                    "output_tokens": 350,
                    "total_tokens": 1250,
                },
            )()
        if "Chengalpattu" in prompt:
            return type(
                "Resp",
                (),
                {
                    "parsed": WebResearchBatchResult(
                        projects=[
                            # Exact duplicate of already discovered Kattupakkam article
                            RawDiscoveredProject(
                                project_name="Kattupakkam Arterial Junction Flyover Proposal",
                                category=InfrastructureCategory.ROAD_FLYOVER.value,
                                announcing_authority="TN Highways",
                                status=ProjectStatus.PROPOSED.value,
                                estimated_cost="₹185 crore",
                                relevant_location="Kattupakkam",
                                source_url="https://www.thehindu.com/kattupakkam-flyover-proposal",
                                is_verified_source=False,
                            ),
                        ]
                    ),
                    "citations": [],
                    "model": "gpt-6.2-astra",
                    "input_tokens": 250,
                    "output_tokens": 70,
                    "total_tokens": 320,
                },
            )()
        return type(
            "Resp",
            (),
            {
                "parsed": WebResearchBatchResult(projects=[]),
                "citations": [],
                "model": "gpt-6.2-astra",
                "input_tokens": 200,
                "output_tokens": 60,
                "total_tokens": 260,
            },
        )()

    def mocked_deep_research(self, project, **kwargs):
        if project.id == p_fail.id:
            raise OpenAIResearchError(
                "Simulated upstream Astra timeout on Sunguvarchatram reservoir",
                status_code=504,
                error_category="timeout",
                input_tokens=150,
                output_tokens=0,
                total_tokens=150,
            )
        if project.id == p_nochange.id:
            # No new facts/sources
            return DeepResearchExecutionOutput(
                extraction=DeepResearchExtractionResult(
                    research_queries_executed=["Porur grade separator flyover status"],
                    summary_of_new_findings="No new developments beyond baseline completed status.",
                ),
                citations=[],
                strategy=get_category_strategy(project.category),
                prompt_used="mocked nochange prompt",
                missing_fields_targeted=[],
                model_used="gpt-6.2-astra",
                input_tokens=300,
                output_tokens=80,
                total_tokens=380,
                estimated_cost_usd=Decimal("0.001240"),
            )
        # p_update: status transition proposed -> ongoing + conflicting revised cost
        return DeepResearchExecutionOutput(
            extraction=DeepResearchExtractionResult(
                research_queries_executed=["Tambaram Chengalpattu third line RVNL update"],
                updated_metadata=UpdatedProjectMetadata(
                    status=ProjectStatus.ONGOING.value,
                    estimated_cost="₹890 crore (revised)",
                ),
                discovered_sources=[
                    RawDiscoveredSource(
                        source_title="Southern Railway Gazette Progress Note",
                        source_url="https://sr.indianrailways.gov.in/tambaram-chengalpattu-2026",
                        source_organization="Southern Railway",
                        published_date="2026-11-20",
                    ),
                ],
                extracted_claims=[
                    RawExtractedClaim(
                        claim_category="budget",
                        claim_text="Revised allocation reported at ₹890 crore.",
                        extracted_value="₹890 crore",
                        source_url="https://sr.indianrailways.gov.in/tambaram-chengalpattu-2026",
                        source_organization="Southern Railway",
                        is_verified_claim=True,
                    ),
                    RawExtractedClaim(
                        claim_category="status",
                        claim_text="Civil sub-ballast works commenced (ongoing).",
                        extracted_value="ongoing",
                        source_url="https://sr.indianrailways.gov.in/tambaram-chengalpattu-2026",
                        source_organization="Southern Railway",
                        is_verified_claim=True,
                    ),
                ],
                summary_of_new_findings="Project progressed from proposed to ongoing with revised ₹890 crore estimate.",
            ),
            citations=[CitedSource(url="https://sr.indianrailways.gov.in/tambaram-chengalpattu-2026")],
            strategy=get_category_strategy(project.category),
            prompt_used="mocked update prompt",
            missing_fields_targeted=["expected_completion_date"],
            model_used="gpt-6.2-astra",
            input_tokens=600,
            output_tokens=220,
            total_tokens=820,
            estimated_cost_usd=Decimal("0.002960"),
        )

    monkeypatch.setattr(OpenAIResponsesClient, "run_structured_web_search", mocked_web_batch)
    monkeypatch.setattr(DeepProjectResearchAgent, "research_project", mocked_deep_research)

    # Step 3: Start durable automation execution & run research
    execution, dup, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="p66a-e2e-main-cycle",
        queued_for_execution=True,
        settings=cfg,
    )
    assert dup is False

    runner = AutomationResearchRunner(settings=cfg)
    execution = runner.execute_plan_for_execution(
        db,
        execution=execution,
        schedule=schedule,
        stale_days=15,
        include_discovery=True,
        include_existing_updates=True,
    )
    assert execution.status == AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value
    assert execution.error_category == "partial_research_failure"
    assert execution.projects_created >= 2  # Poonamallee Depot + Kattupakkam Flyover
    assert execution.projects_updated >= 1  # Tambaram-Chengalpattu
    # Duplicate handling: 1 exact duplicate discovery + 1 no-new-info deep refresh = >= 2
    assert execution.duplicates_skipped >= 2

    # Verify verification status rules: single-source news NEVER falsely promoted to verified
    katt_proj = db.scalar(
        select(InfrastructureProject).where(
            InfrastructureProject.project_name.ilike("%Kattupakkam Arterial%")
        )
    )
    assert katt_proj is not None
    assert katt_proj.verification_status != VerificationStatus.VERIFIED.value

    # Verify status history preserved & conflicting cost claim retained on p_update
    db.refresh(p_update)
    assert p_update.status == ProjectStatus.ONGOING.value
    assert p_update.has_conflicting_claims is True
    assert p_update.estimated_cost == "₹890 crore (revised)"  # Official source revision applied while conflict preserved!
    sh_rows = list(
        db.scalars(
            select(ProjectStatusHistory).where(ProjectStatusHistory.project_id == p_update.id)
        ).all()
    )
    assert len(sh_rows) >= 2

    # Step 4: Reports + PDFs + Automatic Mocked Email Delivery (with 1 failed recipient for retry verification)
    mock_smtp = MockedOfflineSmtpTransport(fail_once_for={"lead2@test.local"})
    execution = AutomationReportOrchestrator(settings=cfg).generate_reports_for_execution(
        db,
        execution_id=execution.id,
        use_ai=False,
        auto_send_email=True,
        email_transport=mock_smtp,
    )
    # Reports succeeded, v1 preserved -> v2 generated, consolidated PDF covers all 12 locations
    p_upd_reports = list(
        db.scalars(
            select(AIAnalysis)
            .where(AIAnalysis.project_id == p_update.id)
            .order_by(AIAnalysis.version_number.asc())
        ).all()
    )
    assert [r.version_number for r in p_upd_reports] == [1, 2]
    assert p_upd_reports[0].is_latest is False
    assert p_upd_reports[1].is_latest is True

    # Consolidated PDF validation & API download
    assert execution.consolidated_report is not None
    r_cons_pdf = client.get(
        f"/api/v1/automation/executions/{execution.id}/reports/consolidated/pdf",
        headers=viewer_hdrs,
    )
    assert r_cons_pdf.status_code == 200
    assert r_cons_pdf.content.startswith(b"%PDF-1.4")
    cons_text = _decode_pdf_text(r_cons_pdf.content)
    assert "Important Monitored Chennai Corridors" in cons_text
    assert "Tambaram-Chengalpattu Third Track Rail Upgrade" in cons_text

    # Mocked email sent to lead1 & audit; lead2 hit simulated transient timeout
    assert execution.email_delivery_status == EmailDeliveryStatus.PARTIAL_FAILURE.value
    assert len(mock_smtp.calls) == 2  # lead1 + audit delivered; lead2 failed

    # Step 5: Retry failed email ONLY via API -> resends ONLY lead2, zero duplicate resends
    monkeypatch.setattr(
        "app.services.automation.email_service.StdlibSmtpTransport.send_message",
        lambda self, msg, **kw: mock_smtp.send_message(msg, **kw),
    )
    r_email_retry = client.post(
        f"/api/v1/automation/executions/{execution.id}/email/retry",
        headers=admin_hdrs,
    )
    assert r_email_retry.status_code == 200
    email_sum = r_email_retry.json()
    assert email_sum["sent_count"] == 3
    assert email_sum["failed_count"] == 0
    assert len(mock_smtp.calls) == 3  # Only 1 extra SMTP call for lead2!
    assert mock_smtp.calls[-1]["to_addrs"] == ["lead2@test.local"]
    assert f"stepsstone_consolidated_exec_{execution.id}.pdf" in mock_smtp.calls[0]["attachments"]

    # Repeated report generation & email delivery are cleanly idempotent
    r_rep_dup = client.post(
        f"/api/v1/automation/executions/{execution.id}/reports/generate",
        json={"use_ai": False, "send_email": False},
        headers=admin_hdrs,
    )
    assert r_rep_dup.status_code == 200
    assert len(mock_smtp.calls) == 3  # Still 3

    # Step 6: Retry failed research item ONLY (p_fail recovers without repeating p_update/p_nochange)
    p_fail_retried = False

    def mocked_deep_recover(self, project, **kwargs):
        nonlocal p_fail_retried
        p_fail_retried = True
        assert project.id == p_fail.id
        return DeepResearchExecutionOutput(
            extraction=DeepResearchExtractionResult(
                research_queries_executed=["Sunguvarchatram reservoir update"],
                summary_of_new_findings="TWAD tender confirmed active.",
            ),
            citations=[],
            strategy=get_category_strategy(project.category),
            prompt_used="retry prompt",
            missing_fields_targeted=[],
            model_used="gpt-6.2-astra",
            input_tokens=200,
            output_tokens=70,
            total_tokens=270,
            estimated_cost_usd=Decimal("0.000960"),
        )

    monkeypatch.setattr(DeepProjectResearchAgent, "research_project", mocked_deep_recover)
    r_res_retry = client.post(
        f"/api/v1/automation/executions/{execution.id}/research/retry",
        headers=admin_hdrs,
    )
    assert r_res_retry.status_code == 200
    assert p_fail_retried is True
    assert r_res_retry.json()["status"] == AutomationExecutionStatus.COMPLETED.value

    # Step 7: Verify Dashboard API telemetry accurately reflects execution, budget & recovery
    dash = client.get("/api/v1/automation/dashboard").json()
    assert dash["overview"]["completed_executions"] == 1
    assert dash["executions_history"][0]["emails_sent_count"] == 3
    assert dash["executions_history"][0]["consolidated_pdf_ready"] is True
    assert dash["budget_monitoring"]["summary"]["tracked_requests_count"] >= 5
    assert dash["budget_monitoring"]["summary"]["failed_requests_count"] >= 1
    assert "OFFLINE-TEST-PASSWORD-SECRET" not in str(dash)


def test_phase66a_failure_budget_overlap_cancel_and_recovery_scenarios(phase66a_env, monkeypatch):
    client, db, cfg, _, _, _ = phase66a_env
    _, p_update, _, p_fail = _seed_baseline_projects(db)
    schedule = get_or_init_schedule(db, settings=cfg)
    admin_hdrs = {"X-Automation-Admin-Key": "p66a-admin-secret", "X-Automation-Role": "admin"}

    # Scenario 5: Duplicate execution request with same idempotency_key
    ex1, dup1, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="p66a-idem-dup",
        queued_for_execution=True,
        settings=cfg,
    )
    assert dup1 is False
    ex1_dup, dup2, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="p66a-idem-dup",
        queued_for_execution=True,
        settings=cfg,
    )
    assert dup2 is True
    assert ex1_dup.id == ex1.id

    # Scenario 6: Overlapping execution blocked cleanly (409 Conflict)
    with pytest.raises(Exception) as overlap_exc:
        trigger_automation_execution(
            db,
            trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
            idempotency_key="p66a-overlap-new",
            queued_for_execution=True,
            settings=cfg,
        )
    assert overlap_exc.value.status_code == 409

    # Scenario 4: Execution cancellation halts remaining workflow
    r_cancel = client.post(f"/api/v1/automation/executions/{ex1.id}/cancel", headers=admin_hdrs)
    assert r_cancel.status_code == 200
    assert r_cancel.json()["status"] == AutomationExecutionStatus.CANCELLED.value

    # Scenario 2: Budget exhausted BEFORE research starts
    schedule.per_execution_budget_usd = Decimal("1.0000")
    db.commit()
    ex_pre_budget, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="p66a-budget-pre",
        estimated_cost_usd=Decimal("2.5000"),
        settings=cfg,
    )
    assert ex_pre_budget.status == AutomationExecutionStatus.BUDGET_EXHAUSTED.value
    assert ex_pre_budget.budget_exhausted is True

    # Scenario 3: Budget exhausted DURING execution halts subsequent batches
    schedule.per_execution_budget_usd = Decimal("0.0050")
    db.commit()

    batch_calls = 0

    def mocked_expensive_batch(self, **kwargs):
        nonlocal batch_calls
        batch_calls += 1
        return type(
            "Resp",
            (),
            {
                "parsed": WebResearchBatchResult(projects=[]),
                "citations": [],
                "model": "gpt-6.2-astra",
                "input_tokens": 1000,
                "output_tokens": 500,  # 0.002 + 0.004 = 0.006 USD (> 0.0050!)
                "total_tokens": 1500,
            },
        )()

    monkeypatch.setattr(OpenAIResponsesClient, "run_structured_web_search", mocked_expensive_batch)
    ex_mid_budget, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="p66a-budget-mid",
        queued_for_execution=True,
        settings=cfg,
    )
    ex_mid_done = AutomationResearchRunner(settings=cfg).execute_plan_for_execution(
        db,
        execution=ex_mid_budget,
        schedule=schedule,
        include_discovery=True,
        include_existing_updates=False,
    )
    assert batch_calls == 1  # Halted cleanly before batch 2!
    assert ex_mid_done.status == AutomationExecutionStatus.BUDGET_EXHAUSTED.value
    assert ex_mid_done.budget_exhausted is True

    # Clear tight budget for remaining report & recovery checks
    schedule.per_execution_budget_usd = None
    db.commit()

    # Scenario 7 & 8: Individual report failure + Consolidated PDF failure block email delivery
    ex_rep, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="p66a-rep-fail",
        queued_for_execution=True,
        settings=cfg,
    )
    bjob = BulkResearchJob(
        trigger_type=TriggerType.MANUAL.value,
        filter_mode=BulkFilterMode.ALL.value,
        status=BulkJobStatus.COMPLETED.value,
        total_projects=2,
        completed_projects=2,
    )
    db.add(bjob)
    db.flush()
    db.add_all(
        [
            BulkResearchJobItem(bulk_job_id=bjob.id, project_id=p_update.id, status=BulkJobItemStatus.COMPLETED.value),
            BulkResearchJobItem(bulk_job_id=bjob.id, project_id=p_fail.id, status=BulkJobItemStatus.COMPLETED.value),
        ]
    )
    ex_rep.bulk_job_id = bjob.id
    ex_rep.status = AutomationExecutionStatus.COMPLETED.value
    db.commit()

    def _boom_cons(*args, **kwargs):
        raise RuntimeError("Simulated ReportLab consolidated canvas error")

    monkeypatch.setattr(
        "app.services.automation.report_orchestrator.generate_consolidated_management_pdf",
        _boom_cons,
    )
    mock_smtp_blocked = MockedOfflineSmtpTransport()
    ex_cons_err = AutomationReportOrchestrator(settings=cfg).generate_reports_for_execution(
        db,
        execution_id=ex_rep.id,
        use_ai=False,
        fail_project_ids={p_fail.id},
        auto_send_email=True,
        email_transport=mock_smtp_blocked,
    )
    assert ex_cons_err.status == AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value
    assert ex_cons_err.consolidated_report.generation_status == "failed"
    assert len(mock_smtp_blocked.calls) == 0  # Email MUST NOT send when consolidated PDF fails!

    # Scenario 10: Stale execution recovery across restart
    ex_stale, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="p66a-stale-exec",
        queued_for_execution=True,
        settings=cfg,
    )
    ex_stale.status = AutomationExecutionStatus.RUNNING.value
    ex_stale.heartbeat_at = datetime.now(timezone.utc) - timedelta(hours=2)
    db.add(
        AutomationEmailDelivery(
            execution_id=ex_stale.id,
            recipient_email="lead1@test.local",
            delivery_status=EmailDeliveryStatus.PENDING.value,
            attempt_count=1,
            idempotency_key=f"stale-{ex_stale.id}",
        )
    )
    db.commit()

    rec = recover_stale_executions(db, settings=cfg)
    assert rec["recovered_executions"] >= 1
    db.refresh(ex_stale)
    assert ex_stale.status == AutomationExecutionStatus.FAILED.value
    assert ex_stale.error_category == "worker_interrupted"
