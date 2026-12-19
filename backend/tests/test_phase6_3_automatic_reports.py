"""Offline tests for Phase 6.3 Automatic Individual, Consolidated & PDF Reports (zero OpenAI/SMTP)."""

import base64
import re
import smtplib
import zlib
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
from app.models.automation import AutomationProjectReportLink
from app.models.enums import (
    AutomationExecutionStatus,
    AutomationStage,
    AutomationStepStatus,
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
from app.models.research_engine import ProjectEvidenceClaim
from app.services.automation.orchestration_service import (
    get_or_init_schedule,
    trigger_automation_execution,
)
from app.services.automation.report_orchestrator import AutomationReportOrchestrator
from app.services.intelligence.deduplication import compute_dedup_fingerprint


def _decode_pdf_text(pdf_bytes: bytes) -> str:
    streams = re.findall(rb"stream[\r\n]+(.*?)endstream", pdf_bytes, re.DOTALL)
    out: list[str] = []
    for st in streams:
        raw = st.strip()
        if b"~>" in raw:
            raw = raw.split(b"~>")[0] + b"~>"
        try:
            dec = zlib.decompress(base64.a85decode(raw, adobe=True)).decode("latin-1", errors="replace")
            out.extend(re.findall(r"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*Tj", dec))
            for arr in re.findall(r"\[(.*?)\]\s*TJ", dec, re.DOTALL):
                out.append("".join(re.findall(r"\(([^()\\]*(?:\\.[^()\\]*)*)\)", arr)))
        except Exception:
            continue
    return " ".join(out)


@pytest.fixture()
def phase63_env(tmp_path, monkeypatch):
    def _block_openai(*args, **kwargs):
        raise AssertionError("Paid OpenAI call attempted during Phase 6.3 offline test!")

    monkeypatch.setattr("openai.OpenAI", _block_openai)
    monkeypatch.setattr(smtplib, "SMTP", _block_openai)
    monkeypatch.setattr(smtplib, "SMTP_SSL", _block_openai)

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
        openai_api_key="sk-offline-p63-test",
        openai_model="gpt-6.2-astra",
        n8n_webhook_secret="p63-n8n-secret",
        automation_admin_api_key="p63-admin-secret",
        automation_enabled=True,
        smtp_enabled=False,
        reports_storage_dir=str(tmp_path / "phase63_pdfs"),
    )

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: cfg
    client = TestClient(app)
    yield client, db, cfg, locs, tmp_path
    db.close()


