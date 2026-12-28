"""Phase H user-facing authentication endpoints (login, logout, session status)."""

import hmac
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from app.core.auth import (
    SESSION_COOKIE_NAME,
    check_login_rate_limit,
    clear_login_rate_limit,
    create_session_token,
    get_optional_user,
    verify_password,
)
from app.core.config import Settings, get_settings

router = APIRouter(prefix="/auth", tags=["Authentication"])


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=120)
    password: str = Field(..., min_length=1, max_length=256)


@router.get("/status", summary="Get non-secret authentication and session status")
def auth_status(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> dict:
    user = get_optional_user(request, settings)
    return {
        "auth_enabled": settings.auth_enabled,
        "authenticated": bool(user) if settings.auth_enabled else True,
        "user": (
            {"username": user["sub"], "role": user["role"]}
            if user
            else (None if settings.auth_enabled else {"username": "local-dev", "role": "admin"})
        ),
    }


@router.get("/me", summary="Return current authenticated user")
def auth_me(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> dict:
    if not settings.auth_enabled:
        return {"username": "local-dev", "role": "admin"}
    user = get_optional_user(request, settings)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated.",
        )
    return {"username": user["sub"], "role": user["role"]}


@router.post("/login", summary="Sign in with administrator or viewer credentials")
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> dict:
    client_ip = request.client.host if request.client else "unknown"
    rate_key = f"{client_ip}:{payload.username.strip().lower()}"
    check_login_rate_limit(rate_key)

    role: str | None = None
    admin_u = (settings.auth_admin_username or "").strip()
    admin_h = (settings.auth_admin_password_hash or "").strip()
    viewer_u = (settings.auth_viewer_username or "").strip()
    viewer_h = (settings.auth_viewer_password_hash or "").strip()

    if admin_u and admin_h and hmac.compare_digest(payload.username.strip(), admin_u):
        if verify_password(payload.password, admin_h):
            role = "admin"
    elif viewer_u and viewer_h and hmac.compare_digest(payload.username.strip(), viewer_u):
        if verify_password(payload.password, viewer_h):
            role = "viewer"

    if not role:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
        )

    clear_login_rate_limit(rate_key)
    token, exp = create_session_token(payload.username.strip(), role, settings)
    is_prod = settings.app_env.lower() == "production"
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=settings.auth_session_ttl_hours * 3600,
        httponly=True,
        secure=is_prod,
        samesite="lax",
        path="/",
    )
    return {
        "username": payload.username.strip(),
        "role": role,
        "expires_at": datetime.fromtimestamp(exp, tz=timezone.utc).isoformat(),
    }


@router.post("/logout", summary="Clear authenticated session cookie")
def logout(response: Response) -> dict:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"status": "logged_out"}
