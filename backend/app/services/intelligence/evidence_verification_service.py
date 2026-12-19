"""Deterministic Claim-Level & Project-Level Evidence Verification Engine (Phase 5)."""

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Optional
from urllib.parse import urlparse

from app.models.enums import (
    ClaimRelationship,
    ClaimVerificationOutcome,
    SourceTier,
    VerificationStatus,
)
from app.models.infrastructure import InfrastructureProject, InfrastructureSource
from app.models.research_engine import ProjectEvidenceClaim
from app.services.research.extraction_validator import (
    BLOCKED_PLACEHOLDER_DOMAINS,
    OFFICIAL_DOMAINS,
    REPUTABLE_NEWS_DOMAINS,
)

# Explicit domain sets for the 6-tier source reliability hierarchy
GOVERNMENT_TENDER_PORTAL_DOMAINS: tuple[str, ...] = (
    "etenders.gov.in",
    "eprocure.gov.in",
    "gem.gov.in",
    "tenders.gov.in",
    "tntenders.gov.in",
    "etenders.tn.nic.in",
)

OFFICIAL_IMPLEMENTING_AGENCY_DOMAINS: tuple[str, ...] = (
    "chennaimetrorail.org",
    "nhai.gov.in",
    "cmdachennai.gov.in",
    "chennaicorporation.gov.in",
    "aai.aero",
    "indianrailways.gov.in",
    "sr.indianrailways.gov.in",
    "chennaiport.gov.in",
    "sagarmala.gov.in",
    "sipcot.tn.gov.in",
    "elcot.in",
    "tidco.com",
    "tnhighways.tn.gov.in",
    "cmwssb.tn.gov.in",
    "twadboard.tn.gov.in",
)

OFFICIAL_GOVERNMENT_DOC_DOMAINS: tuple[str, ...] = (
    "gov.in",
    "nic.in",
    "sansad.in",
    "mospi.gov.in",
    "pib.gov.in",
    "morth.nic.in",
    "tn.gov.in",
)

TENDER_AGGREGATOR_SECONDARY_DOMAINS: tuple[str, ...] = (
    "tenderkart.in",
    "asiantender.com",
    "tendertiger.co.in",
    "tendertiger.com",
    "biharinfratales.com",
    "tender247.com",
    "tendersontime.com",
)

VERIFICATION_SCORE_DISCLAIMER = (
    "Verification score reflects source reliability, claim corroboration, and provenance "
    "completeness ONLY and is NOT the probability of project completion or timeline certainty."
)

SOURCE_TIER_LABELS: dict[str, str] = {
    SourceTier.OFFICIAL_GOVERNMENT_DOCUMENT.value: "Official Government Document",
    SourceTier.OFFICIAL_IMPLEMENTING_AGENCY.value: "Official Implementing Agency",
    SourceTier.GOVERNMENT_TENDER_PORTAL.value: "Government Tender Portal",
    SourceTier.REPUTABLE_NEWS_PUBLICATION.value: "Reputable News Publication",
    SourceTier.OTHER_SECONDARY_SOURCE.value: "Secondary / Aggregator Source",
    SourceTier.UNVERIFIED_OR_UNAVAILABLE.value: "Unverified / Unavailable Source",
}

OFFICIAL_TIERS = {
    SourceTier.OFFICIAL_GOVERNMENT_DOCUMENT.value,
    SourceTier.OFFICIAL_IMPLEMENTING_AGENCY.value,
    SourceTier.GOVERNMENT_TENDER_PORTAL.value,
}


