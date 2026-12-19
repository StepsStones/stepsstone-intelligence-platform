"""Mocked tests for OpenAIResponsesClient (responses.create), truncation detection, usage capture & rollback."""

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.base import Base
from app.db.seed import seed_default_locations
from app.models import (
    AIAnalysis,
    InfrastructureProject,
    InfrastructureSource,
    ProjectEvidenceClaim,
    ProjectMedia,
    ResearchRun,
)
from app.models.enums import (
    InfrastructureCategory,
    ProjectStatus,
    ResearchRunStatus,
    RunScope,
    VerificationStatus,
)
from app.services.research.category_research_strategy import build_project_deep_research_prompt
from app.services.research.deep_research_agent import DeepResearchExtractionResult
from app.services.research.deep_research_orchestrator import execute_single_project_deep_research
from app.services.research.openai_client import OpenAIResearchError, OpenAIResponsesClient


@pytest.fixture()
def orchestrator_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = TestingSession()
    seed_default_locations(session)

    proj = InfrastructureProject(
        project_name="Guduvanchery–Chengalpattu fourth railway line",
        normalized_name="guduvanchery chengalpattu fourth railway line",
        category=InfrastructureCategory.RAILWAY.value,
        status=ProjectStatus.ONGOING.value,
        verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
        dedup_fingerprint="fp_rail_test_1",
        announcing_authority="Southern Railway",
        estimated_cost="Rs 273.25 crore",
        primary_location="Guduvanchery to Chengalpattu",
        district="Chengalpattu",
    )
    session.add(proj)
    session.flush()
    session.add(
        InfrastructureSource(
            project_id=proj.id,
            source_url="https://www.dtnext.in/railway-4th-line",
            source_domain="dtnext.in",
            source_type="news",
            is_official=False,
        )
    )
    session.commit()
    try:
        yield session, proj.id
    finally:
        session.close()
        engine.dispose()


def _make_raw_sdk(response_obj, *, call_counter: dict | None = None, captured: dict | None = None):
    class RawResponses:
        def create(self, **kwargs):
            if call_counter is not None:
                call_counter["count"] += 1
            if captured is not None:
                captured.update(kwargs)
            return response_obj

    return SimpleNamespace(responses=RawResponses())


def test_raw_responses_create_valid_json_extraction_and_text_format():
    valid_json = DeepResearchExtractionResult(
        research_queries_executed=["Southern Railway Guduvanchery Chengalpattu 4th line Package II"],
        missing_information_gaps=["Commissioning month unconfirmed"],
    ).model_dump_json()

    captured = {}
    calls = {"count": 0}
    raw_resp = SimpleNamespace(
        id="resp_valid_1",
        model="gpt-6.2-astra",
        status="completed",
        incomplete_details=None,
        usage=SimpleNamespace(input_tokens=3100, output_tokens=980, total_tokens=4080),
        output_text=valid_json,
        output=[
            SimpleNamespace(
                content=[
                    SimpleNamespace(
                        annotations=[
                            SimpleNamespace(
                                url="https://sr.indianrailways.gov.in/fourth-line-tender",
                                title="Southern Railway Tender Notice",
                            )
                        ]
                    )
                ]
            )
        ],
    )
    sdk = _make_raw_sdk(raw_resp, call_counter=calls, captured=captured)
    settings = Settings(openai_api_key="sk-test", openai_model="gpt-6.2-astra", openai_max_retries=0)
    client = OpenAIResponsesClient(settings=settings, client=sdk)

    res = client.run_structured_web_search(
        instructions="Investigate",
        user_prompt="Project context",
        response_schema=DeepResearchExtractionResult,
        enable_web_search=True,
        max_output_tokens=4500,
        max_tool_calls=2,
    )
    assert calls["count"] == 1
    assert captured["text"]["format"]["type"] == "json_schema"
    assert captured["text"]["format"]["strict"] is True
    assert captured["max_output_tokens"] == 4500
    assert captured["max_tool_calls"] == 2
    assert res.total_tokens == 4080
    assert res.response_status == "completed"
    assert isinstance(res.parsed, DeepResearchExtractionResult)
    assert len(res.citations) == 1


def test_incomplete_response_rejected_with_usage_and_no_retries():
    calls = {"count": 0}
    raw_resp = SimpleNamespace(
        id="resp_inc_1",
        model="gpt-6.2-astra",
        status="incomplete",
        incomplete_details=SimpleNamespace(reason="max_output_tokens"),
        usage=SimpleNamespace(input_tokens=4200, output_tokens=2200, total_tokens=6400),
        output_text='{"research_queries_executed": ["query"], "extracted_claims": [{"claim_text": "partial',
        output=[],
    )
    sdk = _make_raw_sdk(raw_resp, call_counter=calls)
    # Even if max_retries=3, incomplete response must NEVER trigger automatic retry
    client = OpenAIResponsesClient(
        settings=Settings(openai_api_key="sk-test", openai_model="gpt-6.2-astra", openai_max_retries=3),
        client=sdk,
    )

    with pytest.raises(OpenAIResearchError) as exc_info:
        client.run_structured_web_search(
            instructions="Investigate",
            user_prompt="Prompt",
            response_schema=DeepResearchExtractionResult,
        )

    assert calls["count"] == 1  # Zero automatic retries on incomplete output
    err = exc_info.value
    assert err.status_code == 502
    assert err.error_category == "response_truncated"
    assert err.incomplete_reason == "max_output_tokens"
    assert err.input_tokens == 4200
    assert err.output_tokens == 2200
    assert err.total_tokens == 6400


