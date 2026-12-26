"""First-run checks for ``GET /api/status?setup=true``: is Ollama up with the chosen model, does ComfyUI have
every model file the video/image workflows load, is FFmpeg found, are the audio packages installed.

Read-only: nothing is downloaded or started here. The frontend's first-run guide turns the result into
"what is missing and how to fix it".
"""

from __future__ import annotations

import importlib.util
import json
import logging
import platform
import sys
from pathlib import Path, PurePosixPath
from typing import Any, Optional

import httpx

from core import edition
from models.settings import AppSettings

log = logging.getLogger(__name__)

# Loader input name -> ComfyUI models folder (the names ComfyUI's ``GET /models/{folder}`` accepts).
MODEL_INPUTS: dict[str, str] = {
    "ckpt_name": "checkpoints",
    "unet_name": "diffusion_models",
    "vae_name": "vae",
    "clip_name": "text_encoders",
    "clip_name1": "text_encoders",
    "clip_name2": "text_encoders",
    "clip_name3": "text_encoders",
    "lora_name": "loras",
    "model_name": "upscale_models",
}
# Custom loader nodes whose files live in another listing (ComfyUI-GGUF lists .gguf files under "unet_gguf").
CLASS_INPUT_FOLDERS: dict[str, dict[str, str]] = {"UnetLoaderGGUF": {"unet_name": "unet_gguf"}}
# Python packages the local audio workers import (AudioCraft usually lives in its own venv, see audio_warnings).
AUDIO_PACKAGES = ("torch", "kokoro", "faster_whisper")
REQUIREMENTS_AI = Path(__file__).resolve().parent.parent / "requirements-ai.txt"


# PyTorch wheel indexes the in-app installer may use. ``cu128`` runs every NVIDIA card (RTX 50-series needs at least
# CUDA 12.8); ``cu130`` needs a driver that supports CUDA 13 and suits RTX 50-series best; ``default`` = plain PyPI (macOS);
# ``directml`` = torch-directml (any DirectX 12 GPU on Windows, e.g. old AMD cards; experimental, pins torch 2.4.1).
TORCH_INDEXES = ("cu128", "cu130", "cpu", "default", "directml")
TORCH_INDEX_BASE = "https://download.pytorch.org/whl/"
# torch 2.16 removed torch.jit.script, which Kokoro's dependencies call at import; keep the voice stack below it.
TORCH_AUDIO_PACKAGES = ("torch<2.16", "torchaudio<2.16")
DIRECTML_PACKAGES = ("torch-directml", "torchvision==0.19.1", "torchaudio==2.4.1")


def torch_index_for(compute: Optional[dict[str, Any]], system: Optional[str] = None) -> str:
    """Which PyTorch wheel index matches this machine. Needs no torch: the devices come from ``nvidia-smi``."""
    system = system or platform.system()
    if system == "Darwin":
        return "default"
    devices = (compute or {}).get("devices", [])
    if any(d.get("vendor") == "nvidia" or str(d.get("id", "")).startswith("cuda") for d in devices):
        return "cu128"
    if system == "Windows" and edition.is_amd() and any(d.get("vendor") == "amd" for d in devices):
        return "directml"
    return "cpu"


def torch_install_args(index: str) -> list[str]:
    """pip arguments (after ``install``) that fetch PyTorch from ``index``."""
    if index not in TORCH_INDEXES:
        raise ValueError(f"Unknown PyTorch index {index!r}")
    if index == "directml":
        # torch-directml pulls torch 2.4.1 itself; torchvision/torchaudio must match that release.
        return list(DIRECTML_PACKAGES)
    args = list(TORCH_AUDIO_PACKAGES)
    return args if index == "default" else args + ["--index-url", f"{TORCH_INDEX_BASE}{index}"]