def classify_source_tier(url: Optional[str]) -> tuple[bool, Optional[str], str, bool, str]:
    """Classify a source URL into the 6-tier Phase 5 taxonomy without API calls.

    Returns: (is_valid_url, domain, source_tier, is_official, subtype_note)
    """
    if not url or not url.strip():
        return False, None, SourceTier.UNVERIFIED_OR_UNAVAILABLE.value, False, "empty_or_missing_url"

    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False, None, SourceTier.UNVERIFIED_OR_UNAVAILABLE.value, False, "malformed_url"

    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False, None, SourceTier.UNVERIFIED_OR_UNAVAILABLE.value, False, "invalid_scheme_or_host"

    domain = parsed.netloc.lower().split(":")[0]
    if domain.startswith("www."):
        domain = domain[4:]

    if any(domain == bad or domain.endswith(f".{bad}") for bad in BLOCKED_PLACEHOLDER_DOMAINS):
        return False, domain, SourceTier.UNVERIFIED_OR_UNAVAILABLE.value, False, "blocked_placeholder_domain"

    if any(domain == tp or domain.endswith(f".{tp}") for tp in GOVERNMENT_TENDER_PORTAL_DOMAINS):
        return True, domain, SourceTier.GOVERNMENT_TENDER_PORTAL.value, True, "official_tender_portal"

    if any(domain == ag or domain.endswith(f".{ag}") for ag in OFFICIAL_IMPLEMENTING_AGENCY_DOMAINS):
        return True, domain, SourceTier.OFFICIAL_IMPLEMENTING_AGENCY.value, True, "implementing_agency"

    if any(domain == gd or domain.endswith(f".{gd}") for gd in OFFICIAL_GOVERNMENT_DOC_DOMAINS):
        return True, domain, SourceTier.OFFICIAL_GOVERNMENT_DOCUMENT.value, True, "government_document"

    if any(domain == off or domain.endswith(f".{off}") for off in OFFICIAL_DOMAINS):
        return True, domain, SourceTier.OFFICIAL_IMPLEMENTING_AGENCY.value, True, "official_domain"

    if any(domain == news or domain.endswith(f".{news}") for news in REPUTABLE_NEWS_DOMAINS):
        return True, domain, SourceTier.REPUTABLE_NEWS_PUBLICATION.value, False, "news_publication"

    if any(domain == agg or domain.endswith(f".{agg}") for agg in TENDER_AGGREGATOR_SECONDARY_DOMAINS):
        return (
            True,
            domain,
            SourceTier.OTHER_SECONDARY_SOURCE.value,
            False,
            "tender_aggregator_not_official",
        )

    return True, domain, SourceTier.OTHER_SECONDARY_SOURCE.value, False, "secondary_web_source"


def _salient_tokens(text: Optional[str]) -> set[str]:
    if not text:
        return set()
    words = re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", text.lower())
    stop = {
        "the", "and", "for", "with", "from", "near", "that", "this", "are", "was", "were",
        "will", "have", "has", "not", "into", "over", "under", "india", "chennai", "tamil",
        "nadu", "project", "projects", "road", "highway", "official", "news", "amp", "story",
    }
    return {w for w in words if len(w) > 2 and w not in stop}


def _extract_numeric_tokens(text: Optional[str]) -> set[str]:
    if not text:
        return set()
    return set(re.findall(r"\b\d+(?:\.\d+)?\b", text))


def compute_syndication_group(
    *,
    title: Optional[str],
    excerpt: Optional[str],
    published_date: Optional[date],
    existing_anchors: list[dict[str, Any]],
) -> tuple[Optional[str], bool]:
    """Detect whether an article/excerpt repeats an existing secondary report.

    Multiple outlets rewriting the same original story within +/- 4 days with high
    factual/numeric overlap share a `syndication_group` and only the first counts as an
    independent secondary report.
    """
    cand_tokens = _salient_tokens(f"{title or ''} {excerpt or ''}")
    cand_nums = _extract_numeric_tokens(f"{title or ''} {excerpt or ''}")
    if not cand_tokens:
        return None, False

    for anchor in existing_anchors:
        anch_tokens = anchor["tokens"]
        anch_nums = anchor["nums"]
        anch_date: Optional[date] = anchor.get("published_date")
        if not anch_tokens:
            continue

        # Date proximity check when both dates exist (>7 days apart likely distinct update)
        if published_date and anch_date and abs((published_date - anch_date).days) > 7:
            continue

        union = len(cand_tokens | anch_tokens)
        jaccard = len(cand_tokens & anch_tokens) / union if union else 0.0
        shared_nums = len(cand_nums & anch_nums)
        if jaccard >= 0.42 or (jaccard >= 0.25 and shared_nums >= 2):
            return anchor["group_id"], True

    seed = f"{sorted(cand_tokens)[:8]}|{published_date.isoformat() if published_date else 'nodate'}"
    group_id = "syn_" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]
    existing_anchors.append(
        {
            "group_id": group_id,
            "tokens": cand_tokens,
            "nums": cand_nums,
            "published_date": published_date,
        }
    )
    return group_id, False


