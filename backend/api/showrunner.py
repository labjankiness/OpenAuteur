"""Showrunner LLM: ``POST /api/plan/generate`` and ``POST /api/prompt/polish``.

Asks the chosen LLM provider (``backend/providers/llm.py``: local Ollama by default, or an
OpenAI-compatible local server, a cloud API or the user's signed-in Codex CLI) for JSON that
matches ``LLM_PLAN_SCHEMA`` and returns a *draft* ``ProductionPlan``. An invalid answer is
retried once, then the next provider in ``settings.llm_fallbacks`` is tried, then the
template plan. This endpoint NEVER schedules rendering (CLAUDE.md rule 2) — the user must
edit/approve the plan via ``POST /api/plan/approve``.
"""

from __future__ import annotations

import json
import logging
import math
import re
import uuid
from typing import Any, Optional

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError

from models.plan import PlanSource, ProductionPlan
from models.presets import get_preset
from models.timeline import AspectRatio, PlatformPreset
from providers import llm as llm_providers
from workers.audio_worker import KOKORO_VOICES, kokoro_voice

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
- Video models cannot write: a visual_prompt must NEVER contain words to be shown, quoted text, labels, titles,
  signs, captions or readable writing on paper/screens. Describe pages and screens as blank or covered in abstract
  scribbles and colour blocks. Put any words the viewer should read in on_screen_text (max 6 words), which the
  editor draws as a crisp overlay.
- camera describes the move (e.g. "static", "slow dolly in", "orbit left", "handheld").
- narration is one short sentence spoken by the narrator during that scene. Write it for every scene.
- Set requires_3d=true only when precise 3D camera tracking/geometry is essential.
- Set requires_sim=true only for physics (falling objects, cloth, fluids, collisions) and explain in sim_notes.
- sfx is a list of at most 2 sound effects for the scene (each one is slow to generate).
- audio.voice is one of the Kokoro voice ids in the schema (af_heart is the default).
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
                # Kokoro voice ids only: small models otherwise write "calm male narrator".
                "voice": {"type": "string", "enum": list(KOKORO_VOICES)},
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


MAX_LENGTH_SEC = 36_000  # 10 hours: the user's own hardware decides how long is too long
MAX_PLAN_SCENES = 40


class GeneratePlanRequest(BaseModel):
    concept: str = Field(min_length=1, max_length=4000)
    project_id: str = "proj_001"
    aspect_ratio: AspectRatio = "16:9"
    # Up to 10 hours: it is the user's own hardware. One plan holds at most MAX_PLAN_SCENES x 60 s (see scene_count_for).
    target_duration_sec: float = Field(default=16.0, gt=0, le=MAX_LENGTH_SEC)
    scene_count: Optional[int] = Field(default=None, ge=1, le=MAX_PLAN_SCENES)
    platform_preset: PlatformPreset = "custom"
    allow_mock: bool = True
    history: list[dict[str, str]] = Field(default_factory=list, description="Prior chat turns {role, content}")


class GeneratePlanResponse(BaseModel):
    plan: ProductionPlan
    source: PlanSource
    model: Optional[str] = None
    warning: Optional[str] = None
    # Provider ids tried before the one that answered, with why each failed
    attempts: list[dict[str, str]] = Field(default_factory=list)
    # Set when sound effects and music were left out because no sound model is installed
    sound_note: Optional[str] = None


SOUND_NOTE = "No sound model is installed, so this plan has no music or sound effects (voice and captions are kept)."


def without_sound(response: "GeneratePlanResponse") -> "GeneratePlanResponse":
    """Leave out music and SFX the app can't make: they would only show up as red failed clips."""
    from workers.audio_client import sound_model_available

    if sound_model_available(load_settings()):
        return response
    plan = response.plan
    if not plan.audio.music_prompt and not any(s.sfx for s in plan.scenes):
        return response
    stripped = plan.model_copy(update={
        "scenes": [s.model_copy(update={"sfx": []}) for s in plan.scenes],
        "audio": plan.audio.model_copy(update={"music_prompt": ""}),
    })
    return response.model_copy(update={"plan": stripped, "sound_note": SOUND_NOTE})


def _new_plan_id() -> str:
    return f"plan_{uuid.uuid4().hex[:8]}"


LENGTH_TOLERANCE = 0.15


def scene_count_for(target_sec: float) -> int:
    """Scenes for a length: ~4 s each up to 8 scenes (Shorts and ads), then about one per minute, at most
    MAX_PLAN_SCENES (each scene is at most 60 s, so one plan reaches MAX_PLAN_SCENES minutes)."""
    if target_sec <= 8 * 60:
        return max(1, min(8, round(target_sec / 4)))
    return min(MAX_PLAN_SCENES, math.ceil(target_sec / 60))


