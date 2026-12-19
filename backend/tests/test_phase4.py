"""Phase 4 verification tests: OpenAI Responses API client, web search citations, and agent batching."""

from types import SimpleNamespace

import httpx
import pytest
from openai import AuthenticationError, RateLimitError

from app.core.config import Settings
from app.services.research.openai_client import (
    OpenAIResearchError,
    OpenAIResponsesClient,
    extract_url_citations,
)
from app.services.research.web_research_agent import (
    InfrastructureWebResearchAgent,
    RawDiscoveredProject,
    WebResearchBatchResult,
    chunk_locations,
)


def _fake_response(parsed_obj, urls=None):
    annotations = [SimpleNamespace(url=u, title=f"Title for {u}") for u in (urls or [])]
    content_item = SimpleNamespace(annotations=annotations)
    output_item = SimpleNamespace(content=[content_item])
    return SimpleNamespace(
        id="resp_test_123",
        model="gpt-test",
        status="completed",
        incomplete_details=None,
        usage=SimpleNamespace(input_tokens=100, output_tokens=50, total_tokens=150),
        output_text=parsed_obj.model_dump_json() if parsed_obj is not None else "{}",
        output=[output_item],
    )


def test_extract_url_citations_deduplicates():
    resp = _fake_response(
        None,
        urls=[
            "https://chennaimetrorail.org/news/1",
            "https://chennaimetrorail.org/news/1",
            "https://nhai.gov.in/corridor",
        ],
    )
    citations = extract_url_citations(resp)
    assert len(citations) == 2
    assert citations[0].url == "https://chennaimetrorail.org/news/1"
    assert citations[1].url == "https://nhai.gov.in/corridor"


def test_openai_client_passes_web_search_tool_and_handles_auth_error():
    captured_kwargs = {}

    class FakeResponses:
        def create(self, **kwargs):
            captured_kwargs.update(kwargs)
            return _fake_response(
                WebResearchBatchResult(projects=[]),
                urls=["https://cmdachennai.gov.in/masterplan"],
            )

    fake_sdk = SimpleNamespace(responses=FakeResponses())
    settings = Settings(openai_api_key="sk-test-key", openai_model="test-model", openai_max_retries=1)
    client = OpenAIResponsesClient(settings=settings, client=fake_sdk)

    result = client.run_structured_web_search(
        instructions="Test instructions",
        user_prompt="Test prompt",
        response_schema=WebResearchBatchResult,
    )
    assert result.response_id == "resp_test_123"
    assert captured_kwargs["tools"][0]["type"] == "web_search"
    assert captured_kwargs["tools"][0]["user_location"]["city"] == "Chennai"
    assert len(result.citations) == 1

    # Verify AuthenticationError maps to OpenAIResearchError(status_code=401)
    class AuthFailResponses:
        def create(self, **kwargs):
            req = httpx.Request("POST", "https://api.openai.com/v1/responses")
            resp = httpx.Response(401, request=req)
            raise AuthenticationError("invalid key", response=resp, body=None)

    fail_client = OpenAIResponsesClient(
        settings=settings,
        client=SimpleNamespace(responses=AuthFailResponses()),
    )
    with pytest.raises(OpenAIResearchError) as exc_info:
        fail_client.run_structured_web_search(
            instructions="x",
            user_prompt="y",
            response_schema=WebResearchBatchResult,
        )
    assert exc_info.value.status_code == 401


def test_openai_client_maps_rate_limit_to_429():
    class RateLimitResponses:
        def create(self, **kwargs):
            req = httpx.Request("POST", "https://api.openai.com/v1/responses")
            resp = httpx.Response(429, request=req)
            raise RateLimitError("rate limited", response=resp, body=None)

    settings = Settings(openai_api_key="sk-test-key", openai_model="test-model", openai_max_retries=1)
    client = OpenAIResponsesClient(
        settings=settings,
        client=SimpleNamespace(responses=RateLimitResponses()),
    )
    with pytest.raises(OpenAIResearchError) as exc_info:
        client.run_structured_web_search(
            instructions="x",
            user_prompt="y",
            response_schema=WebResearchBatchResult,
        )
    assert exc_info.value.status_code == 429


def test_research_agent_batches_and_collects_projects():
    assert chunk_locations(["A", "B", "C", "D", "E"], batch_size=4) == [["A", "B", "C", "D"], ["E"]]

    class StubClient:
        def __init__(self):
            self.calls = 0

        def run_structured_web_search(self, **kwargs):
            self.calls += 1
            return _fake_response(
                WebResearchBatchResult(
                    projects=[
                        RawDiscoveredProject(
                            project_name=f"Project Batch {self.calls}",
                            category="Metro Rail",
                            status="ongoing",
                            relevant_location="Poonamallee",
                            source_url=f"https://chennaimetrorail.org/p{self.calls}",
                        )
                    ]
                ),
                urls=[f"https://chennaimetrorail.org/p{self.calls}"],
            )

    # Wrap _fake_response output into StructuredWebResponse shape expected by agent
    from app.services.research.openai_client import StructuredWebResponse

    class ProperStubClient:
        def __init__(self):
            self.calls = 0

        def run_structured_web_search(self, **kwargs):
            self.calls += 1
            return StructuredWebResponse(
                parsed=WebResearchBatchResult(
                    projects=[
                        RawDiscoveredProject(
                            project_name=f"Project Batch {self.calls}",
                            category="Metro Rail",
                            status="ongoing",
                            relevant_location="Poonamallee",
                            source_url=f"https://chennaimetrorail.org/p{self.calls}",
                        )
                    ]
                ),
                citations=[],
            )

    agent = InfrastructureWebResearchAgent(client=ProperStubClient())
    projects, queries, citations, errors = agent.research_locations(
        ["Poonamallee", "Porur", "OMR", "ECR", "Tambaram"],
        batch_size=4,
    )
    assert len(queries) == 2
    assert len(projects) == 2
    assert errors == []
