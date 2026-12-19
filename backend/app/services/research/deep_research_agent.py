"""Dynamic GPT-6.2 Astra Deep Research Agent for individual existing infrastructure projects."""

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field

from app.core.config import Settings, estimate_openai_cost_usd, get_settings
from app.models.infrastructure import InfrastructureProject, InfrastructureSource
from app.models.research_engine import ProjectEvidenceClaim
from app.services.research.category_research_strategy import (
    CategoryStrategy,
    build_project_deep_research_prompt,
)
from app.services.research.openai_client import CitedSource, OpenAIResponsesClient

logger = logging.getLogger(__name__)

DEEP_RESEARCH_SYSTEM_INSTRUCTIONS = """
You are a Senior Infrastructure Intelligence Investigator advising StepsStone Promoters Pvt. Ltd. (Chennai, Tamil Nadu).

Your job is to verify, update, and enrich an existing infrastructure project record using live web search.
STRICT ANTI-FABRICATION RULES:
1. Search for NEW verifiable developments: tenders, contract awards, DPRs, approvals, revised costs, delays, construction milestones, official project images, and route/station maps.
2. NEVER fabricate source URLs, dates, budgets, authorities, coordinates, or images.
3. Keep unknown values strictly null.
4. If multiple credible sources state conflicting budgets, timelines, or statuses, emit separate claims for each so the conflict audit preserves both.
5. For project visuals, NEVER fabricate construction photos or present AI illustrations as real photos. Only return real URLs found during web search and classify their type honestly.
""".strip()


class UpdatedProjectMetadata(BaseModel):
    """Optional candidate metadata enrichments discovered during Deep Research."""

    status: Optional[str] = Field(
        default=None, description="One of: new, ongoing, completed, proposed, awaiting_approval, or null"
    )
    announcing_authority: Optional[str] = None
    announcement_date: Optional[str] = Field(
        default=None, description="Explicit YYYY-MM-DD if stated, else null"
    )
    expected_completion_date: Optional[str] = None
    estimated_cost: Optional[str] = None
    primary_location: Optional[str] = None
    district: Optional[str] = None
    description: Optional[str] = None
    connectivity_benefits: Optional[str] = None
    possible_real_estate_impact: Optional[str] = None


class RawDiscoveredSource(BaseModel):
    """Verifiable source discovered during Deep Research."""

    source_title: Optional[str] = None
    source_url: str
    source_organization: Optional[str] = None
    published_date: Optional[str] = None
    supporting_evidence: Optional[str] = None


class RawExtractedClaim(BaseModel):
    """Granular factual claim extracted with source attribution."""

    claim_category: str = Field(
        default="general",
        description="budget, timeline, status, tender, contract_award, alignment, approval, construction_progress, delay_or_dispute, authority, connectivity, or general",
    )
    claim_text: str
    extracted_value: Optional[str] = None
    source_url: str
    source_organization: Optional[str] = None
    publication_date: Optional[str] = None
    supporting_evidence: Optional[str] = None
    is_verified_claim: bool = False


class RawDiscoveredMedia(BaseModel):
    """Real photo, official design, route map, or diagram located via web search."""

    media_url: str
    source_page_url: Optional[str] = None
    source_organization: Optional[str] = None
    title: Optional[str] = None
    media_type: str = Field(
        default="geographical_map",
        description="construction_photo, official_design, route_map, station_map, government_diagram, geographical_map, or ai_illustration",
    )
    published_or_captured_date: Optional[str] = None
    attribution_note: Optional[str] = None


class RawLocationEvidence(BaseModel):
    """Evidence-backed classification proposal for one monitored StepsStone corridor."""

    location_name: str
    proposed_classification: str = Field(
        description="Direct Scope, Indirect Corridor Association, Nearby – Confirmed, Nearby – Unconfirmed, or No Established Relationship"
    )
    evidence_text: str
    coordinates_note: Optional[str] = None


class DeepResearchExtractionResult(BaseModel):
    """Structured Deep Research payload returned by GPT-6.2 Astra."""

    research_queries_executed: list[str] = Field(default_factory=list)
    updated_metadata: UpdatedProjectMetadata = Field(default_factory=UpdatedProjectMetadata)
    discovered_sources: list[RawDiscoveredSource] = Field(default_factory=list)
    extracted_claims: list[RawExtractedClaim] = Field(default_factory=list)
    discovered_media: list[RawDiscoveredMedia] = Field(default_factory=list)
    location_evidence: list[RawLocationEvidence] = Field(default_factory=list)
    missing_information_gaps: list[str] = Field(default_factory=list)
    summary_of_new_findings: Optional[str] = None


@dataclass
class DeepResearchExecutionOutput:
    """Complete output + token usage telemetry from one project Deep Research call."""

    extraction: DeepResearchExtractionResult
    citations: list[CitedSource]
    strategy: CategoryStrategy
    prompt_used: str
    missing_fields_targeted: list[str]
    model_used: Optional[str]
    input_tokens: Optional[int]
    output_tokens: Optional[int]
    total_tokens: Optional[int]
    estimated_cost_usd: Optional[Decimal]


class DeepProjectResearchAgent:
    """Executes targeted GPT-6.2 Astra + web_search Deep Research for any project."""

    def __init__(
        self,
        *,
        client: Optional[OpenAIResponsesClient] = None,
        settings: Optional[Settings] = None,
    ):
        self.settings = settings or get_settings()
        self.client = client or OpenAIResponsesClient(settings=self.settings)

    def research_project(
        self,
        project: InfrastructureProject,
        *,
        existing_sources: list[InfrastructureSource],
        existing_claims: list[ProjectEvidenceClaim],
        monitored_location_names: list[str],
        max_output_tokens: Optional[int] = None,
        max_tool_calls: Optional[int] = None,
        allow_retries: Optional[bool] = None,
    ) -> DeepResearchExecutionOutput:
        """Run targeted web search enrichment for a single existing project."""
        prompt, strategy, missing_fields = build_project_deep_research_prompt(
            project=project,
            existing_sources=existing_sources,
            existing_claims=existing_claims,
            monitored_location_names=monitored_location_names,
        )

        logger.info(
            "Executing Deep Research for project #%s (%s) under category '%s'",
            project.id,
            project.project_name,
            strategy.category,
        )
        call_kwargs: dict = {
            "instructions": DEEP_RESEARCH_SYSTEM_INSTRUCTIONS,
            "user_prompt": prompt,
            "response_schema": DeepResearchExtractionResult,
            "enable_web_search": True,
        }
        if max_output_tokens is not None:
            call_kwargs["max_output_tokens"] = max_output_tokens
        if max_tool_calls is not None:
            call_kwargs["max_tool_calls"] = max_tool_calls
        if allow_retries is not None:
            call_kwargs["allow_retries"] = allow_retries

        response = self.client.run_structured_web_search(**call_kwargs)

        parsed = response.parsed
        if not isinstance(parsed, DeepResearchExtractionResult):
            parsed = DeepResearchExtractionResult.model_validate(parsed)

        cost = estimate_openai_cost_usd(
            response.input_tokens,
            response.output_tokens,
            settings=self.settings,
        )
        return DeepResearchExecutionOutput(
            extraction=parsed,
            citations=response.citations,
            strategy=strategy,
            prompt_used=prompt,
            missing_fields_targeted=missing_fields,
            model_used=response.model or self.settings.openai_model,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            total_tokens=response.total_tokens,
            estimated_cost_usd=cost,
        )
