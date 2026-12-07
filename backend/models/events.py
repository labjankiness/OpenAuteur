"""Pydantic v2 mirror of ``shared/progress_event_schema.json``."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

JobKind = Literal["render", "regenerate", "export"]
JobStage = Literal["queued", "audio", "captions", "3d", "sim", "visual", "thumbnail", "export", "done"]
TaskStatus = Literal["pending", "running", "completed", "failed"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class ProgressEvent(BaseModel):
    model_config = ConfigDict(extra="allow")

    schema_version: str = "1.0.0"
    job_id: str
    kind: JobKind = "render"
    stage: JobStage = "queued"
    task_id: Optional[str] = None
    clip_id: Optional[str] = None
    status: TaskStatus = "pending"
    progress: float = Field(default=0.0, ge=0.0, le=1.0)
    device: Optional[str] = None
    message: str = ""
    result: Optional[dict[str, Any]] = None
    timestamp: str = Field(default_factory=_now)
