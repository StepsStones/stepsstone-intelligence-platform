"""Phase F Search Intelligence Automation & Report Delivery orchestration service.

Reuses existing AutomationSchedule (distinct workflow_key='search_intelligence_15day')
so Module 1 Infrastructure Intelligence scheduling and budgets remain 100% untouched.
Scheduling is DISABLED by default. Zero paid AI calls; read-only Google Ads only.
"""

import logging
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.automation import AutomationSchedule
from app.models.search_enums import KeywordRunStatus
from app.models.search_intelligence import KeywordMaster, KeywordMetric, KeywordResearchRun
from app.services.search_intelligence.adapters.base import BaseKeywordPlannerAdapter
from app.services.search_intelligence.adapters.google_ads_adapter import GoogleAdsAdapter
from app.services.search_intelligence.analytics_service import (
    build_deterministic_insights,
    build_executive_overview,
    estimate_bulk_collection,
)
from app.services.search_intelligence.batch_collection_service import (
    run_confirmed_batch_collection,
)
from app.services.search_intelligence.export_service import (
    generate_consolidated_pdf_bytes,
    generate_management_excel_bytes,
)

logger = logging.getLogger(__name__)

WORKFLOW_KEY_SEARCH = "search_intelligence_15day"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_EMAIL_ATTACHMENT_BYTES = 15 * 1024 * 1024
REPORTS_DIR = Path("generated_reports") / "search_intelligence"


@dataclass
class AutomationPipelineResult:
    research_run_id: Optional[int]
    status: str
    dry_run: bool
    freshness_status: str
    estimated_api_requests: int
    metrics_saved: int = 0
    failed_keywords: int = 0
    unavailable_keywords: int = 0
    pdf_path: Optional[str] = None
    xlsx_path: Optional[str] = None
    email_status: str = "skipped"
    email_subject: Optional[str] = None
    email_recipients: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def get_or_init_search_schedule(db: Session) -> AutomationSchedule:
    """Return or create the isolated Search Intelligence 15-day schedule (disabled by default)."""
    sched = db.scalar(
        select(AutomationSchedule).where(AutomationSchedule.workflow_key == WORKFLOW_KEY_SEARCH)
    )
    if sched is None:
        sched = AutomationSchedule(
            workflow_key=WORKFLOW_KEY_SEARCH,
            workflow_name="StepsStone 15-Day Search Intelligence Workflow",
            is_enabled=False,
            is_paused=True,
            interval_days=15,
            scheduler_provider="n8n",
            monthly_budget_usd=None,
            per_execution_budget_usd=None,
        )
        db.add(sched)
        db.commit()
        db.refresh(sched)
    return sched


def set_search_schedule_enabled(db: Session, *, enabled: bool) -> AutomationSchedule:
    sched = get_or_init_search_schedule(db)
    sched.is_enabled = enabled
    sched.is_paused = not enabled
    if enabled:
        now = datetime.now(timezone.utc)
        sched.next_scheduled_at = now + timedelta(days=sched.interval_days)
    else:
        sched.next_scheduled_at = None
    db.commit()
    db.refresh(sched)
    return sched


def check_monthly_freshness(
    db: Session,
    *,
    stale_days: int = 30,
    unavailable_retry_days: int = 90,
) -> dict[str, Any]:
    """Detect whether pending, stale, or quarterly-retry unavailable keywords warrant collection."""
    active_count = int(
        db.scalar(select(func.count(KeywordMaster.id)).where(KeywordMaster.is_active.is_(True))) or 0
    )
    collected_count = int(
        db.scalar(select(func.count(func.distinct(KeywordMetric.keyword_id)))) or 0
    )
    pending_count = max(0, active_count - collected_count)
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=stale_days)
    retry_cutoff = now - timedelta(days=unavailable_retry_days)

    stale_kw_count = int(
        db.scalar(
            select(func.count(func.distinct(KeywordMetric.keyword_id))).where(
                KeywordMetric.collected_at < cutoff,
                KeywordMetric.search_period != "rolling_12m",
            )
        )
        or 0
    )
    unavailable_kw_count = int(
        db.scalar(
            select(func.count(func.distinct(KeywordMetric.keyword_id))).where(
                KeywordMetric.search_period == "rolling_12m",
                KeywordMetric.average_monthly_searches.is_(None),
            )
        )
        or 0
    )
    unavailable_due_for_retry = int(
        db.scalar(
            select(func.count(func.distinct(KeywordMetric.keyword_id))).where(
                KeywordMetric.search_period == "rolling_12m",
                KeywordMetric.average_monthly_searches.is_(None),
                KeywordMetric.collected_at < retry_cutoff,
            )
        )
        or 0
    )
    latest_period = db.scalar(
        select(func.max(KeywordMetric.search_period)).where(
            KeywordMetric.search_period != "rolling_12m"
        )
    )
    last_collected_at = db.scalar(select(func.max(KeywordMetric.collected_at)))
    needs_collection = pending_count > 0 or stale_kw_count > 0 or unavailable_due_for_retry > 0

    return {
        "active_keywords": active_count,
        "collected_keywords": collected_count,
        "pending_keywords": pending_count,
        "stale_keywords": stale_kw_count,
        "unavailable_keywords": unavailable_kw_count,
        "unavailable_retry_interval_days": unavailable_retry_days,
        "unavailable_due_for_retry": unavailable_due_for_retry,
        "latest_monthly_period": latest_period,
        "last_collected_at": last_collected_at.isoformat() if last_collected_at else None,
        "needs_collection": needs_collection,
        "freshness_status": "needs_update" if needs_collection else "fresh",
    }


