"""Hardware tiers and per-task model choice (Prompt B10), read from ``shared/model_catalog.json``.

* Tiers are **VRAM groups** (``6gb`` / ``12gb`` / ``16gb`` / ``24gb`` / ``48gb``): every model is listed under the
  group its ``min_vram_gb`` falls in (:func:`vram_group`). Any model can be picked on any GPU; the group that matches
  the detected GPU (:func:`tier_for_vram`) only supplies the *recommended* defaults, ComfyUI flags and video size.
* :func:`build_profile` combines that recommendation with the user's ``model_choices`` into the model the renderer
  uses for each task, with warnings (never restrictions) for models above the GPU's VRAM or with licence limits.
* ``custom_models`` (Settings) adds Hugging Face files on top of a bundled graph (:func:`custom_entries`), e.g. a
  GGUF quantisation of Wan or Flux loaded through the ComfyUI-GGUF node.

The catalog is plain JSON so the launcher, the API and the frontend (and Prompt A11's chat-model picker) read the
same tiers. Nothing here downloads or starts anything.
"""

from __future__ import annotations

import copy
import functools
import json
import logging
import re
from pathlib import Path, PurePosixPath
from typing import Any, Optional

log = logging.getLogger(__name__)

CATALOG_PATH = Path(__file__).resolve().parents[2] / "shared" / "model_catalog.json"
TASKS = ("plan_llm", "video", "image", "tts", "captions", "music", "sfx", "upscale")
FALLBACK_TIER = "6gb"  # no GPU memory known (CPU, Apple unified memory without a figure): be conservative


@functools.lru_cache(maxsize=1)
def load_catalog(path: Optional[str] = None) -> dict[str, Any]:
    return json.loads(Path(path or CATALOG_PATH).read_text(encoding="utf-8"))


GGUF_NODE = {"class_type": "UnetLoaderGGUF", "package": "ComfyUI-GGUF", "url": "https://github.com/city96/ComfyUI-GGUF"}
REPO_RE = re.compile(r"^[A-Za-z0-9][\w.-]*/[\w.-]+$")
FILE_RE = re.compile(r"^[\w.-]+(/[\w.-]+)*\.(gguf|safetensors)$")
CUSTOM_PREFIX = "custom:"


def models_by_id(catalog: Optional[dict[str, Any]] = None) -> dict[str, dict[str, Any]]:
    return {m["id"]: m for m in (catalog or load_catalog())["models"]}


def get_model(model_id: Optional[str], catalog: Optional[dict[str, Any]] = None) -> Optional[dict[str, Any]]:
    return models_by_id(catalog).get(model_id or "")


def vram_group(model: dict[str, Any], catalog: Optional[dict[str, Any]] = None) -> str:
    """Id of the VRAM group (tier) a model is listed under: the one its ``min_vram_gb`` falls in."""
    return tier_for_vram(max(float(model.get("min_vram_gb") or 0), 0.1), catalog)["id"]


