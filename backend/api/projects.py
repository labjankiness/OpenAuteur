"""Project persistence: ``GET /api/projects``, ``GET/PUT /api/projects/{project_id}``.

Each project's timeline lives at ``<MEDIA_ROOT>/<project_id>/timeline.json`` next to its media.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError

from models.presets import apply_preset
from models.timeline import SCHEMA_VERSION, PlatformPreset, Timeline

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


class CreateProjectRequest(BaseModel):
    title: str = Field(default="Untitled OpenAuteur Production", min_length=1, max_length=200)
    platform_preset: PlatformPreset = "youtube"
    # Optional id; by default one is made from the title
    project_id: str | None = None


def _id_from_title(title: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", title).strip("_").lower()[:40] or "project"
    return f"{slug}_{uuid.uuid4().hex[:6]}"


@router.post("")
def create_project(req: CreateProjectRequest) -> dict[str, Any]:
    """New empty project with a platform preset applied (used by the MCP server, Prompt A11)."""
    project_id = _check_id(req.project_id) if req.project_id else _id_from_title(req.title)
    if (MEDIA_ROOT / project_id / TIMELINE_FILE).is_file():
        raise HTTPException(status_code=409, detail=f"Project {project_id!r} already exists")
    timeline = apply_preset(Timeline(project_id=project_id, title=req.title), req.platform_preset)
    save_project(project_id, timeline)
    return {"project_id": project_id, "timeline": timeline.model_dump(mode="json")}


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


def merge_generated(local: Timeline, server: Timeline) -> Timeline:
    """Apply a job's results to a timeline the user may have edited meanwhile.

    Same rules as the editor's ``mergeServerTimeline``: generated media, status and narration length
    come from the job; positions and other edits stay; captions follow the job (it retimes them).
    """
    merged = local.model_copy(deep=True)
    for name, server_clips in server.tracks.by_name():
        by_id = {c.id: c for c in server_clips}
        local_clips = getattr(merged.tracks, name)
        kept = []
        for clip in local_clips:
            s = by_id.get(clip.id)
            if s is None:
                if clip.type != "caption":
                    kept.append(clip)
                continue
            clip.status = s.status
            if s.source_path:
                clip.source_path, clip.source_in_sec = s.source_path, s.source_in_sec
                clip.source_original_path = s.source_original_path
            if s.gen_overrides is not None and s.gen_overrides.seed is not None and clip.gen_overrides is not None:
                # The seed the job used; the user's other override edits made meanwhile stay.
                clip.gen_overrides = clip.gen_overrides.model_copy(update={"seed": s.gen_overrides.seed})
            if clip.type in ("tts", "caption"):
                clip.duration_sec = s.duration_sec
            if clip.type == "caption":
                clip.start_sec, clip.text = s.start_sec, s.text
            kept.append(clip)
        ids = {c.id for c in local_clips}
        kept += [c for c in server_clips if c.id not in ids]
        setattr(merged.tracks, name, sorted(kept, key=lambda c: c.start_sec))
    merged.thumbnail = server.thumbnail
    merged.gpu_config = server.gpu_config
    return merged


def save_generated(result: Timeline) -> None:
    """Persist a finished render/regenerate into its project, so it survives a reload or closed tab."""
    _check_id(result.project_id)
    target = MEDIA_ROOT / result.project_id / TIMELINE_FILE
    timeline = result
    if target.is_file():
        try:
            timeline = merge_generated(Timeline.model_validate(json.loads(target.read_text(encoding="utf-8"))), result)
        except (OSError, json.JSONDecodeError, ValidationError):
            timeline = result
    save_project(result.project_id, timeline)