def packages_install_command(index: Optional[str] = None) -> str:
    """The exact command that installs the audio packages into the environment this backend runs in (the
    desktop app keeps its own one under %APPDATA%, so a generic ``backend/.venv`` hint would be wrong).
    PyTorch comes first, with the build that matches the GPU, as requirements-ai.txt explains. The in-app
    "Install voice packages" button runs the same two commands."""
    if index is None:
        try:
            from .hardware import detect_compute

            index = torch_index_for(detect_compute().model_dump())
        except Exception:  # noqa: BLE001 - a hint must never break the status call
            index = "cu128" if sys.platform != "darwin" else "default"
    py = f'"{sys.executable}"'
    torch = " ".join([py, "-m", "pip", "install", *torch_install_args(index)])
    return "\n".join([torch, f'{py} -m pip install -r "{REQUIREMENTS_AI}"'])


def required_models(workflow: dict[str, Any]) -> list[tuple[str, str]]:
    """``(folder, file)`` for every model file a ComfyUI API-format workflow loads (templated values skipped)."""
    found: list[tuple[str, str]] = []
    for node in workflow.values():
        inputs = node.get("inputs", {}) if isinstance(node, dict) else {}
        mapping = {**MODEL_INPUTS, **CLASS_INPUT_FOLDERS.get(node.get("class_type", "") if isinstance(node, dict) else "", {})}
        for key, folder in mapping.items():
            value = inputs.get(key)
            if isinstance(value, str) and value and "{{" not in value and (folder, value) not in found:
                found.append((folder, value))
    return found


def chosen_workflow_paths(settings: AppSettings, profile: Optional[dict[str, Any]] = None) -> list[tuple[str, Path, Optional[dict[str, Any]]]]:
    """``(task, workflow file, catalog model entry)`` the renderer would load for video and image: a custom workflow
    from Settings, else the bundled graph of the chosen model (B10) for the active video preset."""
    from core.model_catalog import find_model, profile_for_settings, workflow_for
    from workers.visual_worker import DEFAULT_IMAGE_WORKFLOW, DEFAULT_VIDEO_WORKFLOW, WORKFLOW_DIR, upscale_model_file

    profile = profile or profile_for_settings(settings)
    preset = getattr(settings, "video_preset", "quality") or "quality"
    out: list[tuple[str, Path, Optional[dict[str, Any]]]] = []
    for task, configured, default, want in (
        ("video", settings.comfy_video_workflow, DEFAULT_VIDEO_WORKFLOW, preset),
        ("image", settings.comfy_image_workflow, DEFAULT_IMAGE_WORKFLOW, "default"),
    ):
        if configured:
            out.append((task, Path(configured).expanduser(), None))
            continue
        model = find_model(profile["models"][task]["id"], settings)
        name = workflow_for(model, want)[0] if model else None
        # The fast Wan 1.3B graph templates its LoRA ({{LORA}}); the quality graph lists the base files.
        if model and (model.get("base") or model["id"]) == "wan21_1_3b":
            name = model["workflows"]["quality"]
        out.append((task, WORKFLOW_DIR / name if name else default, model))
    # B9: the ComfyUI upscale model (Real-ESRGAN) is only needed when the user chose it; the FFmpeg scaler needs nothing.
    upscale = find_model(profile["models"]["upscale"]["id"], settings)
    if upscale_model_file(upscale) and workflow_for(upscale, "video")[0]:
        out.append(("upscale", WORKFLOW_DIR / workflow_for(upscale, "video")[0], upscale))  # type: ignore[operator]
    return out


def _workflows(settings: AppSettings, profile: Optional[dict[str, Any]] = None) -> list[tuple[str, dict[str, Any]]]:
    out = []
    from core.model_catalog import apply_replacements

    for name, path, model in chosen_workflow_paths(settings, profile):
        try:
            out.append((name, apply_replacements(json.loads(path.read_text(encoding="utf-8")), model)))
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("Setup check could not read the %s workflow %s: %s", name, path, exc)
    return out


def _basename(name: str) -> str:
    return PurePosixPath(name.replace("\\", "/")).name


