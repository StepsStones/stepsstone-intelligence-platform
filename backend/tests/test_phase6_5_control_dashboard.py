"""Offline tests for Phase 6.5 Automation Control Dashboard, Monitoring & Recovery."""

import smtplib
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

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
    AutomationStepStatus,
    AutomationTriggerSource,
    BudgetRequestStatus,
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
    InfrastructureProject,
    InfrastructureSource,
    MonitoredLocation,
    ProjectLocationMapping,
    ResearchRun,
)
from app.models.research_engine import BulkResearchJob, BulkResearchJobItem
from app.services.automation.budget_service import record_budget_usage
from app.services.automation.orchestration_service import (
    get_or_init_schedule,
    trigger_automation_execution,
)
from app.services.automation.report_orchestrator import AutomationReportOrchestrator
from app.services.intelligence.deduplication import compute_dedup_fingerprint
from app.services.research.category_research_strategy import get_category_strategy
from app.services.research.deep_research_agent import (
    DeepProjectResearchAgent,
    DeepResearchExecutionOutput,
    DeepResearchExtractionResult,
)


@pytest.fixture()
def phase65_env(tmp_path, monkeypatch):
    def _block_openai(*args, **kwargs):
        raise AssertionError("Paid OpenAI call attempted during Phase 6.5 offline test!")

    def _block_smtp(*args, **kwargs):
        raise AssertionError("Live SMTP call attempted during Phase 6.5 offline test!")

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
        openai_api_key="sk-offline-p65-test",
        openai_model="gpt-6.2-astra",
        n8n_webhook_secret="p65-n8n-secret",
        automation_admin_api_key="p65-admin-secret",
        automation_enabled=False,
        reports_storage_dir=str(tmp_path / "phase65_pdfs"),
        smtp_enabled=True,
        smtp_host="smtp.test.internal",
        smtp_port=587,
        smtp_username="bot-user@test.internal",
        smtp_password="SUPER-SECRET-SMTP-PASS-65",
        smtp_from_email="reports@test.internal",
        automation_to_emails="mgmt@test.internal",
        automation_monthly_budget_usd=None,
        automation_monthly_budget_inr=None,
        automation_execution_budget_usd=None,
    )

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: cfg
    client = TestClient(app)
    yield client, db, cfg, locs, tmp_path, app, monkeypatch
    db.close()


def test_dashboard_empty_and_unconfigured_states(phase65_env):
    client, _, cfg, _, _, app, _ = phase65_env

    # Unconfigured secrets + unconfigured budget ceilings must remain explicitly null/not_configured
    unconfigured_cfg = cfg.model_copy(
        update={
            "n8n_webhook_secret": "",
            "smtp_enabled": False,
            "smtp_host": "",
            "smtp_from_email": "",
            "automation_to_emails": "",
            "automation_monthly_budget_usd": None,
            "automation_monthly_budget_inr": None,
            "automation_execution_budget_usd": None,
        }
    )
    app.dependency_overrides[get_settings] = lambda: unconfigured_cfg

    r = client.get("/api/v1/automation/dashboard")
    assert r.status_code == 200
    data = r.json()

    assert data["overview"]["overall_status"] == "disabled"
    assert data["overview"]["total_executions"] == 0
    assert data["budget_monitoring"]["summary"]["monthly_budget_usd"] is None
    assert data["budget_monitoring"]["summary"]["monthly_budget_inr"] is None
    assert data["budget_monitoring"]["summary"]["per_execution_budget_usd"] is None
    assert data["budget_monitoring"]["summary"]["remaining_usd"] is None
    assert data["n8n_integration"]["activation_status"] == "not_configured"
    assert data["n8n_integration"]["webhook_secret_configured"] is False
    assert len(data["research_monitoring"]["locations"]) == 12
    assert len(data["research_monitoring"]["categories"]) == 13
    assert "SUPER-SECRET-SMTP-PASS-65" not in r.text
    assert "p65-n8n-secret" not in r.text


