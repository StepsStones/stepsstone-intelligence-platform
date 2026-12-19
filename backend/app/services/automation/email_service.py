"""Phase 6.4 Automatic Management Email Delivery via configurable SMTP & durable ledger."""

import hashlib
import logging
import re
import smtplib
import socket
import ssl
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from html import escape
from pathlib import Path
from typing import Any, Callable, Optional, Protocol

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, get_settings
from app.models.automation import (
    AutomationConsolidatedReport,
    AutomationEmailDelivery,
    AutomationExecution,
    AutomationSchedule,
)
from app.models.enums import (
    AutomationExecutionStatus,
    AutomationStage,
    AutomationStepStatus,
    EmailDeliveryStatus,
)
from app.services.automation.orchestration_service import (
    compute_exponential_backoff_seconds,
    get_or_init_schedule,
)
from app.services.automation.report_orchestrator import resolve_reports_storage_root
from app.services.automation.research_runner import _set_step_state

logger = logging.getLogger(__name__)

_EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
)

TRANSIENT_SMTP_EXCEPTIONS = (
    TimeoutError,
    socket.timeout,
    ConnectionError,
    OSError,
    smtplib.SMTPServerDisconnected,
    smtplib.SMTPConnectError,
)


class SmtpTransportProtocol(Protocol):
    """Protocol for injectable/mockable SMTP delivery transport."""

    def send_message(
        self,
        message: EmailMessage,
        *,
        from_addr: str,
        to_addrs: list[str],
        settings: Settings,
    ) -> dict[str, Any]:
        """Deliver an EmailMessage and return safe provider response metadata."""


@dataclass
class PreparedAttachment:
    kind: str  # consolidated | individual
    filename: str
    path: Path
    size_bytes: int
    project_id: Optional[int] = None


class StdlibSmtpTransport:
    """Production SMTP transport backed by Python smtplib with STARTTLS/SSL & timeouts."""

    def send_message(
        self,
        message: EmailMessage,
        *,
        from_addr: str,
        to_addrs: list[str],
        settings: Settings,
    ) -> dict[str, Any]:
        host = (settings.smtp_host or "").strip()
        port = int(settings.smtp_port)
        timeout = int(settings.smtp_timeout_seconds)
        tls_context = ssl.create_default_context()

        if settings.smtp_use_ssl:
            with smtplib.SMTP_SSL(host, port, timeout=timeout, context=tls_context) as server:
                return self._auth_and_send(server, message, from_addr, to_addrs, settings)

        with smtplib.SMTP(host, port, timeout=timeout) as server:
            server.ehlo()
            if settings.smtp_use_tls:
                server.starttls(context=tls_context)
                server.ehlo()
            return self._auth_and_send(server, message, from_addr, to_addrs, settings)

    @staticmethod
    def _auth_and_send(
        server: smtplib.SMTP,
        message: EmailMessage,
        from_addr: str,
        to_addrs: list[str],
        settings: Settings,
    ) -> dict[str, Any]:
        username = (settings.smtp_username or "").strip()
        password = settings.smtp_password or ""
        if username:
            server.login(username, password)
        refused = server.send_message(message, from_addr=from_addr, to_addrs=to_addrs)
        if refused:
            raise smtplib.SMTPRecipientsRefused(refused)
        code, noop_msg = server.noop()
        return {
            "provider": "smtp",
            "host": (settings.smtp_host or "").strip(),
            "port": int(settings.smtp_port),
            "security": "ssl" if settings.smtp_use_ssl else ("starttls" if settings.smtp_use_tls else "plain"),
            "status_code": int(code),
            "server_reply": (
                noop_msg.decode("utf-8", errors="replace")
                if isinstance(noop_msg, bytes)
                else str(noop_msg)
            )[:200],
            "message_id": str(message.get("Message-ID") or ""),
        }


def validate_email_address(raw: str) -> str:
    """Validate and normalize a single email address, blocking header-injection characters."""
    if not isinstance(raw, str):
        raise ValueError("Email address must be a string.")
    if any(ch in raw for ch in ("\r", "\n", "\x00", ",", ";")):
        raise ValueError("Invalid control or delimiter characters in email address.")
    cleaned = raw.strip().lower()
    if not cleaned or len(cleaned) > 320 or not _EMAIL_RE.match(cleaned):
        raise ValueError("Invalid email address syntax.")
    return cleaned


def parse_and_validate_recipients(
    to_raw: list[str],
    cc_raw: Optional[list[str]] = None,
) -> tuple[list[str], list[str], list[str]]:
    """Validate TO and CC lists cleanly, deduplicating case-insensitively."""
    seen: set[str] = set()
    valid_to: list[str] = []
    valid_cc: list[str] = []
    invalid: list[str] = []

    for item in to_raw or []:
        text = str(item or "").strip()
        if not text:
            continue
        try:
            addr = validate_email_address(text)
            if addr not in seen:
                seen.add(addr)
                valid_to.append(addr)
        except ValueError:
            invalid.append(text[:120])

    for item in cc_raw or []:
        text = str(item or "").strip()
        if not text:
            continue
        try:
            addr = validate_email_address(text)
            if addr not in seen:
                seen.add(addr)
                valid_cc.append(addr)
        except ValueError:
            invalid.append(text[:120])

    return valid_to, valid_cc, invalid


def redact_secrets(text: str, settings: Optional[Settings] = None) -> str:
    """Scrub SMTP password and backend secrets from persisted error text and logs."""
    cfg = settings or get_settings()
    cleaned = str(text or "")
    for secret in (
        cfg.smtp_password,
        cfg.openai_api_key,
        cfg.n8n_webhook_secret,
        cfg.n8n_webhook_secret_previous,
        cfg.n8n_hmac_signing_secret,
        cfg.automation_admin_api_key,
    ):
        if secret and len(secret.strip()) >= 3:
            cleaned = cleaned.replace(secret, "[REDACTED]")
            cleaned = cleaned.replace(secret.strip(), "[REDACTED]")
    return cleaned


