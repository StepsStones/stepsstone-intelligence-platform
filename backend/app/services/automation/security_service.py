"""Security verification for n8n scheduler webhooks, secret rotation, HMAC signatures & RBAC."""

import hashlib
import hmac
import logging
import time
from typing import Optional

from fastapi import Depends, Header, HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

n8n_secret_header = APIKeyHeader(
    name="X-N8N-Webhook-Secret",
    auto_error=False,
    description="Shared secret configured in N8N_WEBHOOK_SECRET (or rotation fallback).",
)

automation_admin_header = APIKeyHeader(
    name="X-Automation-Admin-Key",
    auto_error=False,
    description="Administrator key configured in AUTOMATION_ADMIN_API_KEY.",
)


def _match_any_secret(provided: Optional[str], candidates: list[str]) -> bool:
    if not provided:
        return False
    return any(hmac.compare_digest(provided, secret) for secret in candidates if secret)


def verify_hmac_signature(
    *,
    raw_body: bytes,
    signing_secret: str,
    provided_signature: Optional[str],
    provided_timestamp: Optional[str],
    tolerance_seconds: int = 300,
) -> None:
    """Validate optional HMAC-SHA256 signature and timestamp replay window."""
    if not provided_signature:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-N8N-Signature header.",
        )

    signed_payload = raw_body
    if provided_timestamp is not None:
        try:
            ts_int = int(provided_timestamp.strip())
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid X-N8N-Timestamp header.",
            ) from exc
        if abs(int(time.time()) - ts_int) > tolerance_seconds:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Expired X-N8N-Timestamp outside replay window.",
            )
        signed_payload = f"{ts_int}.".encode("utf-8") + raw_body

    expected_hex = hmac.new(
        signing_secret.encode("utf-8"),
        signed_payload,
        hashlib.sha256,
    ).hexdigest()
    expected_prefixed = f"sha256={expected_hex}"
    cleaned_sig = provided_signature.strip()
    if not (
        hmac.compare_digest(cleaned_sig, expected_prefixed)
        or hmac.compare_digest(cleaned_sig, expected_hex)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid X-N8N-Signature HMAC digest.",
        )


async def require_n8n_scheduler_auth(
    request: Request,
    provided_secret: Optional[str] = Security(n8n_secret_header),
    x_n8n_signature: Optional[str] = Header(default=None, alias="X-N8N-Signature"),
    x_n8n_timestamp: Optional[str] = Header(default=None, alias="X-N8N-Timestamp"),
    settings: Settings = Depends(get_settings),
) -> str:
    """Verify n8n scheduler webhook secret (with zero-downtime rotation) and optional HMAC."""
    primary = (settings.n8n_webhook_secret or "").strip()
    previous = (settings.n8n_webhook_secret_previous or "").strip()
    candidates = [s for s in (primary, previous) if s]

    if not candidates:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="N8N_WEBHOOK_SECRET is not configured on backend.",
        )

    if not _match_any_secret(provided_secret, candidates):
        logger.warning("Rejected automation webhook request due to invalid/missing secret.")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-N8N-Webhook-Secret.",
        )

    hmac_secret = (settings.n8n_hmac_signing_secret or "").strip()
    if hmac_secret:
        raw_body = await request.body()
        verify_hmac_signature(
            raw_body=raw_body,
            signing_secret=hmac_secret,
            provided_signature=x_n8n_signature,
            provided_timestamp=x_n8n_timestamp,
            tolerance_seconds=settings.n8n_hmac_replay_tolerance_seconds,
        )

    used_rotated = bool(previous and provided_secret and hmac.compare_digest(provided_secret, previous))
    return "n8n_rotated_secret" if used_rotated else "n8n_primary_secret"


def require_automation_admin(
    provided_key: Optional[str] = Security(automation_admin_header),
    x_automation_role: Optional[str] = Header(default="admin", alias="X-Automation-Role"),
    settings: Settings = Depends(get_settings),
) -> str:
    """Enforce admin RBAC for Pause, Resume, Config & Manual Start automation endpoints."""
    expected_key = (settings.automation_admin_api_key or "").strip()
    if not expected_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AUTOMATION_ADMIN_API_KEY is not configured on backend.",
        )
    if not provided_key or not hmac.compare_digest(provided_key, expected_key):
        logger.warning("Rejected automation admin operation due to invalid/missing admin key.")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Automation-Admin-Key.",
        )

    normalized_role = (x_automation_role or "").strip().lower()
    if normalized_role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator role ('admin') is required for automation control mutations.",
        )
    return normalized_role


def require_automation_reader_or_n8n(
    admin_key: Optional[str] = Security(automation_admin_header),
    n8n_secret: Optional[str] = Security(n8n_secret_header),
    x_automation_role: Optional[str] = Header(default="admin", alias="X-Automation-Role"),
    settings: Settings = Depends(get_settings),
) -> str:
    """Authenticate report/PDF retrieval via Automation Admin/Viewer key or n8n webhook secret."""
    expected_admin = (settings.automation_admin_api_key or "").strip()
    n8n_candidates = [
        s
        for s in (
            (settings.n8n_webhook_secret or "").strip(),
            (settings.n8n_webhook_secret_previous or "").strip(),
        )
        if s
    ]
    if not expected_admin and not n8n_candidates:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Automation authentication keys are not configured on backend.",
        )

    if admin_key and expected_admin and hmac.compare_digest(admin_key, expected_admin):
        role = (x_automation_role or "").strip().lower()
        if role not in ("admin", "viewer", "reviewer"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Valid automation role ('admin', 'viewer', or 'reviewer') required.",
            )
        return f"automation_{role}"

    if _match_any_secret(n8n_secret, n8n_candidates):
        return "n8n_webhook"

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required (valid X-Automation-Admin-Key or X-N8N-Webhook-Secret).",
    )
