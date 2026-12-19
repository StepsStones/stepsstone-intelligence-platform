"""Phase 8 Offline Verification Suite: Strict ₹50 Budget Enforcement, 15-Day Date Window & Security Hardening."""

import json
import smtplib
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.seed import seed_default_locations
from app.db.session import get_db
from app.main import create_app
from app.models.automation import (
    ApiBudgetUsageLog,
    AutomationConsolidatedReport,
    AutomationEmailDelivery,
    AutomationExecution,
)
from app.models.enums import (
    AutomationExecutionStatus,
    AutomationTriggerSource,
    BudgetRequestStatus,
    BulkFilterMode,
    BulkJobItemStatus,
    BulkJobStatus,
    InfrastructureCategory,
    ProjectStatus,
    TriggerType,
    VerificationStatus,
)
from app.models.infrastructure import InfrastructureProject
from app.models.research_engine import BulkResearchJob, BulkResearchJobItem
from app.services.automation.budget_service import (
    HARD_BUDGET_INR,
    SAFE_CEILING_INR,
    SAFETY_RESERVE_INR,
    check_single_request_budget,
    evaluate_inr_budget_ceiling,
    plan_single_request_budget,
    validate_single_request_pricing_and_fx,
)
from app.services.automation.orchestration_service import (
    get_or_init_schedule,
    trigger_automation_execution,
)
from app.services.automation.report_orchestrator import AutomationReportOrchestrator
from app.services.automation.research_runner import AutomationResearchRunner
from app.services.automation.single_request_engine import (
    CategoryCoverageReportItem,
    LocationCoverageReportItem,
    SingleRequestProjectItem,
    SingleRequestResearchEngine,
    SingleRequestResearchResult,
    resolve_research_date_window,
)
from app.services.intelligence.deduplication import compute_dedup_fingerprint
from app.services.research.bulk_queue_service import BulkResearchQueueService
from app.services.research.openai_client import (
    CitedSource,
    OpenAIResearchError,
    StructuredWebResponse,
)
from tests.test_phase6_6a_offline_e2e import _decode_pdf_text


def _make_settings(tmp_path, **overrides) -> Settings:
    defaults = dict(
        openai_api_key="sk-offline-p8-secret-token",
        openai_model="gpt-6.2-astra",
        openai_input_cost_per_1m_usd=2.5,
        openai_output_cost_per_1m_usd=10.0,
        openai_reasoning_cost_per_1m_usd=10.0,
        openai_web_search_cost_per_call_usd=0.01,
        automation_usd_to_inr_rate=85.0,
        single_request_research_enabled=True,
        single_request_execution_budget_inr=50.0,
        single_request_auto_monthly_budget_inr=100.0,
        single_request_safety_reserve_pct=0.10,
        single_request_estimated_prompt_tokens=4500,
        single_request_max_output_tokens=4500,
        single_request_min_output_tokens=1500,
        single_request_max_tool_calls=4,
        single_request_search_tokens_per_call=4000,
        single_request_additional_charge_inr=0.0,
        n8n_webhook_secret="p8-n8n-secret",
        automation_admin_api_key="p8-admin-secret",
        automation_enabled=True,
        reports_storage_dir=str(tmp_path / "p8_pdfs"),
        smtp_enabled=False,
    )
    defaults.update(overrides)
    return Settings(**defaults)


@pytest.fixture()
def p8_env(tmp_path, monkeypatch):
    def _forbid(*args, **kwargs):
        raise AssertionError("Outbound OpenAI/SMTP network calls are strictly forbidden in Phase 8!")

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

    db.add(
        InfrastructureProject(
            project_name="Poonamallee-Porur Metro Corridor Phase II",
            normalized_name="poonamallee porur metro corridor phase ii",
            category=InfrastructureCategory.METRO_RAIL.value,
            announcing_authority="CMRL",
            status=ProjectStatus.ONGOING.value,
            estimated_cost="₹4,900 crore",
            primary_location="Poonamallee",
            district="Tiruvallur",
            verification_status=VerificationStatus.VERIFIED.value,
            dedup_fingerprint=compute_dedup_fingerprint(
                "Poonamallee-Porur Metro Corridor Phase II",
                "CMRL",
                "Poonamallee",
                None,
            ),
        )
    )
    db.commit()

    cfg = _make_settings(tmp_path)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: cfg
    monkeypatch.setattr("app.api.routes.automation.SessionLocal", TestingSession)
    monkeypatch.setattr("app.services.automation.research_runner.SessionLocal", TestingSession)
    client = TestClient(app)

    yield client, db, cfg, TestingSession, app, tmp_path, monkeypatch
    app.dependency_overrides.clear()
    db.close()
    engine.dispose()


