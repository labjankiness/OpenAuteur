"""``/api/setup/starter-pack``: a click-only minimal set of models for the detected VRAM group (Prompt B13).

* ``GET`` — the plan: one small commercially licensed chat model (Ollama), Wan 2.1 1.3B (model + text encoder + VAE),
  Kokoro and Whisper small, each with size, licence and whether it is already there. The CausVid step-distillation
  LoRA (CC BY-NC-SA, non-commercial) is listed separately as an opt-in. Nothing is downloaded.
* ``POST /download`` ``{"confirm": true, "include_causvid", "set_quality_preset"}`` — starts the ComfyUI file downloads
  through ``models_api.downloads`` (resumable ``.part`` + Range, sha256 when the catalog gives one). The Ollama model
  is pulled by the UI through ``POST /api/ai/ollama/pull`` (streams progress); Kokoro and Whisper download from
  Hugging Face the first time they run, so they only need the voice packages (``/api/setup/packages``).

The backend never starts any of this by itself.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core import edition, model_catalog
from models.settings import AppSettings

from . import models_api
from .settings_store import load_settings, save_settings

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/setup/starter-pack", tags=["setup"])

VIDEO_MODEL = "wan21_1_3b"
IMAGE_MODEL = "sdxl_lightning_4step"  # the AMD edition's pack: video models are not practical on old AMD cards


def pack_model() -> str:
    return IMAGE_MODEL if edition.is_amd() else VIDEO_MODEL
FIXED_MODELS = ("kokoro", "whisper_small")
MAX_CHAT_GB = 10.0  # "small": never default a starter chat model above this download size


def starter_chat_model(tier: dict[str, Any], vram_gb: Optional[float], catalog: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The tier's chat model when it is commercially licensed ("yes") and small; otherwise the largest such
    model that fits the GPU. (6 GB's default, Llama 3.2, is only "limited" commercially, so it is skipped.)"""
    limit = vram_gb or tier.get("max_vram_gb") or 6.0
    candidates = [m for m in catalog["models"]
                  if m.get("task") == "plan_llm" and m.get("engine") == "ollama" and m.get("supported", True)
                  and m.get("license", {}).get("commercial") == "yes"
                  and float(m.get("min_vram_gb") or 0) <= limit + 0.5 and float(m.get("size_gb") or 0) <= MAX_CHAT_GB]
    default = next((m for m in candidates if m["id"] == tier["defaults"].get("plan_llm")), None)
    return default or max(candidates, key=lambda m: float(m.get("size_gb") or 0), default=None)


def _file_view(entry: dict[str, Any], models_dir: Optional[Path]) -> dict[str, Any]:
    path = models_dir / entry["folder"] / entry["file"] if models_dir else None
    part = path.with_name(path.name + ".part") if path else None
    return {
        "folder": entry["folder"], "file": entry["file"], "size_gb": entry.get("size_gb"),
        "present": bool(path and path.is_file()),
        "partial_bytes": part.stat().st_size if part and part.is_file() else 0,
        "verified": bool(entry.get("sha256")),
    }