def _seed_execution_with_projects(db, locs, cfg):
    run = ResearchRun(
        trigger_type=TriggerType.N8N_WEBHOOK.value,
        run_scope=RunScope.SCHEDULED_CYCLE.value,
        status=ResearchRunStatus.COMPLETED.value,
        target_locations=[loc.name for loc in locs],
        projects_discovered=2,
        projects_created=1,
        projects_updated=1,
        duplicates_skipped=0,
    )
    db.add(run)
    db.flush()

    # Project 1: Newly discovered official project with missing cost
    p_new = InfrastructureProject(
        project_name="OMR Elevated Transit Connector Phase II",
        normalized_name="omr elevated transit connector phase 2",
        category=InfrastructureCategory.METRO_RAIL.value,
        announcing_authority="Chennai Metro Rail Limited",
        status=ProjectStatus.PROPOSED.value,
        estimated_cost=None,  # Missing -> must remain unavailable
        primary_location="OMR and Tambaram",
        district="Chengalpattu",
        verification_status=VerificationStatus.VERIFIED.value,
        dedup_fingerprint=compute_dedup_fingerprint(
            "OMR Elevated Transit Connector Phase II", "CMRL", "OMR", None
        ),
        latest_research_run_id=run.id,
    )
    # Project 2: Materially updated project with prior v1 report & conflicting claims
    p_upd = InfrastructureProject(
        project_name="Sriperumbudur Bypass Logistics Interchange",
        normalized_name="sriperumbudur bypass logistics interchange",
        category=InfrastructureCategory.HIGHWAY.value,
        announcing_authority="NHAI",
        status=ProjectStatus.ONGOING.value,
        estimated_cost="₹940 crore",
        primary_location="Sriperumbudur",
        district="Kancheepuram",
        verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
        has_conflicting_claims=True,
        dedup_fingerprint=compute_dedup_fingerprint(
            "Sriperumbudur Bypass Logistics Interchange", "NHAI", "Sriperumbudur", None
        ),
        latest_research_run_id=run.id,
    )
    db.add_all([p_new, p_upd])
    db.flush()

    db.add_all(
        [
            InfrastructureSource(
                project_id=p_new.id,
                research_run_id=run.id,
                source_title="CMRL Corridor DPR Update",
                source_url="https://chennaimetrorail.org/omr-phase2-dpr.pdf",
                source_domain="chennaimetrorail.org",
                source_type="statutory_body",
                is_official=True,
                verification_status=VerificationStatus.VERIFIED.value,
            ),
            InfrastructureSource(
                project_id=p_upd.id,
                research_run_id=run.id,
                source_title="The Hindu Highway Cost Report",
                source_url="https://www.thehindu.com/sriperumbudur-bypass-cost.ece",
                source_domain="thehindu.com",
                source_type="news",
                is_official=False,
                verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
            ),
            ProjectLocationMapping(
                project_id=p_new.id,
                location_id=next(loc.id for loc in locs if loc.name == "OMR"),
                relevance_type="direct",
                impact_classification="Direct Scope",
                evidence_basis="Primary location references OMR.",
            ),
            ProjectLocationMapping(
                project_id=p_upd.id,
                location_id=next(loc.id for loc in locs if loc.name == "Sriperumbudur"),
                relevance_type="direct",
                impact_classification="Direct Scope",
                evidence_basis="Primary location references Sriperumbudur.",
            ),
            ProjectEvidenceClaim(
                project_id=p_upd.id,
                research_run_id=run.id,
                claim_category="budget",
                claim_text="Estimated cost quoted at ₹940 crore vs prior ₹820 crore",
                extracted_value="₹940 crore",
                source_url="https://www.thehindu.com/sriperumbudur-bypass-cost.ece",
                is_conflicting=True,
                conflict_group="conflict-cost-1",
                conflict_explanation="Two sources diverge by ₹120 crore.",
            ),
            ProjectStatusHistory(
                project_id=p_new.id,
                research_run_id=run.id,
                previous_status=None,
                new_status=ProjectStatus.PROPOSED.value,
                change_summary="Initial discovery.",
            ),
            ProjectStatusHistory(
                project_id=p_upd.id,
                research_run_id=run.id,
                previous_status=ProjectStatus.PROPOSED.value,
                new_status=ProjectStatus.ONGOING.value,
                change_summary="Status transitioned to ongoing after work order.",
            ),
            # Prior v1 report on p_upd that MUST remain preserved
            AIAnalysis(
                project_id=p_upd.id,
                version_number=1,
                report_title="Historical V1 Report",
                executive_summary="Legacy historical report summary.",
                infrastructure_details="Old details",
                geographic_relevance="Sriperumbudur corridor",
                connectivity_benefits="Highway access",
                real_estate_opportunities="Monitor land parcels",
                risks_and_limitations="Cost unconfirmed",
                recommended_monitoring_action="Track NHAI updates",
                verified_facts=["Prior verified fact"],
                ai_assessments=["Prior assessment"],
                confidence_level="low",
                confidence_score=0.35,
                confidence_rationale="Old rationale",
                disclaimer="Standard disclaimer",
                model_used="gpt-6.2-astra",
                is_latest=True,
            ),
        ]
    )

    execution, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.N8N_SCHEDULER,
        idempotency_key="p63-seed-exec-1",
        queued_for_execution=True,
        settings=cfg,
    )
    execution.research_run_id = run.id
    execution.status = AutomationExecutionStatus.COMPLETED.value
    execution.projects_discovered = 2
    execution.projects_created = 1
    execution.projects_updated = 1
    db.commit()
    return execution, p_new, p_upd


