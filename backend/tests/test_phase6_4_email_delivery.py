"""Offline tests for Phase 6.4 Automatic Management Email Delivery (zero real SMTP/OpenAI/n8n)."""

import smtplib
from datetime import datetime, timedelta, timezone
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
    AutomationStage,
    AutomationTriggerSource,
    EmailDeliveryStatus,
    InfrastructureCategory,
    ProjectStatus,
    ResearchRunStatus,
    RunScope,
    TriggerType,
    VerificationStatus,
)
from app.models.infrastructure import (
    InfrastructureProject,
    InfrastructureSource,
    MonitoredLocation,
    ProjectLocationMapping,
    ResearchRun,
)
from app.services.automation.email_service import (
    AutomationEmailDeliveryService,
    StdlibSmtpTransport,
    parse_and_validate_recipients,
    validate_email_address,
    validate_smtp_configuration,
)
from app.services.automation.orchestration_service import (
    get_or_init_schedule,
    recover_stale_executions,
    trigger_automation_execution,
)
from app.services.automation.report_orchestrator import AutomationReportOrchestrator
from app.services.intelligence.deduplication import compute_dedup_fingerprint


class RecordingMockSmtpTransport:
    """Deterministic in-memory SMTP mock tracking envelopes, attachments & controlled failures."""

    def __init__(self, fail_plan: dict[str, list[Exception]] | None = None) -> None:
        self.sent_calls: list[dict] = []
        self.fail_plan: dict[str, list[Exception]] = {
            k.lower(): list(v) for k, v in (fail_plan or {}).items()
        }

    def send_message(
        self,
        message: EmailMessage,
        *,
        from_addr: str,
        to_addrs: list[str],
        settings: Settings,
    ) -> dict:
        recipient = to_addrs[0].lower()
        planned = self.fail_plan.get(recipient, [])
        if planned:
            exc = planned.pop(0)
            raise exc

        att_filenames = [
            part.get_filename()
            for part in message.iter_attachments()
            if part.get_filename()
        ]
        body_parts: list[str] = []
        for part in message.walk():
            if part.get_content_maintype() == "text":
                body_parts.append(part.get_content())

        self.sent_calls.append(
            {
                "from_addr": from_addr,
                "to_addrs": list(to_addrs),
                "subject": str(message["Subject"]),
                "header_to": str(message["To"]),
                "header_cc": str(message["Cc"] or ""),
                "attachment_filenames": att_filenames,
                "body_text": "\n".join(body_parts),
            }
        )
        return {
            "provider": "mock_smtp",
            "status_code": 250,
            "server_reply": "2.0.0 OK queued (mock)",
            "message_id": str(message.get("Message-ID") or "<mock@test.local>"),
        }


@pytest.fixture()
def phase64_env(tmp_path, monkeypatch):
    def _block_openai(*args, **kwargs):
        raise AssertionError("Paid OpenAI call attempted during Phase 6.4 offline test!")

    def _block_smtp(*args, **kwargs):
        raise AssertionError("Live smtplib network socket attempted during Phase 6.4 offline test!")

    monkeypatch.setattr("openai.OpenAI", _block_openai)
    monkeypatch.setattr(smtplib, "SMTP", _block_smtp)
    monkeypatch.setattr(smtplib, "SMTP_SSL", _block_smtp)

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSession()
    seed_default_locations(db)
    locs = list(db.scalars(select(MonitoredLocation)).all())

    cfg = Settings(
        openai_api_key="sk-offline-p64-test",
        openai_model="gpt-6.2-astra",
        n8n_webhook_secret="p64-n8n-secret",
        automation_admin_api_key="p64-admin-secret",
        automation_enabled=True,
        reports_storage_dir=str(tmp_path / "phase64_pdfs"),
        smtp_enabled=True,
        smtp_host="smtp.test.internal",
        smtp_port=587,
        smtp_username="mailer-bot@test.internal",
        smtp_password="SUPER-SECRET-SMTP-PASSWORD-999",
        smtp_use_tls=True,
        smtp_use_ssl=False,
        smtp_from_email="intel@test.internal",
        smtp_from_name="StepsStone Offline Test Mailer",
        automation_to_emails="director1@test.internal, director2@test.internal",
        automation_cc_emails="audit@test.internal",
        smtp_retry_max_attempts=2,
        smtp_retry_backoff_seconds=0.0,
        smtp_max_attachment_bytes=15 * 1024 * 1024,
        smtp_max_individual_attachments=5,
        public_api_base_url="http://localhost:8000/api/v1",
    )

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: cfg
    client = TestClient(app)
    yield client, db, cfg, locs, tmp_path, monkeypatch
    db.close()


