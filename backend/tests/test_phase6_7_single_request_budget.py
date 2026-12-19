"""Phase 6.7 Offline Acceptance Tests: Single Astra Request + ₹50 Hard Budget Enforcement."""

import json
import smtplib
from decimal import Decimal
from types import SimpleNamespace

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
    AutomationExecutionStatus,
    AutomationTriggerSource,
    InfrastructureCategory,
    ProjectStatus,
    VerificationStatus,
)
from app.models.infrastructure import (
    AIAnalysis,
    InfrastructureProject,
    InfrastructureSource,
    ProjectStatusHistory,
)
from app.models.research_engine import ProjectEvidenceClaim, ProjectTender
from app.services.automation.orchestration_service import (
    get_or_init_schedule,
    trigger_automation_execution,
)
from app.services.automation.single_request_engine import (
    CategoryCoverageReportItem,
    LocationCoverageReportItem,
    SingleRequestProjectItem,
    SingleRequestResearchResult,
    recover_partial_projects_from_text,
)
from app.services.intelligence.deduplication import compute_dedup_fingerprint
from app.services.research.openai_client import (
    CitedSource,
    OpenAIResearchError,
    OpenAIResponsesClient,
    StructuredWebResponse,
)
from tests.test_phase6_6a_offline_e2e import _decode_pdf_text


@pytest.fixture()
def phase67_env(tmp_path, monkeypatch):
    def _forbid(*args, **kwargs):
        raise AssertionError("Real external OpenAI/SMTP call forbidden in Phase 6.7 offline test!")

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

    # Configured realistic rates ensuring worst-case single request fits comfortably <= ₹50
    cfg = Settings(
        openai_api_key="sk-offline-p67-mock",
        openai_model="gpt-6.2-astra",
        openai_input_cost_per_1m_usd=2.5,
        openai_output_cost_per_1m_usd=10.0,
        openai_reasoning_cost_per_1m_usd=10.0,
        openai_web_search_cost_per_call_usd=0.01,
        automation_usd_to_inr_rate=85.0,
        single_request_research_enabled=True,
        single_request_execution_budget_inr=50.0,
        single_request_auto_monthly_budget_inr=100.0,
        single_request_estimated_prompt_tokens=4500,
        single_request_max_output_tokens=6000,
        single_request_max_tool_calls=6,
        n8n_webhook_secret="p67-n8n-secret",
        automation_admin_api_key="p67-admin-secret",
        automation_enabled=True,
        reports_storage_dir=str(tmp_path / "p67_pdfs"),
        smtp_enabled=False,
    )

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: cfg
    client = TestClient(app)
    yield client, db, cfg, app, monkeypatch
    db.close()


def _seed_existing_project(db) -> InfrastructureProject:
    proj = InfrastructureProject(
        project_name="Tambaram-Chengalpattu Third Track Rail Upgrade",
        normalized_name="tambaram chengalpattu third track rail upgrade",
        category=InfrastructureCategory.RAILWAY.value,
        announcing_authority="Southern Railway",
        status=ProjectStatus.PROPOSED.value,
        estimated_cost="₹750 crore",
        primary_location="Tambaram",
        district="Chengalpattu",
        verification_status=VerificationStatus.VERIFIED.value,
        dedup_fingerprint=compute_dedup_fingerprint(
            "Tambaram-Chengalpattu Third Track Rail Upgrade",
            "Southern Railway",
            "Tambaram",
            None,
        ),
    )
    db.add(proj)
    db.flush()
    db.add(
        InfrastructureSource(
            project_id=proj.id,
            source_title="Southern Railway Gazette",
            source_url="https://sr.indianrailways.gov.in/baseline-rail",
            source_domain="sr.indianrailways.gov.in",
            source_type="government",
            is_official=True,
            verification_status=VerificationStatus.VERIFIED.value,
        )
    )
    db.add(
        ProjectStatusHistory(
            project_id=proj.id,
            previous_status=None,
            new_status=ProjectStatus.PROPOSED.value,
            change_summary="Baseline seed.",
        )
    )
    db.add(
        AIAnalysis(
            project_id=proj.id,
            version_number=1,
            is_latest=True,
            report_title="Baseline V1 Report",
            executive_summary="Historical v1 summary.",
            infrastructure_details="Details",
            geographic_relevance="Tambaram",
            connectivity_benefits="Rail",
            real_estate_opportunities="Monitor",
            risks_and_limitations="Baseline risks",
            recommended_monitoring_action="Track SR",
            confidence_level="medium",
            disclaimer="Disclaimer.",
        )
    )
    db.commit()
    db.refresh(proj)
    return proj


