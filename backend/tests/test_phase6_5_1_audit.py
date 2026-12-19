"""Offline verification suite for Phase 6.5.1 Automation Dashboard Configuration Audit."""

import smtplib
from datetime import datetime, timedelta, timezone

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
from app.models.automation import AutomationSchedule
from app.models.enums import (
    InfrastructureCategory,
    ProjectStatus,
    ResearchRunStatus,
    RunScope,
    TriggerType,
)
from app.models.infrastructure import InfrastructureProject, MonitoredLocation, ResearchRun
from app.services.automation.orchestration_service import (
    LEGACY_NON_ROLLING_CRON,
    compute_next_run_at,
    get_or_init_schedule,
    reconcile_schedule_next_run,
    recover_stale_executions,
)
from app.services.intelligence.deduplication import compute_dedup_fingerprint


@pytest.fixture()
def audit_env(monkeypatch):
    def _block_openai(*args, **kwargs):
        raise AssertionError("Paid OpenAI call attempted during Phase 6.5.1 audit test!")

    def _block_smtp(*args, **kwargs):
        raise AssertionError("Live SMTP call attempted during Phase 6.5.1 audit test!")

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

    cfg = Settings(
        openai_api_key="sk-offline-p651-test",
        openai_model="gpt-6.2-astra",
        n8n_webhook_secret="",
        automation_admin_api_key="p651-admin-secret",
        automation_enabled=False,
        automation_schedule_interval_days=15,
        automation_schedule_hour_utc=2,
        automation_schedule_minute_utc=0,
        smtp_enabled=False,
        smtp_host="smtp.gmail.com",
        smtp_port=587,
        smtp_username="itsrajesh2005@gmail.com",
        smtp_password="MOCKED-APP-PASSWORD-NEVER-EXPOSED",
        smtp_use_tls=True,
        smtp_use_ssl=False,
        smtp_from_email="itsrajesh2005@gmail.com",
        smtp_from_name="StepsStone Intelligence Platform",
        automation_to_emails="mdstepsstone@gmail.com",
        automation_cc_emails="",
        automation_monthly_budget_usd=None,
        automation_execution_budget_usd=None,
    )

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: cfg
    client = TestClient(app)
    yield client, db, cfg, app
    db.close()


def test_canonical_email_env_and_intended_addresses_without_secrets(audit_env, monkeypatch):
    client, db, cfg, _ = audit_env

    # Canonical AUTOMATION_TO_EMAILS env variable takes precedence cleanly
    monkeypatch.setenv("AUTOMATION_TO_EMAILS", "mdstepsstone@gmail.com")
    loaded = Settings(_env_file=None)
    assert loaded.automation_to_list == ["mdstepsstone@gmail.com"]

    # Dashboard reflects configured sender & recipient count safely with SMTP_ENABLED=false
    dash = client.get("/api/v1/automation/dashboard").json()
    email_mon = dash["email_monitoring"]
    assert email_mon["readiness"]["smtp_enabled"] is False
    assert email_mon["readiness"]["configured"] is True
    assert email_mon["readiness"]["from_email"] == "itsrajesh2005@gmail.com"
    assert email_mon["readiness"]["configured_to_emails"] == ["mdstepsstone@gmail.com"]
    assert email_mon["readiness"]["configured_recipient_count"] == 1
    assert "MOCKED-APP-PASSWORD-NEVER-EXPOSED" not in str(dash)

    # SMTP readiness indicator must distinguish disabled (vs unconfigured) cleanly
    readiness_map = {item["key"]: item for item in dash["configuration_readiness"]}
    assert readiness_map["smtp"]["state"] == "disabled"
    assert "AUTOMATION_TO_EMAILS" in readiness_map["smtp"]["detail"]
    assert readiness_map["n8n_webhook_secret"]["state"] == "unconfigured"
    assert readiness_map["monthly_api_budget"]["state"] == "unconfigured"
    assert readiness_map["per_execution_api_budget"]["state"] == "unconfigured"
    assert readiness_map["schedule_configuration"]["state"] == "disabled"


