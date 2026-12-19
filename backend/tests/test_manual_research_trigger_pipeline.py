"""Offline tests for the Restored Manual Astra Infrastructure Research Trigger & Cost Guardrails."""

from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.seed import seed_default_locations
from app.db.session import get_db
from app.models.automation import AutomationExecution
from app.models.enums import (
    AutomationExecutionStatus,
    AutomationTriggerSource,
    InfrastructureCategory,
    ProjectStatus,
    VerificationStatus,
)
from app.models.infrastructure import InfrastructureProject, ResearchRun
from app.services.automation.orchestration_service import get_or_init_schedule
from app.services.automation.single_request_engine import (
    CategoryCoverageReportItem,
    LocationCoverageReportItem,
    SingleRequestProjectItem,
    SingleRequestResearchResult,
)
from app.services.intelligence.deduplication import (
    compute_dedup_fingerprint,
    normalize_identifier_text,
)
from app.services.research.openai_client import (
    CitedSource,
    OpenAIResponsesClient,
    StructuredWebResponse,
)


def _isolated_settings(tmp_path, **overrides) -> Settings:
    defaults = dict(
        openai_api_key="sk-offline-manual-trigger-test",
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
        automation_admin_api_key="manual-test-admin-key",
        automation_enabled=False,  # Keep 15-day auto schedule disabled
        smtp_enabled=False,
        reports_storage_dir=str(tmp_path / "manual_trigger_pdfs"),
    )
    defaults.update(overrides)
    return Settings(**defaults)


def _setup_isolated_client(tmp_path, *, settings: Settings):
    from app.main import create_app

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with TestingSession() as db:
        seed_default_locations(db)
        get_or_init_schedule(db, settings=settings)

    app = create_app()

    def override_db():
        with TestingSession() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app), TestingSession