def test_dashboard_full_telemetry_pause_resume_and_n8n_readiness_states(phase65_env):
    client, db, cfg, locs, _, _, _ = phase65_env
    admin_hdrs = {"X-Automation-Admin-Key": "p65-admin-secret", "X-Automation-Role": "admin"}

    schedule = get_or_init_schedule(db, settings=cfg)
    schedule.monthly_budget_usd = Decimal("25.0000")
    schedule.monthly_budget_inr = Decimal("2100.00")
    schedule.usd_to_inr_rate = Decimal("84.0000")
    schedule.per_execution_budget_usd = Decimal("5.0000")
    db.commit()

    # Seed verified & incomplete projects across 2 locations/categories
    run = ResearchRun(
        trigger_type=TriggerType.N8N_WEBHOOK.value,
        run_scope=RunScope.SCHEDULED_CYCLE.value,
        status=ResearchRunStatus.COMPLETED.value,
        target_locations=["OMR", "Sriperumbudur"],
        projects_discovered=2,
        projects_created=2,
    )
    db.add(run)
    db.flush()

    p1 = InfrastructureProject(
        project_name="OMR Metro Depot Phase 2",
        normalized_name="omr metro depot phase 2",
        category=InfrastructureCategory.METRO_RAIL.value,
        announcing_authority="CMRL",
        status=ProjectStatus.ONGOING.value,
        primary_location="OMR",
        estimated_cost="₹500 crore",
        announcement_date=date(2024, 1, 10),
        expected_completion_date="2027-06-01",
        verification_status=VerificationStatus.VERIFIED.value,
        latest_research_run_id=run.id,
        dedup_fingerprint=compute_dedup_fingerprint("OMR Metro Depot Phase 2", "CMRL", "OMR", None),
    )
    p2 = InfrastructureProject(
        project_name="Sriperumbudur Multi-Modal Node",
        normalized_name="sriperumbudur multi modal node",
        category=InfrastructureCategory.PORT_LOGISTICS.value,
        announcing_authority="NHAI",
        status=ProjectStatus.PROPOSED.value,
        primary_location="Sriperumbudur",
        has_conflicting_claims=True,
        verification_status=VerificationStatus.UNVERIFIED.value,
        latest_research_run_id=run.id,
        dedup_fingerprint=compute_dedup_fingerprint("Sriperumbudur Multi-Modal Node", "NHAI", "Sriperumbudur", None),
    )
    db.add_all([p1, p2])
    db.flush()
    db.add(
        InfrastructureSource(
            project_id=p1.id,
            research_run_id=run.id,
            source_title="CMRL Official Note",
            source_url="https://chennaimetrorail.org/omr-depot",
            source_domain="chennaimetrorail.org",
            source_type="statutory_body",
            is_official=True,
            verification_status=VerificationStatus.VERIFIED.value,
        )
    )
    db.add(
        ProjectLocationMapping(
            project_id=p1.id,
            location_id=next(loc.id for loc in locs if loc.name == "OMR"),
            relevance_type="direct",
            impact_classification="Direct Scope",
            evidence_basis="Located on OMR corridor.",
        )
    )
    db.commit()

    # Completed n8n execution + reports + budget logs + email logs
    ex1, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="p65-exec-1",
        queued_for_execution=True,
        settings=cfg,
    )
    ex1.trigger_source = AutomationTriggerSource.N8N_SCHEDULER.value
    ex1.research_run_id = run.id
    ex1.projects_discovered = 2
    ex1.projects_created = 2
    ex1.projects_updated = 1
    ex1.input_tokens = 1200
    ex1.output_tokens = 400
    ex1.total_tokens = 1600
    ex1.actual_cost_usd = Decimal("0.250000")
    ex1.actual_cost_inr = Decimal("21.00")
    ex1.completed_at = datetime.now(timezone.utc)
    ex1.status = AutomationExecutionStatus.COMPLETED.value
    db.commit()

    ex1 = AutomationReportOrchestrator(settings=cfg).generate_reports_for_execution(
        db,
        execution_id=ex1.id,
        use_ai=False,
        auto_send_email=False,
    )
    ex1.email_delivery_status = EmailDeliveryStatus.PARTIAL_FAILURE.value
    db.add(
        AutomationEmailDelivery(
            execution_id=ex1.id,
            recipient_email="mgmt@test.internal",
            delivery_status=EmailDeliveryStatus.SENT.value,
            attempt_count=1,
            sent_at=datetime.now(timezone.utc),
            last_attempt_at=datetime.now(timezone.utc),
        )
    )
    db.add(
        AutomationEmailDelivery(
            execution_id=ex1.id,
            recipient_email="board@test.internal",
            delivery_status=EmailDeliveryStatus.FAILED.value,
            attempt_count=1,
            error_message="451 Temporary failure (bot-user@test.internal / SUPER-SECRET-SMTP-PASS-65)",
            last_attempt_at=datetime.now(timezone.utc),
        )
    )
    record_budget_usage(
        db,
        operation_type="discovery",
        request_status=BudgetRequestStatus.SUCCEEDED,
        execution_id=ex1.id,
        total_tokens=1600,
        actual_cost_usd=Decimal("0.250000"),
        usd_to_inr_rate=Decimal("84.0000"),
    )
    record_budget_usage(
        db,
        operation_type="deep_research",
        request_status=BudgetRequestStatus.BLOCKED_BUDGET,
        execution_id=ex1.id,
        notes="Stopped before cap",
    )
    db.commit()

    # Check dashboard JSON sections & redaction
    dash = client.get("/api/v1/automation/dashboard").json()
    assert dash["overview"]["completed_executions"] == 1
    assert dash["overview"]["total_executions"] == 1
    assert dash["research_monitoring"]["totals"]["total_projects"] == 2
    assert dash["research_monitoring"]["totals"]["officially_verified_projects"] == 1
    assert len(dash["executions_history"]) == 1
    assert dash["executions_history"][0]["emails_sent_count"] == 1
    assert dash["executions_history"][0]["emails_failed_count"] == 1
    assert dash["executions_history"][0]["consolidated_pdf_ready"] is True
    assert len(dash["reports_overview"]["consolidated_reports"]) == 1
    assert len(dash["reports_overview"]["individual_reports"]) == 2
    assert dash["email_monitoring"]["readiness"]["from_email"] == "reports@test.internal"
    assert dash["email_monitoring"]["latest_sent_count"] == 1
    assert dash["email_monitoring"]["latest_failed_count"] == 1
    assert "SUPER-SECRET-SMTP-PASS-65" not in str(dash)
    assert "[REDACTED]" in (dash["email_monitoring"]["safe_error_message"] or "")
    assert dash["budget_monitoring"]["summary"]["succeeded_requests_count"] == 1
    assert dash["budget_monitoring"]["summary"]["blocked_requests_count"] == 1
    assert Decimal(dash["budget_monitoring"]["summary"]["spent_usd"]) == Decimal("0.250000")

    # Initial n8n state: secret configured, schedule disabled -> configured_but_inactive
    assert dash["n8n_integration"]["activation_status"] == "configured_but_inactive"
    assert dash["n8n_integration"]["last_successful_execution_id"] == ex1.id

    # Admin enables & marks n8n active verified -> active_and_verified
    client.patch(
        "/api/v1/automation/config",
        json={"is_enabled": True, "n8n_workflow_active_verified": True},
        headers=admin_hdrs,
    )
    dash_active = client.get("/api/v1/automation/dashboard").json()
    assert dash_active["n8n_integration"]["activation_status"] == "active_and_verified"

    # Pause with explicit reason -> pause_reason reflected, history preserved
    r_pause = client.post(
        "/api/v1/automation/pause",
        json={"reason": "Holiday freeze"},
        headers=admin_hdrs,
    )
    assert r_pause.status_code == 200
    dash_paused = client.get("/api/v1/automation/dashboard").json()
    assert dash_paused["overview"]["is_paused"] is True
    assert dash_paused["overview"]["pause_reason"] == "Holiday freeze"
    assert dash_paused["overview"]["total_executions"] == 1

    # Recent failed n8n trigger -> connection_error
    client.post("/api/v1/automation/resume", headers=admin_hdrs)
    ex_fail, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.N8N_SCHEDULER,
        idempotency_key="p65-exec-n8n-err",
        queued_for_execution=True,
        settings=cfg,
    )
    ex_fail.status = AutomationExecutionStatus.FAILED.value
    ex_fail.error_message = "Upstream webhook connection reset"
    ex_fail.completed_at = datetime.now(timezone.utc)
    ex_fail.created_at = datetime.now(timezone.utc) + timedelta(seconds=5)
    db.commit()

    dash_err = client.get("/api/v1/automation/dashboard").json()
    assert dash_err["n8n_integration"]["activation_status"] == "connection_error"
    assert dash_err["n8n_integration"]["last_failed_execution_id"] == ex_fail.id
    assert len(dash_err["failed_executions"]) == 1


