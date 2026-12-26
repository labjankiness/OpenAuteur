"""ComfyUI visual worker: text/image-to-video (Wan 2.1 / LTX) and thumbnails (Flux).

Workflows are ComfyUI graphs exported with *Save (API Format)*. String values may contain
placeholders that are filled per request:

``{{PROMPT}} {{NEGATIVE}} {{SEED}} {{WIDTH}} {{HEIGHT}} {{LENGTH}} {{FPS}} {{FILENAME_PREFIX}} {{CONDITION_IMAGE}}``
``{{STEPS}} {{CFG}} {{LORA}} {{LORA_STRENGTH}}`` (video sampler settings, see :class:`VideoOptions`)

A value that is exactly one placeholder is replaced with the typed value (int stays int).
Bundled defaults live in ``comfy_workflows/``; point ``comfy_video_workflow`` /
``comfy_image_workflow`` in Settings at your own exports to use LTX, other Wan sizes, ControlNets, etc.
If ComfyUI is unreachable and ``cloud_provider`` is set, the cloud adapter is used instead.

Video presets (``video_preset`` setting): **quality** is the default (safe to monetise); **fast** (opt-in) loads a step-distillation LoRA for Wan 2.1 1.3B
(CausVid) and samples ~8 steps at cfg 1 (one model pass per step instead of two); **quality** is the
original 30-step, cfg 6 graph. If the LoRA file is missing from ComfyUI, fast falls back to quality.
Thumbnails come from a frame of the rendered video by default (:func:`extract_thumbnail_frame`);
Flux is opt-in (``thumbnail_source: "flux"``).

Per-task model choice (Prompt B10): :class:`VideoOptions` / :func:`generate_image` take a model entry from
``shared/model_catalog.json`` (see :mod:`core.model_catalog`). The entry names the bundled graph per preset, its
sampler defaults, fps, frame step and size multiple, so LTX-Video, Wan 2.2 5B or a 14B model run without a custom
workflow. ``None`` keeps the Wan 2.1 1.3B behaviour described above.
"""

from __future__ import annotations

import asyncio
import contextvars
import copy
import dataclasses
import json
import logging
import threading
import math
import os
import random
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

import httpx

from providers import get_provider

from .base import GeneratedMedia, WorkerUnavailable

log = logging.getLogger(__name__)

WORKFLOW_DIR = Path(__file__).resolve().parent / "comfy_workflows"
DEFAULT_VIDEO_WORKFLOW = WORKFLOW_DIR / "wan21_t2v_api.json"  # "quality" preset
FAST_VIDEO_WORKFLOW = WORKFLOW_DIR / "wan21_t2v_fast_api.json"  # "fast" preset (step-distillation LoRA)
FAST_VIDEO_LORA = "Wan21_CausVid_bidirect2_T2V_1_3B_lora_rank32.safetensors"
DEFAULT_IMAGE_WORKFLOW = WORKFLOW_DIR / "flux_schnell_t2i_api.json"
NEGATIVE_PROMPT = (
    "blurry, low quality, distorted, watermark, text, letters, words, writing, captions, subtitles, signage, logo, "
    "jpeg artifacts, deformed"
)
VIDEO_FPS = 16  # Wan 2.1 native frame rate
VIDEO_SIZES = {"16:9": (832, 480), "9:16": (480, 832), "1:1": (624, 624)}
# Wan needs sides divisible by 16. 1.3B is trained at 480p: 360p is a draft size, 720p is slow and softer.
VIDEO_RESOLUTIONS = {
    "360p": {"16:9": (640, 352), "9:16": (352, 640), "1:1": (480, 480)},
    "480p": VIDEO_SIZES,
    "720p": {"16:9": (1280, 720), "9:16": (720, 1280), "1:1": (960, 960)},
}
IMAGE_SIZES = {"16:9": (1280, 720), "9:16": (720, 1280), "1:1": (1024, 1024)}
VIDEO_EXTS = {".mp4", ".webm", ".mov", ".mkv", ".gif", ".webp"}
# Placeholders filled with the name ComfyUI gives an uploaded input file (video condition image / upscale source)
INPUT_FILE_KEYS = ("CONDITION_IMAGE", "INPUT_FILE")


# Set by the scheduler around a visual task: called with (step, total steps) while ComfyUI samples.
ProgressCallback = Callable[[int, int], Awaitable[None]]
progress_callback: contextvars.ContextVar[Optional[ProgressCallback]] = contextvars.ContextVar(
    "comfyui_progress", default=None)