def _license(model: dict[str, Any], entry: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    lic = (entry or {}).get("license") or model.get("license") or {}
    return {"name": lic.get("name", "unknown"), "commercial": lic.get("commercial", "unknown"),
            "note": lic.get("note"), "url": lic.get("url")}


def comfy_files(model: dict[str, Any], include_causvid: bool) -> list[dict[str, Any]]:
    """The model's files the pack downloads: everything except the ``preset`` (CausVid) LoRA unless opted in."""
    return [f for f in model.get("files", []) if f.get("url") and (include_causvid or not f.get("preset"))]


async def build_plan(settings: AppSettings, compute: dict[str, Any], client: Optional[httpx.AsyncClient] = None) -> dict[str, Any]:
    catalog = model_catalog.catalog_for(settings)
    profile = model_catalog.build_profile(settings, compute, catalog)
    tier = model_catalog.get_tier(profile["tier"], catalog) or catalog["tiers"][0]
    models_dir = models_api.comfyui_models_dir(settings)
    by_id = model_catalog.models_by_id(catalog)

    own = client is None
    client = client or httpx.AsyncClient(timeout=2.0)
    try:
        ollama = await models_api._ollama_models(settings, client)
    finally:
        if own:
            await client.aclose()

    items: list[dict[str, Any]] = []
    chat = starter_chat_model(tier, profile["vram_gb"], catalog)
    if chat:
        tag = chat.get("engine_model", chat["id"])
        installed = None if ollama is None else (tag in ollama or f"{tag}:latest" in ollama)
        items.append({
            "id": chat["id"], "kind": "ollama", "task": "plan_llm", "name": chat["name"], "model_id": chat["id"],
            "ollama_tag": tag, "size_gb": chat.get("size_gb"), "license": _license(chat), "files": [],
            "installed": installed, "missing_gb": 0.0 if installed else float(chat.get("size_gb") or 0),
            "note": "Pulled through Ollama." + ("" if ollama is not None else " Ollama is not running."),
        })
    video = by_id.get(pack_model())
    optional: list[dict[str, Any]] = []
    if video:
        files = [_file_view(f, models_dir) for f in comfy_files(video, False)]
        missing = sum(float(f["size_gb"] or 0) for f in files if not f["present"])
        items.append({
            "id": video["id"], "kind": "comfyui", "task": video.get("task", "video"), "name": video["name"], "model_id": video["id"],
            "size_gb": round(sum(float(f["size_gb"] or 0) for f in files), 2), "license": _license(video, None if edition.is_amd() else {"license": {
                "name": "Apache-2.0", "commercial": "yes", "url": "https://huggingface.co/Wan-AI/Wan2.1-T2V-1.3B"}}),
            "files": files, "installed": all(f["present"] for f in files) if models_dir else None,
            "missing_gb": round(missing, 2),
            "note": "Model, text encoder and VAE, downloaded into the ComfyUI models folder."
                    if models_dir else "Set the ComfyUI folder in Settings → Models first.",
        })
        for f in (f for f in video.get("files", []) if f.get("preset") and f.get("url")):
            view = _file_view(f, models_dir)
            optional.append({"id": "causvid", "name": "CausVid fast LoRA (4-8 step video)", **view,
                             "license": _license(video, f), "model_id": video["id"]})
    for model_id in FIXED_MODELS:
        model = by_id.get(model_id)
        if model:
            items.append({
                "id": model["id"], "kind": "first_use", "task": model["task"], "name": model["name"], "model_id": model["id"],
                "size_gb": model.get("size_gb"), "license": _license(model), "files": [], "installed": None, "missing_gb": 0.0,
                "note": "Downloads from Hugging Face the first time it runs; needs the voice packages.",
            })
    lora_present = bool(optional and optional[0]["present"])
    return {
        "tier": {"id": tier["id"], "heading": tier.get("heading"), "label": tier.get("label")},
        "vram_gb": profile["vram_gb"],
        "comfyui_models_dir": models_dir.as_posix() if models_dir else None,
        "items": items,
        "optional": optional,
        "video_preset": getattr(settings, "video_preset", "quality"),
        "quality_preset_needed": bool(optional) and not lora_present,
        "total_missing_gb": round(sum(i["missing_gb"] for i in items), 2),
        "first_use_gb": round(sum(float(i["size_gb"] or 0) for i in items if i["kind"] == "first_use"), 2),
        "notes": ([
            "AMD edition (beta): image generation only. Video models are not practical on old AMD GPUs, so none is offered.",
            "ComfyUI runs through DirectML here: expect minutes per image, not seconds.",
        ] if edition.is_amd() else []) + [
            "Everything above is commercially licensed (Apache-2.0 / MIT) and only downloads after you confirm.",
            "Without the CausVid LoRA the video model needs the Quality preset (about 30 steps, slower).",
        ],
    }


class StarterDownloadRequest(BaseModel):
    confirm: bool = False
    include_causvid: bool = False
    set_quality_preset: bool = False


@router.get("")
async def get_starter_pack() -> dict[str, Any]:
    from .hardware import detect_compute

    return await build_plan(load_settings(), detect_compute().model_dump())


@router.post("/download")
async def download_starter_pack(body: StarterDownloadRequest) -> dict[str, Any]:
    """Start the ComfyUI file downloads (resumes partial files). The Ollama pull is a separate streamed call."""
    if not body.confirm:
        raise HTTPException(400, "Downloading needs your confirmation (confirm: true).")
    settings = load_settings()
    models_dir = models_api.comfyui_models_dir(settings)
    if models_dir is None:
        raise HTTPException(400, "Set the ComfyUI folder in Settings → Models first (the folder that contains models/).")
    video = model_catalog.get_model(pack_model(), model_catalog.catalog_for(settings))
    if video is None:
        raise HTTPException(404, f"{pack_model()} is not in the model catalog.")
    chosen = {**video, "files": comfy_files(video, body.include_causvid)}
    try:
        started = models_api.downloads.start(chosen, models_dir, models_api.client_factory)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    preset: Optional[str] = None
    if body.include_causvid and settings.video_preset != "fast" and not edition.is_amd():
        # The user opted in to the non-commercial LoRA for speed: use it (the card warns not to monetise).
        settings.video_preset = "fast"
        save_settings(settings)
        preset = "fast"
    if body.set_quality_preset and not body.include_causvid and settings.video_preset == "fast" and not edition.is_amd():
        lora_there = any((models_dir / f["folder"] / f["file"]).is_file() for f in video["files"] if f.get("preset"))
        if not lora_there:
            settings.video_preset = "quality"
            save_settings(settings)
            preset = "quality"
    return {"download": started, "video_preset": preset or settings.video_preset, "preset_changed": preset is not None}