def test_preflight_endpoint_zero_api_calls_and_fail_closed_pricing(tmp_path, monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("OpenAI must never be called during GET /research-preflight!")

    monkeypatch.setattr(OpenAIResponsesClient, "run_structured_web_search", fail_if_called)

    # 1. Zero pricing & missing FX must block cleanly
    blocked_settings = _isolated_settings(
        tmp_path,
        openai_input_cost_per_1m_usd=0.0,
        openai_output_cost_per_1m_usd=0.0,
        openai_web_search_cost_per_call_usd=0.0,
        automation_usd_to_inr_rate=None,
    )
    client_blocked, _ = _setup_isolated_client(tmp_path, settings=blocked_settings)
    r_blocked = client_blocked.get("/api/v1/automation/research-preflight")
    assert r_blocked.status_code == 200
    body_blocked = r_blocked.json()
    assert body_blocked["allowed"] is False
    assert body_blocked["pricing_configured"] is False
    assert body_blocked["model_name"] == "gpt-6.2-astra"
    assert body_blocked["selected_locations_count"] == 12
    assert Decimal(str(body_blocked["execution_budget_cap_inr"])) == Decimal("50.00")

    # 2. Valid pricing + corridor subset must succeed within ₹45 safe ceiling
    ok_settings = _isolated_settings(tmp_path)
    client_ok, _ = _setup_isolated_client(tmp_path, settings=ok_settings)
    r_ok = client_ok.get(
        "/api/v1/automation/research-preflight?locations=OMR&locations=Poonamallee"
    )
    assert r_ok.status_code == 200
    body_ok = r_ok.json()
    assert body_ok["allowed"] is True
    assert body_ok["pricing_configured"] is True
    assert body_ok["model_name"] == "gpt-6.2-astra"
    assert body_ok["selected_locations_count"] == 2
    assert Decimal(str(body_ok["estimated_max_inr"])) <= Decimal("45.00")


def test_manual_trigger_requires_admin_auth_and_blocks_over_budget(tmp_path, monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("OpenAI must never be called when auth fails or budget is blocked!")

    monkeypatch.setattr(OpenAIResponsesClient, "run_structured_web_search", fail_if_called)

    settings = _isolated_settings(
        tmp_path,
        openai_input_cost_per_1m_usd=0.0,
        openai_output_cost_per_1m_usd=0.0,
        automation_usd_to_inr_rate=None,
    )
    client, _ = _setup_isolated_client(tmp_path, settings=settings)

    # Missing key -> 401
    r_unauth = client.post(
        "/api/v1/automation/executions/start",
        json={"dry_run": False, "execute_research": True},
    )
    assert r_unauth.status_code == 401

    # Wrong role -> 403
    r_role = client.post(
        "/api/v1/automation/executions/start",
        headers={"X-Automation-Admin-Key": "manual-test-admin-key", "X-Automation-Role": "viewer"},
        json={"dry_run": False, "execute_research": True},
    )
    assert r_role.status_code == 403

    # Valid admin key but missing pricing -> blocked fail-closed without calling Astra
    r_budget = client.post(
        "/api/v1/automation/executions/start",
        headers={"X-Automation-Admin-Key": "manual-test-admin-key", "X-Automation-Role": "admin"},
        json={
            "dry_run": False,
            "execute_research": True,
            "background": False,
            "generate_reports": False,
            "send_email": False,
        },
    )
    assert r_budget.status_code == 202
    ex = r_budget.json()["execution"]
    assert ex["status"] == AutomationExecutionStatus.BUDGET_EXHAUSTED.value
    assert ex["astra_requests_used"] == 0


def test_manual_trigger_mocked_end_to_end_pipeline_and_dedup(tmp_path, monkeypatch):
    captured_calls: list[dict] = []

    def fake_web_search(
        self,
        *,
        instructions,
        user_prompt,
        response_schema,
        enable_web_search=True,
        max_output_tokens=None,
        max_tool_calls=None,
        search_context_size="high",
        reasoning_effort=None,
        allow_retries=True,
    ):
        captured_calls.append(
            {
                "instructions": instructions,
                "user_prompt": user_prompt,
                "enable_web_search": enable_web_search,
                "max_output_tokens": max_output_tokens,
                "max_tool_calls": max_tool_calls,
                "allow_retries": allow_retries,
            }
        )
        parsed = SingleRequestResearchResult(
            projects=[
                SingleRequestProjectItem(
                    project_name="OMR Phase-II Tidel Park Flyover Integration",
                    category=InfrastructureCategory.ROAD_FLYOVER.value,
                    announcing_authority="Tamil Nadu Highways Department",
                    official_source_url="https://tnhighways.tn.gov.in/omr-tidel-flyover-update",
                    supporting_source_urls=["https://www.tn.gov.in/press-release/omr-flyover"],
                    source_title="TN Highways OMR Tidel Integration Update",
                    source_publication_date="2026-12-10",
                    project_status=ProjectStatus.ONGOING.value,
                    estimated_project_cost="₹210 crore",
                    exact_location="Taramani – OMR Junction, Chennai",
                    description="Elevated flyover ramp linking OMR IT corridor.",
                    latest_development="Pier foundation 40% complete per TN Highways.",
                    direct_impact_locations=["OMR"],
                    nearby_corridor_associations=["Porur"],
                    potential_real_estate_impact="Improves OMR peak-hour IT corridor connectivity.",
                    confidence_score=0.92,
                ),
                SingleRequestProjectItem(
                    project_name="Existing Poonamallee Elevated Corridor",
                    category=InfrastructureCategory.HIGHWAY.value,
                    project_status=ProjectStatus.ONGOING.value,
                    is_duplicate_finding=True,
                ),
            ],
            location_coverage=[
                LocationCoverageReportItem(
                    location_name="OMR",
                    coverage_status="researched",
                    projects_found=1,
                ),
                LocationCoverageReportItem(
                    location_name="Poonamallee",
                    coverage_status="no_new_updates",
                    projects_found=0,
                ),
            ],
            category_coverage=[
                CategoryCoverageReportItem(
                    category=InfrastructureCategory.ROAD_FLYOVER.value,
                    coverage_status="researched",
                    projects_found=1,
                )
            ],
            coverage_completeness="partial",
        )
        return StructuredWebResponse(
            parsed=parsed,
            citations=[
                CitedSource(
                    url="https://tnhighways.tn.gov.in/omr-tidel-flyover-update",
                    title="TN Highways Update",
                )
            ],
            response_id="resp_mock_manual_1",
            model="gpt-6.2-astra",
            response_status="completed",
            input_tokens=4200,
            output_tokens=1100,
            reasoning_tokens=200,
            total_tokens=5300,
            web_search_calls=2,
        )

    monkeypatch.setattr(OpenAIResponsesClient, "run_structured_web_search", fake_web_search)

    settings = _isolated_settings(tmp_path)
    client, TestingSession = _setup_isolated_client(tmp_path, settings=settings)

    # Seed one existing project to confirm persistence & preservation
    with TestingSession() as db:
        db.add(
            InfrastructureProject(
                project_name="Existing Baseline Project",
                normalized_name=normalize_identifier_text("Existing Baseline Project"),
                category=InfrastructureCategory.METRO_RAIL.value,
                status=ProjectStatus.ONGOING.value,
                verification_status=VerificationStatus.VERIFIED.value,
                primary_location="Poonamallee",
                dedup_fingerprint=compute_dedup_fingerprint(
                    "Existing Baseline Project", None, "Poonamallee", None
                ),
            )
        )
        db.commit()

    idem_key = "manual-ui-offline-e2e-001"
    resp = client.post(
        "/api/v1/automation/executions/start",
        headers={"X-Automation-Admin-Key": "manual-test-admin-key", "X-Automation-Role": "admin"},
        json={
            "dry_run": False,
            "execute_research": True,
            "locations": ["OMR", "Poonamallee"],
            "idempotency_key": idem_key,
            "background": False,
            "generate_reports": False,
            "send_email": False,
        },
    )
    assert resp.status_code == 202
    payload = resp.json()
    ex = payload["execution"]
    assert payload["duplicate_prevented"] is False
    assert ex["status"] == AutomationExecutionStatus.COMPLETED.value
    assert ex["astra_requests_used"] == 1
    assert ex["projects_created"] == 1
    assert ex["duplicates_skipped"] == 1
    assert len(captured_calls) == 1
    assert captured_calls[0]["allow_retries"] is False
    assert captured_calls[0]["enable_web_search"] is True
    assert "OMR, Poonamallee" in captured_calls[0]["user_prompt"]

    # Repeating with same idempotency_key prevents duplicate execution and makes 0 new Astra calls
    resp_dup = client.post(
        "/api/v1/automation/executions/start",
        headers={"X-Automation-Admin-Key": "manual-test-admin-key", "X-Automation-Role": "admin"},
        json={
            "dry_run": False,
            "execute_research": True,
            "idempotency_key": idem_key,
            "background": False,
            "generate_reports": False,
            "send_email": False,
        },
    )
    assert resp_dup.status_code == 202
    assert resp_dup.json()["duplicate_prevented"] is True
    assert len(captured_calls) == 1

    # Verify concurrent run overlap guard (409 Conflict if another run is active)
    with TestingSession() as db:
        db.add(
            AutomationExecution(
                execution_uid="exec-in-flight-test",
                workflow_key="infrastructure_15day_cycle",
                trigger_source=AutomationTriggerSource.ADMIN_MANUAL.value,
                status=AutomationExecutionStatus.RUNNING.value,
            )
        )
        db.commit()

    resp_conflict = client.post(
        "/api/v1/automation/executions/start",
        headers={"X-Automation-Admin-Key": "manual-test-admin-key", "X-Automation-Role": "admin"},
        json={"dry_run": False, "execute_research": True, "background": False},
    )
    assert resp_conflict.status_code == 409

    # Verify dashboard endpoints reflect refreshed project + research history while auto schedule stays disabled
    summary = client.get("/api/v1/projects/summary").json()
    assert summary["total_projects"] == 2
    runs = client.get("/api/v1/research/runs").json()
    assert len(runs) == 1
    assert runs[0]["projects_created"] == 1
    status_res = client.get("/api/v1/automation/status").json()
    assert status_res["schedule"]["is_enabled"] is False
