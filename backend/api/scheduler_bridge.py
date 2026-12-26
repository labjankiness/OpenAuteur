"""Bridge between the API and Lane B (scheduler / FFmpeg compiler).

Worker code lives in Lane B (``core/``, ``workers/``, ``renderer/``), not here. This module
imports Lane B's public interfaces when they exist and otherwise falls back to a *mock*
pipeline so the UI can be developed end-to-end. Expected Lane B interface (see
docs/PROMPTS.md → "Lane B Interface Contract"):

    # backend/core/gpu_scheduler.py
    class GPUScheduler:
        def __init__(self, mock_mode: bool = True, gpu_config: dict | None = None): ...
        async def run_timeline(self, timeline: dict, emit, clip_ids: list[str] | None = None) -> dict

    # backend/renderer/ffmpeg_compiler.py
    async def compile_timeline(timeline: dict, output_path: pathlib.Path, emit,
                               ffmpeg_path: str | None = None) -> pathlib.Path

``emit`` is ``async (dict) -> None`` taking ProgressEvent fields
(``stage``, ``task_id``, ``clip_id``, ``status``, ``progress``, ``device``, ``message``).
"""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import logging
from pathlib import Path
from typing import Any, Iterable, Optional

from models.plan import ProductionPlan
from models.settings import AppSettings
from models.timeline import Clip, Timeline

from .hardware import detect_compute, effective_gpu_config
from .jobs import Emit, jobs
from .paths import to_media_url, to_relative_media_path

log = logging.getLogger(__name__)

MOCK_TASK_DELAY_SEC = 0.25


def _load_scheduler_cls() -> Any | None:
    try:
        from core.gpu_scheduler import GPUScheduler  # type: ignore[import-not-found]
    except ImportError:
        return None
    return GPUScheduler if hasattr(GPUScheduler, "run_timeline") else None


def _load_compiler() -> Any | None:
    try:
        from renderer.ffmpeg_compiler import compile_timeline  # type: ignore[import-not-found]
    except ImportError:
        return None
    return compile_timeline


def scheduler_available() -> bool:
    return _load_scheduler_cls() is not None


def compiler_available() -> bool:
    return _load_compiler() is not None


def normalize_timeline_paths(timeline: Timeline) -> Timeline:
    """Force every source_path to a forward-slash path relative to the media root (rule 5)."""
    for _, clips in timeline.tracks.by_name():
        for clip in clips:
            clip.source_path = to_relative_media_path(clip.source_path)
    timeline.thumbnail.source_path = to_relative_media_path(timeline.thumbnail.source_path)
    return timeline


# --------------------------------------------------------------------------- mock pipeline
def _stage_for(track: str, clip: Clip) -> str:
    if track in {"voiceover", "sfx", "music"}:
        return "audio"
    if track == "overlay_text":
        return "captions"
    if clip.requires_sim:
        return "sim"
    if clip.requires_3d:
        return "3d"
    return "visual"


STAGE_ORDER = ("audio", "captions", "3d", "sim", "visual")


async def _mock_run(
    timeline: Timeline,
    emit: Emit,
    gpu: dict[str, Any],
    clip_ids: Optional[set[str]],
    delay: float,
) -> Timeline:
    """Simulates the Lane B DAG: Audio/Captions -> 3D/Sim -> Visual -> Thumbnail. Produces no media."""
    tasks: list[tuple[str, str, Clip]] = []
    for track, clips in timeline.tracks.by_name():
        for clip in clips:
            if clip_ids is not None and clip.id not in clip_ids:
                continue
            if clip.type == "text" or (clip.status == "ready" and clip_ids is None):
                continue
            tasks.append((_stage_for(track, clip), track, clip))
    tasks.sort(key=lambda t: STAGE_ORDER.index(t[0]))
    include_thumbnail = clip_ids is None and timeline.thumbnail.status != "ready"
    total = len(tasks) + (1 if include_thumbnail else 0)

    for _, _, clip in tasks:
        clip.status = "queued"

    done = 0
    for stage, _track, clip in tasks:
        device = gpu["secondary_audio_llm_device"] if stage in {"audio", "captions"} else gpu["primary_visual_device"]
        clip.status = "generating"
        await emit(
            {
                "stage": stage,
                "task_id": f"{stage}_{clip.id}",
                "clip_id": clip.id,
                "status": "running",
                "device": device,
                "progress": done / max(total, 1),
                "message": f"[mock] {stage}: {clip.prompt or clip.text or clip.id}"[:200],
            }
        )
        await asyncio.sleep(delay)
        clip.status = "ready"
        done += 1
        await emit(
            {
                "stage": stage,
                "task_id": f"{stage}_{clip.id}",
                "clip_id": clip.id,
                "status": "completed",
                "device": device,
                "progress": done / max(total, 1),
                "message": f"[mock] {clip.id} ready",
            }
        )
    if include_thumbnail:
        await emit({"stage": "thumbnail", "task_id": "thumbnail", "status": "running", "device": gpu["primary_visual_device"],
                    "progress": done / max(total, 1), "message": "[mock] thumbnail"})
        await asyncio.sleep(delay)
        timeline.thumbnail.status = "ready"
        done += 1
        await emit({"stage": "thumbnail", "task_id": "thumbnail", "status": "completed",
                    "device": gpu["primary_visual_device"], "progress": 1.0, "message": "[mock] thumbnail ready"})
    return timeline


