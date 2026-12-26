"""``GET /api/hardware`` + ``GET/PUT /api/settings``.

Compute detection prefers Lane B's ``core.gpu_scheduler.detect_compute_backend()``;
until that exists, a read-only torch probe is used. Binary resolution follows
CLAUDE.md rule 7 (settings → ``shutil.which`` → standard per-OS install paths).
"""

from __future__ import annotations

import functools
import logging
import platform
import sys
from typing import Any, Literal, Optional

from fastapi import APIRouter
from pydantic import BaseModel

from core import binaries
from models.settings import AppSettings

from .settings_store import load_settings, save_settings

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["hardware"])



# --------------------------------------------------------------------------- compute
class ComputeDevice(BaseModel):
    id: str
    name: str
    memory_gb: Optional[float] = None
    vendor: Optional[str] = None
    # "cuda" | "mps" | "directml" | "cpu" | "none" (GPU present but no usable PyTorch runtime)
    runtime: Optional[str] = None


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
                    vendor=d.get("vendor"),
                    runtime=d.get("runtime"),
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
    """Same lane resolution the scheduler uses (core.gpu_scheduler.resolve_render_lanes), plus user-facing warnings."""
    from core.gpu_scheduler import resolve_lanes, resolve_render_lanes

    info = compute.model_dump()
    cfg = {
        "mode": settings.gpu_mode,
        "primary_visual_device": settings.primary_visual_device,
        "secondary_audio_llm_device": settings.secondary_audio_llm_device,
    }
    mode, primary, secondary = resolve_render_lanes(cfg, info)
    warnings: list[str] = []
    if settings.gpu_mode == "multi" and mode == "single":
        warnings.append("Multi-GPU mode needs a CUDA GPU plus a second GPU; running single-GPU.")
    second = next((d for d in compute.devices if d.id == secondary), None)
    if mode == "multi" and second is not None and second.id.startswith("dml") and second.runtime != "directml":
        warnings.append(
            f"Audio lane on {second.name}: torch-directml isn't installed, so audio models run on the CPU "
            "(still in parallel with video). Exports use this GPU's hardware encoder."
        )
    raw_mode, _p, raw_second = resolve_lanes(cfg, info)
    skipped = next((d for d in compute.devices if d.id == raw_second), None)
    if mode == "single" and raw_mode == "multi" and skipped is not None:
        order = "after" if getattr(settings, "single_lane_audio", "after_visual") == "after_visual" else "before"
        warnings.append(
            f"{skipped.name} can't run models (torch-directml isn't installed), so audio runs on {primary} "
            f"{order} the video instead of on the CPU. Set GPU mode to multi to run it on the CPU in parallel. "
            "Exports still use that GPU's hardware encoder."
        )
    if compute.backend == "cuda" and not compute.torch_available:
        warnings.append("PyTorch isn't installed: GPUs were found via nvidia-smi, but local models can't use them yet.")
    return {"mode": mode, "primary_visual_device": primary, "secondary_audio_llm_device": secondary, "warnings": warnings}


def _export_encoder(ffmpeg_path: Optional[str], compute: ComputeInfo, settings: AppSettings) -> str:
    """The encoder an export would actually use (same choice as renderer.ffmpeg_compiler)."""
    if not ffmpeg_path:
        return "libx264"
    from renderer.ffmpeg_compiler import choose_encoder

    return choose_encoder(ffmpeg_path, compute.model_dump(), settings)


def encoder_note(ffmpeg_path: Optional[str], available: tuple[str, ...], preferred: str) -> Optional[str]:
    """Why exports don't use NVENC when FFmpeg has it (usually an NVIDIA driver older than this FFmpeg needs)."""
    if not ffmpeg_path or "h264_nvenc" not in available or preferred == "h264_nvenc":
        return None
    error = binaries.encoder_test_error(ffmpeg_path, "h264_nvenc")
    if error is None:
        return None  # NVENC works; another encoder was picked on purpose (mixed-GPU mode)
    driver = binaries.nvenc_driver_hint(error)
    if driver:
        return (f"Exports can't use NVENC on your NVIDIA GPU: the driver is too old for this FFmpeg (needs {driver} or "
                f"newer). Update the NVIDIA driver, restart OpenAuteur and click Re-scan. Using {preferred} until then.")
    last = error.strip().splitlines()[-1] if error.strip() else "unknown error"
    return f"NVENC failed its test encode ({last[:160]}), so exports use {preferred}."


# --------------------------------------------------------------------------- binaries
def resolve_ffmpeg(settings: AppSettings) -> binaries.ResolvedBinary:
    return binaries.resolve_ffmpeg(settings.ffmpeg_path)


def resolve_blender(settings: AppSettings) -> binaries.ResolvedBinary:
    return binaries.resolve_blender(settings.blender_path)


# --------------------------------------------------------------------------- routes
@router.get("/hardware")
def get_hardware(refresh: bool = False) -> dict[str, Any]:
    if refresh:
        detect_compute.cache_clear()
        binaries.clear_caches()
    settings = load_settings()
    compute = detect_compute()
    ffmpeg = resolve_ffmpeg(settings)
    blender = resolve_blender(settings)
    encoders = binaries.compiled_h264_encoders(ffmpeg.path) if ffmpeg.path else ()
    preferred = _export_encoder(ffmpeg.path, compute, settings)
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
        "encoders": {"available": list(encoders), "preferred": preferred, "note": encoder_note(ffmpeg.path, encoders, preferred)},
        "settings": settings.model_dump(mode="json"),
    }


@router.get("/settings")
def get_settings() -> AppSettings:
    return load_settings()


@router.put("/settings")
def put_settings(settings: AppSettings) -> AppSettings:
    saved = save_settings(settings)
    detect_compute.cache_clear()
    binaries.clear_caches()
    return saved
