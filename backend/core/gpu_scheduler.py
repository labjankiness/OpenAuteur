"""Hardware-aware compute scheduler (CLAUDE.md rule 3).

* :func:`detect_compute_backend` -> CUDA devices, Apple Silicon ``mps`` or ``cpu``.
* :class:`GPUScheduler` turns a Timeline into a task DAG and executes it:

  - **single** (1 CUDA GPU, MPS, CPU): one lane, stages in order
    ``audio -> captions -> 3d -> sim -> visual -> thumbnail`` with explicit model unload +
    ``torch.cuda/mps.empty_cache()`` between stages. With ``single_lane_audio: "after_visual"`` (the
    default since B7) the audio stages run last instead, so the picture is ready sooner and
    narration/SFX still get the GPU once ComfyUI has freed it.
  - **multi** (2+ CUDA GPUs, or a CUDA GPU + a DirectML-capable second GPU): two concurrent lanes -
    audio/captions on ``secondary_audio_llm_device`` and 3d/sim/visual/thumbnail on ``primary_visual_device``.
    In ``auto`` mode a second GPU that torch can't use (``dml:N`` without torch-directml, which would
    mean audio on the CPU) does not count: :func:`resolve_render_lanes` falls back to single.

Every task event carries ``eta_sec`` (remaining time for the job, from :mod:`core.timings`) and
completed/failed events ``elapsed_sec``; ``GPUScheduler.last_timings`` holds per-stage totals.

``mock_mode=True`` skips model inference. If ffmpeg is available it writes cheap placeholder
media (test pattern / tones) so the rest of the pipeline - preview, export - still works.

Interface used by ``backend/api/scheduler_bridge.py``::

    GPUScheduler(mock_mode: bool = True, gpu_config: dict | None = None)
    await scheduler.run_timeline(timeline: dict, emit, clip_ids: list[str] | None = None) -> dict
"""

from __future__ import annotations

import asyncio
import gc
import importlib.util
import logging
import os
import platform
import re
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal, Optional, Protocol

from models.settings import AppSettings
from models.timeline import Clip, Timeline, Transform

from . import gpu_detect, paths
from .binaries import resolve_ffmpeg, resolve_ffprobe
from .devices import torch_device  # noqa: F401 - re-exported for callers/tests
from .settings import load_settings
from .timings import TimingHistory

log = logging.getLogger(__name__)

Emit = Callable[[dict[str, Any]], Awaitable[None]]
Stage = Literal["audio", "captions", "3d", "sim", "visual", "thumbnail"]
Lane = Literal["audio", "visual"]

STAGE_ORDER: tuple[Stage, ...] = ("audio", "captions", "3d", "sim", "visual", "thumbnail")
VISUAL_FIRST_ORDER: tuple[Stage, ...] = ("3d", "sim", "visual", "thumbnail", "audio", "captions")
AUDIO_STAGES: frozenset[str] = frozenset({"audio", "captions"})
GENERATED_AUDIO_TYPES = {"tts", "music", "sfx"}
GENERATED_VISUAL_TYPES = {"ai_video", "ai_image"}


# =========================================================================== compute detection
def detect_compute_backend() -> dict[str, Any]:
    """``{"backend": "cuda"|"mps"|"cpu", "devices": [{"id", "name", "memory_gb", "vendor", "runtime"}],
    "torch_available": bool}``.

    Same order as CLAUDE.md rule 3 (CUDA, then Apple MPS, then CPU) without importing torch: the API
    process never runs models (they live in ComfyUI and the audio worker process), and importing torch
    here cost 10-40 s on the first ``/api/hardware`` request. If torch is already loaded in this process
    its answers are used; otherwise CUDA devices come from ``nvidia-smi`` (PCI bus order, which the audio
    worker also uses via ``CUDA_DEVICE_ORDER=PCI_BUS_ID``) and MPS from Apple Silicon detection.
    Non-NVIDIA GPUs on Windows (e.g. an AMD card next to an NVIDIA one) are appended as ``dml:N`` so they
    can host the audio lane / export encoder in mixed-vendor dual-GPU mode.
    """
    cpu = {"id": "cpu", "name": platform.processor() or platform.machine() or "CPU", "memory_gb": None,
           "vendor": "cpu", "runtime": "cpu"}
    torch = sys.modules.get("torch")
    torch_available = torch is not None or importlib.util.find_spec("torch") is not None
    mac = gpu_detect.apple_silicon_info() if platform.system() == "Darwin" else {}
    mps_name = (f"{mac['chip']} ({mac['ram_gb']:g} GB unified memory)" if mac.get("ram_gb")
                else "Apple Silicon (unified memory)")
    # memory_gb = what the GPU may use (about 2/3 of RAM), so the model tier matches the Mac, not a 6 GB fallback.
    mps = {"backend": "mps", "devices": [{"id": "mps", "name": mps_name, "memory_gb": mac.get("gpu_budget_gb"),
                                         "unified_memory_gb": mac.get("ram_gb"), "vendor": "apple", "runtime": "mps"}],
           "torch_available": torch_available}
    cuda_devices: list[dict[str, Any]] = []
    try:
        if torch is not None:
            if torch.cuda.is_available():
                for idx in range(torch.cuda.device_count()):
                    props = torch.cuda.get_device_properties(idx)
                    cuda_devices.append({"id": f"cuda:{idx}", "name": props.name,
                                         "memory_gb": round(props.total_memory / 1024**3, 1), "vendor": "nvidia", "runtime": "cuda"})
            elif getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available():
                return mps
        else:
            cuda_devices = gpu_detect.nvidia_smi_devices()
            if not cuda_devices and platform.system() == "Darwin" and platform.machine() == "arm64" and torch_available:
                return mps
    except Exception as exc:  # noqa: BLE001 - driver errors shouldn't crash detection
        log.warning("GPU probe failed: %s", exc)
    aux = gpu_detect.secondary_gpus()
    if cuda_devices:
        return {"backend": "cuda", "devices": cuda_devices + aux, "torch_available": torch_available}
    return {"backend": "cpu", "devices": [cpu] + aux, "torch_available": torch_available}