def check_claim_source_relevance(
    *,
    claim_text: str,
    claim_category: str,
    extracted_value: Optional[str],
    supporting_evidence: Optional[str],
    source_title: Optional[str],
) -> tuple[bool, str]:
    """Ensure a cited source actually contains relevant supporting evidence for the claim."""
    evidence_blob = f"{supporting_evidence or ''} {source_title or ''}".strip()
    if not evidence_blob:
        return False, "No supporting excerpt or source title provided to verify claim."

    if extracted_value:
        val_nums = _extract_numeric_tokens(extracted_value)
        ev_nums = _extract_numeric_tokens(evidence_blob)
        val_tokens = _salient_tokens(extracted_value)
        ev_tokens = _salient_tokens(evidence_blob)
        if val_nums and not (val_nums & ev_nums):
            # Allow text-based match only if substantial semantic tokens overlap
            if len(val_tokens & ev_tokens) == 0:
                return (
                    False,
                    f"Extracted value '{extracted_value}' not corroborated in cited excerpt/title.",
                )

    claim_tokens = _salient_tokens(claim_text)
    ev_tokens = _salient_tokens(evidence_blob)
    if claim_tokens and ev_tokens and len(claim_tokens & ev_tokens) >= 1:
        return True, "Cited excerpt/title contains directly relevant claim terms."

    if claim_category in {"general", "status", "tender", "location"} and len(evidence_blob) >= 20:
        return True, "Cited source metadata provides general context for claim category."

    return False, "Cited source text does not demonstrably support this specific claim."


@dataclass
class EvaluatedSourceAudit:
    source_id: Optional[int]
    source_url: str
    source_domain: Optional[str]
    source_title: Optional[str]
    source_organization: Optional[str]
    source_tier: str
    source_tier_label: str
    is_official: bool
    subtype_note: str
    published_date: Optional[date]
    syndication_group: Optional[str]
    is_syndicated_copy: bool
    counts_as_independent: bool


@dataclass
class EvaluatedClaimAudit:
    claim_id: Optional[int]
    claim_category: str
    claim_text: str
    extracted_value: Optional[str]
    source_url: str
    source_organization: Optional[str]
    source_tier: str
    publication_date: Optional[date]
    retrieved_at: Optional[Any]
    supporting_evidence: Optional[str]
    relationship_type: str
    verification_outcome: str
    is_conflicting: bool
    is_independent_confirmation: bool
    syndication_group: Optional[str]
    confidence_rationale: str


@dataclass
class ProjectVerificationAuditResult:
    """Complete deterministic verification audit for a project (read-only safe)."""

    project_id: int
    stored_verification_status: str
    recommended_verification_status: str
    status_discrepancy_detected: bool
    status_discrepancy_note: Optional[str]
    verification_score: float
    verification_score_rationale: str
    verification_breakdown: dict[str, Any]
    disclaimer: str
    official_sources_count: int
    tender_portal_sources_count: int
    independent_news_count: int
    syndicated_news_count: int
    secondary_aggregator_count: int
    unverified_sources_count: int
    verified_claims_count: int
    secondary_claims_count: int
    conflicting_claims_count: int
    unverified_claims_count: int
    evaluated_sources: list[EvaluatedSourceAudit] = field(default_factory=list)
    evaluated_claims: list[EvaluatedClaimAudit] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