def resolve_execution_recipients(
    *,
    schedule: AutomationSchedule,
    settings: Settings,
) -> tuple[list[str], list[str]]:
    """Resolve TO and optional CC recipients from persistent schedule or env fallback."""
    to_raw = list(schedule.recipient_emails or []) or list(settings.automation_to_list)
    cc_raw = list(getattr(schedule, "cc_emails", None) or []) or list(settings.automation_cc_list)
    valid_to, valid_cc, _ = parse_and_validate_recipients(to_raw, cc_raw)
    return valid_to, valid_cc


def validate_smtp_configuration(
    settings: Settings,
    *,
    schedule: Optional[AutomationSchedule] = None,
    require_recipients: bool = True,
) -> dict[str, Any]:
    """Validate SMTP readiness without exposing passwords or sensitive credentials."""
    issues: list[str] = []
    smtp_enabled = bool(settings.smtp_enabled)
    host = (settings.smtp_host or "").strip()
    from_raw = (settings.smtp_from_email or "").strip()
    username = (settings.smtp_username or "").strip()
    password = settings.smtp_password or ""

    to_raw = (
        list(schedule.recipient_emails or []) or list(settings.automation_to_list)
        if schedule is not None
        else list(settings.automation_to_list)
    )
    cc_raw = (
        list(getattr(schedule, "cc_emails", None) or []) or list(settings.automation_cc_list)
        if schedule is not None
        else list(settings.automation_cc_list)
    )
    valid_to, valid_cc, invalid_addrs = parse_and_validate_recipients(to_raw, cc_raw)

    if not host:
        issues.append("SMTP_HOST is missing.")
    elif any(ch in host for ch in (" ", "\r", "\n")):
        issues.append("SMTP_HOST contains invalid whitespace/control characters.")

    if settings.smtp_use_tls and settings.smtp_use_ssl:
        issues.append("SMTP_USE_TLS and SMTP_USE_SSL cannot both be true simultaneously.")

    if not from_raw:
        issues.append("SMTP_FROM_EMAIL is missing.")
    else:
        try:
            validate_email_address(from_raw)
        except ValueError:
            issues.append("SMTP_FROM_EMAIL is not a valid email address.")

    if username and not password:
        issues.append("SMTP_USERNAME is set without SMTP_PASSWORD.")
    if password and not username:
        issues.append("SMTP_PASSWORD is set without SMTP_USERNAME.")

    if invalid_addrs:
        issues.append(f"Invalid recipient email format detected ({len(invalid_addrs)} entry/entries).")

    if require_recipients and not valid_to:
        issues.append("No valid management TO recipients configured (AUTOMATION_TO_EMAILS).")

    security_mode = (
        "ssl" if settings.smtp_use_ssl else ("starttls" if settings.smtp_use_tls else "plain")
    )
    configured = len(issues) == 0

    return {
        "smtp_enabled": smtp_enabled,
        "configured": configured,
        "smtp_host": host or None,
        "smtp_port": int(settings.smtp_port),
        "security_mode": security_mode,
        "smtp_auth_configured": bool(username and password),
        "from_email": from_raw or None,
        "from_email_configured": bool(from_raw) and ("SMTP_FROM_EMAIL" not in " ".join(issues)),
        "from_name": (settings.smtp_from_name or "StepsStone Intelligence Platform").strip(),
        "configured_to_emails": valid_to,
        "configured_cc_emails": valid_cc,
        "configured_recipient_count": len(valid_to),
        "configured_cc_count": len(valid_cc),
        "invalid_recipients_count": len(invalid_addrs),
        "max_attachment_bytes": int(settings.smtp_max_attachment_bytes),
        "max_individual_attachments": int(settings.smtp_max_individual_attachments),
        "issues": issues,
    }


def _classify_smtp_error(exc: Exception, settings: Settings) -> tuple[str, bool, str]:
    """Return (error_category, retryable, safe_message) with zero secret leakage."""
    raw = redact_secrets(f"{type(exc).__name__}: {str(exc)}", settings)[:600]
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return "smtp_auth_error", False, "SMTP authentication failed (check SMTP_USERNAME/SMTP_PASSWORD)."
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "smtp_recipient_error", False, "SMTP server refused one or more recipient addresses."
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return "smtp_sender_error", False, f"SMTP sender rejected: {raw}"
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "smtp_timeout", True, f"SMTP connection or send timed out: {raw}"
    if isinstance(exc, smtplib.SMTPResponseException):
        code = getattr(exc, "smtp_code", 0) or 0
        retryable = 400 <= int(code) < 500
        return ("smtp_transient_error" if retryable else "smtp_protocol_error"), retryable, raw
    if isinstance(exc, TRANSIENT_SMTP_EXCEPTIONS):
        return "smtp_network_error", True, raw
    return "smtp_delivery_error", False, raw