def get_search_automation_status(
    db: Session,
    *,
    settings: Optional[Settings] = None,
) -> dict[str, Any]:
    cfg = settings or get_settings()
    sched = get_or_init_search_schedule(db)
    freshness = check_monthly_freshness(db)
    ads_status = GoogleAdsAdapter(settings=cfg).get_connection_status()
    est = estimate_bulk_collection(db, batch_size=20, only_uncollected=True)

    runs = list(
        db.scalars(
            select(KeywordResearchRun)
            .order_by(desc(KeywordResearchRun.started_at), desc(KeywordResearchRun.id))
            .limit(10)
        ).all()
    )
    last_success = next(
        (
            r
            for r in runs
            if r.execution_status
            in (KeywordRunStatus.COMPLETED.value, KeywordRunStatus.COMPLETED_WITH_ERRORS.value)
        ),
        None,
    )

    monthly_kw_count = int(
        db.scalar(
            select(func.count(func.distinct(KeywordMetric.keyword_id))).where(
                KeywordMetric.search_period != "rolling_12m",
                KeywordMetric.average_monthly_searches.is_not(None),
            )
        )
        or 0
    )

    return {
        "workflow_key": WORKFLOW_KEY_SEARCH,
        "schedule_enabled": bool(sched.is_enabled),
        "schedule_paused": bool(sched.is_paused),
        "interval_days": sched.interval_days,
        "next_scheduled_run_at": sched.next_scheduled_at.isoformat() if sched.next_scheduled_at else None,
        "last_successful_run_at": (
            last_success.completed_at.isoformat()
            if last_success and last_success.completed_at
            else None
        ),
        "google_ads_status": ads_status,
        "freshness": freshness,
        "keywords_with_monthly_history": monthly_kw_count,
        "estimated_api_requests": est["estimated_api_requests"],
        "recent_runs": [
            {
                "id": r.id,
                "trigger_type": r.trigger_type,
                "execution_status": r.execution_status,
                "total_keywords": r.total_keywords,
                "total_metrics_collected": r.total_metrics_collected,
                "started_at": r.started_at.isoformat() if r.started_at else None,
                "completed_at": r.completed_at.isoformat() if r.completed_at else None,
                "error_message": r.error_message,
            }
            for r in runs
        ],
        "smtp_configured": bool(cfg.smtp_enabled and cfg.smtp_host),
        "read_only_google_ads": True,
    }


def validate_email_recipients(recipients: list[str]) -> list[str]:
    clean = []
    for raw in recipients:
        addr = raw.strip()
        if addr and EMAIL_RE.match(addr):
            clean.append(addr)
    return clean


def build_email_summary(db: Session, reporting_date: str) -> tuple[str, str]:
    ov = build_executive_overview(db)
    ins = build_deterministic_insights(db)
    dq = ov.get("data_quality") or {}
    subject = f"StepsStone | Search Intelligence Report | {reporting_date}"
    lines = [
        "StepsStone Promoters Pvt. Ltd. — Search Intelligence Executive Summary",
        f"Reporting Period: {ov['analysis_period']}",
        "",
        f"• Active Keywords: {ov['active_keywords']} ({ov['keywords_with_data']} processed)",
        f"• Historical Monthly Records: {ov['total_metric_records']:,} ({dq.get('unavailable_keywords', 0)} no-volume placeholders)",
        f"• Corridors Covered: {ov['corridors_with_data']} / {ov['total_corridors']}",
        f"• Rising / Declining Keywords: {ov['rising_keywords_count']} / {ov['declining_keywords_count']}",
        "",
        "Key Observations:",
    ]
    for obs in (ins.get("observations") or [])[:5]:
        lines.append(f"  - {obs}")
    lines.extend(
        [
            "",
            "Attachments: Consolidated Executive PDF & 11-Sheet Excel Management Workbook.",
            "Note: Metrics reflect Google Ads historical search estimates (read-only), not confirmed sales or market share.",
        ]
    )
    return subject, "\n".join(lines)


