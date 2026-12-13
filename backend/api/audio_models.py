"""``/api/setup/audio-models``: download the Kokoro voice and Whisper weights now instead of at the first render.

Click-only (``{"confirm": true}``). Needs the audio packages (``/api/setup/packages``) first. It asks the audio worker
to ``preload`` the speech and captions models on the CPU, which downloads them into the Hugging Face cache; the
first real render then finds them warm. One run at a time; ``GET`` returns the state for polling.
"""

from __future__ import annotations

import asyncio
import importlib.util
import time
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from workers import audio_client

router = APIRouter(prefix="/api/setup/audio-models", tags=["setup"])

ITEMS: list[dict[str, Any]] = [{"kind": "speech", "voice": "af_heart"}, {"kind": "transcribe", "model": None}]
_state: dict[str, Any] = {"state": "idle", "loaded": [], "errors": {}, "started_at": None, "finished_at": None}
_task: Optional["asyncio.Task[None]"] = None


class AudioModelsRequest(BaseModel):
    confirm: bool = False


def packages_present() -> bool:
    return all(importlib.util.find_spec(n) is not None for n in ("kokoro", "faster_whisper"))


async def _run() -> None:
    try:
        result = await audio_client.preload(ITEMS, "cpu")
        errors = dict(result.get("errors") or {})
        _state.update(state="failed" if errors else "done", loaded=list(result.get("loaded") or []), errors=errors)
    except Exception as exc:  # noqa: BLE001 - report it to the Setup check
        _state.update(state="failed", errors={"audio": f"{type(exc).__name__}: {exc}"[:300]})
    finally:
        _state["finished_at"] = time.time()


@router.get("")
def audio_models_status() -> dict[str, Any]:
    return {**_state, "packages_present": packages_present()}


@router.post("")
async def audio_models_start(body: AudioModelsRequest) -> dict[str, Any]:
    global _task
    if not body.confirm:
        raise HTTPException(400, "Downloading the voice and caption models needs your confirmation (confirm: true).")
    if not packages_present():
        raise HTTPException(409, "Install the voice/AI audio packages first.")
    if _state["state"] == "running":
        raise HTTPException(409, "The voice and caption models are already downloading.")
    _state.update(state="running", loaded=[], errors={}, started_at=time.time(), finished_at=None)
    _task = asyncio.create_task(_run())
    return {**_state, "packages_present": True}
