"""AI Infrastructure Research Agent using OpenAI Responses API web search."""

import logging
from typing import Optional

from pydantic import BaseModel, Field

from app.services.research.openai_client import (
    CitedSource,
    OpenAIResearchError,
    OpenAIResponsesClient,
)

logger = logging.getLogger(__name__)

RELIABLE_SOURCE_GUIDANCE = """
Prioritize official and reputable Indian sources:
- Government of Tamil Nadu (tn.gov.in, tnhighways.tn.gov.in, tidco.com, guidance.tn.gov.in)
- Chennai Metropolitan Development Authority (cmdachennai.gov.in)
- Chennai Metro Rail Limited (chennaimetrorail.org)
- National Highways Authority of India / MoRTH (nhai.gov.in, morth.nic.in, pib.gov.in)
- Indian Railways / Southern Railway (sr.indianrailways.gov.in)
- Airports Authority of India (aai.aero)
- Reputable national/regional news publications (The Hindu, Times of India, The New Indian Express, Deccan Herald, DT Next, BusinessLine)
""".strip()

RESEARCH_SYSTEM_INSTRUCTIONS = f"""
You are a senior infrastructure intelligence researcher for StepsStone Promoters Pvt. Ltd.,
a real-estate developer in Chennai, Tamil Nadu, India.

Your task is to search the web for NEW, RECENTLY ANNOUNCED, UPDATED, ONGOING, or
AWAITING-APPROVAL major government and public infrastructure projects in and around
Chennai and the requested target growth corridors.

{RELIABLE_SOURCE_GUIDANCE}

STRICT FACTUALITY RULES:
1. NEVER invent or fabricate infrastructure projects, government announcements, budgets,
   dates, authorities, or statuses.
2. ONLY report projects supported by real web search results from this session.
3. Preserve the EXACT original source URL and source title for every project.
4. Use null (None) for any field not explicitly confirmed in the retrieved sources
   (such as announcement_date, expected_completion_date, or estimated_cost). Do NOT guess.
5. Clearly distinguish verified official facts from any unconfirmed media speculation;
   if a project is only a rumor or unconfirmed report, mark verification_status as "unverified".
6. Do NOT claim property prices will increase unless a retrieved reliable source explicitly
   documents such evidence; focus on factual connectivity and land-use relevance.
""".strip()


class RawDiscoveredProject(BaseModel):
    """Structured raw extraction returned by the OpenAI web research agent."""

    project_name: str
    category: str = Field(
        description=(
            "One of: Metro Rail, National & State Highway, Road Expansion & Flyover, "
            "Airport & Aviation, Railway & Suburban Rail, Industrial & IT Park, "
            "Port & Logistics, Government Development Project, Transport & Connectivity, Other Infrastructure"
        )
    )
    description: Optional[str] = None
    announcing_authority: Optional[str] = None
    announcement_date: Optional[str] = Field(
        default=None, description="YYYY-MM-DD if explicitly stated, else null"
    )
    expected_completion_date: Optional[str] = Field(
        default=None, description="Explicit date or timeline text (e.g. '2028'), else null"
    )
    status: str = Field(
        description="One of: new, ongoing, completed, proposed, awaiting_approval"
    )
    estimated_cost: Optional[str] = None
    relevant_location: Optional[str] = None
    district: Optional[str] = None
    nearby_growth_corridors: list[str] = Field(default_factory=list)
    connectivity_benefits: Optional[str] = None
    possible_real_estate_impact: Optional[str] = None
    source_title: Optional[str] = None
    source_url: str
    verification_notes: Optional[str] = None
    is_verified_source: bool = False


class WebResearchBatchResult(BaseModel):
    """Batch response from a single web research query."""

    projects: list[RawDiscoveredProject] = Field(default_factory=list)


def chunk_locations(locations: list[str], batch_size: int = 4) -> list[list[str]]:
    """Split monitored locations into manageable batches for thorough web search."""
    if batch_size < 1:
        batch_size = 4
    return [locations[i : i + batch_size] for i in range(0, len(locations), batch_size)]


