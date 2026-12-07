"""Load / persist ``backend/settings.json``."""

from __future__ import annotations

import json

from core.settings import load_settings
from models.settings import AppSettings

from .paths import SETTINGS_PATH

__all__ = ["load_settings", "save_settings"]


def save_settings(settings: AppSettings) -> AppSettings:
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(settings.model_dump(mode="json"), indent=2), encoding="utf-8")
    tmp.replace(SETTINGS_PATH)
    return settings
