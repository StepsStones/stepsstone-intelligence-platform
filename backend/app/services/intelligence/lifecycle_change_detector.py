"""Evidence-backed Project Lifecycle Change Detection across historical runs and records."""

import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.models.enums import ClaimVerificationOutcome, LifecycleEventType, SourceTier
from app.models.infrastructure import InfrastructureProject, ProjectStatusHistory
from app.models.research_engine import ProjectEvidenceClaim, ProjectLifecycleEvent
from app.services.intelligence.evidence_verification_service import (
    OFFICIAL_TIERS,
    classify_source_tier,
)


@dataclass
class DetectedChangeEvent:
    """In-memory or persisted lifecycle change strictly anchored to stored evidence & dates."""

    event_type: str
    previous_value: Optional[str]
    new_value: Optional[str]
    event_summary: str
    event_date: Optional[date]
    source_url: Optional[str]
    source_tier: Optional[str]
    verification_outcome: str
    recorded_at: Optional[datetime] = None


KEYWORD_EVENT_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        LifecycleEventType.DPR_APPROVAL.value,
        re.compile(r"\b(?:dpr|detailed project report)\b.*\b(?:approv|submit|clear|finali)", re.I),
    ),
    (
        LifecycleEventType.ADMINISTRATIVE_APPROVAL.value,
        re.compile(r"\b(?:administrative sanction|cabinet approv|govt approv|g\.o\.|government order)\b", re.I),
    ),
    (
        LifecycleEventType.TENDER_CANCELLATION.value,
        re.compile(r"\b(?:tender|bid)\b.*\b(?:cancel|annul)", re.I),
    ),
    (
        LifecycleEventType.TENDER_PUBLICATION.value,
        re.compile(r"\b(?:tender|rfp|eoi|nit|bids?\s+invited|bids?\s+floated)\b", re.I),
    ),
    (
        LifecycleEventType.CONTRACT_AWARD.value,
        re.compile(r"\b(?:work order|contract award|loa|letter of award|awarded to)\b", re.I),
    ),
    (
        LifecycleEventType.CONSTRUCTION_COMMENCEMENT.value,
        re.compile(r"\b(?:foundation stone|groundbreaking|commence|work started|started construction)\b", re.I),
    ),
    (
        LifecycleEventType.CONSTRUCTION_PROGRESS.value,
        re.compile(r"\b(?:physical progress|\d+(?:\.\d+)?%\s*(?:progress|complete)|under construction)\b", re.I),
    ),
    (
        LifecycleEventType.DELAY.value,
        re.compile(r"\b(?:delay|stalled|postponed|deadline extended|land acquisition hurdle)\b", re.I),
    ),
    (
        LifecycleEventType.SUSPENSION_OR_ABANDONMENT.value,
        re.compile(r"\b(?:suspend|abandon|shelved|dropped|scrapped)\b", re.I),
    ),
    (
        LifecycleEventType.ROUTE_OR_ALIGNMENT_CHANGE.value,
        re.compile(r"\b(?:realign|alignment change|route revision|corridor realign)\b", re.I),
    ),
    (
        LifecycleEventType.SCOPE_CHANGE.value,
        re.compile(r"\b(?:scope change|revised scope|additional stations|capacity revised)\b", re.I),
    ),
)


