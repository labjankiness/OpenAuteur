"""Shared worker types."""

from __future__ import annotations

import json
import logging
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)


class WorkerUnavailable(RuntimeError):
    """A model, binary or service needed for this task is not installed / reachable.

    The message should tell the user how to fix it (e.g. ``pip install kokoro``).
    """


@dataclass(frozen=True)
class GeneratedMedia:
    path: Path
    duration_sec: Optional[float] = None
    # Which variant actually ran (e.g. video preset "fast"/"quality"/"custom"/"cloud"), for render timings
    variant: Optional[str] = None
    # The sampler seed the clip was generated with (None when the engine does not expose one, e.g. cloud)
    seed: Optional[int] = None


def media_duration(path: Path, ffprobe_path: Optional[str] = None) -> Optional[float]:
    """Best-effort duration in seconds (wave module for .wav, else ffprobe)."""
    if path.suffix.lower() == ".wav":
        try:
            with wave.open(str(path), "rb") as w:
                return w.getnframes() / float(w.getframerate())
        except (wave.Error, OSError, EOFError):
            pass
    if not ffprobe_path:
        return None
    try:
        proc = subprocess.run(
            [ffprobe_path, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        return float(json.loads(proc.stdout)["format"]["duration"])
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None


def has_audio_stream(path: Path, ffprobe_path: Optional[str]) -> bool:
    if path.suffix.lower() in {".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aac"}:
        return True
    if not ffprobe_path:
        return False
    try:
        proc = subprocess.run(
            [ffprobe_path, "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "json", str(path)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        return bool(json.loads(proc.stdout).get("streams"))
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


def probe_video_size(path: Path, ffprobe_path: Optional[str]) -> Optional[tuple[int, int]]:
    """``(width, height)`` of the first video stream (or image), None when ffprobe is missing or fails."""
    if not ffprobe_path:
        return None
    try:
        proc = subprocess.run(
            [ffprobe_path, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
             "-of", "json", str(path)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        stream = json.loads(proc.stdout)["streams"][0]
        width, height = int(stream["width"]), int(stream["height"])
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError, TypeError):
        return None
    return (width, height) if width > 0 and height > 0 else None