def _prepare_attachments_and_links(
    *,
    execution: AutomationExecution,
    consolidated: Optional[AutomationConsolidatedReport],
    settings: Settings,
) -> tuple[list[PreparedAttachment], list[dict[str, Any]], bool, int]:
    """Select consolidated + eligible individual PDFs within attachment limits, falling back to auth URLs."""
    root = resolve_reports_storage_root(settings)
    max_bytes = int(settings.smtp_max_attachment_bytes)
    max_ind = int(settings.smtp_max_individual_attachments)
    base_url = (settings.public_api_base_url or "http://localhost:8000/api/v1").rstrip("/")

    attached: list[PreparedAttachment] = []
    report_links: list[dict[str, Any]] = []
    links_fallback_used = False
    total_bytes = 0

    def _valid_pdf(raw_path: Optional[str]) -> Optional[Path]:
        if not raw_path:
            return None
        target = Path(raw_path).resolve()
        if not target.is_relative_to(root) or not target.exists() or not target.is_file():
            return None
        return target

    # 1. Consolidated management PDF (primary attachment)
    cons_raw = (consolidated.pdf_file_path if consolidated else None) or execution.consolidated_report_pdf_path
    cons_api_path = f"/automation/executions/{execution.id}/reports/consolidated/pdf"
    cons_url = f"{base_url}{cons_api_path}"
    cons_path = _valid_pdf(cons_raw)
    if cons_path is not None:
        size = cons_path.stat().st_size
        if size <= max_bytes:
            attached.append(
                PreparedAttachment(
                    kind="consolidated",
                    filename=f"stepsstone_consolidated_exec_{execution.id}.pdf",
                    path=cons_path,
                    size_bytes=size,
                )
            )
            total_bytes += size
            report_links.append(
                {
                    "kind": "consolidated",
                    "label": "Consolidated Chennai Infrastructure Report PDF",
                    "delivery_mode": "attached_and_linked",
                    "api_path": cons_api_path,
                    "url": cons_url,
                    "size_bytes": size,
                }
            )
        else:
            links_fallback_used = True
            report_links.append(
                {
                    "kind": "consolidated",
                    "label": "Consolidated Chennai Infrastructure Report PDF (exceeds attachment limit)",
                    "delivery_mode": "authenticated_link",
                    "api_path": cons_api_path,
                    "url": cons_url,
                    "size_bytes": size,
                }
            )
    else:
        links_fallback_used = True
        report_links.append(
            {
                "kind": "consolidated_json",
                "label": "Consolidated Report Endpoint (PDF unavailable)",
                "delivery_mode": "authenticated_link",
                "api_path": f"/automation/executions/{execution.id}/reports/consolidated",
                "url": f"{base_url}/automation/executions/{execution.id}/reports/consolidated",
                "size_bytes": None,
            }
        )

    # 2. Relevant individual project PDFs (sorted: newly generated first, then smallest/id)
    links = [
        lnk
        for lnk in (execution.project_report_links or [])
        if lnk.report_status in ("generated", "skipped_unchanged") and lnk.pdf_file_path
    ]
    links.sort(key=lambda lnk: (0 if lnk.report_status == "generated" else 1, lnk.project_id))

    ind_attached_count = 0
    for lnk in links:
        ind_path = _valid_pdf(lnk.pdf_file_path)
        api_path = f"/automation/executions/{execution.id}/reports/projects/{lnk.project_id}/pdf"
        full_url = f"{base_url}{api_path}"
        if ind_path is None:
            links_fallback_used = True
            report_links.append(
                {
                    "kind": "individual",
                    "project_id": lnk.project_id,
                    "label": f"Project #{lnk.project_id} Report (v{lnk.version_number or 1})",
                    "delivery_mode": "authenticated_link",
                    "api_path": f"/automation/executions/{execution.id}/reports/projects/{lnk.project_id}",
                    "url": f"{base_url}/automation/executions/{execution.id}/reports/projects/{lnk.project_id}",
                    "size_bytes": lnk.pdf_size_bytes,
                }
            )
            continue

        size = ind_path.stat().st_size
        can_attach = (ind_attached_count < max_ind) and ((total_bytes + size) <= max_bytes)
        if can_attach:
            attached.append(
                PreparedAttachment(
                    kind="individual",
                    project_id=lnk.project_id,
                    filename=f"stepsstone_exec_{execution.id}_project_{lnk.project_id}_v{lnk.version_number or 1}.pdf",
                    path=ind_path,
                    size_bytes=size,
                )
            )
            total_bytes += size
            ind_attached_count += 1
            report_links.append(
                {
                    "kind": "individual",
                    "project_id": lnk.project_id,
                    "label": f"Project #{lnk.project_id} PDF (v{lnk.version_number or 1})",
                    "delivery_mode": "attached_and_linked",
                    "api_path": api_path,
                    "url": full_url,
                    "size_bytes": size,
                }
            )
        else:
            links_fallback_used = True
            report_links.append(
                {
                    "kind": "individual",
                    "project_id": lnk.project_id,
                    "label": f"Project #{lnk.project_id} PDF (v{lnk.version_number or 1}) — link only",
                    "delivery_mode": "authenticated_link",
                    "api_path": api_path,
                    "url": full_url,
                    "size_bytes": size,
                }
            )

    return attached, report_links, links_fallback_used, total_bytes