def test_single_request_automatic_execution_reports_pdf_and_no_retry(phase67_env):
    """Proves Tests 1, 3, 8, 9, 10, 12, 14 for Automatic 15-day execution."""
    client, db, cfg, _, monkeypatch = phase67_env
    existing = _seed_existing_project(db)
    get_or_init_schedule(db, settings=cfg)

    astra_calls: list[dict] = []

    def mocked_single_search(self, **kwargs):
        astra_calls.append(
            {
                "schema": kwargs["response_schema"].__name__,
                "prompt": kwargs["user_prompt"],
                "allow_retries": kwargs.get("allow_retries"),
                "max_output_tokens": kwargs.get("max_output_tokens"),
                "max_tool_calls": kwargs.get("max_tool_calls"),
            }
        )
        # Verify all 12 locations & 13 categories appear in the single prompt
        for loc in ("Poonamallee", "Sriperumbudur", "Oragadam", "Chengalpattu", "Tambaram", "ECR", "OMR", "Kattupakkam", "Porur", "Sunguvarchatram", "Maraimalai Nagar", "Guduvanchery"):
            assert loc in kwargs["user_prompt"]
        assert "Metro Rail" in kwargs["user_prompt"]
        assert "Water Supply & Infrastructure" in kwargs["user_prompt"]

        return StructuredWebResponse(
            parsed=SingleRequestResearchResult(
                projects=[
                    # 1. Official NEW project
                    SingleRequestProjectItem(
                        project_name="Oragadam-Sriperumbudur Industrial Spine Freight Corridor",
                        category="National & State Highway",
                        announcing_authority="NHAI",
                        official_source_url="https://nhai.gov.in/oragadam-spine-2026",
                        source_title="NHAI Press Release",
                        source_publication_date="2026-11-15",
                        project_status="ongoing",
                        tender_status="Awarded",
                        estimated_project_cost="₹940 crore",
                        exact_location="Oragadam",
                        latitude=12.8381,
                        longitude=79.9465,
                        direct_impact_locations=["Oragadam", "Sriperumbudur"],
                        nearby_corridor_associations=["Sunguvarchatram"],
                        estimated_connectivity_impact="Improves freight access",
                        potential_real_estate_impact="Industrial warehousing demand",
                        confidence_score=0.85,
                    ),
                    # 2. Existing project update + status change + conflicting cost
                    SingleRequestProjectItem(
                        project_name="Tambaram-Chengalpattu Third Track Rail Upgrade",
                        category="Railway & Suburban Rail",
                        announcing_authority="Southern Railway",
                        official_source_url="https://sr.indianrailways.gov.in/tambaram-update-2026",
                        project_status="ongoing",
                        estimated_project_cost="₹890 crore (revised)",
                        exact_location="Tambaram",
                        missing_information=["expected_completion_date"],
                    ),
                    # 3. Duplicate of existing #1 inside same output -> deduped cleanly
                    SingleRequestProjectItem(
                        project_name="Oragadam-Sriperumbudur Industrial Spine Freight Corridor",
                        category="National & State Highway",
                        announcing_authority="NHAI",
                        official_source_url="https://nhai.gov.in/oragadam-spine-2026",
                        project_status="ongoing",
                        exact_location="Oragadam",
                    ),
                    # 4. Single news project -> kept PARTIALLY_VERIFIED
                    SingleRequestProjectItem(
                        project_name="Porur Pedestrian Skywalk Proposal",
                        category="Urban Development",
                        announcing_authority="CMDA",
                        supporting_source_urls=["https://www.dtnext.in/porur-skywalk-2026"],
                        project_status="proposed",
                        exact_location="Porur",
                        missing_information=["estimated_project_cost", "expected_completion_date"],
                    ),
                ],
                location_coverage=[
                    LocationCoverageReportItem(
                        location_name="Oragadam",
                        coverage_status="researched",
                        projects_found=1,
                    )
                ],
                category_coverage=[
                    CategoryCoverageReportItem(
                        category="National & State Highway",
                        coverage_status="partial",
                        projects_found=1,
                    )
                ],
                research_limitations=["Partial sweep within ₹50 cap."],
                coverage_completeness="partial",
            ),
            citations=[CitedSource(url="https://nhai.gov.in/oragadam-spine-2026")],
            model="gpt-6.2-astra",
            input_tokens=4000,
            output_tokens=2000,
            reasoning_tokens=500,
            total_tokens=6000,
            web_search_calls=4,
            reported_cost_usd=None,  # API returns tokens, NOT provider invoice -> must stay Estimated!
        )

    monkeypatch.setattr(OpenAIResponsesClient, "run_structured_web_search", mocked_single_search)

    r = client.post(
        "/api/v1/automation/n8n/schedule-trigger",
        json={
            "idempotency_key": "p67-auto-1",
            "execute_research": True,
            "generate_reports": True,
            "use_ai_reports": True,  # Phase 6.7 must IGNORE/OVERRIDE use_ai_reports=True for zero extra Astra calls!
            "send_email": False,
            "background": False,
        },
        headers={"X-N8N-Webhook-Secret": "p67-n8n-secret"},
    )
    assert r.status_code == 202
    ex = r.json()["execution"]

    # Exactly 1 Astra call, zero internal retries, conservative bounds applied
    assert len(astra_calls) == 1
    assert astra_calls[0]["schema"] == "SingleRequestResearchResult"
    assert astra_calls[0]["allow_retries"] is False
    assert astra_calls[0]["max_output_tokens"] == 6000
    assert astra_calls[0]["max_tool_calls"] == 6

    assert ex["status"] == AutomationExecutionStatus.COMPLETED.value
    assert ex["trigger_category"] == "automatic"
    assert ex["astra_requests_used"] == 1
    assert ex["web_search_tool_calls"] == 4
    assert ex["input_tokens"] == 4000
    assert ex["output_tokens"] == 2000
    assert ex["reasoning_tokens"] == 500
    assert ex["total_tokens"] == 6000

    # Estimated vs actual distinction:
    # in=4000*$2.50/1M=$0.01, out=2000*$10/1M=$0.02, ws=4*$0.01=$0.04 => $0.070000 * 85 = ₹5.95
    assert Decimal(str(ex["estimated_cost_usd"])) == Decimal("0.070000")
    assert Decimal(str(ex["estimated_cost_inr"])) == Decimal("5.95")
    assert ex["actual_cost_inr"] is None  # Provider reported invoice absent!
    assert ex["cost_is_estimated"] is True
    assert Decimal(str(ex["budget_cap_inr"])) == Decimal("50.00")

    # Deduplication & preservation checks
    assert ex["projects_created"] == 2  # Oragadam NHAI + Porur news (duplicate skipped)
    assert ex["projects_updated"] == 1
    assert ex["duplicates_skipped"] >= 1
    porur = db.scalar(
        select(InfrastructureProject).where(InfrastructureProject.project_name.ilike("%Porur Pedestrian%"))
    )
    assert porur is not None
    assert porur.verification_status == VerificationStatus.PARTIALLY_VERIFIED.value

    db.refresh(existing)
    assert existing.status == ProjectStatus.ONGOING.value
    assert existing.has_conflicting_claims is True
    claims = list(db.scalars(select(ProjectEvidenceClaim).where(ProjectEvidenceClaim.project_id == existing.id)).all())
    assert len(claims) >= 2
    hist = list(db.scalars(select(ProjectStatusHistory).where(ProjectStatusHistory.project_id == existing.id)).all())
    assert len(hist) == 2

    # V1 baseline report preserved -> V2 created WITHOUT calling Astra again
    analyses = list(
        db.scalars(select(AIAnalysis).where(AIAnalysis.project_id == existing.id).order_by(AIAnalysis.version_number.asc())).all()
    )
    assert [a.version_number for a in analyses] == [1, 2]
    assert analyses[0].is_latest is False
    assert analyses[1].is_latest is True
    assert len(astra_calls) == 1  # Still 1!

    # Independent tender record created cleanly for NHAI project
    orag = db.scalar(select(InfrastructureProject).where(InfrastructureProject.project_name.ilike("%Oragadam%")))
    assert db.scalar(select(ProjectTender).where(ProjectTender.project_id == orag.id)) is not None

    # Consolidated PDF includes Budget & Astra Usage + Partial label
    r_pdf = client.get(
        f"/api/v1/automation/executions/{ex['id']}/reports/consolidated/pdf",
        headers={"X-Automation-Admin-Key": "p67-admin-secret", "X-Automation-Role": "viewer"},
    )
    assert r_pdf.status_code == 200
    pdf_txt = _decode_pdf_text(r_pdf.content)
    assert "Budget & Astra API Usage Summary" in pdf_txt
    assert "partial" in pdf_txt.lower()

    # Paid research retry blocked strictly (no 2nd Astra request!)
    r_retry = client.post(
        f"/api/v1/automation/executions/{ex['id']}/research/retry",
        headers={"X-Automation-Admin-Key": "p67-admin-secret", "X-Automation-Role": "admin"},
    )
    assert r_retry.status_code == 409
    assert len(astra_calls) == 1

    # Explicit use_ai=True on reports blocked 409
    r_rep_ai = client.post(
        f"/api/v1/automation/executions/{ex['id']}/reports/generate",
        json={"use_ai": True},
        headers={"X-Automation-Admin-Key": "p67-admin-secret", "X-Automation-Role": "admin"},
    )
    assert r_rep_ai.status_code == 409

    # Dashboard shows accurate single-request telemetry
    dash = client.get("/api/v1/automation/dashboard").json()
    assert dash["budget_monitoring"]["current_execution_usage"]["astra_requests_used"] == 1
    assert dash["budget_monitoring"]["current_execution_usage"]["reasoning_tokens"] == 500
    assert Decimal(str(dash["budget_monitoring"]["summary"]["automatic_spent_inr"])) == Decimal("5.95")
    assert Decimal(str(dash["budget_monitoring"]["summary"]["automatic_remaining_inr"])) == Decimal("94.05")


