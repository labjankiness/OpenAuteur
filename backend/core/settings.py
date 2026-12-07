"""Read ``backend/settings.json`` (shape: ``shared/settings.example.json``)."""

from __future__ import annotations

import json
import logging

from pydantic import ValidationError

from models.settings import AppSettings

from . import paths

log = logging.getLogger(__name__)


def load_settings() -> AppSettings:
    path = paths.SETTINGS_PATH
    if not path.is_file():
        return AppSettings()
    try:
        return AppSettings.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError, ValidationError) as exc:
        log.warning("Ignoring unreadable settings file %s: %s", path, exc)
        return AppSettings()