def build_management_email_message(
    *,
    execution: AutomationExecution,
    consolidated: Optional[AutomationConsolidatedReport],
    to_addr: str,
    recipient_type: str,
    all_to_addrs: list[str],
    all_cc_addrs: list[str],
    attached: list[PreparedAttachment],
    report_links: list[dict[str, Any]],
    links_fallback_used: bool,
    settings: Settings,
) -> tuple[EmailMessage, str]:
    """Render a concise executive StepsStone briefing email accompanied by the detailed PDF."""
    payload = (consolidated.report_payload if consolidated else None) or {}
    exec_ts = (
        execution.completed_at
        or execution.started_at
        or execution.created_at
        or datetime.now(timezone.utc)
    )
    exec_date_str = exec_ts.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    report_date_str = str(payload.get("report_date") or exec_ts.astimezone(timezone.utc).strftime("%Y-%m-%d"))
    period_label = (
        (consolidated.research_period_label if consolidated else None)
        or payload.get("research_period")
        or f"15-Day Cycle ({report_date_str})"
    )
    subject = (
        f"StepsStone | Chennai Infrastructure Intelligence Report | {report_date_str} (Exec #{execution.id})"
    )[:490]

    monitored_locs = [
        item.get("location_name")
        for item in (payload.get("monitored_locations_12") or [])
        if isinstance(item, dict) and item.get("location_name")
    ]
    loc_count = len(monitored_locs) or 12

    cov = payload.get("coverage_summary") or {}
    ver_sum = payload.get("verification_summary") or {}
    total_tracked = cov.get("projects_covered", consolidated.projects_covered_count if consolidated else execution.reports_generated)
    verified_cnt = ver_sum.get("verified_count", 0)
    partial_cnt = ver_sum.get("partially_verified_count", 0)
    unver_cnt = ver_sum.get("unverified_count", 0)
    new_cnt = consolidated.new_projects_count if consolidated else execution.projects_created
    upd_cnt = consolidated.updated_projects_count if consolidated else execution.projects_updated
    snapshot_date = payload.get("data_snapshot_date") or exec_date_str

    # 3 to 5 concise executive highlights from stored payload
    hl_candidates: list[str] = list((payload.get("management_highlights") or {}).get("email_highlights") or [])
    for item in (payload.get("newly_discovered_projects") or []) + (payload.get("updated_projects") or []):
        if isinstance(item, dict) and item.get("project_name"):
            line = f"{item['project_name']}: {item.get('summary', '')}".strip()
            if line not in hl_candidates:
                hl_candidates.append(line)
    highlights = hl_candidates[:5] or [
        f"Portfolio snapshot covers {total_tracked} infrastructure project(s) across {loc_count} monitored Chennai growth corridors.",
        f"Verification summary: {verified_cnt} Verified, {partial_cnt} Partially Verified, {unver_cnt} Unverified.",
        "See the attached detailed management PDF for per-project scope, timelines, financials, and clickable official source links.",
    ]

    limitations = payload.get("research_limitations") or [
        "Verified official evidence and unverified/secondary reporting are tracked separately; unconfirmed proposals are never presented as official approvals.",
    ]

    from_email = validate_email_address(settings.smtp_from_email)
    from_name = (settings.smtp_from_name or "StepsStone Intelligence Platform").strip()

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((from_name, from_email))
    msg["To"] = ", ".join(all_to_addrs) if (recipient_type == "cc" and all_to_addrs) else to_addr
    if recipient_type == "cc":
        msg["Cc"] = to_addr
    elif all_cc_addrs:
        msg["Cc"] = ", ".join(all_cc_addrs)
    msg["Message-ID"] = make_msgid(domain=from_email.split("@", 1)[1])
    msg["X-StepsStone-Execution-UID"] = execution.execution_uid

    attached_names = [f"- {a.filename} ({round(a.size_bytes / 1024, 1)} KB)" for a in attached]
    valid_api_links = [
        lnk
        for lnk in report_links
        if isinstance(lnk.get("url"), str) and lnk["url"].startswith(("http://", "https://"))
    ]
    link_lines = [
        f"- {lnk['label']}: {lnk['url']} [{lnk['delivery_mode']}]"
        for lnk in valid_api_links
    ]

    plain_lines = [
        "Dear StepsStone Management Team,",
        "",
        "Please find attached the latest Chennai Infrastructure Intelligence Report prepared from the stored StepsStone intelligence data snapshot.",
        "",
        f"Reporting Period: {period_label}",
        f"Data Snapshot Timestamp: {snapshot_date}",
        f"Total Tracked Projects: {total_tracked} | Monitored Locations: {loc_count}",
        f"Verification Breakdown: {verified_cnt} Verified | {partial_cnt} Partially Verified | {unver_cnt} Unverified",
        f"Cycle Activity: {new_cnt} Newly Discovered | {upd_cnt} Materially Updated",
        "",
        "Key Management Highlights:",
        *[f"* {h}" for h in highlights],
        "",
        "Important Limitations & Unresolved Evidence Notice:",
        "- Verified official evidence vs. secondary/partial leads are strictly separated.",
        "- Unverified or incomplete records remain clearly flagged and do not confirm approvals or timelines.",
        *[f"- {lim}" for lim in limitations[:3]],
        "",
        "Attached PDF Report:",
        *(attached_names or ["- PDF attachment unavailable; use authenticated API link below if accessible."]),
        "",
        "Official StepsStone Website: https://stepsstone.in/",
    ]
    if valid_api_links:
        plain_lines.extend(
            [
                "",
                "Authenticated Report Download Links (API authorization required):",
                *link_lines,
            ]
        )

    html_highlights = "".join(f"<li style='margin-bottom:4px;'>{escape(str(h))}</li>" for h in highlights)
    html_attached = "".join(
        f"<li><strong>{escape(a.filename)}</strong> ({round(a.size_bytes / 1024, 1)} KB)</li>"
        for a in attached
    ) or "<li>PDF binary unavailable.</li>"
    html_lims = "".join(f"<li>{escape(str(lim))}</li>" for lim in limitations[:3])
    html_links_section = ""
    if valid_api_links:
        attr_esc = {'"': "&quot;", "'": "&#x27;"}
        html_links_items = "".join(
            f"<li><a href='{escape(str(lnk['url']), attr_esc)}' style='color:#1d4ed8;'>{escape(str(lnk['label']))}</a> "
            f"<span style='color:#64748b;font-size:11px;'>({escape(str(lnk['delivery_mode']))} — authenticated access)</span></li>"
            for lnk in valid_api_links
        )
        html_links_section = f"""
      <h3 style="font-size: 13px; color: #0f294a; margin: 14px 0 6px 0;">Authenticated Report Links</h3>
      <ul style="margin: 0; padding-left: 18px; font-size: 12px;">{html_links_items}</ul>"""

    html_body = f"""<!DOCTYPE html>
<html>
<body style="font-family: Arial, Helvetica, sans-serif; color: #1e293b; background: #f1f5f9; padding: 20px;">
  <div style="max-width: 680px; margin: 0 auto; background: #ffffff; border: 1px solid #cbd5e1; border-radius: 8px; overflow: hidden;">
    <div style="background: #0f294a; color: #ffffff; padding: 18px 24px;">
      <div style="font-size: 11px; letter-spacing: 0.08em; text-transform: uppercase; color: #93c5fd;">StepsStone Promoters Pvt. Ltd.</div>
      <h2 style="margin: 4px 0 0 0; font-size: 18px;">Chennai Infrastructure Intelligence Report — {escape(report_date_str)}</h2>
    </div>
    <div style="padding: 20px 24px; font-size: 13px; line-height: 1.55;">
      <p style="margin-top: 0;">Dear StepsStone Management Team,</p>
      <p>Please find attached the detailed <strong>Chennai Infrastructure Intelligence Report</strong> generated from the stored StepsStone database snapshot (<code>{escape(str(snapshot_date))}</code>) for reporting period <strong>{escape(str(period_label))}</strong>.</p>

      <table style="width: 100%; border-collapse: collapse; margin: 14px 0; font-size: 12px;">
        <tr style="background: #0f294a; color: #ffffff;">
          <th style="padding: 8px; border: 1px solid #cbd5e1; text-align: left;">Tracked Projects</th>
          <th style="padding: 8px; border: 1px solid #cbd5e1; text-align: left;">Locations</th>
          <th style="padding: 8px; border: 1px solid #cbd5e1; text-align: left;">Verified / Partial / Unver.</th>
          <th style="padding: 8px; border: 1px solid #cbd5e1; text-align: left;">New / Updated</th>
        </tr>
        <tr>
          <td style="padding: 8px; border: 1px solid #cbd5e1;"><strong>{total_tracked}</strong></td>
          <td style="padding: 8px; border: 1px solid #cbd5e1;">{loc_count}</td>
          <td style="padding: 8px; border: 1px solid #cbd5e1;">{verified_cnt} / {partial_cnt} / {unver_cnt}</td>
          <td style="padding: 8px; border: 1px solid #cbd5e1;">{new_cnt} / {upd_cnt}</td>
        </tr>
      </table>

      <h3 style="font-size: 13px; color: #0f294a; margin: 14px 0 6px 0;">Executive Highlights</h3>
      <ul style="margin: 0 0 14px 0; padding-left: 18px; font-size: 12.5px;">{html_highlights}</ul>

      <div style="background: #fffbeb; border: 1px solid #f59e0b; border-radius: 6px; padding: 12px; margin: 14px 0;">
        <div style="font-weight: bold; color: #92400e; margin-bottom: 4px; font-size: 12.5px;">Data Limitations &amp; Evidence Verification Notice</div>
        <p style="margin: 0 0 6px 0; font-size: 12px; color: #78350f;">
          Verified official evidence and secondary/partial leads are strictly separated. Unconfirmed proposals or missing dates/budgets remain explicitly flagged.
        </p>
        <ul style="margin: 0; padding-left: 18px; font-size: 11.5px; color: #78350f;">{html_lims}</ul>
      </div>

      <h3 style="font-size: 13px; color: #0f294a; margin: 14px 0 6px 0;">Attached Detailed Management PDF</h3>
      <ul style="margin: 0; padding-left: 18px; font-size: 12px;">{html_attached}</ul>
      {html_links_section}

      <hr style="border: 0; border-top: 1px solid #e2e8f0; margin: 16px 0;" />
      <p style="margin: 0; font-size: 12px; color: #475569;">
        Official Website: <a href="https://stepsstone.in/" style="color: #1d4ed8; font-weight: bold;">https://stepsstone.in/</a>
        &nbsp;•&nbsp; Full project profiles and clickable official sources are inside the attached PDF.
      </p>
    </div>
  </div>
</body>
</html>"""

    msg.set_content("\n".join(plain_lines))
    msg.add_alternative(html_body, subtype="html")

    for att in attached:
        msg.add_attachment(
            att.path.read_bytes(),
            maintype="application",
            subtype="pdf",
            filename=att.filename,
        )

    return msg, subject


