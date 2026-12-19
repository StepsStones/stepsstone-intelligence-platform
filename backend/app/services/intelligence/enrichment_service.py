"""Safe, non-destructive enrichment, claim verification, conflict detection, and media persistence."""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import ConfidenceLevel, MediaType, VerificationStatus
from app.models.infrastructure import (
    InfrastructureProject,
    InfrastructureSource,
    ProjectLocationMapping,
    ProjectStatusHistory,
)
from app.models.research_engine import ProjectEvidenceClaim, ProjectMedia
from app.services.intelligence.evidence_verification_service import (
    EvidenceVerificationService,
    classify_source_tier,
)
from app.services.intelligence.lifecycle_change_detector import LifecycleChangeDetector
from app.services.intelligence.location_intelligence import (
    LocationMatch,
    evaluate_project_geography,
)
from app.services.research.deep_research_agent import DeepResearchExecutionOutput
from app.services.research.extraction_validator import (
    classify_source_url,
    clean_optional_text,
    normalize_status,
    parse_optional_date,
    sanitize_real_estate_impact,
)

logger = logging.getLogger(__name__)

VERIFICATION_RANK = {
    VerificationStatus.UNVERIFIED.value: 0,
    VerificationStatus.PARTIALLY_VERIFIED.value: 1,
    VerificationStatus.VERIFIED.value: 2,
}

VALID_MEDIA_TYPES = {m.value for m in MediaType}
TRACKED_CONFLICT_CATEGORIES = {
    "budget": "estimated_cost",
    "estimated_cost": "estimated_cost",
    "timeline": "expected_completion_date",
    "expected_completion_date": "expected_completion_date",
    "status": "status",
    "authority": "announcing_authority",
}


def _normalize_compare_value(val: Optional[str]) -> str:
    if not val:
        return ""
    cleaned = re.sub(r"[^a-z0-9.]+", " ", val.lower()).strip()
    return " ".join(cleaned.split())


def compute_project_completeness(project: InfrastructureProject, has_official_source: bool) -> float:
    """Compute a 0.0-1.0 project record completeness indicator from non-null core metadata."""
    checks = [
        (bool(project.description), 0.18),
        (bool(project.announcing_authority), 0.14),
        (project.announcement_date is not None, 0.12),
        (bool(project.expected_completion_date), 0.12),
        (bool(project.estimated_cost), 0.12),
        (bool(project.primary_location), 0.10),
        (bool(project.district), 0.06),
        (bool(project.connectivity_benefits), 0.08),
        (has_official_source, 0.08),
    ]
    score = sum(weight for present, weight in checks if present)
    return round(min(1.0, max(0.0, score)), 2)


@dataclass
class EnrichmentSummary:
    """Structured audit outcome from enriching an existing project after Deep Research."""

    project: InfrastructureProject
    new_sources_added: int = 0
    new_claims_saved: int = 0
    new_media_saved: int = 0
    new_facts_found: int = 0
    facts_updated: int = 0
    conflicting_claims_count: int = 0
    changed_fields: dict[str, dict[str, Any]] = field(default_factory=dict)
    location_classifications: list[LocationMatch] = field(default_factory=list)
    missing_gaps: list[str] = field(default_factory=list)