class LifecycleChangeDetector:
    """Detects verifiable milestone transitions strictly from historical evidence without guessing."""

    def detect_from_metadata_delta(
        self,
        db: Session,
        *,
        project: InfrastructureProject,
        changed_fields: dict[str, dict[str, Any]],
        source_url: Optional[str],
        research_run_id: Optional[int] = None,
        event_date: Optional[date] = None,
    ) -> list[ProjectLifecycleEvent]:
        """Convert confirmed field deltas from enrichment into typed lifecycle milestone events."""
        if not changed_fields:
            return []

        now = datetime.now(timezone.utc)
        ok, _, tier, _, _ = classify_source_tier(source_url)
        if not ok:
            tier = SourceTier.UNVERIFIED_OR_UNAVAILABLE.value
        outcome = (
            ClaimVerificationOutcome.OFFICIALLY_VERIFIED.value
            if tier in OFFICIAL_TIERS
            else ClaimVerificationOutcome.SINGLE_SECONDARY_REPORT.value
            if tier != SourceTier.UNVERIFIED_OR_UNAVAILABLE.value
            else ClaimVerificationOutcome.UNVERIFIED_UNAVAILABLE.value
        )

        created_events: list[ProjectLifecycleEvent] = []
        mappings = [
            ("estimated_cost", LifecycleEventType.REVISED_PROJECT_COST.value, "Project cost estimate updated"),
            (
                "expected_completion_date",
                LifecycleEventType.REVISED_COMPLETION_DATE.value,
                "Expected completion timeline updated",
            ),
            ("description", LifecycleEventType.SCOPE_CHANGE.value, "Project scope details enriched"),
            ("primary_location", LifecycleEventType.ROUTE_OR_ALIGNMENT_CHANGE.value, "Primary corridor/alignment updated"),
        ]
        for field_key, evt_type, label in mappings:
            if field_key in changed_fields:
                delta = changed_fields[field_key]
                old_v = str(delta.get("old")) if delta.get("old") is not None else None
                new_v = str(delta.get("new")) if delta.get("new") is not None else None
                if not new_v or old_v == new_v:
                    continue
                summary = f"{label}: '{old_v or 'Not available'}' -> '{new_v}'."
                ev = ProjectLifecycleEvent(
                    project_id=project.id,
                    research_run_id=research_run_id,
                    event_type=evt_type,
                    previous_value=old_v,
                    new_value=new_v,
                    event_summary=summary,
                    event_date=event_date,
                    source_url=source_url,
                    source_tier=tier,
                    verification_outcome=outcome,
                    is_inferred=False,
                    recorded_at=now,
                )
                db.add(ev)
                created_events.append(ev)

        if "status" in changed_fields:
            delta = changed_fields["status"]
            old_s = str(delta.get("old")) if delta.get("old") is not None else None
            new_s = str(delta.get("new")) if delta.get("new") is not None else None
            evt_type = (
                LifecycleEventType.COMPLETION.value
                if new_s == "completed"
                else LifecycleEventType.CONSTRUCTION_COMMENCEMENT.value
                if new_s == "ongoing" and old_s in ("proposed", "new", "awaiting_approval")
                else LifecycleEventType.NEW_ANNOUNCEMENT.value
                if old_s is None
                else LifecycleEventType.SCOPE_CHANGE.value
            )
            if new_s and old_s != new_s:
                summary = f"Project status transitioned from '{old_s}' to '{new_s}'."
                ev = ProjectLifecycleEvent(
                    project_id=project.id,
                    research_run_id=research_run_id,
                    event_type=evt_type,
                    previous_value=old_s,
                    new_value=new_s,
                    event_summary=summary,
                    event_date=event_date,
                    source_url=source_url,
                    source_tier=tier,
                    verification_outcome=outcome,
                    is_inferred=False,
                    recorded_at=now,
                )
                db.add(ev)
                created_events.append(ev)

        if created_events:
            project.latest_lifecycle_event = f"{created_events[-1].event_type}: {created_events[-1].event_summary[:180]}"
            db.flush()
        return created_events

    def derive_events_from_existing_records(
        self,
        *,
        project: InfrastructureProject,
        claims: list[ProjectEvidenceClaim],
        status_history: list[ProjectStatusHistory],
        persisted_events: list[ProjectLifecycleEvent],
    ) -> list[DetectedChangeEvent]:
        """Build a unified, strictly evidence-backed lifecycle timeline without writing to DB.

        Never fabricates transitions for missing data.
        """
        out: list[DetectedChangeEvent] = []
        seen_sigs: set[tuple[str, str]] = set()

        for pe in persisted_events:
            sig = (pe.event_type, pe.event_summary)
            seen_sigs.add(sig)
            out.append(
                DetectedChangeEvent(
                    event_type=pe.event_type,
                    previous_value=pe.previous_value,
                    new_value=pe.new_value,
                    event_summary=pe.event_summary,
                    event_date=pe.event_date,
                    source_url=pe.source_url,
                    source_tier=pe.source_tier,
                    verification_outcome=pe.verification_outcome or ClaimVerificationOutcome.UNVERIFIED_UNAVAILABLE.value,
                    recorded_at=pe.recorded_at,
                )
            )

        for hist in status_history:
            ok, _, tier, is_off, _ = classify_source_tier(hist.source_url)
            if not ok:
                tier = SourceTier.UNVERIFIED_OR_UNAVAILABLE.value
            evt_type = (
                LifecycleEventType.NEW_ANNOUNCEMENT.value
                if hist.previous_status is None
                else LifecycleEventType.CONSTRUCTION_COMMENCEMENT.value
                if hist.new_status == "ongoing" and hist.previous_status in ("proposed", "new", "awaiting_approval")
                else LifecycleEventType.COMPLETION.value
                if hist.new_status == "completed"
                else LifecycleEventType.SCOPE_CHANGE.value
            )
            summary = hist.change_summary or f"Status recorded as '{hist.new_status}'."
            sig = (evt_type, summary)
            if sig not in seen_sigs:
                seen_sigs.add(sig)
                out.append(
                    DetectedChangeEvent(
                        event_type=evt_type,
                        previous_value=hist.previous_status,
                        new_value=hist.new_status,
                        event_summary=summary,
                        event_date=project.announcement_date if hist.previous_status is None else None,
                        source_url=hist.source_url,
                        source_tier=tier,
                        verification_outcome=(
                            ClaimVerificationOutcome.OFFICIALLY_VERIFIED.value
                            if is_off
                            else ClaimVerificationOutcome.SINGLE_SECONDARY_REPORT.value
                            if ok
                            else ClaimVerificationOutcome.UNVERIFIED_UNAVAILABLE.value
                        ),
                        recorded_at=hist.changed_at,
                    )
                )

        # Scan evidence claims for explicitly evidenced milestone keywords
        for cl in claims:
            blob = f"{cl.claim_text} {cl.supporting_evidence or ''}"
            for evt_type, pattern in KEYWORD_EVENT_RULES:
                if pattern.search(blob):
                    sig = (evt_type, cl.claim_text[:180])
                    if sig in seen_sigs:
                        break
                    seen_sigs.add(sig)
                    ok, _, tier, is_off, _ = classify_source_tier(cl.source_url)
                    out.append(
                        DetectedChangeEvent(
                            event_type=evt_type,
                            previous_value=None,
                            new_value=cl.extracted_value,
                            event_summary=cl.claim_text,
                            event_date=cl.publication_date,
                            source_url=cl.source_url,
                            source_tier=cl.source_tier or (tier if ok else SourceTier.UNVERIFIED_OR_UNAVAILABLE.value),
                            verification_outcome=cl.verification_outcome
                            or (
                                ClaimVerificationOutcome.OFFICIALLY_VERIFIED.value
                                if is_off
                                else ClaimVerificationOutcome.SINGLE_SECONDARY_REPORT.value
                            ),
                            recorded_at=cl.created_at,
                        )
                    )
                    break

        out.sort(
            key=lambda e: (
                e.recorded_at or datetime.min.replace(tzinfo=timezone.utc),
            ),
            reverse=True,
        )
        return out

    def list_project_events(self, db: Session, project_id: int) -> list[ProjectLifecycleEvent]:
        return list(
            db.scalars(
                select(ProjectLifecycleEvent)
                .where(ProjectLifecycleEvent.project_id == project_id)
                .order_by(desc(ProjectLifecycleEvent.recorded_at), desc(ProjectLifecycleEvent.id))
            ).all()
        )