# --------------------------------------------------------------------------- public API
async def run_generation(
    timeline: Timeline,
    settings: AppSettings,
    emit: Emit,
    clip_ids: Optional[Iterable[str]] = None,
    mock_delay: Optional[float] = None,
) -> dict[str, Any]:
    compute = detect_compute()
    gpu = effective_gpu_config(settings, compute)
    for warning in gpu["warnings"]:
        await emit({"stage": "queued", "status": "running", "message": warning})
    timeline.gpu_config.mode = gpu["mode"]
    timeline.gpu_config.primary_visual_device = gpu["primary_visual_device"]
    timeline.gpu_config.secondary_audio_llm_device = gpu["secondary_audio_llm_device"]

    ids = set(clip_ids) if clip_ids is not None else None
    scheduler_cls = _load_scheduler_cls()
    stage_timings: Optional[dict[str, float]] = None
    if scheduler_cls is None:
        await emit({"stage": "queued", "status": "running",
                    "message": "Lane B scheduler not installed yet — running mock pipeline (no media generated)."})
        result = await _mock_run(timeline, emit, gpu, ids, MOCK_TASK_DELAY_SEC if mock_delay is None else mock_delay)
        engine = "mock"
    else:
        scheduler = scheduler_cls(mock_mode=settings.mock_mode, gpu_config=timeline.gpu_config.model_dump())
        raw = await scheduler.run_timeline(timeline.model_dump(mode="json"), emit, clip_ids=sorted(ids) if ids else None)
        result = Timeline.model_validate(raw)
        engine = "gpu_scheduler"
        stage_timings = getattr(scheduler, "last_timings", None)
    normalize_timeline_paths(result)
    await asyncio.to_thread(fit_thumbnail_to_export, result, settings)
    out: dict[str, Any] = {"timeline": result.model_dump(mode="json"), "engine": engine}
    if stage_timings:
        out["stage_timings"] = stage_timings
    return out


def fit_thumbnail_to_export(timeline: Timeline, settings: AppSettings) -> None:
    """Scale-crop the generated thumbnail to ``export_settings`` thumbnail size (v1.4.0), e.g. 1280x720."""
    thumb = timeline.thumbnail
    es = timeline.export_settings
    size = f"_{es.thumbnail_width}x{es.thumbnail_height}"
    if thumb.status != "ready" or not thumb.source_path or Path(thumb.source_path).stem.endswith(size):
        return
    from core.paths import resolve_media_path

    try:
        from renderer.ffmpeg_compiler import fit_thumbnail
    except ImportError:
        return
    from .hardware import resolve_ffmpeg

    src = resolve_media_path(thumb.source_path)
    if src is None:
        return
    fitted = fit_thumbnail(src, es.thumbnail_width, es.thumbnail_height, resolve_ffmpeg(settings).path)
    if fitted is not None:
        thumb.source_path = to_relative_media_path(fitted)


async def run_export(timeline: Timeline, settings: AppSettings, output_path: Path, emit: Emit) -> dict[str, Any]:
    compile_timeline = _load_compiler()
    if compile_timeline is None:
        raise RuntimeError("FFmpeg compiler (backend/renderer/ffmpeg_compiler.py, Lane B) is not available yet.")
    from .hardware import resolve_ffmpeg

    ffmpeg = resolve_ffmpeg(settings)
    await emit({"stage": "export", "status": "running", "progress": 0.01, "message": f"Encoding with {ffmpeg.path or 'ffmpeg'}"})
    if inspect.iscoroutinefunction(compile_timeline):
        produced = await compile_timeline(timeline.model_dump(mode="json"), output_path, emit, ffmpeg_path=ffmpeg.path)
    else:  # blocking implementation: keep the event loop free, drop live progress
        async def _noop(_: dict[str, Any]) -> None:
            return None

        produced = await asyncio.to_thread(
            compile_timeline, timeline.model_dump(mode="json"), output_path, _noop, ffmpeg_path=ffmpeg.path
        )
    final = Path(produced) if produced else output_path
    # saved_to: the file's full path on this computer, so the editor can say where the video is.
    return {"output_path": to_relative_media_path(final), "output_url": to_media_url(final),
            "saved_to": str(final.resolve())}