def _fit_to_target(scenes: list[dict[str, Any]], target: float) -> None:
    """Scale scene lengths so they add up to the length the user asked for (small models ignore it:
    qwen2.5:7b returned a 2 s scene for a 4 s request). Within 15% is left alone."""
    total = sum(s["duration_sec"] for s in scenes)
    if not scenes or total <= 0 or abs(total - target) <= LENGTH_TOLERANCE * target:
        return
    factor = target / total
    for s in scenes:
        s["duration_sec"] = round(min(max(s["duration_sec"] * factor, 1.0), 60.0), 2)


# Quoted words ('CORE FORMULAS', "Exam day? 1 page.") and "Text overlay: ..." sentences in a visual prompt make the
# video model draw garbled pseudo-letters. Small LLMs write them despite the rule above, so strip them here.
_QUOTED = re.compile(r"""(?:"([^"]{2,80})"|\u201c([^\u201d]{2,80})\u201d|(?<![A-Za-z])'([^']{2,80})'(?![A-Za-z]))""")
# "Text overlay: "Exam day? 1 page. Done."" - the quoted part may hold its own . or ?, so it is matched whole.
_TEXT_SENTENCE = re.compile(
    r"(?:^|(?<=[.!?]))\s*(?:text overlay|on-screen text|overlay text|caption|title card|text reads)\b"
    r"""[^.!?"“]*(?:(?:"[^"]*"|“[^”]*”)[.!?]?|[.!?]|$)""",
    re.I,
)
# What a removed label leaves behind: "(left)", "(center)", "()".
_ORPHAN_PARENS = re.compile(r"\s*\((?:\s*(?:left|right|center|centre|top|bottom|middle)\s*)?\)", re.I)
_WRITING_WORDS = re.compile(
    r"\b(sheet|page|paper|notes?|notebook|slides?|whiteboard|blackboard|screen|sign|poster|label(?:ed|led)?|book"
    r"|formulas?|equations?|sections?|checklist)\b",
    re.I,
)

MAX_VISUAL_PROMPT_CHARS = 4000
NO_TEXT_HINT = "blank pages and screens with abstract scribbles, no readable writing"


def strip_drawn_text(visual_prompt: str) -> tuple[str, list[str]]:
    """Remove words meant to be read from a visual prompt. Returns the cleaned prompt and the removed phrases."""
    removed: list[str] = []
    # Cap the length so the text regexes stay fast on any input (CodeQL py/polynomial-redos). Image models read
    # far fewer tokens than this anyway.
    visual_prompt = visual_prompt[:MAX_VISUAL_PROMPT_CHARS]
    for m in _TEXT_SENTENCE.finditer(visual_prompt):
        quoted = [g for q in _QUOTED.finditer(m.group(0)) for g in q.groups() if g]
        removed.extend(quoted or [m.group(0).split(":", 1)[-1].strip(" .")])
    text = _TEXT_SENTENCE.sub(" ", visual_prompt)

    def drop(m: re.Match[str]) -> str:
        removed.append(next(g for g in m.groups() if g))
        return ""

    text = _QUOTED.sub(drop, text)
    text = _ORPHAN_PARENS.sub("", text)
    text = re.sub(r"\s+([,.;:])", r"\1", re.sub(r"\s{2,}", " ", text)).strip(" ,;:")
    while (tidy := re.sub(r"[,;:]\s*([,;:.])", r"\1", text)) != text:  # "borders: , , ." -> "borders."
        text = tidy
    if _WRITING_WORDS.search(text) and NO_TEXT_HINT not in text:
        text = f"{text.rstrip('. ')}, {NO_TEXT_HINT}"
    return text, [r.strip() for r in removed if r.strip()]


# Video settings small models copy into sound prompts ("Uplifting music, 1920x1080, 9:16 aspect ratio").
_VIDEO_SPECS = re.compile(
    r"\s*,?\s*(?:\b\d{3,4}\s*[x×]\s*\d{3,4}\b|\b\d{1,2}\s*:\s*\d{1,2}\b(?:\s*aspect\s*ratio)?|\baspect\s*ratio\b"
    r"|\b(?:4k|8k|2160p|1440p|1080p|720p|480p|360p)\b|\b\d{2,3}\s*fps\b)",
    re.I,
)


def clean_sound_prompt(text: str) -> str:
    cleaned = _VIDEO_SPECS.sub("", text)
    return re.sub(r"\s*,\s*(?:,\s*)+", ", ", cleaned).strip(" ,.")


