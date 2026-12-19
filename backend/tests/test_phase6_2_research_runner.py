"""Offline mocked tests for Phase 6.2 Automatic Infrastructure Research Runner (zero paid API calls)."""

from datetime import datetime, timedelta, timezone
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
from app.models.automation import (
    ApiBudgetUsageLog,
)
from app.models.enums import (
    AutomationExecutionStatus,
    AutomationStage,
    AutomationStepStatus,
    AutomationTriggerSource,
    BudgetRequestStatus,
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
from app.models.research_engine import BulkResearchJob, ProjectEvidenceClaim
from app.services.automation.orchestration_service import (
    get_or_init_schedule,
    trigger_automation_execution,
)
from app.services.automation.research_runner import (
    AutomationResearchRunner,
    build_research_plan,
)
from app.services.intelligence.deduplication import compute_dedup_fingerprint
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
from app.services.research.web_research_agent import (
    RawDiscoveredProject,
    WebResearchBatchResult,
)


@pytest.fixture()
def phase62_env(monkeypatch):
    def _block_openai(*args, **kwargs):
        raise AssertionError("Real openai.OpenAI client instantiated during Phase 6.2 mocked test!")

    monkeypatch.setattr("openai.OpenAI", _block_openai)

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
        openai_api_key="sk-offline-mock-key",
        openai_model="gpt-6.2-astra",
        openai_input_cost_per_1m_usd=2.0,
        openai_output_cost_per_1m_usd=8.0,
        n8n_webhook_secret="phase62-n8n-secret",
        automation_admin_api_key="phase62-admin-secret",
        automation_enabled=True,
        automation_monthly_budget_usd=50.0,
        automation_monthly_budget_inr=4250.0,
        automation_usd_to_inr_rate=85.0,
        automation_execution_budget_usd=10.0,
    )

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: cfg
    client = TestClient(app)

    yield client, db, cfg
    db.close()


class _FakeOpenAIClient:
    """Deterministic mocked OpenAIResponsesClient verifying prompt, schema & allow_retries=False."""

    def __init__(self, handler):
        self.handler = handler
        self.calls: list[dict] = []

    def run_structured_web_search(
        self,
        *,
        instructions: str,
        user_prompt: str,
        response_schema,
        enable_web_search: bool = True,
        max_output_tokens=None,
        max_tool_calls=None,
        allow_retries: bool = True,
    ) -> StructuredWebResponse:
        call_info = {
            "schema": response_schema.__name__,
            "prompt": user_prompt,
            "allow_retries": allow_retries,
            "enable_web_search": enable_web_search,
        }
        self.calls.append(call_info)
        return self.handler(call_info, response_schema)


def _seed_existing_project(
    db,
    *,
    name: str = "Guduvanchery–Chengalpattu fourth railway line",
    category: str = InfrastructureCategory.RAILWAY.value,
    status: str = ProjectStatus.PROPOSED.value,
    verification: str = VerificationStatus.VERIFIED.value,
    cost: str | None = "₹757 crore",
    source_url: str = "https://sr.indianrailways.gov.in/view_detail.jsp?id=101",
    last_deep_at=None,
) -> InfrastructureProject:
    proj = InfrastructureProject(
        project_name=name,
        normalized_name=name.lower(),
        category=category,
        announcing_authority="Southern Railway",
        normalized_authority="southern railway",
        status=status,
        estimated_cost=cost,
        primary_location="Guduvanchery to Chengalpattu",
        district="Chengalpattu",
        verification_status=verification,
        dedup_fingerprint=compute_dedup_fingerprint(
            name,
            "Southern Railway",
            "Guduvanchery to Chengalpattu",
            None,
        ),
        last_deep_research_at=last_deep_at,
    )
    db.add(proj)
    db.flush()
    db.add(
        InfrastructureSource(
            project_id=proj.id,
            source_title="Southern Railway Notification",
            source_url=source_url,
            source_domain="sr.indianrailways.gov.in",
            source_type="government",
            is_official=True,
            verification_status=VerificationStatus.VERIFIED.value,
        )
    )
    db.commit()
    db.refresh(proj)
    return proj


