"""AI Intelligence Analysis generator and confidence scoring for verified projects."""

import logging
from dataclasses import dataclass
from typing import Optional

from pydantic import BaseModel, Field

from app.models.enums import ConfidenceLevel, VerificationStatus
from app.services.intelligence.location_intelligence import LocationMatch
from app.services.research.extraction_validator import ValidatedInfrastructureProject
from app.services.research.openai_client import OpenAIResearchError, OpenAIResponsesClient

logger = logging.getLogger(__name__)

ANALYSIS_DISCLAIMER = (
    "Confidence indicator reflects source quality and information completeness only and is not a "
    "guarantee of accuracy, project execution, timeline, or property value appreciation."
)

ANALYSIS_SYSTEM_INSTRUCTIONS = """
You are a Senior Real-Estate & Infrastructure Intelligence Analyst advising StepsStone Promoters Pvt. Ltd.
(a residential and plotted-development company in Chennai, Tamil Nadu).

Analyze ONLY the verified project facts and matched StepsStone locations provided to you.
STRICT RULES:
1. NEVER invent budgets, completion dates, approvals, or statistics not present in the input.
2. CLEARLY distinguish verified facts (in `verified_facts`) from AI-generated strategic assessments
   (in `ai_assessments`).
3. Do NOT claim that property prices or land values WILL increase unless supported by explicit
   verified evidence in the input. Frame real-estate relevance conservatively around connectivity,
   commute access, and catchment demand potential.
4. Keep every section concise, specific to Chennai corridors, and decision-oriented.
""".strip()


class GeneratedAnalysisSchema(BaseModel):
    """Structured 7-part intelligence analysis returned by the AI model."""

    executive_summary: str
    infrastructure_details: str
    geographic_relevance: str
    connectivity_benefits: str
    real_estate_opportunities: str
    risks_and_limitations: str
    recommended_monitoring_action: str
    verified_facts: list[str] = Field(default_factory=list)
    ai_assessments: list[str] = Field(default_factory=list)


@dataclass
class ComputedConfidence:
    level: str
    score: float
    rationale: str


@dataclass
class CompleteAIAnalysis:
    executive_summary: str
    infrastructure_details: str
    geographic_relevance: str
    connectivity_benefits: str
    real_estate_opportunities: str
    risks_and_limitations: str
    recommended_monitoring_action: str
    verified_facts: list[str]
    ai_assessments: list[str]
    confidence_level: str
    confidence_score: float
    confidence_rationale: str
    disclaimer: str
    model_used: Optional[str]


def compute_confidence_indicator(project: ValidatedInfrastructureProject) -> ComputedConfidence:
    """Compute confidence deterministically from source quality and field completeness."""
    score = 0.0
    reasons: list[str] = []

    if project.is_official:
        score += 0.45
        reasons.append(f"official/statutory source ({project.source_domain})")
    elif project.source_type == "news" and project.verification_status == VerificationStatus.VERIFIED.value:
        score += 0.30
        reasons.append(f"reputable news citation ({project.source_domain})")
    elif project.source_type == "news":
        score += 0.20
        reasons.append(f"news source requiring official corroboration ({project.source_domain})")
    else:
        score += 0.10
        reasons.append(f"unverified third-party domain ({project.source_domain})")

    completeness_checks = [
        (bool(project.description), 0.12, "project description"),
        (bool(project.announcing_authority), 0.12, "announcing authority"),
        (project.announcement_date is not None, 0.10, "announcement date"),
        (bool(project.primary_location), 0.08, "primary location"),
        (bool(project.estimated_cost), 0.07, "estimated cost"),
        (bool(project.expected_completion_date), 0.06, "completion timeline"),
    ]
    present_fields: list[str] = []
    missing_fields: list[str] = []
    for present, weight, label in completeness_checks:
        if present:
            score += weight
            present_fields.append(label)
        else:
            missing_fields.append(label)

    score = round(min(1.0, max(0.0, score)), 2)

    if score >= 0.75 and project.verification_status == VerificationStatus.VERIFIED.value:
        level = ConfidenceLevel.HIGH.value
    elif score >= 0.45:
        level = ConfidenceLevel.MEDIUM.value
    else:
        level = ConfidenceLevel.LOW.value

    rationale = f"Based on {', '.join(reasons)}; available metadata: {', '.join(present_fields) or 'minimal'}."
    if missing_fields:
        rationale += f" Missing unconfirmed fields: {', '.join(missing_fields)}."

    return ComputedConfidence(level=level, score=score, rationale=rationale)


