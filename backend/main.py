"""OpenAuteur backend entry point: ``cd backend && uvicorn main:app --reload --port 8000``."""

from __future__ import annotations

import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from api import api_router, comfyui_install
from api.paths import BACKEND_ROOT, MEDIA_ROOT, MEDIA_URL_PREFIX, ensure_dirs
from api.security import LocalOnlyMiddleware
from version import APP_VERSION

ensure_dirs()

@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Bring up the configured ComfyUI so the installed app needs no console (skipped in mock mode / when unset).
    threading.Thread(target=comfyui_install.ensure_running, name="comfyui-autostart", daemon=True).start()
    yield
    comfyui_install.stop_started()


app = FastAPI(title="OpenAuteur API", version=APP_VERSION, lifespan=lifespan)

_origins = os.environ.get("OPENAUTEUR_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in _origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# Added last = outermost: refuse non-localhost Host headers (DNS rebinding) and cross-site writes/WebSockets.
app.add_middleware(LocalOnlyMiddleware)
app.include_router(api_router)
app.mount(MEDIA_URL_PREFIX, StaticFiles(directory=MEDIA_ROOT), name="media")


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# The installed app has no Node: the backend serves the built editor (``npm run build``) on its own
# port. Mounted last so the API, WebSocket and media routes above always win.
FRONTEND_DIST = Path(os.environ.get("OPENAUTEUR_FRONTEND_DIST", BACKEND_ROOT.parent / "frontend" / "dist"))
if (FRONTEND_DIST / "index.html").is_file():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="editor")