def catalog_file(folder: str, file: str, settings: Optional[AppSettings] = None) -> Optional[dict[str, Any]]:
    """Catalog download info (url, size, the model it belongs to) for a ComfyUI model file, if listed.
    User-added models come first so their file points at their own entry."""
    from core.model_catalog import catalog_for, load_catalog

    models = catalog_for(settings)["models"] if settings is not None else load_catalog()["models"]
    for model in sorted(models, key=lambda m: not m.get("custom")):
        for entry in model.get("files", []):
            if entry["file"] == file and folder in (entry["folder"], entry.get("check_folder"), _alias(entry["folder"])):
                return {"model_id": model["id"], "url": entry.get("url"), "size_gb": entry.get("size_gb")}
    return None


def _alias(folder: str) -> str:
    """ComfyUI serves models/unet under diffusion_models too."""
    return "diffusion_models" if folder == "unet" else folder


async def comfyui_missing_models(settings: AppSettings, client: httpx.AsyncClient,
                                 profile: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    needed = [(wf, folder, file) for wf, data in _workflows(settings, profile) for folder, file in required_models(data)]
    listings: dict[str, set[str]] = {}
    try:
        for folder in sorted({folder for _, folder, _ in needed}):
            res = await client.get(f"{settings.comfyui_url.rstrip('/')}/models/{folder}")
            if res.status_code == 404:
                return {"checked": False, "missing": [], "error": "This ComfyUI version cannot list its models; update ComfyUI."}
            res.raise_for_status()
            listings[folder] = {_basename(str(name)) for name in res.json()}
    except (httpx.HTTPError, ValueError) as exc:
        return {"checked": False, "missing": [], "error": type(exc).__name__}
    missing = [
        {"workflow": wf, "folder": folder, "file": file, **(catalog_file(folder, file, settings) or {})}
        for wf, folder, file in needed
        if _basename(file) not in listings.get(folder, set())
    ]
    return {"checked": True, "missing": missing}


def model_installed(model: str, installed: list[str]) -> bool:
    """Ollama names a model ``name:tag``; a bare name means ``name:latest``."""
    wanted = model if ":" in model else f"{model}:latest"
    return wanted in installed or model in installed


async def ollama_check(settings: AppSettings, client: httpx.AsyncClient) -> dict[str, Any]:
    url = settings.ollama_url
    result: dict[str, Any] = {"url": url, "reachable": False, "model": settings.ollama_model, "model_installed": False, "models": []}
    try:
        res = await client.get(f"{url.rstrip('/')}/api/tags")
        res.raise_for_status()
        models = [str(m.get("name")) for m in res.json().get("models", []) if isinstance(m, dict) and m.get("name")]
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        result["error"] = type(exc).__name__
        return result
    result.update(reachable=True, models=models, model_installed=model_installed(settings.ollama_model, models))
    return result


async def setup_check(settings: AppSettings, comfy_reachable: bool, client: Optional[httpx.AsyncClient] = None) -> dict[str, Any]:
    from .hardware import resolve_ffmpeg

    own = client is None
    client = client or httpx.AsyncClient(timeout=2.0)
    try:
        ollama = await ollama_check(settings, client)
        comfy = (
            await comfyui_missing_models(settings, client)
            if comfy_reachable
            else {"checked": False, "missing": [], "error": "ComfyUI is not running"}
        )
    finally:
        if own:
            await client.aclose()
    ffmpeg = resolve_ffmpeg(settings).path
    from core.binaries import ffmpeg_has_filter

    from . import ffmpeg_install

    return {
        "ollama": ollama,
        "comfyui_models": comfy,
        "ffmpeg": {"found": bool(ffmpeg), "path": ffmpeg,
                   # False = this build can't burn in captions (Homebrew's plain ffmpeg); None = not checked
                   "captions": ffmpeg_has_filter(ffmpeg) if ffmpeg else None,
                   "install": ffmpeg_install.install_plan()},
        "packages": {name: importlib.util.find_spec(name) is not None for name in AUDIO_PACKAGES},
        "packages_install": packages_install_command(),
    }
