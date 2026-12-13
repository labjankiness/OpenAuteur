"""Read ``backend/settings.json`` (shape: ``shared/settings.example.json``)."""

from __future__ import annotations

import json
import os
import logging

from pydantic import ValidationError

from models.settings import AppSettings

from . import paths

log = logging.getLogger(__name__)


def _mock_policy(settings: AppSettings) -> AppSettings:
    """Mock mode (placeholder clips, no models) is for tests and developer demos only: it is on solely when the
    environment says so (``OPENAUTEUR_MOCK=1``), whatever an older settings file saved."""
    return settings.model_copy(update={"mock_mode": os.environ.get("OPENAUTEUR_MOCK", "") == "1"})


def load_settings() -> AppSettings:
    path = paths.SETTINGS_PATH
    if not path.is_file():
        return _mock_policy(AppSettings())
    try:
        return _mock_policy(AppSettings.model_validate(json.loads(path.read_text(encoding="utf-8"))))
    except (OSError, json.JSONDecodeError, ValidationError) as exc:
        log.warning("Ignoring unreadable settings file %s: %s", path, exc)
        return _mock_policy(AppSettings())
