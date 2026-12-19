"""Database-backed durable bulk research queue, bounded concurrency worker, retry & recovery."""

import logging
import socket
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Callable, Optional

from fastapi import HTTPException, status
from sqlalchemy import asc, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import SessionLocal
from app.models.enums import (
    BulkFilterMode,
    BulkJobItemStatus,
    BulkJobStatus,
    ProjectStatus,
    ResearchRunStatus,
    RunScope,
    TriggerType,
)
from app.models.infrastructure import InfrastructureProject, ResearchRun
from app.models.research_engine import BulkResearchJob, BulkResearchJobItem
from app.services.research.deep_research_orchestrator import (
    classify_research_error,
    execute_single_project_deep_research,
)
from app.services.research.openai_client import OpenAIResponsesClient

logger = logging.getLogger(__name__)

_ACTIVE_WORKER_THREADS: dict[int, threading.Thread] = {}
_WORKER_LOCK = threading.Lock()


def select_eligible_projects(
    db: Session,
    *,
    filter_mode: BulkFilterMode = BulkFilterMode.ALL,
    project_ids: Optional[list[int]] = None,
    stale_days: int = 15,
    max_projects_cap: int = 20,
) -> list[InfrastructureProject]:
    """Select bounded set of projects matching explicit IDs or structured bulk filter."""
    stmt = select(InfrastructureProject)

    if project_ids:
        unique_ids = list(dict.fromkeys(project_ids))
        stmt = stmt.where(InfrastructureProject.id.in_(unique_ids))
    elif filter_mode == BulkFilterMode.NEWLY_DISCOVERED:
        stmt = stmt.where(
            or_(
                InfrastructureProject.status == ProjectStatus.NEW.value,
                InfrastructureProject.deep_research_count == 0,
            )
        )
    elif filter_mode == BulkFilterMode.ONGOING:
        stmt = stmt.where(InfrastructureProject.status == ProjectStatus.ONGOING.value)
    elif filter_mode == BulkFilterMode.NOT_RESEARCHED_RECENTLY:
        cutoff = datetime.now(timezone.utc) - timedelta(days=stale_days)
        stmt = stmt.where(
            or_(
                InfrastructureProject.last_deep_research_at.is_(None),
                InfrastructureProject.last_deep_research_at < cutoff,
            )
        )
    elif filter_mode == BulkFilterMode.INCOMPLETE_INFO:
        stmt = stmt.where(
            or_(
                InfrastructureProject.completeness_score.is_(None),
                InfrastructureProject.completeness_score < 0.75,
                InfrastructureProject.estimated_cost.is_(None),
                InfrastructureProject.expected_completion_date.is_(None),
                InfrastructureProject.description.is_(None),
            )
        )
    elif filter_mode == BulkFilterMode.STATUS_CHANGED:
        stmt = stmt.where(
            or_(
                InfrastructureProject.has_conflicting_claims.is_(True),
                InfrastructureProject.status_history.any(),
            )
        )

    stmt = stmt.order_by(
        InfrastructureProject.last_deep_research_at.asc().nulls_first(),
        asc(InfrastructureProject.id),
    ).limit(max(1, max_projects_cap))

    return list(db.scalars(stmt).all())