def test_individual_consolidated_pdf_versioning_and_idempotency(phase63_env):
    client, db, cfg, locs, tmp_path = phase63_env
    execution, p_new, p_upd = _seed_execution_with_projects(db, locs, cfg)

    admin_hdrs = {"X-Automation-Admin-Key": "p63-admin-secret", "X-Automation-Role": "admin"}
    n8n_hdrs = {"X-N8N-Webhook-Secret": "p63-n8n-secret"}

    # Auth guards enforced (Requirement 7)
    assert client.post(f"/api/v1/automation/executions/{execution.id}/reports/generate").status_code == 401
    assert client.get(f"/api/v1/automation/executions/{execution.id}/reports").status_code == 401
    assert client.get(f"/api/v1/automation/executions/{execution.id}/reports/consolidated").status_code == 401
    assert client.get(f"/api/v1/automation/executions/{execution.id}/reports/consolidated/pdf").status_code == 401

    # Viewer forbidden on mutation POST
    assert client.post(
        f"/api/v1/automation/executions/{execution.id}/reports/generate",
        headers={"X-Automation-Admin-Key": "p63-admin-secret", "X-Automation-Role": "viewer"},
    ).status_code == 403

    # Trigger Phase 6.3 deterministic report generation (use_ai=False)
    r_gen = client.post(
        f"/api/v1/automation/executions/{execution.id}/reports/generate",
        json={"use_ai": False},
        headers=admin_hdrs,
    )
    assert r_gen.status_code == 200
    summary = r_gen.json()
    assert summary["reports_generated_count"] == 2
    assert summary["reports_failed_count"] == 0
    assert summary["report_generation_step_status"] == AutomationStepStatus.COMPLETED.value
    assert summary["consolidated_report_step_status"] == AutomationStepStatus.COMPLETED.value

    # Individual reports persisted & historical v1 on p_upd NOT overwritten
    p_upd_versions = list(
        db.scalars(
            select(AIAnalysis)
            .where(AIAnalysis.project_id == p_upd.id)
            .order_by(AIAnalysis.version_number.asc())
        ).all()
    )
    assert [v.version_number for v in p_upd_versions] == [1, 2]
    assert p_upd_versions[0].is_latest is False
    assert p_upd_versions[0].executive_summary == "Legacy historical report summary."
    assert p_upd_versions[1].is_latest is True
    assert p_upd_versions[1].sections_json is not None

    # Fetch individual report & PDF via authenticated reader (n8n header or admin viewer)
    r_ind = client.get(
        f"/api/v1/automation/executions/{execution.id}/reports/projects/{p_new.id}",
        headers={"X-Automation-Admin-Key": "p63-admin-secret", "X-Automation-Role": "viewer"},
    )
    assert r_ind.status_code == 200
    assert "Not available" in str(r_ind.json()["missing_information_gaps"]) or len(r_ind.json()["missing_information_gaps"]) >= 1

    r_ind_pdf = client.get(
        f"/api/v1/automation/executions/{execution.id}/reports/projects/{p_new.id}/pdf",
        headers=n8n_hdrs,
    )
    assert r_ind_pdf.status_code == 200
    assert r_ind_pdf.headers["content-type"] == "application/pdf"
    assert r_ind_pdf.content.startswith(b"%PDF-1.4")
    assert "OMR Elevated Transit Connector Phase II" in _decode_pdf_text(r_ind_pdf.content)

    # Consolidated report covers all 12 locations, categories, conflicts & sources
    r_cons = client.get(
        f"/api/v1/automation/executions/{execution.id}/reports/consolidated",
        headers=n8n_hdrs,
    )
    assert r_cons.status_code == 200
    cons_data = r_cons.json()
    payload = cons_data["report_payload"]
    assert len(payload["monitored_locations_12"]) == 12
    assert len(payload["newly_discovered_projects"]) == 1
    assert len(payload["updated_projects"]) == 1
    assert len(payload["status_changes"]) == 1
    assert cons_data["conflicts_count"] >= 1
    assert any("chennaimetrorail.org" in s["url"] for s in payload["source_references"])

    r_cons_pdf = client.get(
        f"/api/v1/automation/executions/{execution.id}/reports/consolidated/pdf",
        headers=n8n_hdrs,
    )
    assert r_cons_pdf.status_code == 200
    assert r_cons_pdf.content.startswith(b"%PDF-1.4")
    cons_pdf_txt = _decode_pdf_text(r_cons_pdf.content)
    assert "Important Monitored Chennai Corridors" in cons_pdf_txt
    assert "Sriperumbudur Bypass Logistics Interchange" in cons_pdf_txt

    # Re-running report generation for same execution is idempotent (no v3 created!)
    r_dup = client.post(
        f"/api/v1/automation/executions/{execution.id}/reports/generate",
        json={"use_ai": False},
        headers=admin_hdrs,
    )
    assert r_dup.status_code == 200
    assert len(
        db.scalars(select(AIAnalysis).where(AIAnalysis.project_id == p_upd.id)).all()
    ) == 2

    # Unchanged content across a NEW execution skips creating duplicate AIAnalysis version!
    exec2, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="p63-seed-exec-unchanged-2",
        queued_for_execution=True,
        settings=cfg,
    )
    exec2.research_run_id = execution.research_run_id
    exec2.status = AutomationExecutionStatus.COMPLETED.value
    db.commit()

    r_unchanged = client.post(
        f"/api/v1/automation/executions/{exec2.id}/reports/generate",
        json={"use_ai": False},
        headers=admin_hdrs,
    )
    assert r_unchanged.status_code == 200
    assert r_unchanged.json()["reports_skipped_unchanged_count"] == 2
    assert r_unchanged.json()["reports_generated_count"] == 0
    # Still only 2 versions on p_upd (no redundant v3)
    assert len(
        db.scalars(select(AIAnalysis).where(AIAnalysis.project_id == p_upd.id)).all()
    ) == 2

    # Confirm email_delivery remained cleanly skipped when SMTP_ENABLED=false (no emails sent)
    status_res = client.get("/api/v1/automation/status").json()
    steps = {s["step_name"]: s["status"] for s in status_res["latest_execution"]["steps"]}
    assert steps[AutomationStage.EMAIL_DELIVERY.value] == AutomationStepStatus.SKIPPED.value