def normalize_plan(raw: dict[str, Any], req: GeneratePlanRequest, source: PlanSource) -> ProductionPlan:
    """Fill server-owned fields (ids, ordering, status) and validate."""
    scenes = []
    for index, scene in enumerate(raw.get("scenes") or [], start=1):
        if not isinstance(scene, dict):
            continue
        duration = scene.get("duration_sec") or 4.0
        visual, words = strip_drawn_text(str(scene.get("visual_prompt") or ""))
        on_screen = scene.get("on_screen_text") or (words[0] if words else None)
        scenes.append(
            {
                **scene,
                "visual_prompt": visual or str(scene.get("visual_prompt") or ""),
                "on_screen_text": on_screen,
                "id": f"scene_{index:02d}",
                "order": index,
                "duration_sec": min(max(float(duration), 1.0), 60.0),
                "sfx": [c for c in (clean_sound_prompt(str(s)) for s in scene.get("sfx") or []) if c][:MAX_SFX_PER_SCENE],
            }
        )
    if req.scene_count and len(scenes) > req.scene_count:
        # Small models ignore "exactly N scenes" (qwen2.5:7b made 2 for 1); keep the first N.
        scenes = scenes[: req.scene_count]
    _fit_to_target(scenes, req.target_duration_sec)
    audio = raw.get("audio")
    if isinstance(audio, dict) and "voice" in audio:
        # Providers without structured output may still answer free text ("calm narrator"): fall back to the default.
        raw = {**raw, "audio": {**audio, "voice": kokoro_voice(str(audio["voice"] or ""))}}
    audio = raw.get("audio")
    if isinstance(audio, dict) and audio.get("music_prompt"):
        raw = {**raw, "audio": {**audio, "music_prompt": clean_sound_prompt(str(audio["music_prompt"]))}}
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


ROLE_PREFIX = re.compile(r"^(act as|you are|imagine you are|pretend|write|create|make|generate|produce|keep|structure|use|format)\b", re.I)


def concept_subject(concept: str, max_words: int = 12) -> str:
    """A short subject for the template plan, so a long instruction-style prompt ("Act as a TikTok strategist...
    Write a 30-second video about X. Keep the tone...") becomes "X" instead of being pasted into every scene."""
    text = " ".join(concept.split())
    quoted = re.search(r'["“]([^"”]{8,200})["”]', text)
    if quoted:
        subject = quoted.group(1)
    else:
        about = re.search(r"\b(?:about|on the topic of|concept:|topic:)\s+(.{8,200}?)(?:[.!?]|$)", text, re.I)
        sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s+", text) if x.strip()]
        plain = [x for x in sentences if not ROLE_PREFIX.match(x)]
        subject = about.group(1) if about else (plain[0] if plain else (sentences[0] if sentences else ""))
    words = subject.strip(" .!?:;").split()
    short = " ".join(words[:max_words])
    return short + ("…" if len(words) > max_words else "")


