"""Offline tests for Phase 6.1 15-day automation foundation (zero OpenAI/SMTP calls)."""

import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.session import get_db
from app.main import create_app
from app.models.automation import AutomationExecution, AutomationExecutionStep
from app.models.enums import (
    AutomationExecutionStatus,
    AutomationStage,
    AutomationStepStatus,
    AutomationTriggerSource,
    BudgetRequestStatus,
)
from app.services.automation.budget_service import record_budget_usage
from app.services.automation.orchestration_service import (
    compute_exponential_backoff_seconds,
    recover_stale_executions,
)


def _make_hmac_headers(body_bytes: bytes, signing_secret: str, ts: int | None = None) -> dict[str, str]:
    timestamp = str(ts if ts is not None else int(time.time()))
    payload = f"{timestamp}.".encode("utf-8") + body_bytes
    sig = hmac.new(signing_secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return {
        "X-N8N-Timestamp": timestamp,
        "X-N8N-Signature": f"sha256={sig}",
    }


@pytest.fixture()
def phase61_env(monkeypatch):
    def _block_openai(*args, **kwargs):
        raise AssertionError("Outbound OpenAI call attempted during Phase 6.1 offline test!")

    monkeypatch.setattr("openai.OpenAI", _block_openai)

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSession()

    settings_holder: dict[str, Settings] = {
        "cfg": Settings(
            openai_api_key="",
            n8n_webhook_secret="primary-n8n-secret",
            n8n_webhook_secret_previous="rotated-old-secret",
            n8n_hmac_signing_secret="",
            automation_admin_api_key="admin-control-secret",
            automation_enabled=True,
            automation_monthly_budget_usd=10.0,
            automation_monthly_budget_inr=850.0,
            automation_usd_to_inr_rate=85.0,
            automation_execution_budget_usd=3.0,
        )
    }

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: settings_holder["cfg"]
    client = TestClient(app)

    yield client, db, settings_holder
    db.close()


def test_n8n_webhook_auth_secret_rotation_and_hmac(phase61_env):
    client, _db, settings_holder = phase61_env

    # 1. Fail closed when no webhook secret configured
    settings_holder["cfg"] = Settings(
        openai_api_key="",
        n8n_webhook_secret="",
        n8n_webhook_secret_previous="",
        automation_admin_api_key="admin-control-secret",
    )
    r_unconf = client.post("/api/v1/automation/n8n/schedule-trigger", json={"idempotency_key": "k0"})
    assert r_unconf.status_code == 503

    # Restore configured secrets (enable HMAC signing too)
    settings_holder["cfg"] = Settings(
        openai_api_key="",
        n8n_webhook_secret="primary-n8n-secret",
        n8n_webhook_secret_previous="rotated-old-secret",
        n8n_hmac_signing_secret="hmac-signing-key",
        automation_admin_api_key="admin-control-secret",
        automation_enabled=True,
    )

    body = {"idempotency_key": "cycle-2026-12-09-p1", "notes": "first test"}
    raw = json.dumps(body).encode("utf-8")

    # 2. Bad secret -> 401
    r_bad_sec = client.post(
        "/api/v1/automation/n8n/schedule-trigger",
        content=raw,
        headers={
            "Content-Type": "application/json",
            "X-N8N-Webhook-Secret": "wrong-secret",
            **_make_hmac_headers(raw, "hmac-signing-key"),
        },
    )
    assert r_bad_sec.status_code == 401

    # 3. Missing HMAC -> 401
    r_no_hmac = client.post(
        "/api/v1/automation/n8n/schedule-trigger",
        content=raw,
        headers={
            "Content-Type": "application/json",
            "X-N8N-Webhook-Secret": "primary-n8n-secret",
        },
    )
    assert r_no_hmac.status_code == 401

    # 4. Expired HMAC timestamp -> 401
    old_ts = int(time.time()) - 900
    r_expired = client.post(
        "/api/v1/automation/n8n/schedule-trigger",
        content=raw,
        headers={
            "Content-Type": "application/json",
            "X-N8N-Webhook-Secret": "primary-n8n-secret",
            **_make_hmac_headers(raw, "hmac-signing-key", ts=old_ts),
        },
    )
    assert r_expired.status_code == 401

    # 5. Primary secret + valid HMAC -> 202
    r_ok = client.post(
        "/api/v1/automation/n8n/schedule-trigger",
        content=raw,
        headers={
            "Content-Type": "application/json",
            "X-N8N-Webhook-Secret": "primary-n8n-secret",
            **_make_hmac_headers(raw, "hmac-signing-key"),
        },
    )
    assert r_ok.status_code == 202
    data = r_ok.json()
    assert data["duplicate_prevented"] is False
    assert data["execution"]["status"] == AutomationExecutionStatus.COMPLETED.value
    assert len(data["execution"]["steps"]) == 7
    assert data["execution"]["steps"][0]["step_name"] == AutomationStage.SCHEDULER.value
    assert data["execution"]["steps"][0]["status"] == AutomationStepStatus.COMPLETED.value

    # 6. Zero-downtime rotation secret -> 202 on a distinct cycle key
    body2 = {"idempotency_key": "cycle-2026-12-24-rot"}
    raw2 = json.dumps(body2).encode("utf-8")
    r_rot = client.post(
        "/api/v1/automation/n8n/schedule-trigger",
        content=raw2,
        headers={
            "Content-Type": "application/json",
            "X-N8N-Webhook-Secret": "rotated-old-secret",
            **_make_hmac_headers(raw2, "hmac-signing-key"),
        },
    )
    assert r_rot.status_code == 202
    assert r_rot.json()["execution"]["id"] != data["execution"]["id"]


def test_admin_rbac_pause_resume_and_config_controls(phase61_env):
    client, _db, _holder = phase61_env

    # Unauthorized without admin key
    assert client.post("/api/v1/automation/pause").status_code == 401

    # Forbidden for non-admin role
    r_viewer = client.post(
        "/api/v1/automation/pause",
        headers={
            "X-Automation-Admin-Key": "admin-control-secret",
            "X-Automation-Role": "viewer",
        },
    )
    assert r_viewer.status_code == 403

    admin_hdrs = {
        "X-Automation-Admin-Key": "admin-control-secret",
        "X-Automation-Role": "admin",
    }

    # Config PATCH updates interval, budgets & recipients cleanly
    r_cfg = client.patch(
        "/api/v1/automation/config",
        json={
            "interval_days": 15,
            "monthly_budget_usd": "25.0000",
            "monthly_budget_inr": "2125.00",
            "per_execution_budget_usd": "5.0000",
            "recipient_emails": ["ops@stepsstone-example.invalid"],
        },
        headers=admin_hdrs,
    )
    assert r_cfg.status_code == 200
    assert r_cfg.json()["monthly_budget_usd"] == "25.0000"
    assert r_cfg.json()["recipient_emails"] == ["ops@stepsstone-example.invalid"]

    # Pause stops scheduled triggers with 409
    r_pause = client.post("/api/v1/automation/pause", headers=admin_hdrs)
    assert r_pause.status_code == 200
    assert r_pause.json()["is_paused"] is True

    r_blocked = client.post(
        "/api/v1/automation/n8n/schedule-trigger",
        json={"idempotency_key": "paused-run"},
        headers={"X-N8N-Webhook-Secret": "primary-n8n-secret"},
    )
    assert r_blocked.status_code == 409

    # Resume restores triggers
    r_resume = client.post("/api/v1/automation/resume", headers=admin_hdrs)
    assert r_resume.status_code == 200
    assert r_resume.json()["is_paused"] is False

    r_manual = client.post(
        "/api/v1/automation/executions/start",
        json={"idempotency_key": "manual-start-1"},
        headers=admin_hdrs,
    )
    assert r_manual.status_code == 202

    # Read-only status exposes zero secrets
    r_status = client.get("/api/v1/automation/status")
    assert r_status.status_code == 200
    raw_txt = r_status.text
    assert "primary-n8n-secret" not in raw_txt
    assert "rotated-old-secret" not in raw_txt
    assert "admin-control-secret" not in raw_txt
    assert r_status.json()["security_readiness"]["n8n_secret_configured"] is True
    assert r_status.json()["security_readiness"]["n8n_rotation_secret_configured"] is True


def test_idempotency_and_overlap_prevention(phase61_env):
    client, db, _holder = phase61_env

    r1 = client.post(
        "/api/v1/automation/n8n/schedule-trigger",
        json={"idempotency_key": "cycle-dup-1"},
        headers={"X-N8N-Webhook-Secret": "primary-n8n-secret"},
    )
    assert r1.status_code == 202
    exec_id = r1.json()["execution"]["id"]

    # Repeated trigger with identical key -> duplicate prevented, same execution returned
    r2 = client.post(
        "/api/v1/automation/n8n/schedule-trigger",
        json={"idempotency_key": "cycle-dup-1"},
        headers={"X-N8N-Webhook-Secret": "primary-n8n-secret"},
    )
    assert r2.status_code == 202
    assert r2.json()["duplicate_prevented"] is True
    assert r2.json()["execution"]["id"] == exec_id

    # Simulate an active in-flight execution (completed_at=None)
    now = datetime.now(timezone.utc)
    db.add(
        AutomationExecution(
            execution_uid="exec-active-lock",
            workflow_key="infrastructure_15day_cycle",
            trigger_source=AutomationTriggerSource.N8N_SCHEDULER.value,
            idempotency_key="active-inflight",
            status=AutomationExecutionStatus.RUNNING.value,
            current_stage=AutomationStage.DISCOVERY.value,
            started_at=now,
            heartbeat_at=now,
            completed_at=None,
        )
    )
    db.commit()

    # Different idempotency key while running -> 409 Conflict overlap guard
    r_overlap = client.post(
        "/api/v1/automation/n8n/schedule-trigger",
        json={"idempotency_key": "cycle-overlap-2"},
        headers={"X-N8N-Webhook-Secret": "primary-n8n-secret"},
    )
    assert r_overlap.status_code == 409
    assert "Overlapping runs are blocked" in r_overlap.json()["detail"]


def test_monthly_usd_inr_budget_ceiling_and_exhaustion_stop(phase61_env):
    client, db, _holder = phase61_env

    # Record failed + succeeded usage pushing spend above $10.00 monthly ceiling
    record_budget_usage(
        db,
        operation_type="discovery",
        request_status=BudgetRequestStatus.FAILED,
        model_name="gpt-6.2-astra",
        input_tokens=50000,
        output_tokens=10000,
        total_tokens=60000,
        actual_cost_usd=Decimal("4.250000"),
        usd_to_inr_rate=Decimal("85.0"),
        notes="Partial failed request cost captured",
    )
    record_budget_usage(
        db,
        operation_type="project_deep_research",
        request_status=BudgetRequestStatus.SUCCEEDED,
        model_name="gpt-6.2-astra",
        input_tokens=100000,
        output_tokens=20000,
        total_tokens=120000,
        actual_cost_usd=Decimal("6.000000"),
        usd_to_inr_rate=Decimal("85.0"),
    )

    r_budget = client.get("/api/v1/automation/budget")
    assert r_budget.status_code == 200
    b_data = r_budget.json()
    assert Decimal(b_data["spent_usd"]) == Decimal("10.250000")
    assert Decimal(b_data["remaining_usd"]) == Decimal("0.000000")
    assert b_data["is_budget_exhausted"] is True
    assert "OpenAI organization/project billing portal" in b_data["cap_limitation_note"]

    # Subsequent trigger stops safely with budget_exhausted status & logs blocked request
    r_stop = client.post(
        "/api/v1/automation/n8n/schedule-trigger",
        json={"idempotency_key": "cycle-over-budget"},
        headers={"X-N8N-Webhook-Secret": "primary-n8n-secret"},
    )
    assert r_stop.status_code == 202
    stop_exec = r_stop.json()["execution"]
    assert stop_exec["status"] == AutomationExecutionStatus.BUDGET_EXHAUSTED.value
    assert stop_exec["budget_exhausted"] is True
    assert "exhausted" in stop_exec["budget_stop_reason"].lower()

    logs = client.get("/api/v1/automation/budget/logs").json()
    assert any(row["request_status"] == BudgetRequestStatus.BLOCKED_BUDGET.value for row in logs)


def test_exponential_backoff_and_stale_restart_recovery(phase61_env):
    client, db, settings_holder = phase61_env

    assert compute_exponential_backoff_seconds(0, base_seconds=60) == 60
    assert compute_exponential_backoff_seconds(1, base_seconds=60) == 120
    assert compute_exponential_backoff_seconds(2, base_seconds=60) == 240
    assert compute_exponential_backoff_seconds(10, base_seconds=60, max_cap_seconds=1800) == 1800

    now = datetime.now(timezone.utc)
    stale_exec = AutomationExecution(
        execution_uid="exec-stale-restart",
        workflow_key="infrastructure_15day_cycle",
        trigger_source=AutomationTriggerSource.N8N_SCHEDULER.value,
        idempotency_key="stale-exec-key",
        status=AutomationExecutionStatus.RUNNING.value,
        current_stage=AutomationStage.DISCOVERY.value,
        started_at=now - timedelta(minutes=2),
        heartbeat_at=now - timedelta(minutes=10),
        timeout_seconds=1800,
        retry_count=1,
        max_retries=3,
    )
    timed_out_exec = AutomationExecution(
        execution_uid="exec-timeout-restart",
        workflow_key="infrastructure_15day_cycle",
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL.value,
        idempotency_key="timeout-exec-key",
        status=AutomationExecutionStatus.RUNNING.value,
        current_stage=AutomationStage.REPORT_GENERATION.value,
        started_at=now - timedelta(hours=2),
        heartbeat_at=now,
        timeout_seconds=600,
        retry_count=0,
        max_retries=3,
    )
    db.add_all([stale_exec, timed_out_exec])
    db.flush()
    db.add(
        AutomationExecutionStep(
            execution_id=stale_exec.id,
            step_name=AutomationStage.DISCOVERY.value,
            step_order=2,
            status=AutomationStepStatus.RUNNING.value,
            attempt_count=1,
            started_at=now - timedelta(minutes=2),
        )
    )
    db.commit()

    rec = recover_stale_executions(db, settings=settings_holder["cfg"])
    assert rec["recovered_executions"] == 1
    assert rec["timed_out_executions"] == 1
    assert rec["recovered_steps"] == 1

    stale_reloaded = db.get(AutomationExecution, stale_exec.id)
    timed_reloaded = db.get(AutomationExecution, timed_out_exec.id)
    assert stale_reloaded.status == AutomationExecutionStatus.FAILED.value
    assert stale_reloaded.error_category == "worker_interrupted"
    assert stale_reloaded.next_retry_at is not None
    assert timed_reloaded.status == AutomationExecutionStatus.FAILED.value
    assert timed_reloaded.error_category == "execution_timeout"

    step_reloaded = db.scalar(
        select(AutomationExecutionStep).where(AutomationExecutionStep.execution_id == stale_exec.id)
    )
    assert step_reloaded.status == AutomationStepStatus.FAILED.value

    # Recovery endpoint works cleanly with admin RBAC
    r_execs = client.get("/api/v1/automation/executions")
    assert r_execs.status_code == 200
    assert r_execs.json()["total"] == 2