def test_manual_and_automatic_budgets_isolated_and_each_manual_gets_50(phase67_env):
    """Proves Tests 2, 6, 7: Manual uses 1 request, gets own ₹50 cap, never shrinks auto ₹100."""
    client, db, cfg, _, monkeypatch = phase67_env
    get_or_init_schedule(db, settings=cfg)

    call_cnt = 0

    def mocked_manual_search(self, **kwargs):
        nonlocal call_cnt
        call_cnt += 1
        return StructuredWebResponse(
            parsed=SingleRequestResearchResult(
                projects=[
                    SingleRequestProjectItem(
                        project_name=f"OMR Elevated Link Phase {call_cnt}",
                        category="Road Expansion & Flyover",
                        announcing_authority="CMRL",
                        official_source_url=f"https://chennaimetrorail.org/omr-link-{call_cnt}",
                        project_status="proposed",
                        exact_location="OMR",
                    )
                ],
                coverage_completeness="partial",
            ),
            citations=[],
            model="gpt-6.2-astra",
            input_tokens=20000,   # $0.05
            output_tokens=20000,  # $0.20
            total_tokens=40000,
            web_search_calls=5,   # $0.05 -> total $0.30 * 85 = ₹25.50 per manual run
        )

    monkeypatch.setattr(OpenAIResponsesClient, "run_structured_web_search", mocked_manual_search)

    admin_hdrs = {"X-Automation-Admin-Key": "p67-admin-secret", "X-Automation-Role": "admin"}

    # Execute 5 consecutive manual runs -> 5 * ₹25.50 = ₹127.50 manual spend!
    # Because manual has no separate monthly cap and each gets ₹50, ALL 5 must pass,
    # AND automatic monthly ₹100.00 remaining must stay FULL ₹100.00!
    for i in range(1, 6):
        r_man = client.post(
            "/api/v1/automation/executions/start",
            json={
                "idempotency_key": f"p67-manual-{i}",
                "dry_run": False,
                "execute_research": True,
                "generate_reports": False,
                "background": False,
            },
            headers=admin_hdrs,
        )
        assert r_man.status_code == 202
        ex_m = r_man.json()["execution"]
        assert ex_m["trigger_category"] == "manual"
        assert ex_m["budget_scope"] == "manual_isolated"
        assert ex_m["astra_requests_used"] == 1
        assert Decimal(str(ex_m["estimated_cost_inr"])) == Decimal("25.50")

    assert call_cnt == 5
    bud = client.get("/api/v1/automation/budget").json()
    assert Decimal(str(bud["manual_spent_inr"])) == Decimal("127.50")
    assert Decimal(str(bud["automatic_spent_inr"])) == Decimal("0.00")
    assert Decimal(str(bud["automatic_remaining_inr"])) == Decimal("100.00")

    # Automatic trigger still fits its full ₹100 monthly allowance cleanly!
    r_auto = client.post(
        "/api/v1/automation/n8n/schedule-trigger",
        json={
            "idempotency_key": "p67-auto-after-manual",
            "execute_research": True,
            "generate_reports": False,
            "background": False,
        },
        headers={"X-N8N-Webhook-Secret": "p67-n8n-secret"},
    )
    assert r_auto.status_code == 202
    assert r_auto.json()["execution"]["status"] == AutomationExecutionStatus.COMPLETED.value
    assert call_cnt == 6


