"""Phase H user-facing authentication, scrypt password hashing, sessions & rate limiting.

Separate from n8n webhook authentication (X-N8N-Webhook-Secret).
Browser clients never see or send internal webhook secrets.
"""

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from typing import Optional

from fastapi import Depends, HTTPException, Request, status

from app.core.config import Settings, get_settings

SESSION_COOKIE_NAME = "ss_session"
MAX_LOGIN_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 60.0

_RATE_LOCK = threading.Lock()
_LOGIN_ATTEMPTS: dict[str, list[float]] = {}


def hash_password(password: str, *, salt: Optional[bytes] = None) -> str:
    """Hash a password using memory-hard OWASP-recommended stdlib scrypt."""
    raw_salt = salt or secrets.token_bytes(16)
    derived = hashlib.scrypt(password.encode("utf-8"), salt=raw_salt, n=16384, r=8, p=1, dklen=32)
    return f"scrypt${base64.b64encode(raw_salt).decode()}${base64.b64encode(derived).decode()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored scrypt hash using constant-time comparison."""
    if not password or not stored_hash or not stored_hash.startswith("scrypt$"):
        return False
    parts = stored_hash.split("$")
    if len(parts) != 3:
        return False
    try:
        salt = base64.b64decode(parts[1])
        expected = base64.b64decode(parts[2])
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=len(expected))
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def check_login_rate_limit(client_key: str) -> None:
    """Enforce sliding-window login rate limiting (5 attempts / 60s)."""
    now = time.monotonic()
    with _RATE_LOCK:
        hits = [ts for ts in _LOGIN_ATTEMPTS.get(client_key, []) if now - ts < LOGIN_WINDOW_SECONDS]
        if len(hits) >= MAX_LOGIN_ATTEMPTS:
            _LOGIN_ATTEMPTS[client_key] = hits
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many login attempts. Please wait 60 seconds and try again.",
            )
        hits.append(now)
        _LOGIN_ATTEMPTS[client_key] = hits


def clear_login_rate_limit(client_key: str) -> None:
    with _RATE_LOCK:
        _LOGIN_ATTEMPTS.pop(client_key, None)


def _signing_key(settings: Settings) -> bytes:
    secret = (settings.auth_session_secret or "").strip()
    if not secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AUTH_SESSION_SECRET is not configured on the server.",
        )
    return secret.encode("utf-8")


def create_session_token(username: str, role: str, settings: Settings) -> tuple[str, int]:
    """Create an HMAC-SHA256 signed session token and expiration unix timestamp."""
    exp = int(time.time()) + int(settings.auth_session_ttl_hours * 3600)
    payload = json.dumps({"sub": username, "role": role, "exp": exp}, separators=(",", ":")).encode("utf-8")
    b64_payload = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    sig = hmac.new(_signing_key(settings), b64_payload.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64_payload}.{sig}", exp


def decode_session_token(token: Optional[str], settings: Settings) -> Optional[dict]:
    """Validate HMAC signature and expiration timestamp of a session cookie token."""
    if not token or "." not in token:
        return None
    secret = (settings.auth_session_secret or "").strip()
    if not secret:
        return None
    b64_payload, sig = token.split(".", 1)
    expected_sig = hmac.new(secret.encode("utf-8"), b64_payload.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        return None
    try:
        padded = b64_payload + "=" * (-len(b64_payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        if int(data.get("exp", 0)) <= int(time.time()):
            return None
        if data.get("role") not in ("admin", "viewer"):
            return None
        return data
    except Exception:
        return None


def get_optional_user(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> Optional[dict]:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    return decode_session_token(token, settings)


def require_authenticated_user(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> dict:
    """Enforce session authentication when AUTH_ENABLED=True."""
    if not settings.auth_enabled:
        return {"sub": "local-dev", "role": "admin", "exp": 0}
    user = decode_session_token(request.cookies.get(SESSION_COOKIE_NAME), settings)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please sign in.",
        )
    return user


def require_admin_user(
    user: dict = Depends(require_authenticated_user),
) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator role required.",
        )
    return user
