"""Phase H security tests: scrypt hashing, sessions, RBAC, rate limiting & security headers."""

from fastapi.testclient import TestClient

from app.core.auth import (
    MAX_LOGIN_ATTEMPTS,
    SESSION_COOKIE_NAME,
    clear_login_rate_limit,
    hash_password,
    verify_password,
)
from app.core.config import Settings, get_settings
from app.main import create_app


def test_scrypt_password_hashing_and_verification():
    hashed = hash_password("StrongTestPass!2026")
    assert hashed.startswith("scrypt$")
    assert "StrongTestPass!2026" not in hashed
    assert verify_password("StrongTestPass!2026", hashed) is True
    assert verify_password("wrong-password", hashed) is False
    assert verify_password("StrongTestPass!2026", "invalid-hash") is False


def test_auth_login_logout_rbac_headers_and_rate_limiting():
    admin_hash = hash_password("AdminSecret!99")
    viewer_hash = hash_password("ViewerSecret!99")
    test_settings = Settings(
        app_env="production",
        auth_enabled=True,
        auth_session_secret="test-session-secret-min-32-chars-ok",
        auth_session_ttl_hours=2,
        auth_admin_username="admin",
        auth_admin_password_hash=admin_hash,
        auth_viewer_username="viewer",
        auth_viewer_password_hash=viewer_hash,
    )

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings
    client = TestClient(app, base_url="https://testserver")

    # 1. Security headers present (incl. HSTS in production)
    health = client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.headers["x-content-type-options"] == "nosniff"
    assert health.headers["x-frame-options"] == "DENY"
    assert health.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "strict-transport-security" in health.headers

    # 2. Protected Module 2 endpoints reject unauthenticated access
    assert client.get("/api/v1/search-intelligence/summary").status_code == 401
    assert client.get("/api/v1/search-intelligence/export/report.pdf").status_code == 401
    assert client.get("/api/v1/search-intelligence/export/report.xlsx").status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 401

    # 3. Invalid login rejected + rate limit enforced after MAX_LOGIN_ATTEMPTS
    rate_key = "testclient:admin"
    clear_login_rate_limit(rate_key)
    for _ in range(MAX_LOGIN_ATTEMPTS):
        bad = client.post("/api/v1/auth/login", json={"username": "admin", "password": "wrong"})
        assert bad.status_code == 401
    limited = client.post("/api/v1/auth/login", json={"username": "admin", "password": "wrong"})
    assert limited.status_code == 429
    clear_login_rate_limit(rate_key)

    # 4. Valid login sets HttpOnly cookie & grants access
    login_ok = client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "AdminSecret!99"}
    )
    assert login_ok.status_code == 200
    assert login_ok.json()["role"] == "admin"
    assert SESSION_COOKIE_NAME in login_ok.cookies

    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json() == {"username": "admin", "role": "admin"}

    # 5. Logout clears session
    out = client.post("/api/v1/auth/logout")
    assert out.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401