def test_budget_preflight_blocks_over_50_unconfigured_and_auto_monthly_100(phase67_env):
    """Proves Tests 4, 5: Preflight blocks unconfigured pricing, >₹50 est cost, and >₹100 auto month."""
    client, db, cfg, app, _ = phase67_env
    get_or_init_schedule(db, settings=cfg)

    # 1. Pricing unconfigured -> fail closed with 0 Astra requests
    bad_pricing_cfg = cfg.model_copy(
        update={
            "openai_input_cost_per_1m_usd": 0.0,
            "openai_output_cost_per_1m_usd": 0.0,
            "openai_reasoning_cost_per_1m_usd": 0.0,
        }
    )
    app.dependency_overrides[get_settings] = lambda: bad_pricing_cfg
    r_unconf = client.post(
        "/api/v1/automation/executions/start",
        json={"idempotency_key": "p67-unconf", "dry_run": False, "execute_research": True, "background": False},
        headers={"X-Automation-Admin-Key": "p67-admin-secret", "X-Automation-Role": "admin"},
    )
    assert r_unconf.status_code == 202
    ex_unconf = r_unconf.json()["execution"]
    assert ex_unconf["status"] == AutomationExecutionStatus.BUDGET_EXHAUSTED.value
    assert ex_unconf["astra_requests_used"] == 0
    assert ex_unconf["budget_exhausted"] is True

    # 2. Even minimum output tokens + 1 search exceed ₹50.00 -> blocked before Astra request
    expensive_cfg = cfg.model_copy(
        update={
            "openai_output_cost_per_1m_usd": 450.0,  # min_out=1500 tok = $0.675 * 85 = ₹57.38 > ₹50!
            "openai_reasoning_cost_per_1m_usd": 450.0,
        }
    )
    app.dependency_overrides[get_settings] = lambda: expensive_cfg
    r_exp = client.post(
        "/api/v1/automation/n8n/schedule-trigger",
        json={"idempotency_key": "p67-over50", "execute_research": True, "background": False},
        headers={"X-N8N-Webhook-Secret": "p67-n8n-secret"},
    )
    assert r_exp.status_code == 202
    ex_exp = r_exp.json()["execution"]
    assert ex_exp["status"] == AutomationExecutionStatus.BUDGET_EXHAUSTED.value
    assert ex_exp["astra_requests_used"] == 0
    assert Decimal(str(ex_exp["estimated_cost_inr"])) > Decimal("50.00")

    # 3. Restore normal cfg and exhaust ₹100 automatic monthly budget -> blocked cleanly
    app.dependency_overrides[get_settings] = lambda: cfg
    from app.models.enums import BudgetRequestStatus
    from app.services.automation.budget_service import record_budget_usage

    record_budget_usage(
        db,
        operation_type="single_request_research",
        request_status=BudgetRequestStatus.SUCCEEDED,
        trigger_category="automatic",
        estimated_cost_inr=Decimal("95.00"),
        notes="Two prior scheduled cycles in same month",
    )
    # Remaining auto monthly = ₹5.00, while conservative preflight estimate is ~₹11.15 -> must BLOCK!
    r_auto_cap = client.post(
        "/api/v1/automation/n8n/schedule-trigger",
        json={"idempotency_key": "p67-auto-cap", "execute_research": True, "background": False},
        headers={"X-N8N-Webhook-Secret": "p67-n8n-secret"},
    )
    assert r_auto_cap.status_code == 202
    assert r_auto_cap.json()["execution"]["status"] == AutomationExecutionStatus.BUDGET_EXHAUSTED.value
    assert r_auto_cap.json()["execution"]["astra_requests_used"] == 0
    assert "Automatic monthly budget" in (r_auto_cap.json()["execution"]["budget_stop_reason"] or "")