def test_failed_research_retry_idempotency_rbac_and_limits(phase65_env, monkeypatch):
    client, db, cfg, locs, _, _, _ = phase65_env
    admin_hdrs = {"X-Automation-Admin-Key": "p65-admin-secret", "X-Automation-Role": "admin"}
    viewer_hdrs = {"X-Automation-Admin-Key": "p65-admin-secret", "X-Automation-Role": "viewer"}

    get_or_init_schedule(db, settings=cfg)
    p_done = InfrastructureProject(
        project_name="Already Researched Project",
        normalized_name="already researched project",
        category=InfrastructureCategory.HIGHWAY.value,
        announcing_authority="NHAI",
        status=ProjectStatus.ONGOING.value,
        primary_location="Poonamallee",
        dedup_fingerprint=compute_dedup_fingerprint("Already Researched Project", "NHAI", "Poonamallee", None),
    )
    p_fail = InfrastructureProject(
        project_name="Failed Item Project",
        normalized_name="failed item project",
        category=InfrastructureCategory.WATER_INFRASTRUCTURE.value,
        announcing_authority="CMWSSB",
        status=ProjectStatus.PROPOSED.value,
        primary_location="Porur",
        dedup_fingerprint=compute_dedup_fingerprint("Failed Item Project", "CMWSSB", "Porur", None),
    )
    db.add_all([p_done, p_fail])
    db.flush()

    bulk_job = BulkResearchJob(
        trigger_type=TriggerType.SCHEDULED.value,
        filter_mode=BulkFilterMode.ALL.value,
        status=BulkJobStatus.COMPLETED_WITH_ERRORS.value,
        total_projects=2,
        completed_projects=1,
        failed_projects=1,
    )
    db.add(bulk_job)
    db.flush()
    item_ok = BulkResearchJobItem(
        bulk_job_id=bulk_job.id,
        project_id=p_done.id,
        status=BulkJobItemStatus.COMPLETED.value,
        attempt_count=1,
    )
    item_fail = BulkResearchJobItem(
        bulk_job_id=bulk_job.id,
        project_id=p_fail.id,
        status=BulkJobItemStatus.FAILED.value,
        attempt_count=1,
        last_error="Transient Astra timeout",
    )
    db.add_all([item_ok, item_fail])
    db.commit()

    exec_row, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="p65-retry-res-1",
        queued_for_execution=True,
        settings=cfg,
    )
    exec_row.bulk_job_id = bulk_job.id
    exec_row.status = AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value
    exec_row.error_category = "partial_research_failure"
    exec_row.max_retries = 2
    for st in exec_row.steps:
        if st.step_name in (AutomationStage.DISCOVERY.value, AutomationStage.DATABASE_UPDATE.value):
            st.status = AutomationStepStatus.COMPLETED.value
    db.commit()

    # Auth enforcement on research retry
    assert client.post(f"/api/v1/automation/executions/{exec_row.id}/research/retry").status_code == 401
    assert client.post(
        f"/api/v1/automation/executions/{exec_row.id}/research/retry", headers=viewer_hdrs
    ).status_code == 403

    called_project_ids: list[int] = []

    def mocked_research_project(self, proj, **kwargs):
        called_project_ids.append(proj.id)
        return DeepResearchExecutionOutput(
            extraction=DeepResearchExtractionResult(
                research_queries_executed=["Porur water supply CMWSSB"],
                summary_of_new_findings="Porur water supply tender verified offline.",
            ),
            citations=[],
            strategy=get_category_strategy(proj.category),
            prompt_used="mocked prompt",
            missing_fields_targeted=["estimated_cost"],
            model_used="gpt-6.2-astra",
            input_tokens=400,
            output_tokens=150,
            total_tokens=550,
            estimated_cost_usd=Decimal("0.040000"),
        )

    monkeypatch.setattr(DeepProjectResearchAgent, "research_project", mocked_research_project)

    r_retry = client.post(
        f"/api/v1/automation/executions/{exec_row.id}/research/retry",
        headers=admin_hdrs,
    )
    assert r_retry.status_code == 200
    body = r_retry.json()
    assert body["status"] == AutomationExecutionStatus.COMPLETED.value
    assert body["retry_count"] == 1
    assert body["total_tokens"] == 550
    # Strictly retried ONLY failed project item — never repeated p_done!
    assert called_project_ids == [p_fail.id]

    # Calling research retry again with zero remaining failed tasks -> 409 Conflict
    r_repeat = client.post(
        f"/api/v1/automation/executions/{exec_row.id}/research/retry",
        headers=admin_hdrs,
    )
    assert r_repeat.status_code == 409

    # Enforce retry limit check cleanly
    exec_max, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="p65-retry-limit",
        queued_for_execution=True,
        settings=cfg,
    )
    exec_max.status = AutomationExecutionStatus.FAILED.value
    exec_max.retry_count = 3
    exec_max.max_retries = 3
    db.commit()
    r_cap = client.post(
        f"/api/v1/automation/executions/{exec_max.id}/research/retry",
        headers=admin_hdrs,
    )
    assert r_cap.status_code == 409
