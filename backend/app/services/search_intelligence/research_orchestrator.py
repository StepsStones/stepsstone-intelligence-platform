"""Research run orchestration for Module 2 keyword collection."""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.search_enums import KeywordRunStatus
from app.models.search_intelligence import KeywordResearchRun
from app.services.search_intelligence.collection_service import (
    CollectionExecutionSummary,
    KeywordMetricCollectionService,
)
from app.services.search_intelligence.keyword_service import (
    get_active_keywords,
    get_active_locations,
)

logger = logging.getLogger(__name__)


class ConcurrentKeywordRunError(Exception):
    """Raised when a Module 2 keyword collection run is already in progress."""

    def __init__(self, active_run_id: int, started_at: datetime):
        super().__init__(
            f"Keyword research run #{active_run_id} is already running "
            f"(started at {started_at.isoformat()})."
        )
        self.active_run_id = active_run_id
        self.started_at = started_at


class KeywordResearchOrchestrator:
    """Coordinates Module 2 collection runs, idempotency, partial failures, and audit state."""

    def __init__(
        self,
        *,
        settings: Optional[Settings] = None,
        collection_service: Optional[KeywordMetricCollectionService] = None,
    ):
        self.settings = settings or get_settings()
        self.collection_service = collection_service or KeywordMetricCollectionService(
            settings=self.settings
        )

    def start_collection_run(
        self,
        db: Session,
        *,
        trigger_type: str = "manual",
        location_names: Optional[list[str]] = None,
        keyword_ids: Optional[list[int]] = None,
        categories: Optional[list[str]] = None,
        idempotency_key: Optional[str] = None,
        include_google_ads: bool = True,
        include_google_trends: bool = True,
        include_keyword_ideas: bool = False,
    ) -> KeywordResearchRun:
        """Create and run a keyword collection cycle with idempotency and partial-failure safety."""
        if idempotency_key:
            existing = db.scalar(
                select(KeywordResearchRun).where(
                    KeywordResearchRun.idempotency_key == idempotency_key
                )
            )
            if existing is not None:
                logger.info(
                    "Returning existing Module 2 run #%s for idempotency_key=%s",
                    existing.id,
                    idempotency_key,
                )
                return existing

        stale_cutoff = datetime.now(timezone.utc) - timedelta(minutes=30)
        active_run = db.scalar(
            select(KeywordResearchRun)
            .where(
                KeywordResearchRun.execution_status == KeywordRunStatus.RUNNING.value,
                KeywordResearchRun.started_at >= stale_cutoff,
            )
            .limit(1)
        )
        if active_run is not None:
            raise ConcurrentKeywordRunError(active_run.id, active_run.started_at)

        keywords = get_active_keywords(db, keyword_ids=keyword_ids, categories=categories)
        locations = get_active_locations(db, location_names=location_names)

        enabled_sources: list[str] = []
        if include_google_ads:
            enabled_sources.append("google_ads_api")
        if include_google_trends and (
            (self.settings.google_trends_provider or "disabled").strip().lower() != "disabled"
        ):
            enabled_sources.append(self.settings.google_trends_provider.strip().lower())

        run = KeywordResearchRun(
            trigger_type=trigger_type,
            execution_status=KeywordRunStatus.RUNNING.value,
            source_types=enabled_sources,
            started_at=datetime.now(timezone.utc),
            total_keywords=len(keywords),
            total_locations=len(locations),
            total_metrics_collected=0,
            idempotency_key=idempotency_key,
        )
        db.add(run)
        db.commit()
        db.refresh(run)

        run_id = run.id
        if not keywords or not locations:
            run.execution_status = KeywordRunStatus.FAILED.value
            run.error_message = (
                "No active keywords or monitored locations available for collection."
            )
            run.completed_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(run)
            return run

        try:
            exec_summary: CollectionExecutionSummary = self.collection_service.collect_all(
                db,
                keywords=keywords,
                locations=locations,
                research_run_id=run_id,
                include_google_ads=include_google_ads,
                include_google_trends=include_google_trends,
                include_keyword_ideas=include_keyword_ideas,
            )

            run.total_metrics_collected = exec_summary.total_metrics_saved
            failed = [p for p in exec_summary.provider_results if p.status == "failed"]
            completed = [p for p in exec_summary.provider_results if p.status == "completed"]
            disabled = [p for p in exec_summary.provider_results if p.status == "disabled"]

            errors = [
                f"{p.provider}: {p.error_message}" for p in failed if p.error_message
            ]
            if not completed and failed:
                run.execution_status = KeywordRunStatus.FAILED.value
                run.error_message = "; ".join(errors)
            elif failed:
                run.execution_status = KeywordRunStatus.COMPLETED_WITH_ERRORS.value
                run.error_message = "; ".join(errors)
            elif not completed and disabled:
                run.execution_status = KeywordRunStatus.FAILED.value
                run.error_message = "; ".join(
                    p.error_message or f"{p.provider} is disabled" for p in disabled
                )
            else:
                run.execution_status = KeywordRunStatus.COMPLETED.value
                run.error_message = None

            run.completed_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(run)
            return run
        except Exception as exc:
            logger.exception("Keyword research run #%s failed unexpectedly: %s", run_id, exc)
            db.rollback()
            failed_run = db.get(KeywordResearchRun, run_id)
            if failed_run is not None:
                failed_run.execution_status = KeywordRunStatus.FAILED.value
                failed_run.error_message = str(exc)
                failed_run.completed_at = datetime.now(timezone.utc)
                db.commit()
                db.refresh(failed_run)
                return failed_run
            raise