def test_malformed_and_incomplete_responses_safely_recovered_without_retry(phase67_env):
    """Proves Tests 3 & 11: Truncated/malformed output safely recovers valid items once without retry."""
    client, db, cfg, _, monkeypatch = phase67_env
    get_or_init_schedule(db, settings=cfg)

    valid_item = SingleRequestProjectItem(
        project_name="Guduvanchery Multi-Modal Transit Hub",
        category="Transport & Connectivity",
        announcing_authority="CMDA",
        official_source_url="https://cmdachennai.gov.in/guduvanchery-hub-2026",
        project_status="proposed",
        exact_location="Guduvanchery",
    ).model_dump()
    truncated_raw = '{"projects": [' + json.dumps(valid_item) + ', {"project_name": "Cut Off Inv'

    assert len(recover_partial_projects_from_text(truncated_raw)) == 1
    assert recover_partial_projects_from_text("not json at all") == []

    call_cnt = 0

    def mocked_truncated_search(self, **kwargs):
        nonlocal call_cnt
        call_cnt += 1
        raise OpenAIResearchError(
            "Truncated JSON response",
            status_code=502,
            error_category="response_truncated",
            input_tokens=3000,
            output_tokens=6000,
            reasoning_tokens=1000,
            total_tokens=9000,
            web_search_calls=3,
            raw_text=truncated_raw,
            citations=[CitedSource(url="https://cmdachennai.gov.in/guduvanchery-hub-2026")],
        )

    monkeypatch.setattr(OpenAIResponsesClient, "run_structured_web_search", mocked_truncated_search)

    r_trunc = client.post(
        "/api/v1/automation/executions/start",
        json={"idempotency_key": "p67-trunc-1", "dry_run": False, "execute_research": True, "background": False},
        headers={"X-Automation-Admin-Key": "p67-admin-secret", "X-Automation-Role": "admin"},
    )
    assert r_trunc.status_code == 202
    assert call_cnt == 1  # Strictly NO second Astra call!
    ex_t = r_trunc.json()["execution"]
    assert ex_t["status"] == AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value
    assert ex_t["astra_requests_used"] == 1
    assert ex_t["projects_created"] == 1
    assert ex_t["total_tokens"] == 9000
    assert ex_t["reasoning_tokens"] == 1000
    assert ex_t["web_search_tool_calls"] == 3