class BulkResearchQueueService:
    """Persistent bulk job coordinator with retry backoff, concurrency caps & crash recovery."""

    def __init__(
        self,
        *,
        session_factory: Callable[[], Session] = SessionLocal,
        settings: Optional[Settings] = None,
        openai_client_factory: Optional[Callable[[], OpenAIResponsesClient]] = None,
    ):
        self.session_factory = session_factory
        self.settings = settings or get_settings()
        self.openai_client_factory = openai_client_factory
        self.worker_id = f"{socket.gethostname()}-{uuid.uuid4().hex[:8]}"

    def create_bulk_job(
        self,
        db: Session,
        *,
        trigger_type: TriggerType = TriggerType.MANUAL,
        filter_mode: BulkFilterMode = BulkFilterMode.INCOMPLETE_INFO,
        project_ids: Optional[list[int]] = None,
        concurrency_limit: Optional[int] = None,
        max_projects_cap: Optional[int] = None,
        max_total_tokens: Optional[int] = None,
        stale_days: int = 15,
        idempotency_key: Optional[str] = None,
    ) -> BulkResearchJob:
        """Create a durable BulkResearchJob and per-project items without launching uncontrolled runs."""
        if idempotency_key:
            existing = db.scalar(
                select(BulkResearchJob).where(BulkResearchJob.idempotency_key == idempotency_key)
            )
            if existing is not None:
                logger.info(
                    "Returning existing bulk job #%s for idempotency_key=%s",
                    existing.id,
                    idempotency_key,
                )
                return existing

        if not self.settings.openai_configured and self.openai_client_factory is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="OPENAI_API_KEY is not configured in backend .env.",
            )

        conc = min(
            max(1, concurrency_limit or self.settings.deep_research_max_concurrent),
            self.settings.deep_research_max_concurrent,
        )
        cap = min(
            max(1, max_projects_cap or self.settings.bulk_research_default_max_projects),
            100,
        )
        tok_budget = (
            max_total_tokens
            if max_total_tokens is not None
            else self.settings.bulk_research_default_token_budget
        )

        eligible = select_eligible_projects(
            db,
            filter_mode=filter_mode,
            project_ids=project_ids,
            stale_days=stale_days,
            max_projects_cap=cap,
        )
        now = datetime.now(timezone.utc)

        job = BulkResearchJob(
            trigger_type=trigger_type.value,
            filter_mode=filter_mode.value,
            status=BulkJobStatus.QUEUED.value if eligible else BulkJobStatus.COMPLETED.value,
            concurrency_limit=conc,
            max_projects_cap=cap,
            max_total_tokens=tok_budget,
            total_projects=len(eligible),
            model_used=self.settings.openai_model,
            idempotency_key=idempotency_key,
            heartbeat_at=now,
            completed_at=None if eligible else now,
        )
        db.add(job)
        db.flush()

        for proj in eligible:
            db.add(
                BulkResearchJobItem(
                    bulk_job_id=job.id,
                    project_id=proj.id,
                    status=BulkJobItemStatus.PENDING.value,
                    attempt_count=0,
                    max_attempts=self.settings.bulk_research_item_max_attempts,
                )
            )

        db.commit()
        db.refresh(job)
        logger.info(
            "Created bulk research job #%s (filter=%s, total=%s, conc=%s, cap=%s)",
            job.id,
            filter_mode.value,
            job.total_projects,
            conc,
            cap,
        )
        return job

    def spawn_worker_thread(self, job_id: int, *, use_ai_report: bool = True) -> None:
        """Spawn a tracked daemon worker thread for asynchronous durable execution."""
        with _WORKER_LOCK:
            existing_thread = _ACTIVE_WORKER_THREADS.get(job_id)
            if existing_thread and existing_thread.is_alive():
                return

            def _target() -> None:
                try:
                    self.process_bulk_job(job_id, use_ai_report=use_ai_report, wait_for_retry=True)
                finally:
                    with _WORKER_LOCK:
                        _ACTIVE_WORKER_THREADS.pop(job_id, None)

            thread = threading.Thread(
                target=_target,
                name=f"bulk-research-job-{job_id}",
                daemon=True,
            )
            _ACTIVE_WORKER_THREADS[job_id] = thread
            thread.start()

    def process_bulk_job(
        self,
        job_id: int,
        *,
        use_ai_report: bool = True,
        wait_for_retry: bool = False,
    ) -> BulkResearchJob:
        """Process all claimable items for a bulk job with bounded concurrency & error isolation."""
        with self.session_factory() as db:
            job = db.get(BulkResearchJob, job_id)
            if not job:
                raise ValueError(f"BulkResearchJob {job_id} not found.")
            if job.status in (
                BulkJobStatus.COMPLETED.value,
                BulkJobStatus.CANCELLED.value,
                BulkJobStatus.PAUSED.value,
            ):
                return job
            job.status = BulkJobStatus.RUNNING.value
            job.worker_instance_id = self.worker_id
            job.heartbeat_at = datetime.now(timezone.utc)
            if not job.started_at:
                job.started_at = datetime.now(timezone.utc)
            db.commit()
            conc = max(1, job.concurrency_limit)

        with ThreadPoolExecutor(max_workers=conc) as pool:
            while True:
                # Check job status, pause/cancel, and token budget before claiming new work
                state = self._refresh_and_check_state(job_id)
                if state in (
                    BulkJobStatus.PAUSED.value,
                    BulkJobStatus.CANCELLED.value,
                ):
                    break

                claimed = self._claim_next_items(job_id, limit=conc)
                if not claimed:
                    # Check if retry_scheduled items exist waiting for next_retry_at
                    next_wait = self._seconds_until_next_retry(job_id)
                    if next_wait is not None:
                        if wait_for_retry:
                            import time

                            time.sleep(min(next_wait, 10.0))
                            continue
                        # In non-blocking test/manual pass, mark retry items pending immediate check or stop
                        break
                    break

                futures = [
                    pool.submit(self._execute_job_item, job_id, item_id, use_ai_report)
                    for item_id in claimed
                ]
                for fut in futures:
                    fut.result()

        return self._finalize_or_sync_job(job_id)

    def _refresh_and_check_state(self, job_id: int) -> str:
        with self.session_factory() as db:
            job = db.get(BulkResearchJob, job_id)
            if not job:
                return BulkJobStatus.FAILED.value
            if job.status in (BulkJobStatus.PAUSED.value, BulkJobStatus.CANCELLED.value):
                return job.status

            # Enforce token budget cap cleanly without failing completed items
            if job.max_total_tokens is not None and job.total_tokens >= job.max_total_tokens:
                remaining = db.scalars(
                    select(BulkResearchJobItem).where(
                        BulkResearchJobItem.bulk_job_id == job_id,
                        BulkResearchJobItem.status.in_(
                            [BulkJobItemStatus.PENDING.value, BulkJobItemStatus.RETRY_SCHEDULED.value]
                        ),
                    )
                ).all()
                for item in remaining:
                    item.status = BulkJobItemStatus.SKIPPED.value
                    item.last_error = f"Skipped: job reached token budget ({job.max_total_tokens})."
                    job.skipped_projects += 1
                job.error_summary = (
                    (job.error_summary + "; ") if job.error_summary else ""
                ) + f"Token budget cap reached ({job.total_tokens}/{job.max_total_tokens})."
                db.commit()
            return job.status

    def _claim_next_items(self, job_id: int, *, limit: int) -> list[int]:
        now = datetime.now(timezone.utc)
        with self.session_factory() as db:
            job = db.get(BulkResearchJob, job_id)
            if not job or job.status in (
                BulkJobStatus.PAUSED.value,
                BulkJobStatus.CANCELLED.value,
            ):
                return []

            ready_items = list(
                db.scalars(
                    select(BulkResearchJobItem)
                    .where(
                        BulkResearchJobItem.bulk_job_id == job_id,
                        or_(
                            BulkResearchJobItem.status == BulkJobItemStatus.PENDING.value,
                            (
                                (BulkResearchJobItem.status == BulkJobItemStatus.RETRY_SCHEDULED.value)
                                & (
                                    (BulkResearchJobItem.next_retry_at.is_(None))
                                    | (BulkResearchJobItem.next_retry_at <= now)
                                )
                            ),
                        ),
                    )
                    .order_by(BulkResearchJobItem.id.asc())
                    .limit(limit)
                ).all()
            )
            claimed_ids: list[int] = []
            for item in ready_items:
                item.status = BulkJobItemStatus.PROCESSING.value
                item.attempt_count += 1
                item.started_at = now
                claimed_ids.append(item.id)

            job.heartbeat_at = now
            db.commit()
            return claimed_ids

    def _seconds_until_next_retry(self, job_id: int) -> Optional[float]:
        with self.session_factory() as db:
            item = db.scalar(
                select(BulkResearchJobItem)
                .where(
                    BulkResearchJobItem.bulk_job_id == job_id,
                    BulkResearchJobItem.status == BulkJobItemStatus.RETRY_SCHEDULED.value,
                )
                .order_by(BulkResearchJobItem.next_retry_at.asc())
                .limit(1)
            )
            if not item:
                return None
            if not item.next_retry_at:
                return 0.0
            target_dt = (
                item.next_retry_at.replace(tzinfo=timezone.utc)
                if item.next_retry_at.tzinfo is None
                else item.next_retry_at
            )
            delta = (target_dt - datetime.now(timezone.utc)).total_seconds()
            return max(0.0, delta)

    def _execute_job_item(self, job_id: int, item_id: int, use_ai_report: bool) -> None:
        with self.session_factory() as db:
            item = db.get(BulkResearchJobItem, item_id)
            job = db.get(BulkResearchJob, job_id)
            if not item or not job:
                return
            project_id = item.project_id
            attempt = item.attempt_count
            max_attempts = item.max_attempts
            idemp_key = f"bulk-{job_id}-proj-{project_id}-att-{attempt}"

            # Skip idempotently if an earlier attempt already completed a run for this job+project
            prior_completed = db.scalar(
                select(ResearchRun).where(
                    ResearchRun.bulk_job_id == job_id,
                    ResearchRun.target_project_id == project_id,
                    ResearchRun.status == ResearchRunStatus.COMPLETED.value,
                )
            )
            if prior_completed is not None:
                item.status = BulkJobItemStatus.COMPLETED.value
                item.research_run_id = prior_completed.id
                item.completed_at = datetime.now(timezone.utc)
                db.commit()
                return

            run = ResearchRun(
                trigger_type=job.trigger_type,
                run_scope=RunScope.BULK_REFRESH.value,
                target_project_id=project_id,
                bulk_job_id=job_id,
                bulk_filter=job.filter_mode,
                status=ResearchRunStatus.RUNNING.value,
                model_used=self.settings.openai_model,
                idempotency_key=idemp_key,
            )
            db.add(run)
            db.commit()
            db.refresh(run)
            item.research_run_id = run.id
            db.commit()

            client = self.openai_client_factory() if self.openai_client_factory else None
            retry_log = [{"attempt": attempt, "started_at": datetime.now(timezone.utc).isoformat()}]

            try:
                execute_single_project_deep_research(
                    db,
                    run=run,
                    project_id=project_id,
                    use_ai_report=use_ai_report,
                    settings=self.settings,
                    openai_client=client,
                    retry_log=retry_log,
                )
                item = db.get(BulkResearchJobItem, item_id)
                job = db.get(BulkResearchJob, job_id)
                run = db.get(ResearchRun, run.id)
                if item and job and run:
                    item.status = BulkJobItemStatus.COMPLETED.value
                    item.last_error = None
                    item.completed_at = datetime.now(timezone.utc)
                    job.completed_projects += 1
                    job.heartbeat_at = datetime.now(timezone.utc)
                    if run.total_tokens:
                        job.total_tokens += run.total_tokens
                    if run.estimated_cost_usd is not None:
                        job.estimated_cost_usd = (
                            (job.estimated_cost_usd or Decimal("0.000000"))
                            + run.estimated_cost_usd
                        )
                    db.commit()
            except Exception as exc:
                err_cat, is_retryable, safe_msg = classify_research_error(exc)
                db.rollback()
                item = db.get(BulkResearchJobItem, item_id)
                job = db.get(BulkResearchJob, job_id)
                if item and job:
                    now = datetime.now(timezone.utc)
                    item.last_error = f"[{err_cat}] {safe_msg}"
                    if is_retryable and attempt < max_attempts:
                        delay = min(60, 2 ** attempt)
                        item.status = BulkJobItemStatus.RETRY_SCHEDULED.value
                        item.next_retry_at = now + timedelta(seconds=delay)
                    else:
                        item.status = BulkJobItemStatus.FAILED.value
                        item.completed_at = now
                        job.failed_projects += 1
                    job.heartbeat_at = now
                    db.commit()

    def _finalize_or_sync_job(self, job_id: int) -> BulkResearchJob:
        with self.session_factory() as db:
            job = db.get(BulkResearchJob, job_id)
            if not job:
                raise ValueError(f"BulkResearchJob {job_id} not found.")

            items = list(
                db.scalars(
                    select(BulkResearchJobItem).where(BulkResearchJobItem.bulk_job_id == job_id)
                ).all()
            )
            counts = {s.value: 0 for s in BulkJobItemStatus}
            for it in items:
                counts[it.status] = counts.get(it.status, 0) + 1

            job.completed_projects = counts[BulkJobItemStatus.COMPLETED.value]
            job.failed_projects = counts[BulkJobItemStatus.FAILED.value]
            job.skipped_projects = counts[BulkJobItemStatus.SKIPPED.value]

            if job.status in (BulkJobStatus.PAUSED.value, BulkJobStatus.CANCELLED.value):
                db.commit()
                db.refresh(job)
                return job

            still_open = (
                counts[BulkJobItemStatus.PENDING.value]
                + counts[BulkJobItemStatus.PROCESSING.value]
                + counts[BulkJobItemStatus.RUNNING.value]
                + counts[BulkJobItemStatus.RETRY_SCHEDULED.value]
            )
            if still_open == 0:
                job.completed_at = datetime.now(timezone.utc)
                if job.failed_projects > 0 and job.completed_projects == 0:
                    job.status = BulkJobStatus.FAILED.value
                elif job.failed_projects > 0 or job.skipped_projects > 0:
                    job.status = BulkJobStatus.COMPLETED_WITH_ERRORS.value
                else:
                    job.status = BulkJobStatus.COMPLETED.value
                if job.failed_projects > 0 and not job.error_summary:
                    job.error_summary = f"{job.failed_projects} project item(s) failed after retries."
            db.commit()
            db.refresh(job)
            return job

    def pause_job(self, db: Session, job_id: int) -> BulkResearchJob:
        job = db.get(BulkResearchJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail=f"Bulk job {job_id} not found.")
        if job.status in (BulkJobStatus.COMPLETED.value, BulkJobStatus.CANCELLED.value):
            raise HTTPException(
                status_code=409, detail=f"Bulk job {job_id} is already {job.status}."
            )
        job.status = BulkJobStatus.PAUSED.value
        job.paused_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(job)
        return job

    def resume_job(self, db: Session, job_id: int, *, spawn_worker: bool = True) -> BulkResearchJob:
        job = db.get(BulkResearchJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail=f"Bulk job {job_id} not found.")
        if job.status in (BulkJobStatus.COMPLETED.value, BulkJobStatus.CANCELLED.value):
            raise HTTPException(
                status_code=409, detail=f"Bulk job {job_id} is already {job.status}."
            )
        job.status = BulkJobStatus.QUEUED.value
        job.heartbeat_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(job)
        if spawn_worker:
            self.spawn_worker_thread(job.id)
        return job

    def cancel_job(self, db: Session, job_id: int) -> BulkResearchJob:
        job = db.get(BulkResearchJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail=f"Bulk job {job_id} not found.")
        if job.status == BulkJobStatus.COMPLETED.value:
            raise HTTPException(status_code=409, detail=f"Bulk job {job_id} is already completed.")
        now = datetime.now(timezone.utc)
        job.status = BulkJobStatus.CANCELLED.value
        job.completed_at = now
        open_items = db.scalars(
            select(BulkResearchJobItem).where(
                BulkResearchJobItem.bulk_job_id == job_id,
                BulkResearchJobItem.status.in_(
                    [
                        BulkJobItemStatus.PENDING.value,
                        BulkJobItemStatus.RETRY_SCHEDULED.value,
                    ]
                ),
            )
        ).all()
        for it in open_items:
            it.status = BulkJobItemStatus.SKIPPED.value
            it.last_error = "Cancelled by operator."
            job.skipped_projects += 1
        db.commit()
        db.refresh(job)
        return job

    def recover_interrupted_jobs(self, *, auto_resume: bool = True) -> dict[str, int]:
        """Detect stale jobs/runs abandoned after backend restart and re-queue safely."""
        if auto_resume and getattr(self.settings, "single_request_research_enabled", False):
            auto_resume = False
        now = datetime.now(timezone.utc)
        stale_cutoff = now - timedelta(seconds=self.settings.bulk_research_stale_seconds)
        recovered_jobs = 0
        recovered_items = 0
        recovered_runs = 0
        jobs_to_resume: list[int] = []

        with self.session_factory() as db:
            # 1. Recover abandoned ResearchRun records stuck in 'running'
            stale_runs = list(
                db.scalars(
                    select(ResearchRun).where(
                        ResearchRun.status == ResearchRunStatus.RUNNING.value,
                        ResearchRun.started_at < stale_cutoff,
                    )
                ).all()
            )
            for run in stale_runs:
                run.status = ResearchRunStatus.FAILED.value
                run.error_category = "worker_interrupted"
                run.error_message = "Interrupted by backend restart prior to completion."
                run.completed_at = now
                recovered_runs += 1

            # 2. Recover stale BulkResearchJob rows & their processing items
            stale_jobs = list(
                db.scalars(
                    select(BulkResearchJob).where(
                        BulkResearchJob.status.in_(
                            [BulkJobStatus.RUNNING.value, BulkJobStatus.QUEUED.value]
                        ),
                        or_(
                            BulkResearchJob.heartbeat_at.is_(None),
                            BulkResearchJob.heartbeat_at < stale_cutoff,
                        ),
                    )
                ).all()
            )
            for job in stale_jobs:
                abandoned_items = list(
                    db.scalars(
                        select(BulkResearchJobItem).where(
                            BulkResearchJobItem.bulk_job_id == job.id,
                            BulkResearchJobItem.status.in_(
                                [BulkJobItemStatus.PROCESSING.value, BulkJobItemStatus.RUNNING.value]
                            ),
                        )
                    ).all()
                )
                for item in abandoned_items:
                    if item.attempt_count < item.max_attempts:
                        item.status = BulkJobItemStatus.RETRY_SCHEDULED.value
                        item.next_retry_at = now
                        item.last_error = "Recovered after interrupted worker restart."
                    else:
                        item.status = BulkJobItemStatus.FAILED.value
                        item.completed_at = now
                        item.last_error = "Abandoned after restart; max attempts reached."
                        job.failed_projects += 1
                    recovered_items += 1

                job.status = BulkJobStatus.QUEUED.value
                job.heartbeat_at = now
                recovered_jobs += 1
                jobs_to_resume.append(job.id)

            db.commit()

        if auto_resume:
            for jid in jobs_to_resume:
                self.spawn_worker_thread(jid)

        if recovered_jobs or recovered_runs:
            logger.info(
                "Startup recovery complete: jobs=%s, items=%s, runs=%s",
                recovered_jobs,
                recovered_items,
                recovered_runs,
            )
        return {
            "recovered_jobs": recovered_jobs,
            "recovered_items": recovered_items,
            "recovered_runs": recovered_runs,
        }
