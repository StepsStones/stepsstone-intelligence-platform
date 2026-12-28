"""FastAPI application entrypoint for StepsStone Intelligence Platform."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.services.automation.orchestration_service import recover_stale_executions
from app.services.research.bulk_queue_service import BulkResearchQueueService

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize logging, recover interrupted bulk jobs, and log startup readiness."""
    settings = get_settings()
    setup_logging(settings.log_level)
    logger.info(
        "Starting %s (env=%s, model=%s)",
        settings.app_name,
        settings.app_env,
        settings.openai_model,
    )
    try:
        BulkResearchQueueService(settings=settings).recover_interrupted_jobs(
            auto_resume=not settings.single_request_research_enabled
        )
    except Exception as exc:
        logger.warning("Startup bulk job recovery skipped/deferred: %s", exc)
    try:
        recover_stale_executions(settings=settings)
    except Exception as exc:
        logger.warning("Startup automation execution recovery skipped/deferred: %s", exc)
    yield
    logger.info("Shutting down %s", settings.app_name)


def create_app() -> FastAPI:
    """Application factory for FastAPI."""
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        description=(
            "AI-powered Infrastructure & Real-Estate Intelligence Platform for "
            "StepsStone Promoters Pvt. Ltd. (Chennai & growth corridors)."
        ),
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            "Authorization",
            "X-N8N-Webhook-Secret",
            "X-N8N-Signature",
            "X-N8N-Timestamp",
            "X-Automation-Admin-Key",
        ],
    )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        active_settings = app.dependency_overrides.get(get_settings, get_settings)()
        if active_settings.app_env.lower() == "production":
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    app.include_router(api_router, prefix=settings.api_v1_prefix)
    return app


app = create_app()