def test_01_blocks_when_input_or_output_pricing_zero_or_missing(p8_env):
    _, db, _, _, _, tmp_path, _ = p8_env
    cfg = _make_settings(tmp_path, openai_input_cost_per_1m_usd=0.0, openai_output_cost_per_1m_usd=0.0)
    plan = plan_single_request_budget(
        db,
        schedule=None,
        trigger_category="manual",
        instructions="inst",
        user_prompt="prompt",
        settings=cfg,
    )
    assert plan["allowed"] is False
    assert plan["preflight_result"] == "blocked"
    assert plan["pricing_configuration_status"] == "missing_or_zero"
    assert "OPENAI_INPUT_COST_PER_1M_USD" in plan["reason"]


def test_02_blocks_when_web_search_pricing_zero_or_missing(p8_env):
    _, db, _, _, _, tmp_path, _ = p8_env
    cfg = _make_settings(tmp_path, openai_web_search_cost_per_call_usd=0.0)
    ok, reason, meta = check_single_request_budget(db, schedule=None, trigger_category="automatic", settings=cfg)
    assert ok is False
    assert meta["pricing_validation"]["pricing_configuration_status"] == "missing_or_zero"
    assert "zero pricing is never treated as free" in reason
    assert "OPENAI_WEB_SEARCH_COST_PER_CALL_USD" in reason


def test_03_blocks_when_usd_to_inr_rate_missing_zero_or_non_finite(p8_env):
    _, db, _, _, _, tmp_path, _ = p8_env
    base = _make_settings(tmp_path)
    for bad_fx in (None, 0.0, -85.0, float("nan"), float("inf")):
        data = base.model_dump()
        data["automation_usd_to_inr_rate"] = bad_fx
        cfg = Settings.model_construct(**data)
        val = validate_single_request_pricing_and_fx(None, cfg)
        assert val["valid"] is False
        assert val["currency_conversion_status"] == "missing_or_invalid"
        plan = plan_single_request_budget(
            db,
            schedule=None,
            trigger_category="manual",
            instructions="inst",
            user_prompt="prompt",
            settings=cfg,
        )
        assert plan["allowed"] is False
        assert plan["preflight_result"] == "blocked"


def test_04_blocks_when_pricing_negative_or_non_finite(p8_env):
    _, db, _, _, _, tmp_path, _ = p8_env
    base = _make_settings(tmp_path)
    for field_name, bad_val in (
        ("openai_input_cost_per_1m_usd", -2.5),
        ("openai_output_cost_per_1m_usd", float("nan")),
        ("openai_web_search_cost_per_call_usd", float("inf")),
        ("single_request_additional_charge_inr", -1.0),
    ):
        if bad_val < 0:
            with pytest.raises(ValidationError):
                _make_settings(tmp_path, **{field_name: bad_val})
        data = base.model_dump()
        data[field_name] = bad_val
        cfg = Settings.model_construct(**data)
        val = validate_single_request_pricing_and_fx(None, cfg)
        assert val["valid"] is False
        plan = plan_single_request_budget(
            db,
            schedule=None,
            trigger_category="manual",
            instructions="inst",
            user_prompt="prompt",
            settings=cfg,
        )
        assert plan["allowed"] is False
        assert plan["preflight_result"] == "blocked"


def test_05_blocks_when_reasoning_pricing_explicit_zero_or_invalid(p8_env):
    _, _, _, _, _, tmp_path, _ = p8_env
    cfg_zero_reason = _make_settings(tmp_path, openai_reasoning_cost_per_1m_usd=0.0)
    val_zero = validate_single_request_pricing_and_fx(None, cfg_zero_reason)
    assert val_zero["valid"] is False
    assert val_zero["pricing_configuration_status"] == "missing_or_zero"

    with pytest.raises(ValidationError):
        _make_settings(tmp_path, openai_reasoning_cost_per_1m_usd=float("nan"))
    data = _make_settings(tmp_path).model_dump()
    data["openai_reasoning_cost_per_1m_usd"] = float("nan")
    cfg_nan_reason = Settings.model_construct(**data)
    val_nan = validate_single_request_pricing_and_fx(None, cfg_nan_reason)
    assert val_nan["valid"] is False
    assert val_nan["pricing_configuration_status"] == "invalid"


