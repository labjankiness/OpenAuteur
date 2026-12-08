"""Lane A FastAPI routes (hardware/settings, Showrunner plan, approval gate, jobs, media, WebSocket)."""

from fastapi import APIRouter

from . import ai_providers, hardware, models_api, projects, routes, showrunner

api_router = APIRouter()
api_router.include_router(hardware.router)
api_router.include_router(showrunner.router)
api_router.include_router(showrunner.polish_router)
api_router.include_router(ai_providers.router)
api_router.include_router(routes.router)
api_router.include_router(projects.router)
api_router.include_router(models_api.router)

__all__ = ["api_router"]