def device_label(device: str, compute: dict[str, Any]) -> str:
    dev = next((d for d in compute.get("devices", []) if d.get("id") == device), None)
    if dev is None:
        return device
    name = dev.get("name") or device
    if device.startswith("dml") and dev.get("runtime") != "directml":
        return f"{name} -> CPU (torch-directml not installed)"
    return f"{name} ({device})"


def free_device_memory(device: str) -> None:
    """Release cached allocator memory. Only touches torch if a worker already imported it."""
    gc.collect()
    torch = sys.modules.get("torch")
    if torch is None:
        return
    try:
        if device.startswith("cuda") and torch.cuda.is_available():
            with torch.cuda.device(device):
                torch.cuda.empty_cache()
                torch.cuda.ipc_collect()
        elif device == "mps" and hasattr(torch, "mps"):
            torch.mps.empty_cache()
    except Exception as exc:  # noqa: BLE001
        log.debug("empty_cache on %s failed: %s", device, exc)


def resolve_lanes(gpu_config: dict[str, Any] | None, compute: dict[str, Any]) -> tuple[str, str, str]:
    """Return ``(mode, visual_device, audio_device)`` for this machine.

    Multi-GPU mode needs a CUDA card for the visual lane plus a second GPU for the audio lane:
    either another CUDA card, or a non-NVIDIA GPU (``dml:N``, mixed-vendor rigs).
    """
    cfg = gpu_config or {}
    ids = [str(d.get("id", "")) for d in compute.get("devices", [])]
    cuda = [d for d in ids if d.startswith("cuda")]
    aux = [d for d in ids if d.startswith("dml")]
    if compute.get("backend") != "cuda" or not cuda:
        dev = compute.get("backend", "cpu")
        return "single", dev, dev
    requested = cfg.get("mode", "auto")
    can_multi = len(cuda) >= 2 or bool(aux)
    mode = "multi" if requested in ("multi", "auto") and can_multi else "single"
    primary = cfg.get("primary_visual_device") if cfg.get("primary_visual_device") in cuda else cuda[0]
    if mode == "single":
        return mode, primary, primary
    secondary = cfg.get("secondary_audio_llm_device")
    if secondary not in cuda + aux or secondary == primary:
        secondary = next((d for d in cuda if d != primary), aux[0] if aux else primary)
    return mode, primary, secondary


def usable_accelerator(device: str, compute: dict[str, Any]) -> bool:
    """False for a ``dml:N`` GPU without torch-directml: models placed there really run on the CPU."""
    if not device.startswith("dml"):
        return True
    dev = next((d for d in compute.get("devices", []) if d.get("id") == device), None)
    return dev is not None and dev.get("runtime") == "directml"


def resolve_render_lanes(gpu_config: dict[str, Any] | None, compute: dict[str, Any]) -> tuple[str, str, str]:
    """:func:`resolve_lanes` for rendering: in ``auto`` mode, a second GPU torch can't use doesn't make a
    second lane. Audio then runs on the primary CUDA GPU (in the single lane) instead of on the CPU in
    parallel, which is faster once video takes minutes rather than tens of minutes. ``multi`` set by hand
    keeps the CPU-parallel lane. (The export encoder still uses that GPU: see ``ffmpeg_compiler.choose_encoder``.)
    """
    mode, primary, secondary = resolve_lanes(gpu_config, compute)
    requested = (gpu_config or {}).get("mode", "auto")
    if mode == "multi" and requested == "auto" and not usable_accelerator(secondary, compute):
        return "single", primary, primary
    return mode, primary, secondary


# =========================================================================== DAG
@dataclass
class Task:
    id: str
    stage: Stage
    clip_id: Optional[str] = None
    deps: set[str] = field(default_factory=set)
    covers: list[str] = field(default_factory=list)  # caption clip ids handled by a captions task

    @property
    def lane(self) -> Lane:
        return "audio" if self.stage in AUDIO_STAGES else "visual"


def _needs_generation(clip: Clip, explicit: Optional[set[str]]) -> bool:
    if explicit is not None:
        return clip.id in explicit
    return clip.status != "ready"


def _overlaps(a: Clip, b: Clip) -> bool:
    return a.start_sec < b.end_sec and b.start_sec < a.end_sec


def build_dag(timeline: Timeline, clip_ids: Optional[list[str]] = None) -> list[Task]:
    explicit = set(clip_ids) if clip_ids is not None else None
    tasks: list[Task] = []
    audio_ids: dict[str, str] = {}

    for track in ("voiceover", "sfx", "music"):
        for clip in getattr(timeline.tracks, track):
            if clip.type in GENERATED_AUDIO_TYPES and _needs_generation(clip, explicit):
                task = Task(f"audio_{clip.id}", "audio", clip.id)
                audio_ids[clip.id] = task.id
                tasks.append(task)

    captions = [c for c in timeline.tracks.overlay_text if c.type == "caption"]
    covered: set[str] = set()
    for vo in timeline.tracks.voiceover:
        if vo.type != "tts":
            continue
        mine = [c for c in captions if _overlaps(c, vo)]
        regenerate = vo.id in audio_ids or any(_needs_generation(c, explicit) for c in mine)
        if mine and regenerate:
            deps = {audio_ids[vo.id]} if vo.id in audio_ids else set()
            tasks.append(Task(f"captions_{vo.id}", "captions", vo.id, deps, [c.id for c in mine]))
            covered.update(c.id for c in mine)
    leftovers = [c.id for c in captions if c.id not in covered and _needs_generation(c, explicit)]
    if leftovers:
        tasks.append(Task("captions_static", "captions", None, set(), leftovers))

    for track in ("video_main", "b_roll"):
        for clip in getattr(timeline.tracks, track):
            if clip.type not in GENERATED_VISUAL_TYPES or not _needs_generation(clip, explicit):
                continue
            deps: set[str] = set()
            if clip.type == "ai_video" and (clip.requires_3d or clip.requires_sim):
                stage: Stage = "sim" if clip.requires_sim else "3d"
                pass_task = Task(f"{stage}_{clip.id}", stage, clip.id)
                tasks.append(pass_task)
                deps.add(pass_task.id)
            tasks.append(Task(f"visual_{clip.id}", "visual", clip.id, deps))

    if explicit is None and timeline.thumbnail.status != "ready" and timeline.thumbnail.prompt.strip():
        tasks.append(Task("thumbnail", "thumbnail"))

    tasks.sort(key=lambda t: STAGE_ORDER.index(t.stage))  # stable within a stage
    return tasks