def test_06_conservative_preflight_44_99_and_45_00_allowed(p8_env):
    _, _, cfg, _, _, _, _ = p8_env
    assert HARD_BUDGET_INR == Decimal("50.00")
    assert SAFE_CEILING_INR == Decimal("45.00")
    assert SAFETY_RESERVE_INR == Decimal("5.00")

    for amount in (Decimal("44.99"), Decimal("45.00")):
        ok, reason, meta = evaluate_inr_budget_ceiling(amount, settings=cfg)
        assert ok is True
        assert reason is None
        assert meta["safe_ceiling_inr"] == Decimal("45.00")


def test_07_conservative_preflight_45_01_50_00_and_above_50_blocked(p8_env):
    _, _, cfg, _, _, _, _ = p8_env
    for amount in (Decimal("45.01"), Decimal("50.00"), Decimal("55.00")):
        ok, reason, meta = evaluate_inr_budget_ceiling(amount, settings=cfg)
        assert ok is False
        assert reason is not None
        assert meta["safe_ceiling_inr"] == Decimal("45.00")


def test_08_budget_includes_input_output_reasoning_web_search_and_additional_charges(p8_env):
    _, db, _, _, _, tmp_path, _ = p8_env
    # Explicit additional INR charge plus positive input/output/reasoning/web_search rates
    cfg_ok = _make_settings(tmp_path, single_request_additional_charge_inr=5.0)
    plan_ok = plan_single_request_budget(
        db,
        schedule=None,
        trigger_category="manual",
        instructions="inst",
        user_prompt="prompt",
        settings=cfg_ok,
    )
    assert plan_ok["allowed"] is True
    assert Decimal(plan_ok["cost_breakdown"]["additional_charge_inr"]) == Decimal("5.00")
    assert Decimal(plan_ok["cost_breakdown"]["web_search_fee_max_inr"]) > Decimal("0.00")
    assert Decimal(plan_ok["cost_breakdown"]["output_and_reasoning_max_cost_inr"]) > Decimal("0.00")
    assert plan_ok["estimated_max_inr"] <= Decimal("45.00")

    # Excessive additional charge pushing floor above ₹45.00 blocks preflight
    cfg_high = _make_settings(tmp_path, single_request_additional_charge_inr=44.50)
    plan_high = plan_single_request_budget(
        db,
        schedule=None,
        trigger_category="manual",
        instructions="inst",
        user_prompt="prompt",
        settings=cfg_high,
    )
    assert plan_high["allowed"] is False
    assert plan_high["preflight_result"] == "blocked"


def test_09_preflight_stepdown_adjusts_scope_within_45_inr_safe_ceiling(p8_env):
    _, db, _, _, _, tmp_path, _ = p8_env
    # High Astra pricing forces tool-call and output-token step-down to keep estimate <= ₹45.00
    cfg = _make_settings(
        tmp_path,
        openai_input_cost_per_1m_usd=8.0,
        openai_output_cost_per_1m_usd=40.0,
        openai_reasoning_cost_per_1m_usd=40.0,
        openai_web_search_cost_per_call_usd=0.01,
        automation_usd_to_inr_rate=86.0,
        single_request_max_output_tokens=10000,
        single_request_min_output_tokens=1000,
        single_request_max_tool_calls=8,
    )
    plan = plan_single_request_budget(
        db,
        schedule=None,
        trigger_category="manual",
        instructions="inst",
        user_prompt="prompt",
        settings=cfg,
    )
    assert plan["allowed"] is True
    assert plan["scope_adjusted"] is True
    assert plan["estimated_max_inr"] <= Decimal("45.00")
    assert plan["web_search_call_limit"] < 8 or plan["output_token_limit"] < 10000


