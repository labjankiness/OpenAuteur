"""Licence check for ``POST /api/plan/licence-check`` (Prompt B11 part 3).

Answers one question before a plan is approved: will this plan use a non-commercial model while the video is for a
monetised platform (YouTube, Shorts, TikTok, Reels)? The data comes from ``shared/model_catalog.json`` (each model's
``license.commercial`` and, for the fast preset's step-distillation LoRA, ``preset_licenses.fast``) and the user's
``model_choices``. Read-only: nothing is switched here; the UI offers the alternatives and the user clicks.
"""

from __future__ import annotations

from typing import Any, Optional

from core import model_catalog
from models.plan import ProductionPlan

# Platform presets a creator earns money on. ``custom`` (hand-picked settings) is not assumed to be monetised.
MONETISABLE_PRESETS = frozenset({"youtube", "youtube_shorts", "tiktok", "instagram_reels"})
# Tasks that end up in the finished video (the plan LLM and captions never do).
OUTPUT_TASKS = ("video", "image", "tts", "music", "sfx", "upscale")
_OK = {"yes", "limited"}  # "limited" = commercial use allowed under conditions (revenue cap, attribution)


def tasks_used(plan: ProductionPlan, settings: Any) -> list[str]:
    """Output tasks this plan actually renders: music only with a music prompt, sound effects only when a scene
    lists some, narration only with spoken text, the image model only for a Flux thumbnail."""
    used = ["video"]
    if any(scene.narration.strip() for scene in plan.scenes):
        used.append("tts")
    if plan.audio.music_prompt.strip():
        used.append("music")
    if any(scene.sfx for scene in plan.scenes):
        used.append("sfx")
    if getattr(settings, "thumbnail_source", "frame") == "flux":
        used.append("image")
    used.append("upscale")
    return used


def _offence(task: str, model: dict[str, Any], preset: str) -> Optional[dict[str, Any]]:
    """The non-commercial part of one chosen model, or ``None``. The fast preset's LoRA is judged on its own
    licence: the base weights can be Apache-2.0 while the distillation LoRA is not."""
    fast = (model.get("preset_licenses") or {}).get(preset)
    if fast and fast.get("commercial") == "no":
        return {"task": task, "model_id": model["id"], "name": model["name"], "part": fast.get("part"),
                "licence": fast["name"], "note": fast.get("note"), "url": fast.get("url"), "via_preset": preset}
    lic = model.get("license", {})
    if lic.get("commercial") == "no":
        return {"task": task, "model_id": model["id"], "name": model["name"], "part": None, "licence": lic.get("name", ""),
                "note": lic.get("note"), "url": lic.get("url"), "via_preset": None}
    return None


def _alternatives(task: str, current: dict[str, Any], preset: str, settings: Any, vram: Optional[float],
                  catalog: dict[str, Any]) -> list[dict[str, Any]]:
    """Other supported catalog models of the task that are commercially usable and fit the GPU when its VRAM is
    known: faster first (for video that puts LTX-Video 2B distilled, free below US$10M revenue, ahead of the
    Apache-2.0 Wan 2.2 5B), then fully commercial before limited, then models that need no extra ComfyUI nodes."""
    out = []
    for model in catalog["models"]:
        if model["task"] != task or model["id"] == current["id"] or not model.get("supported", True) or model.get("custom"):
            continue
        commercial = model.get("license", {}).get("commercial")
        if commercial not in _OK or _offence(task, model, preset) is not None:
            continue
        if vram and model.get("min_vram_gb", 0) > vram + 0.5:
            continue
        out.append({"model_id": model["id"], "name": model["name"], "commercial": commercial,
                    "licence": model["license"]["name"], "note": model["license"].get("note"),
                    "speed": model.get("speed"), "verified": bool(model.get("verified")),
                    "_rank": (-(model.get("speed") or 0), bool(model.get("requires_nodes")), commercial != "yes",
                              model.get("min_vram_gb", 0))})
    out.sort(key=lambda m: m["_rank"])
    for item in out:
        del item["_rank"]
    return out


def check_plan(plan: ProductionPlan, settings: Any, profile: dict[str, Any]) -> dict[str, Any]:
    """The licence report for a plan: ``warn`` is true when ``offending`` is non-empty and the platform is monetisable."""
    catalog = model_catalog.catalog_for(settings)
    preset = getattr(settings, "video_preset", "quality") or "quality"
    monetisable = plan.platform_preset in MONETISABLE_PRESETS
    vram = profile.get("vram_gb")
    offending: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []
    for task in tasks_used(plan, settings):
        model = model_catalog.get_model((profile["models"].get(task) or {}).get("id"), catalog)
        offence = _offence(task, model, preset) if model else None
        if offence is None:
            continue
        # A user-supplied fast LoRA (video_fast_lora) has its own licence: only the bundled CausVid one is judged here.
        custom_lora = getattr(settings, "video_fast_lora", None)
        if offence["via_preset"] and custom_lora and "causvid" not in custom_lora.lower():
            continue
        alternatives = _alternatives(task, model, preset, settings, vram, catalog)
        offence["alternatives"] = alternatives
        offending.append(offence)
        if offence["via_preset"] == "fast" and "quality" in model.get("workflows", {}):
            actions.append({"kind": "video_preset", "value": "quality", "task": task, "model_id": model["id"],
                            "label": "Switch to the quality preset (slower, commercial licence)"})
        for alt in alternatives[:2]:
            actions.append({"kind": "model_choice", "value": alt["model_id"], "task": task, "model_id": alt["model_id"],
                            "commercial": alt["commercial"], "label": f"Use {alt['name']}"})
        if task == "music" and not alternatives:
            actions.append({"kind": "clear_music", "value": "", "task": task, "model_id": model["id"],
                            "label": "Render without music"})
    return {
        "platform_preset": plan.platform_preset,
        "monetisable": monetisable,
        "video_preset": preset,
        "offending": offending,
        "warn": bool(offending) and monetisable,
        "actions": actions if monetisable else [],
    }
