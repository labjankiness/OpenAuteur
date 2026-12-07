"""``GET /api/hardware`` + ``GET/PUT /api/settings``.

Compute detection prefers Lane B's ``core.gpu_scheduler.detect_compute_backend()``;
until that exists, a read-only torch probe is used. Binary resolution follows
CLAUDE.md rule 7 (settings → ``shutil.which`` → standard per-OS install paths).
"""

from __future__ import annotations

import functools
import logging
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import APIRouter
from pydantic import BaseModel

from models.settings import AppSettings

from .settings_store import load_settings, save_settings

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["hardware"])

H264_ENCODERS = ("h264_nvenc", "h264_amf", "h264_qsv", "h264_vaapi", "h264_videotoolbox", "libx264")


# --------------------------------------------------------------------------- compute
class ComputeDevice(BaseModel):
    id: str
    name: str
    memory_gb: Optional[float] = None


class ComputeInfo(BaseModel):
    backend: Literal["cuda", "mps", "cpu"]
    devices: list[ComputeDevice]
    torch_available: bool
    source: Literal["gpu_scheduler", "api_fallback"]


def _probe_torch() -> ComputeInfo:
    try:
        import torch  # type: ignore[import-not-found]
    except Exception:  # noqa: BLE001 - torch missing or broken install
        return ComputeInfo(
            backend="cpu",
            devices=[ComputeDevice(id="cpu", name=platform.processor() or "CPU")],
            torch_available=False,
            source="api_fallback",
        )
    if torch.cuda.is_available():
        devices = []
        for idx in range(torch.cuda.device_count()):
            props = torch.cuda.get_device_properties(idx)
            devices.append(
                ComputeDevice(id=f"cuda:{idx}", name=props.name, memory_gb=round(props.total_memory / 1024**3, 1))
            )
        return ComputeInfo(backend="cuda", devices=devices, torch_available=True, source="api_fallback")
    mps = getattr(torch.backends, "mps", None)
    if mps is not None and mps.is_available():
        return ComputeInfo(
            backend="mps",
            devices=[ComputeDevice(id="mps", name="Apple Silicon (unified memory)")],
            torch_available=True,
            source="api_fallback",
        )
    return ComputeInfo(
        backend="cpu",
        devices=[ComputeDevice(id="cpu", name=platform.processor() or "CPU")],
        torch_available=True,
        source="api_fallback",
    )


def _from_scheduler(raw: Any) -> ComputeInfo | None:
    """Adapt Lane B's detect_compute_backend() output (dict or str) into ComputeInfo."""
    try:
        if isinstance(raw, str):
            backend = "cuda" if raw.startswith("cuda") else raw
            return ComputeInfo(
                backend=backend,  # type: ignore[arg-type]
                devices=[ComputeDevice(id=raw, name=raw)],
                torch_available=backend != "cpu",
                source="gpu_scheduler",
            )
        if isinstance(raw, dict):
            devices = [
                ComputeDevice(
                    id=str(d.get("id") or d.get("device") or "cpu"),
                    name=str(d.get("name") or d.get("id") or "device"),
                    memory_gb=d.get("memory_gb") or d.get("vram_gb"),
                )
                if isinstance(d, dict)
                else ComputeDevice(id=str(d), name=str(d))
                for d in raw.get("devices", [])
            ]
            return ComputeInfo(
                backend=raw.get("backend", "cpu"),
                devices=devices,
                torch_available=bool(raw.get("torch_available", True)),
                source="gpu_scheduler",
            )
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not adapt detect_compute_backend() output %r: %s", raw, exc)
    return None


@functools.lru_cache(maxsize=1)
def detect_compute() -> ComputeInfo:
    try:
        from core.gpu_scheduler import detect_compute_backend  # type: ignore[import-not-found]
    except ImportError:
        return _probe_torch()
    try:
        adapted = _from_scheduler(detect_compute_backend())
    except Exception as exc:  # noqa: BLE001
        log.warning("detect_compute_backend() failed, using API fallback: %s", exc)
        adapted = None
    return adapted or _probe_torch()


def effective_gpu_config(settings: AppSettings, compute: ComputeInfo) -> dict[str, Any]:
    cuda_count = sum(1 for d in compute.devices if d.id.startswith("cuda"))
    warnings: list[str] = []
    mode = settings.gpu_mode
    if mode == "auto":
        mode = "multi" if cuda_count >= 2 else "single"
    elif mode == "multi" and cuda_count < 2:
        warnings.append(f"Multi-GPU mode requested but only {cuda_count} CUDA device(s) found; running single-GPU.")
        mode = "single"

    if compute.backend == "cuda":
        primary = settings.primary_visual_device
        secondary = settings.secondary_audio_llm_device if mode == "multi" else primary
    else:
        primary = secondary = compute.backend  # "mps" or "cpu"
    return {
        "mode": mode,
        "primary_visual_device": primary,
        "secondary_audio_llm_device": secondary,
        "warnings": warnings,
    }