# --------------------------------------------------------------------------- audio pre-warm + worker health
def prewarm_audio(plan: ProductionPlan, settings: AppSettings) -> dict[str, Any]:
    """Load the audio models a drafted plan will need, in the background.

    Called after ``POST /api/plan/generate`` so the 1-2 min cold start of the audio worker overlaps with
    the user reviewing the plan. It only *loads* models: nothing is generated until
    ``POST /api/plan/approve`` (CLAUDE.md rule 2). Skipped in mock mode, without the Lane B scheduler, and
    in single-lane mode while a render is using the GPU. Returns ``{"started": bool, "reason"?, ...}``.
    """
    if settings.mock_mode:
        return {"started": False, "reason": "mock_mode"}
    if _load_scheduler_cls() is None:
        return {"started": False, "reason": "no_scheduler"}
    from core.gpu_scheduler import audio_prewarm_groups
    from workers import audio_client

    from .plan_builder import plan_to_timeline

    gpu = effective_gpu_config(settings, detect_compute())
    busy = any(j.kind in {"render", "regenerate"} and j.status in {"pending", "running"} for j in jobs.jobs.values())
    if gpu["mode"] == "single" and busy:
        return {"started": False, "reason": "render_running"}
    groups = audio_prewarm_groups(plan_to_timeline(plan, settings), settings)
    device = gpu["secondary_audio_llm_device"]
    try:
        task = audio_client.start_prewarm(groups, device)
    except RuntimeError as exc:  # no running event loop
        return {"started": False, "reason": str(exc)}
    if task is None:
        return {"started": False, "reason": "nothing_to_load" if not any(groups.values()) else "already_running"}
    kinds = [item["kind"] for items in groups.values() for item in items]
    log.info("Pre-warming audio models on %s: %s", device, kinds)
    return {"started": True, "device": device, "models": kinds}


async def comfyui_health(url: str, timeout: float = 1.5) -> dict[str, Any]:
    import httpx

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            res = await client.get(f"{url.rstrip('/')}/system_stats")
        if res.status_code != 200:
            return {"url": url, "reachable": False, "error": f"HTTP {res.status_code}"}
        data = res.json()
        system = data.get("system", {}) if isinstance(data, dict) else {}
        devices = [d.get("name") for d in data.get("devices", [])] if isinstance(data, dict) else []
        return {"url": url, "reachable": True, "version": system.get("comfyui_version"), "devices": devices}
    except (httpx.HTTPError, ValueError) as exc:
        return {"url": url, "reachable": False, "error": type(exc).__name__}


def audio_warnings(settings: AppSettings, timeline: Optional[Timeline]) -> list[str]:
    """Configuration problems that would make music/SFX clips fail."""
    warnings: list[str] = []
    ac = settings.audiocraft_python
    if ac and not Path(ac).is_file():
        warnings.append(f"audiocraft_python points to a missing file ({ac}); music and SFX will fail.")
    if timeline is None or ac:
        return warnings
    kinds = sorted({c.type for name, clips in timeline.tracks.by_name() for c in clips if c.type in {"music", "sfx"}})
    if kinds and importlib.util.find_spec("audiocraft") is None:
        warnings.append(
            f"The timeline has {' and '.join(kinds)} clips but no sound model is installed (AudioCraft), so they are "
            "skipped when rendering. Install AudioCraft, or set `audiocraft_python` to the Python of an AudioCraft venv."
        )
    return warnings


async def engine_status(settings: AppSettings, timeline: Optional[Timeline] = None, setup: bool = False) -> dict[str, Any]:
    from workers import audio_client

    status = {
        "scheduler_available": scheduler_available(),
        "compiler_available": compiler_available(),
        "mock_mode": settings.mock_mode,
        "audio": audio_client.status(),
        "comfyui": await comfyui_health(settings.comfyui_url),
        "warnings": audio_warnings(settings, timeline),
    }
    if setup:
        from .setup_check import setup_check

        status["setup"] = await setup_check(settings, status["comfyui"]["reachable"])
    return status
