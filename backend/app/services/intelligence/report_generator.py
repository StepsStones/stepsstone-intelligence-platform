"""Dynamic, category-adaptive 24-section AI Infrastructure Intelligence Report Engine."""

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Optional

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, estimate_openai_cost_usd, get_settings
from app.models.enums import ConfidenceLevel, InfrastructureCategory, VerificationStatus
from app.models.infrastructure import (
    InfrastructureProject,
    InfrastructureSource,
    ProjectLocationMapping,
)
from app.models.research_engine import (
    ProjectEvidenceClaim,
    ProjectMedia,
    ProjectTender,
)
from app.services.intelligence.evidence_verification_service import (
    SOURCE_TIER_LABELS,
    EvidenceVerificationService,
)
from app.services.intelligence.lifecycle_change_detector import LifecycleChangeDetector
from app.services.intelligence.location_intelligence import evaluate_project_geography
from app.services.intelligence.tender_lifecycle_service import TenderLifecycleService
from app.services.research.category_research_strategy import (
    detect_missing_project_fields,
    get_category_strategy,
)
from app.services.research.openai_client import OpenAIResearchError, OpenAIResponsesClient

logger = logging.getLogger(__name__)

REPORT_DISCLAIMER = (
    "Confidence indicator reflects source reliability and metadata completeness only and is NOT "
    "the probability of project completion, timeline adherence, or real-estate price appreciation."
)

# Canonical 24-section catalog; selected dynamically per category and evidence
STANDARD_REPORT_SECTIONS: tuple[tuple[str, str], ...] = (
    ("executive_summary", "Executive Summary"),
    ("project_overview", "Project Overview"),
    ("background_and_objectives", "Background and Objectives"),
    ("implementing_authority", "Implementing Authority"),
    ("project_scope", "Project Scope"),
    ("geographic_coverage", "Geographic Coverage"),
    ("route_stations_and_locations", "Route, Stations and Locations"),
    ("estimated_cost_and_funding", "Estimated Cost and Funding"),
    ("tender_and_contract_details", "Tender and Contract Details"),
    ("construction_progress", "Construction Progress"),
    ("project_timeline", "Project Timeline"),
    ("latest_official_announcements", "Latest Official Announcements"),
    ("images_and_visual_evidence", "Images and Visual Evidence"),
    ("geographic_and_connectivity_analysis", "Geographic and Connectivity Analysis"),
    ("stepsstone_location_impact", "StepsStone Location Impact"),
    ("real_estate_intelligence", "Real Estate Intelligence"),
    ("business_and_development_opportunities", "Business and Development Opportunities"),
    ("risks_delays_and_dependencies", "Risks, Delays and Dependencies"),
    ("verified_facts", "Verified Facts"),
    ("ai_assessments", "AI Assessments"),
    ("missing_information_and_research_gaps", "Missing Information and Research Gaps"),
    ("recommended_monitoring_actions", "Recommended Monitoring Actions"),
    ("sources_and_evidence_audit", "Sources and Evidence Audit"),
    ("management_conclusion", "Management Conclusion"),
)

SECTION_TITLE_MAP: dict[str, str] = dict(STANDARD_REPORT_SECTIONS)

CATEGORY_SECTION_CUSTOM_TITLES: dict[str, dict[str, str]] = {
    InfrastructureCategory.METRO_RAIL.value: {
        "route_stations_and_locations": "Metro Corridors, Stations & Interchanges",
    },
    InfrastructureCategory.HIGHWAY.value: {
        "route_stations_and_locations": "Highway Alignment, Junctions & Interchanges",
    },
    InfrastructureCategory.ROAD_FLYOVER.value: {
        "route_stations_and_locations": "Flyover / Road Alignment & Junction Geometry",
    },
    InfrastructureCategory.RAILWAY.value: {
        "route_stations_and_locations": "Rail Alignment, Tracks & Suburban Stations",
    },
    InfrastructureCategory.AIRPORT.value: {
        "route_stations_and_locations": "Airport Site, Terminal, Runway & Land Acquisition Footprint",
    },
    InfrastructureCategory.PORT_LOGISTICS.value: {
        "route_stations_and_locations": "Port Terminals, Berth Layout & Multimodal Logistics Links",
    },
    InfrastructureCategory.INDUSTRIAL_PARKS.value: {
        "route_stations_and_locations": "Industrial Park Footprint, Acreage & Utility Corridors",
    },
    InfrastructureCategory.IT_PARKS.value: {
        "route_stations_and_locations": "IT / SEZ Campus Footprint & Transit Links",
    },
    InfrastructureCategory.WATER_INFRASTRUCTURE.value: {
        "route_stations_and_locations": "Capacity (MLD), Reservoir & Pipeline Supply Coverage",
    },
    InfrastructureCategory.URBAN_DEVELOPMENT.value: {
        "route_stations_and_locations": "Urban Precinct Zoning, Master Plan & Node Coverage",
    },
    InfrastructureCategory.BRIDGES_CONNECTIVITY.value: {
        "route_stations_and_locations": "Bridge Span, Crossing Geometry & Approach Roads",
    },
}

