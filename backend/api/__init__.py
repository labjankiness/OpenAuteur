"""Lane A FastAPI routes (hardware/settings, Showrunner plan, approval gate, jobs, media, WebSocket)."""

from fastapi import APIRouter

from . import (
    ai_providers, audio_models, comfyui_install, hardware, mcp_info, models_api, ffmpeg_install, ollama_install, packages_install, projects, routes, showrunner, starter_pack, update_install, updates, voice,
)

api_router = APIRouter()
api_router.include_router(hardware.router)
api_router.include_router(showrunner.router)
api_router.include_router(showrunner.polish_router)
api_router.include_router(showrunner.chat_router)
api_router.include_router(ai_providers.router)
api_router.include_router(routes.router)
api_router.include_router(projects.router)
api_router.include_router(voice.router)
api_router.include_router(mcp_info.router)
api_router.include_router(models_api.router)
api_router.include_router(updates.router)
api_router.include_router(update_install.router)
api_router.include_router(starter_pack.router)
api_router.include_router(comfyui_install.router)
api_router.include_router(audio_models.router)
api_router.include_router(packages_install.router)
api_router.include_router(ffmpeg_install.router)
api_router.include_router(ollama_install.router)

__all__ = ["api_router"]
