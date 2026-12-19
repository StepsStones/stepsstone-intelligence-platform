"""Offline tests for Phase 6.8 standalone system test-email delivery (zero Astra / live SMTP)."""

import smtplib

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
from app.models.automation import AutomationEmailDelivery, AutomationExecution
from app.models.enums import InfrastructureCategory, ProjectStatus, VerificationStatus
from app.models.infrastructure import InfrastructureProject
from app.services.automation.email_service import StdlibSmtpTransport
from app.services.intelligence.deduplication import compute_dedup_fingerprint


@pytest.fixture()
def phase68_env(tmp_path, monkeypatch):
    def _forbid(*args, **kwargs):
        raise AssertionError("Real external OpenAI/SMTP socket forbidden in Phase 6.8 offline tests!")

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

    proj = InfrastructureProject(
        project_name="Chennai Metro Corridor 4: Poonamallee–Vadapalani",
        normalized_name="chennai metro corridor 4 poonamallee vadapalani",
        category=InfrastructureCategory.METRO_RAIL.value,
        announcing_authority="CMRL",
        status=ProjectStatus.COMPLETED.value,
        primary_location="Poonamallee",
        verification_status=VerificationStatus.VERIFIED.value,
        dedup_fingerprint=compute_dedup_fingerprint("Corridor 4", "CMRL", "Poonamallee", None),
    )
    db.add(proj)
    db.commit()

    cfg = Settings(
        openai_api_key="sk-offline-p68-test",
        openai_model="gpt-6.2-astra",
        n8n_webhook_secret="p68-n8n-secret",
        automation_admin_api_key="p68-admin-secret",
        automation_enabled=False,
        smtp_enabled=True,
        smtp_host="smtp.gmail.com",
        smtp_port=587,
        smtp_use_tls=True,
        smtp_use_ssl=False,
        smtp_username="itsrajesh2005@gmail.com",
        smtp_password="super-secret-smtp-password",
        smtp_from_email="itsrajesh2005@gmail.com",
        smtp_from_name="StepsStone Intelligence Platform",
        automation_to_emails="www.s.rajesh2005@gmail.com",
        reports_storage_dir=str(tmp_path / "p68_pdfs"),
    )

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: cfg
    client = TestClient(app)
    yield client, db, cfg, monkeypatch
    db.close()


def test_phase68_test_email_uses_existing_data_no_fake_execution_and_idempotency(phase68_env):
    client, db, _, monkeypatch = phase68_env
    sent_calls: list[dict] = []

    def mocked_send(self, message, *, from_addr, to_addrs, settings):
        sent_calls.append(
            {
                "subject": str(message["Subject"]),
                "from": from_addr,
                "to": list(to_addrs),
                "classification": str(message["X-StepsStone-Delivery-Classification"]),
                "body": message.get_body(preferencelist=("plain",)).get_content(),
                "attachments": [att.get_filename() for att in message.iter_attachments()],
            }
        )
        return {
            "provider": "smtp",
            "host": "smtp.gmail.com",
            "port": 587,
            "security": "starttls",
            "status_code": 250,
            "server_reply": "2.0.0 OK",
            "message_id": str(message["Message-ID"]),
        }

    monkeypatch.setattr(StdlibSmtpTransport, "send_message", mocked_send)

    # Unauthenticated request rejected
    r_unauth = client.post("/api/v1/automation/email/test", json={"idempotency_key": "k1"})
    assert r_unauth.status_code in (401, 403, 503)

    hdrs = {"X-Automation-Admin-Key": "p68-admin-secret", "X-Automation-Role": "admin"}
    r1 = client.post(
        "/api/v1/automation/email/test",
        json={"idempotency_key": "p68-test-email-1"},
        headers=hdrs,
    )
    assert r1.status_code == 200
    data = r1.json()
    assert data["duplicate_prevented"] is False
    assert data["astra_calls_executed"] == 0
    assert data["pdf_filename"] == "stepsstone_consolidated_existing_data_test.pdf"
    assert data["pdf_size_bytes"] > 1000
    assert len(data["pdf_sha256"]) == 64

    dlv = data["delivery"]
    assert dlv["execution_id"] is None  # NO fake execution created!
    assert dlv["delivery_classification"] == "email_delivery_test"
    assert dlv["delivery_status"] == "sent"
    assert dlv["recipient_email"] == "www.s.rajesh2005@gmail.com"
    assert dlv["subject"] == "StepsStone Intelligence – Email Delivery Test"
    assert db.scalar(select(func.count(AutomationExecution.id))) == 0

    assert len(sent_calls) == 1
    assert sent_calls[0]["subject"] == "StepsStone Intelligence – Email Delivery Test"
    assert sent_calls[0]["from"] == "itsrajesh2005@gmail.com"
    assert sent_calls[0]["to"] == ["www.s.rajesh2005@gmail.com"]
    assert sent_calls[0]["classification"] == "email_delivery_test"
    assert "system email delivery test" in sent_calls[0]["body"].lower()
    assert "existing infrastructure intelligence data" in sent_calls[0]["body"].lower()
    assert "no new gpt/astra research was executed" in sent_calls[0]["body"].lower()
    assert "no new infrastructure findings were generated" in sent_calls[0]["body"].lower()
    assert sent_calls[0]["attachments"] == ["stepsstone_consolidated_existing_data_test.pdf"]

    # Idempotent repeat does NOT resend
    r2 = client.post(
        "/api/v1/automation/email/test",
        json={"idempotency_key": "p68-test-email-1"},
        headers=hdrs,
    )
    assert r2.status_code == 200
    assert r2.json()["duplicate_prevented"] is True
    assert len(sent_calls) == 1

    # Dashboard shows latest_test_delivery without faking scheduled execution status
    dash = client.get("/api/v1/automation/dashboard").json()
    em = dash["email_monitoring"]
    assert em["latest_execution_id"] is None
    assert em["latest_delivery_status"] == "not_started"
    assert em["latest_test_delivery"]["delivery_status"] == "sent"
    assert em["latest_test_delivery"]["delivery_classification"] == "email_delivery_test"
    assert em["latest_test_delivery"]["recipient_email"] == "www.s.rajesh2005@gmail.com"

    # Dedicated test history endpoint lists record cleanly
    hist = client.get("/api/v1/automation/email/test-history", headers=hdrs).json()
    assert hist["total"] == 1
    assert hist["items"][0]["id"] == dlv["id"]


def test_phase68_smtp_failure_records_failed_without_retry_or_secret_leak(phase68_env):
    client, db, cfg, monkeypatch = phase68_env
    attempts = {"cnt": 0}

    def failing_send(self, message, *, from_addr, to_addrs, settings):
        attempts["cnt"] += 1
        raise smtplib.SMTPAuthenticationError(
            535, b"Auth failed with secret super-secret-smtp-password"
        )

    monkeypatch.setattr(StdlibSmtpTransport, "send_message", failing_send)

    r_fail = client.post(
        "/api/v1/automation/email/test",
        json={"idempotency_key": "p68-fail-1"},
        headers={"X-Automation-Admin-Key": "p68-admin-secret", "X-Automation-Role": "admin"},
    )
    assert r_fail.status_code == 502
    assert attempts["cnt"] == 1  # Strictly NO automatic retries!
    assert "super-secret-smtp-password" not in r_fail.text

    row = db.scalar(select(AutomationEmailDelivery))
    assert row is not None
    assert row.execution_id is None
    assert row.delivery_classification == "email_delivery_test"
    assert row.delivery_status == "failed"
    assert "super-secret-smtp-password" not in (row.error_message or "")