def test_10_exactly_one_astra_request_per_trigger_covering_all_12_locations_and_13_categories(p8_env):
    _, db, cfg, _, _, _, monkeypatch = p8_env
    schedule = get_or_init_schedule(db, settings=cfg)
    calls: list[dict] = []

    def _mock_search(self, **kwargs):
        calls.append(kwargs)
        for loc in (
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
            assert loc in kwargs["user_prompt"]
        assert "Metro Rail" in kwargs["user_prompt"]
        assert "Water Supply & Infrastructure" in kwargs["user_prompt"]

        return StructuredWebResponse(
            parsed=SingleRequestResearchResult(
                projects=[
                    SingleRequestProjectItem(
                        project_name="Oragadam Multi-Modal Freight Spur",
                        category="Railway & Suburban Rail",
                        announcing_authority="Southern Railway",
                        official_source_url="https://sr.indianrailways.gov.in/oragadam-spur",
                        source_title="Southern Railway Press Release",
                        source_publication_date="2026-12-01",
                        project_status="ongoing",
                        exact_location="Oragadam",
                        direct_impact_locations=["Oragadam", "Sriperumbudur"],
                    )
                ],
                location_coverage=[LocationCoverageReportItem(location_name="Oragadam", coverage_status="researched", projects_found=1)],
                category_coverage=[CategoryCoverageReportItem(category="Railway & Suburban Rail", coverage_status="researched", projects_found=1)],
                coverage_completeness="partial",
            ),
            citations=[CitedSource(url="https://sr.indianrailways.gov.in/oragadam-spur")],
            model="gpt-6.2-astra",
            input_tokens=4200,
            output_tokens=1600,
            reasoning_tokens=300,
            total_tokens=6100,
            web_search_calls=3,
        )

    monkeypatch.setattr("app.services.automation.single_request_engine.OpenAIResponsesClient.run_structured_web_search", _mock_search)
    exec_row, _, _, _ = trigger_automation_execution(
        db, trigger_source=AutomationTriggerSource.ADMIN_MANUAL, settings=cfg
    )
    finished = SingleRequestResearchEngine(settings=cfg).execute_single_request_cycle(
        db, execution=exec_row, schedule=schedule
    )
    assert len(calls) == 1
    assert calls[0]["allow_retries"] is False
    assert finished.astra_requests_used == 1
    assert finished.retry_count == 0
    assert finished.max_retries == 0
    assert finished.status == AutomationExecutionStatus.COMPLETED.value


def test_11_zero_retries_and_no_fallback_on_incomplete_or_failed_response(p8_env):
    client, db, cfg, _, _, _, monkeypatch = p8_env
    schedule = get_or_init_schedule(db, settings=cfg)
    calls = {"n": 0}
    fallback_calls = {"n": 0}

    def _fail_once(self, **kwargs):
        calls["n"] += 1
        assert kwargs.get("allow_retries") is False
        raise OpenAIResearchError(
            "Output truncated at token ceiling.",
            error_category="incomplete_response",
            status_code=502,
            input_tokens=4000,
            output_tokens=4500,
            reasoning_tokens=200,
            total_tokens=8700,
            web_search_calls=2,
            raw_text=json.dumps({"projects": []}),
        )

    def _forbid_fallback(*args, **kwargs):
        fallback_calls["n"] += 1
        raise AssertionError("Legacy multi-request fallback must never run!")

    monkeypatch.setattr("app.services.automation.single_request_engine.OpenAIResponsesClient.run_structured_web_search", _fail_once)
    monkeypatch.setattr(AutomationResearchRunner, "execute_plan_for_execution", _forbid_fallback)

    exec_row, _, _, _ = trigger_automation_execution(
        db, trigger_source=AutomationTriggerSource.N8N_SCHEDULER, settings=cfg
    )
    finished = AutomationResearchRunner(settings=cfg).execute_single_request_cycle(
        db, execution=exec_row, schedule=schedule
    )
    assert calls["n"] == 1
    assert fallback_calls["n"] == 0
    assert finished.astra_requests_used == 1
    assert finished.retry_count == 0
    assert finished.max_retries == 0

    retry_res = client.post(
        f"/api/v1/automation/executions/{finished.id}/research/retry",
        headers={"X-Automation-Admin-Key": cfg.automation_admin_api_key},
    )
    assert retry_res.status_code == 409


def test_12_second_request_guard_inside_single_request_engine(p8_env):
    _, db, cfg, _, _, _, monkeypatch = p8_env
    schedule = get_or_init_schedule(db, settings=cfg)
    exec_row, _, _, _ = trigger_automation_execution(
        db, trigger_source=AutomationTriggerSource.ADMIN_MANUAL, settings=cfg
    )
    exec_row.astra_requests_used = 1
    db.commit()

    def _forbid_call(self, **kwargs):
        raise AssertionError("Guard must block 2nd Astra call before OpenAIResponsesClient runs!")

    monkeypatch.setattr("app.services.automation.single_request_engine.OpenAIResponsesClient.run_structured_web_search", _forbid_call)
    out = SingleRequestResearchEngine(settings=cfg).execute_single_request_cycle(
        db, execution=exec_row, schedule=schedule
    )
    assert out.status == AutomationExecutionStatus.FAILED.value
    assert out.error_category == "single_request_limit_reached"
    assert "2nd Responses API request" in (out.error_message or "")


def test_13_project_deep_research_endpoint_requires_automation_admin_key(p8_env):
    client, _, cfg, _, _, _, monkeypatch = p8_env
    monkeypatch.setattr(
        "app.services.research.deep_research_orchestrator.OpenAIResponsesClient",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("Auth must reject before OpenAI client")),
    )
    assert client.post("/api/v1/projects/1/deep-research", json={}).status_code == 401
    assert (
        client.post(
            "/api/v1/projects/1/deep-research",
            json={},
            headers={"X-Automation-Admin-Key": "wrong-key"},
        ).status_code
        == 401
    )
    assert cfg.automation_admin_api_key == "p8-admin-secret"


