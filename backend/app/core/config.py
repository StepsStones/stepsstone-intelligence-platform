"""Application settings loaded from environment variables."""

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import AliasChoices, Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve repository root so .env works regardless of working directory
ROOT_DIR = Path(__file__).resolve().parents[3]
ENV_FILE = ROOT_DIR / ".env"


class Settings(BaseSettings):
    """Typed configuration for StepsStone Intelligence Platform."""

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE) if ENV_FILE.exists() else None,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = Field(default="StepsStone Intelligence Platform")
    app_env: str = Field(default="development")
    debug: bool = Field(default=False)
    log_level: str = Field(default="INFO")
    api_v1_prefix: str = Field(default="/api/v1")
    cors_origins: str = Field(default="http://localhost:5173,http://127.0.0.1:5173")

    # PostgreSQL
    database_url: str = Field(
        default="postgresql://postgres:postgres@localhost:5432/stepsstone_intelligence"
    )

    # OpenAI Responses API
    openai_api_key: str = Field(default="")
    openai_model: str = Field(default="gpt-6.2-astra")
    openai_timeout_seconds: int = Field(default=120, ge=10, le=600)
    openai_max_retries: int = Field(default=3, ge=0, le=10)
    openai_input_cost_per_1m_usd: float = Field(default=0.0, ge=0.0)
    openai_output_cost_per_1m_usd: float = Field(default=0.0, ge=0.0)
    openai_reasoning_cost_per_1m_usd: float | None = Field(default=None, ge=0.0)
    openai_web_search_cost_per_call_usd: float = Field(default=0.0, ge=0.0)

    # Research Scheduling & Module 1
    research_interval_days: int = Field(default=15, ge=1, le=90)
    research_max_results_per_run: int = Field(default=25, ge=1, le=100)
    n8n_webhook_secret: str = Field(default="")
    n8n_webhook_secret_previous: str = Field(default="")
    n8n_hmac_signing_secret: str = Field(default="")
    n8n_hmac_replay_tolerance_seconds: int = Field(default=300, ge=30, le=3600)

    # Phase 6 Automation Scheduler, Cost Control & Admin RBAC
    automation_admin_api_key: str = Field(default="")
    automation_enabled: bool = Field(default=False)
    automation_schedule_interval_days: int = Field(default=15, ge=1, le=90)
    automation_schedule_hour_utc: int = Field(default=2, ge=0, le=23)
    automation_schedule_minute_utc: int = Field(default=0, ge=0, le=59)
    automation_cron_expression: str | None = Field(default=None)
    automation_monthly_budget_usd: float | None = Field(default=None, ge=0.0)
    automation_monthly_budget_inr: float | None = Field(default=None, ge=0.0)
    automation_execution_budget_usd: float | None = Field(default=None, ge=0.0)
    automation_usd_to_inr_rate: float | None = Field(default=None, gt=0.0)
    automation_execution_timeout_seconds: int = Field(default=1800, ge=60, le=14400)
    automation_stale_heartbeat_seconds: int = Field(default=180, ge=30, le=3600)
    automation_retry_max_attempts: int = Field(default=3, ge=0, le=10)
    automation_retry_backoff_seconds: int = Field(default=60, ge=5, le=3600)
    automation_to_emails: str = Field(
        default="",
        validation_alias=AliasChoices(
            "AUTOMATION_TO_EMAILS",
            "automation_to_emails",
            "AUTOMATION_RECIPIENT_EMAILS",
            "automation_recipient_emails",
        ),
    )
    automation_cc_emails: str = Field(default="")
    reports_storage_dir: str = Field(default="generated_reports")

    # Phase 6.4 Automatic Management Email Delivery (SMTP)
    smtp_enabled: bool = Field(default=False)
    smtp_host: str = Field(default="")
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str = Field(default="")
    smtp_password: str = Field(default="")
    smtp_use_tls: bool = Field(default=True)
    smtp_use_ssl: bool = Field(default=False)
    smtp_timeout_seconds: int = Field(default=30, ge=5, le=180)
    smtp_from_email: str = Field(default="")
    smtp_from_name: str = Field(default="StepsStone Intelligence Platform")
    smtp_max_attachment_bytes: int = Field(default=15 * 1024 * 1024, ge=65536, le=50 * 1024 * 1024)
    smtp_max_individual_attachments: int = Field(default=5, ge=0, le=50)
    smtp_retry_max_attempts: int = Field(default=2, ge=0, le=5)
    smtp_retry_backoff_seconds: float = Field(default=2.0, ge=0.0, le=60.0)
    public_api_base_url: str = Field(default="http://localhost:8000/api/v1")

    # Dynamic Deep Research & Durable Bulk Queue Limits
    deep_research_max_output_tokens: int = Field(default=4500, ge=500, le=8000)
    deep_research_max_tool_calls: int = Field(default=2, ge=1, le=6)
    deep_research_total_token_budget: int = Field(default=10000, ge=1000, le=100000)
    deep_research_max_concurrent: int = Field(default=2, ge=1, le=5)
    bulk_research_default_max_projects: int = Field(default=20, ge=1, le=100)
    bulk_research_item_max_attempts: int = Field(default=3, ge=1, le=6)
    bulk_research_stale_seconds: int = Field(default=180, ge=30, le=3600)
    bulk_research_default_token_budget: int | None = Field(default=250000, ge=1000)

    # Phase 6.7 / 6.7.1 Single-Request Research & Strict ₹50 Budget Controls
    single_request_research_enabled: bool = Field(default=True)
    single_request_execution_budget_inr: float = Field(default=50.0, gt=0.0, le=500.0)
    single_request_auto_monthly_budget_inr: float = Field(default=100.0, gt=0.0, le=5000.0)
    single_request_safety_reserve_pct: float = Field(default=0.10, ge=0.0, le=0.50)
    single_request_estimated_prompt_tokens: int = Field(default=4500, ge=500, le=50000)
    single_request_max_output_tokens: int = Field(default=4500, ge=500, le=32000)
    single_request_min_output_tokens: int = Field(default=1500, ge=500, le=10000)
    single_request_max_tool_calls: int = Field(default=4, ge=1, le=20)
    single_request_search_context_size: str = Field(default="low")
    single_request_search_tokens_per_call: int = Field(default=4000, ge=500, le=50000)
    single_request_reasoning_effort: str = Field(default="low")
    single_request_additional_charge_inr: float = Field(default=0.0, ge=0.0)
    single_request_initial_since_date: str | None = Field(default=None)

    # Module 2: Google Ads API (Keyword Planner)
    google_ads_developer_token: str = Field(default="")
    google_ads_client_id: str = Field(default="")
    google_ads_client_secret: str = Field(default="")
    google_ads_refresh_token: str = Field(default="")
    google_ads_customer_id: str = Field(default="")
    google_ads_login_customer_id: str = Field(default="")
    google_ads_api_version: str = Field(default="v26")
    google_ads_timeout_seconds: int = Field(default=30, ge=5, le=180)
    google_ads_max_retries: int = Field(default=2, ge=0, le=5)

    # Module 2: Google Trends (Replaceable Adapter)
    google_trends_provider: str = Field(default="disabled")
    google_trends_api_key: str = Field(default="")
    google_trends_geo: str = Field(default="IN-TN")
    google_trends_timeout_seconds: int = Field(default=20, ge=5, le=120)
    google_trends_max_retries: int = Field(default=2, ge=0, le=5)

    # Phase H: User-Facing Session Authentication & RBAC (separate from n8n webhook secret)
    auth_enabled: bool = Field(default=False)
    auth_session_secret: str = Field(default="")
    auth_session_ttl_hours: int = Field(default=12, ge=1, le=168)
    auth_admin_username: str = Field(default="")
    auth_admin_password_hash: str = Field(default="")
    auth_viewer_username: str = Field(default="")
    auth_viewer_password_hash: str = Field(default="")

    @computed_field
    @property
    def cors_origin_list(self) -> List[str]:
        """Parse comma-separated CORS origins into a clean list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @computed_field
    @property
    def sqlalchemy_database_url(self) -> str:
        """Normalize postgres URLs to use psycopg v3 driver when un-suffixed."""
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://") :]
        return url

    @computed_field
    @property
    def openai_configured(self) -> bool:
        """Return True when an OpenAI API key is configured (without exposing it)."""
        return bool(self.openai_api_key and self.openai_api_key.strip())

    @computed_field
    @property
    def google_ads_configured(self) -> bool:
        """Return True when required Google Ads OAuth and customer credentials exist.

        Developer token and MCC login-customer-id are optional for direct account access.
        """
        required = (
            self.google_ads_client_id,
            self.google_ads_client_secret,
            self.google_ads_refresh_token,
            self.google_ads_customer_id,
        )
        return all(bool(val and val.strip()) for val in required)

    @computed_field
    @property
    def google_ads_has_developer_token(self) -> bool:
        """Return True when an optional developer token is configured."""
        return bool(self.google_ads_developer_token and self.google_ads_developer_token.strip())

    @computed_field
    @property
    def google_ads_has_login_customer_id(self) -> bool:
        """Return True when an optional MCC login customer ID is configured."""
        return bool(self.normalized_google_ads_login_customer_id)

    @computed_field
    @property
    def normalized_google_ads_customer_id(self) -> str:
        """Strip hyphens from Google Ads customer ID for REST endpoint paths."""
        return self.google_ads_customer_id.replace("-", "").strip()

    @computed_field
    @property
    def normalized_google_ads_login_customer_id(self) -> str:
        """Strip hyphens from optional MCC login customer ID."""
        return self.google_ads_login_customer_id.replace("-", "").strip()

    @computed_field
    @property
    def automation_to_list(self) -> List[str]:
        """Parse comma-separated canonical AUTOMATION_TO_EMAILS without fabricating defaults."""
        return [item.strip() for item in self.automation_to_emails.split(",") if item.strip()]

    @property
    def automation_recipient_list(self) -> List[str]:
        """Backward-compatible alias for canonical automation_to_list."""
        return self.automation_to_list

    @computed_field
    @property
    def automation_cc_list(self) -> List[str]:
        """Parse comma-separated optional CC emails without fabricating defaults."""
        return [item.strip() for item in self.automation_cc_emails.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()


def estimate_openai_cost_usd(
    input_tokens: int | None,
    output_tokens: int | None,
    settings: Settings | None = None,
) -> Decimal | None:
    """Calculate estimated USD cost when token counts and configured rates exist."""
    cfg = settings or get_settings()
    if input_tokens is None and output_tokens is None:
        return None
    if cfg.openai_input_cost_per_1m_usd <= 0 and cfg.openai_output_cost_per_1m_usd <= 0:
        return None
    in_tok = Decimal(input_tokens or 0)
    out_tok = Decimal(output_tokens or 0)
    in_cost = (in_tok / Decimal("1000000")) * Decimal(str(cfg.openai_input_cost_per_1m_usd))
    out_cost = (out_tok / Decimal("1000000")) * Decimal(str(cfg.openai_output_cost_per_1m_usd))
    return (in_cost + out_cost).quantize(Decimal("0.000001"))
