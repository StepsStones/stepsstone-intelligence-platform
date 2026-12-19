"""Phase 1 verification tests: config, logging, and health endpoint."""

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app


def test_settings_loads_defaults_and_normalizes_db_url():
    settings = Settings(
        database_url="postgresql://user:pass@localhost:5432/testdb",
        openai_api_key="",
        cors_origins="http://localhost:5173, https://example.com",
    )
    assert settings.sqlalchemy_database_url == "postgresql+psycopg://user:pass@localhost:5432/testdb"
    assert settings.openai_configured is False
    assert settings.cors_origin_list == ["http://localhost:5173", "https://example.com"]


def test_health_endpoint_does_not_expose_secrets():
    app = create_app()
    client = TestClient(app)
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["module"] == "module_1_infrastructure_intelligence"
    assert "openai_api_key" not in payload
    assert "database_url" not in payload
    assert get_settings().app_name == payload["service"]