def test_partial_report_failure_safe_retry_and_cancellation(phase63_env):
    client, db, cfg, locs, _ = phase63_env
    execution, p_new, p_upd = _seed_execution_with_projects(db, locs, cfg)
    admin_hdrs = {"X-Automation-Admin-Key": "p63-admin-secret", "X-Automation-Role": "admin"}

    # Simulate failure ONLY on p_upd; p_new must be preserved!
    orch = AutomationReportOrchestrator(settings=cfg)
    partial_exec = orch.generate_reports_for_execution(
        db,
        execution_id=execution.id,
        use_ai=False,
        fail_project_ids={p_upd.id},
    )
    assert partial_exec.status == AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value
    links_by_pid = {lnk.project_id: lnk for lnk in partial_exec.project_report_links}
    assert links_by_pid[p_new.id].report_status == "generated"
    assert links_by_pid[p_upd.id].report_status == "failed"
    assert "Simulated report generation failure" in (links_by_pid[p_upd.id].error_message or "")

    # Retry failed reports via API -> heals ONLY p_upd without duplicating p_new
    r_retry = client.post(
        f"/api/v1/automation/executions/{execution.id}/reports/retry",
        json={"use_ai": False},
        headers=admin_hdrs,
    )
    assert r_retry.status_code == 200
    retry_data = r_retry.json()
    assert retry_data["reports_generated_count"] == 2
    assert retry_data["reports_failed_count"] == 0
    assert retry_data["execution_status"] == AutomationExecutionStatus.COMPLETED.value
    assert len(
        db.scalars(
            select(AutomationProjectReportLink).where(
                AutomationProjectReportLink.execution_id == execution.id
            )
        ).all()
    ) == 2

    # Cancelled execution rejects report generation cleanly (409 Conflict)
    exec_cancel, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="p63-cancel-exec",
        queued_for_execution=True,
        settings=cfg,
    )
    client.post(f"/api/v1/automation/executions/{exec_cancel.id}/cancel", headers=admin_hdrs)
    r_cgen = client.post(
        f"/api/v1/automation/executions/{exec_cancel.id}/reports/generate",
        headers=admin_hdrs,
    )
    assert r_cgen.status_code == 409