def mock_plan(req: GeneratePlanRequest) -> ProductionPlan:
    count = req.scene_count or scene_count_for(req.target_duration_sec)
    per_scene = round(req.target_duration_sec / count, 2)
    subject = concept_subject(req.concept) or "the idea"
    beats = ["Establishing shot", "Detail close-up", "Character moment", "Rising action", "Reveal", "Closing wide shot"]
    cameras = ["slow dolly in", "static", "handheld", "orbit left", "crane up", "slow dolly out"]
    raw = {
        "title": (subject[:1].upper() + subject[1:])[:60] or "Untitled",
        "scenes": [
            {
                "duration_sec": per_scene,
                "visual_prompt": f"{beats[i % len(beats)]} illustrating {subject}, cinematic lighting, high detail, no text",
                "camera": cameras[i % len(cameras)],
                "narration": "",
                "requires_3d": False,
                "requires_sim": False,
                "sfx": [],
            }
            for i in range(count)
        ],
        "audio": {"voice": "af_heart", "music_prompt": "Upbeat modern background music, steady beat, no vocals", "generate_captions": True},
        "thumbnail": {"prompt": f"Striking key art about {subject}, bold composition, title space"},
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
    count = (f"exactly {req.scene_count}" if req.scene_count
             else f"about {scene_count_for(req.target_duration_sec)}" if req.target_duration_sec > 8 * 60
             else "an appropriate number of")
    return (
        f"Concept: {req.concept}\n"
        f"Aspect ratio: {req.aspect_ratio}. Target total duration: about {req.target_duration_sec:g} seconds "
        f"using {count} scenes."
        f"{_platform_hint(req.platform_preset)}"
    )


def _chat_messages(req: GeneratePlanRequest) -> list[dict[str, str]]:
    messages = [
        {"role": m["role"], "content": m["content"]}
        for m in req.history
        if m.get("role") in {"user", "assistant"} and m.get("content")
    ]
    messages.append({"role": "user", "content": _user_prompt(req)})
    return messages


def provider_chain(first: Optional[str], settings: Any) -> list[str]:
    """The chosen provider, then the fallbacks, without repeats."""
    chain: list[str] = []
    for pid in [first or settings.llm_provider, *settings.llm_fallbacks]:
        if pid and pid not in chain and pid != "mock":
            chain.append(pid)
    return chain


async def ask_provider_for_plan(provider: llm_providers.LLMProvider, req: GeneratePlanRequest, settings: Any) -> ProductionPlan:
    """One provider: ask, validate with ``normalize_plan``, retry once on invalid JSON / plan."""
    llm_req = llm_providers.LLMRequest(system=SYSTEM_PROMPT, messages=_chat_messages(req), schema=LLM_PLAN_SCHEMA)
    last: Exception = ValueError("no answer")
    for _attempt in range(2):
        text = await provider.run(llm_req, settings, settings.llm_timeout_sec)
        try:
            raw = json.loads(llm_providers.extract_json_text(text))
            if not isinstance(raw, dict):
                raise TypeError("the answer is not a JSON object")
            return normalize_plan(raw, req, provider.id)  # type: ignore[arg-type]
        except (json.JSONDecodeError, ValidationError, TypeError, ValueError) as exc:
            last = exc
            log.info("%s returned an invalid plan (%s); retrying once", provider.id, type(exc).__name__)
    raise last


async def call_ollama(req: GeneratePlanRequest, base_url: str, model: str, timeout: float = 120.0) -> dict[str, Any]:
    """Back-compat helper: one Ollama call returning the raw plan dict."""
    from models.settings import AppSettings

    settings = AppSettings(ollama_url=base_url, ollama_model=model)
    text = await llm_providers.get("ollama").generate_json(
        llm_providers.LLMRequest(system=SYSTEM_PROMPT, messages=_chat_messages(req), schema=LLM_PLAN_SCHEMA), settings, timeout
    )
    return json.loads(text)


def _prewarm(plan: ProductionPlan, settings: Any) -> None:
    """Start loading the plan's audio models while the user reviews it (models only, no rendering)."""
    try:
        scheduler_bridge.prewarm_audio(plan, settings)
    except Exception as exc:  # noqa: BLE001 - a pre-warm problem must never fail plan generation
        log.warning("Audio pre-warm not started: %s", exc)


@router.post("/generate", response_model=GeneratePlanResponse)
async def generate_plan(req: GeneratePlanRequest) -> GeneratePlanResponse:
    response = without_sound(await _generate(req))
    _prewarm(response.plan, load_settings())
    return response


def _short(exc: Exception) -> str:
    text = str(exc) or type(exc).__name__
    return text if isinstance(exc, llm_providers.ProviderError) else f"{type(exc).__name__}: {text}"


async def _generate(req: GeneratePlanRequest) -> GeneratePlanResponse:
    settings = load_settings()
    attempts: list[dict[str, str]] = []
    for pid in provider_chain(None, settings):
        try:
            provider = llm_providers.get(pid)
            plan = await ask_provider_for_plan(provider, req, settings)
        except (llm_providers.ProviderError, httpx.HTTPError, json.JSONDecodeError, ValidationError, TypeError, ValueError) as exc:
            reason = _short(exc)
            log.warning("Plan drafting with %s failed (%s)", pid, reason)
            attempts.append({"provider": pid, "error": reason})
            continue
        warning = None
        if attempts:
            warning = "Used " + provider.label + " because " + "; ".join(f"{a['provider']} failed ({a['error']})" for a in attempts)
        return GeneratePlanResponse(plan=plan, source=provider.id, model=provider.model(settings) or None, warning=warning, attempts=attempts)  # type: ignore[arg-type]

    reasons = "; ".join(f"{a['provider']}: {a['error']}" for a in attempts) or "no provider configured"
    if not req.allow_mock:
        raise HTTPException(status_code=502, detail=f"Plan generation failed: {reasons}")
    return GeneratePlanResponse(
        plan=mock_plan(req),
        source="mock",
        warning=f"No AI provider answered ({reasons}); using a template plan.",
        attempts=attempts,
    )


# --------------------------------------------------------------------------- prompt polishing
POLISH_SYSTEM_PROMPT = """You improve prompts for a text-to-video / text-to-image diffusion model.
Rewrite the user's prompt into one vivid, self-contained paragraph: subject, action, setting,
lighting, lens/camera, style. Keep the user's intent and any names; do not add text overlays.
Output ONLY JSON matching the schema."""

POLISH_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"prompt": {"type": "string", "minLength": 8}},
    "required": ["prompt"],
}