def test_14_startup_recovery_and_bulk_queue_do_not_resume_under_single_request_mode(p8_env):
    _, db, cfg, TestingSession, _, _, monkeypatch = p8_env
    job = BulkResearchJob(
        trigger_type=TriggerType.MANUAL.value,
        filter_mode=BulkFilterMode.ALL.value,
        status=BulkJobStatus.RUNNING.value,
        total_projects=1,
        started_at=datetime.now(timezone.utc) - timedelta(hours=1),
    )
    db.add(job)
    db.flush()
    db.add(
        BulkResearchJobItem(
            bulk_job_id=job.id,
            project_id=1,
            status=BulkJobItemStatus.RUNNING.value,
            started_at=datetime.now(timezone.utc) - timedelta(hours=1),
        )
    )
    db.commit()

    spawned: list[int] = []
    svc = BulkResearchQueueService(session_factory=TestingSession, settings=cfg)
    monkeypatch.setattr(svc, "spawn_worker_thread", lambda jid: spawned.append(jid))
    res = svc.recover_interrupted_jobs(auto_resume=True)
    assert res["recovered_jobs"] == 1
    assert spawned == []


def test_15_legacy_research_and_bulk_routes_blocked_under_single_request_mode(p8_env):
    client, _, cfg, _, _, _, _ = p8_env
    assert client.post("/api/v1/research/run", json={"trigger_type": "manual"}).status_code == 409
    assert client.post("/api/v1/research/bulk", json={}).status_code == 409
    assert client.post("/api/v1/research/bulk/1/resume").status_code == 409
    assert (
        client.post(
            "/api/v1/research/n8n/bulk",
            json={},
            headers={"X-N8N-Webhook-Secret": cfg.n8n_webhook_secret},
        ).status_code
        == 409
    )


def test_16_automation_trigger_blocks_legacy_multi_request_mode_no_fallback(p8_env):
    _, db, _, _, app, tmp_path, monkeypatch = p8_env
    cfg_disabled = _make_settings(tmp_path, single_request_research_enabled=False)
    app.dependency_overrides[get_settings] = lambda: cfg_disabled
    monkeypatch.setattr(
        AutomationResearchRunner,
        "execute_plan_for_execution",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("Batch fallback must be blocked!")),
    )
    client = TestClient(app)

    admin_res = client.post(
        "/api/v1/automation/executions/start",
        json={"execute_research": True, "dry_run": False, "background": False},
        headers={"X-Automation-Admin-Key": cfg_disabled.automation_admin_api_key},
    )
    assert admin_res.status_code == 409

    n8n_res = client.post(
        "/api/v1/automation/n8n/schedule-trigger",
        json={"execute_research": True, "dry_run": False, "background": False},
        headers={"X-N8N-Webhook-Secret": cfg_disabled.n8n_webhook_secret},
    )
    assert n8n_res.status_code == 409


