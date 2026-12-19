"""Duplicate detection, project upsert, status history tracking, and persistence service."""

import hashlib
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import VerificationStatus
from app.models.infrastructure import (
    AIAnalysis,
    InfrastructureProject,
    InfrastructureSource,
    ProjectLocationMapping,
    ProjectStatusHistory,
)
from app.services.intelligence.ai_analyzer import ProjectIntelligenceAnalyzer
from app.services.intelligence.location_intelligence import analyze_project_locations
from app.services.research.extraction_validator import ValidatedInfrastructureProject

logger = logging.getLogger(__name__)

VERIFICATION_RANK = {
    VerificationStatus.UNVERIFIED.value: 0,
    VerificationStatus.PARTIALLY_VERIFIED.value: 1,
    VerificationStatus.VERIFIED.value: 2,
}

STOPWORDS = {
    "the",
    "a",
    "an",
    "of",
    "for",
    "and",
    "in",
    "to",
    "on",
    "at",
    "by",
    "project",
    "chennai",
    "study",
    "section",
    "stretch",
    "package",
    "via",
}


def normalize_identifier_text(value: Optional[str]) -> str:
    """Normalize text for deterministic duplicate detection."""
    if not value:
        return ""
    text = value.lower().strip()
    text = text.replace("phase-ii", "phase 2").replace("phase ii", "phase 2")
    text = text.replace("phase-i", "phase 1").replace("phase i", "phase 1")
    text = text.replace("fourth", "4th").replace("third", "3rd").replace("second", "2nd")
    text = text.replace("mmlp", "multimodal logistics park")
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return " ".join(text.split())


def compute_dedup_fingerprint(
    project_name: str,
    announcing_authority: Optional[str],
    primary_location: Optional[str],
    announcement_date: Any,
) -> str:
    """Compute a deterministic SHA-256 fingerprint for an infrastructure announcement."""
    parts = [
        normalize_identifier_text(project_name),
        normalize_identifier_text(announcing_authority),
        normalize_identifier_text(primary_location),
        announcement_date.isoformat() if announcement_date else "",
    ]
    raw = "|".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _significant_tokens(text: str) -> set[str]:
    return {t for t in normalize_identifier_text(text).split() if t not in STOPWORDS}


def _token_similarity(a: str, b: str) -> float:
    tokens_a = _significant_tokens(a)
    tokens_b = _significant_tokens(b)
    if not tokens_a or not tokens_b:
        return 0.0
    intersection = len(tokens_a & tokens_b)
    union = len(tokens_a | tokens_b)
    return intersection / union if union else 0.0


def _corridor_number_conflict(a: str, b: str) -> bool:
    """Prevent merging distinct numbered corridors or phases (e.g. Corridor 3 vs Corridor 4)."""
    pattern = re.compile(r"\b(?:corridor|phase|line|stage)\s+(\d+)\b")
    nums_a = set(pattern.findall(normalize_identifier_text(a)))
    nums_b = set(pattern.findall(normalize_identifier_text(b)))
    return bool(nums_a and nums_b and nums_a != nums_b)