def run_search_automation_pipeline(
    db: Session,
    *,
    dry_run: bool = True,
    generate_reports: bool = True,
    send_email: bool = False,
    recipients: Optional[list[str]] = None,
    include_excel: bool = True,
    adapter: Optional[BaseKeywordPlannerAdapter] = None,
    smtp_sender: Optional[Callable[[str, str, list[str], list[tuple[str, bytes, str]]], bool]] = None,
    settings: Optional[Settings] = None,
) -> AutomationPipelineResult:
    """Run full Phase F Search Intelligence pipeline safely (defaults to dry_run=True)."""
    cfg = settings or get_settings()
    freshness = check_monthly_freshness(db)
    est = estimate_bulk_collection(db, batch_size=20, only_uncollected=True)
    reporting_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    result = AutomationPipelineResult(
        research_run_id=None,
        status="preview" if dry_run else "running",
        dry_run=dry_run,
        freshness_status=freshness["freshness_status"],
        estimated_api_requests=est["estimated_api_requests"],
    )

    # Stage 1: Collection (only when explicitly not dry_run)
    if not dry_run:
        if not freshness["needs_collection"] and adapter is None:
            result.status = "skipped_fresh"
        else:
            try:
                batch_rep = run_confirmed_batch_collection(
                    db,
                    confirmed=True,
                    only_uncollected=True,
                    batch_size=20,
                    adapter=adapter,
                    settings=cfg,
                )
                result.research_run_id = batch_rep.research_run_id
                result.metrics_saved = batch_rep.metrics_saved
                result.failed_keywords = batch_rep.failed_keywords
                result.unavailable_keywords = batch_rep.unavailable_keywords
                result.status = batch_rep.status
                if batch_rep.failed_batch_errors:
                    result.errors.extend(batch_rep.failed_batch_errors)
            except RuntimeError as exc:
                result.status = "blocked_duplicate"
                result.errors.append(str(exc))
                return result

    # Stage 2: Report generation (reuses Phase E services, zero OpenAI cost)
    attachments: list[tuple[str, bytes, str]] = []
    if generate_reports:
        try:
            REPORTS_DIR.mkdir(parents=True, exist_ok=True)
            pdf_bytes = generate_consolidated_pdf_bytes(db)
            pdf_file = REPORTS_DIR / "stepsstone_search_intelligence_report.pdf"
            pdf_file.write_bytes(pdf_bytes)
            result.pdf_path = str(pdf_file)
            attachments.append((pdf_file.name, pdf_bytes, "application/pdf"))

            if include_excel:
                xlsx_bytes = generate_management_excel_bytes(db)
                xlsx_file = REPORTS_DIR / "stepsstone_search_intelligence_report.xlsx"
                xlsx_file.write_bytes(xlsx_bytes)
                result.xlsx_path = str(xlsx_file)
                attachments.append(
                    (
                        xlsx_file.name,
                        xlsx_bytes,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                )
        except Exception as exc:
            logger.exception("Search Intelligence report generation failed: %s", exc)
            result.errors.append(f"Report generation failed: {exc}")
            result.status = "failed"
            return result

    # Stage 3: Email delivery (never sends real SMTP unless explicitly wired & enabled)
    if send_email:
        valid_recips = validate_email_recipients(recipients or cfg.automation_to_list)
        if not valid_recips:
            result.email_status = "failed_no_valid_recipients"
            result.errors.append("No valid email recipients provided.")
        elif sum(len(data) for _, data, _ in attachments) > MAX_EMAIL_ATTACHMENT_BYTES:
            result.email_status = "failed_attachment_too_large"
            result.errors.append("Combined report attachments exceed 15 MB limit.")
        else:
            subject, body = build_email_summary(db, reporting_date)
            result.email_subject = subject
            result.email_recipients = valid_recips
            if smtp_sender is not None:
                ok = smtp_sender(subject, body, valid_recips, attachments)
                result.email_status = "sent_mocked" if ok else "failed_delivery"
            else:
                result.email_status = "dry_run_preview"

    if result.status in ("preview", "running"):
        result.status = "completed_dry_run" if dry_run else "completed"
    return result
