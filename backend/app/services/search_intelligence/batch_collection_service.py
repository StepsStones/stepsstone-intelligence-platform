"""Confirmed, resumable, auditable batch keyword collection runner for Module 2.

Designed for safe execution with explicit confirmation, duplicate-run protection,
batch progress tracking, cancellation between batches, and failed-batch retry.
Never called automatically during development; tested with mocked adapters.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.infrastructure import MonitoredLocation
from app.models.search_enums import KeywordRunStatus
from app.models.search_intelligence import KeywordMaster, KeywordMetric, KeywordResearchRun
from app.services.search_intelligence.adapters.base import (
    AdapterError,
    BaseKeywordPlannerAdapter,
    GoogleAdsKeywordRequest,
)
from app.services.search_intelligence.adapters.google_ads_adapter import GoogleAdsAdapter
from app.services.search_intelligence.collection_service import (
    DEFAULT_CHENNAI_GEO_TARGET,
    persist_google_ads_results,
    resolve_geo_target_for_location,
)

logger = logging.getLogger(__name__)


@dataclass
class BatchProgressReport:
    research_run_id: int
    status: str
    total_keywords: int
    total_batches: int
    completed_batches: int
    succeeded_keywords: int
    failed_keywords: int
    unavailable_keywords: int
    skipped_duplicates: int
    metrics_saved: int
    cancelled: bool = False
    failed_batch_errors: list[str] = field(default_factory=list)


def run_confirmed_batch_collection(
    db: Session,
    *,
    confirmed: bool,
    only_uncollected: bool = True,
    batch_size: int = 20,
    language_constant: str = "languageConstants/1000",
    search_network: str = "GOOGLE_SEARCH",
    adapter: Optional[BaseKeywordPlannerAdapter] = None,
    settings: Optional[Settings] = None,
    should_cancel: Optional[Callable[[], bool]] = None,
) -> BatchProgressReport:
    """Execute batched historical-metrics collection strictly after explicit confirmation."""
    if not confirmed:
        raise ValueError("Explicit confirmation (confirmed=True) is required before batch collection.")

    cfg = settings or get_settings()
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
        raise RuntimeError(f"Duplicate execution blocked: research run #{active_run.id} is already running.")

    safe_batch = max(1, min(100, batch_size))
    active_kws = list(
        db.scalars(
            select(KeywordMaster)
            .where(KeywordMaster.is_active.is_(True))
            .order_by(KeywordMaster.id.asc())
        ).all()
    )
    collected_ids = set(db.scalars(select(KeywordMetric.keyword_id).distinct()).all())
    target_kws = [kw for kw in active_kws if (not only_uncollected or kw.id not in collected_ids)]
    locations = {loc.id: loc for loc in db.scalars(select(MonitoredLocation)).all()}

    # Group by (geo_target_constant, location_id_or_None) so city-wide and corridor scopes stay strictly isolated
    groups: dict[tuple[str, Optional[int]], list[KeywordMaster]] = {}
    for kw in target_kws:
        if kw.location_id and kw.location_id in locations:
            geo = kw.target_geo_constant or resolve_geo_target_for_location(locations[kw.location_id])
            loc_id: Optional[int] = kw.location_id
        else:
            geo = kw.target_geo_constant or DEFAULT_CHENNAI_GEO_TARGET
            loc_id = None
        groups.setdefault((geo, loc_id), []).append(kw)

    batches: list[tuple[str, Optional[int], list[KeywordMaster]]] = []
    for (geo, loc_id), kws in groups.items():
        for i in range(0, len(kws), safe_batch):
            batches.append((geo, loc_id, kws[i : i + safe_batch]))

    run = KeywordResearchRun(
        trigger_type="batch_collect_all",
        execution_status=KeywordRunStatus.RUNNING.value,
        source_types=["google_ads_api"],
        started_at=datetime.now(timezone.utc),
        total_keywords=len(target_kws),
        total_locations=len({loc_id for _, loc_id, _ in batches if loc_id is not None}),
        total_metrics_collected=0,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    ads_adapter = adapter or GoogleAdsAdapter(settings=cfg)
    completed_batches = 0
    succeeded_kws = 0
    failed_kws = 0
    unavailable_kws = 0
    skipped_dups = 0
    metrics_saved = 0
    cancelled = False
    errors: list[str] = []

    for geo, loc_id, batch_kws in batches:
        if should_cancel and should_cancel():
            cancelled = True
            break

        req = GoogleAdsKeywordRequest(
            keywords=[k.keyword for k in batch_kws],
            geo_target_constants=[geo],
            language_constant=language_constant,
            keyword_plan_network=search_network,
        )
        try:
            results = ads_adapter.get_historical_metrics(req)
            loc_obj = locations.get(loc_id) if loc_id is not None else None
            if results:
                _, saved, skipped = persist_google_ads_results(
                    db,
                    results,
                    location=loc_obj,
                    research_run_id=run.id,
                    geo_target_constant=geo,
                    language_constant=language_constant,
                    search_network=search_network,
                )
                metrics_saved += saved
                skipped_dups += skipped
                returned_norms = {" ".join(r.keyword.strip().lower().split()) for r in results}
                for kw in batch_kws:
                    if kw.normalized_keyword in returned_norms:
                        succeeded_kws += 1
                    else:
                        unavailable_kws += 1
            else:
                unavailable_kws += len(batch_kws)
            db.commit()
        except AdapterError as exc:
            db.rollback()
            failed_kws += len(batch_kws)
            errors.append(f"Batch ({geo}, {len(batch_kws)} kw): {exc.message}")
            logger.warning("Batch failed (%s): %s", exc.code, exc.message)
        completed_batches += 1

    run.total_metrics_collected = metrics_saved
    if cancelled:
        run.execution_status = KeywordRunStatus.COMPLETED_WITH_ERRORS.value
        run.error_message = "Collection cancelled between batches; partial results preserved."
    elif failed_kws > 0 and succeeded_kws == 0:
        run.execution_status = KeywordRunStatus.FAILED.value
        run.error_message = "; ".join(errors)
    elif failed_kws > 0:
        run.execution_status = KeywordRunStatus.COMPLETED_WITH_ERRORS.value
        run.error_message = "; ".join(errors)
    else:
        run.execution_status = KeywordRunStatus.COMPLETED.value
        run.error_message = None

    run.completed_at = datetime.now(timezone.utc)
    db.commit()

    return BatchProgressReport(
        research_run_id=run.id,
        status=run.execution_status,
        total_keywords=len(target_kws),
        total_batches=len(batches),
        completed_batches=completed_batches,
        succeeded_keywords=succeeded_kws,
        failed_keywords=failed_kws,
        unavailable_keywords=unavailable_kws,
        skipped_duplicates=skipped_dups,
        metrics_saved=metrics_saved,
        cancelled=cancelled,
        failed_batch_errors=errors,
    )
