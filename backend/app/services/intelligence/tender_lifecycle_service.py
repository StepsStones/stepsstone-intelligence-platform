"""Tender Lifecycle Intelligence service tracking procurement independent of project status."""

import logging
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.models.enums import (
    ClaimVerificationOutcome,
    LifecycleEventType,
    SourceTier,
    TenderLifecycleStatus,
)
from app.models.infrastructure import InfrastructureProject
from app.models.research_engine import (
    ProjectLifecycleEvent,
    ProjectTender,
    TenderStatusHistory,
)
from app.services.intelligence.evidence_verification_service import (
    OFFICIAL_TIERS,
    classify_source_tier,
)

logger = logging.getLogger(__name__)

VALID_TENDER_STATES = {s.value for s in TenderLifecycleStatus}

TENDER_STATUS_SYNONYMS: dict[str, str] = {
    "not published": TenderLifecycleStatus.NOT_PUBLISHED.value,
    "not_published": TenderLifecycleStatus.NOT_PUBLISHED.value,
    "published": TenderLifecycleStatus.PUBLISHED.value,
    "live": TenderLifecycleStatus.PUBLISHED.value,
    "open": TenderLifecycleStatus.PUBLISHED.value,
    "corrigendum issued": TenderLifecycleStatus.CORRIGENDUM_ISSUED.value,
    "corrigendum_issued": TenderLifecycleStatus.CORRIGENDUM_ISSUED.value,
    "bid submission closed": TenderLifecycleStatus.BID_SUBMISSION_CLOSED.value,
    "closed": TenderLifecycleStatus.BID_SUBMISSION_CLOSED.value,
    "under evaluation": TenderLifecycleStatus.UNDER_EVALUATION.value,
    "technical evaluation": TenderLifecycleStatus.UNDER_EVALUATION.value,
    "financial evaluation": TenderLifecycleStatus.UNDER_EVALUATION.value,
    "awarded": TenderLifecycleStatus.AWARDED.value,
    "aoc": TenderLifecycleStatus.AWARDED.value,
    "cancelled": TenderLifecycleStatus.CANCELLED.value,
    "canceled": TenderLifecycleStatus.CANCELLED.value,
    "annulled": TenderLifecycleStatus.ANNULLED.value,
    "re-tendered": TenderLifecycleStatus.RE_TENDERED.value,
    "retendered": TenderLifecycleStatus.RE_TENDERED.value,
    "re_tendered": TenderLifecycleStatus.RE_TENDERED.value,
    "unknown": TenderLifecycleStatus.UNKNOWN.value,
}


def normalize_tender_status(raw_status: Optional[str]) -> str:
    """Normalize raw tender status strings into canonical TenderLifecycleStatus values."""
    if not raw_status:
        return TenderLifecycleStatus.UNKNOWN.value
    cleaned = " ".join(raw_status.strip().split())
    if cleaned in VALID_TENDER_STATES:
        return cleaned
    return TENDER_STATUS_SYNONYMS.get(cleaned.lower(), TenderLifecycleStatus.UNKNOWN.value)


@dataclass
class TenderUpsertPayload:
    """Typed payload for creating or transitioning a tender record."""

    tender_title: str
    tender_id: Optional[str] = None
    tender_reference_number: Optional[str] = None
    issuing_authority: Optional[str] = None
    portal_name: Optional[str] = None
    portal_url: Optional[str] = None
    tender_status: str = TenderLifecycleStatus.PUBLISHED.value
    publication_date: Optional[date] = None
    bid_submission_deadline: Optional[date] = None
    tender_value: Optional[str] = None
    corrigenda_count: int = 0
    latest_corrigendum_date: Optional[date] = None
    technical_evaluation_date: Optional[date] = None
    financial_evaluation_date: Optional[date] = None
    award_status: Optional[str] = None
    contractor_name: Optional[str] = None
    award_value: Optional[str] = None
    cancellation_date: Optional[date] = None
    cancellation_reason: Optional[str] = None
    cancellation_document_url: Optional[str] = None
    retender_reference_id: Optional[str] = None
    parent_tender_record_id: Optional[int] = None
    source_evidence_url: Optional[str] = None
    event_summary: Optional[str] = None
    event_date: Optional[date] = None


