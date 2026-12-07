"""Load / persist ``backend/settings.json``."""

from __future__ import annotations

import json
import logging

from pydantic import ValidationError

from models.settings import AppSettings

from .paths import SETTINGS_PATH

log = logging.getLogger(__name__)


def load_settings() -> AppSettings:
    if not SETTINGS_PATH.is_file():
        return AppSettings()
    try:
        return AppSettings.model_validate(json.loads(SETTINGS_PATH.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError, ValidationError) as exc:
        log.warning("Ignoring unreadable settings file %s: %s", SETTINGS_PATH, exc)
        return AppSettings()


def save_settings(settings: AppSettings) -> AppSettings:
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(settings.model_dump(mode="json"), indent=2), encoding="utf-8")
    tmp.replace(SETTINGS_PATH)
    return settings