CATEGORY_TECHNICAL_EMPHASIS: dict[str, str] = {
    InfrastructureCategory.METRO_RAIL.value: "Emphasise metro corridors, elevated/underground stations, rail interchanges, and feeder catchment connectivity.",
    InfrastructureCategory.NATIONAL_HIGHWAY if hasattr(InfrastructureCategory, "NATIONAL_HIGHWAY") else InfrastructureCategory.HIGHWAY.value: "Emphasise corridor length, lane widening, interchanges, toll/bypass alignment, and highway industrial access.",
    InfrastructureCategory.ROAD_FLYOVER.value: "Emphasise bottleneck junctions, flyover ramps, traffic relief, and arterial access.",
    InfrastructureCategory.RAILWAY.value: "Emphasise track doubling/quadrupling, station halts, suburban EMU integration, and ROB/RUB crossings.",
    InfrastructureCategory.AIRPORT.value: "Emphasise airport site location, land acquisition status, runway/terminal phases, access roads, and metro/highway connectivity.",
    InfrastructureCategory.PORT_LOGISTICS.value: "Emphasise port cargo capacity, multimodal logistics park (MMLP) integration, customs connectivity, and freight corridors.",
    InfrastructureCategory.INDUSTRIAL_PARKS.value: "Emphasise industrial acreage, SIPCOT plot allotment, utilities (water/power/CETP), employment drivers, and highway/port logistics.",
    InfrastructureCategory.IT_PARKS.value: "Emphasise built-up IT/SEZ capacity, office catchment, white-collar housing demand, and arterial/metro connectivity.",
    InfrastructureCategory.INDUSTRIAL_IT_PARK.value: "Emphasise industrial/IT park infrastructure, land acquisition, employment nodes, and corridor connectivity.",
    InfrastructureCategory.WATER_INFRASTRUCTURE.value: "Emphasise MLD treatment/desalination capacity, municipal supply coverage, reservoir/pipeline implementation, and JICA/state funding dependencies.",
    InfrastructureCategory.URBAN_DEVELOPMENT.value: "Emphasise master-plan zoning, civic/transit hubs, CMDA/GCC approvals, and municipal infrastructure delivery.",
    InfrastructureCategory.BRIDGES_CONNECTIVITY.value: "Emphasise bridge/ROB span, crossing bottlenecks eliminated, utility shifting dependencies, and commuter links.",
    InfrastructureCategory.GOVERNMENT_PROJECT.value: "Emphasise statutory Government Orders, administrative sanction, nodal department execution, and civic catchment impact.",
    InfrastructureCategory.TRANSPORT_CONNECTIVITY.value: "Emphasise multimodal interchange throughput, bus/rail integration, and suburban feeder catchment.",
}

ADAPTIVE_REPORT_SYSTEM_INSTRUCTIONS = """
You are a Senior Real-Estate & Infrastructure Intelligence Director advising StepsStone Promoters Pvt. Ltd. (Chennai, Tamil Nadu).

Generate a structured, category-adapted intelligence report strictly from the provided database record, sources, evidence claims, media metadata, and StepsStone corridor classifications.

CRITICAL ACCURACY & ANTI-HALLUCINATION RULES:
1. NEVER invent costs, dates, completion timelines, construction percentages, tender packages, contract values, coordinates, images, or property price appreciation claims.
2. When information is missing or unavailable in the input, explicitly write that it is unavailable rather than guessing.
3. Preserve exact source attribution (organization and URL) when citing facts.
4. Keep VERIFIED FACTS strictly separate from AI ASSESSMENTS and CONFLICTING/UNVERIFIED CLAIMS.
5. Never describe AI confidence as probability of completion or guaranteed price appreciation.
6. Tailor your analysis to the project's specific category technical emphasis and omit irrelevant fluff.
""".strip()


class DynamicSectionOutput(BaseModel):
    """Structured content for one dynamically selected report section."""

    key: str
    title: str
    content: str
    source_urls: list[str] = Field(default_factory=list)


class AdaptiveAIReportOutput(BaseModel):
    """Structured response schema returned by GPT-6.2 Astra for category-adaptive reports."""

    report_title: str
    narrative_sections: list[DynamicSectionOutput] = Field(default_factory=list)
    verified_facts_bullets: list[str] = Field(default_factory=list)
    ai_assessment_bullets: list[str] = Field(default_factory=list)
    missing_gaps_bullets: list[str] = Field(default_factory=list)


@dataclass
class ComputedReportConfidence:
    level: str
    score: float
    rationale: str


@dataclass
class GeneratedAdaptiveReport:
    """Complete assembled report ready for versioned DB persistence & PDF export."""

    report_title: str
    category: str
    generation_status: str  # "completed" or "fallback_deterministic"
    executive_summary: str
    infrastructure_details: str
    geographic_relevance: str
    connectivity_benefits: str
    real_estate_opportunities: str
    risks_and_limitations: str
    recommended_monitoring_action: str
    verified_facts: list[str]
    ai_assessments: list[str]
    sections: list[dict[str, Any]]
    missing_information_gaps: list[str]
    report_metadata: dict[str, Any]
    confidence: ComputedReportConfidence
    disclaimer: str
    model_used: Optional[str]
    input_tokens: Optional[int]
    output_tokens: Optional[int]
    total_tokens: Optional[int]
    estimated_cost_usd: Optional[Decimal]


def select_applicable_section_keys(
    project: InfrastructureProject,
    claims: list[ProjectEvidenceClaim],
    media: list[ProjectMedia],
) -> list[str]:
    """Dynamically select applicable report sections from the 24 canonical sections."""
    claim_cats = {c.claim_category.lower() for c in claims}
    selected: list[str] = [
        "executive_summary",
        "project_overview",
        "background_and_objectives",
        "implementing_authority",
        "project_scope",
        "geographic_coverage",
        "route_stations_and_locations",
        "estimated_cost_and_funding",
    ]

    # Include Tender section when tender/contract claims exist or project is ongoing/proposed/awaiting
    if (
        "tender" in claim_cats
        or "contract_award" in claim_cats
        or project.status in ("ongoing", "awaiting_approval", "proposed")
    ):
        selected.append("tender_and_contract_details")

    # Include Construction Progress when ongoing/completed or progress claims exist
    if (
        "construction_progress" in claim_cats
        or project.status in ("ongoing", "completed")
    ):
        selected.append("construction_progress")

    selected.extend(
        [
            "project_timeline",
            "latest_official_announcements",
            "images_and_visual_evidence",
            "geographic_and_connectivity_analysis",
            "stepsstone_location_impact",
            "real_estate_intelligence",
            "business_and_development_opportunities",
            "risks_delays_and_dependencies",
            "verified_facts",
            "ai_assessments",
            "missing_information_and_research_gaps",
            "recommended_monitoring_actions",
            "sources_and_evidence_audit",
            "management_conclusion",
        ]
    )
    return selected


