"""Health and system readiness endpoints."""

from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings

router = APIRouter(tags=["System"])


@router.get("/health", summary="System health check")
def health_check(settings: Settings = Depends(get_settings)) -> dict:
    """Return service status and non-sensitive configuration readiness."""
    return {
        "status": "ok",
        "service": settings.app_name,
        "environment": settings.app_env,
        "module": "module_1_infrastructure_intelligence",
        "ai_model": settings.openai_model,
        "openai_configured": settings.openai_configured,
    }