def build_research_query(
    locations: list[str], categories: Optional[list[str]] = None
) -> str:
    """Build a focused, reproducible research prompt for a batch of Chennai locations."""
    loc_text = ", ".join(locations)
    cat_text = (
        ", ".join(categories)
        if categories
        else (
            "Metro Rail extensions, National and State Highways, road expansions and flyovers, "
            "airports, suburban railways, industrial/IT parks, ports/logistics, and Tamil Nadu "
            "government-approved development projects"
        )
    )
    return (
        f"Search for newly announced, recently updated, approved, ongoing, or proposed "
        f"government infrastructure projects affecting these Chennai / Tamil Nadu corridors: "
        f"{loc_text}.\n\n"
        f"Focus on: {cat_text}.\n"
        f"Prioritize announcements and official updates from CMRL, CMDA, NHAI, MoRTH, "
        f"Government of Tamil Nadu, Southern Railway, AAI, and reputable Indian newspapers.\n"
        f"Return up to 8 distinct, verifiable infrastructure projects relevant to {loc_text}. "
        f"Every project must include an exact source_url from the web search results. "
        f"Leave unknown dates, budgets, or fields as null."
    )


class InfrastructureWebResearchAgent:
    """Executes web searches across Chennai corridors via OpenAI Responses API."""

    def __init__(self, client: Optional[OpenAIResponsesClient] = None):
        self.client = client or OpenAIResponsesClient()

    def research_locations(
        self,
        locations: list[str],
        categories: Optional[list[str]] = None,
        batch_size: int = 4,
    ) -> tuple[list[RawDiscoveredProject], list[str], list[CitedSource], list[str]]:
        """Run batched web research and return (projects, queries, citations, batch_errors)."""
        batches = chunk_locations(locations, batch_size=batch_size)
        all_projects: list[RawDiscoveredProject] = []
        queries: list[str] = []
        all_citations: list[CitedSource] = []
        errors: list[str] = []

        for batch in batches:
            prompt = build_research_query(batch, categories=categories)
            queries.append(prompt)
            logger.info("Executing web research batch for locations: %s", batch)
            try:
                result = self.client.run_structured_web_search(
                    instructions=RESEARCH_SYSTEM_INSTRUCTIONS,
                    user_prompt=prompt,
                    response_schema=WebResearchBatchResult,
                    enable_web_search=True,
                )
                batch_projects = result.parsed.projects if result.parsed else []
                all_projects.extend(batch_projects)
                all_citations.extend(result.citations)
            except OpenAIResearchError as exc:
                logger.warning("Research batch failed for %s: %s", batch, exc.message)
                errors.append(f"Batch {batch}: {exc.message}")
                # Fail fast on auth or invalid model configuration
                if exc.status_code in (400, 401, 503):
                    raise

        return all_projects, queries, all_citations, errors

    def research_batch_with_usage(
        self,
        locations: list[str],
        *,
        categories: Optional[list[str]] = None,
        allow_retries: bool = False,
    ) -> tuple[
        list[RawDiscoveredProject],
        str,
        list[CitedSource],
        Optional[int],
        Optional[int],
        Optional[int],
        Optional[OpenAIResearchError],
    ]:
        """Run one corridor batch returning parsed projects, citations, token counts & typed error."""
        prompt = build_research_query(locations, categories=categories)
        logger.info("Executing controlled web research batch for locations: %s", locations)
        try:
            result = self.client.run_structured_web_search(
                instructions=RESEARCH_SYSTEM_INSTRUCTIONS,
                user_prompt=prompt,
                response_schema=WebResearchBatchResult,
                enable_web_search=True,
                allow_retries=allow_retries,
            )
            batch_projects = result.parsed.projects if result.parsed else []
            return (
                batch_projects,
                prompt,
                result.citations,
                result.input_tokens,
                result.output_tokens,
                result.total_tokens,
                None,
            )
        except OpenAIResearchError as exc:
            logger.warning("Research batch failed for %s: %s", locations, exc.message)
            return (
                [],
                prompt,
                [],
                exc.input_tokens,
                exc.output_tokens,
                exc.total_tokens,
                exc,
            )