polish_router = APIRouter(prefix="/api/prompt", tags=["plan"])


class PolishRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)
    context: Optional[str] = Field(default=None, max_length=4000, description="e.g. the plan concept")


class PolishResponse(BaseModel):
    prompt: str
    source: str
    model: Optional[str] = None
    attempts: list[dict[str, str]] = Field(default_factory=list)


@polish_router.post("/polish", response_model=PolishResponse)
async def polish_prompt(req: PolishRequest) -> PolishResponse:
    """Rewrite one visual prompt with the prompt-polishing provider (text only; renders nothing)."""
    settings = load_settings()
    user = f"Prompt: {req.prompt}" + (f"\nContext: {req.context}" if req.context else "")
    llm_req = llm_providers.LLMRequest(
        system=POLISH_SYSTEM_PROMPT, messages=[{"role": "user", "content": user}], schema=POLISH_SCHEMA,
        schema_name="polished_prompt", max_tokens=1024,
    )
    attempts: list[dict[str, str]] = []
    for pid in provider_chain(settings.llm_polish_provider, settings):
        try:
            provider = llm_providers.get(pid)
            raw = json.loads(llm_providers.extract_json_text(await provider.run(llm_req, settings, settings.llm_timeout_sec)))
            text = str(raw.get("prompt") or "").strip() if isinstance(raw, dict) else ""
            if len(text) < 8:
                raise ValueError("empty prompt")
        except (llm_providers.ProviderError, httpx.HTTPError, json.JSONDecodeError, TypeError, ValueError) as exc:
            attempts.append({"provider": pid, "error": _short(exc)})
            continue
        return PolishResponse(prompt=text, source=provider.id, model=provider.model(settings) or None, attempts=attempts)
    reasons = "; ".join(f"{a['provider']}: {a['error']}" for a in attempts) or "no provider configured"
    raise HTTPException(status_code=502, detail=f"Prompt polishing failed: {reasons}")


# --------------------------------------------------------------------------- chat mode
CHAT_SYSTEM_PROMPT = """You are the Showrunner for OpenAuteur, an AI video studio, in brainstorming mode.
Help the user shape a short video: hooks, angles, scripts, titles, pacing, platform tips. Be concise and
practical. You cannot render or draft a production plan here: when the idea is ready, tell the user to switch
to Plan, Auto or Bypass mode and press the button. Answer in plain text (short lists are fine), no JSON."""

chat_router = APIRouter(prefix="/api/showrunner", tags=["plan"])


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    platform_preset: PlatformPreset = "custom"
    history: list[dict[str, str]] = Field(default_factory=list, description="Prior chat turns {role, content}")


class ChatResponse(BaseModel):
    reply: str
    source: str
    model: Optional[str] = None
    attempts: list[dict[str, str]] = Field(default_factory=list)


@chat_router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    """Chat mode: talk the idea through with the plan LLM. Text only: never drafts a plan or renders (rule 2)."""
    settings = load_settings()
    messages = [
        {"role": m["role"], "content": m["content"]}
        for m in req.history[-20:]
        if m.get("role") in {"user", "assistant"} and m.get("content")
    ]
    messages.append({"role": "user", "content": req.message + _platform_hint(req.platform_preset)})
    llm_req = llm_providers.LLMRequest(
        system=CHAT_SYSTEM_PROMPT, messages=messages, max_tokens=1500,  # plain text: small models garble a 1-field JSON reply
    )
    attempts: list[dict[str, str]] = []
    for pid in provider_chain(None, settings):
        try:
            provider = llm_providers.get(pid)
            text = (await provider.run(llm_req, settings, settings.llm_timeout_sec)).strip()
            if not text:
                raise ValueError("empty reply")
        except (llm_providers.ProviderError, httpx.HTTPError, TypeError, ValueError) as exc:
            attempts.append({"provider": pid, "error": _short(exc)})
            continue
        return ChatResponse(reply=text, source=provider.id, model=provider.model(settings) or None, attempts=attempts)
    reasons = "; ".join(f"{a['provider']}: {a['error']}" for a in attempts) or "no provider configured"
    raise HTTPException(status_code=502, detail=f"No AI provider answered: {reasons}")