def compute_adaptive_confidence(
    project: InfrastructureProject,
    sources: list[InfrastructureSource],
    claims: list[ProjectEvidenceClaim],
) -> ComputedReportConfidence:
    """Deterministic confidence score based strictly on source reliability & completeness."""
    score = 0.0
    reasons: list[str] = []

    official_sources = [s for s in sources if s.is_official]
    news_sources = [s for s in sources if s.source_type == "news"]
    if official_sources:
        score += 0.45
        reasons.append(f"{len(official_sources)} official source(s)")
    elif news_sources:
        score += 0.28 if len(news_sources) >= 2 else 0.20
        reasons.append(f"{len(news_sources)} news source(s)")
    elif sources:
        score += 0.10
        reasons.append(f"{len(sources)} unverified source(s)")
    else:
        reasons.append("no verified sources attached")

    metadata_checks = [
        (bool(project.description), 0.12),
        (bool(project.announcing_authority), 0.11),
        (project.announcement_date is not None, 0.09),
        (bool(project.estimated_cost), 0.08),
        (bool(project.expected_completion_date), 0.07),
        (bool(claims), 0.08),
    ]
    for present, weight in metadata_checks:
        if present:
            score += weight

    # Penalize lightly if unresolved conflicting claims exist
    if project.has_conflicting_claims:
        score = max(0.0, score - 0.06)
        reasons.append("conflicting claims recorded")

    score = round(min(1.0, max(0.0, score)), 2)
    if score >= 0.75 and project.verification_status == VerificationStatus.VERIFIED.value:
        level = ConfidenceLevel.HIGH.value
    elif score >= 0.45:
        level = ConfidenceLevel.MEDIUM.value
    else:
        level = ConfidenceLevel.LOW.value

    missing = detect_missing_project_fields(project)
    rationale = f"Confidence reflects {', '.join(reasons)}."
    if missing:
        rationale += f" Missing fields: {', '.join(missing)}."
    return ComputedReportConfidence(level=level, score=score, rationale=rationale)


def _section_title(category: str, key: str) -> str:
    custom = CATEGORY_SECTION_CUSTOM_TITLES.get(category, {})
    return custom.get(key) or SECTION_TITLE_MAP.get(key, key.replace("_", " ").title())