def test_research_plan_covers_all_12_locations_and_categories(phase62_env):
    client, db, cfg = phase62_env
    _seed_existing_project(db)

    # API GET /research-plan executes cleanly with zero Astra calls
    resp = client.get("/api/v1/automation/research-plan")
    assert resp.status_code == 200
    data = resp.json()

    expected_locations = {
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
    }
    assert set(data["monitored_locations"]) == expected_locations
    assert len(data["categories"]) >= 12
    assert len(data["discovery_batches"]) == 3
    covered_in_batches = {loc for b in data["discovery_batches"] for loc in b["locations"]}
    assert covered_in_batches == expected_locations
    assert len(data["existing_project_targets"]) == 1
    assert data["estimated_paid_operations"] == 4


def test_full_cycle_discovery_validation_dedup_conflicts_and_existing_update(phase62_env):
    client, db, cfg = phase62_env
    existing_proj = _seed_existing_project(
        db,
        name="Tambaram–Chengalpattu Elevated Road",
        category=InfrastructureCategory.HIGHWAY.value,
        status=ProjectStatus.PROPOSED.value,
        verification=VerificationStatus.PARTIALLY_VERIFIED.value,
        cost="₹1,100 crore",
        source_url="https://www.thehindu.com/news/cities/chennai/tambaram-elevated.ece",
    )

    def fake_handler(call_info, schema):
        if schema is WebResearchBatchResult:
            prompt = call_info["prompt"]
            if "Chengalpattu" in prompt:
                return StructuredWebResponse(
                    parsed=WebResearchBatchResult(
                        projects=[
                            # 1. Valid NEW project backed by official NHAI source
                            RawDiscoveredProject(
                                project_name="Oragadam–Sriperumbudur Industrial Spine Widening",
                                category="National & State Highway",
                                announcing_authority="NHAI",
                                announcement_date="2026-10-12",
                                status="ongoing",
                                estimated_cost="₹820 crore",
                                relevant_location="Oragadam and Sriperumbudur",
                                district="Kancheepuram",
                                source_title="NHAI Corridor Sanctions",
                                source_url="https://nhai.gov.in/oragadam-sriperumbudur-sanction.pdf",
                                is_verified_source=True,
                            ),
                            # 2. Valid NEW project backed only by single news -> must stay PARTIALLY_VERIFIED (NOT verified!)
                            RawDiscoveredProject(
                                project_name="Porur Grade Separator Feeder Link",
                                category="Road Expansion & Flyover",
                                announcing_authority="Tamil Nadu Highways Department",
                                status="proposed",
                                relevant_location="Porur and Kattupakkam",
                                district="Chennai",
                                source_title="DT Next Flyover Note",
                                source_url="https://www.dtnext.in/porur-feeder-link",
                                is_verified_source=False,
                            ),
                            # 3. Conflicting update against existing_proj (distinct URL & conflicting budget)
                            RawDiscoveredProject(
                                project_name="Tambaram–Chengalpattu Elevated Road",
                                category="National & State Highway",
                                announcing_authority="MoRTH",
                                status="ongoing",
                                estimated_cost="₹1,450 crore",
                                relevant_location="Tambaram to Chengalpattu",
                                district="Chengalpattu",
                                source_title="MoRTH Revised Cost Note",
                                source_url="https://morth.nic.in/tambaram-chengalpattu-revised.pdf",
                                is_verified_source=True,
                            ),
                            # 4. Placeholder invalid URL -> rejected cleanly in validation stage
                            RawDiscoveredProject(
                                project_name="Fake Example Bypass",
                                category="National & State Highway",
                                status="proposed",
                                source_url="https://example.com/fake-bypass",
                            ),
                        ]
                    ),
                    citations=[
                        CitedSource(url="https://nhai.gov.in/oragadam-sriperumbudur-sanction.pdf"),
                        CitedSource(url="https://www.dtnext.in/porur-feeder-link"),
                        CitedSource(url="https://morth.nic.in/tambaram-chengalpattu-revised.pdf"),
                    ],
                    model="gpt-6.2-astra",
                    input_tokens=1000,
                    output_tokens=400,
                    total_tokens=1400,
                )
            # Batch 2 repeats Project #1 to test duplicate detection
            if "Oragadam" in prompt or "Poonamallee" in prompt:
                return StructuredWebResponse(
                    parsed=WebResearchBatchResult(
                        projects=[
                            RawDiscoveredProject(
                                project_name="Oragadam–Sriperumbudur Industrial Spine Widening",
                                category="National & State Highway",
                                announcing_authority="NHAI",
                                announcement_date="2026-10-12",
                                status="ongoing",
                                estimated_cost="₹820 crore",
                                relevant_location="Oragadam and Sriperumbudur",
                                district="Kancheepuram",
                                source_title="NHAI Corridor Sanctions",
                                source_url="https://nhai.gov.in/oragadam-sriperumbudur-sanction.pdf",
                                is_verified_source=True,
                            )
                        ]
                    ),
                    citations=[CitedSource(url="https://nhai.gov.in/oragadam-sriperumbudur-sanction.pdf")],
                    model="gpt-6.2-astra",
                    input_tokens=800,
                    output_tokens=200,
                    total_tokens=1000,
                )
            return StructuredWebResponse(
                parsed=WebResearchBatchResult(projects=[]),
                citations=[],
                model="gpt-6.2-astra",
                input_tokens=500,
                output_tokens=100,
                total_tokens=600,
            )

        # DeepProjectResearchAgent refresh for existing project
        return StructuredWebResponse(
            parsed=DeepResearchExtractionResult(
                research_queries_executed=["MoRTH Tambaram Chengalpattu tender 2026"],
                updated_metadata=UpdatedProjectMetadata(
                    expected_completion_date="2028-12",
                    description="Elevated corridor upgrade connecting Tambaram and Chengalpattu.",
                ),
                discovered_sources=[
                    RawDiscoveredSource(
                        source_title="PIB Press Note",
                        source_url="https://pib.gov.in/PressReleasePage.aspx?PRID=999001",
                        source_organization="PIB India",
                    )
                ],
                extracted_claims=[
                    RawExtractedClaim(
                        claim_category="timeline",
                        claim_text="Expected completion targeted by Dec 2028",
                        extracted_value="2028-12",
                        source_url="https://pib.gov.in/PressReleasePage.aspx?PRID=999001",
                        source_organization="PIB India",
                        is_verified_claim=True,
                    )
                ],
                missing_information_gaps=[],
            ),
            citations=[CitedSource(url="https://pib.gov.in/PressReleasePage.aspx?PRID=999001")],
            model="gpt-6.2-astra",
            input_tokens=1200,
            output_tokens=300,
            total_tokens=1500,
        )

    fake_client = _FakeOpenAIClient(fake_handler)
    schedule = get_or_init_schedule(db, settings=cfg)
    execution, dup, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.N8N_SCHEDULER,
        idempotency_key="cycle-62-full-1",
        queued_for_execution=True,
        settings=cfg,
    )
    assert dup is False

    runner = AutomationResearchRunner(
        settings=cfg,
        openai_client_factory=lambda: fake_client,
    )
    finished = runner.execute_plan_for_execution(
        db,
        execution=execution,
        schedule=schedule,
    )

    assert finished.status == AutomationExecutionStatus.COMPLETED.value
    # Guarantee no auto billable retries were requested
    assert all(c["allow_retries"] is False for c in fake_client.calls)
    assert finished.projects_created == 2
    assert finished.projects_updated >= 1
    assert finished.duplicates_skipped >= 1
    assert finished.total_tokens == 4500  # 1400 + 1000 + 600 + 1500
    assert finished.actual_cost_usd is not None
    assert finished.bulk_job_id is not None

    # Confirm NO Phase 6.3 reports or emails were generated
    assert finished.reports_generated == 0
    assert db.scalars(select(AIAnalysis)).all() == []
    steps_by_name = {s.step_name: s for s in finished.steps}
    assert steps_by_name[AutomationStage.REPORT_GENERATION.value].status == AutomationStepStatus.DEFERRED_NEXT_PHASE.value
    assert steps_by_name[AutomationStage.EMAIL_DELIVERY.value].status == AutomationStepStatus.DEFERRED_NEXT_PHASE.value

    # Confirm verification & conflict preservation rules
    oragadam_proj = db.scalar(
        select(InfrastructureProject).where(
            InfrastructureProject.project_name == "Oragadam–Sriperumbudur Industrial Spine Widening"
        )
    )
    porur_proj = db.scalar(
        select(InfrastructureProject).where(
            InfrastructureProject.project_name == "Porur Grade Separator Feeder Link"
        )
    )
    assert oragadam_proj is not None
    assert oragadam_proj.verification_status == VerificationStatus.VERIFIED.value
    assert porur_proj is not None
    assert porur_proj.verification_status == VerificationStatus.PARTIALLY_VERIFIED.value

    db.refresh(existing_proj)
    assert existing_proj.has_conflicting_claims is True
    conflicts = list(
        db.scalars(
            select(ProjectEvidenceClaim).where(
                ProjectEvidenceClaim.project_id == existing_proj.id,
                ProjectEvidenceClaim.is_conflicting.is_(True),
            )
        ).all()
    )
    assert len(conflicts) >= 2
    hist_rows = list(
        db.scalars(
            select(ProjectStatusHistory).where(ProjectStatusHistory.project_id == existing_proj.id)
        ).all()
    )
    assert len(hist_rows) >= 1
    assert db.get(BulkResearchJob, finished.bulk_job_id).status == "completed"