# =========================================================================== workers
@dataclass
class TaskContext:
    timeline: Timeline
    device: str
    out_dir: Path
    pass_dirs: dict[str, Path]
    # Set by a worker when the variant that ran differs from the planned one (e.g. fast -> quality fallback)
    timing_key: Optional[str] = None
    # Set by a worker: the sampler seed a visual clip was generated with (recorded on gen_overrides.seed)
    used_seed: Optional[int] = None
    # Set by a worker that upscaled the clip: the generated file the upscaled one came from (kept for re-upscaling)
    original_path: Optional[Path] = None


class Workers(Protocol):
    async def audio(self, clip: Clip, ctx: TaskContext) -> tuple[Optional[Path], Optional[float]]: ...
    async def transcribe(self, vo: Clip, audio_path: Optional[Path], ctx: TaskContext) -> list[dict[str, Any]]: ...
    async def passes(self, clip: Clip, kind: Literal["3d", "sim"], ctx: TaskContext) -> Optional[Path]: ...
    async def visual(self, clip: Clip, ctx: TaskContext, condition_dir: Optional[Path]) -> Optional[Path]: ...
    async def thumbnail(self, ctx: TaskContext) -> Optional[Path]: ...
    async def release(self, lane: Lane, device: str) -> None: ...


class SoundNotInstalled(Exception):
    """Music/SFX clip without a sound model: skipped (grey), not a failure, and the render carries on."""


