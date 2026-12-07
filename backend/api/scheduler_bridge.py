"""Bridge between the API and Lane B (scheduler / FFmpeg compiler).

Worker code lives in Lane B (``core/``, ``workers/``, ``renderer/``), not here. This module
imports Lane B's public interfaces when they exist and otherwise falls back to a *mock*
pipeline so the UI can be developed end-to-end. Expected Lane B interface (see
PROMPTS.md → "Lane B Interface Contract"):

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
import inspect
import logging
from pathlib import Path
from typing import Any, Iterable, Optional

from models.settings import AppSettings
from models.timeline import Clip, Timeline

from .hardware import detect_compute, effective_gpu_config
from .jobs import Emit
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
    normalize_timeline_paths(result)
    return {"timeline": result.model_dump(mode="json"), "engine": engine}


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
    return {"output_path": to_relative_media_path(final), "output_url": to_media_url(final)}
