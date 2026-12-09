"""Headless Blender worker: camera-tracked depth/normal passes and rigid-body simulation renders.

Runs ``blender -b --factory-startup -P blender_scripts/render_passes.py -- ...`` with an argument
list (no shell). The binary is resolved from settings -> PATH -> standard install locations.
The resulting frame directory is used as conditioning by the visual worker.
"""

from __future__ import annotations

import hashlib
import logging
import subprocess
import threading
from pathlib import Path
from typing import Literal, Optional

from core.binaries import resolve_blender

from .base import WorkerUnavailable

log = logging.getLogger(__name__)

SCRIPT_PATH = Path(__file__).resolve().parent / "blender_scripts" / "render_passes.py"
PASS_FPS = 16
MAX_PASS_SIZE = 512
DEFAULT_TIMEOUT_SEC = 1800

PassKind = Literal["3d", "sim"]


def blender_path_or_raise(configured: Optional[str]) -> str:
    resolved = resolve_blender(configured)
    if not resolved.path:
        raise WorkerUnavailable(
            "3D/Sim passes need Blender. Install it (blender.org) or set `blender_path` in Settings."
        )
    return resolved.path


def pass_resolution(aspect_ratio: str) -> tuple[int, int]:
    w, h = {"16:9": (16, 9), "9:16": (9, 16), "1:1": (1, 1)}.get(aspect_ratio, (16, 9))
    scale = MAX_PASS_SIZE / max(w, h)
    # Even dimensions keep video encoders happy.
    return int(w * scale) // 2 * 2, int(h * scale) // 2 * 2


def camera_move(prompt: str) -> str:
    """plan_builder appends ``Camera: <move>`` to AI video prompts."""
    marker = "camera:"
    lower = prompt.lower()
    return prompt[lower.rindex(marker) + len(marker) :].strip() if marker in lower else "static"


def build_command(
    blender: str,
    out_dir: Path,
    kind: PassKind,
    duration_sec: float,
    aspect_ratio: str,
    prompt: str,
    seed_source: str,
) -> list[str]:
    width, height = pass_resolution(aspect_ratio)
    frames = max(2, round(duration_sec * PASS_FPS))
    seed = int(hashlib.sha1(seed_source.encode("utf-8"), usedforsecurity=False).hexdigest()[:8], 16)  # a render seed, not security
    return [
        blender,
        "-b",
        "--factory-startup",
        "-P",
        str(SCRIPT_PATH),
        "--",
        "--out",
        str(out_dir),
        "--kind",
        kind,
        "--frames",
        str(frames),
        "--fps",
        str(PASS_FPS),
        "--width",
        str(width),
        "--height",
        str(height),
        "--camera",
        camera_move(prompt),
        "--seed",
        str(seed),
    ]


def render_passes(
    clip_id: str,
    prompt: str,
    kind: PassKind,
    duration_sec: float,
    aspect_ratio: str,
    out_dir: Path,
    blender_configured: Optional[str] = None,
    timeout_sec: int = DEFAULT_TIMEOUT_SEC,
    cancel: Optional[threading.Event] = None,
) -> Path:
    """Render ``depth_####.png`` / ``normal_####.png`` into ``out_dir`` and return it.

    Setting ``cancel`` kills Blender (raises :class:`core.proc.ProcessCancelled`).
    """
    from core.proc import run_process

    blender = blender_path_or_raise(blender_configured)
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = build_command(blender, out_dir, kind, duration_sec, aspect_ratio, prompt, clip_id)
    log.info("Blender %s pass for %s", kind, clip_id)
    try:
        proc = run_process(cmd, timeout=timeout_sec, cancel=cancel)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Blender timed out after {timeout_sec}s") from exc
    if proc.returncode != 0 or not any(out_dir.glob("depth_*.png")):
        tail = "\n".join((proc.stderr or proc.stdout or "").splitlines()[-15:])
        raise RuntimeError(f"Blender pass failed (exit {proc.returncode}):\n{tail}")
    return out_dir


def middle_frame(pass_dir: Path, prefix: str = "depth") -> Optional[Path]:
    frames = sorted(pass_dir.glob(f"{prefix}_*.png"))
    return frames[len(frames) // 2] if frames else None


def unload() -> None:
    """Blender runs out-of-process; nothing stays resident."""