def test_overlap_lock_blocks_concurrent_trigger_and_provider_cost_captured_when_present(phase67_env):
    """Proves Tests 13 & 14: Overlap blocked 409; reasoning_tokens + provider cost captured when present."""
    client, db, cfg, _, monkeypatch = phase67_env
    get_or_init_schedule(db, settings=cfg)

    # Active running execution triggers 409 Conflict overlap guard
    trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="p67-active-lock",
        queued_for_execution=True,
        settings=cfg,
    )
    r_overlap = client.post(
        "/api/v1/automation/n8n/schedule-trigger",
        json={"idempotency_key": "p67-overlap-attempt", "execute_research": False},
        headers={"X-N8N-Webhook-Secret": "p67-n8n-secret"},
    )
    assert r_overlap.status_code == 409

    # Verify OpenAIResponsesClient captures reasoning_tokens, web_search_calls, and provider cost when present
    fake_raw_resp = SimpleNamespace(
        id="resp_p67_1",
        model="gpt-6.2-astra",
        status="completed",
        incomplete_details=None,
        usage=SimpleNamespace(
            input_tokens=1500,
            output_tokens=900,
            total_tokens=2400,
            output_tokens_details=SimpleNamespace(reasoning_tokens=350),
            cost={"total_usd": "0.042000"},
        ),
        output=[
            SimpleNamespace(type="web_search_call"),
            SimpleNamespace(type="web_search_call"),
            SimpleNamespace(
                type="message",
                content=[
                    SimpleNamespace(
                        text=SingleRequestResearchResult(projects=[]).model_dump_json(),
                        annotations=[],
                    )
                ],
            ),
        ],
    )
    fake_sdk = SimpleNamespace(responses=SimpleNamespace(create=lambda **kw: fake_raw_resp))
    oa_client = OpenAIResponsesClient(settings=cfg, client=fake_sdk)
    res = oa_client.run_structured_web_search(
        instructions="i",
        user_prompt="u",
        response_schema=SingleRequestResearchResult,
        allow_retries=False,
    )
    assert res.reasoning_tokens == 350
    assert res.web_search_calls == 2
    assert res.reported_cost_usd == Decimal("0.042000")


def test_phase671_dynamic_token_budget_no_reasoning_double_count_and_web_search_reserve(
    phase67_env,
):
    """Phase 6.7.1 Tests 1-3, 14: Input+schema+search tokens, no double-count, search fee+tokens."""
    _, db, _, _, _ = phase67_env
    schedule = get_or_init_schedule(db)

    from app.services.automation.budget_service import (
        calculate_token_and_tool_cost,
        count_transmitted_input_tokens,
        plan_single_request_budget,
    )

    astra_cfg = Settings(
        openai_api_key="sk-offline-astra-pricing",
        openai_model="gpt-6.2-astra",
        openai_input_cost_per_1m_usd=8.0,
        openai_output_cost_per_1m_usd=40.0,
        openai_reasoning_cost_per_1m_usd=40.0,
        openai_web_search_cost_per_call_usd=0.01,
        automation_usd_to_inr_rate=86.0,
        single_request_execution_budget_inr=50.0,
        single_request_safety_reserve_pct=0.10,
        single_request_max_output_tokens=4500,
        single_request_min_output_tokens=1500,
        single_request_max_tool_calls=4,
        single_request_search_tokens_per_call=4000,
        single_request_search_context_size="low",
        single_request_reasoning_effort="low",
    )

    # 1. Verify transmitted input token calculation includes instructions, prompt, and schema
    in_only = count_transmitted_input_tokens(instructions="sys", user_prompt="usr")
    in_with_schema = count_transmitted_input_tokens(
        instructions="sys",
        user_prompt="usr",
        response_schema=SingleRequestResearchResult,
    )
    assert in_with_schema["base_input_tokens"] > in_only["base_input_tokens"]
    assert in_with_schema["schema_tokens"] > 100

    # 2. Verify reasoning tokens are NOT double-counted on top of output_tokens
    cost = calculate_token_and_tool_cost(
        input_tokens=10000,      # $0.08
        output_tokens=4000,      # includes 1200 reasoning tokens -> $0.16 (NOT $0.16 + $0.048!)
        reasoning_tokens=1200,
        web_search_calls=4,      # $0.04
        fx_rate=Decimal("86.0"),
        settings=astra_cfg,
    )
    assert cost["estimated_cost_usd"] == Decimal("0.280000")
    assert cost["estimated_cost_inr"] == Decimal("24.08")

    # 3. Verify plan_single_request_budget guarantees worst-case <= safe target (₹45.00 < ₹50.00)
    plan = plan_single_request_budget(
        db,
        schedule=schedule,
        trigger_category="manual",
        instructions="System instructions for all 12 Chennai locations and 13 categories.",
        user_prompt="Research Poonamallee Sriperumbudur Oragadam Chengalpattu Tambaram ECR OMR.",
        response_schema=SingleRequestResearchResult,
        settings=astra_cfg,
    )
    assert plan["allowed"] is True
    assert plan["model_name"] == "gpt-6.2-astra"
    assert plan["safe_target_inr"] == Decimal("45.00")
    assert plan["estimated_max_inr"] <= Decimal("45.00")
    assert plan["estimated_max_inr"] <= Decimal("50.00")
    assert plan["input_token_limit"] > plan["base_input_tokens"]
    assert plan["web_search_call_limit"] == 4
    assert plan["cost_breakdown"]["search_tokens_reserved"] == 16000
    assert plan["cost_breakdown"]["web_search_fee_max_inr"] > Decimal("0")