def test_17_research_date_window_uses_previous_successful_execution_timestamp(p8_env):
    _, db, cfg, _, _, _, _ = p8_env
    schedule = get_or_init_schedule(db, settings=cfg)
    completed_ts = datetime(2026, 11, 20, 8, 30, 0, tzinfo=timezone.utc)
    db.add(
        AutomationExecution(
            execution_uid="exec-prev-ok",
            workflow_key=schedule.workflow_key,
            trigger_source=AutomationTriggerSource.N8N_SCHEDULER.value,
            trigger_category="automatic",
            budget_scope="automatic_monthly",
            status=AutomationExecutionStatus.COMPLETED.value,
            completed_at=completed_ts,
        )
    )
    db.add(
        AutomationExecution(
            execution_uid="exec-later-failed",
            workflow_key=schedule.workflow_key,
            trigger_source=AutomationTriggerSource.N8N_SCHEDULER.value,
            trigger_category="automatic",
            budget_scope="automatic_monthly",
            status=AutomationExecutionStatus.FAILED.value,
            completed_at=datetime(2026, 12, 1, 8, 30, 0, tzinfo=timezone.utc),
        )
    )
    db.commit()

    window = resolve_research_date_window(
        db,
        schedule=schedule,
        settings=cfg,
        now=datetime(2026, 12, 5, 10, 0, 0, tzinfo=timezone.utc),
    )
    assert window["source"] == "previous_successful_execution"
    assert window["window_start"] == "2026-11-20"
    assert window["window_end"] == "2026-12-05"


def test_18_research_date_window_uses_configured_initial_date_and_15day_fallback(p8_env):
    _, db, cfg, _, _, tmp_path, _ = p8_env
    schedule = get_or_init_schedule(db, settings=cfg)
    fixed_now = datetime(2026, 12, 12, 9, 0, 0, tzinfo=timezone.utc)

    cfg_init = _make_settings(tmp_path, single_request_initial_since_date="2026-11-27")
    win_init = resolve_research_date_window(db, schedule=schedule, settings=cfg_init, now=fixed_now)
    assert win_init["source"] == "configured_initial_date"
    assert win_init["window_start"] == "2026-11-27"
    assert win_init["window_end"] == "2026-12-12"

    win_fb = resolve_research_date_window(db, schedule=schedule, settings=cfg, now=fixed_now)
    assert win_fb["source"] == "interval_fallback_15d"
    assert win_fb["window_start"] == "2026-11-27"
    assert win_fb["window_end"] == "2026-12-12"


def test_19_comprehensive_budget_audit_logging_and_zero_secrets_exposure(p8_env):
    _, db, _, _, _, tmp_path, monkeypatch = p8_env
    # Case A: Preflight blocked when pricing missing
    bad_cfg = _make_settings(tmp_path, openai_input_cost_per_1m_usd=0.0, openai_web_search_cost_per_call_usd=0.0)
    sched_bad = get_or_init_schedule(db, settings=bad_cfg)
    exec_blocked, _, _, _ = trigger_automation_execution(
        db, trigger_source=AutomationTriggerSource.ADMIN_MANUAL, settings=bad_cfg
    )
    blocked = SingleRequestResearchEngine(settings=bad_cfg).execute_single_request_cycle(
        db, execution=exec_blocked, schedule=sched_bad
    )
    tel_bad = blocked.execution_summary["single_request_telemetry"]
    assert tel_bad["trigger_id"] == blocked.execution_uid
    assert tel_bad["execution_mode"] == "single_request"
    assert Decimal(tel_bad["hard_budget_inr"]) == Decimal("50.00")
    assert Decimal(tel_bad["safe_ceiling_inr"]) == Decimal("45.00")
    assert tel_bad["pricing_configuration_status"] == "missing_or_zero"
    assert tel_bad["preflight_result"] == "blocked"
    assert tel_bad["astra_requests_used"] == 0
    assert tel_bad["retry_count"] == 0
    assert "sk-offline-p8-secret-token" not in json.dumps(tel_bad)

    # Case B: Succeeded run persists full audit fields in telemetry & ApiBudgetUsageLog
    good_cfg = _make_settings(tmp_path)
    monkeypatch.setattr(
        "app.services.automation.single_request_engine.OpenAIResponsesClient.run_structured_web_search",
        lambda self, **kw: StructuredWebResponse(
            parsed=SingleRequestResearchResult(coverage_completeness="partial"),
            citations=[],
            model="gpt-6.2-astra",
            input_tokens=3000,
            output_tokens=900,
            reasoning_tokens=100,
            total_tokens=4000,
            web_search_calls=2,
            reported_cost_usd=Decimal("0.04"),
        ),
    )
    exec_ok, _, _, _ = trigger_automation_execution(
        db, trigger_source=AutomationTriggerSource.ADMIN_MANUAL, settings=good_cfg
    )
    ok_row = SingleRequestResearchEngine(settings=good_cfg).execute_single_request_cycle(
        db, execution=exec_ok, schedule=sched_bad
    )
    tel_ok = ok_row.execution_summary["single_request_telemetry"]
    for key in (
        "trigger_id",
        "execution_mode",
        "hard_budget_inr",
        "safe_ceiling_inr",
        "estimated_max_cost_inr",
        "pricing_configuration_status",
        "currency_conversion_status",
        "preflight_result",
        "astra_requests_used",
        "retry_count",
        "hosted_web_search_max",
        "actual_reported_cost_inr",
        "final_execution_status",
        "failure_or_block_reason",
    ):
        assert key in tel_ok
    log = db.scalar(select(ApiBudgetUsageLog).where(ApiBudgetUsageLog.execution_id == ok_row.id))
    assert log is not None
    assert log.request_status == BudgetRequestStatus.SUCCEEDED.value
    assert "hard_cap_inr=50.00" in (log.notes or "")
    assert "safe_ceiling_inr=45.00" in (log.notes or "")
    assert "sk-offline-p8-secret-token" not in (log.notes or "")


