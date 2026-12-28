"""Central API v1 router aggregating Module 1 and Module 2 routes."""

from fastapi import APIRouter

from app.api.routes.auth import router as auth_router
from app.api.routes.automation import router as automation_router
from app.api.routes.health import router as health_router
from app.api.routes.locations import router as locations_router
from app.api.routes.projects import router as projects_router
from app.api.routes.research import router as research_router
from app.api.routes.search_intelligence import router as search_intelligence_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(auth_router)
api_router.include_router(locations_router)
api_router.include_router(projects_router)
api_router.include_router(research_router)
api_router.include_router(search_intelligence_router)
api_router.include_router(automation_router)