class AutomationEmailDeliveryService:
    """Durable, idempotent management briefing email orchestrator with per-recipient tracking."""

    def __init__(
        self,
        *,
        settings: Optional[Settings] = None,
        transport: Optional[SmtpTransportProtocol] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings or get_settings()
        self.transport: SmtpTransportProtocol = transport or StdlibSmtpTransport()
        self.sleep_fn = sleep_fn

    def deliver_for_execution(
        self,
        db: Session,
        *,
        execution_id: int,
        retry_failed_only: bool = False,
        require_enabled: bool = False,
    ) -> AutomationExecution:
        """Send consolidated & individual report emails cleanly per configured recipient."""
        execution = db.scalar(
            select(AutomationExecution)
            .where(AutomationExecution.id == execution_id)
            .options(
                selectinload(AutomationExecution.steps),
                selectinload(AutomationExecution.project_report_links),
                selectinload(AutomationExecution.consolidated_report),
                selectinload(AutomationExecution.email_deliveries),
            )
        )
        if not execution:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Automation execution #{execution_id} not found.",
            )

        if execution.status == AutomationExecutionStatus.CANCELLED.value:
            execution.email_delivery_status = EmailDeliveryStatus.CANCELLED.value
            _set_step_state(
                db,
                execution,
                AutomationStage.EMAIL_DELIVERY.value,
                AutomationStepStatus.SKIPPED.value,
                error_message="Skipped email delivery: execution cancelled.",
                details={"reason": "cancelled"},
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Execution #{execution_id} is cancelled and cannot deliver emails.",
            )

        if not self.settings.smtp_enabled and not require_enabled:
            execution.email_delivery_status = EmailDeliveryStatus.SKIPPED_DISABLED.value
            _set_step_state(
                db,
                execution,
                AutomationStage.EMAIL_DELIVERY.value,
                AutomationStepStatus.SKIPPED.value,
                details={"reason": "SMTP delivery disabled (SMTP_ENABLED=false)."},
            )
            execution.execution_summary = {
                **(execution.execution_summary or {}),
                "email_delivery": EmailDeliveryStatus.SKIPPED_DISABLED.value,
            }
            if execution.status in (
                AutomationExecutionStatus.QUEUED.value,
                AutomationExecutionStatus.RUNNING.value,
            ):
                execution.status = AutomationExecutionStatus.COMPLETED.value
                execution.current_stage = AutomationStage.COMPLETED.value
            db.commit()
            return self._reload_execution(db, execution.id)

        schedule = get_or_init_schedule(db, workflow_key=execution.workflow_key, settings=self.settings)

        # Validate SMTP config & recipients before opening transport
        readiness = validate_smtp_configuration(
            self.settings, schedule=schedule, require_recipients=True
        )
        if require_enabled and not self.settings.smtp_enabled:
            readiness["issues"].insert(0, "SMTP delivery is disabled (SMTP_ENABLED=false).")
            readiness["configured"] = False

        if not readiness["configured"]:
            safe_err = redact_secrets("; ".join(readiness["issues"]), self.settings)[:1200]
            execution.email_delivery_status = EmailDeliveryStatus.FAILED.value
            execution.current_stage = AutomationStage.EMAIL_DELIVERY.value
            _set_step_state(
                db,
                execution,
                AutomationStage.EMAIL_DELIVERY.value,
                AutomationStepStatus.FAILED.value,
                attempt_delta=1,
                error_message=safe_err,
                details={"error_category": "smtp_config_error", "issues": readiness["issues"]},
            )
            self._apply_execution_outcome(
                execution=execution,
                email_ok=False,
                email_error=safe_err,
            )
            db.commit()
            return self._reload_execution(db, execution.id)

        valid_to, valid_cc = resolve_execution_recipients(schedule=schedule, settings=self.settings)
        recipient_plan: list[tuple[str, str]] = [(addr, "to") for addr in valid_to] + [
            (addr, "cc") for addr in valid_cc
        ]

        execution.current_stage = AutomationStage.EMAIL_DELIVERY.value
        _set_step_state(
            db,
            execution,
            AutomationStage.EMAIL_DELIVERY.value,
            AutomationStepStatus.RUNNING.value,
        )
        db.commit()

        cons = execution.consolidated_report
        attached, report_links, links_fallback_used, att_total_bytes = _prepare_attachments_and_links(
            execution=execution,
            consolidated=cons,
            settings=self.settings,
        )
        primary_att_path = str(attached[0].path) if attached else None
        att_manifest = [
            {
                "kind": a.kind,
                "filename": a.filename,
                "size_bytes": a.size_bytes,
                "project_id": a.project_id,
            }
            for a in attached
        ]

        from_email = validate_email_address(self.settings.smtp_from_email)
        existing_by_email: dict[str, AutomationEmailDelivery] = {
            (d.recipient_email or "").lower(): d for d in (execution.email_deliveries or [])
        }

        sent_count = 0
        skipped_dup_count = 0
        failed_msgs: list[str] = []

        for recipient, rtype in recipient_plan:
            # Cancellation check before every SMTP send
            db.refresh(execution)
            if execution.status == AutomationExecutionStatus.CANCELLED.value:
                failed_msgs.append("Execution cancelled before completing remaining recipients.")
                break

            row = existing_by_email.get(recipient)
            if row is not None and row.delivery_status == EmailDeliveryStatus.SENT.value:
                sent_count += 1
                skipped_dup_count += 1
                continue

            if retry_failed_only and row is not None and row.delivery_status not in (
                EmailDeliveryStatus.FAILED.value,
                EmailDeliveryStatus.PENDING.value,
                EmailDeliveryStatus.CANCELLED.value,
            ):
                if row.delivery_status == EmailDeliveryStatus.SENT.value:
                    sent_count += 1
                continue

            idem_digest = hashlib.sha256(
                f"phase6.4:{execution.id}:{recipient}".encode("utf-8")
            ).hexdigest()[:24]
            idem_key = f"auto-email-{execution.id}-{idem_digest}"

            msg, subject = build_management_email_message(
                execution=execution,
                consolidated=cons,
                to_addr=recipient,
                recipient_type=rtype,
                all_to_addrs=valid_to,
                all_cc_addrs=valid_cc,
                attached=attached,
                report_links=report_links,
                links_fallback_used=links_fallback_used,
                settings=self.settings,
            )

            if row is None:
                row = AutomationEmailDelivery(
                    execution_id=execution.id,
                    recipient_email=recipient,
                    recipient_type=rtype,
                    subject=subject,
                    delivery_status=EmailDeliveryStatus.PENDING.value,
                    attempt_count=0,
                    idempotency_key=idem_key,
                    attachment_path=primary_att_path,
                    attached_files_json=att_manifest,
                    attachment_total_bytes=att_total_bytes,
                    links_fallback_used=links_fallback_used,
                    report_links_json=report_links,
                )
                db.add(row)
                db.flush()
                existing_by_email[recipient] = row
            else:
                row.recipient_type = rtype
                row.subject = subject
                row.delivery_status = EmailDeliveryStatus.PENDING.value
                row.attachment_path = primary_att_path
                row.attached_files_json = att_manifest
                row.attachment_total_bytes = att_total_bytes
                row.links_fallback_used = links_fallback_used
                row.report_links_json = report_links

            db.commit()

            # Execute bounded retries with exponential backoff per recipient on transient SMTP errors
            max_retries = int(self.settings.smtp_retry_max_attempts)
            delivered_this_recipient = False
            last_exc_cat: Optional[str] = None
            last_exc_msg: Optional[str] = None
            resp_meta: Optional[dict[str, Any]] = None

            for retry_idx in range(max_retries + 1):
                now = datetime.now(timezone.utc)
                row.attempt_count += 1
                row.last_attempt_at = now
                execution.heartbeat_at = now
                db.commit()

                try:
                    resp_meta = self.transport.send_message(
                        msg,
                        from_addr=from_email,
                        to_addrs=[recipient],
                        settings=self.settings,
                    )
                    delivered_this_recipient = True
                    break
                except Exception as exc:
                    cat, retryable, safe_msg = _classify_smtp_error(exc, self.settings)
                    last_exc_cat = cat
                    last_exc_msg = safe_msg
                    if retryable and retry_idx < max_retries:
                        backoff_s = min(
                            60.0,
                            float(self.settings.smtp_retry_backoff_seconds) * (2**retry_idx),
                        )
                        if backoff_s > 0:
                            self.sleep_fn(backoff_s)
                        continue
                    break

            if delivered_this_recipient:
                now = datetime.now(timezone.utc)
                row.delivery_status = EmailDeliveryStatus.SENT.value
                row.sent_at = now
                row.next_retry_at = None
                row.error_category = None
                row.error_message = None
                row.provider_response_json = resp_meta
                row.provider_message_id = (
                    (resp_meta or {}).get("message_id") or f"smtp-{uuid.uuid4().hex[:12]}"
                )[:255]
                sent_count += 1
                db.commit()
            else:
                now = datetime.now(timezone.utc)
                delay_s = compute_exponential_backoff_seconds(
                    row.attempt_count,
                    base_seconds=self.settings.automation_retry_backoff_seconds,
                )
                row.delivery_status = EmailDeliveryStatus.FAILED.value
                row.error_category = last_exc_cat or "smtp_delivery_error"
                row.error_message = last_exc_msg or "Unknown SMTP delivery error."
                row.next_retry_at = now + timedelta(seconds=delay_s)
                row.provider_response_json = {"error_category": row.error_category}
                failed_msgs.append(f"{recipient}: {row.error_message}")
                db.commit()

        # Summarize across ALL configured rows for execution
        db.refresh(execution)
        all_rows = list(execution.email_deliveries or [])
        total_sent = sum(1 for r in all_rows if r.delivery_status == EmailDeliveryStatus.SENT.value)
        total_failed = sum(1 for r in all_rows if r.delivery_status == EmailDeliveryStatus.FAILED.value)

        if execution.status == AutomationExecutionStatus.CANCELLED.value:
            execution.email_delivery_status = EmailDeliveryStatus.CANCELLED.value
            step_status = AutomationStepStatus.SKIPPED.value
            email_ok = False
        elif total_failed > 0:
            execution.email_delivery_status = (
                EmailDeliveryStatus.PARTIAL_FAILURE.value
                if total_sent > 0
                else EmailDeliveryStatus.FAILED.value
            )
            step_status = AutomationStepStatus.FAILED.value
            email_ok = False
        elif total_sent > 0:
            execution.email_delivery_status = EmailDeliveryStatus.SENT.value
            step_status = AutomationStepStatus.COMPLETED.value
            email_ok = True
        else:
            execution.email_delivery_status = EmailDeliveryStatus.FAILED.value
            step_status = AutomationStepStatus.FAILED.value
            email_ok = False

        safe_combined_err = redact_secrets("; ".join(failed_msgs), self.settings)[:1200] if failed_msgs else None
        _set_step_state(
            db,
            execution,
            AutomationStage.EMAIL_DELIVERY.value,
            step_status,
            attempt_delta=1,
            error_message=safe_combined_err,
            details={
                "configured_to_count": len(valid_to),
                "configured_cc_count": len(valid_cc),
                "sent_count": total_sent,
                "failed_count": total_failed,
                "skipped_duplicates_count": skipped_dup_count,
                "attached_files_count": len(attached),
                "attachment_total_bytes": att_total_bytes,
                "links_fallback_used": links_fallback_used,
            },
        )
        self._apply_execution_outcome(
            execution=execution,
            email_ok=email_ok,
            email_error=safe_combined_err,
        )
        execution.execution_summary = {
            **(execution.execution_summary or {}),
            "email_delivery": execution.email_delivery_status,
            "email_sent_count": total_sent,
            "email_failed_count": total_failed,
            "email_attached_count": len(attached),
            "email_links_fallback_used": links_fallback_used,
        }
        db.commit()
        return self._reload_execution(db, execution.id)

    @staticmethod
    def _apply_execution_outcome(
        *,
        execution: AutomationExecution,
        email_ok: bool,
        email_error: Optional[str],
    ) -> None:
        """Ensure required email failure prevents false COMPLETED status while retry recovery heals cleanly."""
        if execution.status == AutomationExecutionStatus.CANCELLED.value:
            return
        if execution.budget_exhausted:
            return

        if not email_ok:
            execution.status = AutomationExecutionStatus.COMPLETED_WITH_ERRORS.value
            if execution.error_category not in ("partial_research_failure", "research_failure"):
                execution.error_category = "email_delivery_failed"
                execution.error_message = email_error or "Automated email delivery failed."
            return

        # Email succeeded across all recipients; check if prior failures were only email or report failures now healed
        links = list(execution.project_report_links or [])
        has_report_failures = any(lnk.report_status == "failed" for lnk in links) or (
            execution.consolidated_report is not None
            and execution.consolidated_report.generation_status == "failed"
        )
        has_research_failures = execution.error_category in ("partial_research_failure", "research_failure")
        if not has_report_failures and not has_research_failures:
            execution.status = AutomationExecutionStatus.COMPLETED.value
            execution.current_stage = AutomationStage.COMPLETED.value
            if execution.completed_at is None:
                execution.completed_at = datetime.now(timezone.utc)
            if execution.error_category == "email_delivery_failed":
                execution.error_category = None
                execution.error_message = None

    @staticmethod
    def _reload_execution(db: Session, execution_id: int) -> AutomationExecution:
        return db.scalar(
            select(AutomationExecution)
            .where(AutomationExecution.id == execution_id)
            .options(
                selectinload(AutomationExecution.steps),
                selectinload(AutomationExecution.project_report_links),
                selectinload(AutomationExecution.consolidated_report),
                selectinload(AutomationExecution.email_deliveries),
            )
        ) or db.get(AutomationExecution, execution_id)

    def deliver_test_email(
        self,
        db: Session,
        *,
        idempotency_key: Optional[str] = None,
    ) -> tuple[AutomationEmailDelivery, bool, dict[str, Any]]:
        """Send exactly ONE system test email with a deterministic existing-data PDF (0 Astra calls, 0 fake executions)."""
        from app.services.automation.report_orchestrator import (
            generate_existing_data_consolidated_pdf,
        )

        schedule = get_or_init_schedule(db, settings=self.settings)
        readiness = validate_smtp_configuration(
            self.settings, schedule=schedule, require_recipients=True
        )
        if not readiness["smtp_enabled"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="SMTP delivery is disabled (SMTP_ENABLED=false).",
            )
        if not readiness["configured"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"SMTP configuration invalid: {'; '.join(readiness['issues'])}",
            )

        cleaned_idem = (idempotency_key or "").strip() or None
        if cleaned_idem:
            existing = db.scalar(
                select(AutomationEmailDelivery).where(
                    AutomationEmailDelivery.idempotency_key == cleaned_idem
                )
            )
            if existing is not None and existing.delivery_status == EmailDeliveryStatus.SENT.value:
                files = list(existing.attached_files_json or [])
                first = files[0] if files else {}
                return (
                    existing,
                    True,
                    {
                        "filename": first.get("filename") or "stepsstone_consolidated_existing_data_test.pdf",
                        "size_bytes": existing.attachment_total_bytes or first.get("size_bytes") or 0,
                        "sha256": first.get("sha256") or "",
                    },
                )

        valid_to = list(readiness["configured_to_emails"])
        if not valid_to:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No valid TO recipient configured in AUTOMATION_TO_EMAILS.",
            )
        to_addr = valid_to[0]
        from_email = validate_email_address(str(readiness["from_email"]))
        from_name = str(readiness["from_name"] or "StepsStone Intelligence Platform")

        pdf_info = generate_existing_data_consolidated_pdf(db, settings=self.settings)
        pdf_path: Path = pdf_info["pdf_path"]
        pdf_filename = str(pdf_info["filename"])
        pdf_size = int(pdf_info["size_bytes"])
        pdf_sha = str(pdf_info["sha256"])

        max_bytes = int(self.settings.smtp_max_attachment_bytes)
        if pdf_size > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"Generated test PDF ({pdf_size} bytes) exceeds SMTP_MAX_ATTACHMENT_BYTES ({max_bytes}).",
            )

        subject = "StepsStone Intelligence – Email Delivery Test"
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = formataddr((from_name, from_email))
        msg["To"] = to_addr
        msg["Message-ID"] = make_msgid(domain=from_email.split("@", 1)[1])
        msg["X-StepsStone-Delivery-Classification"] = "email_delivery_test"

        plain_body = "\n".join(
            [
                "Dear StepsStone Management Team,",
                "",
                "This is a system email delivery test.",
                f"- The attachment contains existing infrastructure intelligence data ({pdf_info['projects_count']} existing projects across {pdf_info['locations_count']} monitored locations).",
                "- No new GPT/Astra research was executed (0 API requests).",
                "- No new infrastructure findings were generated.",
                "",
                f"Timestamp: {now_str}",
                f"Sender: {from_email}",
                f"Recipient: {to_addr}",
                f"Attached PDF: {pdf_filename} ({round(pdf_size / 1024, 1)} KB)",
                f"PDF SHA-256: {pdf_sha}",
                "Official Website: https://stepsstone.in/",
            ]
        )
        html_body = f"""<!DOCTYPE html>
<html>
<body style="font-family: Arial, Helvetica, sans-serif; color: #1e293b; background: #f1f5f9; padding: 20px;">
  <div style="max-width: 680px; margin: 0 auto; background: #ffffff; border: 1px solid #cbd5e1; border-radius: 8px; overflow: hidden;">
    <div style="background: #0f294a; color: #ffffff; padding: 16px 22px;">
      <div style="font-size: 11px; letter-spacing: 0.08em; text-transform: uppercase; color: #93c5fd;">StepsStone Promoters Pvt. Ltd.</div>
      <h2 style="margin: 4px 0 0 0; font-size: 18px;">System Email Delivery Test</h2>
    </div>
    <div style="padding: 18px 22px; font-size: 13px; line-height: 1.6;">
      <p style="margin-top: 0;">Dear StepsStone Management Team,</p>
      <p><strong>Timestamp:</strong> {escape(now_str)}<br/>
         <strong>From:</strong> {escape(from_email)}<br/>
         <strong>To:</strong> {escape(to_addr)}</p>
      <div style="background: #f1f5f9; border: 1px solid #cbd5e1; border-radius: 6px; padding: 12px; margin: 12px 0;">
        <ul style="margin: 0; padding-left: 18px;">
          <li><strong>This is a system email delivery test.</strong></li>
          <li>The attachment contains <strong>existing infrastructure intelligence data</strong> ({pdf_info['projects_count']} existing projects across {pdf_info['locations_count']} monitored Chennai locations).</li>
          <li><strong>No new GPT/Astra research was executed</strong> (0 API requests).</li>
          <li><strong>No new infrastructure findings were generated.</strong></li>
        </ul>
      </div>
      <p style="font-size: 12px; color: #475569;">
        <strong>Attached PDF:</strong> {escape(pdf_filename)} ({round(pdf_size / 1024, 1)} KB)<br/>
        <strong>SHA-256:</strong> <code>{escape(pdf_sha)}</code>
      </p>
      <p style="margin-bottom: 0; font-size: 12px; color: #475569;">
        Official Website: <a href="https://stepsstone.in/" style="color: #1d4ed8; font-weight: bold;">https://stepsstone.in/</a>
      </p>
    </div>
  </div>
</body>
</html>"""
        msg.set_content(plain_body)
        msg.add_alternative(html_body, subtype="html")
        msg.add_attachment(
            pdf_path.read_bytes(),
            maintype="application",
            subtype="pdf",
            filename=pdf_filename,
        )

        record = AutomationEmailDelivery(
            execution_id=None,
            delivery_classification="email_delivery_test",
            recipient_email=to_addr,
            recipient_type="to",
            subject=subject,
            delivery_status=EmailDeliveryStatus.PENDING.value,
            attempt_count=1,
            idempotency_key=cleaned_idem or f"test-email-{uuid.uuid4().hex[:12]}",
            provider_message_id=str(msg.get("Message-ID") or ""),
            attachment_path=str(pdf_path),
            attached_files_json=[
                {
                    "kind": "consolidated_existing_data",
                    "filename": pdf_filename,
                    "size_bytes": pdf_size,
                    "sha256": pdf_sha,
                    "projects_count": pdf_info["projects_count"],
                    "locations_count": pdf_info["locations_count"],
                    "delivery_mode": "attachment",
                }
            ],
            attachment_total_bytes=pdf_size,
            links_fallback_used=False,
            report_links_json=[],
            last_attempt_at=datetime.now(timezone.utc),
        )
        db.add(record)
        db.flush()

        # Exactly ONE SMTP attempt — no automatic retry!
        try:
            resp = self.transport.send_message(
                msg,
                from_addr=from_email,
                to_addrs=[to_addr],
                settings=self.settings,
            )
            record.delivery_status = EmailDeliveryStatus.SENT.value
            record.sent_at = datetime.now(timezone.utc)
            record.provider_response_json = {
                **resp,
                "from_email": from_email,
                "delivery_classification": "email_delivery_test",
                "sha256": pdf_sha,
            }
            record.error_category = None
            record.error_message = None
            db.commit()
            db.refresh(record)
            return record, False, pdf_info
        except Exception as exc:
            err_cat, _, safe_err = _classify_smtp_error(exc, self.settings)
            record.delivery_status = EmailDeliveryStatus.FAILED.value
            record.error_category = err_cat
            record.error_message = safe_err
            record.provider_response_json = {
                "provider": "smtp",
                "host": readiness["smtp_host"],
                "port": readiness["smtp_port"],
                "security": readiness["security_mode"],
                "from_email": from_email,
                "delivery_classification": "email_delivery_test",
                "status_code": None,
                "error_category": err_cat,
            }
            db.commit()
            db.refresh(record)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Test email delivery failed ({err_cat}): {safe_err}",
            ) from exc
