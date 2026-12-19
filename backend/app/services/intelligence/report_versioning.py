"""Report versioning persistence and structured version-to-version diff comparison."""

from dataclasses import dataclass, field
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.infrastructure import AIAnalysis
from app.services.intelligence.report_generator import GeneratedAdaptiveReport


@dataclass
class ReportComparisonResult:
    """Structured diff comparing an older historical report version to a newer version."""

    project_id: int
    from_version: int
    to_version: int
    from_report_id: int
    to_report_id: int
    newly_discovered_information: list[str] = field(default_factory=list)
    updated_project_facts: list[dict[str, Any]] = field(default_factory=list)
    changed_geographic_classifications: list[dict[str, Any]] = field(default_factory=list)
    new_sources: list[dict[str, Any]] = field(default_factory=list)
    new_conflicting_claims: list[dict[str, Any]] = field(default_factory=list)
    removed_or_unavailable_information: list[str] = field(default_factory=list)
    ai_assessment_changes: dict[str, Any] = field(default_factory=dict)


def persist_versioned_report(
    db: Session,
    *,
    project_id: int,
    report: GeneratedAdaptiveReport,
    research_run_id: Optional[int] = None,
) -> AIAnalysis:
    """Append a new sequential report version while preserving all prior versions."""
    max_version = db.scalar(
        select(func.max(AIAnalysis.version_number)).where(AIAnalysis.project_id == project_id)
    )
    next_version = int(max_version or 0) + 1

    # Demote previous latest versions cleanly without deleting/overwriting them
    previous_latest = db.scalars(
        select(AIAnalysis).where(
            AIAnalysis.project_id == project_id,
            AIAnalysis.is_latest.is_(True),
        )
    ).all()
    for prev in previous_latest:
        prev.is_latest = False

    record = AIAnalysis(
        project_id=project_id,
        research_run_id=research_run_id,
        version_number=next_version,
        report_title=report.report_title,
        executive_summary=report.executive_summary,
        infrastructure_details=report.infrastructure_details,
        geographic_relevance=report.geographic_relevance,
        connectivity_benefits=report.connectivity_benefits,
        real_estate_opportunities=report.real_estate_opportunities,
        risks_and_limitations=report.risks_and_limitations,
        recommended_monitoring_action=report.recommended_monitoring_action,
        verified_facts=report.verified_facts,
        ai_assessments=report.ai_assessments,
        sections_json=report.sections,
        missing_information_gaps=report.missing_information_gaps,
        report_metadata=report.report_metadata,
        confidence_level=report.confidence.level,
        confidence_score=report.confidence.score,
        confidence_rationale=report.confidence.rationale,
        disclaimer=report.disclaimer,
        model_used=report.model_used,
        input_tokens=report.input_tokens,
        output_tokens=report.output_tokens,
        total_tokens=report.total_tokens,
        estimated_cost_usd=report.estimated_cost_usd,
        is_latest=True,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def compare_report_versions(
    from_report: AIAnalysis,
    to_report: AIAnalysis,
) -> ReportComparisonResult:
    """Compute structured differences between two historical AIAnalysis versions."""
    if from_report.project_id != to_report.project_id:
        raise ValueError("Cannot compare report versions belonging to different projects.")

    from_facts = set(from_report.verified_facts or [])
    to_facts = set(to_report.verified_facts or [])
    newly_discovered = sorted(to_facts - from_facts)
    removed_facts = sorted(from_facts - to_facts)

    from_secs = {
        s.get("key"): s
        for s in (from_report.sections_json or [])
        if isinstance(s, dict) and s.get("key")
    }
    to_secs = {
        s.get("key"): s
        for s in (to_report.sections_json or [])
        if isinstance(s, dict) and s.get("key")
    }

    updated_facts: list[dict[str, Any]] = []
    for key, to_sec in to_secs.items():
        if key not in from_secs:
            newly_discovered.append(f"New report section added: {to_sec.get('title', key)}")
        else:
            old_content = (from_secs[key].get("content") or "").strip()
            new_content = (to_sec.get("content") or "").strip()
            if old_content != new_content:
                updated_facts.append(
                    {
                        "section_key": key,
                        "section_title": to_sec.get("title", key),
                        "previous_excerpt": old_content[:260],
                        "current_excerpt": new_content[:260],
                    }
                )

    for key, old_sec in from_secs.items():
        if key not in to_secs:
            removed_facts.append(f"Section omitted in v{to_report.version_number}: {old_sec.get('title', key)}")

    # Geographic classification transitions
    from_meta = from_report.report_metadata or {}
    to_meta = to_report.report_metadata or {}

    from_locs = {
        item.get("location_name"): item.get("classification")
        for item in from_meta.get("location_classifications", [])
        if item.get("location_name")
    }
    to_locs = {
        item.get("location_name"): item.get("classification")
        for item in to_meta.get("location_classifications", [])
        if item.get("location_name")
    }
    geo_changes: list[dict[str, Any]] = []
    for loc_name in sorted(set(from_locs.keys()) | set(to_locs.keys())):
        old_cls = from_locs.get(loc_name, "No Established Relationship")
        new_cls = to_locs.get(loc_name, "No Established Relationship")
        if old_cls != new_cls:
            geo_changes.append(
                {
                    "location_name": loc_name,
                    "previous_classification": old_cls,
                    "new_classification": new_cls,
                }
            )

    # New sources added
    from_src_urls = {
        s.get("url") for s in from_meta.get("source_references", []) if s.get("url")
    }
    new_sources = [
        s
        for s in to_meta.get("source_references", [])
        if s.get("url") and s.get("url") not in from_src_urls
    ]

    # New conflicting claims added
    from_conflict_sigs = {
        (c.get("category"), c.get("claim"), c.get("source_url"))
        for c in from_meta.get("conflicting_claims", [])
    }
    new_conflicts = [
        c
        for c in to_meta.get("conflicting_claims", [])
        if (c.get("category"), c.get("claim"), c.get("source_url")) not in from_conflict_sigs
    ]

    # Missing/unavailable gap additions
    from_gaps = set(from_report.missing_information_gaps or [])
    to_gaps = set(to_report.missing_information_gaps or [])
    for gap in sorted(to_gaps - from_gaps):
        removed_facts.append(f"Newly flagged unavailable/gap: {gap}")

    # AI assessment & confidence deltas
    from_ai = set(from_report.ai_assessments or [])
    to_ai = set(to_report.ai_assessments or [])
    ai_changes = {
        "added_assessments": sorted(to_ai - from_ai),
        "removed_assessments": sorted(from_ai - to_ai),
        "previous_confidence": from_report.confidence_level,
        "current_confidence": to_report.confidence_level,
        "previous_confidence_score": from_report.confidence_score,
        "current_confidence_score": to_report.confidence_score,
    }

    return ReportComparisonResult(
        project_id=to_report.project_id,
        from_version=from_report.version_number,
        to_version=to_report.version_number,
        from_report_id=from_report.id,
        to_report_id=to_report.id,
        newly_discovered_information=newly_discovered,
        updated_project_facts=updated_facts,
        changed_geographic_classifications=geo_changes,
        new_sources=new_sources,
        new_conflicting_claims=new_conflicts,
        removed_or_unavailable_information=removed_facts,
        ai_assessment_changes=ai_changes,
    )