def test_20_full_offline_pipeline_single_request_to_pdf_and_mocked_email(p8_env):
    _, db, _, _, _, tmp_path, monkeypatch = p8_env
    sent_messages: list[str] = []

    class DummyTransport:
        def send_message(self, msg, *, from_addr, to_addrs, settings):
            sent_messages.append(msg["Subject"])
            return {"status": "mocked_sent", "to": list(to_addrs)}

    monkeypatch.setattr(
        "app.services.automation.single_request_engine.OpenAIResponsesClient.run_structured_web_search",
        lambda self, **kw: StructuredWebResponse(
            parsed=SingleRequestResearchResult(
                projects=[
                    SingleRequestProjectItem(
                        project_name="Tambaram-Guduvanchery Elevated Grade Separator",
                        category="Road Expansion & Flyover",
                        announcing_authority="TN Highways Department",
                        official_source_url="https://tnhighways.tn.gov.in/tambaram-separator",
                        source_title="TN Highways Notification",
                        source_publication_date="2026-12-03",
                        project_status="ongoing",
                        exact_location="Tambaram",
                        direct_impact_locations=["Tambaram", "Guduvanchery"],
                    )
                ],
                coverage_completeness="partial",
            ),
            citations=[CitedSource(url="https://tnhighways.tn.gov.in/tambaram-separator")],
            model="gpt-6.2-astra",
            input_tokens=4100,
            output_tokens=1400,
            reasoning_tokens=200,
            total_tokens=5700,
            web_search_calls=2,
            reported_cost_usd=Decimal("0.045"),
        ),
    )

    cfg = _make_settings(
        tmp_path,
        smtp_enabled=True,
        smtp_host="smtp.mock.local",
        smtp_port=587,
        smtp_username="sender@mock.local",
        smtp_password="smtp-mock-secret-never-leak",
        smtp_from_email="sender@mock.local",
        automation_to_emails="management@mock.local",
    )
    schedule = get_or_init_schedule(db, settings=cfg)
    exec_row, _, _, _ = trigger_automation_execution(
        db, trigger_source=AutomationTriggerSource.N8N_SCHEDULER, settings=cfg
    )
    finished = AutomationResearchRunner(settings=cfg).execute_single_request_cycle(
        db, execution=exec_row, schedule=schedule
    )
    finished = AutomationReportOrchestrator(settings=cfg).generate_reports_for_execution(
        db,
        execution_id=finished.id,
        use_ai=False,
        auto_send_email=True,
        email_transport=DummyTransport(),
    )

    report = db.scalar(
        select(AutomationConsolidatedReport).where(
            AutomationConsolidatedReport.execution_id == finished.id,
        )
    )
    assert report is not None
    assert "research_date_window" in report.report_payload["budget_and_api_usage"]
    pdf_text = _decode_pdf_text(Path(report.pdf_file_path).read_bytes())
    assert "StepsStone" in pdf_text
    assert len(sent_messages) == 1

    email_row = db.scalar(
        select(AutomationEmailDelivery).where(AutomationEmailDelivery.execution_id == finished.id)
    )
    assert email_row is not None
    assert "smtp-mock-secret-never-leak" not in (email_row.error_message or "")