def test_category_13_vs_14_and_historical_research_separation(audit_env):
    client, db, _, _ = audit_env
    locs = list(db.scalars(select(MonitoredLocation)).all())
    assert len(locs) == 12

    # Seed legacy populated category ('Industrial & IT Park') + 7 historical Module 1 ResearchRuns
    db.add(
        InfrastructureProject(
            project_name="Legacy Industrial Corridor",
            normalized_name="legacy industrial corridor",
            category=InfrastructureCategory.INDUSTRIAL_IT_PARK.value,
            announcing_authority="TIDCO",
            status=ProjectStatus.ONGOING.value,
            primary_location="Oragadam",
            dedup_fingerprint=compute_dedup_fingerprint("Legacy Industrial Corridor", "TIDCO", "Oragadam", None),
        )
    )
    for i in range(1, 8):
        db.add(
            ResearchRun(
                trigger_type=TriggerType.MANUAL.value,
                run_scope=RunScope.CORRIDOR_DISCOVERY.value,
                status=ResearchRunStatus.FAILED.value if i in (2, 6) else ResearchRunStatus.COMPLETED.value,
                target_locations=["OMR"],
                projects_discovered=8 if i not in (2, 6) else 0,
                projects_created=1 if i not in (2, 6) else 0,
                error_message="Historical test error" if i in (2, 6) else None,
            )
        )
    db.commit()

    dash = client.get("/api/v1/automation/dashboard").json()
    totals = dash["research_monitoring"]["totals"]
    assert totals["planner_categories_count"] == 13
    assert totals["categories_count"] == 14
    assert totals["populated_categories_count"] == 1

    cats_by_name = {c["category"]: c for c in dash["research_monitoring"]["categories"]}
    assert cats_by_name[InfrastructureCategory.INDUSTRIAL_IT_PARK.value]["in_active_research_plan"] is False
    assert cats_by_name[InfrastructureCategory.INDUSTRIAL_IT_PARK.value]["category_role"] == "Legacy DB Category"
    assert cats_by_name[InfrastructureCategory.METRO_RAIL.value]["in_active_research_plan"] is True

    # 7 historical Module 1 runs appear strictly separately from 0 AutomationExecutions
    assert dash["overview"]["total_executions"] == 0
    assert len(dash["executions_history"]) == 0
    hist = dash["historical_research_runs"]
    assert hist["total_runs"] == 7
    assert hist["completed_runs"] == 5
    assert hist["failed_runs"] == 2
    assert all(not r["is_automation_linked"] for r in hist["runs"])

    # Failed tasks tag historical Module 1 run errors accurately
    assert len(dash["research_monitoring"]["failed_tasks"]) == 2
    assert all(t["task_scope"] == "historical_module1" for t in dash["research_monitoring"]["failed_tasks"])


def test_rolling_15_day_scheduling_across_month_boundaries_and_restart_recovery(audit_env):
    client, db, cfg, _ = audit_env

    # 1. Exact rolling 15-day calculation across Jan 31 -> Feb 15 -> Mar 2 -> Mar 17 (unlike DOM '*/15' cron!)
    jan_31 = datetime(2026, 1, 31, 2, 0, tzinfo=timezone.utc)
    next_feb = compute_next_run_at(
        interval_days=15,
        last_run_at=jan_31,
        hour_utc=2,
        minute_utc=0,
        now=datetime(2026, 1, 31, 3, 0, tzinfo=timezone.utc),
    )
    assert next_feb == datetime(2026, 2, 15, 2, 0, tzinfo=timezone.utc)

    next_mar = compute_next_run_at(
        interval_days=15,
        last_run_at=next_feb,
        hour_utc=2,
        minute_utc=0,
        now=datetime(2026, 2, 15, 3, 0, tzinfo=timezone.utc),
    )
    assert next_mar == datetime(2026, 3, 2, 2, 0, tzinfo=timezone.utc)

    # 2. Legacy non-rolling cron '0 2 */15 * *' is cleaned and missed next_run_at advances cleanly on restart recovery
    sched = AutomationSchedule(
        workflow_key="infrastructure_15day_cycle",
        is_enabled=False,
        is_paused=False,
        interval_days=15,
        cron_expression=LEGACY_NON_ROLLING_CRON,
        next_scheduled_at=datetime(2026, 1, 1, 2, 0, tzinfo=timezone.utc),
        recipient_emails=["mdstepsstone@gmail.com"],
        n8n_workflow_active_verified=False,
    )
    db.add(sched)
    db.commit()

    # Simulate restart recovery catching up a stale schedule cleanly WITHOUT activating it
    now_ref = datetime(2026, 2, 10, 12, 0, tzinfo=timezone.utc)
    reconcile_schedule_next_run(db, schedule=sched, settings=cfg, now=now_ref, commit=True)
    assert sched.cron_expression is None
    assert sched.is_enabled is False
    assert sched.n8n_workflow_active_verified is False
    assert sched.next_scheduled_at is not None
    next_dt = sched.next_scheduled_at.replace(tzinfo=timezone.utc) if sched.next_scheduled_at.tzinfo is None else sched.next_scheduled_at
    assert next_dt > now_ref
    # Jan 1 -> Jan 16 -> Jan 31 -> Feb 15 (exact multiple of 15 days!)
    assert next_dt == datetime(2026, 2, 15, 2, 0, tzinfo=timezone.utc)

    # Ensure recover_stale_executions also reconciles next_scheduled_at without activating n8n
    sched.next_scheduled_at = datetime.now(timezone.utc) - timedelta(days=2)
    db.commit()
    recover_stale_executions(db, settings=cfg)
    db.refresh(sched)
    reconciled_next = (
        sched.next_scheduled_at.replace(tzinfo=timezone.utc)
        if sched.next_scheduled_at and sched.next_scheduled_at.tzinfo is None
        else sched.next_scheduled_at
    )
    assert reconciled_next is not None and reconciled_next > datetime.now(timezone.utc)
    assert sched.is_enabled is False
    get_or_init_schedule(db, settings=cfg)