def _seed_execution_with_reports(db, locs, cfg, *, idem_suffix: str = "1"):
    run = ResearchRun(
        trigger_type=TriggerType.N8N_WEBHOOK.value,
        run_scope=RunScope.SCHEDULED_CYCLE.value,
        status=ResearchRunStatus.COMPLETED.value,
        target_locations=[loc.name for loc in locs],
        projects_discovered=1,
        projects_created=1,
    )
    db.add(run)
    db.flush()

    proj_name = f"OMR Southern Elevated Corridor ({idem_suffix})"
    proj = InfrastructureProject(
        project_name=proj_name,
        normalized_name=proj_name.lower(),
        category=InfrastructureCategory.METRO_RAIL.value,
        description="Proposed metro extension toward SIPCOT Siruseri / OMR growth corridor.",
        announcing_authority="CMRL",
        status=ProjectStatus.PROPOSED.value,
        primary_location="OMR",
        district="Chengalpattu",
        verification_status=VerificationStatus.UNVERIFIED.value,
        latest_research_run_id=run.id,
        dedup_fingerprint=compute_dedup_fingerprint(proj_name, "CMRL", "OMR", None),
    )
    db.add(proj)
    db.flush()
    db.add(
        InfrastructureSource(
            project_id=proj.id,
            research_run_id=run.id,
            source_title="Secondary Metro Corridor Media Note",
            source_url=f"https://news.test.internal/omr-metro-{idem_suffix}",
            source_domain="news.test.internal",
            source_type="news",
            is_official=False,
            verification_status=VerificationStatus.UNVERIFIED.value,
        )
    )
    db.add(
        ProjectLocationMapping(
            project_id=proj.id,
            location_id=next(loc.id for loc in locs if loc.name == "OMR"),
            relevance_type="direct",
            impact_classification="Direct Scope",
            evidence_basis="Direct Scope corridor on OMR IT belt.",
        )
    )
    db.commit()

    execution, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key=f"p64-exec-{idem_suffix}",
        queued_for_execution=True,
        settings=cfg,
    )
    execution.research_run_id = run.id
    execution.projects_created = 1
    execution.status = AutomationExecutionStatus.COMPLETED.value
    db.commit()

    # Generate reports WITHOUT auto-emailing first when tests want controlled email transport invocation
    execution = AutomationReportOrchestrator(settings=cfg).generate_reports_for_execution(
        db,
        execution_id=execution.id,
        use_ai=False,
        auto_send_email=False,
    )
    return execution, proj


def test_smtp_config_validation_and_secret_redaction(phase64_env):
    client, db, cfg, locs, _, monkeypatch = phase64_env
    get_or_init_schedule(db, settings=cfg)

    valid_state = validate_smtp_configuration(cfg, require_recipients=True)
    assert valid_state["configured"] is True
    assert valid_state["configured_recipient_count"] == 2
    assert valid_state["configured_cc_count"] == 1
    assert "SUPER-SECRET-SMTP-PASSWORD-999" not in str(valid_state)

    # Bad config: TLS + SSL conflict, invalid from_email, empty host
    bad_cfg = cfg.model_copy(
        update={
            "smtp_host": "",
            "smtp_use_tls": True,
            "smtp_use_ssl": True,
            "smtp_from_email": "not-an-email",
            "automation_to_emails": "",
        }
    )
    bad_state = validate_smtp_configuration(bad_cfg, require_recipients=True)
    assert bad_state["configured"] is False
    assert any("SMTP_HOST" in i for i in bad_state["issues"])
    assert any("SMTP_USE_TLS" in i for i in bad_state["issues"])
    assert any("SMTP_FROM_EMAIL" in i for i in bad_state["issues"])

    # Enabled SMTP with missing config fails delivery cleanly & prevents COMPLETED status
    execution, _ = _seed_execution_with_reports(db, locs, cfg, idem_suffix="badcfg")
    schedule = get_or_init_schedule(db, settings=cfg)
    schedule.recipient_emails = []
    db.commit()

    res_exec = AutomationEmailDeliveryService(
        settings=bad_cfg, transport=RecordingMockSmtpTransport()
    ).deliver_for_execution(db, execution_id=execution.id)
    assert res_exec.status == AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value
    assert res_exec.email_delivery_status == EmailDeliveryStatus.FAILED.value
    assert "SUPER-SECRET-SMTP-PASSWORD-999" not in (res_exec.error_message or "")

    # Verify secret leakage protection if exception somehow echoes password
    def leak_send(*args, **kwargs):
        raise RuntimeError(f"Auth failure using secret {cfg.smtp_password}")

    monkeypatch.setattr(StdlibSmtpTransport, "send_message", leak_send)
    schedule.recipient_emails = ["director1@test.internal"]
    db.commit()
    exec2, _ = _seed_execution_with_reports(db, locs, cfg, idem_suffix="leaktest")
    err_exec = AutomationEmailDeliveryService(settings=cfg).deliver_for_execution(
        db, execution_id=exec2.id
    )
    assert err_exec.email_delivery_status == EmailDeliveryStatus.FAILED.value
    assert "SUPER-SECRET-SMTP-PASSWORD-999" not in str(err_exec.error_message)
    assert "[REDACTED]" in (err_exec.error_message or "")