def test_truncated_and_invalid_json_preserve_usage_without_persisting_partial_data(orchestrator_db):
    db, pid = orchestrator_db
    calls = {"count": 0}
    raw_truncated = SimpleNamespace(
        id="resp_trunc_json",
        model="gpt-6.2-astra",
        status="completed",
        incomplete_details=None,
        usage=SimpleNamespace(input_tokens=3900, output_tokens=2200, total_tokens=6100),
        output_text='{\n  "research_queries_executed": ["test"],\n  "summary_of_new_findings": "Rs 273 crore for Package II and',
        output=[],
    )
    sdk = _make_raw_sdk(raw_truncated, call_counter=calls)
    settings = Settings(
        openai_api_key="sk-test-secret",
        openai_model="gpt-6.2-astra",
        openai_max_retries=0,
        deep_research_max_output_tokens=4500,
    )
    client = OpenAIResponsesClient(settings=settings, client=sdk)

    run = ResearchRun(
        run_scope=RunScope.PROJECT_DEEP_RESEARCH.value,
        target_project_id=pid,
        status=ResearchRunStatus.RUNNING.value,
        model_used="gpt-6.2-astra",
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    with pytest.raises(OpenAIResearchError) as exc_info:
        execute_single_project_deep_research(
            db,
            run=run,
            project_id=pid,
            max_total_tokens=10000,
            settings=settings,
            openai_client=client,
        )

    assert calls["count"] == 1
    assert exc_info.value.error_category == "truncated_json"

    # Run failed cleanly WITH token usage recorded, zero partial claims/media/reports written
    db.expire_all()
    failed_run = db.get(ResearchRun, run.id)
    assert failed_run.status == ResearchRunStatus.FAILED.value
    assert failed_run.error_category == "truncated_json"
    assert failed_run.input_tokens == 3900
    assert failed_run.output_tokens == 2200
    assert failed_run.total_tokens == 6100
    assert failed_run.estimated_cost_usd is None
    assert "sk-test-secret" not in (failed_run.error_message or "")

    assert db.query(ProjectEvidenceClaim).count() == 0
    assert db.query(ProjectMedia).count() == 0
    assert db.query(AIAnalysis).count() == 0
    proj = db.get(InfrastructureProject, pid)
    assert proj.estimated_cost == "Rs 273.25 crore"
    assert proj.deep_research_count == 0


def test_invalid_schema_json_and_missing_usage_handling():
    raw_bad = SimpleNamespace(
        id="resp_bad_schema",
        model="gpt-6.2-astra",
        status="completed",
        incomplete_details=None,
        usage=None,  # Missing usage information
        output_text='{"discovered_sources": "not-a-list"}',
        output=[],
    )
    sdk = _make_raw_sdk(raw_bad)
    client = OpenAIResponsesClient(
        settings=Settings(openai_api_key="sk-test", openai_model="gpt-6.2-astra"),
        client=sdk,
    )
    with pytest.raises(OpenAIResearchError) as exc_info:
        client.run_structured_web_search(
            instructions="Investigate",
            user_prompt="Prompt",
            response_schema=DeepResearchExtractionResult,
        )
    assert exc_info.value.error_category == "invalid_structured_json"
    assert exc_info.value.input_tokens is None
    assert exc_info.value.total_tokens is None


def test_prompt_constraints_and_4500_output_limit_within_10k_budget(orchestrator_db):
    db, pid = orchestrator_db
    proj = db.get(InfrastructureProject, pid)
    prompt, _, _ = build_project_deep_research_prompt(
        proj,
        existing_sources=proj.sources,
        existing_claims=[],
        monitored_location_names=["Guduvanchery", "Chengalpattu", "OMR"],
    )
    assert "AT MOST 5" in prompt
    assert "AT MOST 8" in prompt
    assert "Do NOT repeat stored facts" in prompt
    assert "omit unrelated corridors" in prompt

    # Verify orchestrator forwards max_output_tokens=4500 & skips 2nd AI call when deep call spends > 7000 tokens
    captured_calls: list[dict] = []
    valid_json = DeepResearchExtractionResult(
        research_queries_executed=["Southern Railway 4th line tender"],
    ).model_dump_json()

    class BudgetTrackingResponses:
        def create(self, **kwargs):
            captured_calls.append(kwargs)
            return SimpleNamespace(
                id="resp_budget_1",
                model="gpt-6.2-astra",
                status="completed",
                incomplete_details=None,
                usage=SimpleNamespace(input_tokens=6200, output_tokens=2000, total_tokens=8200),
                output_text=valid_json,
                output=[],
            )

    settings = Settings(
        openai_api_key="sk-test",
        openai_model="gpt-6.2-astra",
        openai_max_retries=0,
        deep_research_max_output_tokens=4500,
    )
    client = OpenAIResponsesClient(
        settings=settings,
        client=SimpleNamespace(responses=BudgetTrackingResponses()),
    )
    run = ResearchRun(
        run_scope=RunScope.PROJECT_DEEP_RESEARCH.value,
        target_project_id=pid,
        status=ResearchRunStatus.RUNNING.value,
    )
    db.add(run)
    db.commit()

    rep_id = execute_single_project_deep_research(
        db,
        run=run,
        project_id=pid,
        use_ai_report=True,
        max_total_tokens=10000,
        settings=settings,
        openai_client=client,
    )
    assert rep_id is not None
    assert len(captured_calls) == 1  # Remaining budget (1800 < 3000) skipped 2nd LLM call!
    assert captured_calls[0]["max_output_tokens"] == 4500
    assert run.total_tokens == 8200