def find_existing_project(
    db: Session,
    candidate: ValidatedInfrastructureProject,
    fingerprint: str,
) -> Optional[InfrastructureProject]:
    """Locate an existing project using fingerprint, source URL, authority+location, or fuzzy title."""
    # 1. Exact fingerprint match
    match = db.scalar(
        select(InfrastructureProject).where(
            InfrastructureProject.dedup_fingerprint == fingerprint
        )
    )
    if match:
        return match

    norm_name = normalize_identifier_text(candidate.project_name)
    norm_auth = normalize_identifier_text(candidate.announcing_authority)
    norm_loc = normalize_identifier_text(candidate.primary_location)

    # 2. Same normalized name + authority
    if norm_auth:
        match = db.scalar(
            select(InfrastructureProject).where(
                InfrastructureProject.normalized_name == norm_name,
                InfrastructureProject.normalized_authority == norm_auth,
            )
        )
        if match:
            return match

    # 3. Same source URL + overlapping project title
    url_sources = db.scalars(
        select(InfrastructureSource).where(InfrastructureSource.source_url == candidate.source_url)
    ).all()
    for src in url_sources:
        proj = db.get(InfrastructureProject, src.project_id)
        if proj and not _corridor_number_conflict(proj.project_name, candidate.project_name):
            shared = len(_significant_tokens(proj.project_name) & _significant_tokens(candidate.project_name))
            if _token_similarity(proj.project_name, candidate.project_name) >= 0.55 and shared >= 2:
                return proj

    # 4. Same category -> high token overlap (with corridor-number conflict guard)
    same_cat_projects = db.scalars(
        select(InfrastructureProject).where(InfrastructureProject.category == candidate.category)
    ).all()
    cand_tokens = _significant_tokens(candidate.project_name)
    for proj in same_cat_projects:
        if _corridor_number_conflict(proj.project_name, candidate.project_name):
            continue
        proj_tokens = _significant_tokens(proj.project_name)
        sim = _token_similarity(proj.project_name, candidate.project_name)
        if sim >= 0.78:
            return proj
        # Subset containment when a shorter official name omits corridor sub-nodes
        smaller, larger = (
            (cand_tokens, proj_tokens) if len(cand_tokens) <= len(proj_tokens) else (proj_tokens, cand_tokens)
        )
        if len(smaller) >= 3 and smaller.issubset(larger):
            return proj
        if sim >= 0.65 and norm_loc and norm_loc in normalize_identifier_text(proj.primary_location):
            return proj

    return None


@dataclass
class UpsertOutcome:
    """Outcome of persisting one validated project."""

    project: InfrastructureProject
    action: str  # "created", "updated", "skipped_duplicate"


