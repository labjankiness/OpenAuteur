"""Voice input for the Showrunner chat: speech in, text out, transcribed locally by Whisper.

The browser records with ``MediaRecorder`` (webm/opus on Chromium and Firefox, mp4 on Safari).
Whisper's loader wants plain PCM, so the clip is converted to 16 kHz mono WAV with the resolved
FFmpeg first (argument list, no shell), then handed to the audio worker's ``transcribe``.
"""

from __future__ import annotations

import asyncio
import logging
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile

from core.settings import load_settings
from workers import audio_client

from .hardware import detect_compute, effective_gpu_config, resolve_ffmpeg
from .jobs import jobs

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/voice", tags=["voice"])

MAX_VOICE_BYTES = 25 * 1024 * 1024  # about 25 minutes of opus; far more than a spoken prompt
SUFFIXES = {"audio/webm": ".webm", "audio/ogg": ".ogg", "audio/mp4": ".m4a", "audio/mpeg": ".mp3", "audio/wav": ".wav"}


def to_wav(ffmpeg: str, src: Path, dst: Path) -> None:
    """Convert any recording FFmpeg can read into 16 kHz mono PCM WAV."""
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), "-ac", "1", "-ar", "16000", str(dst)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0 or not dst.is_file():
        raise HTTPException(status_code=422, detail=f"Could not read the recording: {proc.stderr.strip()[-300:]}")


def voice_device() -> str:
    """The audio lane's device, or the CPU while a single-GPU render holds the card."""
    gpu = effective_gpu_config(load_settings(), detect_compute())
    busy = any(j.kind in {"render", "regenerate"} and j.status in {"pending", "running"} for j in jobs.jobs.values())
    if gpu["mode"] == "single" and busy:
        return "cpu"
    return str(gpu["secondary_audio_llm_device"])


def words_to_text(words: list[dict[str, Any]]) -> str:
    return " ".join(str(w.get("word", "")).strip() for w in words if str(w.get("word", "")).strip())


@router.post("/transcribe")
async def transcribe(file: UploadFile = File(...)) -> dict[str, Any]:
    ffmpeg = resolve_ffmpeg(load_settings()).path
    if not ffmpeg:
        raise HTTPException(status_code=503, detail="FFmpeg was not found, so the recording can't be converted.")
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    suffix = SUFFIXES.get(content_type) or Path(file.filename or "").suffix or ".webm"
    with tempfile.TemporaryDirectory(prefix="oa_voice_") as tmp:
        src = Path(tmp) / f"speech{suffix}"
        dst = Path(tmp) / "speech.wav"
        written = 0
        with src.open("wb") as fh:
            while chunk := await file.read(1024 * 1024):
                written += len(chunk)
                if written > MAX_VOICE_BYTES:
                    raise HTTPException(status_code=413, detail="Recording too long")
                fh.write(chunk)
        if written == 0:
            raise HTTPException(status_code=422, detail="The recording was empty.")
        await asyncio.to_thread(to_wav, ffmpeg, src, dst)
        device = voice_device()
        try:
            words = await audio_client.transcribe_words(dst, device)
        except Exception as exc:  # worker missing, model download failed, ...
            log.warning("Voice transcription failed: %s", exc)
            raise HTTPException(status_code=503, detail=f"Speech recognition is unavailable: {exc}") from exc
    return {"text": words_to_text(words), "device": device}