def test_budget_exhaustion_stops_subsequent_calls_and_preserves_partial_work(phase62_env):
    client, db, cfg = phase62_env
    # Tiny per-execution budget exhausted after 1 discovery batch ($0.01 USD)
    schedule = get_or_init_schedule(db, settings=cfg)
    schedule.per_execution_budget_usd = Decimal("0.0050")
    db.commit()

    def batch_handler(call_info, schema):
        return StructuredWebResponse(
            parsed=WebResearchBatchResult(
                projects=[
                    RawDiscoveredProject(
                        project_name="OMR Desalination Trunk Line",
                        category="Water Supply & Infrastructure",
                        announcing_authority="CMWSSB",
                        status="ongoing",
                        relevant_location="OMR",
                        source_url="https://cmwssb.tn.gov.in/omr-trunk-line",
                        is_verified_source=True,
                    )
                ]
            ),
            citations=[CitedSource(url="https://cmwssb.tn.gov.in/omr-trunk-line")],
            model="gpt-6.2-astra",
            input_tokens=2000,   # $0.004
            output_tokens=500,   # $0.004 -> total $0.008 >= $0.005 cap!
            total_tokens=2500,
        )

    fake_client = _FakeOpenAIClient(batch_handler)
    execution, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="cycle-budget-halt-1",
        queued_for_execution=True,
        settings=cfg,
    )

    finished = AutomationResearchRunner(
        settings=cfg,
        openai_client_factory=lambda: fake_client,
    ).execute_plan_for_execution(
        db,
        execution=execution,
        schedule=schedule,
        include_existing_updates=True,
    )

    assert finished.status == AutomationExecutionStatus.BUDGET_EXHAUSTED.value
    assert finished.budget_exhausted is True
    # Only 1 batch ran before pre-flight guard blocked batch 2 & 3!
    assert len(fake_client.calls) == 1
    assert finished.projects_created == 1
    blocked_logs = list(
        db.scalars(
            select(ApiBudgetUsageLog).where(
                ApiBudgetUsageLog.request_status == BudgetRequestStatus.BLOCKED_BUDGET.value
            )
        ).all()
    )
    assert len(blocked_logs) >= 1