class AdaptiveProjectReportEngine:
    """Generates dynamic, evidence-grounded multi-section reports for any project category."""

    def __init__(
        self,
        *,
        client: Optional[OpenAIResponsesClient] = None,
        settings: Optional[Settings] = None,
    ):
        self.settings = settings or get_settings()
        self._client = client

    def _get_client(self) -> OpenAIResponsesClient:
        if self._client is None:
            self._client = OpenAIResponsesClient(settings=self.settings)
        return self._client

    def generate_report(
        self,
        db: Session,
        *,
        project_id: int,
        use_ai: bool = True,
        max_output_tokens: Optional[int] = None,
    ) -> GeneratedAdaptiveReport:
        stmt = (
            select(InfrastructureProject)
            .where(InfrastructureProject.id == project_id)
            .options(
                selectinload(InfrastructureProject.sources),
                selectinload(InfrastructureProject.location_mappings).selectinload(
                    ProjectLocationMapping.location
                ),
                selectinload(InfrastructureProject.evidence_claims),
                selectinload(InfrastructureProject.media_items),
                selectinload(InfrastructureProject.ai_analyses),
                selectinload(InfrastructureProject.status_history),
                selectinload(InfrastructureProject.tenders).selectinload(ProjectTender.history),
                selectinload(InfrastructureProject.lifecycle_events),
            )
        )
        project = db.scalar(stmt)
        if not project:
            raise ValueError(f"Infrastructure project {project_id} not found.")

        sources = list(project.sources)
        claims = list(project.evidence_claims)
        media = list(project.media_items)
        mappings = list(project.location_mappings)
        tenders = list(project.tenders)
        status_history = list(project.status_history)
        persisted_events = list(project.lifecycle_events)

        ver_audit = EvidenceVerificationService().audit_project(
            project=project,
            sources=sources,
            claims=claims,
            tenders_count=len(tenders),
        )
        tender_summary = TenderLifecycleService.build_project_tender_summary(tenders)
        lifecycle_events = LifecycleChangeDetector().derive_events_from_existing_records(
            project=project,
            claims=claims,
            status_history=status_history,
            persisted_events=persisted_events,
        )
        tender_texts = [
            f"{t.tender_title} {t.cancellation_reason or ''} {t.award_status or ''}"
            for t in tenders
        ]
        geo_eval = evaluate_project_geography(db, project=project, tender_texts=tender_texts)

        selected_keys = select_applicable_section_keys(project, claims, media)
        confidence = compute_adaptive_confidence(project, sources, claims)
        missing_gaps = detect_missing_project_fields(project)
        strategy = get_category_strategy(project.category)

        # Segregate claims cleanly for prompt and deterministic audit sections
        verified_claims = [
            c for c in claims if c.verification_status == VerificationStatus.VERIFIED.value and not c.is_conflicting
        ]
        unverified_claims = [
            c for c in claims if c.verification_status != VerificationStatus.VERIFIED.value and not c.is_conflicting
        ]
        conflicting_claims = [c for c in claims if c.is_conflicting]
        verified_media = [m for m in media if m.is_verified]

        if not verified_media and "No verified photographs or alignment maps stored yet" not in missing_gaps:
            missing_gaps.append("verified project photographs or official alignment maps")
        if conflicting_claims:
            missing_gaps.append(
                f"{len(conflicting_claims)} conflicting claim(s) require authoritative resolution"
            )

        ai_output: Optional[AdaptiveAIReportOutput] = None
        model_used: Optional[str] = None
        in_tok: Optional[int] = None
        out_tok: Optional[int] = None
        tot_tok: Optional[int] = None
        est_cost: Optional[Decimal] = None
        gen_status = "fallback_deterministic"

        narrative_keys = [
            k
            for k in selected_keys
            if k
            not in {
                "images_and_visual_evidence",
                "stepsstone_location_impact",
                "verified_facts",
                "ai_assessments",
                "missing_information_and_research_gaps",
                "sources_and_evidence_audit",
            }
        ]

        if use_ai:
            prompt = self._build_report_prompt(
                project=project,
                strategy_emphasis=CATEGORY_TECHNICAL_EMPHASIS.get(
                    project.category,
                    "Emphasise category-specific technical scope, authority, dependencies, and connectivity.",
                ),
                narrative_keys=narrative_keys,
                sources=sources,
                verified_claims=verified_claims,
                unverified_claims=unverified_claims,
                conflicting_claims=conflicting_claims,
                verified_media=verified_media,
                mappings=mappings,
                missing_gaps=missing_gaps,
            )
            try:
                client = self._get_client()
                call_kwargs: dict[str, Any] = {
                    "instructions": ADAPTIVE_REPORT_SYSTEM_INSTRUCTIONS,
                    "user_prompt": prompt,
                    "response_schema": AdaptiveAIReportOutput,
                    "enable_web_search": False,
                }
                if max_output_tokens is not None:
                    call_kwargs["max_output_tokens"] = max_output_tokens
                resp = client.run_structured_web_search(**call_kwargs)
                parsed = resp.parsed
                if isinstance(parsed, AdaptiveAIReportOutput):
                    ai_output = parsed
                    model_used = resp.model or self.settings.openai_model
                    in_tok = resp.input_tokens
                    out_tok = resp.output_tokens
                    tot_tok = resp.total_tokens
                    est_cost = estimate_openai_cost_usd(in_tok, out_tok, settings=self.settings)
                    gen_status = "completed"
            except OpenAIResearchError as exc:
                logger.warning(
                    "Adaptive AI report generation failed for project #%s (%s); using deterministic grounded builder.",
                    project.id,
                    exc.message,
                )
                model_used = "deterministic-fallback"

        if model_used is None:
            model_used = "deterministic-fallback"

        assembled = self._assemble_sections(
            project=project,
            selected_keys=selected_keys,
            ai_output=ai_output,
            sources=sources,
            verified_claims=verified_claims,
            unverified_claims=unverified_claims,
            conflicting_claims=conflicting_claims,
            verified_media=verified_media,
            all_media=media,
            mappings=mappings,
            missing_gaps=missing_gaps,
            strategy_orgs=strategy.authoritative_organizations,
            ver_audit=ver_audit,
            tenders=tenders,
            tender_summary=tender_summary,
            lifecycle_events=lifecycle_events,
            geo_eval=geo_eval,
        )

        section_map = {s["key"]: s["content"] for s in assembled["sections"]}
        ver_facts = assembled["verified_facts"]
        ai_assess = assembled["ai_assessments"]

        title = (
            ai_output.report_title
            if ai_output and ai_output.report_title
            else f"{project.project_name} — Infrastructure Intelligence Report ({project.category})"
        )

        metadata = {
            "category": project.category,
            "generation_status": gen_status,
            "selected_section_keys": selected_keys,
            "section_count": len(assembled["sections"]),
            "report_buckets": {
                "VERIFIED_FACTS": ver_facts,
                "UNVERIFIED_INFORMATION": [
                    f"[{c.claim_category}] {c.claim_text} ({c.source_url})"
                    for c in unverified_claims
                ],
                "CONFLICTING_EVIDENCE": [
                    f"[{c.claim_category}] {c.claim_text} — {c.conflict_explanation or ''}"
                    for c in conflicting_claims
                ],
                "AI_OR_DETERMINISTIC_ASSESSMENTS": ai_assess,
                "MISSING_INFORMATION": assembled["missing_gaps"],
            },
            "project_verification_summary": {
                "stored_status": ver_audit.stored_verification_status,
                "recommended_status": ver_audit.recommended_verification_status,
                "status_discrepancy_detected": ver_audit.status_discrepancy_detected,
                "status_discrepancy_note": ver_audit.status_discrepancy_note,
                "verification_score": ver_audit.verification_score,
                "verification_score_rationale": ver_audit.verification_score_rationale,
                "verification_breakdown": ver_audit.verification_breakdown,
                "disclaimer": ver_audit.disclaimer,
            },
            "claim_level_evidence_table": [
                {
                    "claim_id": c.claim_id,
                    "claim_category": c.claim_category,
                    "claim_text": c.claim_text,
                    "extracted_value": c.extracted_value,
                    "source_organization": c.source_organization,
                    "source_url": c.source_url,
                    "source_tier": c.source_tier,
                    "publication_date": c.publication_date.isoformat() if c.publication_date else None,
                    "supporting_evidence": c.supporting_evidence,
                    "relationship_type": c.relationship_type,
                    "verification_outcome": c.verification_outcome,
                    "is_independent_confirmation": c.is_independent_confirmation,
                    "confidence_rationale": c.confidence_rationale,
                }
                for c in ver_audit.evaluated_claims
            ],
            "official_vs_secondary_sources": {
                "official_government_or_agency": ver_audit.official_sources_count,
                "government_tender_portals": ver_audit.tender_portal_sources_count,
                "independent_reputable_news": ver_audit.independent_news_count,
                "syndicated_news_duplicates": ver_audit.syndicated_news_count,
                "secondary_aggregators_or_other": ver_audit.secondary_aggregator_count,
                "unverified_or_unavailable": ver_audit.unverified_sources_count,
                "sources": [
                    {
                        "source_url": s.source_url,
                        "source_domain": s.source_domain,
                        "source_tier": s.source_tier,
                        "source_tier_label": s.source_tier_label,
                        "is_official": s.is_official,
                        "is_syndicated_copy": s.is_syndicated_copy,
                        "syndication_group": s.syndication_group,
                        "published_date": s.published_date.isoformat() if s.published_date else None,
                    }
                    for s in ver_audit.evaluated_sources
                ],
            },
            "tender_lifecycle_summary": {
                **tender_summary,
                "tenders": [
                    {
                        "id": t.id,
                        "tender_id": t.tender_id,
                        "tender_reference_number": t.tender_reference_number,
                        "tender_title": t.tender_title,
                        "issuing_authority": t.issuing_authority,
                        "portal_name": t.portal_name,
                        "tender_status": t.tender_status,
                        "publication_date": t.publication_date.isoformat() if t.publication_date else None,
                        "bid_submission_deadline": t.bid_submission_deadline.isoformat()
                        if t.bid_submission_deadline
                        else None,
                        "tender_value": t.tender_value,
                        "contractor_name": t.contractor_name,
                        "award_value": t.award_value,
                        "cancellation_date": t.cancellation_date.isoformat() if t.cancellation_date else None,
                        "cancellation_reason": t.cancellation_reason,
                        "retender_reference_id": t.retender_reference_id,
                        "source_tier": t.source_tier,
                        "verification_outcome": t.verification_outcome,
                    }
                    for t in tenders
                ],
            },
            "latest_project_lifecycle_event": (
                {
                    "event_type": lifecycle_events[0].event_type,
                    "event_summary": lifecycle_events[0].event_summary,
                    "event_date": lifecycle_events[0].event_date.isoformat()
                    if lifecycle_events[0].event_date
                    else None,
                    "source_url": lifecycle_events[0].source_url,
                    "source_tier": lifecycle_events[0].source_tier,
                    "verification_outcome": lifecycle_events[0].verification_outcome,
                }
                if lifecycle_events
                else None
            ),
            "historical_changes": [
                {
                    "event_type": e.event_type,
                    "previous_value": e.previous_value,
                    "new_value": e.new_value,
                    "event_summary": e.event_summary,
                    "event_date": e.event_date.isoformat() if e.event_date else None,
                    "source_url": e.source_url,
                    "verification_outcome": e.verification_outcome,
                }
                for e in lifecycle_events
            ],
            "geographic_validation": [
                {
                    "location_name": m.location_name,
                    "classification": m.impact_classification,
                    "coordinates_verified": m.coordinates_verified,
                    "chainage_range": m.chainage_range,
                    "chainage_consistency_status": m.chainage_consistency_status,
                    "chainage_notes": m.chainage_notes,
                    "geographic_confidence": m.geographic_confidence,
                    "validation_rules_applied": m.validation_rules_applied or [],
                    "evidence_basis": m.evidence_basis,
                }
                for m in geo_eval.mapped_matches
            ],
            "unverified_claims": [
                {
                    "category": c.claim_category,
                    "claim": c.claim_text,
                    "source_url": c.source_url,
                    "source_organization": c.source_organization,
                }
                for c in unverified_claims
            ],
            "conflicting_claims": [
                {
                    "category": c.claim_category,
                    "claim": c.claim_text,
                    "extracted_value": c.extracted_value,
                    "source_url": c.source_url,
                    "source_organization": c.source_organization,
                    "conflict_explanation": c.conflict_explanation,
                }
                for c in conflicting_claims
            ],
            "evidence_references": [
                {
                    "id": c.id,
                    "claim_category": c.claim_category,
                    "verification_status": c.verification_status,
                    "source_url": c.source_url,
                }
                for c in claims
            ],
            "source_references": [
                {
                    "id": s.id,
                    "title": s.source_title,
                    "url": s.source_url,
                    "organization": s.source_organization or s.source_domain,
                    "verification_status": s.verification_status,
                    "is_official": s.is_official,
                }
                for s in sources
            ],
            "media_references": [
                {
                    "id": m.id,
                    "title": m.title,
                    "media_url": m.media_url,
                    "media_type": m.media_type,
                    "source_organization": m.source_organization,
                    "is_verified": m.is_verified,
                    "attribution_note": m.attribution_note,
                }
                for m in verified_media
            ],
            "location_classifications": [
                {
                    "location_name": m.location.name if m.location else str(m.location_id),
                    "classification": m.impact_classification or m.relevance_type,
                    "evidence_basis": m.evidence_basis or m.distance_note or m.impact_summary,
                }
                for m in mappings
            ],
        }

        return GeneratedAdaptiveReport(
            report_title=title[:500],
            category=project.category,
            generation_status=gen_status,
            executive_summary=section_map.get("executive_summary", ""),
            infrastructure_details=section_map.get("project_scope")
            or section_map.get("project_overview", ""),
            geographic_relevance=section_map.get("stepsstone_location_impact", ""),
            connectivity_benefits=section_map.get("geographic_and_connectivity_analysis", ""),
            real_estate_opportunities=section_map.get("real_estate_intelligence", ""),
            risks_and_limitations=section_map.get("risks_delays_and_dependencies", ""),
            recommended_monitoring_action=section_map.get("recommended_monitoring_actions", ""),
            verified_facts=ver_facts,
            ai_assessments=ai_assess,
            sections=assembled["sections"],
            missing_information_gaps=assembled["missing_gaps"],
            report_metadata=metadata,
            confidence=confidence,
            disclaimer=REPORT_DISCLAIMER,
            model_used=model_used,
            input_tokens=in_tok,
            output_tokens=out_tok,
            total_tokens=tot_tok,
            estimated_cost_usd=est_cost,
        )

    def _build_report_prompt(
        self,
        *,
        project: InfrastructureProject,
        strategy_emphasis: str,
        narrative_keys: list[str],
        sources: list[InfrastructureSource],
        verified_claims: list[ProjectEvidenceClaim],
        unverified_claims: list[ProjectEvidenceClaim],
        conflicting_claims: list[ProjectEvidenceClaim],
        verified_media: list[ProjectMedia],
        mappings: list[ProjectLocationMapping],
        missing_gaps: list[str],
    ) -> str:
        sections_spec = "\n".join(
            f"- key='{k}', title='{_section_title(project.category, k)}'" for k in narrative_keys
        )
        src_lines = "\n".join(
            f"- [{s.verification_status}] {s.source_organization or s.source_domain}: {s.source_title or s.source_url} ({s.source_url})"
            for s in sources
        ) or "- None stored"
        ver_lines = "\n".join(
            f"- [{c.claim_category}] {c.claim_text} (Source: {c.source_organization or c.source_url}, {c.source_url})"
            for c in verified_claims
        ) or "- Rely strictly on verified database attributes below."
        unv_lines = "\n".join(
            f"- [{c.claim_category}] {c.claim_text} ({c.source_url})"
            for c in unverified_claims
        ) or "- None"
        conf_lines = "\n".join(
            f"- [{c.claim_category}] {c.claim_text} — {c.conflict_explanation or ''} ({c.source_url})"
            for c in conflicting_claims
        ) or "- None"
        loc_lines = "\n".join(
            f"- {m.location.name if m.location else m.location_id}: {m.impact_classification or m.relevance_type} ({m.evidence_basis or m.distance_note or m.impact_summary})"
            for m in mappings
        ) or "- No StepsStone corridor mapped yet."

        return f"""
Generate a dynamic infrastructure intelligence report for:
Project Name: {project.project_name}
Category: {project.category}
Category Technical Emphasis: {strategy_emphasis}

STORED DATABASE METADATA:
- Status: {project.status}
- Verification Status: {project.verification_status}
- Announcing Authority: {project.announcing_authority or 'Not available'}
- Announcement Date: {project.announcement_date.isoformat() if project.announcement_date else 'Not available'}
- Expected Completion: {project.expected_completion_date or 'Not available'}
- Estimated Cost: {project.estimated_cost or 'Not available'}
- Primary Location: {project.primary_location or 'Not available'}
- District: {project.district or 'Not available'}
- Description: {project.description or 'Not available'}
- Connectivity Notes: {project.connectivity_benefits or 'Not available'}
- Verified Media Count: {len(verified_media)}
- Missing Information Gaps: {', '.join(missing_gaps) if missing_gaps else 'None flagged'}

SOURCES:
{src_lines}

VERIFIED CLAIMS:
{ver_lines}

UNVERIFIED CLAIMS (must NOT be presented as verified facts):
{unv_lines}

CONFLICTING CLAIMS (must be explained neutrally without choosing unsupported values):
{conf_lines}

STEPSSTONE MONITORED CORRIDOR MAPPINGS:
{loc_lines}

REQUIRED NARRATIVE SECTIONS TO POPULATE IN `narrative_sections`:
{sections_spec}

Also populate:
- `verified_facts_bullets`: concise verified fact bullets with source attribution
- `ai_assessment_bullets`: clearly framed AI strategic assessment bullets (conservative catchment/connectivity view; zero property price guarantees)
- `missing_gaps_bullets`: remaining unavailable fields or unverified data gaps
""".strip()

    def _assemble_sections(
        self,
        *,
        project: InfrastructureProject,
        selected_keys: list[str],
        ai_output: Optional[AdaptiveAIReportOutput],
        sources: list[InfrastructureSource],
        verified_claims: list[ProjectEvidenceClaim],
        unverified_claims: list[ProjectEvidenceClaim],
        conflicting_claims: list[ProjectEvidenceClaim],
        verified_media: list[ProjectMedia],
        all_media: list[ProjectMedia],
        mappings: list[ProjectLocationMapping],
        missing_gaps: list[str],
        strategy_orgs: tuple[str, ...],
        ver_audit: Any = None,
        tenders: Optional[list[ProjectTender]] = None,
        tender_summary: Optional[dict[str, Any]] = None,
        lifecycle_events: Optional[list[Any]] = None,
        geo_eval: Any = None,
    ) -> dict[str, Any]:
        ai_sec_map: dict[str, DynamicSectionOutput] = {}
        if ai_output:
            for sec in ai_output.narrative_sections:
                ai_sec_map[sec.key] = sec

        source_urls_all = [s.source_url for s in sources]

        # Build verified facts list cleanly from DB + verified claims + AI verified bullets
        verified_facts: list[str] = [
            f"Project '{project.project_name}' is categorized under '{project.category}' with database status '{project.status}' and verification status '{project.verification_status}'."
        ]
        if project.announcing_authority:
            verified_facts.append(f"Implementing / announcing authority: {project.announcing_authority}.")
        if project.announcement_date:
            verified_facts.append(f"Recorded announcement date: {project.announcement_date.isoformat()}.")
        if project.estimated_cost:
            verified_facts.append(f"Recorded estimated cost: {project.estimated_cost}.")
        if project.expected_completion_date:
            verified_facts.append(f"Recorded expected completion: {project.expected_completion_date}.")
        for c in verified_claims:
            verified_facts.append(
                f"[{c.claim_category}] {c.claim_text} (Source: {c.source_organization or c.source_url} — {c.source_url})"
            )
        if ai_output and ai_output.verified_facts_bullets:
            for b in ai_output.verified_facts_bullets:
                if b not in verified_facts:
                    verified_facts.append(b)

        # Build AI assessments cleanly separated
        ai_assessments: list[str] = []
        if ai_output and ai_output.ai_assessment_bullets:
            ai_assessments.extend(ai_output.ai_assessment_bullets)
        else:
            ai_assessments.append(
                f"Strategic Assessment: Monitor official announcements from {', '.join(strategy_orgs)} before committing land acquisition tied to this project."
            )
            if mappings:
                mapped_names = ", ".join(m.location.name if m.location else str(m.location_id) for m in mappings)
                ai_assessments.append(
                    f"Catchment Assessment: Potential corridor connectivity influence observed around {mapped_names}; site proximity requires final DPR/alignment confirmation."
                )

        combined_gaps = list(missing_gaps)
        if ai_output:
            for g in ai_output.missing_gaps_bullets:
                if g not in combined_gaps:
                    combined_gaps.append(g)

        # Deterministic fallbacks for every section key
        loc_list_text = (
            "; ".join(
                f"{m.location.name if m.location else m.location_id} ({m.impact_classification or m.relevance_type}): {m.evidence_basis or m.distance_note or m.impact_summary}"
                for m in mappings
            )
            or "No monitored StepsStone location relationship established in database."
        )
        media_text = (
            "\n".join(
                f"- [{m.media_type}] {m.title or 'Visual record'} — {m.attribution_note or m.source_organization or 'Attributed source'} (Verified: {m.is_verified}, URL: {m.media_url})"
                for m in verified_media
            )
            if verified_media
            else (
                "No verified photographs, construction images, or official alignment maps are currently available in database records."
                + (
                    f" ({len(all_media)} unverified/AI illustration item(s) excluded from verified evidence.)"
                    if all_media
                    else ""
                )
            )
        )
        conflict_text = (
            "\n".join(
                f"- CONFLICT [{c.claim_category}]: {c.claim_text} — {c.conflict_explanation or ''} (Source: {c.source_url})"
                for c in conflicting_claims
            )
            if conflicting_claims
            else "No conflicting source claims recorded."
        )
        unverified_text = (
            "\n".join(
                f"- UNVERIFIED [{c.claim_category}]: {c.claim_text} (Source: {c.source_url})"
                for c in unverified_claims
            )
            if unverified_claims
            else "No standalone unverified claims pending."
        )
        sources_text = (
            "\n".join(
                f"- [{s.verification_status.upper()}] {s.source_title or s.source_url} ({s.source_organization or s.source_domain}) — {s.source_url}"
                for s in sources
            )
            if sources
            else "No source references recorded yet."
        )

        tender_lines = []
        for t in (tenders or []):
            t_ident = t.tender_id or t.tender_reference_number or "ID unrecorded"
            t_line = f"- [{t.tender_status}] {t.tender_title} (Ref: {t_ident}; Value: {t.tender_value or 'N/A'}; Source Tier: {SOURCE_TIER_LABELS.get(t.source_tier or '', t.source_tier or 'Unverified')})"
            if t.cancellation_reason:
                t_line += f" — Cancellation/Annulment: {t.cancellation_reason}"
            if t.contractor_name:
                t_line += f" — Contractor: {t.contractor_name}"
            tender_lines.append(t_line)
        for c in verified_claims + unverified_claims:
            if c.claim_category in ("tender", "contract_award"):
                tender_lines.append(f"- [{c.verification_outcome}] {c.claim_text} ({c.source_url})")

        lifecycle_lines = [
            f"- [{e.event_type}] ({e.event_date.isoformat() if e.event_date else 'Date N/A'}) {e.event_summary} [{e.verification_outcome}]"
            for e in (lifecycle_events or [])[:10]
        ]

        geo_validation_lines = []
        for gm in (geo_eval.mapped_matches if geo_eval else []):
            flag = (
                f" | CHAINAGE MISMATCH FLAGGED: {gm.chainage_notes}"
                if gm.chainage_consistency_status == "mismatch_flagged"
                else ""
            )
            geo_validation_lines.append(
                f"- {gm.location_name}: {gm.impact_classification} "
                f"(Coords Verified: {gm.coordinates_verified}; Geo Confidence: {gm.geographic_confidence}"
                + (f"; Chainage: {gm.chainage_range}" if gm.chainage_range else "")
                + f"){flag}"
            )

        ver_summary_header = ""
        if ver_audit:
            ver_summary_header = (
                f"Verification Score: {ver_audit.verification_score}/100 "
                f"(Recommended Status: {ver_audit.recommended_verification_status}; "
                f"Stored Status: {ver_audit.stored_verification_status}). "
                f"{ver_audit.verification_score_rationale}"
                + (
                    f"\nDISCREPANCY: {ver_audit.status_discrepancy_note}"
                    if ver_audit.status_discrepancy_detected
                    else ""
                )
            )

        deterministic_defaults: dict[str, str] = {
            "executive_summary": (
                f"{project.project_name} ({project.category}) has project lifecycle status '{project.status}' "
                f"(stored verification: '{project.verification_status}', audited score: "
                f"{ver_audit.verification_score if ver_audit else 'N/A'}/100) in "
                f"{project.primary_location or 'Chennai region'}. "
                + (
                    f"Latest Tender Status: {tender_summary.get('latest_tender_status')} "
                    "(tracked independently from underlying project status)."
                    if tender_summary and tender_summary.get("has_tenders")
                    else "No active tender package linked yet."
                )
            ),
            "project_overview": (
                project.description
                or "Detailed technical project overview is not yet available in verified sources."
            ),
            "background_and_objectives": (
                f"Tracked under {project.category} to address regional infrastructure and corridor connectivity requirements."
            ),
            "implementing_authority": project.announcing_authority or "Implementing authority is not available in stored sources.",
            "project_scope": project.description or "Detailed project scope is not available yet.",
            "geographic_coverage": (
                f"Primary location: {project.primary_location or 'Not available'}; District: {project.district or 'Not available'}."
            ),
            "route_stations_and_locations": (
                f"Category focus ({project.category}): "
                + (
                    project.connectivity_benefits
                    or "Detailed route, station, alignment, or site capacity specifications are not available yet."
                )
            ),
            "estimated_cost_and_funding": project.estimated_cost or "Estimated project cost and funding pattern are not available.",
            "tender_and_contract_details": (
                "\n".join(tender_lines)
                or "Official tender package or contractor award details are not available."
            ),
            "construction_progress": (
                "\n".join(
                    f"- {c.claim_text} ({c.source_url})"
                    for c in verified_claims + unverified_claims
                    if c.claim_category == "construction_progress"
                )
                or f"Current project status is '{project.status}'; verified physical progress percentage is not available."
            ),
            "project_timeline": (
                f"Announcement Date: {project.announcement_date.isoformat() if project.announcement_date else 'Not available'}; "
                f"Expected Completion: {project.expected_completion_date or 'Not available'}."
                + ("\n\nLifecycle & Historical Change Events:\n" + "\n".join(lifecycle_lines) if lifecycle_lines else "")
            ),
            "latest_official_announcements": (
                "\n".join(
                    f"- {c.claim_text} ({c.source_organization or c.source_url}, {c.publication_date.isoformat() if c.publication_date else 'date N/A'})"
                    for c in verified_claims[:5]
                )
                or "No verified official press releases beyond stored source citations."
            ),
            "images_and_visual_evidence": media_text,
            "geographic_and_connectivity_analysis": (
                (project.connectivity_benefits or "Connectivity linkages across regional arterials and transit hubs require official alignment documentation.")
                + ("\n\nGeographic Validation & Chainage Checks:\n" + "\n".join(geo_validation_lines) if geo_validation_lines else "")
            ),
            "stepsstone_location_impact": (
                "\n".join(geo_validation_lines) if geo_validation_lines else loc_list_text
            ),
            "real_estate_intelligence": (
                project.real_estate_impact
                or "Corridor catchment relevance is exploratory and depends on verified alignment and execution; no price appreciation is implied."
            ),
            "business_and_development_opportunities": (
                f"Monitor catchment corridors around {', '.join(m.location.name if m.location else str(m.location_id) for m in mappings) or (project.primary_location or 'target Chennai zones')} after statutory approvals and tender milestones are confirmed."
            ),
            "risks_delays_and_dependencies": (
                "\n".join(
                    f"- {c.claim_text} ({c.source_url})"
                    for c in verified_claims + unverified_claims
                    if c.claim_category == "delay_or_dispute"
                )
                or "Key dependencies include land acquisition, statutory clearances, budget disbursement, and conflicting-claim resolution."
            )
            + (f"\n\nCONFLICTING EVIDENCE:\n{conflict_text}" if conflicting_claims else ""),
            "verified_facts": "VERIFIED FACTS:\n" + "\n".join(f"- {f}" for f in verified_facts),
            "ai_assessments": "AI OR DETERMINISTIC ASSESSMENTS:\n" + "\n".join(f"- {a}" for a in ai_assessments),
            "missing_information_and_research_gaps": (
                "MISSING INFORMATION:\n"
                + (
                    "\n".join(f"- Missing / Unconfirmed: {g}" for g in combined_gaps)
                    if combined_gaps
                    else "- No major metadata gaps flagged."
                )
                + (
                    f"\n\nUNVERIFIED INFORMATION Pending Official Corroboration:\n{unverified_text}"
                    if unverified_claims
                    else ""
                )
            ),
            "recommended_monitoring_actions": (
                f"Review official updates from {', '.join(strategy_orgs)} on the 15-day research cycle; verify tender awards and missing timeline/budget fields."
            ),
            "sources_and_evidence_audit": (
                f"PROJECT VERIFICATION SUMMARY:\n{ver_summary_header}\n\n"
                f"OFFICIAL VS SECONDARY SOURCES ({len(sources)}):\n{sources_text}\n\n"
                f"CONFLICTING EVIDENCE:\n{conflict_text}"
            ),
            "management_conclusion": (
                f"Project '{project.project_name}' holds '{project.verification_status}' stored verification "
                f"(Phase 5 deterministic score: {ver_audit.verification_score if ver_audit else 'N/A'}/100) "
                f"with {len(sources)} recorded source(s) and {len(conflicting_claims)} conflict(s). "
                "Confidence reflects source quality and completeness only — not probability of project completion."
            ),
        }

        sections_out: list[dict[str, Any]] = []
        # Deterministic audit sections NEVER let AI replace raw evidence/media/sources/conflicts
        always_db_authoritative = {
            "images_and_visual_evidence",
            "stepsstone_location_impact",
            "verified_facts",
            "ai_assessments",
            "missing_information_and_research_gaps",
            "sources_and_evidence_audit",
        }
        for key in selected_keys:
            ai_sec = ai_sec_map.get(key)
            if key not in always_db_authoritative and ai_sec and ai_sec.content.strip():
                content = ai_sec.content.strip()
                sec_sources = ai_sec.source_urls or source_urls_all
            else:
                content = deterministic_defaults.get(key, "Not available.")
                sec_sources = source_urls_all

            sections_out.append(
                {
                    "key": key,
                    "title": _section_title(project.category, key),
                    "content": content,
                    "authoritative_db_section": key in always_db_authoritative,
                    "source_urls": sec_sources,
                }
            )

        return {
            "sections": sections_out,
            "verified_facts": verified_facts,
            "ai_assessments": ai_assessments,
            "missing_gaps": combined_gaps,
        }
