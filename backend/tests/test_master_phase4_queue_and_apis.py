"""Master Task Phase 4 mocked tests: Deep Research API, durable bulk queue, retry, recovery, Control Centre & n8n auth."""

import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.seed import seed_default_locations
from app.db.session import get_db
from app.main import create_app
from app.models import (
    BulkResearchJob,
    BulkResearchJobItem,
    InfrastructureProject,
    ResearchRun,
)
from app.models.enums import (
    BulkFilterMode,
    BulkJobItemStatus,
    BulkJobStatus,
    InfrastructureCategory,
    ProjectStatus,
    ResearchRunStatus,
    RunScope,
    TriggerType,
    VerificationStatus,
)
from app.services.intelligence.report_generator import (
    AdaptiveAIReportOutput,
    DynamicSectionOutput,
)
from app.services.research.bulk_queue_service import BulkResearchQueueService
from app.services.research.deep_research_agent import (
    DeepResearchExtractionResult,
    RawDiscoveredSource,
    RawExtractedClaim,
    UpdatedProjectMetadata,
)
from app.services.research.openai_client import (
    CitedSource,
    OpenAIResearchError,
    StructuredWebResponse,
)

N8N_SECRET = "phase4-n8n-secret-xyz"


@pytest.fixture()
def phase4_env(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    with TestingSession() as db:
        seed_default_locations(db)
        db.add_all(
            [
                InfrastructureProject(
                    project_name="OMR Metro Elevated Extension",
                    normalized_name="omr metro elevated extension",
                    category=InfrastructureCategory.METRO_RAIL.value,
                    status=ProjectStatus.ONGOING.value,
                    verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
                    dedup_fingerprint="fp_p4_1",
                    primary_location="OMR",
                ),
                InfrastructureProject(
                    project_name="Poonamallee Grade Separator",
                    normalized_name="poonamallee grade separator",
                    category=InfrastructureCategory.ROAD_FLYOVER.value,
                    status=ProjectStatus.NEW.value,
                    verification_status=VerificationStatus.UNVERIFIED.value,
                    dedup_fingerprint="fp_p4_2",
                    primary_location="Poonamallee",
                ),
                InfrastructureProject(
                    project_name="Sriperumbudur Water Augmentation",
                    normalized_name="sriperumbudur water augmentation",
                    category=InfrastructureCategory.WATER_INFRASTRUCTURE.value,
                    status=ProjectStatus.PROPOSED.value,
                    verification_status=VerificationStatus.VERIFIED.value,
                    dedup_fingerprint="fp_p4_3",
                    estimated_cost="Rs 640 crore",
                    expected_completion_date="2028",
                    description="Regional pipeline expansion.",
                    completeness_score=0.90,
                    deep_research_count=1,
                    last_deep_research_at=datetime.now(timezone.utc) - timedelta(days=20),
                    primary_location="Sriperumbudur",
                ),
            ]
        )
        db.commit()

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    test_settings = Settings(
        openai_api_key="sk-phase4-test-secret",
        openai_model="gpt-6.2-astra",
        n8n_webhook_secret=N8N_SECRET,
        automation_admin_api_key="phase4-admin-secret",
        single_request_research_enabled=False,
        deep_research_max_concurrent=2,
        bulk_research_default_max_projects=10,
        bulk_research_item_max_attempts=3,
        bulk_research_stale_seconds=120,
    )

    monkeypatch.setattr(
        "app.services.research.deep_research_orchestrator.SessionLocal", TestingSession
    )
    monkeypatch.setattr("app.api.routes.research.SessionLocal", TestingSession)

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings
    client = TestClient(app)

    yield client, TestingSession, test_settings, app

    app.dependency_overrides.clear()
    engine.dispose()


def _make_stub_openai_factory(
    *,
    fail_project_substrings: dict[str, OpenAIResearchError] | None = None,
    transient_once_for: set[str] | None = None,
    sleep_seconds: float = 0.0,
    tracker: dict | None = None,
):
    seen_transient: set[str] = set()
    lock = threading.Lock()

    class StubClient:
        def run_structured_web_search(self, **kwargs):
            schema = kwargs["response_schema"]
            prompt = kwargs["user_prompt"]

            if sleep_seconds > 0 and schema is DeepResearchExtractionResult:
                with lock:
                    if tracker is not None:
                        tracker["active"] += 1
                        tracker["peak"] = max(tracker["peak"], tracker["active"])
                try:
                    time.sleep(sleep_seconds)
                finally:
                    with lock:
                        if tracker is not None:
                            tracker["active"] -= 1

            if schema is DeepResearchExtractionResult:
                for substr, err in (fail_project_substrings or {}).items():
                    if substr in prompt:
                        raise err
                for substr in (transient_once_for or set()):
                    if substr in prompt:
                        with lock:
                            if substr not in seen_transient:
                                seen_transient.add(substr)
                                raise OpenAIResearchError("Rate limited", status_code=429)

                return StructuredWebResponse(
                    parsed=DeepResearchExtractionResult(
                        research_queries_executed=["Dynamic Astra Chennai query"],
                        updated_metadata=UpdatedProjectMetadata(
                            estimated_cost="Rs 1,850 crore",
                            expected_completion_date="2028-09",
                        ),
                        discovered_sources=[
                            RawDiscoveredSource(
                                source_title="Official TN Infrastructure Release",
                                source_url="https://tn.gov.in/phase4-official-update",
                                source_organization="Government of Tamil Nadu",
                            )
                        ],
                        extracted_claims=[
                            RawExtractedClaim(
                                claim_category="tender",
                                claim_text="Package tender invited for corridor works.",
                                source_url="https://tn.gov.in/phase4-official-update",
                                source_organization="Government of Tamil Nadu",
                                is_verified_claim=True,
                            )
                        ],
                    ),
                    citations=[CitedSource(url="https://tn.gov.in/phase4-official-update")],
                    model="gpt-6.2-astra",
                    input_tokens=900,
                    output_tokens=300,
                    total_tokens=1200,
                )

            return StructuredWebResponse(
                parsed=AdaptiveAIReportOutput(
                    report_title="Phase 4 Dynamic Adaptive Report",
                    narrative_sections=[
                        DynamicSectionOutput(
                            key="executive_summary",
                            title="Executive Summary",
                            content="Dynamic deep research completed with TN official source verification.",
                        )
                    ],
                ),
                model="gpt-6.2-astra",
                input_tokens=600,
                output_tokens=200,
                total_tokens=800,
            )

    return lambda *a, **kw: StubClient()


def test_individual_deep_research_api_idempotency_and_concurrency_lock(phase4_env, monkeypatch):
    client, TestingSession, test_settings, _ = phase4_env
    factory = _make_stub_openai_factory()
    monkeypatch.setattr("app.services.research.deep_research_orchestrator.OpenAIResponsesClient", factory)

    # 0. Unauthenticated request is rejected (Phase 8 Security Hardening A)
    assert client.post("/api/v1/projects/1/deep-research", json={}).status_code == 401
    admin_headers = {"X-Automation-Admin-Key": test_settings.automation_admin_api_key}

    # 1. Missing project -> 404
    assert (
        client.post("/api/v1/projects/9999/deep-research", json={}, headers=admin_headers).status_code
        == 404
    )

    # 2. Successful synchronous deep research + report versioning + token ledger
    res = client.post(
        "/api/v1/projects/1/deep-research",
        json={"background": False, "idempotency_key": "proj1-cycle-a"},
        headers=admin_headers,
    )
    assert res.status_code == 202
    body = res.json()
    assert body["project_id"] == 1
    assert body["report_id"] is not None
    assert body["run"]["status"] == ResearchRunStatus.COMPLETED.value
    assert body["run"]["run_scope"] == RunScope.PROJECT_DEEP_RESEARCH.value
    assert body["run"]["total_tokens"] == 2000  # 1200 deep + 800 report
    assert body["run"]["estimated_cost_usd"] is None  # No fake price when rate=0

    # 3. Idempotent repeat returns exact same run without re-executing
    dup = client.post(
        "/api/v1/projects/1/deep-research",
        json={"background": False, "idempotency_key": "proj1-cycle-a"},
        headers=admin_headers,
    )
    assert dup.status_code == 202
    assert dup.json()["run"]["id"] == body["run"]["id"]

    # 4. Concurrent lock rejects overlapping running execution unless allow_concurrent=True
    with TestingSession() as db:
        db.add(
            ResearchRun(
                run_scope=RunScope.PROJECT_DEEP_RESEARCH.value,
                target_project_id=2,
                status=ResearchRunStatus.RUNNING.value,
                started_at=datetime.now(timezone.utc),
            )
        )
        db.commit()

    locked = client.post(
        "/api/v1/projects/2/deep-research",
        json={"background": False},
        headers=admin_headers,
    )
    assert locked.status_code == 409


def test_bulk_queue_creation_retries_partial_failure_and_token_budget(phase4_env):
    _, TestingSession, test_settings, _ = phase4_env

    factory = _make_stub_openai_factory(
        fail_project_substrings={
            "Sriperumbudur Water Augmentation": OpenAIResearchError("Bad request", status_code=400),
        },
        transient_once_for={"Poonamallee Grade Separator"},
    )
    svc = BulkResearchQueueService(
        session_factory=TestingSession,
        settings=test_settings,
        openai_client_factory=factory,
    )

    with TestingSession() as db:
        job = svc.create_bulk_job(
            db,
            filter_mode=BulkFilterMode.ALL,
            concurrency_limit=5,  # Clamped down to settings.deep_research_max_concurrent (2)
            max_projects_cap=10,
            idempotency_key="bulk-cycle-1",
        )
        assert job.concurrency_limit == 2
        assert job.total_projects == 3
        assert len(job.items) == 3

        # Idempotent create returns existing job
        dup_job = svc.create_bulk_job(db, idempotency_key="bulk-cycle-1")
        assert dup_job.id == job.id

    # Pass 1 (single-threaded safety for StaticPool sqlite): Project 1 succeeds,
    # Project 2 gets 429 retry_scheduled, Project 3 permanently fails (400)
    with TestingSession() as db:
        j = db.get(BulkResearchJob, job.id)
        j.concurrency_limit = 1
        db.commit()

    res1 = svc.process_bulk_job(job.id, wait_for_retry=False)
    assert res1.completed_projects == 1
    assert res1.failed_projects == 1
    assert res1.status == BulkJobStatus.RUNNING.value  # Project 2 waiting for retry

    # Fast-forward retry window and complete Project 2
    with TestingSession() as db:
        item2 = db.scalar(
            db.query(BulkResearchJobItem)
            .filter_by(bulk_job_id=job.id, project_id=2)
            .statement
        )
        assert item2.status == BulkJobItemStatus.RETRY_SCHEDULED.value
        assert item2.attempt_count == 1
        item2.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()

    res2 = svc.process_bulk_job(job.id, wait_for_retry=False)
    assert res2.status == BulkJobStatus.COMPLETED_WITH_ERRORS.value
    assert res2.completed_projects == 2
    assert res2.failed_projects == 1
    assert res2.total_tokens == 4000

    # Token budget guard skips remaining items cleanly (use fresh clean factory)
    clean_svc = BulkResearchQueueService(
        session_factory=TestingSession,
        settings=test_settings,
        openai_client_factory=_make_stub_openai_factory(),
    )
    with TestingSession() as db:
        budget_job = clean_svc.create_bulk_job(
            db,
            filter_mode=BulkFilterMode.ALL,
            concurrency_limit=1,
            max_total_tokens=1500,  # Exceeded after 1st project (2000 tokens)
        )
    budget_res = clean_svc.process_bulk_job(budget_job.id, wait_for_retry=False)
    assert budget_res.completed_projects == 1
    assert budget_res.skipped_projects == 2
    assert budget_res.status == BulkJobStatus.COMPLETED_WITH_ERRORS.value


def test_bulk_worker_restart_recovery_and_concurrency_cap(tmp_path):
    """Verify recovery of abandoned processing items after restart and strict <=2 concurrency."""
    db_file = tmp_path / "phase4_threaded.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    with TestingSession() as db:
        seed_default_locations(db)
        for i in range(1, 5):
            db.add(
                InfrastructureProject(
                    project_name=f"Corridor Highway Package {i}",
                    normalized_name=f"corridor highway package {i}",
                    category=InfrastructureCategory.HIGHWAY.value,
                    status=ProjectStatus.ONGOING.value,
                    verification_status=VerificationStatus.UNVERIFIED.value,
                    dedup_fingerprint=f"fp_conc_{i}",
                    primary_location="OMR",
                )
            )
        db.commit()

        # Simulate interrupted job abandoned 10 minutes ago
        stale_ts = datetime.now(timezone.utc) - timedelta(minutes=10)
        abandoned_run = ResearchRun(
            run_scope=RunScope.BULK_REFRESH.value,
            target_project_id=2,
            status=ResearchRunStatus.RUNNING.value,
            started_at=stale_ts,
        )
        db.add(abandoned_run)
        db.flush()

        crashed_job = BulkResearchJob(
            trigger_type=TriggerType.N8N_WEBHOOK.value,
            filter_mode=BulkFilterMode.ALL.value,
            status=BulkJobStatus.RUNNING.value,
            concurrency_limit=2,
            total_projects=2,
            completed_projects=1,
            heartbeat_at=stale_ts,
            started_at=stale_ts,
        )
        db.add(crashed_job)
        db.flush()
        db.add_all(
            [
                BulkResearchJobItem(
                    bulk_job_id=crashed_job.id,
                    project_id=1,
                    status=BulkJobItemStatus.COMPLETED.value,
                    attempt_count=1,
                ),
                BulkResearchJobItem(
                    bulk_job_id=crashed_job.id,
                    project_id=2,
                    research_run_id=abandoned_run.id,
                    status=BulkJobItemStatus.PROCESSING.value,
                    attempt_count=1,
                ),
            ]
        )
        db.commit()
        crashed_id = crashed_job.id

    tracker = {"active": 0, "peak": 0}
    settings = Settings(
        openai_api_key="sk-test",
        deep_research_max_concurrent=2,
        bulk_research_stale_seconds=60,
    )
    svc = BulkResearchQueueService(
        session_factory=TestingSession,
        settings=settings,
        openai_client_factory=_make_stub_openai_factory(sleep_seconds=0.05, tracker=tracker),
    )

    # 1. Recover interrupted job & stale run
    rec = svc.recover_interrupted_jobs(auto_resume=False)
    assert rec == {"recovered_jobs": 1, "recovered_items": 1, "recovered_runs": 1}

    resumed = svc.process_bulk_job(crashed_id, wait_for_retry=False)
    assert resumed.status == BulkJobStatus.COMPLETED.value
    assert resumed.completed_projects == 2  # Item 1 stayed completed, Item 2 recovered and completed

    # 2. Multi-threaded concurrency bound (<= 2) across 4 projects on WAL SQLite file
    with TestingSession() as db:
        conc_job = svc.create_bulk_job(
            db,
            filter_mode=BulkFilterMode.ALL,
            concurrency_limit=2,
            max_projects_cap=4,
        )
    done_job = svc.process_bulk_job(conc_job.id, wait_for_retry=False)
    assert done_job.status == BulkJobStatus.COMPLETED.value
    assert done_job.completed_projects == 4
    assert 1 <= tracker["peak"] <= 2
    engine.dispose()


def test_control_centre_pause_cancel_and_secure_n8n_endpoints(phase4_env, monkeypatch):
    client, TestingSession, _, app = phase4_env
    factory = _make_stub_openai_factory()
    monkeypatch.setattr("app.services.research.deep_research_orchestrator.OpenAIResponsesClient", factory)

    # 1. Unauthorized n8n requests rejected strictly without leaking secret
    assert client.post("/api/v1/research/n8n/bulk", json={}).status_code == 401
    wrong = client.post(
        "/api/v1/research/n8n/bulk",
        json={},
        headers={"X-N8N-Webhook-Secret": "bad-secret"},
    )
    assert wrong.status_code == 401
    assert N8N_SECRET not in wrong.text

    # 2. Valid n8n individual deep research & bulk job lifecycle
    headers = {"X-N8N-Webhook-Secret": N8N_SECRET}
    n8n_single = client.post(
        "/api/v1/research/n8n/projects/1/deep-research",
        json={"background": False, "idempotency_key": "n8n-p1"},
        headers=headers,
    )
    assert n8n_single.status_code == 202
    assert n8n_single.json()["run"]["status"] == ResearchRunStatus.COMPLETED.value

    # Pause & cancel queue test
    created_bulk = client.post(
        "/api/v1/research/n8n/bulk",
        json={
            "filter_mode": "incomplete_info",
            "max_projects_cap": 5,
            "start_immediately": False,
            "idempotency_key": "n8n-bulk-1",
        },
        headers=headers,
    )
    assert created_bulk.status_code == 202
    job_id = created_bulk.json()["id"]

    paused = client.post(f"/api/v1/research/bulk/{job_id}/pause")
    assert paused.status_code == 200
    assert paused.json()["status"] == BulkJobStatus.PAUSED.value

    cancelled = client.post(f"/api/v1/research/bulk/{job_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == BulkJobStatus.CANCELLED.value

    # 3. Control Centre KPIs & n8n report summary
    cc = client.get("/api/v1/research/control-centre")
    assert cc.status_code == 200
    cc_data = cc.json()
    assert cc_data["total_projects"] == 3
    assert cc_data["projects_researched"] == 2
    assert cc_data["total_research_runs"] == 1
    assert cc_data["total_tokens"] == 2000
    assert cc_data["estimated_cost_usd"] is None
    assert cc_data["schedule_active_verified"] is False
    assert len(cc_data["location_coverage"]) == 12
    assert N8N_SECRET not in cc.text

    rep_summary = client.get("/api/v1/research/n8n/reports/summary", headers=headers)
    assert rep_summary.status_code == 200
    assert rep_summary.json()["reports_count"] >= 1
    assert "/pdf" in rep_summary.json()["reports"][0]["pdf_download_path"]

    # 4. Unconfigured N8N_WEBHOOK_SECRET fails closed with 503
    app.dependency_overrides[get_settings] = lambda: Settings(n8n_webhook_secret="")
    assert (
        client.post("/api/v1/research/n8n/bulk", json={}, headers=headers).status_code == 503
    )
