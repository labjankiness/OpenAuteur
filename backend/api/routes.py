"""Approval gate, clip regeneration, export, jobs, media and the progress WebSocket."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from fastapi import APIRouter, File, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from core import model_catalog
from models.plan import ProductionPlan
from models.timeline import CaptionStyle, ExportSettings, Timeline

from . import licence_check, scheduler_bridge
from .jobs import jobs, hub
from .paths import MEDIA_ROOT, project_dir, safe_name, to_media_url, to_relative_media_path
from .plan_builder import plan_to_timeline
from .settings_store import load_settings

log = logging.getLogger(__name__)
router = APIRouter(tags=["jobs"])

MEDIA_EXTENSIONS = {
    "video": {".mp4", ".mov", ".webm", ".mkv", ".m4v"},
    "image": {".png", ".jpg", ".jpeg", ".webp", ".gif"},
    "audio": {".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aac"},
}
MAX_UPLOAD_BYTES = 2 * 1024**3


def _job_started(job_id: str, kind: str) -> dict[str, Any]:
    return {"job_id": job_id, "kind": kind, "ws_url": f"/ws/progress?job_id={job_id}"}


def _saved(result: dict[str, Any]) -> dict[str, Any]:
    """Write a finished job's timeline into its project file (merged with any edits saved meanwhile)."""
    from .projects import save_generated

    try:
        save_generated(Timeline.model_validate(result["timeline"]))
    except Exception as exc:  # noqa: BLE001 - the job result still reaches the editor over the WebSocket
        log.warning("Could not save the job result to its project: %s", exc)
    return result


# --------------------------------------------------------------------------- approval gate
class ApproveRequest(BaseModel):
    plan: ProductionPlan
    # v1.4.0: the open project's export settings / caption style (else the plan's platform preset decides)
    export_settings: Optional[ExportSettings] = None
    caption_style: Optional[CaptionStyle] = None
    # A11: write the new timeline into the plan's project before rendering starts (the editor saves its
    # own copy; the MCP server has no editor, so it asks the backend to do it)
    save_project: bool = False


class LicenceCheckRequest(BaseModel):
    plan: ProductionPlan


@router.post("/api/plan/approve")
async def approve_plan(req: ApproveRequest) -> dict[str, Any]:
    """The ONLY entry point that starts plan-driven rendering (CLAUDE.md rule 2)."""
    settings = load_settings()
    plan = req.plan.model_copy(update={"status": "approved"})
    timeline = plan_to_timeline(plan, settings, req.export_settings, req.caption_style)
    if req.save_project:
        from .projects import save_project

        save_project(timeline.project_id, timeline.model_copy(deep=True))

    async def body(emit):  # type: ignore[no-untyped-def]
        return _saved(await scheduler_bridge.run_generation(timeline, settings, emit))

    job = jobs.start("render", body)
    return {**_job_started(job.job_id, "render"), "plan": plan.model_dump(mode="json"),
            "timeline": timeline.model_dump(mode="json")}


@router.post("/api/plan/licence-check")
async def plan_licence_check(req: LicenceCheckRequest) -> dict[str, Any]:
    """Read-only: names any non-commercial model the plan would use for a monetised platform preset, with commercial
    alternatives to offer. It never changes settings and never starts a job; the approval gate is unchanged."""
    settings = load_settings()
    return licence_check.check_plan(req.plan, settings, model_catalog.profile_for_settings(settings))


# --------------------------------------------------------------------------- per-clip regenerate
class RegenerateRequest(BaseModel):
    timeline: Timeline
    prompt: Optional[str] = None


@router.post("/api/clips/{clip_id}/regenerate")
async def regenerate_clip(clip_id: str, req: RegenerateRequest) -> dict[str, Any]:
    settings = load_settings()
    timeline = req.timeline
    found = timeline.find_clip(clip_id)
    if found is None:
        raise HTTPException(status_code=404, detail=f"Clip {clip_id!r} not found in timeline")
    _, clip = found
    if req.prompt is not None:
        clip.prompt = req.prompt
    clip.status = "queued"

    async def body(emit):  # type: ignore[no-untyped-def]
        return _saved(await scheduler_bridge.run_generation(timeline, settings, emit, clip_ids=[clip_id]))

    job = jobs.start("regenerate", body)
    return _job_started(job.job_id, "regenerate")


# --------------------------------------------------------------------------- export
class ExportRequest(BaseModel):
    timeline: Timeline
    filename: Optional[str] = None