class ProjectPersistenceService:
    """Persists validated infrastructure projects with duplicate detection and audit history."""

    def __init__(self, analyzer: Optional[ProjectIntelligenceAnalyzer] = None):
        self.analyzer = analyzer

    def upsert_project(
        self,
        db: Session,
        candidate: ValidatedInfrastructureProject,
        research_run_id: Optional[int] = None,
    ) -> UpsertOutcome:
        """Create or update a project, maintaining sources, locations, history, and AI analysis."""
        now = datetime.now(timezone.utc)
        fingerprint = compute_dedup_fingerprint(
            candidate.project_name,
            candidate.announcing_authority,
            candidate.primary_location,
            candidate.announcement_date,
        )

        existing = find_existing_project(db, candidate, fingerprint)
        if existing is None:
            return self._create_new_project(db, candidate, fingerprint, research_run_id, now)
        return self._update_existing_project(db, existing, candidate, research_run_id, now)

    def _create_new_project(
        self,
        db: Session,
        candidate: ValidatedInfrastructureProject,
        fingerprint: str,
        research_run_id: Optional[int],
        now: datetime,
    ) -> UpsertOutcome:
        project = InfrastructureProject(
            project_name=candidate.project_name,
            normalized_name=normalize_identifier_text(candidate.project_name),
            category=candidate.category,
            description=candidate.description,
            announcing_authority=candidate.announcing_authority,
            normalized_authority=normalize_identifier_text(candidate.announcing_authority) or None,
            announcement_date=candidate.announcement_date,
            expected_completion_date=candidate.expected_completion_date,
            status=candidate.status,
            estimated_cost=candidate.estimated_cost,
            primary_location=candidate.primary_location,
            district=candidate.district,
            nearby_growth_corridors=candidate.nearby_growth_corridors or None,
            connectivity_benefits=candidate.connectivity_benefits,
            real_estate_impact=candidate.real_estate_impact,
            verification_status=candidate.verification_status,
            dedup_fingerprint=fingerprint,
            latest_research_run_id=research_run_id,
            first_researched_at=now,
            last_researched_at=now,
        )
        db.add(project)
        db.flush()

        db.add(
            InfrastructureSource(
                project_id=project.id,
                research_run_id=research_run_id,
                source_title=candidate.source_title,
                source_url=candidate.source_url,
                source_domain=candidate.source_domain,
                source_type=candidate.source_type,
                is_official=candidate.is_official,
                published_date=candidate.announcement_date,
                retrieved_at=now,
            )
        )

        matches = analyze_project_locations(db, candidate)
        for m in matches:
            db.add(
                ProjectLocationMapping(
                    project_id=project.id,
                    location_id=m.location_id,
                    relevance_type=m.relevance_type,
                    distance_note=m.distance_note,
                    impact_summary=m.impact_summary,
                )
            )

        db.add(
            ProjectStatusHistory(
                project_id=project.id,
                research_run_id=research_run_id,
                previous_status=None,
                new_status=project.status,
                previous_verification_status=None,
                new_verification_status=project.verification_status,
                change_summary="Initial infrastructure project discovery.",
                changed_fields={"initial_discovery": True},
                source_url=candidate.source_url,
                changed_at=now,
            )
        )

        if (
            project.verification_status == VerificationStatus.VERIFIED.value
            and self.analyzer is not None
        ):
            self._save_ai_analysis(db, project, candidate, matches, research_run_id)

        db.flush()
        return UpsertOutcome(project=project, action="created")

    def _update_existing_project(
        self,
        db: Session,
        existing: InfrastructureProject,
        candidate: ValidatedInfrastructureProject,
        research_run_id: Optional[int],
        now: datetime,
    ) -> UpsertOutcome:
        changed_fields: dict[str, dict[str, Any]] = {}
        prev_status = existing.status
        prev_ver = existing.verification_status

        # Attach source if new URL
        existing_source = db.scalar(
            select(InfrastructureSource).where(
                InfrastructureSource.project_id == existing.id,
                InfrastructureSource.source_url == candidate.source_url,
            )
        )
        new_source_added = False
        if not existing_source:
            db.add(
                InfrastructureSource(
                    project_id=existing.id,
                    research_run_id=research_run_id,
                    source_title=candidate.source_title,
                    source_url=candidate.source_url,
                    source_domain=candidate.source_domain,
                    source_type=candidate.source_type,
                    is_official=candidate.is_official,
                    published_date=candidate.announcement_date,
                    retrieved_at=now,
                )
            )
            new_source_added = True

        # Check status transition
        if candidate.status and candidate.status != existing.status:
            changed_fields["status"] = {"old": existing.status, "new": candidate.status}
            existing.status = candidate.status

        # Upgrade verification status only (never downgrade verified -> unverified)
        if VERIFICATION_RANK.get(candidate.verification_status, 0) > VERIFICATION_RANK.get(
            existing.verification_status, 0
        ):
            changed_fields["verification_status"] = {
                "old": existing.verification_status,
                "new": candidate.verification_status,
            }
            existing.verification_status = candidate.verification_status

        # Fill missing fields or update timeline/cost if newly provided
        updatable_attrs = [
            ("description", candidate.description),
            ("announcing_authority", candidate.announcing_authority),
            ("announcement_date", candidate.announcement_date),
            ("expected_completion_date", candidate.expected_completion_date),
            ("estimated_cost", candidate.estimated_cost),
            ("primary_location", candidate.primary_location),
            ("district", candidate.district),
            ("connectivity_benefits", candidate.connectivity_benefits),
            ("real_estate_impact", candidate.real_estate_impact),
        ]
        for attr, new_val in updatable_attrs:
            if new_val is None:
                continue
            old_val = getattr(existing, attr)
            if old_val is None or (
                attr in ("expected_completion_date", "estimated_cost") and str(old_val) != str(new_val)
            ):
                changed_fields[attr] = {
                    "old": old_val.isoformat() if hasattr(old_val, "isoformat") else old_val,
                    "new": new_val.isoformat() if hasattr(new_val, "isoformat") else new_val,
                }
                setattr(existing, attr, new_val)

        if existing.announcing_authority and not existing.normalized_authority:
            existing.normalized_authority = normalize_identifier_text(existing.announcing_authority)

        # Merge any newly discovered location mappings
        matches = analyze_project_locations(db, candidate)
        existing_loc_ids = {
            m.location_id
            for m in db.scalars(
                select(ProjectLocationMapping).where(
                    ProjectLocationMapping.project_id == existing.id
                )
            ).all()
        }
        for m in matches:
            if m.location_id not in existing_loc_ids:
                db.add(
                    ProjectLocationMapping(
                        project_id=existing.id,
                        location_id=m.location_id,
                        relevance_type=m.relevance_type,
                        distance_note=m.distance_note,
                        impact_summary=m.impact_summary,
                    )
                )

        existing.last_researched_at = now
        existing.latest_research_run_id = research_run_id or existing.latest_research_run_id

        if changed_fields or new_source_added:
            summary_parts = []
            if "status" in changed_fields:
                summary_parts.append(f"Status changed from '{prev_status}' to '{existing.status}'")
            if "verification_status" in changed_fields:
                summary_parts.append(
                    f"Verification upgraded from '{prev_ver}' to '{existing.verification_status}'"
                )
            if new_source_added:
                summary_parts.append(f"Added corroborating source ({candidate.source_domain})")
            if not summary_parts:
                summary_parts.append("Updated project metadata fields")

            db.add(
                ProjectStatusHistory(
                    project_id=existing.id,
                    research_run_id=research_run_id,
                    previous_status=prev_status,
                    new_status=existing.status,
                    previous_verification_status=prev_ver,
                    new_verification_status=existing.verification_status,
                    change_summary="; ".join(summary_parts) + ".",
                    changed_fields=changed_fields or {"new_source_url": candidate.source_url},
                    source_url=candidate.source_url,
                    changed_at=now,
                )
            )

            # Generate fresh AI analysis if verified and either missing analysis or status changed
            has_analysis = (
                db.scalar(
                    select(AIAnalysis.id).where(
                        AIAnalysis.project_id == existing.id,
                        AIAnalysis.is_latest.is_(True),
                    )
                )
                is not None
            )
            if (
                existing.verification_status == VerificationStatus.VERIFIED.value
                and self.analyzer is not None
                and (not has_analysis or "status" in changed_fields or "verification_status" in changed_fields)
            ):
                self._save_ai_analysis(db, existing, candidate, matches, research_run_id)

            db.flush()
            return UpsertOutcome(project=existing, action="updated")

        db.flush()
        return UpsertOutcome(project=existing, action="skipped_duplicate")

    def _save_ai_analysis(
        self,
        db: Session,
        project: InfrastructureProject,
        candidate: ValidatedInfrastructureProject,
        matches: list,
        research_run_id: Optional[int],
    ) -> None:
        # Mark older analyses as non-latest
        old_analyses = db.scalars(
            select(AIAnalysis).where(
                AIAnalysis.project_id == project.id,
                AIAnalysis.is_latest.is_(True),
            )
        ).all()
        for old in old_analyses:
            old.is_latest = False

        generated = self.analyzer.analyze_project(candidate, matches)
        db.add(
            AIAnalysis(
                project_id=project.id,
                research_run_id=research_run_id,
                executive_summary=generated.executive_summary,
                infrastructure_details=generated.infrastructure_details,
                geographic_relevance=generated.geographic_relevance,
                connectivity_benefits=generated.connectivity_benefits,
                real_estate_opportunities=generated.real_estate_opportunities,
                risks_and_limitations=generated.risks_and_limitations,
                recommended_monitoring_action=generated.recommended_monitoring_action,
                verified_facts=generated.verified_facts,
                ai_assessments=generated.ai_assessments,
                confidence_level=generated.confidence_level,
                confidence_score=generated.confidence_score,
                confidence_rationale=generated.confidence_rationale,
                disclaimer=generated.disclaimer,
                model_used=generated.model_used,
                is_latest=True,
            )
        )
