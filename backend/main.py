"""OpenAuteur backend entry point: ``cd backend && uvicorn main:app --reload --port 8000``."""

from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from api import api_router
from api.paths import MEDIA_ROOT, MEDIA_URL_PREFIX, ensure_dirs

ensure_dirs()

app = FastAPI(title="OpenAuteur API", version="0.1.0")

_origins = os.environ.get("OPENAUTEUR_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in _origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(api_router)
app.mount(MEDIA_URL_PREFIX, StaticFiles(directory=MEDIA_ROOT), name="media")


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