# --------------------------------------------------------------------------- user-added Hugging Face models
def _main_file(model: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The one diffusion-model / checkpoint file a custom file can replace (None for multi-expert models)."""
    mains = [f for f in model.get("files", []) if f["folder"] in {"diffusion_models", "unet", "checkpoints"}]
    return mains[0] if len(mains) == 1 else None


def custom_bases(catalog: Optional[dict[str, Any]] = None) -> list[dict[str, Any]]:
    """Bundled video/image models whose graph can load a user-added file in place of their main model file.
    Checkpoint graphs (model + text encoder + VAE in one file) only take another ``.safetensors`` checkpoint."""
    out = []
    for model in (catalog or load_catalog())["models"]:
        main = _main_file(model)
        if model.get("custom"):
            continue  # a user-added model is not a base for another one
        if model.get("engine") == "comfyui" and model["task"] in {"video", "image"} and model.get("supported", True) and main:
            out.append({"id": model["id"], "task": model["task"], "name": model["name"], "main_file": main["file"],
                        "accepts": [".safetensors"] if main["folder"] == "checkpoints" else [".gguf", ".safetensors"]})
    return out


def validate_custom(task: str, base_id: str, repo: str, file: str, catalog: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Check a user-added model; returns the base entry from :func:`custom_bases`. Raises ``ValueError``."""
    if not REPO_RE.match(repo or ""):
        raise ValueError("Hugging Face repo must look like owner/name.")
    if not FILE_RE.match(file or "") or ".." in file:
        raise ValueError("File must be a .gguf or .safetensors path inside the repo, e.g. folder/model-Q4_K_M.gguf.")
    base = next((b for b in custom_bases(catalog) if b["id"] == base_id), None)
    if base is None or base["task"] != task:
        raise ValueError(f"{base_id!r} can't be used as the workflow for a {task} model.")
    if PurePosixPath(file).suffix not in base["accepts"]:
        raise ValueError(f"{base['name']} loads a checkpoint, so it needs a .safetensors file.")
    return base


def custom_entries(settings: Any, catalog: Optional[dict[str, Any]] = None) -> list[dict[str, Any]]:
    """Catalog-shaped entries for ``settings.custom_models``: a copy of the base model with its main file replaced
    (``replaces`` tells the visual worker which loader value to swap) and the licence marked unknown."""
    catalog = catalog or load_catalog()
    base_models = models_by_id(catalog)
    out = []
    for item in getattr(settings, "custom_models", None) or []:
        base = base_models.get(item.get("base", ""))
        main = _main_file(base) if base else None
        if base is None or main is None:
            continue
        name = PurePosixPath(item["file"]).name
        gguf = name.endswith(".gguf")
        entry = copy.deepcopy(base)
        new_file = {"folder": "unet" if gguf else main["folder"], "file": name, "size_gb": float(item.get("size_gb") or 0),
                    "url": f"https://huggingface.co/{item['repo']}/resolve/main/{item['file']}"}
        if gguf:
            new_file["check_folder"] = "unet_gguf"
        entry["files"] = [new_file if f is main or f == main else f for f in base["files"]]
        entry.update(
            id=item["id"], name=item.get("name") or name, base=base["id"], custom=True, verified=False,
            source=f"https://huggingface.co/{item['repo']}", replaces={main["file"]: name},
            size_gb=round(sum(f["size_gb"] for f in entry["files"]), 2),
            min_vram_gb=max(base.get("min_vram_gb", 0) if not gguf else 0, round(new_file["size_gb"] + 1.5)),
            license={"name": "See the model page", "commercial": "unknown", "url": f"https://huggingface.co/{item['repo']}"},
            notes=f"Added from Hugging Face; runs on the {base['name']} workflow. VRAM need is estimated from the file size.",
        )
        if gguf and GGUF_NODE not in entry.get("requires_nodes", []):
            entry["requires_nodes"] = [*entry.get("requires_nodes", []), GGUF_NODE]
        out.append(entry)
    return out


def catalog_for(settings: Any) -> dict[str, Any]:
    """The bundled catalog plus the user's added models."""
    catalog = load_catalog()
    extra = custom_entries(settings, catalog)
    return {**catalog, "models": catalog["models"] + extra} if extra else catalog


def find_model(model_id: Optional[str], settings: Any) -> Optional[dict[str, Any]]:
    return get_model(model_id, catalog_for(settings))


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


def mac_tier(tier: dict[str, Any]) -> dict[str, Any]:
    """The tier with its Apple Silicon overrides (``tier["mac"]``) applied: defaults, resolution, ComfyUI flags."""
    mac = tier.get("mac") or {}
    if not mac:
        return tier
    # Unified memory: the chat model (Ollama) and ComfyUI share it, so always unload the chat model before a render
    # and between stages, whatever the tier (a loaded 7B model made every clip fail on a 32 GB M1 Max).
    out = {**tier, "defaults": {**tier["defaults"], **(mac.get("defaults") or {})}, "platform": "mac",
           "unload_llm_before_render": True, "unload_between_stages": True}
    for key in ("video_resolution", "comfyui_flags"):
        if key in mac:
            out[key] = mac[key]
    return out


def choose_model(task: str, settings: Any, tier: dict[str, Any], catalog: Optional[dict[str, Any]] = None) -> tuple[Optional[dict[str, Any]], str]:
    """``(model, source)`` for one task: the user's choice when it is a supported catalog model of that task,
    else the tier default. ``source`` is ``"choice"`` or ``"tier"``."""
    choices = getattr(settings, "model_choices", None) or {}
    catalog = catalog or catalog_for(settings)
    chosen = get_model(choices.get(task), catalog)
    if chosen is not None and chosen.get("task") == task and chosen.get("supported", True):
        return chosen, "choice"
    if choices.get(task):
        log.warning("Model choice %r for %s is unknown or not supported; using the tier default", choices[task], task)
    return get_model(tier["defaults"].get(task), catalog), "tier"


def build_profile(settings: Any, compute: dict[str, Any], catalog: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Everything the renderer, launcher and Settings UI need to know: the recommended VRAM group for this GPU,
    the model used per task (choice or recommendation) and warnings. Nothing is restricted."""
    catalog = catalog or catalog_for(settings)
    device = visual_device(settings, compute)
    vram = device_vram(device, compute)
    tier = tier_for_vram(vram, catalog)
    if compute.get("backend") == "mps" or device == "mps":
        tier = mac_tier(tier)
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
        if model and model.get("license", {}).get("commercial") == "unknown":
            warnings.append(f"{model['name']} ({task}) was added by you: check its licence on {model['source']}.")
    return {
        "visual_device": device,
        "vram_gb": vram,
        "tier": tier["id"],
        "platform": tier.get("platform"),  # "mac" when the Apple Silicon overrides were applied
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
    return find_model(profile["models"][task]["id"], settings)


def apply_replacements(workflow: dict[str, Any], model: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Swap a custom model's file into its base graph, switching the loader node between ``UNETLoader`` and
    ``UnetLoaderGGUF`` when the file type changes."""
    replaces = (model or {}).get("replaces") or {}
    if not replaces:
        return workflow
    out = copy.deepcopy(workflow)
    for node in out.values():
        inputs = node.get("inputs", {})
        for key, value in list(inputs.items()):
            if isinstance(value, str) and value in replaces:
                new = replaces[value]
                inputs[key] = new
                if new.endswith(".gguf") and node.get("class_type") == "UNETLoader":
                    node["class_type"] = "UnetLoaderGGUF"
                    inputs.pop("weight_dtype", None)
                elif not new.endswith(".gguf") and node.get("class_type") == "UnetLoaderGGUF":
                    node["class_type"] = "UNETLoader"
                    inputs.setdefault("weight_dtype", "default")
    return out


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


def comfyui_flags_for_vram(vram_gb: Optional[float]) -> list[str]:
    """ComfyUI launch flags recommended for a GPU of this size (``launch.py`` has a standard-library copy)."""
    return list(tier_for_vram(vram_gb).get("comfyui_flags", []))
