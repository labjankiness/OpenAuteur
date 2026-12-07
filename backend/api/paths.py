"""Filesystem locations and frontend URL normalization (CLAUDE.md rule 5)."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath, PureWindowsPath

BACKEND_ROOT: Path = Path(__file__).resolve().parent.parent
SETTINGS_PATH: Path = Path(os.environ.get("OPENAUTEUR_SETTINGS", BACKEND_ROOT / "settings.json"))
MEDIA_ROOT: Path = Path(os.environ.get("OPENAUTEUR_MEDIA_ROOT", BACKEND_ROOT / "projects"))
MEDIA_URL_PREFIX = "/media"


def ensure_dirs() -> None:
    MEDIA_ROOT.mkdir(parents=True, exist_ok=True)


def project_dir(project_id: str, *parts: str) -> Path:
    """Return ``MEDIA_ROOT/<project_id>/<parts...>``, created on demand."""
    safe_id = safe_name(project_id) or "default"
    target = MEDIA_ROOT.joinpath(safe_id, *parts)
    target.mkdir(parents=True, exist_ok=True)
    return target


def safe_name(name: str) -> str:
    """Strip directory components and unsafe characters from a user-supplied name."""
    base = PureWindowsPath(PurePosixPath(name).name).name
    cleaned = "".join(ch if ch.isalnum() or ch in "._- " else "_" for ch in base).strip(" .")
    return cleaned[:128]


def to_relative_media_path(path: str | Path | None) -> str | None:
    """Normalize any media path into a forward-slash path relative to ``MEDIA_ROOT``.

    Absolute paths outside the media root are returned unchanged (as posix) so the
    caller can decide; ``None`` passes through.
    """
    if path is None or path == "":
        return None
    raw = str(path)
    if raw.startswith(MEDIA_URL_PREFIX + "/"):
        return raw[len(MEDIA_URL_PREFIX) + 1 :]
    candidate = Path(raw)
    if not candidate.is_absolute():
        return PurePosixPath(*Path(raw).parts).as_posix() if Path(raw).parts else None
    try:
        return candidate.resolve().relative_to(MEDIA_ROOT.resolve()).as_posix()
    except ValueError:
        return candidate.as_posix()


def to_media_url(path: str | Path | None) -> str | None:
    rel = to_relative_media_path(path)
    if rel is None:
        return None
    if Path(rel).is_absolute() or PureWindowsPath(rel).drive:
        return None  # not servable
    return f"{MEDIA_URL_PREFIX}/{rel}"