def test_failed_and_incomplete_responses_cancellation_timeout_and_rollback(phase62_env, monkeypatch):
    client, db, cfg = phase62_env
    proj1 = _seed_existing_project(db, name="Poonamallee Multi-Modal Junction", source_url="https://cmdachennai.gov.in/pmmj")

    def mixed_failure_handler(call_info, schema):
        if schema is WebResearchBatchResult:
            if "Chengalpattu" in call_info["prompt"]:
                raise OpenAIResearchError(
                    "Truncated JSON response",
                    status_code=502,
                    error_category="response_truncated",
                    input_tokens=900,
                    output_tokens=2200,
                    total_tokens=3100,
                    response_status="incomplete",
                    incomplete_reason="max_output_tokens",
                )
            return StructuredWebResponse(
                parsed=WebResearchBatchResult(
                    projects=[
                        RawDiscoveredProject(
                            project_name="Ambattur–Porur Link Canal",
                            category="Water Supply & Infrastructure",
                            announcing_authority="WRD TN",
                            status="proposed",
                            relevant_location="Porur",
                            source_url="https://tn.gov.in/wrd-ambattur-porur",
                            is_verified_source=True,
                        ),
                        RawDiscoveredProject(
                            project_name="Faulty Savepoint Candidate",
                            category="Other Infrastructure",
                            status="proposed",
                            relevant_location="OMR",
                            source_url="https://tn.gov.in/faulty-candidate",
                        ),
                    ]
                ),
                citations=[
                    CitedSource(url="https://tn.gov.in/wrd-ambattur-porur"),
                    CitedSource(url="https://tn.gov.in/faulty-candidate"),
                ],
                model="gpt-6.2-astra",
                input_tokens=600,
                output_tokens=200,
                total_tokens=800,
            )

        raise OpenAIResearchError("Upstream gateway timeout", status_code=504, error_category="timeout")

    fake_client = _FakeOpenAIClient(mixed_failure_handler)
    schedule = get_or_init_schedule(db, settings=cfg)
    execution, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="cycle-partial-fail-rollback",
        queued_for_execution=True,
        settings=cfg,
    )

    # Force a DB savepoint failure on ONLY the second discovery candidate to verify transaction isolation
    from app.services.intelligence.deduplication import ProjectPersistenceService

    orig_upsert = ProjectPersistenceService.upsert_project

    def flaky_upsert(self, db_sess, candidate, research_run_id=None):
        if candidate.project_name == "Faulty Savepoint Candidate":
            raise RuntimeError("Simulated constraint failure on candidate")
        return orig_upsert(self, db_sess, candidate, research_run_id=research_run_id)

    monkeypatch.setattr(ProjectPersistenceService, "upsert_project", flaky_upsert)

    finished = AutomationResearchRunner(
        settings=cfg,
        openai_client_factory=lambda: fake_client,
    ).execute_plan_for_execution(
        db,
        execution=execution,
        schedule=schedule,
        project_ids=[proj1.id],
    )

    assert finished.status == AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value
    # First valid candidate succeeded despite second candidate failing & rolling back!
    assert finished.projects_created == 1
    assert db.scalar(
        select(InfrastructureProject).where(
            InfrastructureProject.project_name == "Ambattur–Porur Link Canal"
        )
    ) is not None
    assert db.scalar(
        select(InfrastructureProject).where(
            InfrastructureProject.project_name == "Faulty Savepoint Candidate"
        )
    ) is None

    # Incomplete & failed token usage logged accurately + next_retry_at populated
    incomplete_logs = list(
        db.scalars(
            select(ApiBudgetUsageLog).where(
                ApiBudgetUsageLog.request_status == BudgetRequestStatus.INCOMPLETE.value
            )
        ).all()
    )
    assert len(incomplete_logs) == 1
    assert incomplete_logs[0].total_tokens == 3100
    assert finished.next_retry_at is not None

    # Cancellation & idempotency API test
    exec2, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="cycle-cancel-timeout",
        queued_for_execution=True,
        settings=cfg,
    )
    r_cancel = client.post(
        f"/api/v1/automation/executions/{exec2.id}/cancel",
        headers={"X-Automation-Admin-Key": "phase62-admin-secret", "X-Automation-Role": "admin"},
    )
    assert r_cancel.status_code == 200
    assert r_cancel.json()["status"] == AutomationExecutionStatus.CANCELLED.value

    # Re-triggering completed idempotency_key via n8n returns cached result without AI calls
    exec_dup, was_dup, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.N8N_SCHEDULER,
        idempotency_key="cycle-partial-fail-rollback",
        queued_for_execution=True,
        settings=cfg,
    )
    assert was_dup is True
    assert exec_dup.id == finished.id

    # Expired execution timeout halts runner immediately before dispatching paid calls
    exec_to, _, _, _ = trigger_automation_execution(
        db,
        trigger_source=AutomationTriggerSource.ADMIN_MANUAL,
        idempotency_key="cycle-expired-timeout",
        queued_for_execution=True,
        settings=cfg,
    )
    exec_to.started_at = datetime.now(timezone.utc) - timedelta(hours=2)
    exec_to.timeout_seconds = 60
    db.commit()

    calls_before = len(fake_client.calls)
    timed_out = AutomationResearchRunner(
        settings=cfg,
        openai_client_factory=lambda: fake_client,
    ).execute_plan_for_execution(db, execution=exec_to, schedule=schedule)
    assert timed_out.status == AutomationExecutionStatus.FAILED.value
    assert timed_out.error_category == "execution_timeout"
    assert len(fake_client.calls) == calls_before


def test_build_research_plan_api_respects_all_12_locations_no_api_call(phase62_env):
    _client, db, cfg = phase62_env
    plan = build_research_plan(db, settings=cfg)
    assert len(plan.monitored_locations) == 12
    assert len(plan.discovery_batches) == 3
    assert len(plan.categories) == 13