class TenderLifecycleService:
    """Manages project tenders and status transitions without conflating them with project cancellation."""

    def record_or_update_tender(
        self,
        db: Session,
        *,
        project_id: int,
        payload: TenderUpsertPayload,
        research_run_id: Optional[int] = None,
    ) -> ProjectTender:
        """Create or update a tender record, append TenderStatusHistory, and emit lifecycle event.

        CRITICAL: Updating a tender to Cancelled or Annulled NEVER alters `InfrastructureProject.status`.
        """
        project = db.get(InfrastructureProject, project_id)
        if not project:
            raise ValueError(f"Infrastructure project {project_id} not found.")

        now = datetime.now(timezone.utc)
        norm_status = normalize_tender_status(payload.tender_status)

        ev_url = payload.source_evidence_url or payload.portal_url
        ok, _, tier, _, _ = classify_source_tier(ev_url)
        if not ok:
            tier = SourceTier.UNVERIFIED_OR_UNAVAILABLE.value

        outcome = (
            ClaimVerificationOutcome.TENDER_PORTAL_VERIFIED.value
            if tier == SourceTier.GOVERNMENT_TENDER_PORTAL.value
            else ClaimVerificationOutcome.OFFICIALLY_VERIFIED.value
            if tier in OFFICIAL_TIERS
            else ClaimVerificationOutcome.SINGLE_SECONDARY_REPORT.value
            if tier != SourceTier.UNVERIFIED_OR_UNAVAILABLE.value
            else ClaimVerificationOutcome.UNVERIFIED_UNAVAILABLE.value
        )

        existing: Optional[ProjectTender] = None
        if payload.tender_id:
            existing = db.scalar(
                select(ProjectTender).where(
                    ProjectTender.project_id == project_id,
                    ProjectTender.tender_id == payload.tender_id.strip(),
                )
            )
        if existing is None and payload.tender_reference_number:
            existing = db.scalar(
                select(ProjectTender).where(
                    ProjectTender.project_id == project_id,
                    ProjectTender.tender_reference_number == payload.tender_reference_number.strip(),
                )
            )

        if existing is None:
            tender = ProjectTender(
                project_id=project_id,
                tender_id=payload.tender_id.strip() if payload.tender_id else None,
                tender_reference_number=(
                    payload.tender_reference_number.strip()
                    if payload.tender_reference_number
                    else None
                ),
                tender_title=payload.tender_title[:500],
                issuing_authority=payload.issuing_authority,
                portal_name=payload.portal_name,
                portal_url=payload.portal_url,
                tender_status=norm_status,
                publication_date=payload.publication_date,
                bid_submission_deadline=payload.bid_submission_deadline,
                tender_value=payload.tender_value,
                corrigenda_count=payload.corrigenda_count,
                latest_corrigendum_date=payload.latest_corrigendum_date,
                technical_evaluation_date=payload.technical_evaluation_date,
                financial_evaluation_date=payload.financial_evaluation_date,
                award_status=payload.award_status,
                contractor_name=payload.contractor_name,
                award_value=payload.award_value,
                cancellation_date=payload.cancellation_date,
                cancellation_reason=payload.cancellation_reason,
                cancellation_document_url=payload.cancellation_document_url,
                retender_reference_id=payload.retender_reference_id,
                parent_tender_record_id=payload.parent_tender_record_id,
                source_evidence_url=ev_url,
                source_tier=tier,
                verification_outcome=outcome,
                last_verified_at=now,
            )
            db.add(tender)
            db.flush()

            event_type = self._map_tender_status_to_event_type(norm_status)
            summary = payload.event_summary or self._default_summary(tender, None, norm_status)
            ev_date = (
                payload.event_date
                or payload.cancellation_date
                or payload.publication_date
            )
            db.add(
                TenderStatusHistory(
                    tender_record_id=tender.id,
                    project_id=project_id,
                    previous_status=None,
                    new_status=norm_status,
                    event_type=event_type or "tender_recorded",
                    event_date=ev_date,
                    summary=summary,
                    source_url=ev_url,
                    source_tier=tier,
                    recorded_at=now,
                )
            )
            if event_type:
                self._record_lifecycle_event(
                    db=db,
                    project=project,
                    tender=tender,
                    research_run_id=research_run_id,
                    event_type=event_type,
                    prev_val=None,
                    new_val=norm_status,
                    summary=summary,
                    event_date=ev_date,
                    source_url=ev_url,
                    source_tier=tier,
                    verification_outcome=outcome,
                    now=now,
                )
            db.flush()
            return tender

        # Update existing tender record while preserving prior history
        prev_status = existing.tender_status
        for attr in (
            "tender_reference_number",
            "issuing_authority",
            "portal_name",
            "portal_url",
            "publication_date",
            "bid_submission_deadline",
            "tender_value",
            "latest_corrigendum_date",
            "technical_evaluation_date",
            "financial_evaluation_date",
            "award_status",
            "contractor_name",
            "award_value",
            "cancellation_date",
            "cancellation_reason",
            "cancellation_document_url",
            "retender_reference_id",
            "parent_tender_record_id",
        ):
            val = getattr(payload, attr)
            if val is not None:
                setattr(existing, attr, val)

        if payload.corrigenda_count and payload.corrigenda_count > (existing.corrigenda_count or 0):
            existing.corrigenda_count = payload.corrigenda_count
        if ev_url:
            existing.source_evidence_url = ev_url
            existing.source_tier = tier
            existing.verification_outcome = outcome
        existing.last_verified_at = now
        existing.tender_status = norm_status

        if prev_status != norm_status or payload.event_summary:
            event_type = self._map_tender_status_to_event_type(norm_status)
            summary = payload.event_summary or self._default_summary(existing, prev_status, norm_status)
            ev_date = (
                payload.event_date
                or payload.cancellation_date
                or payload.latest_corrigendum_date
                or payload.publication_date
            )
            db.add(
                TenderStatusHistory(
                    tender_record_id=existing.id,
                    project_id=project_id,
                    previous_status=prev_status,
                    new_status=norm_status,
                    event_type=event_type or "status_update",
                    event_date=ev_date,
                    summary=summary,
                    source_url=ev_url,
                    source_tier=tier,
                    recorded_at=now,
                )
            )
            if event_type:
                self._record_lifecycle_event(
                    db=db,
                    project=project,
                    tender=existing,
                    research_run_id=research_run_id,
                    event_type=event_type,
                    prev_val=prev_status,
                    new_val=norm_status,
                    summary=summary,
                    event_date=ev_date,
                    source_url=ev_url,
                    source_tier=tier,
                    verification_outcome=outcome,
                    now=now,
                )
        db.flush()
        return existing

    def register_retender(
        self,
        db: Session,
        *,
        parent_tender_id_pk: int,
        new_tender_payload: TenderUpsertPayload,
        research_run_id: Optional[int] = None,
    ) -> tuple[ProjectTender, ProjectTender]:
        """Link a newly issued replacement tender to an earlier cancelled/annulled tender."""
        parent = db.get(ProjectTender, parent_tender_id_pk)
        if not parent:
            raise ValueError(f"Parent tender record {parent_tender_id_pk} not found.")

        parent.retender_reference_id = (
            new_tender_payload.tender_id or new_tender_payload.tender_reference_number
        )
        # Update parent to Re-Tendered status in history while preserving cancellation audit trail
        parent_update = TenderUpsertPayload(
            tender_title=parent.tender_title,
            tender_id=parent.tender_id,
            tender_reference_number=parent.tender_reference_number,
            tender_status=TenderLifecycleStatus.RE_TENDERED.value,
            retender_reference_id=parent.retender_reference_id,
            source_evidence_url=new_tender_payload.source_evidence_url or parent.source_evidence_url,
            event_summary=(
                f"Superseded by re-tender {parent.retender_reference_id or new_tender_payload.tender_title}."
            ),
            event_date=new_tender_payload.publication_date,
        )
        updated_parent = self.record_or_update_tender(
            db,
            project_id=parent.project_id,
            payload=parent_update,
            research_run_id=research_run_id,
        )
        new_tender_payload.parent_tender_record_id = parent.id
        child = self.record_or_update_tender(
            db,
            project_id=parent.project_id,
            payload=new_tender_payload,
            research_run_id=research_run_id,
        )
        return updated_parent, child

    def list_project_tenders(self, db: Session, project_id: int) -> list[ProjectTender]:
        return list(
            db.scalars(
                select(ProjectTender)
                .where(ProjectTender.project_id == project_id)
                .order_by(desc(ProjectTender.updated_at), desc(ProjectTender.id))
            ).all()
        )

    @staticmethod
    def is_official_tender_verification(verification_outcome: Optional[str]) -> bool:
        """Return True only when corroborated by official govt/agency or official tender portal."""
        return verification_outcome in (
            ClaimVerificationOutcome.OFFICIALLY_VERIFIED.value,
            ClaimVerificationOutcome.TENDER_PORTAL_VERIFIED.value,
        )

    @staticmethod
    def build_project_tender_summary(tenders: list[ProjectTender]) -> dict[str, Any]:
        """Return compact non-mutating tender overview for list/detail UI and reports."""
        if not tenders:
            return {
                "has_tenders": False,
                "tender_count": 0,
                "verified_official_tenders_count": 0,
                "unverified_secondary_leads_count": 0,
                "latest_tender_status": TenderLifecycleStatus.NOT_PUBLISHED.value,
                "latest_tender_id": None,
                "has_cancelled_or_annulled_tender": False,
                "has_retendered": False,
                "contractor_name": None,
            }
        latest = tenders[0]
        official_cnt = sum(
            1
            for t in tenders
            if TenderLifecycleService.is_official_tender_verification(t.verification_outcome)
        )
        lead_cnt = len(tenders) - official_cnt
        return {
            "has_tenders": True,
            "tender_count": len(tenders),
            "verified_official_tenders_count": official_cnt,
            "unverified_secondary_leads_count": lead_cnt,
            "latest_tender_status": latest.tender_status,
            "latest_tender_id": latest.tender_id or latest.tender_reference_number,
            "has_cancelled_or_annulled_tender": any(
                t.tender_status
                in (TenderLifecycleStatus.CANCELLED.value, TenderLifecycleStatus.ANNULLED.value)
                for t in tenders
            ),
            "has_retendered": any(
                t.tender_status == TenderLifecycleStatus.RE_TENDERED.value
                or t.parent_tender_record_id is not None
                for t in tenders
            ),
            "contractor_name": latest.contractor_name,
        }

    @staticmethod
    def _map_tender_status_to_event_type(tender_status: str) -> Optional[str]:
        mapping = {
            TenderLifecycleStatus.PUBLISHED.value: LifecycleEventType.TENDER_PUBLICATION.value,
            TenderLifecycleStatus.RE_TENDERED.value: LifecycleEventType.TENDER_PUBLICATION.value,
            TenderLifecycleStatus.CANCELLED.value: LifecycleEventType.TENDER_CANCELLATION.value,
            TenderLifecycleStatus.ANNULLED.value: LifecycleEventType.TENDER_CANCELLATION.value,
            TenderLifecycleStatus.AWARDED.value: LifecycleEventType.CONTRACT_AWARD.value,
        }
        return mapping.get(tender_status)

    @staticmethod
    def _default_summary(
        tender: ProjectTender, prev_status: Optional[str], new_status: str
    ) -> str:
        ident = tender.tender_id or tender.tender_reference_number or tender.tender_title[:80]
        if prev_status:
            return (
                f"Tender '{ident}' transitioned from '{prev_status}' to '{new_status}' "
                "(underlying project status remains independently tracked)."
            )
        return (
            f"Tender '{ident}' recorded with procurement status '{new_status}'."
        )

    @staticmethod
    def _record_lifecycle_event(
        *,
        db: Session,
        project: InfrastructureProject,
        tender: ProjectTender,
        research_run_id: Optional[int],
        event_type: str,
        prev_val: Optional[str],
        new_val: Optional[str],
        summary: str,
        event_date: Optional[date],
        source_url: Optional[str],
        source_tier: Optional[str],
        verification_outcome: str,
        now: datetime,
    ) -> None:
        db.add(
            ProjectLifecycleEvent(
                project_id=project.id,
                research_run_id=research_run_id,
                tender_record_id=tender.id,
                event_type=event_type,
                previous_value=prev_val,
                new_value=new_val,
                event_summary=summary,
                event_date=event_date,
                source_url=source_url,
                source_tier=source_tier,
                verification_outcome=verification_outcome,
                is_inferred=False,
                recorded_at=now,
            )
        )
        project.latest_lifecycle_event = f"{event_type}: {summary[:180]}"
