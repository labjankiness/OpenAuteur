"""Hardware tiers and per-task model choice (Prompt B10), read from ``shared/model_catalog.json``.

* :func:`tier_for_vram` maps the visual GPU's memory to a tier (``6gb`` / ``12gb`` / ``16gb`` / ``24gb`` / ``48gb``).
* :func:`build_profile` combines the detected (or user-forced, ``hardware_tier``) tier with the user's
  ``model_choices`` into the model the renderer uses for each task, plus the tier's ComfyUI flags and video size.

The catalog is plain JSON so the launcher, the API and the frontend (and Prompt A11's chat-model picker) read the
same tiers. Nothing here downloads or starts anything.
"""

from __future__ import annotations

import functools
import json
import logging
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger(__name__)

CATALOG_PATH = Path(__file__).resolve().parents[2] / "shared" / "model_catalog.json"
TASKS = ("plan_llm", "video", "image", "tts", "captions", "music", "sfx", "upscale")
FALLBACK_TIER = "6gb"  # no GPU memory known (CPU, Apple unified memory without a figure): be conservative


@functools.lru_cache(maxsize=1)
def load_catalog(path: Optional[str] = None) -> dict[str, Any]:
    return json.loads(Path(path or CATALOG_PATH).read_text(encoding="utf-8"))


def models_by_id(catalog: Optional[dict[str, Any]] = None) -> dict[str, dict[str, Any]]:
    return {m["id"]: m for m in (catalog or load_catalog())["models"]}


def get_model(model_id: Optional[str], catalog: Optional[dict[str, Any]] = None) -> Optional[dict[str, Any]]:
    return models_by_id(catalog).get(model_id or "")


def get_tier(tier_id: Optional[str], catalog: Optional[dict[str, Any]] = None) -> Optional[dict[str, Any]]:
    return next((t for t in (catalog or load_catalog())["tiers"] if t["id"] == tier_id), None)


def tier_for_vram(vram_gb: Optional[float], catalog: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """The tier whose ``[min_vram_gb, max_vram_gb)`` range holds ``vram_gb`` (``None`` = lowest tier).

    Ranges sit between the marketing sizes because drivers report a little less (a 6 GB card shows ~6.0, a 16 GB
    card ~15.9, a 24 GB card ~24.0)."""
    tiers = (catalog or load_catalog())["tiers"]
    if not vram_gb:
        return get_tier(FALLBACK_TIER, catalog) or tiers[0]
    for tier in tiers:
        high = tier.get("max_vram_gb")
        if vram_gb >= tier["min_vram_gb"] and (high is None or vram_gb < high):
            return tier
    return tiers[-1]


def device_vram(device: str, compute: dict[str, Any]) -> Optional[float]:
    dev = next((d for d in compute.get("devices", []) if d.get("id") == device), None)
    mem = dev.get("memory_gb") if dev else None
    return float(mem) if mem else None


def visual_device(settings: Any, compute: dict[str, Any]) -> str:
    from core.gpu_scheduler import resolve_render_lanes

    cfg = {
        "mode": getattr(settings, "gpu_mode", "auto"),
        "primary_visual_device": getattr(settings, "primary_visual_device", "cuda:0"),
        "secondary_audio_llm_device": getattr(settings, "secondary_audio_llm_device", "cuda:1"),
    }
    return resolve_render_lanes(cfg, compute)[1]


def choose_model(task: str, settings: Any, tier: dict[str, Any], catalog: Optional[dict[str, Any]] = None) -> tuple[Optional[dict[str, Any]], str]:
    """``(model, source)`` for one task: the user's choice when it is a supported catalog model of that task,
    else the tier default. ``source`` is ``"choice"`` or ``"tier"``."""
    choices = getattr(settings, "model_choices", None) or {}
    chosen = get_model(choices.get(task), catalog)
    if chosen is not None and chosen.get("task") == task and chosen.get("supported", True):
        return chosen, "choice"
    if choices.get(task):
        log.warning("Model choice %r for %s is unknown or not supported; using the tier default", choices[task], task)
    return get_model(tier["defaults"].get(task), catalog), "tier"


def build_profile(settings: Any, compute: dict[str, Any], catalog: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Everything the renderer, launcher and Settings UI need to know about the active hardware profile."""
    catalog = catalog or load_catalog()
    device = visual_device(settings, compute)
    vram = device_vram(device, compute)
    detected = tier_for_vram(vram, catalog)
    forced = get_tier(getattr(settings, "hardware_tier", None), catalog)
    tier = forced or detected
    models: dict[str, Any] = {}
    for task in TASKS:
        model, source = choose_model(task, settings, tier, catalog)
        models[task] = {"id": model["id"] if model else None, "source": source}
    warnings: list[str] = []
    for task, entry in models.items():
        model = get_model(entry["id"], catalog)
        if model and vram and model.get("min_vram_gb", 0) > vram + 0.5:
            warnings.append(f"{model['name']} ({task}) needs about {model['min_vram_gb']} GB of VRAM; "
                            f"{device} has {vram:g} GB, so it will be slow or fail.")
        if model and model.get("license", {}).get("commercial") == "no":
            warnings.append(f"{model['name']} ({task}) has non-commercial weights: {model['license']['name']}.")
    return {
        "visual_device": device,
        "vram_gb": vram,
        "detected_tier": detected["id"],
        "tier": tier["id"],
        "tier_forced": forced is not None,
        "models": models,
        "video_resolution": tier.get("video_resolution"),
        "comfyui_flags": list(tier.get("comfyui_flags", [])),
        "audio_order": tier.get("audio_order", "after_visual"),
        "unload_between_stages": bool(tier.get("unload_between_stages", True)),
        "unload_llm_before_render": bool(tier.get("unload_llm_before_render", False)),
        "warnings": warnings,
    }


def profile_for_settings(settings: Any) -> dict[str, Any]:
    """:func:`build_profile` with the scheduler's own compute detection."""
    from core.gpu_scheduler import detect_compute_backend

    return build_profile(settings, detect_compute_backend())


def active_model(task: str, settings: Any, compute: Optional[dict[str, Any]] = None) -> Optional[dict[str, Any]]:
    profile = build_profile(settings, compute) if compute is not None else profile_for_settings(settings)
    return get_model(profile["models"][task]["id"])


def model_files(model: dict[str, Any], preset: Optional[str] = None) -> list[dict[str, Any]]:
    """Files a model needs; files tagged with another ``preset`` (e.g. the fast LoRA under quality) are skipped."""
    return [f for f in model.get("files", []) if not f.get("preset") or preset is None or f["preset"] == preset]


def workflow_for(model: dict[str, Any], preset: str) -> tuple[Optional[str], str]:
    """``(workflow file name, variant)`` for a video/image model: the preset's graph if the model has one, else the
    model's other graph (a model with only a quality graph runs it for "fast" too)."""
    flows = model.get("workflows", {})
    if preset in flows:
        return flows[preset], preset
    for name in ("default", "quality", "fast"):
        if name in flows:
            return flows[name], name
    return None, preset


def comfyui_flags_for_vram(vram_gb: Optional[float], tier_id: Optional[str] = None) -> list[str]:
    """ComfyUI launch flags for a tier (forced id first, else from VRAM). Used by ``launch.py``."""
    tier = get_tier(tier_id) or tier_for_vram(vram_gb)
    return list(tier.get("comfyui_flags", []))
