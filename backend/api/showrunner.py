"""Showrunner LLM: ``POST /api/plan/generate``.

Calls local Ollama with a JSON-schema constrained ``format`` and returns a *draft*
``ProductionPlan``. This endpoint NEVER schedules rendering (CLAUDE.md rule 2) —
the user must edit/approve the plan via ``POST /api/plan/approve``.
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any, Literal, Optional

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError

from models.plan import ProductionPlan
from models.presets import get_preset
from models.timeline import AspectRatio, PlatformPreset

from . import scheduler_bridge
from .settings_store import load_settings

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/plan", tags=["plan"])

SYSTEM_PROMPT = """You are the Showrunner for OpenAuteur, an AI video studio.
Turn the user's concept into a concise production plan for a short video.
Rules:
- Output ONLY JSON matching the provided schema.
- Each scene is one continuous shot of 2-8 seconds with a vivid, self-contained visual_prompt
  (subject, setting, lighting, style) suitable for a text-to-video diffusion model.
- camera describes the move (e.g. "static", "slow dolly in", "orbit left", "handheld").
- narration is one short sentence spoken by the narrator during that scene. Write it for every scene.
- Set requires_3d=true only when precise 3D camera tracking/geometry is essential.
- Set requires_sim=true only for physics (falling objects, cloth, fluids, collisions) and explain in sim_notes.
- sfx is a list of at most 2 sound effects for the scene (each one is slow to generate).
- music_prompt describes background music; thumbnail.prompt describes a striking thumbnail."""

# The LLM tends to over-produce effects, and each costs minutes on CPU. Users can still add more.
MAX_SFX_PER_SCENE = 2

# JSON schema handed to Ollama's structured-output ``format`` field (LLM-facing subset).
LLM_PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "duration_sec": {"type": "number"},
                    "visual_prompt": {"type": "string"},
                    "camera": {"type": "string"},
                    # minLength: small models skip narration when an empty string is allowed. Users who
                    # want no voiceover clear it in the plan editor.
                    "narration": {"type": "string", "minLength": 8},
                    "on_screen_text": {"type": ["string", "null"]},
                    "requires_3d": {"type": "boolean"},
                    "requires_sim": {"type": "boolean"},
                    "sim_notes": {"type": ["string", "null"]},
                    "sfx": {"type": "array", "items": {"type": "string"}, "maxItems": 2},
                },
                "required": ["duration_sec", "visual_prompt", "camera", "narration", "requires_3d", "requires_sim"],
            },
        },
        "audio": {
            "type": "object",
            "properties": {
                "voice": {"type": "string"},
                "music_prompt": {"type": "string"},
                "generate_captions": {"type": "boolean"},
            },
            "required": ["music_prompt"],
        },
        "thumbnail": {
            "type": "object",
            "properties": {"prompt": {"type": "string"}},
            "required": ["prompt"],
        },
    },
    "required": ["title", "scenes", "audio", "thumbnail"],
}


class GeneratePlanRequest(BaseModel):
    concept: str = Field(min_length=1, max_length=4000)
    project_id: str = "proj_001"
    aspect_ratio: AspectRatio = "16:9"
    target_duration_sec: float = Field(default=16.0, gt=0, le=600)
    scene_count: Optional[int] = Field(default=None, ge=1, le=40)
    platform_preset: PlatformPreset = "custom"
    allow_mock: bool = True
    history: list[dict[str, str]] = Field(default_factory=list, description="Prior chat turns {role, content}")


class GeneratePlanResponse(BaseModel):
    plan: ProductionPlan
    source: Literal["ollama", "mock"]
    model: Optional[str] = None
    warning: Optional[str] = None


def _new_plan_id() -> str:
    return f"plan_{uuid.uuid4().hex[:8]}"


def normalize_plan(raw: dict[str, Any], req: GeneratePlanRequest, source: Literal["ollama", "mock"]) -> ProductionPlan:
    """Fill server-owned fields (ids, ordering, status) and validate."""
    scenes = []
    for index, scene in enumerate(raw.get("scenes") or [], start=1):
        if not isinstance(scene, dict):
            continue
        duration = scene.get("duration_sec") or 4.0
        scenes.append(
            {
                **scene,
                "id": f"scene_{index:02d}",
                "order": index,
                "duration_sec": min(max(float(duration), 1.0), 60.0),
                "sfx": [str(s) for s in scene.get("sfx") or []][:MAX_SFX_PER_SCENE],
            }
        )
    return ProductionPlan.model_validate(
        {
            **raw,
            "plan_id": _new_plan_id(),
            "project_id": req.project_id,
            "status": "draft",
            "source": source,
            "concept": req.concept,
            "aspect_ratio": req.aspect_ratio,
            "platform_preset": req.platform_preset,
            "title": raw.get("title") or "Untitled OpenAuteur Production",
            "scenes": scenes,
        }
    )


def mock_plan(req: GeneratePlanRequest) -> ProductionPlan:
    count = req.scene_count or max(1, min(8, round(req.target_duration_sec / 4)))
    per_scene = round(req.target_duration_sec / count, 2)
    concept = req.concept.strip()
    beats = ["Establishing shot", "Detail close-up", "Character moment", "Rising action", "Reveal", "Closing wide shot"]
    cameras = ["slow dolly in", "static", "handheld", "orbit left", "crane up", "slow dolly out"]
    raw = {
        "title": concept[:60] or "Untitled",
        "scenes": [
            {
                "duration_sec": per_scene,
                "visual_prompt": f"{beats[i % len(beats)]}: {concept}, cinematic lighting, high detail",
                "camera": cameras[i % len(cameras)],
                "narration": "",
                "requires_3d": False,
                "requires_sim": False,
                "sfx": [],
            }
            for i in range(count)
        ],
        "audio": {"voice": "af_heart", "music_prompt": f"Cinematic underscore for: {concept}", "generate_captions": True},
        "thumbnail": {"prompt": f"Striking key art for: {concept}, bold composition, title space"},
    }
    return normalize_plan(raw, req, "mock")


def _platform_hint(preset_id: str) -> str:
    """What the Showrunner should keep in mind for the platform (short-form needs a fast hook)."""
    preset = get_preset(preset_id)
    if preset is None:
        return ""
    if preset["aspect_ratio"] == "16:9":
        return f"\nThis is a {preset['label']} video: open with a clear hook, then build."
    return (
        f"\nThis is a vertical short-form video for {preset['label']}: grab attention in the first 2 seconds, "
        "keep shots short and punchy, keep the subject in the centre of the tall 9:16 frame, and end on a strong beat."
    )


def _user_prompt(req: GeneratePlanRequest) -> str:
    count = f"exactly {req.scene_count}" if req.scene_count else "an appropriate number of"
    return (
        f"Concept: {req.concept}\n"
        f"Aspect ratio: {req.aspect_ratio}. Target total duration: about {req.target_duration_sec:g} seconds "
        f"using {count} scenes."
        f"{_platform_hint(req.platform_preset)}"
    )


async def call_ollama(req: GeneratePlanRequest, base_url: str, model: str, timeout: float = 120.0) -> dict[str, Any]:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages += [m for m in req.history if m.get("role") in {"user", "assistant"} and m.get("content")]
    messages.append({"role": "user", "content": _user_prompt(req)})
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "format": LLM_PLAN_SCHEMA,
        "options": {"temperature": 0.7},
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(f"{base_url.rstrip('/')}/api/chat", json=payload)
        response.raise_for_status()
        content = response.json().get("message", {}).get("content", "")
    return json.loads(content)


def _prewarm(plan: ProductionPlan, settings: Any) -> None:
    """Start loading the plan's audio models while the user reviews it (models only, no rendering)."""
    try:
        scheduler_bridge.prewarm_audio(plan, settings)
    except Exception as exc:  # noqa: BLE001 - a pre-warm problem must never fail plan generation
        log.warning("Audio pre-warm not started: %s", exc)


@router.post("/generate", response_model=GeneratePlanResponse)
async def generate_plan(req: GeneratePlanRequest) -> GeneratePlanResponse:
    response = await _generate(req)
    _prewarm(response.plan, load_settings())
    return response


async def _generate(req: GeneratePlanRequest) -> GeneratePlanResponse:
    settings = load_settings()
    try:
        raw = await call_ollama(req, settings.ollama_url, settings.ollama_model)
        plan = normalize_plan(raw, req, "ollama")
        return GeneratePlanResponse(plan=plan, source="ollama", model=settings.ollama_model)
    except (httpx.HTTPError, json.JSONDecodeError, ValidationError, TypeError, ValueError) as exc:
        reason = f"{type(exc).__name__}: {exc}"
        log.warning("Ollama plan generation failed (%s)", reason)
        if not req.allow_mock:
            raise HTTPException(status_code=502, detail=f"Ollama plan generation failed: {reason}") from exc
        return GeneratePlanResponse(
            plan=mock_plan(req),
            source="mock",
            warning=f"Ollama unavailable or returned invalid JSON ({reason}); using a template plan.",
        )