def test_end_to_end_cycle_research_to_reports_with_mocked_astra_and_budget(phase63_env, monkeypatch):
    client, db, cfg, locs, _ = phase63_env
    cfg.openai_input_cost_per_1m_usd = 2.0
    cfg.openai_output_cost_per_1m_usd = 8.0
    cfg.openai_web_search_cost_per_call_usd = 0.01
    cfg.automation_usd_to_inr_rate = 85.0
    schedule = get_or_init_schedule(db, settings=cfg)
    schedule.usd_to_inr_rate = Decimal("85.0")
    db.commit()

    from app.services.automation.single_request_engine import (
        SingleRequestProjectItem,
        SingleRequestResearchResult,
    )
    from app.services.research.openai_client import (
        CitedSource,
        OpenAIResponsesClient,
        StructuredWebResponse,
    )

    calls = {"count": 0}

    def mocked_run_web_search(self, **kwargs):
        calls["count"] += 1
        return StructuredWebResponse(
            parsed=SingleRequestResearchResult(
                projects=[
                    SingleRequestProjectItem(
                        project_name="Guduvanchery Water Supply Trunk Main",
                        category="Water Supply & Infrastructure",
                        announcing_authority="TWAD Board",
                        project_status="ongoing",
                        estimated_project_cost="₹210 crore",
                        exact_location="Guduvanchery",
                        official_source_url="https://twadboard.tn.gov.in/guduvanchery-trunk",
                        source_title="TWAD Board Guduvanchery Trunk Main",
                        direct_impact_locations=["Guduvanchery"],
                    )
                ],
                coverage_completeness="partial",
            ),
            citations=[CitedSource(url="https://twadboard.tn.gov.in/guduvanchery-trunk")],
            model="gpt-6.2-astra",
            input_tokens=900,
            output_tokens=300,
            total_tokens=1200,
            web_search_calls=2,
        )

    monkeypatch.setattr(OpenAIResponsesClient, "run_structured_web_search", mocked_run_web_search)

    r_cycle = client.post(
        "/api/v1/automation/n8n/schedule-trigger",
        json={
            "idempotency_key": "p63-e2e-cycle-1",
            "execute_research": True,
            "generate_reports": True,
            "use_ai_reports": False,
            "include_existing_updates": False,
            "background": False,
        },
        headers={"X-N8N-Webhook-Secret": "p63-n8n-secret"},
    )
    assert r_cycle.status_code == 202
    assert calls["count"] == 1
    ex = r_cycle.json()["execution"]
    assert ex["status"] == AutomationExecutionStatus.COMPLETED.value
    assert ex["astra_requests_used"] == 1
    assert ex["projects_created"] == 1
    assert ex["reports_generated"] == 1
    assert ex["consolidated_report_pdf_path"] is not None
    assert Decimal(str(ex["total_tokens"])) == Decimal("1200")
