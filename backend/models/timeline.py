"""Pydantic v2 mirror of ``shared/timeline_schema.json`` (v1.4.0).

Keep in lock-step with ``shared/timeline_schema.json`` and
``frontend/src/types/timeline.ts`` (CLAUDE.md rule 1).
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1.4.0"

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
PlatformPreset = Literal["custom", "youtube", "youtube_shorts", "tiktok", "instagram_reels"]
CaptionStyle = Literal["standard", "bold_centered"]
ExportResolution = Literal["720p", "1080p", "1440p", "2160p"]
H264Profile = Literal["baseline", "main", "high"]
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


class GenOverrides(_Model):
    """v1.4.0: per-clip generation overrides (Pro mode). ``None`` fields use the workflow's own values."""

    model: Optional[str] = None
    seed: Optional[int] = Field(default=None, ge=0)
    steps: Optional[int] = Field(default=None, ge=1, le=200)
    cfg: Optional[float] = Field(default=None, ge=0, le=30)


class Clip(_Model):
    id: str
    type: ClipType
    start_sec: float = Field(default=0.0, ge=0)
    duration_sec: float = Field(default=4.0, gt=0)
    source_path: Optional[str] = None
    # Upscaled AI clips: the generated file source_path was made from, kept for re-upscaling (null = not upscaled)
    source_original_path: Optional[str] = None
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
    # v1.4.0: Pro-mode generation overrides for AI clips (null = workflow defaults)
    gen_overrides: Optional[GenOverrides] = None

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


class ExportSettings(_Model):
    """v1.4.0: how the export is encoded. Platform presets fill these; Pro mode edits them."""

    resolution: ExportResolution = "1080p"
    video_codec: Literal["h264"] = "h264"
    h264_profile: H264Profile = "high"
    # null = constant quality (the encoder's CRF/CQ default); otherwise a target bitrate
    video_bitrate_kbps: Optional[int] = Field(default=None, ge=500, le=200_000)
    audio_codec: Literal["aac"] = "aac"
    audio_bitrate_kbps: int = Field(default=192, ge=64, le=512)
    audio_sample_rate: Literal[44100, 48000] = 48000
    # Integrated loudness target (EBU R128); null = no normalisation
    loudness_lufs: Optional[float] = Field(default=-14.0, ge=-30, le=-5)
    true_peak_db: float = Field(default=-1.0, ge=-9, le=0)
    # Platform length limit; longer exports still render but warn
    max_duration_sec: Optional[float] = Field(default=None, gt=0)
    thumbnail_width: int = Field(default=1280, ge=64, le=7680)
    thumbnail_height: int = Field(default=720, ge=64, le=7680)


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
    # v1.4.0: platform preset and export settings; older projects load as "custom" with these defaults
    platform_preset: PlatformPreset = "custom"
    target_duration_sec: Optional[float] = Field(default=None, gt=0)
    caption_style: CaptionStyle = "standard"
    export_settings: ExportSettings = Field(default_factory=ExportSettings)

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
