"""Per-stage render timings and ETA estimates (Prompt B7).

Every finished scheduler task records how long it took. The averages are kept in
``render_timings.json`` next to ``settings.json`` (git-ignored), so the second render on a machine
gets an ETA from that machine's own numbers. Until a stage has history, rough defaults for a
mid-range GPU are used, and the event says so (``eta_source: "default"``).

Audio and video tasks scale with clip length, so they are stored as seconds per clip-second;
the other stages as seconds per task.
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Optional

from . import paths

log = logging.getLogger(__name__)

PER_CLIP_SECOND = frozenset({"audio", "visual"})
EMA_ALPHA = 0.4  # weight of the newest run: adapts after a model/preset change without being jumpy

# Seconds per task (or per clip-second for PER_CLIP_SECOND stages) before any history exists.
DEFAULTS: dict[str, float] = {
    "audio": 8.0,
    "captions": 10.0,
    "3d": 60.0,
    "sim": 90.0,
    "visual:fast": 25.0,
    "visual:quality": 220.0,
    "visual:custom": 120.0,
    "thumbnail:frame": 2.0,
    "thumbnail:flux": 300.0,
    "image": 60.0,
}
MOCK_DEFAULT = 0.5


def timings_path() -> Path:
    return paths.SETTINGS_PATH.with_name("render_timings.json")


class TimingHistory:
    """Exponential moving averages keyed by ``stage[:variant]``, prefixed ``mock/`` in mock mode."""

    def __init__(self, path: Optional[Path] = None, mock: bool = False) -> None:
        self.path = path or timings_path()
        self.mock = mock
        self._lock = threading.Lock()
        self._data: dict[str, dict[str, float]] = self._load()

    def _load(self) -> dict[str, dict[str, float]]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, dict):
            return {}
        return {k: v for k, v in raw.items() if isinstance(v, dict) and isinstance(v.get("avg"), (int, float))}

    def _key(self, key: str) -> str:
        return f"mock/{key}" if self.mock else key

    @staticmethod
    def _units(stage: str, clip_sec: Optional[float]) -> float:
        if stage in PER_CLIP_SECOND:
            return max(float(clip_sec or 1.0), 0.5)
        return 1.0

    def estimate(self, key: str, stage: str, clip_sec: Optional[float] = None) -> tuple[float, bool]:
        """``(seconds, from_history)`` for one task."""
        entry = self._data.get(self._key(key))
        units = self._units(stage, clip_sec)
        if entry:
            return entry["avg"] * units, True
        if self.mock:
            return MOCK_DEFAULT, False
        rate = DEFAULTS.get(key, DEFAULTS.get(stage, 30.0))
        return rate * units, False

    def record(self, key: str, stage: str, seconds: float, clip_sec: Optional[float] = None) -> None:
        rate = seconds / self._units(stage, clip_sec)
        with self._lock:
            entry = self._data.get(self._key(key))
            if entry:
                entry["avg"] = round((1 - EMA_ALPHA) * entry["avg"] + EMA_ALPHA * rate, 3)
                entry["runs"] = entry.get("runs", 0) + 1
            else:
                self._data[self._key(key)] = {"avg": round(rate, 3), "runs": 1}

    def save(self) -> None:
        with self._lock:
            data = dict(self._data)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
            tmp.replace(self.path)
        except OSError as exc:
            log.warning("Could not save render timings to %s: %s", self.path, exc)