class EvidenceVerificationService:
    """Deterministic evaluator for source reliability, claim verification, syndication, and scores."""

    def audit_project(
        self,
        *,
        project: InfrastructureProject,
        sources: list[InfrastructureSource],
        claims: list[ProjectEvidenceClaim],
        tenders_count: int = 0,
    ) -> ProjectVerificationAuditResult:
        """Compute deterministic verification classification and transparent 0-100 score.

        Works purely on in-memory ORM objects with zero DB writes and zero external API calls.
        """
        secondary_anchors: list[dict[str, Any]] = []
        evaluated_sources: list[EvaluatedSourceAudit] = []
        source_by_url: dict[str, EvaluatedSourceAudit] = {}

        # Sort official first, then dated earliest so original report becomes syndication anchor
        ordered_sources = sorted(
            sources,
            key=lambda s: (
                0 if classify_source_tier(s.source_url)[3] else 1,
                s.published_date or date.max,
                s.id or 0,
            ),
        )

        for src in ordered_sources:
            ok, dom, tier, is_off, subnote = classify_source_tier(src.source_url)
            if not ok:
                tier = SourceTier.UNVERIFIED_OR_UNAVAILABLE.value
                is_off = False

            syn_group: Optional[str] = None
            is_syn_copy = False
            if tier in (
                SourceTier.REPUTABLE_NEWS_PUBLICATION.value,
                SourceTier.OTHER_SECONDARY_SOURCE.value,
            ):
                syn_group, is_syn_copy = compute_syndication_group(
                    title=src.source_title,
                    excerpt=src.supporting_evidence,
                    published_date=src.published_date,
                    existing_anchors=secondary_anchors,
                )

            item = EvaluatedSourceAudit(
                source_id=src.id,
                source_url=src.source_url,
                source_domain=dom or src.source_domain,
                source_title=src.source_title,
                source_organization=src.source_organization,
                source_tier=tier,
                source_tier_label=SOURCE_TIER_LABELS.get(tier, tier),
                is_official=is_off,
                subtype_note=subnote,
                published_date=src.published_date,
                syndication_group=syn_group,
                is_syndicated_copy=is_syn_copy,
                counts_as_independent=(not is_syn_copy)
                and tier != SourceTier.UNVERIFIED_OR_UNAVAILABLE.value,
            )
            evaluated_sources.append(item)
            source_by_url[src.source_url] = item

        # Count distinct source tiers & independence
        official_doc_agency_cnt = sum(
            1
            for s in evaluated_sources
            if s.source_tier
            in (
                SourceTier.OFFICIAL_GOVERNMENT_DOCUMENT.value,
                SourceTier.OFFICIAL_IMPLEMENTING_AGENCY.value,
            )
        )
        tender_portal_cnt = sum(
            1
            for s in evaluated_sources
            if s.source_tier == SourceTier.GOVERNMENT_TENDER_PORTAL.value
        )
        independent_news_cnt = sum(
            1
            for s in evaluated_sources
            if s.source_tier == SourceTier.REPUTABLE_NEWS_PUBLICATION.value
            and s.counts_as_independent
        )
        syndicated_news_cnt = sum(
            1
            for s in evaluated_sources
            if s.source_tier
            in (
                SourceTier.REPUTABLE_NEWS_PUBLICATION.value,
                SourceTier.OTHER_SECONDARY_SOURCE.value,
            )
            and s.is_syndicated_copy
        )
        secondary_agg_cnt = sum(
            1
            for s in evaluated_sources
            if s.source_tier == SourceTier.OTHER_SECONDARY_SOURCE.value
        )
        unverified_src_cnt = sum(
            1
            for s in evaluated_sources
            if s.source_tier == SourceTier.UNVERIFIED_OR_UNAVAILABLE.value
        )

        # Evaluate each claim individually
        evaluated_claims: list[EvaluatedClaimAudit] = []
        claim_anchors: list[dict[str, Any]] = []
        verified_claims_cnt = 0
        secondary_claims_cnt = 0
        conflicting_claims_cnt = 0
        unverified_claims_cnt = 0

        for cl in claims:
            src_audit = source_by_url.get(cl.source_url)
            if src_audit is not None:
                tier = src_audit.source_tier
                is_off = src_audit.is_official
                src_title = src_audit.source_title
                syn_group = src_audit.syndication_group
                is_syn_src = src_audit.is_syndicated_copy
            else:
                ok, _, tier, is_off, _ = classify_source_tier(cl.source_url)
                if not ok:
                    tier = SourceTier.UNVERIFIED_OR_UNAVAILABLE.value
                    is_off = False
                src_title = None
                syn_group = None
                is_syn_src = False

            supports_claim, rel_reason = check_claim_source_relevance(
                claim_text=cl.claim_text,
                claim_category=cl.claim_category,
                extracted_value=cl.extracted_value,
                supporting_evidence=cl.supporting_evidence,
                source_title=src_title,
            )

            # Determine claim-level syndication across claims in the same category/value
            is_indep_claim = not is_syn_src
            if not is_off and tier != SourceTier.UNVERIFIED_OR_UNAVAILABLE.value:
                c_syn, c_is_copy = compute_syndication_group(
                    title=cl.claim_text,
                    excerpt=cl.supporting_evidence,
                    published_date=cl.publication_date,
                    existing_anchors=claim_anchors,
                )
                if not syn_group:
                    syn_group = c_syn
                if c_is_copy:
                    is_indep_claim = False

            if cl.is_conflicting:
                relationship = ClaimRelationship.CONTRADICTING.value
                outcome = ClaimVerificationOutcome.CONFLICTING.value
                rationale = (
                    f"Conflicting evidence retained: {cl.conflict_explanation or cl.claim_text}. "
                    f"Source tier: {SOURCE_TIER_LABELS.get(tier, tier)}."
                )
                conflicting_claims_cnt += 1
            elif tier == SourceTier.UNVERIFIED_OR_UNAVAILABLE.value or not supports_claim:
                relationship = (
                    ClaimRelationship.NEUTRAL.value
                    if tier != SourceTier.UNVERIFIED_OR_UNAVAILABLE.value and not supports_claim
                    else ClaimRelationship.SUPPORTING.value
                )
                outcome = ClaimVerificationOutcome.UNVERIFIED_UNAVAILABLE.value
                rationale = (
                    f"Unverified ({SOURCE_TIER_LABELS.get(tier, tier)}): {rel_reason}"
                )
                unverified_claims_cnt += 1
            elif tier in (
                SourceTier.OFFICIAL_GOVERNMENT_DOCUMENT.value,
                SourceTier.OFFICIAL_IMPLEMENTING_AGENCY.value,
            ):
                relationship = ClaimRelationship.SUPPORTING.value
                outcome = ClaimVerificationOutcome.OFFICIALLY_VERIFIED.value
                rationale = f"Verified by {SOURCE_TIER_LABELS[tier]} ({cl.source_url}). {rel_reason}"
                verified_claims_cnt += 1
            elif tier == SourceTier.GOVERNMENT_TENDER_PORTAL.value:
                relationship = ClaimRelationship.SUPPORTING.value
                outcome = ClaimVerificationOutcome.TENDER_PORTAL_VERIFIED.value
                rationale = f"Verified via official Government Tender Portal ({cl.source_url}). {rel_reason}"
                verified_claims_cnt += 1
            elif tier == SourceTier.REPUTABLE_NEWS_PUBLICATION.value:
                relationship = ClaimRelationship.SUPPORTING.value
                # Check if another genuinely independent source supports the same claim category
                other_indep_for_cat = any(
                    other.id != cl.id
                    and other.claim_category == cl.claim_category
                    and not other.is_conflicting
                    and other.source_url != cl.source_url
                    and not (
                        source_by_url.get(other.source_url)
                        and source_by_url[other.source_url].is_syndicated_copy
                    )
                    for other in claims
                )
                if other_indep_for_cat and is_indep_claim:
                    outcome = ClaimVerificationOutcome.SECONDARY_CORROBORATED.value
                    rationale = (
                        f"Secondary-corroborated across independent reports ({SOURCE_TIER_LABELS[tier]}); "
                        "not equivalent to official documentation."
                    )
                else:
                    outcome = ClaimVerificationOutcome.SINGLE_SECONDARY_REPORT.value
                    rationale = (
                        f"Single/syndicated news report ({SOURCE_TIER_LABELS[tier]}); requires official "
                        "government or tender-portal corroboration."
                    )
                secondary_claims_cnt += 1
            else:
                relationship = ClaimRelationship.SUPPORTING.value
                outcome = ClaimVerificationOutcome.SINGLE_SECONDARY_REPORT.value
                rationale = (
                    f"Secondary/aggregator source only ({SOURCE_TIER_LABELS[tier]}); requires primary "
                    "government or official tender confirmation."
                )
                secondary_claims_cnt += 1

            evaluated_claims.append(
                EvaluatedClaimAudit(
                    claim_id=cl.id,
                    claim_category=cl.claim_category,
                    claim_text=cl.claim_text,
                    extracted_value=cl.extracted_value,
                    source_url=cl.source_url,
                    source_organization=cl.source_organization,
                    source_tier=tier,
                    publication_date=cl.publication_date,
                    retrieved_at=cl.retrieved_at,
                    supporting_evidence=cl.supporting_evidence,
                    relationship_type=relationship,
                    verification_outcome=outcome,
                    is_conflicting=cl.is_conflicting,
                    is_independent_confirmation=is_indep_claim,
                    syndication_group=syn_group,
                    confidence_rationale=rationale,
                )
            )

        # Transparent Verification Score Calculation (0 - 100)
        # Component 1: Source Authority & Diversity (0 - 45)
        source_points = 0.0
        if official_doc_agency_cnt >= 2 or (official_doc_agency_cnt >= 1 and tender_portal_cnt >= 1):
            source_points = 45.0
        elif official_doc_agency_cnt == 1:
            source_points = 38.0
        elif tender_portal_cnt >= 1:
            source_points = 35.0
        elif independent_news_cnt >= 2:
            source_points = 26.0
        elif independent_news_cnt == 1:
            source_points = 18.0
        elif secondary_agg_cnt >= 1:
            source_points = 10.0

        # Multi-source diversity bonus (only independent non-syndicated additions, max +4 within 45 cap)
        if official_doc_agency_cnt >= 1 and independent_news_cnt >= 1:
            source_points = min(45.0, source_points + 4.0)

        # Component 2: Claim-Level Support Ratio (0 - 35)
        if evaluated_claims:
            outcome_weights = {
                ClaimVerificationOutcome.OFFICIALLY_VERIFIED.value: 1.0,
                ClaimVerificationOutcome.TENDER_PORTAL_VERIFIED.value: 0.9,
                ClaimVerificationOutcome.SECONDARY_CORROBORATED.value: 0.65,
                ClaimVerificationOutcome.SINGLE_SECONDARY_REPORT.value: 0.35,
                ClaimVerificationOutcome.CONFLICTING.value: 0.0,
                ClaimVerificationOutcome.UNVERIFIED_UNAVAILABLE.value: 0.0,
            }
            weighted_sum = sum(outcome_weights.get(c.verification_outcome, 0.0) for c in evaluated_claims)
            claim_points = round(35.0 * (weighted_sum / len(evaluated_claims)), 1)
        else:
            # Rule: Do NOT award high claim points when zero claim-level evidence has been audited
            claim_points = 12.0 if (official_doc_agency_cnt + tender_portal_cnt) > 0 else 5.0 if evaluated_sources else 0.0

        # Component 3: Provenance & Metadata Completeness (0 - 20)
        provenance_points = 0.0
        if any(s.published_date is not None for s in evaluated_sources) or project.announcement_date is not None:
            provenance_points += 7.0
        if project.announcing_authority and project.primary_location:
            provenance_points += 6.0
        if project.estimated_cost or project.expected_completion_date or tenders_count > 0:
            provenance_points += 4.0
        indep_total = sum(1 for s in evaluated_sources if s.counts_as_independent)
        if indep_total >= 2:
            provenance_points += 3.0

        # Component 4: Conflict Deduction (0 to -25)
        conflict_penalty = float(min(25, conflicting_claims_cnt * 12))

        raw_score = source_points + claim_points + provenance_points - conflict_penalty
        score = round(max(0.0, min(100.0, raw_score)), 1)

        # Project-Level Verification Status Recommendation (Strict Rules)
        notes: list[str] = []
        has_any_official = (official_doc_agency_cnt + tender_portal_cnt) > 0
        has_only_secondary_or_news = (not has_any_official) and (
            independent_news_cnt + secondary_agg_cnt > 0
        )

        if len(evaluated_sources) == 0 or (
            official_doc_agency_cnt + tender_portal_cnt + independent_news_cnt + secondary_agg_cnt == 0
        ):
            recommended_status = VerificationStatus.UNVERIFIED.value
            notes.append("No verified official, tender, or reputable news source stored.")
        elif conflicting_claims_cnt > 0:
            recommended_status = VerificationStatus.PARTIALLY_VERIFIED.value
            notes.append(
                f"{conflicting_claims_cnt} unresolved conflicting claim(s) prevent full project verification."
            )
        elif has_only_secondary_or_news:
            recommended_status = VerificationStatus.PARTIALLY_VERIFIED.value
            notes.append(
                "Supported only by news or secondary reporting; requires official government, implementing-agency, or government tender portal evidence for full verification."
            )
        elif has_any_official and score >= 55.0 and len(evaluated_sources) >= 1:
            if not evaluated_claims and len(evaluated_sources) == 1:
                recommended_status = VerificationStatus.PARTIALLY_VERIFIED.value
                notes.append(
                    "Single official source recorded without claim-level breakdown; recommended as Partially Verified until claim-level extraction or corroboration is completed."
                )
            else:
                recommended_status = VerificationStatus.VERIFIED.value
        else:
            recommended_status = VerificationStatus.PARTIALLY_VERIFIED.value

        if syndicated_news_cnt > 0:
            notes.append(
                f"{syndicated_news_cnt} source(s) detected as syndicated/duplicate echoes and excluded from independent confirmation count."
            )

        stored_status = project.verification_status or VerificationStatus.UNVERIFIED.value
        discrepancy = stored_status != recommended_status
        discrepancy_note: Optional[str] = None
        if discrepancy:
            discrepancy_note = (
                f"Stored verification_status is '{stored_status}', whereas deterministic Phase 5 audit "
                f"recommends '{recommended_status}' (score {score}/100)."
            )

        breakdown = {
            "source_authority_points": source_points,
            "source_authority_max": 45.0,
            "claim_corroboration_points": claim_points,
            "claim_corroboration_max": 35.0,
            "provenance_completeness_points": provenance_points,
            "provenance_completeness_max": 20.0,
            "conflict_penalty_points": conflict_penalty,
            "formula": "min(100, max(0, source_authority + claim_corroboration + provenance_completeness - conflict_penalty))",
            "independent_sources_count": indep_total,
            "official_tier_sources_count": official_doc_agency_cnt + tender_portal_cnt,
            "syndicated_duplicate_sources_count": syndicated_news_cnt,
            "total_claims_evaluated": len(evaluated_claims),
        }

        rationale = (
            f"Verification Score {score}/100 = Source Authority ({source_points}/45) + "
            f"Claim Support ({claim_points}/35) + Provenance ({provenance_points}/20)"
            + (f" - Conflict Penalty ({conflict_penalty})" if conflict_penalty > 0 else "")
            + f". Official sources: {official_doc_agency_cnt}, Govt Tender Portals: {tender_portal_cnt}, "
            f"Independent News: {independent_news_cnt}, Syndicated Duplicates: {syndicated_news_cnt}, "
            f"Other Secondary: {secondary_agg_cnt}."
        )

        return ProjectVerificationAuditResult(
            project_id=project.id,
            stored_verification_status=stored_status,
            recommended_verification_status=recommended_status,
            status_discrepancy_detected=discrepancy,
            status_discrepancy_note=discrepancy_note,
            verification_score=score,
            verification_score_rationale=rationale,
            verification_breakdown=breakdown,
            disclaimer=VERIFICATION_SCORE_DISCLAIMER,
            official_sources_count=official_doc_agency_cnt,
            tender_portal_sources_count=tender_portal_cnt,
            independent_news_count=independent_news_cnt,
            syndicated_news_count=syndicated_news_cnt,
            secondary_aggregator_count=secondary_agg_cnt,
            unverified_sources_count=unverified_src_cnt,
            verified_claims_count=verified_claims_cnt,
            secondary_claims_count=secondary_claims_cnt,
            conflicting_claims_count=conflicting_claims_cnt,
            unverified_claims_count=unverified_claims_cnt,
            evaluated_sources=evaluated_sources,
            evaluated_claims=evaluated_claims,
            notes=notes,
        )