# --------------------------------------------------------------------------- binaries
class BinaryInfo(BaseModel):
    path: Optional[str] = None
    source: Literal["settings", "path", "standard_location", "not_found"] = "not_found"


def _standard_ffmpeg_paths() -> list[Path]:
    system = platform.system()
    if system == "Windows":
        program_files = Path(os.environ.get("ProgramFiles", "C:/Program Files"))
        return [
            program_files / "ffmpeg" / "bin" / "ffmpeg.exe",
            Path("C:/ffmpeg/bin/ffmpeg.exe"),
            Path.home() / "scoop" / "shims" / "ffmpeg.exe",
        ]
    if system == "Darwin":
        return [Path("/opt/homebrew/bin/ffmpeg"), Path("/usr/local/bin/ffmpeg")]
    return [Path("/usr/bin/ffmpeg"), Path("/usr/local/bin/ffmpeg"), Path("/snap/bin/ffmpeg")]


def _standard_blender_paths() -> list[Path]:
    system = platform.system()
    if system == "Windows":
        root = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Blender Foundation"
        found = sorted(root.glob("Blender*/blender.exe"), reverse=True) if root.is_dir() else []
        return found
    if system == "Darwin":
        return [Path("/Applications/Blender.app/Contents/MacOS/Blender")]
    return [Path("/usr/bin/blender"), Path("/usr/local/bin/blender"), Path("/snap/bin/blender")]


def resolve_binary(name: str, configured: Optional[str], standard: list[Path]) -> BinaryInfo:
    if configured:
        configured_path = Path(configured).expanduser()
        if configured_path.is_file():
            return BinaryInfo(path=configured_path.as_posix(), source="settings")
    found = shutil.which(name)
    if found:
        return BinaryInfo(path=Path(found).as_posix(), source="path")
    for candidate in standard:
        if candidate.is_file():
            return BinaryInfo(path=candidate.as_posix(), source="standard_location")
    return BinaryInfo()


def resolve_ffmpeg(settings: AppSettings) -> BinaryInfo:
    return resolve_binary("ffmpeg", settings.ffmpeg_path, _standard_ffmpeg_paths())


def resolve_blender(settings: AppSettings) -> BinaryInfo:
    return resolve_binary("blender", settings.blender_path, _standard_blender_paths())


@functools.lru_cache(maxsize=4)
def _compiled_encoders(ffmpeg_path: str) -> tuple[str, ...]:
    try:
        proc = subprocess.run(
            [ffmpeg_path, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Could not list ffmpeg encoders: %s", exc)
        return ()
    tokens = {line.split()[1] for line in proc.stdout.splitlines() if len(line.split()) >= 2}
    return tuple(enc for enc in H264_ENCODERS if enc in tokens)


def preferred_encoder(available: tuple[str, ...], compute: ComputeInfo) -> str:
    system = platform.system()
    if system == "Darwin":
        order = ["h264_videotoolbox", "libx264"]
    elif compute.backend == "cuda":
        order = ["h264_nvenc", "h264_amf", "h264_qsv", "h264_vaapi", "libx264"]
    elif system == "Windows":
        order = ["h264_amf", "h264_qsv", "libx264"]
    else:
        order = ["h264_vaapi", "h264_qsv", "libx264"]
    return next((enc for enc in order if enc in available), "libx264")


# --------------------------------------------------------------------------- routes
@router.get("/hardware")
def get_hardware(refresh: bool = False) -> dict[str, Any]:
    if refresh:
        detect_compute.cache_clear()
        _compiled_encoders.cache_clear()
    settings = load_settings()
    compute = detect_compute()
    ffmpeg = resolve_ffmpeg(settings)
    blender = resolve_blender(settings)
    encoders = _compiled_encoders(ffmpeg.path) if ffmpeg.path else ()
    return {
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": sys.version.split()[0],
        },
        "compute": compute.model_dump(),
        "effective_gpu_config": effective_gpu_config(settings, compute),
        "binaries": {"ffmpeg": ffmpeg.model_dump(), "blender": blender.model_dump()},
        "encoders": {"available": list(encoders), "preferred": preferred_encoder(encoders, compute)},
        "settings": settings.model_dump(mode="json"),
    }


@router.get("/settings")
def get_settings() -> AppSettings:
    return load_settings()


@router.put("/settings")
def put_settings(settings: AppSettings) -> AppSettings:
    saved = save_settings(settings)
    detect_compute.cache_clear()
    _compiled_encoders.cache_clear()
    return saved