def test_invalid_recipient_validation_and_injection_prevention(phase64_env):
    client, _, _, _, _, _ = phase64_env
    admin_hdrs = {"X-Automation-Admin-Key": "p64-admin-secret", "X-Automation-Role": "admin"}

    with pytest.raises(ValueError):
        validate_email_address("evil@test.internal\r\nBcc: thief@evil.org")
    with pytest.raises(ValueError):
        validate_email_address("one@a.com,two@b.com")

    valid_to, valid_cc, invalid = parse_and_validate_recipients(
        ["Lead@Test.Internal", "bad-address", "lead@test.internal"],
        ["CC@Test.Internal", "Lead@Test.Internal", "bad\ncc@evil.com"],
    )
    assert valid_to == ["lead@test.internal"]
    assert valid_cc == ["cc@test.internal"]
    assert len(invalid) == 2

    # Admin config PATCH rejects invalid recipient addresses cleanly with 422
    r_bad_cfg = client.patch(
        "/api/v1/automation/config",
        json={"recipient_emails": ["valid@test.internal", "injected\r\n@evil.com"]},
        headers=admin_hdrs,
    )
    assert r_bad_cfg.status_code == 422


def test_auto_end_to_end_email_delivery_attachments_and_duplicate_prevention(phase64_env, monkeypatch):
    client, db, cfg, locs, _, _ = phase64_env
    mock_transport = RecordingMockSmtpTransport()

    # Auto chain via report orchestrator (simulating end of Phase 6.2 -> Phase 6.3 -> Phase 6.4)
    run = ResearchRun(
        trigger_type=TriggerType.N8N_WEBHOOK.value,
        run_scope=RunScope.SCHEDULED_CYCLE.value,
        status=ResearchRunStatus.COMPLETED.value,
        target_locations=[loc.name for loc in locs],
        projects_discovered=1,
        projects_created=1,
    )
    db.add(run)
    db.flush()
    proj = InfrastructureProject(
        project_name="Parandur Greenfield Airport Access Express",
        normalized_name="parandur greenfield airport access express",
        category=InfrastructureCategory.AIRPORT.value,
        description="Planned airport corridor link touching Sunguvarchatram & Sriperumbudur.",
        announcing_authority="TIDCO",
        status=ProjectStatus.PROPOSED.value,
        primary_location="Sunguvarchatram",
        verification_status=VerificationStatus.UNVERIFIED.value,
        latest_research_run_id=run.id,
        dedup_fingerprint=compute_dedup_fingerprint("Parandur Greenfield Airport Access Express", "TIDCO", "Sunguvarchatram", None),
    )
    db.add(proj)
    db.commit()

    execution, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="p64-e2e-auto-chain",
        queued_for_execution=True,
        settings=cfg,
    )
    execution.research_run_id = run.id
    execution.projects_created = 1
    db.commit()

    finished = AutomationReportOrchestrator(settings=cfg).generate_reports_for_execution(
        db,
        execution_id=execution.id,
        use_ai=False,
        auto_send_email=True,
        email_transport=mock_transport,
    )

    assert finished.status == AutomationExecutionStatus.COMPLETED.value
    assert finished.email_delivery_status == EmailDeliveryStatus.SENT.value
    assert finished.current_stage == AutomationStage.COMPLETED.value

    # 2 TO + 1 CC = 3 individual per-recipient deliveries
    assert len(mock_transport.sent_calls) == 3
    recipients_hit = [c["to_addrs"][0] for c in mock_transport.sent_calls]
    assert recipients_hit == ["director1@test.internal", "director2@test.internal", "audit@test.internal"]

    first_mail = mock_transport.sent_calls[0]
    assert f"Exec #{execution.id}" in first_mail["subject"]
    assert "Verified official evidence" in first_mail["body_text"] or "Unverified" in first_mail["body_text"]
    assert f"stepsstone_consolidated_exec_{execution.id}.pdf" in first_mail["attachment_filenames"]
    assert any(f"project_{proj.id}" in fn for fn in first_mail["attachment_filenames"])

    # Re-running delivery for the same execution must prevent duplicate emails cleanly!
    monkeypatch.setattr(StdlibSmtpTransport, "send_message", lambda self, *a, **kw: mock_transport.send_message(*a, **kw))
    r_dup = client.post(
        f"/api/v1/automation/executions/{execution.id}/email/send",
        headers={"X-Automation-Admin-Key": "p64-admin-secret", "X-Automation-Role": "admin"},
    )
    assert r_dup.status_code == 200
    assert len(mock_transport.sent_calls) == 3  # Zero duplicate resends!
    assert r_dup.json()["sent_count"] == 3
    assert r_dup.json()["consolidated_pdf_attached"] is True


