"""Filesystem roots shared by the API, scheduler, workers and renderer (CLAUDE.md rule 5).

Environment overrides (used by tests and power users):
``OPENAUTEUR_MEDIA_ROOT`` and ``OPENAUTEUR_SETTINGS``.
"""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath

BACKEND_ROOT: Path = Path(__file__).resolve().parent.parent
SETTINGS_PATH: Path = Path(os.environ.get("OPENAUTEUR_SETTINGS", BACKEND_ROOT / "settings.json"))
MEDIA_ROOT: Path = Path(os.environ.get("OPENAUTEUR_MEDIA_ROOT", BACKEND_ROOT / "projects"))


def resolve_media_path(source_path: str | Path | None, media_root: Path | None = None) -> Path | None:
    """Turn a timeline ``source_path`` (forward-slash, relative to the media root) into a real Path."""
    if source_path is None or str(source_path) == "":
        return None
    raw = Path(source_path)
    if raw.is_absolute():
        return raw
    root = media_root or MEDIA_ROOT
    return root.joinpath(*PurePosixPath(str(source_path).replace("\\", "/")).parts)


def relative_media_path(path: Path, media_root: Path | None = None) -> str:
    """Inverse of :func:`resolve_media_path`: absolute path under the media root -> posix relative string."""
    root = (media_root or MEDIA_ROOT).resolve()
    try:
        return path.resolve().relative_to(root).as_posix()
    except ValueError:
        return path.resolve().as_posix()