class LocalWorkers:
    """Real inference via backend/workers/* (imports are lazy so missing packages only fail their task).

    Audio models (Kokoro, faster-whisper, AudioCraft) run in a separate worker process
    (``workers.audio_client``): cancelling a job kills it mid-inference, and models stay warm between
    jobs. ``keep_audio_warm`` (set by the scheduler in multi-lane mode, where audio has its own device)
    keeps that process alive between stages; otherwise it is stopped so the visual stage gets all memory.
    """

    def __init__(self, settings: AppSettings, profile: Optional[dict[str, Any]] = None) -> None:
        self.settings = settings
        self.ffprobe = resolve_ffprobe(resolve_ffmpeg(settings.ffmpeg_path).path).path
        self.keep_audio_warm = False
        self._profile = profile

    @property
    def profile(self) -> dict[str, Any]:
        """Hardware tier + chosen model per task (``core.model_catalog.build_profile``), computed once."""
        if self._profile is None:
            from .model_catalog import profile_for_settings

            self._profile = profile_for_settings(self.settings)
        return self._profile

    def model(self, task: str) -> Optional[dict[str, Any]]:
        from .model_catalog import find_model

        return find_model(self.profile["models"][task]["id"], self.settings)

    async def audio(self, clip: Clip, ctx: TaskContext) -> tuple[Optional[Path], Optional[float]]:
        from workers import audio_client

        if clip.type in ("music", "sfx") and not audio_client.sound_model_available(self.settings):
            raise SoundNotInstalled(audio_client.SOUND_SKIPPED)

        stem = ctx.out_dir / f"{clip.id}_{uuid.uuid4().hex[:6]}"
        stem.parent.mkdir(parents=True, exist_ok=True)
        if clip.type == "tts":
            media = await audio_client.synthesize_speech(clip.text or "", clip.prompt, stem, ctx.device)
        elif clip.type == "music":
            media = await audio_client.generate_music(
                clip.prompt, clip.duration_sec, stem, ctx.device, self.settings.audiocraft_python,
                engine_model("music", self.settings, lambda: self.profile),
            )
        else:
            media = await audio_client.generate_sfx(
                clip.prompt, clip.duration_sec, stem, ctx.device, self.settings.audiocraft_python,
                engine_model("sfx", self.settings, lambda: self.profile),
            )
        return media.path, media.duration_sec

    async def transcribe(self, vo: Clip, audio_path: Optional[Path], ctx: TaskContext) -> list[dict[str, Any]]:
        from workers import audio_client, audio_worker
        from workers.base import WorkerUnavailable

        if audio_path is None or not audio_path.is_file():
            return list(audio_worker.even_word_timings(vo.text or "", vo.duration_sec))
        try:
            return await audio_client.transcribe_words(
                audio_path, ctx.device, engine_model("captions", self.settings, lambda: self.profile))
        except WorkerUnavailable as exc:
            log.warning("%s - falling back to evenly spaced captions", exc)
            return list(audio_worker.even_word_timings(vo.text or "", vo.duration_sec))

    async def passes(self, clip: Clip, kind: Literal["3d", "sim"], ctx: TaskContext) -> Optional[Path]:
        from workers import blender_3d_worker

        out = ctx.out_dir / f"{clip.id}_{kind}_passes_{uuid.uuid4().hex[:6]}"
        from core.proc import to_thread_cancellable

        return await to_thread_cancellable(
            blender_3d_worker.render_passes,
            clip.id,
            clip.prompt,
            kind,
            clip.duration_sec,
            ctx.timeline.aspect_ratio,
            out,
            self.settings.blender_path,
        )

    async def visual(self, clip: Clip, ctx: TaskContext, condition_dir: Optional[Path]) -> Optional[Path]:
        from workers import blender_3d_worker, visual_worker

        stem = ctx.out_dir / f"{clip.id}_{uuid.uuid4().hex[:6]}"
        if clip.type == "ai_image":
            media = await visual_worker.generate_image(
                clip.prompt, ctx.timeline.aspect_ratio, stem, self.settings.comfyui_url,
                self.settings.comfy_image_workflow, self.settings.cloud_provider, model=self.model("image"),
                overrides=clip.gen_overrides,
            )
        else:
            condition = blender_3d_worker.middle_frame(condition_dir) if condition_dir else None
            media = await visual_worker.generate_video(
                clip.prompt, clip.duration_sec, ctx.timeline.aspect_ratio, stem, self.settings.comfyui_url,
                self.settings.comfy_video_workflow, condition, self.settings.cloud_provider,
                options=visual_worker.video_options_from_settings(self.settings, self.profile),
                overrides=clip.gen_overrides,
            )
            if media.variant:
                ctx.timing_key = f"visual:{media.variant}"
        ctx.used_seed = media.seed
        return await self._upscale(clip, ctx, media.path)

    async def _upscale(self, clip: Clip, ctx: TaskContext, generated: Path) -> Path:
        """Upscale a generated AI clip to the export resolution with the chosen ComfyUI upscale model (Prompt B9).

        Only when the upscale model of the profile runs in ComfyUI and the clip does not already cover the export
        frame; otherwise (FFmpeg scaler chosen, model file not installed, any failure) the generated file is used as
        is and the exporter scales it with Lanczos + a mild sharpen. The generated file is kept in
        ``ctx.original_path``."""
        from renderer.ffmpeg_compiler import output_size
        from workers import visual_worker
        from workers.base import probe_video_size

        model = self.model("upscale")
        if visual_worker.upscale_model_file(model) is None:
            return generated
        target = visual_worker.upscale_target(
            probe_video_size(generated, self.ffprobe),
            output_size(ctx.timeline.aspect_ratio, ctx.timeline.export_settings.resolution),
        )
        if target is None:
            return generated
        started = _now()
        try:
            upscaled = await visual_worker.upscale_media(
                generated, generated.with_name(f"{generated.stem}_up"), self.settings.comfyui_url,
                model, target, clip.type != "ai_image",  # type: ignore[arg-type]
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - a failed upscale must not fail the clip; the exporter still scales it
            log.warning("Upscale of %s failed (%s: %s); using the generated size", clip.id, type(exc).__name__, exc)
            return generated
        if upscaled is None:
            return generated
        log.info("Upscaled %s to %dx%d in %.1fs", clip.id, target[0], target[1], _now() - started)
        ctx.original_path = generated
        return upscaled

    async def thumbnail(self, ctx: TaskContext) -> Optional[Path]:
        from workers import visual_worker

        stem = ctx.out_dir / f"thumbnail_{uuid.uuid4().hex[:6]}"
        if getattr(self.settings, "thumbnail_source", "frame") != "flux":
            source = thumbnail_source_media(ctx.timeline)
            ffmpeg = resolve_ffmpeg(self.settings.ffmpeg_path).path
            if source is not None and ffmpeg:
                from core.proc import to_thread_cancellable

                media = await to_thread_cancellable(
                    visual_worker.extract_thumbnail_frame, ffmpeg, source, ctx.timeline.aspect_ratio, stem
                )
                return media.path
            log.info("No rendered video/image to take a thumbnail frame from; using the Flux workflow")
        media = await visual_worker.generate_image(
            ctx.timeline.thumbnail.prompt, ctx.timeline.aspect_ratio, stem, self.settings.comfyui_url,
            self.settings.comfy_image_workflow, self.settings.cloud_provider, model=self.model("image"),
        )
        return media.path

    async def release(self, lane: Lane, device: str) -> None:
        if lane == "audio":
            from workers import audio_client

            # Single lane: stop the worker so the next stage gets every byte back (CUDA context included).
            # Multi lane: audio has its own device, so keep the models loaded for the next job.
            if not self.keep_audio_warm:
                await asyncio.to_thread(audio_client.shutdown_all)
        else:
            from workers import visual_worker

            await visual_worker.free_comfy_memory(self.settings.comfyui_url)
        free_device_memory(device)


def thumbnail_source_media(timeline: Timeline) -> Optional[Path]:
    """The clip a frame thumbnail is taken from: the first generated video on the main track (the opening
    shot, which is usually the hook), else any video, else any still image that exists on disk."""
    candidates = [c for c in timeline.tracks.video_main + timeline.tracks.b_roll if c.source_path]
    ranked = sorted(candidates, key=lambda c: (c.type != "ai_video", "video" not in c.type, c.start_sec))
    for clip in ranked:
        path = paths.resolve_media_path(clip.source_path)
        if path is not None and path.is_file():
            return path
    return None


async def unload_ollama_model(settings: AppSettings) -> bool:
    """Ask Ollama to drop the plan-writer model from VRAM now (``keep_alive: 0``) instead of after its 5 min idle
    timeout, so a small GPU has room for the video model. Best effort; True when Ollama confirmed."""
    if getattr(settings, "llm_provider", "ollama") != "ollama":
        return False
    import httpx

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            res = await client.post(f"{settings.ollama_url.rstrip('/')}/api/generate",
                                    json={"model": settings.ollama_model, "keep_alive": 0})
        return res.status_code == 200
    except httpx.HTTPError as exc:
        log.info("Could not ask Ollama to unload %s: %s", settings.ollama_model, exc)
        return False


# Settings that name an audio model directly (they win over the catalog choice / tier default).
_AUDIO_MODEL_SETTINGS = {"music": "musicgen_model", "sfx": "audiogen_model"}


def engine_model(task: str, settings: AppSettings, profile: Callable[[], dict[str, Any]]) -> Optional[str]:
    """Name the audio worker loads for ``task`` (music, sfx, captions): an explicit ``musicgen_model`` /
    ``audiogen_model`` setting, else the chosen catalog model's ``engine_model`` (tier default when unset).
    ``profile`` is called only when needed (it may probe the GPUs)."""
    explicit = getattr(settings, _AUDIO_MODEL_SETTINGS.get(task, ""), None)
    if explicit:
        return explicit
    from .model_catalog import find_model

    model = find_model(profile()["models"][task]["id"], settings)
    return model.get("engine_model") if model else None


def audio_prewarm_groups(timeline: Timeline, settings: AppSettings,
                         profile: Optional[dict[str, Any]] = None) -> dict[Optional[str], list[dict[str, Any]]]:
    """What the audio stage of ``timeline`` will load, grouped by worker Python (None = the backend's own).

    Mirrors :meth:`LocalWorkers.audio` / :meth:`LocalWorkers.transcribe`: narration (one entry per voice)
    and Whisper (when narration has captions) run in the backend's worker; music and SFX in the
    ``audiocraft_python`` one. Only clips that still need generating count.
    """
    groups: dict[Optional[str], list[dict[str, Any]]] = {}
    tracks = dict(timeline.tracks.by_name())
    cached: dict[str, Any] = {"profile": profile}

    def get_profile() -> dict[str, Any]:
        if cached["profile"] is None:
            from .model_catalog import profile_for_settings

            cached["profile"] = profile_for_settings(settings)
        return cached["profile"]

    pending = {name: [c for c in clips if c.status != "ready"] for name, clips in tracks.items()}

    def add(python: Optional[str], item: dict[str, Any]) -> None:
        bucket = groups.setdefault(python, [])
        if item not in bucket:
            bucket.append(item)

    for clip in pending.get("voiceover", []):
        if clip.type == "tts":
            add(None, {"kind": "speech", "voice": clip.prompt or "af_heart"})
    has_tts = any(c.type == "tts" for c in pending.get("voiceover", []))
    if has_tts and any(c.type == "caption" for c in tracks.get("overlay_text", [])):
        add(None, {"kind": "transcribe", "model": engine_model("captions", settings, get_profile)})
    ac = settings.audiocraft_python or None
    if any(c.type == "music" for c in pending.get("music", [])):
        add(ac, {"kind": "music", "model": engine_model("music", settings, get_profile)})
    if any(c.type == "sfx" for c in pending.get("sfx", [])):
        add(ac, {"kind": "sfx", "model": engine_model("sfx", settings, get_profile)})
    return groups


MOCK_SIZES = {"16:9": (640, 360), "9:16": (360, 640), "1:1": (480, 480)}
# Calm colour pairs for the placeholder clips (one per clip, picked from its id), so a mock render looks like
# a rough storyboard instead of a test pattern.
MOCK_PALETTES = (("0x1f3a8a", "0x0e7490"), ("0x5b21b6", "0x9d174d"), ("0x065f46", "0x1e40af"), ("0x92400e", "0x7c2d12"),
                 ("0x1e3a5f", "0x3b0764"))


def mock_palette(clip_id: str) -> tuple[str, str]:
    return MOCK_PALETTES[sum(ord(c) for c in clip_id) % len(MOCK_PALETTES)]


class MockWorkers:
    """No inference. With ffmpeg available, writes placeholder media so preview/export work end-to-end."""

    def __init__(self, ffmpeg_path: Optional[str], delay_sec: float, fps: int = 24) -> None:
        self.ffmpeg = ffmpeg_path
        self.delay = delay_sec
        self.fps = fps

    async def _ffmpeg(self, args: list[str], out: Path) -> Optional[Path]:
        if not self.ffmpeg:
            return None
        out.parent.mkdir(parents=True, exist_ok=True)
        cmd = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *args, str(out)]
        from core.proc import run_process, to_thread_cancellable

        proc = await to_thread_cancellable(run_process, cmd, timeout=120)
        if proc.returncode != 0:
            log.warning("Mock placeholder failed: %s", proc.stderr[-300:])
            return None
        return out

    async def audio(self, clip: Clip, ctx: TaskContext) -> tuple[Optional[Path], Optional[float]]:
        await asyncio.sleep(self.delay)
        dur = f"{clip.duration_sec:.3f}"
        source = {
            "tts": f"sine=frequency=220:duration={dur},volume=0.15",
            "music": f"sine=frequency=330:duration={dur},volume=0.08",
            "sfx": f"anoisesrc=d={dur}:a=0.05",
        }.get(clip.type, f"anullsrc=r=44100:cl=mono,atrim=0:{dur}")
        out = await self._ffmpeg(["-f", "lavfi", "-i", source, "-ar", "44100", "-c:a", "pcm_s16le"],
                                 ctx.out_dir / f"{clip.id}_mock.wav")
        return out, clip.duration_sec if out else None

    async def transcribe(self, vo: Clip, audio_path: Optional[Path], ctx: TaskContext) -> list[dict[str, Any]]:
        from workers.audio_worker import even_word_timings

        await asyncio.sleep(self.delay)
        return list(even_word_timings(vo.text or "", vo.duration_sec))

    async def passes(self, clip: Clip, kind: Literal["3d", "sim"], ctx: TaskContext) -> Optional[Path]:
        await asyncio.sleep(self.delay)
        return None

    async def visual(self, clip: Clip, ctx: TaskContext, condition_dir: Optional[Path]) -> Optional[Path]:
        await asyncio.sleep(self.delay)
        w, h = MOCK_SIZES.get(ctx.timeline.aspect_ratio, MOCK_SIZES["16:9"])
        if clip.type == "ai_image":
            return await self._ffmpeg(["-f", "lavfi", "-i", f"testsrc2=s={w}x{h}", "-frames:v", "1"],
                                      ctx.out_dir / f"{clip.id}_mock.png")
        out = ctx.out_dir / f"{clip.id}_mock.mp4"
        c0, c1 = mock_palette(clip.id)
        encode = ["-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast"]
        # A slowly moving gradient. The `gradients` filter needs FFmpeg 5.1+; older builds get the test pattern.
        made = await self._ffmpeg(
            ["-f", "lavfi", "-i", f"gradients=s={w}x{h}:r={self.fps}:d={clip.duration_sec:.3f}:c0={c0}:c1={c1}:speed=0.03", *encode], out)
        if made is not None:
            return made
        return await self._ffmpeg(
            ["-f", "lavfi", "-i", f"testsrc2=s={w}x{h}:r={self.fps}:d={clip.duration_sec:.3f}", *encode], out)

    async def thumbnail(self, ctx: TaskContext) -> Optional[Path]:
        await asyncio.sleep(self.delay)
        w, h = MOCK_SIZES.get(ctx.timeline.aspect_ratio, MOCK_SIZES["16:9"])
        return await self._ffmpeg(["-f", "lavfi", "-i", f"testsrc2=s={w}x{h}", "-frames:v", "1"],
                                  ctx.out_dir / "thumbnail_mock.png")

    async def release(self, lane: Lane, device: str) -> None:
        free_device_memory(device)