class ProjectEnrichmentService:
    """Compares Deep Research findings against DB records while preserving verified history."""

    def apply_deep_research(
        self,
        db: Session,
        *,
        project: InfrastructureProject,
        deep_output: DeepResearchExecutionOutput,
        research_run_id: Optional[int] = None,
    ) -> EnrichmentSummary:
        now = datetime.now(timezone.utc)
        extraction = deep_output.extraction
        cited_urls = {c.url.strip() for c in deep_output.citations if c.url}

        summary = EnrichmentSummary(
            project=project,
            missing_gaps=list(extraction.missing_information_gaps or []),
        )

        # 1. Discover & persist verified sources (preserving existing rows)
        existing_sources = list(
            db.scalars(
                select(InfrastructureSource).where(InfrastructureSource.project_id == project.id)
            ).all()
        )
        source_by_url: dict[str, InfrastructureSource] = {
            s.source_url: s for s in existing_sources
        }
        source_meta_by_url: dict[str, tuple[str, bool, str]] = {
            s.source_url: (
                s.source_type or "other",
                s.is_official,
                s.verification_status or VerificationStatus.UNVERIFIED.value,
            )
            for s in existing_sources
        }

        for raw_src in extraction.discovered_sources:
            clean_url = (raw_src.source_url or "").strip()[:2048]
            ok, domain, stype, is_official = classify_source_url(clean_url)
            _, _, src_tier, _, _ = classify_source_tier(clean_url)
            if not ok or not domain:
                continue

            ver_status = self._determine_source_verification(
                stype=stype,
                is_official=is_official,
                in_citations=(not cited_urls or clean_url in cited_urls),
            )
            conf_assess = (
                ConfidenceLevel.HIGH.value
                if is_official
                else ConfidenceLevel.MEDIUM.value
                if stype == "news"
                else ConfidenceLevel.LOW.value
            )
            pub_date = parse_optional_date(raw_src.published_date)
            org = clean_optional_text(raw_src.source_organization, max_length=255)
            evidence_note = clean_optional_text(raw_src.supporting_evidence)

            existing_src = source_by_url.get(clean_url)
            if existing_src is None:
                src = InfrastructureSource(
                    project_id=project.id,
                    research_run_id=research_run_id,
                    source_title=clean_optional_text(raw_src.source_title, max_length=500),
                    source_url=clean_url,
                    source_domain=domain[:255],
                    source_type=stype,
                    is_official=is_official,
                    published_date=pub_date,
                    retrieved_at=now,
                    source_organization=org,
                    verification_status=ver_status,
                    source_tier=src_tier,
                    supporting_evidence=evidence_note,
                    confidence_assessment=conf_assess,
                )
                db.add(src)
                db.flush()
                source_by_url[clean_url] = src
                source_meta_by_url[clean_url] = (stype, is_official, ver_status)
                summary.new_sources_added += 1
            else:
                if org and not existing_src.source_organization:
                    existing_src.source_organization = org
                if evidence_note and not existing_src.supporting_evidence:
                    existing_src.supporting_evidence = evidence_note
                if VERIFICATION_RANK.get(ver_status, 0) > VERIFICATION_RANK.get(
                    existing_src.verification_status, 0
                ):
                    existing_src.verification_status = ver_status
                existing_src.confidence_assessment = existing_src.confidence_assessment or conf_assess

        # 2. Persist claim-level evidence & retain conflicting claims explicitly
        existing_claims = list(
            db.scalars(
                select(ProjectEvidenceClaim).where(ProjectEvidenceClaim.project_id == project.id)
            ).all()
        )
        seen_claim_sigs = {
            (c.claim_category.lower(), _normalize_compare_value(c.claim_text), c.source_url)
            for c in existing_claims
        }

        has_official_new_claim = False
        reputable_news_domains: set[str] = {
            s.source_domain for s in source_by_url.values() if s.source_type == "news" and s.source_domain
        }

        for raw_claim in extraction.extracted_claims:
            clean_text = clean_optional_text(raw_claim.claim_text)
            clean_url = (raw_claim.source_url or "").strip()[:2048]
            ok, domain, stype, is_official = classify_source_url(clean_url)
            if not clean_text or not ok or not domain:
                continue

            cat = clean_optional_text(raw_claim.claim_category, max_length=80) or "general"
            cat_key = cat.lower().replace(" ", "_")
            sig = (cat_key, _normalize_compare_value(clean_text), clean_url)
            if sig in seen_claim_sigs:
                continue
            seen_claim_sigs.add(sig)

            # Attach or create underlying source row so FK stays populated
            linked_src = source_by_url.get(clean_url)
            if linked_src is None:
                ver_status = self._determine_source_verification(
                    stype=stype,
                    is_official=is_official,
                    in_citations=(not cited_urls or clean_url in cited_urls),
                )
                linked_src = InfrastructureSource(
                    project_id=project.id,
                    research_run_id=research_run_id,
                    source_url=clean_url,
                    source_domain=domain[:255],
                    source_type=stype,
                    is_official=is_official,
                    retrieved_at=now,
                    source_organization=clean_optional_text(raw_claim.source_organization, max_length=255),
                    verification_status=ver_status,
                )
                db.add(linked_src)
                db.flush()
                source_by_url[clean_url] = linked_src
                summary.new_sources_added += 1

            claim_ver = self._determine_claim_verification(
                stype=stype,
                is_official=is_official,
                in_citations=(not cited_urls or clean_url in cited_urls),
                ai_verified_flag=raw_claim.is_verified_claim,
            )
            if is_official:
                has_official_new_claim = True
            if stype == "news" and domain:
                reputable_news_domains.add(domain)

            extracted_val = clean_optional_text(raw_claim.extracted_value, max_length=500)
            is_conflicting, conflict_group, conflict_note = self._check_claim_conflict(
                project=project,
                prior_claims=existing_claims,
                claim_category=cat_key,
                extracted_value=extracted_val,
                source_url=clean_url,
                source_org=clean_optional_text(raw_claim.source_organization, max_length=255) or domain,
            )

            conf_score = 0.9 if is_official else 0.65 if stype == "news" else 0.35
            conf_label = (
                ConfidenceLevel.HIGH.value
                if is_official
                else ConfidenceLevel.MEDIUM.value
                if stype == "news"
                else ConfidenceLevel.LOW.value
            )

            new_claim = ProjectEvidenceClaim(
                project_id=project.id,
                research_run_id=research_run_id,
                source_id=linked_src.id,
                claim_category=cat_key,
                claim_text=clean_text,
                extracted_value=extracted_val,
                source_organization=clean_optional_text(raw_claim.source_organization, max_length=255)
                or linked_src.source_organization,
                source_url=clean_url,
                publication_date=parse_optional_date(raw_claim.publication_date),
                retrieved_at=now,
                source_type=stype,
                verification_status=claim_ver,
                supporting_evidence=clean_optional_text(raw_claim.supporting_evidence),
                confidence_assessment=conf_label,
                confidence_score=conf_score,
                is_conflicting=is_conflicting,
                conflict_group=conflict_group,
                conflict_explanation=conflict_note,
            )
            db.add(new_claim)
            existing_claims.append(new_claim)
            summary.new_claims_saved += 1
            summary.new_facts_found += 1
            if is_conflicting:
                summary.conflicting_claims_count += 1
                project.has_conflicting_claims = True

        # 3. Persist verified/attributed media without ever accepting fake photos
        existing_media_urls = {
            m.media_url
            for m in db.scalars(select(ProjectMedia).where(ProjectMedia.project_id == project.id)).all()
        }
        for raw_m in extraction.discovered_media:
            media_url = (raw_m.media_url or "").strip()[:2048]
            ok, domain, stype, is_official = classify_source_url(media_url)
            if not ok or not domain or media_url in existing_media_urls:
                continue

            mtype = (raw_m.media_type or MediaType.GEOGRAPHICAL_MAP.value).strip().lower()
            if mtype not in VALID_MEDIA_TYPES:
                mtype = MediaType.GEOGRAPHICAL_MAP.value

            # AI illustrations can never be classified as verified construction photos
            is_ai = mtype == MediaType.AI_ILLUSTRATION.value
            verified_media = (not is_ai) and (is_official or stype == "news")
            ver_status = (
                VerificationStatus.VERIFIED.value
                if is_official and not is_ai
                else VerificationStatus.PARTIALLY_VERIFIED.value
                if stype == "news" and not is_ai
                else VerificationStatus.UNVERIFIED.value
            )
            org = clean_optional_text(raw_m.source_organization, max_length=255) or domain
            default_attr = (
                "AI-generated illustration (NOT a verified photograph or map)"
                if is_ai
                else f"Source: {org} ({mtype.replace('_', ' ')})"
            )

            db.add(
                ProjectMedia(
                    project_id=project.id,
                    research_run_id=research_run_id,
                    media_url=media_url,
                    source_page_url=clean_optional_text(raw_m.source_page_url, max_length=2048),
                    source_organization=org,
                    title=clean_optional_text(raw_m.title, max_length=500),
                    media_type=mtype,
                    published_or_captured_date=parse_optional_date(raw_m.published_or_captured_date),
                    verification_status=ver_status,
                    is_verified=verified_media,
                    attribution_note=clean_optional_text(raw_m.attribution_note) or default_attr,
                    retrieved_at=now,
                )
            )
            existing_media_urls.add(media_url)
            summary.new_media_saved += 1

        # 4. Safe non-destructive metadata enrichment (never silently overwrite verified values)
        prev_status = project.status
        prev_ver = project.verification_status
        has_official_backing = has_official_new_claim or any(
            s.is_official for s in source_by_url.values()
        )
        meta = extraction.updated_metadata

        candidate_updates: list[tuple[str, Any, bool]] = [
            ("description", clean_optional_text(meta.description), False),
            ("announcing_authority", clean_optional_text(meta.announcing_authority, max_length=255), False),
            ("announcement_date", parse_optional_date(meta.announcement_date), False),
            ("expected_completion_date", clean_optional_text(meta.expected_completion_date, max_length=500), True),
            ("estimated_cost", clean_optional_text(meta.estimated_cost, max_length=500), True),
            ("primary_location", clean_optional_text(meta.primary_location, max_length=500), False),
            ("district", clean_optional_text(meta.district, max_length=120), False),
            ("connectivity_benefits", clean_optional_text(meta.connectivity_benefits), False),
            ("real_estate_impact", sanitize_real_estate_impact(meta.possible_real_estate_impact), False),
        ]

        existing_is_verified = project.verification_status == VerificationStatus.VERIFIED.value
        for attr, new_val, allow_official_revision in candidate_updates:
            if new_val is None:
                continue
            old_val = getattr(project, attr)
            if old_val is None or (isinstance(old_val, str) and not old_val.strip()):
                setattr(project, attr, new_val)
                summary.changed_fields[attr] = {
                    "old": None,
                    "new": new_val.isoformat() if hasattr(new_val, "isoformat") else new_val,
                }
                summary.facts_updated += 1
            elif (
                allow_official_revision
                and has_official_new_claim
                and str(old_val) != str(new_val)
            ):
                # Official source revised cost/timeline -> record change while preserving old in history
                summary.changed_fields[attr] = {"old": old_val, "new": new_val}
                setattr(project, attr, new_val)
                summary.facts_updated += 1
            elif existing_is_verified and str(old_val) != str(new_val):
                # Do NOT overwrite previously verified value on weak/unverified claim
                logger.info(
                    "Preserving existing verified %s='%s' on project #%s against uncorroborated '%s'",
                    attr,
                    old_val,
                    project.id,
                    new_val,
                )

        # Status change (only apply status transition if corroborated or project was unverified)
        cleaned_status = clean_optional_text(meta.status)
        if cleaned_status:
            norm_st = normalize_status(cleaned_status)
            if norm_st != project.status and (has_official_new_claim or not existing_is_verified):
                summary.changed_fields["status"] = {"old": project.status, "new": norm_st}
                project.status = norm_st
                summary.facts_updated += 1

        # Verification status upgrade only (never promote news-only sources to verified)
        target_ver = project.verification_status
        if has_official_backing and not summary.conflicting_claims_count:
            target_ver = VerificationStatus.VERIFIED.value
        elif has_official_backing or len(reputable_news_domains) >= 1:
            target_ver = VerificationStatus.PARTIALLY_VERIFIED.value

        if VERIFICATION_RANK.get(target_ver, 0) > VERIFICATION_RANK.get(project.verification_status, 0):
            summary.changed_fields["verification_status"] = {
                "old": project.verification_status,
                "new": target_ver,
            }
            project.verification_status = target_ver
            summary.facts_updated += 1

        # Recompute claim & source audit score deterministically
        db.flush()
        all_sources_now = list(source_by_url.values())
        audit_res = EvidenceVerificationService().audit_project(
            project=project,
            sources=all_sources_now,
            claims=existing_claims,
        )
        project.verification_score = audit_res.verification_score
        project.verification_score_rationale = audit_res.verification_score_rationale
        project.verification_breakdown = audit_res.verification_breakdown
        claim_by_id = {c.id: c for c in existing_claims if c.id is not None}
        for ec in audit_res.evaluated_claims:
            if ec.claim_id and ec.claim_id in claim_by_id:
                c_obj = claim_by_id[ec.claim_id]
                c_obj.source_tier = ec.source_tier
                c_obj.relationship_type = ec.relationship_type
                c_obj.verification_outcome = ec.verification_outcome
                c_obj.confidence_rationale = ec.confidence_rationale
                c_obj.syndication_group = ec.syndication_group
                c_obj.is_independent_confirmation = ec.is_independent_confirmation

        # Record structured Phase 5 lifecycle change events from metadata diffs
        if summary.changed_fields:
            LifecycleChangeDetector().detect_from_metadata_delta(
                db,
                project=project,
                changed_fields=summary.changed_fields,
                source_url=next(iter(source_by_url.keys()), None),
                research_run_id=research_run_id,
            )

        # 5. Update 5-tier StepsStone geographic impact classifications
        ev_dicts = [
            {
                "location_name": ev.location_name,
                "proposed_classification": ev.proposed_classification,
                "evidence_text": ev.evidence_text,
                "coordinates_note": ev.coordinates_note,
            }
            for ev in extraction.location_evidence
        ]
        geo_eval = evaluate_project_geography(db, project=project, location_evidence=ev_dicts)
        summary.location_classifications = geo_eval.all_12_classifications

        existing_mappings = {
            m.location_id: m
            for m in db.scalars(
                select(ProjectLocationMapping).where(ProjectLocationMapping.project_id == project.id)
            ).all()
        }
        for match in geo_eval.mapped_matches:
            existing_map = existing_mappings.get(match.location_id)
            if existing_map is None:
                db.add(
                    ProjectLocationMapping(
                        project_id=project.id,
                        location_id=match.location_id,
                        relevance_type=match.relevance_type,
                        distance_note=match.distance_note,
                        impact_summary=match.impact_summary,
                        impact_classification=match.impact_classification,
                        evidence_basis=match.evidence_basis,
                        coordinates_verified=match.coordinates_verified,
                        chainage_range=match.chainage_range,
                        chainage_consistency_status=match.chainage_consistency_status,
                        chainage_notes=match.chainage_notes,
                        geographic_confidence=match.geographic_confidence,
                        validation_rules_applied=match.validation_rules_applied,
                    )
                )
            else:
                existing_map.impact_classification = match.impact_classification
                if match.evidence_basis:
                    existing_map.evidence_basis = match.evidence_basis
                existing_map.coordinates_verified = (
                    existing_map.coordinates_verified or match.coordinates_verified
                )
                existing_map.chainage_range = match.chainage_range
                existing_map.chainage_consistency_status = match.chainage_consistency_status
                existing_map.chainage_notes = match.chainage_notes
                existing_map.geographic_confidence = match.geographic_confidence
                existing_map.validation_rules_applied = match.validation_rules_applied
                if match.relevance_type != existing_map.relevance_type and match.relevance_type == "direct":
                    existing_map.relevance_type = "direct"

        # 6. Persist audit history if anything changed or new sources/claims arrived
        if summary.changed_fields or summary.new_sources_added or summary.new_claims_saved:
            notes = []
            if summary.changed_fields:
                notes.append(f"Updated fields: {', '.join(summary.changed_fields.keys())}")
            if summary.new_sources_added:
                notes.append(f"Added {summary.new_sources_added} source(s)")
            if summary.new_claims_saved:
                notes.append(f"Recorded {summary.new_claims_saved} evidence claim(s)")
            if summary.conflicting_claims_count:
                notes.append(f"Flagged {summary.conflicting_claims_count} conflicting claim(s)")

            lead_source_url = next(iter(source_by_url.keys()), None)
            db.add(
                ProjectStatusHistory(
                    project_id=project.id,
                    research_run_id=research_run_id,
                    previous_status=prev_status,
                    new_status=project.status,
                    previous_verification_status=prev_ver,
                    new_verification_status=project.verification_status,
                    change_summary="Deep Research enrichment: " + "; ".join(notes) + ".",
                    changed_fields=summary.changed_fields or {"deep_research_enrichment": True},
                    source_url=lead_source_url,
                    changed_at=now,
                )
            )

        project.deep_research_count = (project.deep_research_count or 0) + 1
        project.last_deep_research_at = now
        project.last_researched_at = now
        project.latest_research_run_id = research_run_id or project.latest_research_run_id
        project.completeness_score = compute_project_completeness(project, has_official_backing)
        db.flush()
        return summary

    @staticmethod
    def _determine_source_verification(
        *,
        stype: str,
        is_official: bool,
        in_citations: bool,
    ) -> str:
        if is_official:
            return VerificationStatus.VERIFIED.value
        if stype == "news" and in_citations:
            return VerificationStatus.PARTIALLY_VERIFIED.value
        return VerificationStatus.UNVERIFIED.value

    @staticmethod
    def _determine_claim_verification(
        *,
        stype: str,
        is_official: bool,
        in_citations: bool,
        ai_verified_flag: bool,
    ) -> str:
        if is_official and in_citations:
            return VerificationStatus.VERIFIED.value
        if is_official:
            return VerificationStatus.VERIFIED.value
        if stype == "news" and (in_citations or ai_verified_flag):
            return VerificationStatus.PARTIALLY_VERIFIED.value
        return VerificationStatus.UNVERIFIED.value

    @staticmethod
    def _check_claim_conflict(
        *,
        project: InfrastructureProject,
        prior_claims: list[ProjectEvidenceClaim],
        claim_category: str,
        extracted_value: Optional[str],
        source_url: str,
        source_org: str,
    ) -> tuple[bool, Optional[str], Optional[str]]:
        if claim_category not in TRACKED_CONFLICT_CATEGORIES or not extracted_value:
            return False, None, None

        norm_new = _normalize_compare_value(extracted_value)
        if not norm_new:
            return False, None, None

        attr = TRACKED_CONFLICT_CATEGORIES[claim_category]
        current_attr_val = getattr(project, attr, None)
        if current_attr_val:
            norm_curr = _normalize_compare_value(str(current_attr_val))
            if norm_curr and norm_curr != norm_new:
                return (
                    True,
                    attr,
                    (
                        f"Conflict on {attr}: existing project record has '{current_attr_val}' "
                        f"while {source_org} ({source_url}) reported '{extracted_value}'."
                    ),
                )

        for prev in prior_claims:
            if prev.claim_category == claim_category and prev.extracted_value:
                norm_prev = _normalize_compare_value(prev.extracted_value)
                if norm_prev and norm_prev != norm_new and prev.source_url != source_url:
                    return (
                        True,
                        attr,
                        (
                            f"Conflict on {attr}: '{prev.extracted_value}' ({prev.source_organization or prev.source_url}) "
                            f"vs '{extracted_value}' ({source_org})."
                        ),
                    )
        return False, None, None