# Set by the scheduler: tells the user something that changes the render (shown once per render), e.g. the fast
# preset falling back to the slower quality steps.
NoticeCallback = Callable[[str], Awaitable[None]]
notice_callback: contextvars.ContextVar[Optional[NoticeCallback]] = contextvars.ContextVar("render_notice", default=None)

FAST_FALLBACK_NOTE = (
    "Fast preset needs the CausVid LoRA, which isn't installed (it is non-commercial, so the starter pack only adds it "
    "if you opt in). Using the Quality preset instead: about 30 steps per clip, roughly 4x slower. Add CausVid in "
    "Setup check -> starter pack (optional), or choose Quality in Settings to make this the expected speed."
)


async def _notice(text: str) -> None:
    callback = notice_callback.get()
    if callback is not None:
        try:
            await callback(text)
        except Exception:  # noqa: BLE001 - a notice must never fail a clip
            log.debug("render notice failed", exc_info=True)


# One ComfyUI prompt (one clip) may run this long before the render gives up.
CLIP_TIMEOUT_SEC = float(os.environ.get("OPENAUTEUR_CLIP_TIMEOUT_SEC") or 6 * 3600)


# --------------------------------------------------------------------------- video presets
@dataclass(frozen=True)
class VideoOptions:
    """Sampler settings for one video clip. ``None`` fields take the preset's default."""

    preset: str = "fast"  # "fast" | "quality"
    steps: Optional[int] = None
    cfg: Optional[float] = None
    resolution: Optional[str] = None  # "360p" | "480p" | "720p"
    lora: str = FAST_VIDEO_LORA
    lora_strength: float = 0.95
    model: Optional[dict[str, Any]] = None  # catalog entry (core.model_catalog); None = Wan 2.1 1.3B


DEFAULT_VIDEO_MODEL_ID = "wan21_1_3b"


PRESET_DEFAULTS = {"fast": {"steps": 8, "cfg": 1.0}, "quality": {"steps": 30, "cfg": 6.0}}


def video_options_from_settings(settings: Any, profile: Optional[dict[str, Any]] = None) -> VideoOptions:
    """Build :class:`VideoOptions` from ``AppSettings`` (missing attributes use defaults).

    ``profile`` (:func:`core.model_catalog.build_profile`) supplies the chosen video model and the tier's
    resolution; an explicit ``video_resolution`` setting still wins."""
    from core.model_catalog import find_model

    preset = getattr(settings, "video_preset", None) or "quality"
    model = find_model(profile["models"]["video"]["id"], settings) if profile else None
    return VideoOptions(
        preset=preset if preset in PRESET_DEFAULTS else "fast",
        steps=getattr(settings, "video_steps", None),
        cfg=getattr(settings, "video_cfg", None),
        resolution=getattr(settings, "video_resolution", None) or (profile or {}).get("video_resolution"),
        lora=getattr(settings, "video_fast_lora", None) or FAST_VIDEO_LORA,
        lora_strength=float(getattr(settings, "video_fast_lora_strength", None) or 0.95),
        model=model,
    )


def _round_to(value: int, multiple: int) -> int:
    return max(multiple, int(round(value / multiple)) * multiple)


def video_size(aspect_ratio: str, resolution: Optional[str], multiple: int = 16) -> tuple[int, int]:
    """Frame size for an aspect ratio and resolution, rounded to the model's size multiple (Wan 2.1: 16;
    LTX-Video and Wan 2.2 5B: 32)."""
    table = VIDEO_RESOLUTIONS.get(resolution or "480p", VIDEO_SIZES)
    width, height = table.get(aspect_ratio, table["16:9"])
    return _round_to(width, multiple), _round_to(height, multiple)


def is_default_video_model(model: Optional[dict[str, Any]]) -> bool:
    return model is None or model.get("id") == DEFAULT_VIDEO_MODEL_ID


def sampler_defaults(options: VideoOptions, preset: str) -> dict[str, Any]:
    if not is_default_video_model(options.model):
        sampler = options.model.get("sampler", {})  # type: ignore[union-attr]
        if preset in sampler:
            return sampler[preset]
        if sampler:
            return next(iter(sampler.values()))
    return PRESET_DEFAULTS.get(preset, PRESET_DEFAULTS["fast"])