# =========================================================================== captions
def retime_captions(timeline: Timeline, vo: Clip, words: list[dict[str, Any]], replace_ids: list[str]) -> list[str]:
    """Replace the given caption clips with word-timed captions for ``vo``. Returns the new clip ids."""
    from workers.audio_worker import chunk_words

    old = [c for c in timeline.tracks.overlay_text if c.id in set(replace_ids)]
    template = old[0] if old else None
    offset = vo.start_sec - vo.source_in_sec
    window_start, window_end = vo.source_in_sec, vo.source_in_sec + vo.duration_sec
    in_window = [w for w in words if w["end"] > window_start and w["start"] < window_end]
    new_clips: list[Clip] = []
    for n, (text, start, end) in enumerate(chunk_words(in_window)):  # type: ignore[arg-type]
        t0 = max(vo.start_sec, start + offset)
        t1 = min(vo.end_sec, max(end + offset, t0 + 0.2))
        new_clips.append(
            Clip(
                id=f"cap_{vo.id}_{n:02d}",
                type="caption",
                start_sec=round(t0, 3),
                duration_sec=round(max(0.1, t1 - t0), 3),
                text=text,
                status="ready",
                transform=template.transform.model_copy() if template else Transform(),
            )
        )
    keep = [c for c in timeline.tracks.overlay_text if c.id not in set(replace_ids)]
    timeline.tracks.overlay_text = sorted(keep + new_clips, key=lambda c: c.start_sec)
    return [c.id for c in new_clips]