def test_attachment_size_limit_falls_back_to_authenticated_links(phase64_env):
    _, db, cfg, locs, _, _ = phase64_env
    execution, proj = _seed_execution_with_reports(db, locs, cfg, idem_suffix="sizelimit")

    # Ensure individual PDF exceeds smtp_max_attachment_bytes (65536) while consolidated stays within limit
    ind_link = execution.project_report_links[0]
    assert ind_link.pdf_file_path is not None
    from pathlib import Path

    Path(ind_link.pdf_file_path).write_bytes(b"%PDF-1.4\n" + b"X" * 70000)

    tight_cfg = cfg.model_copy(update={"smtp_max_attachment_bytes": 65536})
    mock_transport = RecordingMockSmtpTransport()
    done = AutomationEmailDeliveryService(
        settings=tight_cfg, transport=mock_transport
    ).deliver_for_execution(db, execution_id=execution.id)

    assert done.email_delivery_status == EmailDeliveryStatus.SENT.value
    assert len(mock_transport.sent_calls) == 3
    call0 = mock_transport.sent_calls[0]
    assert f"stepsstone_consolidated_exec_{execution.id}.pdf" in call0["attachment_filenames"]
    assert not any(f"project_{proj.id}" in fn for fn in call0["attachment_filenames"])
    assert f"/automation/executions/{execution.id}/reports/projects/{proj.id}/pdf" in call0["body_text"]
    assert done.email_deliveries[0].links_fallback_used is True


def test_partial_recipient_failure_timeout_backoff_and_retry_failed_only(phase64_env, monkeypatch):
    client, db, cfg, locs, _, _ = phase64_env
    execution, _ = _seed_execution_with_reports(db, locs, cfg, idem_suffix="partial")

    # director1 succeeds immediately; director2 hits permanent 550 error;
    # audit hits 1 transient TimeoutError then succeeds within retry_max_attempts=2!
    mock_transport = RecordingMockSmtpTransport(
        fail_plan={
            "director2@test.internal": [
                smtplib.SMTPRecipientsRefused({"director2@test.internal": (550, b"5.1.1 Mailbox full")})
            ],
            "audit@test.internal": [
                TimeoutError("Simulated transient SMTP socket timeout"),
            ],
        }
    )

    partial_exec = AutomationEmailDeliveryService(
        settings=cfg, transport=mock_transport, sleep_fn=lambda _: None
    ).deliver_for_execution(db, execution_id=execution.id)

    # Required email failure MUST prevent COMPLETED status!
    assert partial_exec.status == AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value
    assert partial_exec.email_delivery_status == EmailDeliveryStatus.PARTIAL_FAILURE.value

    by_rcpt = {d.recipient_email: d for d in partial_exec.email_deliveries}
    assert by_rcpt["director1@test.internal"].delivery_status == EmailDeliveryStatus.SENT.value
    assert by_rcpt["director1@test.internal"].attempt_count == 1
    assert by_rcpt["director2@test.internal"].delivery_status == EmailDeliveryStatus.FAILED.value
    assert by_rcpt["director2@test.internal"].next_retry_at is not None
    assert by_rcpt["audit@test.internal"].delivery_status == EmailDeliveryStatus.SENT.value
    assert by_rcpt["audit@test.internal"].attempt_count == 2  # Retried once on timeout & recovered!

    # Now retry failed deliveries ONLY via API -> director1 & audit MUST NOT be resent!
    sent_counter_before = len(mock_transport.sent_calls)
    monkeypatch.setattr(
        StdlibSmtpTransport,
        "send_message",
        lambda self, msg, **kw: mock_transport.send_message(msg, **kw),
    )

    r_retry = client.post(
        f"/api/v1/automation/executions/{execution.id}/email/retry",
        headers={"X-Automation-Admin-Key": "p64-admin-secret", "X-Automation-Role": "admin"},
    )
    assert r_retry.status_code == 200
    body = r_retry.json()
    assert body["execution_status"] == AutomationExecutionStatus.COMPLETED.value
    assert body["email_delivery_status"] == EmailDeliveryStatus.SENT.value
    assert body["sent_count"] == 3
    assert body["failed_count"] == 0
    # Exactly ONE extra SMTP call (for director2 only)
    assert len(mock_transport.sent_calls) == sent_counter_before + 1
    assert mock_transport.sent_calls[-1]["to_addrs"] == ["director2@test.internal"]


