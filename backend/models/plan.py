"""Pydantic v2 mirror of ``shared/production_plan_schema.json``."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from .timeline import AspectRatio, PlatformPreset

PlanStatus = Literal["draft", "approved", "rendering", "complete", "failed"]
# Which Showrunner provider drafted the plan (backend/providers/llm*.py); "mock" = template plan
# anthropic/openai/gemini/openrouter: removed providers, kept so plans saved by older versions still load
PlanSource = Literal["ollama", "openai_compat", "anthropic", "openai", "gemini", "openrouter", "codex_cli", "mock"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="allow")


class Scene(_Model):
    id: str
    order: int = Field(ge=1)
    duration_sec: float = Field(default=4.0, gt=0, le=60)
    visual_prompt: str = ""
    camera: str = ""
    narration: str = ""
    on_screen_text: Optional[str] = None
    requires_3d: bool = False
    requires_sim: bool = False
    sim_notes: Optional[str] = None
    sfx: list[str] = Field(default_factory=list)


class PlanAudio(_Model):
    voice: str = "af_heart"
    music_prompt: str = ""
    generate_captions: bool = True


class PlanThumbnail(_Model):
    prompt: str = ""


class ProductionPlan(_Model):
    schema_version: str = "1.0.0"
    plan_id: str
    project_id: str = "proj_001"
    status: PlanStatus = "draft"
    source: PlanSource = "ollama"
    concept: str = ""
    title: str = "Untitled OpenAuteur Production"
    aspect_ratio: AspectRatio = "16:9"
    # v1.4.0 contract: the platform the video is for (sets the timeline's export settings on approval)
    platform_preset: PlatformPreset = "custom"
    scenes: list[Scene] = Field(min_length=1)
    audio: PlanAudio = Field(default_factory=PlanAudio)
    thumbnail: PlanThumbnail = Field(default_factory=PlanThumbnail)

    @property
    def total_duration_sec(self) -> float:
        return sum(scene.duration_sec for scene in self.scenes)