# =========================================================================== scheduler
def _mock_delay() -> float:
    try:
        return float(os.environ.get("OPENAUTEUR_MOCK_DELAY", "0.25"))
    except ValueError:
        return 0.25


class GPUScheduler:
    def __init__(
        self,
        mock_mode: bool = True,
        gpu_config: dict[str, Any] | None = None,
        settings: AppSettings | None = None,
        workers: Workers | None = None,
        compute: dict[str, Any] | None = None,
    ) -> None:
        self.mock_mode = mock_mode
        self.settings = settings or load_settings()
        self.compute = compute or detect_compute_backend()
        self.mode, self.visual_device, self.audio_device = resolve_render_lanes(gpu_config, self.compute)
        self.history = TimingHistory(mock=mock_mode)
        self.last_timings: dict[str, float] = {}
        if workers is not None:
            self.workers: Workers = workers
        elif mock_mode:
            self.workers = MockWorkers(resolve_ffmpeg(self.settings.ffmpeg_path).path, _mock_delay())
        else:
            from .model_catalog import build_profile

            self.workers = LocalWorkers(self.settings, build_profile(self.settings, self.compute))
            self.workers.keep_audio_warm = self.mode == "multi"

    # ------------------------------------------------------------------ public
    async def run_timeline(
        self, timeline: dict[str, Any], emit: Emit, clip_ids: Optional[list[str]] = None
    ) -> dict[str, Any]:
        tl = Timeline.model_validate(timeline)
        tasks = build_dag(tl, clip_ids)
        if self.mode == "single" and getattr(self.settings, "single_lane_audio", "after_visual") == "after_visual":
            tasks.sort(key=lambda t: VISUAL_FIRST_ORDER.index(t.stage))  # stable: deps still come first
        if isinstance(self.workers, MockWorkers):
            self.workers.fps = tl.fps
        out_dir = paths.MEDIA_ROOT / tl.project_id / "generated"
        out_dir.mkdir(parents=True, exist_ok=True)
        state = _RunState(tl, emit, len(tasks), out_dir, history=self.history)
        for task in tasks:
            state.plan(task, *self._timing_key(task, tl))

        await emit({
            "stage": "queued", "status": "running", "progress": 0.0, "eta_sec": state.eta(),
            "message": f"{len(tasks)} task(s) · {self.mode} mode · visual: {device_label(self.visual_device, self.compute)} · "
                       f"audio: {device_label(self.audio_device, self.compute)}{' · mock' if self.mock_mode else ''}",
        })
        for task in tasks:
            for cid in self._clip_ids(task, tl):
                self._set_status(tl, cid, "queued")
        profile = getattr(self.workers, "_profile", None)
        if profile and profile.get("unload_llm_before_render") and self.mode == "single":
            await unload_ollama_model(self.settings)

        if self.mode == "multi":
            audio = [t for t in tasks if t.lane == "audio"]
            visual = [t for t in tasks if t.lane == "visual"]
            await asyncio.gather(self._run_lane(audio, self.audio_device, state), self._run_lane(visual, self.visual_device, state))
        else:
            await self._run_lane(tasks, self.visual_device, state)
        self.last_timings = state.stage_totals()
        self.history.save()
        if self.last_timings:
            log.info("Render stage timings: %s", ", ".join(f"{k} {v:.1f}s" for k, v in self.last_timings.items()))
        return tl.model_dump(mode="json")

    def _timing_key(self, task: Task, tl: Timeline) -> tuple[str, Optional[float]]:
        """History key for ``task`` and its clip length (for per-clip-second stages)."""
        found = tl.find_clip(task.clip_id) if task.clip_id else None
        clip_sec = found[1].duration_sec if found else None
        if task.stage == "visual":
            if found and found[1].type == "ai_image":
                return "image", None
            if self.settings.comfy_video_workflow:
                return "visual:custom", clip_sec
            preset = getattr(self.settings, 'video_preset', 'quality')
            profile = getattr(self.workers, "_profile", None)
            model_id = profile["models"]["video"]["id"] if profile else None
            if model_id and model_id != "wan21_1_3b":  # same key as the variant visual_worker reports
                return f"visual:{model_id}:{preset}", clip_sec
            return f"visual:{preset}", clip_sec
        if task.stage == "thumbnail":
            return f"thumbnail:{getattr(self.settings, 'thumbnail_source', 'frame')}", None
        return task.stage, clip_sec

    # ------------------------------------------------------------------ internals
    async def _run_lane(self, tasks: list[Task], device: str, state: "_RunState") -> None:
        previous: Optional[Stage] = None
        for task in tasks:
            if previous is not None and task.stage != previous:
                # Explicit memory hand-off between stages (single-GPU / unified memory safety).
                await self.workers.release("audio" if previous in AUDIO_STAGES else "visual", device)
            previous = task.stage
            await self._run_task(task, device, state)
        if previous is not None:
            await self.workers.release("audio" if previous in AUDIO_STAGES else "visual", device)

    def _clip_ids(self, task: Task, tl: Timeline) -> list[str]:
        if task.stage == "captions":
            return list(task.covers)
        if task.stage in ("3d", "sim"):
            return []  # the visual task owns the clip status
        return [task.clip_id] if task.clip_id else []

    @staticmethod
    def _set_status(tl: Timeline, clip_id: str, status: str) -> None:
        found = tl.find_clip(clip_id)
        if found:
            found[1].status = status  # type: ignore[assignment]

    async def _run_task(self, task: Task, device: str, state: "_RunState") -> None:
        tl = state.timeline
        failed_dep = next((d for d in task.deps if d in state.failed), None)
        if failed_dep is None and state.stop_reason and task.stage in ("visual", "thumbnail"):
            failed_dep = "the render stopped"  # the same video error twice: don't spend hours on more failures
        clip_ids = self._clip_ids(task, tl)
        base = {"stage": task.stage, "task_id": task.id, "clip_id": task.clip_id if task.stage != "captions" else None,
                "device": device}
        if failed_dep:
            state.failed.add(task.id)
            for cid in clip_ids:
                self._set_status(tl, cid, "failed")
            await state.finish(task, {**base, "status": "failed", "message": f"Skipped: {failed_dep} failed"})
            return

        for cid in clip_ids:
            self._set_status(tl, cid, "generating")
        state.start(task)
        await state.emit({**base, "status": "running", "progress": state.progress(), "eta_sec": state.eta(),
                          "message": self._describe(task, tl)})
        ctx = TaskContext(tl, device, state.out_dir, state.pass_dirs)
        token = None
        if task.stage in ("visual", "thumbnail"):
            from workers import visual_worker

            token = visual_worker.progress_callback.set(self._step_reporter(task, tl, base, state))

            async def notice(text: str) -> None:
                if text not in state.notices:  # once per render, not once per clip
                    state.notices.append(text)
                    await state.emit({**base, "status": "running", "progress": state.progress(), "notice": text,
                                      "message": text})

            notice_token = visual_worker.notice_callback.set(notice)
        try:
            await self._execute(task, ctx, state)
        except SoundNotInstalled as exc:
            for cid in clip_ids:
                self._set_status(tl, cid, "planned")
            await state.finish(task, {**base, "status": "completed", "skipped": True, "message": str(exc)})
            return
        except Exception as exc:  # noqa: BLE001 - one failed clip must not stop the render
            log.exception("Task %s failed", task.id)
            state.failed.add(task.id)
            for cid in self._clip_ids(task, tl):
                self._set_status(tl, cid, "failed")
            if task.stage == "thumbnail":
                tl.thumbnail.status = "failed"
            message = f"{type(exc).__name__}: {exc}"[:500]
            await state.finish(task, {**base, "status": "failed", "message": message})
            if task.stage == "visual" and state.note_visual_failure(message):
                await state.emit({**base, "status": "failed", "progress": state.progress(),
                                  "message": f"Render stopped: the same error on {state.STOP_AFTER} video clips in a row "
                                             f"({message[:200]}). Fix it, then regenerate the red clips.",
                                  "stopped": True})
            return
        finally:
            if token is not None:
                from workers import visual_worker

                visual_worker.progress_callback.reset(token)
                visual_worker.notice_callback.reset(notice_token)
        if ctx.timing_key:
            state.rekey(task, ctx.timing_key)
        if task.stage == "visual":
            state.visual_failures.clear()
        await state.finish(task, {**base, "status": "completed", "message": f"{task.id} done",
                                  "result": self._clip_result(task, tl)}, record=True)

    @staticmethod
    def _clip_result(task: Task, tl: Timeline) -> Optional[dict[str, Any]]:
        """The finished clip's media, so the editor can play it before the whole job ends."""
        if task.stage not in ("audio", "visual") or not task.clip_id:
            return None
        found = tl.find_clip(task.clip_id)
        if not found or not found[1].source_path:
            return None
        clip = found[1]
        return {"clip": {"id": clip.id, "source_path": clip.source_path, "source_in_sec": clip.source_in_sec,
                         "duration_sec": clip.duration_sec, "source_original_path": clip.source_original_path}}

    def _step_reporter(self, task: Task, tl: Timeline, base: dict[str, Any], state: "_RunState") -> Callable[[int, int], Awaitable[None]]:
        """Sampler steps from ComfyUI -> a running event ("clip 2/5 · step 12/30"), at most every 1.5 s."""
        visual_ids = [t for t, (_k, _c, _l, stage) in state.planned.items() if stage in ("visual", "thumbnail")]
        position = f"clip {visual_ids.index(task.id) + 1}/{len(visual_ids)} · " if task.id in visual_ids else ""
        describe = self._describe(task, tl)
        last = [0.0]

        async def report(step: int, total: int) -> None:
            state.set_partial(task.id, step / total if total else 0.0)
            now = _now()
            if now - last[0] < 1.5 and step < total:
                return
            last[0] = now
            await state.emit({**base, "status": "running", "progress": state.progress(), "eta_sec": state.eta(),
                              "eta_source": "history" if state.from_history else "default",
                              "message": f"{position}step {step}/{total} · {describe}"[:200]})

        return report

    def _describe(self, task: Task, tl: Timeline) -> str:
        found = tl.find_clip(task.clip_id) if task.clip_id else None
        label = (found[1].text or found[1].prompt) if found else tl.thumbnail.prompt
        return f"{task.stage}: {label}"[:200]

    async def _execute(self, task: Task, ctx: TaskContext, state: "_RunState") -> None:
        tl = ctx.timeline
        if task.stage == "thumbnail":
            tl.thumbnail.status = "generating"
            path = await self.workers.thumbnail(ctx)
            tl.thumbnail.source_path = paths.relative_media_path(path) if path else tl.thumbnail.source_path
            tl.thumbnail.status = "ready"
            return

        if task.stage == "captions":
            if task.clip_id is None:  # static captions without narration: nothing to time
                for cid in task.covers:
                    self._set_status(tl, cid, "ready")
                return
            found = tl.find_clip(task.clip_id)
            if not found:
                raise LookupError(f"voiceover clip {task.clip_id} vanished")
            vo = found[1]
            audio_path = paths.resolve_media_path(vo.source_path) if vo.source_path else None
            words = await self.workers.transcribe(vo, audio_path, ctx)
            if words:
                retime_captions(tl, vo, words, task.covers)
            else:
                for cid in task.covers:
                    self._set_status(tl, cid, "ready")
            return

        found = tl.find_clip(task.clip_id or "")
        if not found:
            raise LookupError(f"clip {task.clip_id} not in timeline")
        clip = found[1]

        if task.stage == "audio":
            path, duration = await self.workers.audio(clip, ctx)
            if path:
                clip.source_path = paths.relative_media_path(path)
                clip.source_in_sec = 0.0
                if clip.type == "tts" and duration:
                    clip.duration_sec = round(duration, 3)  # narration length is authoritative
            clip.status = "ready"
        elif task.stage in ("3d", "sim"):
            pass_dir = await self.workers.passes(clip, task.stage, ctx)  # type: ignore[arg-type]
            if pass_dir:
                state.pass_dirs[clip.id] = pass_dir
        else:  # visual
            path = await self.workers.visual(clip, ctx, state.pass_dirs.get(clip.id))
            if path:
                clip.source_path = paths.relative_media_path(path)
                clip.source_in_sec = 0.0
                # Upscaled: keep the generated file so it can be upscaled again at another size.
                clip.source_original_path = paths.relative_media_path(ctx.original_path) if ctx.original_path else None
            if ctx.used_seed is not None and clip.gen_overrides is not None:
                # Pro mode: keep the seed that produced this result so it can be reproduced (clear it in the
                # Inspector for a new random one). Clips without overrides stay random on every regenerate.
                clip.gen_overrides = clip.gen_overrides.model_copy(update={"seed": ctx.used_seed})
            clip.status = "ready"