def test_phase671_fails_closed_missing_fx_and_compacts_or_blocks_expensive_prompt(phase67_env):
    """Phase 6.7.1 Tests 6, 8, 9, 10: Missing FX rate blocks; expensive pricing compacts/blocks cleanly."""
    client, db, cfg, app, monkeypatch = phase67_env
    sched = get_or_init_schedule(db, settings=cfg)
    for idx in range(45):
        db.add(
            InfrastructureProject(
                project_name=f"Compactable Project {idx} Extra Long Corridor Scope Details",
                normalized_name=f"compactable project {idx}",
                category=InfrastructureCategory.HIGHWAY.value,
                announcing_authority="NHAI",
                status=ProjectStatus.PROPOSED.value,
                primary_location="Tambaram",
                dedup_fingerprint=f"fp-compact-{idx}",
            )
        )
    db.commit()

    # A. Missing USD->INR conversion rate MUST fail closed (0 Astra requests)
    sched.usd_to_inr_rate = None
    db.commit()
    bad_fx_cfg = cfg.model_copy(update={"automation_usd_to_inr_rate": 0.0})
    app.dependency_overrides[get_settings] = lambda: bad_fx_cfg
    r_bad_fx = client.post(
        "/api/v1/automation/executions/start",
        json={"idempotency_key": "p671-bad-fx", "dry_run": False, "execute_research": True, "background": False},
        headers={"X-Automation-Admin-Key": "p67-admin-secret", "X-Automation-Role": "admin"},
    )
    assert r_bad_fx.status_code == 202
    ex_fx = r_bad_fx.json()["execution"]
    assert ex_fx["status"] == AutomationExecutionStatus.BUDGET_EXHAUSTED.value
    assert ex_fx["astra_requests_used"] == 0
    assert "usd/inr exchange rate" in (ex_fx["budget_stop_reason"] or "").lower()

    # B. Tighter pricing where default 4500 out + 4 ws > ₹45 safe target -> dynamically steps down & runs!
    stepdown_cfg = cfg.model_copy(
        update={
            "openai_input_cost_per_1m_usd": 8.0,
            "openai_output_cost_per_1m_usd": 65.0,
            "openai_reasoning_cost_per_1m_usd": 65.0,
            "openai_web_search_cost_per_call_usd": 0.01,
            "automation_usd_to_inr_rate": 86.0,
            "single_request_safety_reserve_pct": 0.10,
            "single_request_max_output_tokens": 6000,
            "single_request_min_output_tokens": 1500,
            "single_request_max_tool_calls": 4,
            "single_request_search_tokens_per_call": 4000,
            "single_request_search_context_size": "low",
            "single_request_reasoning_effort": "low",
        }
    )
    app.dependency_overrides[get_settings] = lambda: stepdown_cfg
    captured: list[dict] = []

    def mocked_stepdown_search(self, **kwargs):
        captured.append(kwargs)
        return StructuredWebResponse(
            parsed=SingleRequestResearchResult(projects=[], coverage_completeness="partial"),
            citations=[],
            model="gpt-6.2-astra",
            input_tokens=8000,
            output_tokens=1500,
            reasoning_tokens=300,
            total_tokens=9500,
            web_search_calls=kwargs["max_tool_calls"],
        )

    monkeypatch.setattr(OpenAIResponsesClient, "run_structured_web_search", mocked_stepdown_search)
    r_step = client.post(
        "/api/v1/automation/executions/start",
        json={"idempotency_key": "p671-stepdown", "dry_run": False, "execute_research": True, "background": False},
        headers={"X-Automation-Admin-Key": "p67-admin-secret", "X-Automation-Role": "admin"},
    )
    assert r_step.status_code == 202
    assert len(captured) == 1
    assert captured[0]["allow_retries"] is False
    assert captured[0]["search_context_size"] == "low"
    assert captured[0]["reasoning_effort"] == "low"
    assert captured[0]["max_output_tokens"] < 6000
    assert captured[0]["max_tool_calls"] <= 4
    ex_step = r_step.json()["execution"]
    assert ex_step["status"] == AutomationExecutionStatus.COMPLETED.value
    assert ex_step["input_token_limit"] is not None
    assert ex_step["output_token_limit"] == captured[0]["max_output_tokens"]
    assert ex_step["web_search_call_limit"] == captured[0]["max_tool_calls"]
    assert Decimal(str(ex_step["estimated_max_cost_inr"])) <= Decimal("45.00")

    # C. Impossible pricing (even minimum bounds exceed ₹45) -> fail closed with 0 calls
    impossible_cfg = stepdown_cfg.model_copy(
        update={
            "openai_input_cost_per_1m_usd": 200.0,
            "openai_output_cost_per_1m_usd": 500.0,
        }
    )
    app.dependency_overrides[get_settings] = lambda: impossible_cfg
    r_imp = client.post(
        "/api/v1/automation/executions/start",
        json={"idempotency_key": "p671-impossible", "dry_run": False, "execute_research": True, "background": False},
        headers={"X-Automation-Admin-Key": "p67-admin-secret", "X-Automation-Role": "admin"},
    )
    assert r_imp.status_code == 202
    ex_imp = r_imp.json()["execution"]
    assert ex_imp["status"] == AutomationExecutionStatus.BUDGET_EXHAUSTED.value
    assert ex_imp["astra_requests_used"] == 0
    assert len(captured) == 1


