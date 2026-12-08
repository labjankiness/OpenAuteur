"""Platform presets (v1.4.0): mirror of ``shared/platform_presets.json`` and ``frontend/src/lib/presets.ts``.

A preset sets a timeline's aspect ratio, target length, caption style and export settings. ``custom`` is
not in the table: it means "settings chosen by hand" and applying it changes nothing.
"""

from __future__ import annotations

from typing import Any, Optional

from .timeline import ExportSettings, PlatformPreset, Timeline

_VERTICAL_NOTE = "Vertical 9:16, best under 60 s (up to 3 min), bold centred captions kept clear of the app's buttons."


def _export(**overrides: Any) -> dict[str, Any]:
    return ExportSettings(**overrides).model_dump(mode="json")


def _vertical(preset_id: str, label: str) -> dict[str, Any]:
    return {
        "id": preset_id,
        "label": label,
        "description": _VERTICAL_NOTE,
        "aspect_ratio": "9:16",
        "target_duration_sec": 30,
        "caption_style": "bold_centered",
        "resolutions": ["1080p"],
        "export_settings": _export(max_duration_sec=180, thumbnail_width=1080, thumbnail_height=1920),
    }


PRESETS: list[dict[str, Any]] = [
    {
        "id": "youtube",
        "label": "YouTube",
        "description": "Landscape 16:9 video of any length, 1080p or 4K, with a 1280×720 thumbnail.",
        "aspect_ratio": "16:9",
        "target_duration_sec": 60,
        "caption_style": "standard",
        "resolutions": ["1080p", "2160p"],
        "export_settings": _export(),
    },
    _vertical("youtube_shorts", "YouTube Shorts"),
    _vertical("tiktok", "TikTok"),
    _vertical("instagram_reels", "Instagram Reels"),
]
PRESETS_BY_ID: dict[str, dict[str, Any]] = {p["id"]: p for p in PRESETS}


def get_preset(preset_id: str) -> Optional[dict[str, Any]]:
    return PRESETS_BY_ID.get(preset_id)


def apply_preset(timeline: Timeline, preset_id: PlatformPreset) -> Timeline:
    """Set the preset's aspect ratio, target length, caption style and export settings (in place)."""
    timeline.platform_preset = preset_id
    preset = get_preset(preset_id)
    if preset is None:  # "custom": keep the hand-picked settings
        return timeline
    timeline.aspect_ratio = preset["aspect_ratio"]
    timeline.target_duration_sec = float(preset["target_duration_sec"])
    timeline.caption_style = preset["caption_style"]
    timeline.export_settings = ExportSettings.model_validate(preset["export_settings"])
    return timeline