def sampler_values(options: VideoOptions, preset: str) -> dict[str, Any]:
    base = sampler_defaults(options, preset)
    steps = int(options.steps) if options.steps else int(base["steps"])
    return {
        "STEPS": steps,
        "CFG": float(options.cfg) if options.cfg is not None else float(base["cfg"]),
        "SPLIT_STEP": max(1, steps // 2),  # Wan 2.2 A14B: high-noise expert first, low-noise expert after
        "LORA": options.lora,
        "LORA_STRENGTH": options.lora_strength,
    }


# --------------------------------------------------------------------------- workflow templating
def load_workflow(path: Optional[str], default: Path) -> dict[str, Any]:
    source = Path(path).expanduser() if path else default
    if not source.is_file():
        raise WorkerUnavailable(f"ComfyUI workflow not found: {source}")
    data = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not all(isinstance(v, dict) and "class_type" in v for v in data.values()):
        raise WorkerUnavailable(f"{source} is not an API-format workflow (use 'Save (API Format)' in ComfyUI).")
    return data


def fill_workflow(node: Any, values: dict[str, Any]) -> Any:
    if isinstance(node, dict):
        return {k: fill_workflow(v, values) for k, v in node.items()}
    if isinstance(node, list):
        return [fill_workflow(v, values) for v in node]
    if isinstance(node, str):
        stripped = node.strip()
        if stripped.startswith("{{") and stripped.endswith("}}") and stripped[2:-2] in values:
            return values[stripped[2:-2]]
        for key, value in values.items():
            node = node.replace("{{" + key + "}}", str(value))
        return node
    return node


def wan_length(duration_sec: float, fps: int = VIDEO_FPS, step: int = 4) -> int:
    """Wan needs 4k+1 frames (``step`` 4); LTX-Video needs 8k+1 (``step`` 8)."""
    return step * max(1, math.ceil(duration_sec * fps / step)) + 1


# --------------------------------------------------------------------------- ComfyUI client
def comfy_error_text(messages: Any) -> str:
    """The useful part of a failed ComfyUI prompt: ``[node type] ExceptionType: message`` from its
    ``execution_error`` entry (the raw message list starts with start/cached events and hid the cause)."""
    for item in messages or []:
        if isinstance(item, (list, tuple)) and len(item) == 2 and item[0] == "execution_error" and isinstance(item[1], dict):
            err = item[1]
            node = err.get("node_type") or err.get("node_id") or "?"
            kind = err.get("exception_type") or "Error"
            text = str(err.get("exception_message") or "").strip()
            return f"[{node}] {kind}: {text}"[:500]
    return json.dumps(messages)[-500:]


class ComfyUIClient:
    def __init__(self, base_url: str, client: Optional[httpx.AsyncClient] = None, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.client_id = uuid.uuid4().hex
        self._client = client or httpx.AsyncClient(timeout=timeout)
        self._owns_client = client is None

    async def __aenter__(self) -> "ComfyUIClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def is_alive(self) -> bool:
        try:
            res = await self._client.get(f"{self.base_url}/system_stats", timeout=5.0)
            return res.status_code == 200
        except httpx.HTTPError:
            return False

    async def list_models(self, folder: str) -> Optional[list[str]]:
        """File names in a ComfyUI model folder (``GET /models/<folder>``); None if the server can't say."""
        try:
            res = await self._client.get(f"{self.base_url}/models/{folder}", timeout=10.0)
        except httpx.HTTPError:
            return None
        if res.status_code != 200:
            return None
        try:
            body = res.json()
        except ValueError:
            return None
        return [str(x) for x in body] if isinstance(body, list) else None

    async def upload_image(self, path: Path) -> str:
        with path.open("rb") as fh:
            res = await self._client.post(
                f"{self.base_url}/upload/image",
                files={"image": (path.name, fh.read(), "image/png")},
                data={"overwrite": "true"},
            )
        res.raise_for_status()
        body = res.json()
        sub = body.get("subfolder") or ""
        return f"{sub}/{body['name']}" if sub else body["name"]

    async def queue(self, workflow: dict[str, Any]) -> str:
        res = await self._client.post(f"{self.base_url}/prompt", json={"prompt": workflow, "client_id": self.client_id})
        if res.status_code >= 400:
            raise RuntimeError(f"ComfyUI rejected the workflow ({res.status_code}): {res.text[:500]}")
        return res.json()["prompt_id"]

    async def watch_progress(self, callback: ProgressCallback, ready: Optional[asyncio.Event] = None) -> None:
        """Forward ComfyUI's sampler steps (``{"type": "progress", "data": {"value", "max"}}`` on its websocket, sent
        to this client id) to ``callback`` until cancelled. Best effort: without the websocket the render still
        finishes, the bar just moves per task."""
        try:
            import websockets
        except ImportError:
            if ready:
                ready.set()
            return
        url = self.base_url.replace("https://", "wss://", 1).replace("http://", "ws://", 1) + f"/ws?clientId={self.client_id}"
        try:
            async with websockets.connect(url, open_timeout=5, max_size=None, proxy=None) as ws:
                if ready:
                    ready.set()
                async for raw in ws:
                    if not isinstance(raw, str):
                        continue  # binary latent previews
                    try:
                        msg = json.loads(raw)
                    except ValueError:
                        continue
                    data = msg.get("data") or {}
                    if msg.get("type") == "progress" and data.get("max"):
                        await callback(int(data.get("value", 0)), int(data["max"]))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - progress is optional
            log.debug("ComfyUI progress websocket unavailable: %s", exc)
        finally:
            if ready:
                ready.set()

    async def cancel(self, prompt_id: str) -> None:
        """Stop one prompt: drop it from the queue if pending, interrupt it if it is running.

        ``/interrupt`` takes a ``prompt_id`` on current ComfyUI so other users' prompts keep running.
        Best effort: errors are logged, never raised (this runs while a job is being cancelled).
        """
        for path, body in (("/queue", {"delete": [prompt_id]}), ("/interrupt", {"prompt_id": prompt_id})):
            try:
                await self._client.post(f"{self.base_url}{path}", json=body, timeout=5.0)
            except httpx.HTTPError as exc:
                log.warning("ComfyUI %s for %s failed: %s", path, prompt_id, exc)

    async def wait(self, prompt_id: str, timeout_sec: Optional[float] = None, poll_sec: float = 1.0) -> dict[str, Any]:
        # One clip can take well over an hour on a Mac (MPS) or a small GPU; 1 h made those renders fail.
        timeout_sec = timeout_sec or CLIP_TIMEOUT_SEC
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_sec
        while loop.time() < deadline:
            res = await self._client.get(f"{self.base_url}/history/{prompt_id}")
            res.raise_for_status()
            entry = res.json().get(prompt_id)
            if entry:
                status = entry.get("status", {})
                if status.get("status_str") == "error":
                    raise RuntimeError(f"ComfyUI execution failed: {comfy_error_text(status.get('messages', []))}")
                if status.get("completed", True) and entry.get("outputs"):
                    return entry["outputs"]
            await asyncio.sleep(poll_sec)
        raise TimeoutError(f"ComfyUI job {prompt_id} did not finish in {timeout_sec}s")

    async def download(self, file_info: dict[str, Any], dest: Path) -> Path:
        params = {
            "filename": file_info["filename"],
            "subfolder": file_info.get("subfolder", ""),
            "type": file_info.get("type", "output"),
        }
        dest.parent.mkdir(parents=True, exist_ok=True)
        async with self._client.stream("GET", f"{self.base_url}/view", params=params) as res:
            res.raise_for_status()
            with dest.open("wb") as fh:
                async for chunk in res.aiter_bytes():
                    fh.write(chunk)
        return dest


def output_files(outputs: dict[str, Any]) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    for node_out in outputs.values():
        for key in ("videos", "gifs", "images", "video"):
            for item in node_out.get(key, []) or []:
                if isinstance(item, dict) and "filename" in item and item.get("type", "output") == "output":
                    files.append(item)
    return files


# --------------------------------------------------------------------------- per-clip overrides (Prompt B8)
# Loader input -> ComfyUI model folders that list its files (``GET /models/<folder>``).
MODEL_LOADER_FOLDERS: dict[str, tuple[str, ...]] = {
    "unet_name": ("diffusion_models", "unet"),
    "ckpt_name": ("checkpoints",),
}
SAMPLER_CLASSES = ("KSampler", "KSamplerAdvanced")


class ModelNotInstalled(WorkerUnavailable):
    """A clip's ``gen_overrides.model`` is not among the files ComfyUI lists for the loader's folder."""


def override_value(overrides: Any, name: str) -> Any:
    """Field of a ``GenOverrides`` model / dict / None; ``None`` means "keep the workflow's value"."""
    if overrides is None:
        return None
    if isinstance(overrides, dict):
        return overrides.get(name)
    return getattr(overrides, name, None)


def video_options_with_overrides(options: VideoOptions, overrides: Any) -> VideoOptions:
    """Steps / CFG overrides go through :func:`sampler_values`, so ``{{STEPS}}``, ``{{CFG}}`` and the Wan 2.2
    ``{{SPLIT_STEP}}`` (steps // 2) stay consistent."""
    steps, cfg = override_value(overrides, "steps"), override_value(overrides, "cfg")
    if steps is None and cfg is None:
        return options
    return dataclasses.replace(
        options,
        steps=int(steps) if steps is not None else options.steps,
        cfg=float(cfg) if cfg is not None else options.cfg,
    )


def apply_sampler_overrides(workflow: dict[str, Any], overrides: Any) -> dict[str, Any]:
    """Write ``steps`` / ``cfg`` into every ``KSampler`` / ``KSamplerAdvanced`` node (``SamplerCustom`` takes ``cfg``,
    its ``LTXVScheduler`` / ``BasicScheduler`` the steps). ``None`` leaves the graph's value, placeholders included.
    Returns a copy."""
    steps, cfg = override_value(overrides, "steps"), override_value(overrides, "cfg")
    if steps is None and cfg is None:
        return workflow
    out = copy.deepcopy(workflow)
    for node in out.values():
        inputs = node.get("inputs", {})
        cls = node.get("class_type")
        if cls in SAMPLER_CLASSES or cls == "SamplerCustom":
            if cfg is not None and "cfg" in inputs:
                inputs["cfg"] = float(cfg)
        if steps is not None and (cls in SAMPLER_CLASSES or cls in ("LTXVScheduler", "BasicScheduler")) and "steps" in inputs:
            inputs["steps"] = int(steps)
    return out


async def apply_model_override(comfy: "ComfyUIClient", workflow: dict[str, Any], model: Optional[str]) -> dict[str, Any]:
    """Point the workflow's single model loader (``unet_name`` or ``ckpt_name``) at ``model``.

    The file must be listed by ComfyUI (``GET /models/<folder>``); otherwise the clip fails with
    "model not installed" instead of letting ComfyUI reject the whole graph. A graph with several model loaders
    (Wan 2.2 high/low-noise experts) cannot take one file, so it is refused rather than guessed.
    """
    name = (model or "").strip()
    if not name:
        return workflow
    loaders = [(nid, node, key) for nid, node in workflow.items()
               for key in MODEL_LOADER_FOLDERS if key in node.get("inputs", {})]
    if not loaders:
        raise WorkerUnavailable(f"Model override '{name}': the workflow has no checkpoint / UNet loader to point at it.")
    if len(loaders) > 1:
        raise WorkerUnavailable(
            f"Model override '{name}': this workflow loads {len(loaders)} models (e.g. high/low-noise experts); "
            "clear the model field or pick a single-model workflow.")
    _nid, node, key = loaders[0]
    wanted = name.replace("\\", "/")
    gguf = name.lower().endswith(".gguf") or node.get("class_type") == "UnetLoaderGGUF"
    # ComfyUI-GGUF lists its files under "unet_gguf"; core ComfyUI never lists .gguf.
    folders = ("unet_gguf",) if gguf and key == "unet_name" else MODEL_LOADER_FOLDERS[key]
    listed: list[str] = []
    for folder in folders:
        files = await comfy.list_models(folder)
        listed += [f.replace("\\", "/") for f in files or []]
    if wanted not in listed:
        hint = " (needs the ComfyUI-GGUF custom nodes)" if gguf else ""
        raise ModelNotInstalled(f"model not installed: {name} (not in ComfyUI models/{folders[0]}){hint}")
    out = copy.deepcopy(workflow)
    node = out[_nid]
    node["inputs"][key] = name
    if name.lower().endswith(".gguf") and node.get("class_type") == "UNETLoader":
        node["class_type"] = "UnetLoaderGGUF"
        node["inputs"].pop("weight_dtype", None)
    elif not name.lower().endswith(".gguf") and node.get("class_type") == "UnetLoaderGGUF":
        node["class_type"] = "UNETLoader"
        node["inputs"].setdefault("weight_dtype", "default")
    return out


def resolve_seed(seed: Optional[int], overrides: Any) -> int:
    """Seed of the override, else the explicit argument, else a random one (recorded back on the clip)."""
    chosen = override_value(overrides, "seed")
    if chosen is None:
        chosen = seed
    return int(chosen) if chosen is not None else random.randint(0, 2**31 - 1)


# --------------------------------------------------------------------------- public API
async def _run_workflow(
    base_url: str,
    workflow: dict[str, Any],
    values: dict[str, Any],
    out_stem: Path,
    want_video: bool,
    condition_image: Optional[Path],
    client: Optional[httpx.AsyncClient] = None,
    video_options: Optional[VideoOptions] = None,
    used: Optional[dict[str, str]] = None,
    overrides: Any = None,
) -> Path:
    async with ComfyUIClient(base_url, client=client) as comfy:
        if not await comfy.is_alive():
            raise ConnectionError(f"ComfyUI is not reachable at {base_url}")
        if video_options is not None:
            workflow, values, variant = await _pick_video_workflow(comfy, workflow, values, video_options)
            if used is not None:
                used["variant"] = variant
        workflow = apply_sampler_overrides(workflow, overrides)
        workflow = await apply_model_override(comfy, workflow, override_value(overrides, "model"))
        if condition_image is not None and any(f"{{{{{key}}}}}" in json.dumps(workflow) for key in INPUT_FILE_KEYS):
            uploaded = await comfy.upload_image(condition_image)
            values = {**values, **{key: uploaded for key in INPUT_FILE_KEYS}}
        callback = progress_callback.get()
        watcher: Optional[asyncio.Task[None]] = None
        if callback is not None:
            ready = asyncio.Event()  # connect before queueing, so the first steps are not missed
            watcher = asyncio.create_task(comfy.watch_progress(callback, ready))
            try:
                await asyncio.wait_for(ready.wait(), 6)
            except asyncio.TimeoutError:
                pass
        try:
            prompt_id = await comfy.queue(fill_workflow(workflow, values))
            try:
                outputs = await comfy.wait(prompt_id)
            except asyncio.CancelledError:
                # The job was cancelled: stop the GPU work instead of letting ComfyUI finish it.
                await comfy.cancel(prompt_id)
                raise
        finally:
            if watcher is not None:
                watcher.cancel()
                try:
                    await watcher
                except (asyncio.CancelledError, Exception):  # noqa: BLE001
                    pass
        files = output_files(outputs)
        if not files:
            raise RuntimeError("ComfyUI finished without saving any output (needs a Save* node).")
        if want_video:
            videos = [f for f in files if Path(f["filename"]).suffix.lower() in VIDEO_EXTS]
            chosen = videos[0] if videos else files[0]
        else:
            chosen = files[0]
        return await comfy.download(chosen, out_stem.with_suffix(Path(chosen["filename"]).suffix.lower()))


async def _pick_video_workflow(
    comfy: ComfyUIClient, workflow: Optional[dict[str, Any]], values: dict[str, Any], options: VideoOptions
) -> tuple[dict[str, Any], dict[str, Any], str]:
    """Bundled preset graph (``workflow`` is None) or the user's own one, the sampler values, and the variant
    that runs (``"fast"``, ``"quality"`` or ``"custom"``).

    The fast preset needs its LoRA in ComfyUI's ``models/loras``; without it the quality graph runs
    (with the quality step count) so a render never fails over a missing optional file.
    """
    preset = options.preset if options.preset in PRESET_DEFAULTS else "fast"
    variant = "custom"
    if workflow is None and not is_default_video_model(options.model):
        return await _pick_catalog_workflow(comfy, values, options, preset)
    if workflow is None:
        if preset == "fast":
            loras = await comfy.list_models("loras")
            if loras is None or options.lora not in loras:
                log.warning("Fast video preset needs %s in ComfyUI models/loras; using the 30-step quality "
                            "workflow instead", options.lora)
                await _notice(FAST_FALLBACK_NOTE)
                preset = "quality"
        workflow = load_workflow(None, FAST_VIDEO_WORKFLOW if preset == "fast" else DEFAULT_VIDEO_WORKFLOW)
        variant = preset
    return workflow, {**values, **sampler_values(options, preset)}, variant


async def _pick_catalog_workflow(
    comfy: ComfyUIClient, values: dict[str, Any], options: VideoOptions, preset: str
) -> tuple[dict[str, Any], dict[str, Any], str]:
    """Bundled graph of a catalog video model. A fast graph whose fast-only files (its step-distillation LoRA)
    are missing in ComfyUI falls back to the model's quality graph when it has one."""
    from core.model_catalog import apply_replacements, workflow_for

    model = options.model or {}
    if preset == "fast" and "quality" in model.get("workflows", {}):
        fast_only = [f["file"] for f in model.get("files", []) if f.get("preset") == "fast" and f.get("folder") == "loras"]
        if fast_only:
            loras = await comfy.list_models("loras")
            if loras is None or not all(name in loras for name in fast_only):
                log.warning("%s fast preset needs %s in ComfyUI models/loras; using its quality workflow",
                            model.get("name"), ", ".join(fast_only))
                await _notice(FAST_FALLBACK_NOTE)
                preset = "quality"
    name, variant = workflow_for(model, preset)
    if name is None:
        raise WorkerUnavailable(f"{model.get('name', 'This model')} has no bundled ComfyUI workflow.")
    workflow = apply_replacements(load_workflow(None, WORKFLOW_DIR / name), model)
    return workflow, {**values, **sampler_values(options, variant)}, f"{model['id']}:{variant}"


async def generate_video(
    prompt: str,
    duration_sec: float,
    aspect_ratio: str,
    out_stem: Path,
    comfyui_url: str,
    workflow_path: Optional[str] = None,
    condition_image: Optional[Path] = None,
    cloud_provider: Optional[str] = None,
    seed: Optional[int] = None,
    client: Optional[httpx.AsyncClient] = None,
    options: Optional[VideoOptions] = None,
    overrides: Any = None,
) -> GeneratedMedia:
    """``overrides``: the clip's ``gen_overrides`` (model / seed / steps / cfg; ``None`` fields keep the workflow's)."""
    options = video_options_with_overrides(options or VideoOptions(), overrides)
    model = options.model or {}
    seed = resolve_seed(seed, overrides)
    fps = int(model.get("fps") or VIDEO_FPS)
    width, height = video_size(aspect_ratio, options.resolution, int(model.get("size_multiple") or 16))
    values = {
        "PROMPT": prompt,
        "NEGATIVE": NEGATIVE_PROMPT,
        "SEED": seed,
        "WIDTH": width,
        "HEIGHT": height,
        "LENGTH": wan_length(duration_sec, fps, int(model.get("frame_step") or 4)),
        "FPS": fps,
        "FILENAME_PREFIX": f"openauteur/{out_stem.name}",
        "CONDITION_IMAGE": "",
    }
    used: dict[str, str] = {}
    try:
        # None = pick the bundled fast/quality graph once ComfyUI says which LoRAs it has.
        workflow = load_workflow(workflow_path, DEFAULT_VIDEO_WORKFLOW) if workflow_path else None
        path = await _run_workflow(comfyui_url, workflow, values, out_stem, True, condition_image, client,  # type: ignore[arg-type]
                                   video_options=options, used=used, overrides=overrides)
    except (ConnectionError, httpx.ConnectError) as exc:
        provider = get_provider(cloud_provider)
        if provider is None:
            raise WorkerUnavailable(f"{exc}. Start ComfyUI or configure a cloud provider.") from exc
        log.info("ComfyUI unreachable; using cloud provider %s", provider.name)
        path = await provider.generate_video(prompt, duration_sec, width, height, out_stem, condition_image)
        used["variant"] = "cloud"
    return GeneratedMedia(path, None, used.get("variant"), None if used.get("variant") == "cloud" else seed)


async def generate_image(
    prompt: str,
    aspect_ratio: str,
    out_stem: Path,
    comfyui_url: str,
    workflow_path: Optional[str] = None,
    cloud_provider: Optional[str] = None,
    seed: Optional[int] = None,
    client: Optional[httpx.AsyncClient] = None,
    model: Optional[dict[str, Any]] = None,
    overrides: Any = None,
) -> GeneratedMedia:
    """``model``: catalog image entry (its bundled graph and native sizes); ``workflow_path`` still wins.
    ``overrides``: the clip's ``gen_overrides`` (model file / seed / steps / cfg)."""
    seed = resolve_seed(seed, overrides)
    sizes = {k: tuple(v) for k, v in (model or {}).get("image_sizes", {}).items()} or IMAGE_SIZES
    width, height = sizes.get(aspect_ratio, sizes.get("16:9", IMAGE_SIZES["16:9"]))
    default_workflow = DEFAULT_IMAGE_WORKFLOW
    if model and model.get("workflows"):
        from core.model_catalog import workflow_for

        name, _variant = workflow_for(model, "default")
        if name:
            default_workflow = WORKFLOW_DIR / name
    values = {
        "PROMPT": prompt,
        "NEGATIVE": NEGATIVE_PROMPT,
        "SEED": seed,
        "WIDTH": width,
        "HEIGHT": height,
        "LENGTH": 1,
        "FPS": VIDEO_FPS,
        "FILENAME_PREFIX": f"openauteur/{out_stem.name}",
        "CONDITION_IMAGE": "",
    }
    try:
        workflow = load_workflow(workflow_path, default_workflow)
        if not workflow_path and model:
            from core.model_catalog import apply_replacements

            workflow = apply_replacements(workflow, model)
        path = await _run_workflow(comfyui_url, workflow, values, out_stem, False, None, client, overrides=overrides)
    except (ConnectionError, httpx.ConnectError) as exc:
        provider = get_provider(cloud_provider)
        if provider is None:
            raise WorkerUnavailable(f"{exc}. Start ComfyUI or configure a cloud provider.") from exc
        path = await provider.generate_image(prompt, width, height, out_stem)
        return GeneratedMedia(path, None)
    return GeneratedMedia(path, None, None, seed)


# --------------------------------------------------------------------------- upscale (Prompt B9)
def upscale_target(size: Optional[tuple[int, int]], target: tuple[int, int]) -> Optional[tuple[int, int]]:
    """Size a generated clip should be upscaled to so it *covers* the export frame (AI clips fill and centre-crop),
    keeping its own aspect ratio, or None when it already covers it (or its size is unknown)."""
    if size is None:
        return None
    width, height = size
    factor = max(target[0] / width, target[1] / height)
    if factor <= 1.0:
        return None
    return _round_to(math.ceil(width * factor), 2), _round_to(math.ceil(height * factor), 2)


def upscale_model_file(model: Optional[dict[str, Any]]) -> Optional[str]:
    """The ComfyUI ``upscale_models`` file of a catalog upscale entry (None for the built-in FFmpeg scaler)."""
    if not model or model.get("engine") != "comfyui":
        return None
    return next((f["file"] for f in model.get("files", []) if f.get("folder") == "upscale_models"), None)


async def upscale_media(
    src: Path,
    out_stem: Path,
    comfyui_url: str,
    model: dict[str, Any],
    target: tuple[int, int],
    is_video: bool,
    client: Optional[httpx.AsyncClient] = None,
) -> Optional[Path]:
    """Upscale a generated clip with a ComfyUI upscale model (``UpscaleModelLoader`` + ``ImageUpscaleWithModel``, then a
    Lanczos resize to ``target``). Returns the new file, or None when the model file is not installed in ComfyUI so the
    caller falls back to the exporter's GPU-free scaler. ComfyUI errors propagate."""
    from core.model_catalog import workflow_for

    file = upscale_model_file(model)
    name = workflow_for(model, "video" if is_video else "image")[0] if file else None
    if file is None or name is None:
        return None
    async with ComfyUIClient(comfyui_url, client=client) as comfy:
        if not await comfy.is_alive():
            raise ConnectionError(f"ComfyUI is not reachable at {comfyui_url}")
        installed = [f.replace("\\", "/") for f in await comfy.list_models("upscale_models") or []]
        if file not in installed:
            log.warning("Upscale model %s is not in ComfyUI models/upscale_models; the exporter scales instead", file)
            return None
    workflow = copy.deepcopy(load_workflow(None, WORKFLOW_DIR / name))
    for node in workflow.values():
        if node.get("class_type") == "UpscaleModelLoader":
            node["inputs"]["model_name"] = file
    values = {"WIDTH": target[0], "HEIGHT": target[1], "FILENAME_PREFIX": f"openauteur/{out_stem.name}"}
    return await _run_workflow(comfyui_url, workflow, values, out_stem, is_video, src, client)


# --------------------------------------------------------------------------- frame thumbnails
def thumbnail_frame_command(ffmpeg: str, video: Path, out: Path, width: int, height: int) -> list[str]:
    """ffmpeg argument list that picks the most representative frame of ``video`` and scales it to fill
    ``width``x``height`` (centre crop). The ``thumbnail`` filter compares each frame with the batch's average
    histogram, which skips the blurry first frames of a generated clip and flash frames."""
    vf = (f"thumbnail=n=32,scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
          f"crop={width}:{height},setsar=1")
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(video), "-vf", vf,
            "-frames:v", "1", "-update", "1", str(out)]


def extract_thumbnail_frame(
    ffmpeg: str, video: Path, aspect_ratio: str, out_stem: Path, cancel: Optional[threading.Event] = None
) -> GeneratedMedia:
    """Thumbnail from the rendered video: seconds on the CPU instead of minutes of Flux on the GPU. ``cancel``
    comes from ``core.proc.to_thread_cancellable`` (the scheduler's call) and stops ffmpeg with the job."""
    from core.proc import run_process

    width, height = IMAGE_SIZES.get(aspect_ratio, IMAGE_SIZES["16:9"])
    out = out_stem.with_suffix(".png")
    out.parent.mkdir(parents=True, exist_ok=True)
    proc = run_process(thumbnail_frame_command(ffmpeg, video, out, width, height), timeout=120, cancel=cancel)
    if proc.returncode != 0 or not out.is_file():
        raise RuntimeError(f"ffmpeg could not take a thumbnail frame from {video.name}: {proc.stderr[-300:]}")
    return GeneratedMedia(out, None)


def unload() -> None:
    """Models live inside the ComfyUI process; use its /free endpoint via :func:`free_comfy_memory`."""


async def free_comfy_memory(comfyui_url: str) -> None:
    """Ask ComfyUI to unload models and free VRAM (used between scheduler stages)."""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            await client.post(f"{comfyui_url.rstrip('/')}/free", json={"unload_models": True, "free_memory": True})
    except httpx.HTTPError:
        pass