@router.post("/api/export")
async def export_timeline(req: ExportRequest) -> dict[str, Any]:
    settings = load_settings()
    timeline = scheduler_bridge.normalize_timeline_paths(req.timeline)
    out_dir = project_dir(timeline.project_id, "exports")

    async def body(emit):  # type: ignore[no-untyped-def]
        name = safe_name(req.filename or f"{timeline.title or 'export'}.mp4") or "export.mp4"
        if not name.lower().endswith(".mp4"):
            name += ".mp4"
        return await scheduler_bridge.run_export(timeline, settings, out_dir / name, emit)

    job = jobs.start("export", body)
    return {**_job_started(job.job_id, "export"), "compiler_available": scheduler_bridge.compiler_available()}


# --------------------------------------------------------------------------- jobs
@router.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Unknown job")
    return job.summary()


@router.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str) -> dict[str, Any]:
    if jobs.get(job_id) is None:
        raise HTTPException(status_code=404, detail="Unknown job")
    return {"cancelled": jobs.cancel(job_id)}


@router.get("/api/status")
async def engine_status(project_id: Optional[str] = None, setup: bool = False) -> dict[str, Any]:
    """Engine + worker health: audio worker processes, last pre-warm, ComfyUI reachability, warnings.

    With ``project_id`` the saved timeline is checked too (e.g. music/SFX clips without AudioCraft).
    With ``setup=true`` a ``setup`` section adds the first-run checks (Ollama + model, ComfyUI model files,
    FFmpeg, audio packages; see ``api/setup_check.py``).
    """
    timeline = None
    if project_id:
        from .projects import load_project

        try:
            timeline = load_project(project_id)
        except HTTPException:
            timeline = None
    return await scheduler_bridge.engine_status(load_settings(), timeline, setup)


# --------------------------------------------------------------------------- media bin
def _media_kind(suffix: str) -> Optional[str]:
    return next((kind for kind, exts in MEDIA_EXTENSIONS.items() if suffix.lower() in exts), None)


@router.get("/api/media")
def list_media(project_id: str = "proj_001") -> list[dict[str, Any]]:
    root = project_dir(project_id)
    items = []
    for path in sorted(root.rglob("*")):
        kind = _media_kind(path.suffix) if path.is_file() else None
        if kind:
            items.append(
                {
                    "name": path.name,
                    "kind": kind,
                    "source_path": to_relative_media_path(path),
                    "url": to_media_url(path),
                    "size_bytes": path.stat().st_size,
                }
            )
    return items


@router.post("/api/media/upload")
async def upload_media(project_id: str = "proj_001", file: UploadFile = File(...)) -> dict[str, Any]:
    name = safe_name(file.filename or "")
    kind = _media_kind(MEDIA_ROOT.joinpath(name).suffix) if name else None
    if not name or kind is None:
        raise HTTPException(status_code=415, detail="Unsupported media type")
    target = project_dir(project_id, "uploads") / name
    stem, suffix, n = target.stem, target.suffix, 1
    while target.exists():
        target = target.with_name(f"{stem}_{n}{suffix}")
        n += 1
    written = 0
    with target.open("wb") as fh:
        while chunk := await file.read(1024 * 1024):
            written += len(chunk)
            if written > MAX_UPLOAD_BYTES:
                fh.close()
                target.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="File too large")
            fh.write(chunk)
    return {
        "name": target.name,
        "kind": kind,
        "source_path": to_relative_media_path(target),
        "url": to_media_url(target),
        "size_bytes": written,
    }


# --------------------------------------------------------------------------- websocket
@router.websocket("/ws/progress")
async def progress_ws(websocket: WebSocket, job_id: Optional[str] = Query(default=None)) -> None:
    await websocket.accept()
    entry = hub.subscribe(job_id)
    queue, _ = entry
    try:
        if job_id and (job := jobs.get(job_id)):
            for event in list(job.events):  # replay history for late subscribers
                await websocket.send_json(event.model_dump(mode="json"))

        async def pump() -> None:
            while True:
                event = await queue.get()
                await websocket.send_json(event.model_dump(mode="json"))

        sender = asyncio.create_task(pump())
        try:
            while True:
                await websocket.receive_text()  # keep-alive / ignore client messages
        finally:
            sender.cancel()
    except WebSocketDisconnect as exc:
        log.debug("WebSocket client disconnected (code %s)", exc.code)
    finally:
        hub.unsubscribe(entry)