def _build_analysis_prompt(
    project: ValidatedInfrastructureProject,
    location_matches: list[LocationMatch],
) -> str:
    matched_text = (
        "\n".join(
            f"- {m.location_name} ({m.relevance_type}): {m.distance_note or m.impact_summary}"
            for m in location_matches
        )
        if location_matches
        else "- No direct match in active StepsStone locations; evaluate broader Chennai corridor relevance."
    )
    return f"""
Generate a 7-section Infrastructure Intelligence Analysis for StepsStone Promoters Pvt. Ltd.

VERIFIED INPUT RECORD:
- Project Name: {project.project_name}
- Category: {project.category}
- Status: {project.status}
- Announcing Authority: {project.announcing_authority or 'Not specified'}
- Announcement Date: {project.announcement_date.isoformat() if project.announcement_date else 'Not specified'}
- Expected Completion: {project.expected_completion_date or 'Not specified'}
- Estimated Cost: {project.estimated_cost or 'Not specified'}
- Primary Location: {project.primary_location or 'Not specified'}
- District: {project.district or 'Not specified'}
- Verification Status: {project.verification_status}
- Source Title: {project.source_title or 'Not specified'}
- Source URL: {project.source_url}
- Description: {project.description or 'Not specified'}
- Connectivity Notes: {project.connectivity_benefits or 'Not specified'}

MATCHED STEPSSTONE TARGET LOCATIONS:
{matched_text}

Provide:
1. executive_summary
2. infrastructure_details
3. geographic_relevance
4. connectivity_benefits
5. real_estate_opportunities (avoid claiming prices will increase without evidence)
6. risks_and_limitations
7. recommended_monitoring_action
8. verified_facts (bullet list strictly from input record)
9. ai_assessments (bullet list clearly marked as strategic interpretation)
""".strip()


class ProjectIntelligenceAnalyzer:
    """Generates structured AI analysis for verified infrastructure projects."""

    def __init__(self, client: Optional[OpenAIResponsesClient] = None):
        self.client = client

    def analyze_project(
        self,
        project: ValidatedInfrastructureProject,
        location_matches: list[LocationMatch],
    ) -> CompleteAIAnalysis:
        """Generate 7-part analysis with deterministic confidence indicator."""
        confidence = compute_confidence_indicator(project)

        if self.client is None:
            self.client = OpenAIResponsesClient()

        prompt = _build_analysis_prompt(project, location_matches)
        try:
            response = self.client.run_structured_web_search(
                instructions=ANALYSIS_SYSTEM_INSTRUCTIONS,
                user_prompt=prompt,
                response_schema=GeneratedAnalysisSchema,
                enable_web_search=False,
            )
            parsed: GeneratedAnalysisSchema = response.parsed
            return CompleteAIAnalysis(
                executive_summary=parsed.executive_summary,
                infrastructure_details=parsed.infrastructure_details,
                geographic_relevance=parsed.geographic_relevance,
                connectivity_benefits=parsed.connectivity_benefits,
                real_estate_opportunities=parsed.real_estate_opportunities,
                risks_and_limitations=parsed.risks_and_limitations,
                recommended_monitoring_action=parsed.recommended_monitoring_action,
                verified_facts=parsed.verified_facts,
                ai_assessments=parsed.ai_assessments,
                confidence_level=confidence.level,
                confidence_score=confidence.score,
                confidence_rationale=confidence.rationale,
                disclaimer=ANALYSIS_DISCLAIMER,
                model_used=response.model,
            )
        except OpenAIResearchError as exc:
            logger.warning(
                "AI analysis call failed for '%s': %s. Recording deterministic factual fallback.",
                project.project_name,
                exc.message,
            )
            return self.build_factual_fallback(project, location_matches, confidence)

    @staticmethod
    def build_factual_fallback(
        project: ValidatedInfrastructureProject,
        location_matches: list[LocationMatch],
        confidence: Optional[ComputedConfidence] = None,
    ) -> CompleteAIAnalysis:
        """Create a conservative non-speculative summary if the AI model is unavailable."""
        conf = confidence or compute_confidence_indicator(project)
        loc_names = ", ".join(m.location_name for m in location_matches) or (
            project.primary_location or "Chennai region"
        )
        facts = [
            f"Project: {project.project_name} ({project.category}, status: {project.status}).",
            f"Source: {project.source_url} ({project.source_domain}).",
        ]
        if project.announcing_authority:
            facts.append(f"Authority: {project.announcing_authority}.")
        if project.announcement_date:
            facts.append(f"Announcement date: {project.announcement_date.isoformat()}.")
        if project.estimated_cost:
            facts.append(f"Estimated cost: {project.estimated_cost}.")

        return CompleteAIAnalysis(
            executive_summary=(
                f"{project.project_name} is recorded with status '{project.status}' "
                f"in {project.primary_location or 'Chennai region'}."
            ),
            infrastructure_details=project.description
            or "Detailed engineering scope was not included in the retrieved source.",
            geographic_relevance=f"Mapped to StepsStone monitored corridor(s): {loc_names}.",
            connectivity_benefits=project.connectivity_benefits
            or "Connectivity benefits require official DPR/alignment verification.",
            real_estate_opportunities=(
                project.real_estate_impact
                or "Potential corridor relevance depends on final alignment, station/interchange access, and execution progress."
            ),
            risks_and_limitations=(
                "AI strategic synthesis was unavailable or limited; rely on the linked primary source for formal decisions."
            ),
            recommended_monitoring_action=(
                f"Monitor {project.announcing_authority or 'relevant authority'} updates and re-verify source URL during the next 15-day cycle."
            ),
            verified_facts=facts,
            ai_assessments=[
                "AI assessment: Location relevance mapped via corridor proximity rules; verify land-use zoning before acquisition."
            ],
            confidence_level=conf.level,
            confidence_score=conf.score,
            confidence_rationale=conf.rationale,
            disclaimer=ANALYSIS_DISCLAIMER,
            model_used="deterministic-fallback",
        )