@dataclass
class _RunState:
    timeline: Timeline
    emit: Emit
    total: int
    out_dir: Path
    done: int = 0
    failed: set[str] = field(default_factory=set)
    pass_dirs: dict[str, Path] = field(default_factory=dict)
    history: Optional[TimingHistory] = None
    # task id -> (history key, clip seconds, lane); start times; finished task ids; stage -> seconds
    planned: dict[str, tuple[str, Optional[float], str, str]] = field(default_factory=dict)
    started: dict[str, float] = field(default_factory=dict)
    finished: set[str] = field(default_factory=set)
    totals: dict[str, float] = field(default_factory=dict)
    from_history: bool = True
    # finished without error: the bar counts only these, so failures never push it towards 100 %
    succeeded: int = 0
    # causes of the latest video failures in a row; the same one STOP_AFTER times stops the remaining video clips
    visual_failures: list[str] = field(default_factory=list)
    stop_reason: Optional[str] = None
    STOP_AFTER = 2
    # things the user should know about this render (each shown once), e.g. the fast preset falling back
    notices: list[str] = field(default_factory=list)
    # task id -> fraction done of a running task (ComfyUI sampler steps), so the bar moves inside a long clip
    partial: dict[str, float] = field(default_factory=dict)
    # task id -> (time, fraction) of its first reported step: the model load before it is not "step time"
    partial_start: dict[str, tuple[float, float]] = field(default_factory=dict)

    def progress(self) -> float:
        running = sum(f for t, f in self.partial.items() if t not in self.finished)
        return min(1.0, (self.succeeded + running) / max(self.total, 1))

    def note_visual_failure(self, message: str) -> bool:
        """Record a failed video clip; True (once) when the last STOP_AFTER failures had the same cause."""
        key = re.sub(r"\d+", "#", message)[:160]  # node ids, sizes and seeds differ between clips
        self.visual_failures.append(key)
        recent = self.visual_failures[-self.STOP_AFTER:]
        if self.stop_reason is None and len(recent) == self.STOP_AFTER and len(set(recent)) == 1:
            self.stop_reason = message
            return True
        return False

    def set_partial(self, task_id: str, fraction: float) -> None:
        # Monotonic and below 1: a second sampler (Wan 2.2 experts) or the VAE decode still follows the last step.
        self.partial_start.setdefault(task_id, (_now(), min(fraction, 0.95)))
        self.partial[task_id] = max(self.partial.get(task_id, 0.0), min(fraction, 0.95))

    # ------------------------------------------------------------------ timings / ETA
    def plan(self, task: Task, key: str, clip_sec: Optional[float]) -> None:
        self.planned[task.id] = (key, clip_sec, task.lane, task.stage)

    def rekey(self, task: Task, key: str) -> None:
        _old, clip_sec, lane, stage = self.planned[task.id]
        self.planned[task.id] = (key, clip_sec, lane, stage)

    def start(self, task: Task) -> None:
        self.started[task.id] = _now()

    def eta(self) -> Optional[float]:
        """Seconds until the job is done: each lane's remaining estimates (minus time already spent on its
        running task); lanes run in parallel in multi mode, so the slowest lane decides."""
        if self.history is None:
            return None
        lanes: dict[str, float] = {}
        now = _now()
        uses_defaults = False
        for task_id, (key, clip_sec, lane, stage) in self.planned.items():
            if task_id in self.finished:
                continue
            est, known = self.history.estimate(key, stage, clip_sec)
            uses_defaults |= not known
            if task_id in self.started:
                spent = now - self.started[task_id]
                frac = self.partial.get(task_id, 0.0)
                t0, f0 = self.partial_start.get(task_id, (now, frac))
                if frac - f0 >= 0.05:
                    # Measured on this run (steps since the first one): far better than a default guess on a
                    # first render, e.g. a new Mac. Plus ~5 % for the VAE decode after the last step.
                    est = (now - t0) * (1 - frac) / (frac - f0) * 1.05
                else:
                    est = max(est - spent, 0.0)
            lanes[lane] = lanes.get(lane, 0.0) + est
        self.from_history = not uses_defaults
        return round(max(lanes.values()), 1) if lanes else 0.0

    def stage_totals(self) -> dict[str, float]:
        return {k: round(v, 2) for k, v in self.totals.items()}

    async def finish(self, task: Task, event: dict[str, Any], record: bool = False) -> None:
        self.done += 1
        if event.get("status") == "completed":
            self.succeeded += 1
        self.finished.add(task.id)
        elapsed = None
        if task.id in self.started:
            elapsed = _now() - self.started[task.id]
            self.totals[task.stage] = self.totals.get(task.stage, 0.0) + elapsed
            key, clip_sec, _lane, stage = self.planned.get(task.id, (task.stage, None, task.lane, task.stage))
            if record and self.history is not None:
                self.history.record(key, stage, elapsed, clip_sec)
        eta = self.eta()
        await self.emit({**event, "progress": self.progress(),
                         "elapsed_sec": round(elapsed, 2) if elapsed is not None else None,
                         "eta_sec": eta, "eta_source": "history" if self.from_history else "default",
                         "stage_timings": self.stage_totals()})


def _now() -> float:
    return time.monotonic()
