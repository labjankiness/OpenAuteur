"""Project persistence: ``GET /api/projects``, ``GET/PUT /api/projects/{project_id}``.

Each project's timeline lives at ``<MEDIA_ROOT>/<project_id>/timeline.json`` next to its media.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from models.timeline import SCHEMA_VERSION, Timeline

from .paths import MEDIA_ROOT, project_dir
from .scheduler_bridge import normalize_timeline_paths

router = APIRouter(prefix="/api/projects", tags=["projects"])

PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
TIMELINE_FILE = "timeline.json"


def _check_id(project_id: str) -> str:
    if not PROJECT_ID_RE.fullmatch(project_id):
        raise HTTPException(status_code=400, detail="project_id must be 1-64 chars of letters, digits, '_' or '-'")
    return project_id


@router.get("")
def list_projects() -> list[dict[str, Any]]:
    if not MEDIA_ROOT.is_dir():
        return []
    projects = []
    for path in MEDIA_ROOT.glob(f"*/{TIMELINE_FILE}"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        projects.append(
            {
                "project_id": path.parent.name,
                "title": data.get("title", path.parent.name),
                "updated_at": datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat(),
            }
        )
    return sorted(projects, key=lambda p: p["updated_at"], reverse=True)


@router.get("/{project_id}")
def load_project(project_id: str) -> Timeline:
    path = MEDIA_ROOT / _check_id(project_id) / TIMELINE_FILE
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Project not found")
    try:
        timeline = Timeline.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise HTTPException(status_code=422, detail=f"Stored timeline is invalid: {exc}") from exc
    # Contract changes are additive, so validation already filled any newer fields with defaults.
    timeline.schema_version = SCHEMA_VERSION
    return timeline


@router.put("/{project_id}")
def save_project(project_id: str, timeline: Timeline) -> dict[str, Any]:
    _check_id(project_id)
    if timeline.project_id != project_id:
        raise HTTPException(status_code=400, detail="project_id in path and body differ")
    normalize_timeline_paths(timeline)
    target = project_dir(project_id) / TIMELINE_FILE
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(timeline.model_dump(mode="json"), indent=2), encoding="utf-8")
    tmp.replace(target)
    return {"project_id": project_id, "saved": True}
