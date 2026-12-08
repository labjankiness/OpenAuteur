"""Pydantic v2 mirror of ``shared/timeline_schema.json`` (v1.3.0).

Keep in lock-step with ``shared/timeline_schema.json`` and
``frontend/src/types/timeline.ts`` (CLAUDE.md rule 1).
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1.3.0"

AspectRatio = Literal["16:9", "9:16", "1:1"]
GpuMode = Literal["auto", "single", "multi"]
ClipType = Literal[
    "ai_video",
    "ai_image",
    "media_video",
    "media_image",
    "media_audio",
    "tts",
    "music",
    "sfx",
    "caption",
    "text",
]
ClipStatus = Literal["planned", "queued", "generating", "ready", "failed"]
Transition = Literal["none", "crossfade", "fade_black", "dip_white", "wipe_left"]
Easing = Literal["linear", "ease_in", "ease_out", "ease_in_out"]
TrackName = Literal["overlay_text", "b_roll", "video_main", "voiceover", "sfx", "music"]

TRACK_NAMES: tuple[TrackName, ...] = (
    "overlay_text",
    "b_roll",
    "video_main",
    "voiceover",
    "sfx",
    "music",
)
VISUAL_TRACKS: frozenset[str] = frozenset({"overlay_text", "b_roll", "video_main"})
AUDIO_TRACKS: frozenset[str] = frozenset({"voiceover", "sfx", "music"})


class _Model(BaseModel):
    # Unknown keys are kept so newer contract fields survive a round-trip.
    model_config = ConfigDict(extra="allow", populate_by_name=True)


class Transform(_Model):
    x: float = 0
    y: float = 0
    scale: float = 1.0
    rotation: float = 0


class Keyframe(_Model):
    time_sec: float = Field(ge=0)
    x: float = 0
    y: float = 0
    scale: float = 1.0
    rotation: float = 0
    easing: Easing = "linear"


class Clip(_Model):
    id: str
    type: ClipType
    start_sec: float = Field(default=0.0, ge=0)
    duration_sec: float = Field(default=4.0, gt=0)
    source_path: Optional[str] = None
    source_in_sec: float = Field(default=0.0, ge=0)
    prompt: str = ""
    text: Optional[str] = None
    requires_3d: bool = False
    requires_sim: bool = False
    status: ClipStatus = "planned"
    volume_db: float = 0.0
    transform: Transform = Field(default_factory=Transform)
    transition_in: Transition = "none"
    # v1.2.0: length of transition_in (clamped to the clip length when rendering)
    transition_duration_sec: float = Field(default=0.5, ge=0.1, le=3.0)
    keyframes: list[Keyframe] = Field(default_factory=list)

    @property
    def end_sec(self) -> float:
        return self.start_sec + self.duration_sec


class TrackState(_Model):
    muted: bool = False
    solo: bool = False
    locked: bool = False


def _default_track_state() -> dict[str, TrackState]:
    return {name: TrackState() for name in TRACK_NAMES}


class GpuConfig(_Model):
    mode: GpuMode = "auto"
    primary_visual_device: str = "cuda:0"
    secondary_audio_llm_device: str = "cuda:1"


class Tracks(_Model):
    overlay_text: list[Clip] = Field(default_factory=list)
    b_roll: list[Clip] = Field(default_factory=list)
    video_main: list[Clip] = Field(default_factory=list)
    voiceover: list[Clip] = Field(default_factory=list)
    sfx: list[Clip] = Field(default_factory=list)
    music: list[Clip] = Field(default_factory=list)

    def by_name(self) -> list[tuple[str, list[Clip]]]:
        return [(name, getattr(self, name)) for name in TRACK_NAMES]


class Thumbnail(_Model):
    prompt: str = ""
    source_path: Optional[str] = None
    status: ClipStatus = "planned"


class Marker(_Model):
    """v1.3.0: a named point on the timeline (navigation/snapping only; the export ignores it)."""

    id: str
    time_sec: float = Field(default=0.0, ge=0)
    label: str = ""
    color: str = "#f59e0b"


class Timeline(_Model):
    schema_version: str = SCHEMA_VERSION
    project_id: str = "proj_001"
    title: str = "Untitled OpenAuteur Production"
    aspect_ratio: AspectRatio = "16:9"
    fps: int = Field(default=24, gt=0)
    gpu_config: GpuConfig = Field(default_factory=GpuConfig)
    track_state: dict[TrackName, TrackState] = Field(default_factory=_default_track_state)
    tracks: Tracks = Field(default_factory=Tracks)
    # v1.3.0: older projects load with no markers
    markers: list[Marker] = Field(default_factory=list)
    thumbnail: Thumbnail = Field(default_factory=Thumbnail)

    @property
    def duration_sec(self) -> float:
        ends = [clip.end_sec for _, clips in self.tracks.by_name() for clip in clips]
        return max(ends, default=0.0)

    def find_clip(self, clip_id: str) -> tuple[str, Clip] | None:
        for name, clips in self.tracks.by_name():
            for clip in clips:
                if clip.id == clip_id:
                    return name, clip
        return None