def test_cancellation_startup_recovery_auth_and_history_endpoints(phase64_env):
    client, db, cfg, locs, _, _ = phase64_env
    admin_hdrs = {"X-Automation-Admin-Key": "p64-admin-secret", "X-Automation-Role": "admin"}
    viewer_hdrs = {"X-Automation-Admin-Key": "p64-admin-secret", "X-Automation-Role": "viewer"}
    n8n_hdrs = {"X-N8N-Webhook-Secret": "p64-n8n-secret"}

    execution, _ = _seed_execution_with_reports(db, locs, cfg, idem_suffix="authrec")

    # Auth checks on new Phase 6.4 endpoints
    assert client.get("/api/v1/automation/email/readiness").status_code == 401
    assert client.get("/api/v1/automation/email/history").status_code == 401
    assert client.get(f"/api/v1/automation/executions/{execution.id}/email").status_code == 401
    assert client.post(f"/api/v1/automation/executions/{execution.id}/email/send").status_code == 401
    assert client.post(f"/api/v1/automation/executions/{execution.id}/email/retry").status_code == 401

    # Viewer can read readiness/status/history, forbidden on send/retry mutations
    r_ready = client.get("/api/v1/automation/email/readiness", headers=viewer_hdrs)
    assert r_ready.status_code == 200
    assert r_ready.json()["smtp_enabled"] is True
    assert "SUPER-SECRET-SMTP-PASSWORD-999" not in r_ready.text

    assert client.post(f"/api/v1/automation/executions/{execution.id}/email/send", headers=viewer_hdrs).status_code == 403
    assert client.post(f"/api/v1/automation/executions/{execution.id}/email/retry", headers=viewer_hdrs).status_code == 403
    assert client.get(f"/api/v1/automation/executions/{execution.id}/email", headers=n8n_hdrs).status_code == 200

    # Deliver once with mock so history has rows
    mock_transport = RecordingMockSmtpTransport()
    AutomationEmailDeliveryService(settings=cfg, transport=mock_transport).deliver_for_execution(
        db, execution_id=execution.id
    )
    r_hist = client.get(
        f"/api/v1/automation/email/history?execution_id={execution.id}&delivery_status=sent",
        headers=viewer_hdrs,
    )
    assert r_hist.status_code == 200
    assert r_hist.json()["total"] == 3

    # Cancelled execution halts delivery cleanly with 409 Conflict & zero sends
    exec_cancel, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="p64-cancel-exec",
        queued_for_execution=True,
        settings=cfg,
    )
    r_cancel = client.post(f"/api/v1/automation/executions/{exec_cancel.id}/cancel", headers=admin_hdrs)
    assert r_cancel.status_code == 200
    r_csend = client.post(
        f"/api/v1/automation/executions/{exec_cancel.id}/email/send",
        headers=admin_hdrs,
    )
    assert r_csend.status_code == 409
    assert len(mock_transport.sent_calls) == 3

    # Safe startup recovery marks stale pending email delivery rows failed & retryable
    exec_stale, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="p64-stale-rec",
        queued_for_execution=True,
        settings=cfg,
    )
    exec_stale.status = AutomationExecutionStatus.RUNNING.value
    exec_stale.current_stage = AutomationStage.EMAIL_DELIVERY.value
    exec_stale.heartbeat_at = datetime.now(timezone.utc) - timedelta(hours=1)
    pending_row = AutomationEmailDelivery(
        execution_id=exec_stale.id,
        recipient_email="director1@test.internal",
        delivery_status=EmailDeliveryStatus.PENDING.value,
        attempt_count=1,
        idempotency_key=f"stale-{exec_stale.id}",
    )
    db.add(pending_row)
    db.commit()

    rec = recover_stale_executions(db, settings=cfg)
    assert rec["recovered_executions"] >= 1
    db.refresh(pending_row)
    assert pending_row.delivery_status == EmailDeliveryStatus.FAILED.value
    assert pending_row.error_category == "worker_interrupted"