def test_phase671_dashboard_telemetry_before_and_after_execution_and_sdk_kwargs(phase67_env):
    """Phase 6.7.1 Test 15: Dashboard exposes pre-execution limits & post-execution actuals, plus SDK kwargs."""
    client, db, cfg, _, monkeypatch = phase67_env
    get_or_init_schedule(db, settings=cfg)

    # BEFORE execution: Dashboard already displays calculated preflight token limits & max INR cost
    dash_before = client.get("/api/v1/automation/dashboard").json()
    pre = dash_before["budget_monitoring"]["preflight_preview"]
    cur_before = dash_before["budget_monitoring"]["current_execution_usage"]
    assert pre["allowed"] is True
    assert pre["model_name"] == "gpt-6.2-astra"
    assert pre["input_token_limit"] > 1000
    assert pre["output_token_limit"] == 6000
    assert pre["web_search_call_limit"] == 6
    assert Decimal(str(pre["estimated_max_inr"])) <= Decimal("50.00")
    assert cur_before["input_token_limit"] == pre["input_token_limit"]
    assert cur_before["output_token_limit"] == pre["output_token_limit"]
    assert cur_before["estimated_max_cost_inr"] is not None

    # Verify OpenAIResponsesClient passes search_context_size & reasoning.effort to Responses.create
    sdk_calls: list[dict] = []

    def fake_create(**kw):
        sdk_calls.append(kw)
        return SimpleNamespace(
            id="resp_p671_sdk",
            model="gpt-6.2-astra",
            status="completed",
            incomplete_details=None,
            usage=SimpleNamespace(
                input_tokens=1800,
                output_tokens=600,
                total_tokens=2400,
                output_tokens_details=SimpleNamespace(reasoning_tokens=200),
            ),
            output=[
                SimpleNamespace(
                    type="message",
                    content=[
                        SimpleNamespace(
                            text=SingleRequestResearchResult(projects=[]).model_dump_json(),
                            annotations=[],
                        )
                    ],
                )
            ],
        )

    oa_client = OpenAIResponsesClient(
        settings=cfg,
        client=SimpleNamespace(responses=SimpleNamespace(create=fake_create)),
    )
    oa_client.run_structured_web_search(
        instructions="i",
        user_prompt="u",
        response_schema=SingleRequestResearchResult,
        enable_web_search=True,
        max_output_tokens=4500,
        max_tool_calls=4,
        search_context_size="low",
        reasoning_effort="low",
        allow_retries=False,
    )
    assert sdk_calls[0]["max_output_tokens"] == 4500
    assert sdk_calls[0]["max_tool_calls"] == 4
    assert sdk_calls[0]["tools"][0]["search_context_size"] == "low"
    assert sdk_calls[0]["reasoning"] == {"effort": "low"}

    # Execute 1 mocked manual trigger and verify AFTER execution telemetry
    monkeypatch.setattr(
        OpenAIResponsesClient,
        "run_structured_web_search",
        lambda self, **kw: StructuredWebResponse(
            parsed=SingleRequestResearchResult(projects=[], coverage_completeness="partial"),
            citations=[],
            model="gpt-6.2-astra",
            input_tokens=2200,
            output_tokens=1100,
            reasoning_tokens=300,
            total_tokens=3300,
            web_search_calls=2,
        ),
    )
    r_run = client.post(
        "/api/v1/automation/executions/start",
        json={"idempotency_key": "p671-telemetry-run", "dry_run": False, "execute_research": True, "background": False},
        headers={"X-Automation-Admin-Key": "p67-admin-secret", "X-Automation-Role": "admin"},
    )
    assert r_run.status_code == 202

    dash_after = client.get("/api/v1/automation/dashboard").json()
    cur_after = dash_after["budget_monitoring"]["current_execution_usage"]
    assert cur_after["trigger_category"] == "manual"
    assert cur_after["model_name"] == "gpt-6.2-astra"
    assert cur_after["astra_requests_used"] == 1
    assert cur_after["input_tokens"] == 2200
    assert cur_after["output_tokens"] == 1100
    assert cur_after["reasoning_tokens"] == 300
    assert cur_after["web_search_tool_calls"] == 2
    assert cur_after["input_token_limit"] > 2200
    assert cur_after["output_token_limit"] == 6000
    assert cur_after["web_search_call_limit"] == 6
    assert cur_after["actual_cost_inr"] is None
    assert cur_after["cost_is_estimated"] is True
    assert cur_after["remaining_execution_budget_inr"] is not None
