"""In-process job registry + WebSocket progress fan-out."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

from models.events import JobKind, ProgressEvent

log = logging.getLogger(__name__)

Emit = Callable[[dict[str, Any]], Awaitable[None]]
JobBody = Callable[[Emit], Awaitable[Optional[dict[str, Any]]]]

MAX_EVENTS_PER_JOB = 500


@dataclass
class Job:
    job_id: str
    kind: JobKind
    status: str = "pending"  # pending | running | completed | failed
    progress: float = 0.0
    result: Optional[dict[str, Any]] = None
    error: Optional[str] = None
    events: deque[ProgressEvent] = field(default_factory=lambda: deque(maxlen=MAX_EVENTS_PER_JOB))
    task: Optional[asyncio.Task[None]] = None

    def summary(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "kind": self.kind,
            "status": self.status,
            "progress": self.progress,
            "error": self.error,
            "result": self.result,
            "event_count": len(self.events),
        }


class ProgressHub:
    """Broadcasts ProgressEvents to WebSocket subscribers (optionally filtered by job)."""

    def __init__(self) -> None:
        self._subscribers: set[tuple[asyncio.Queue[ProgressEvent], Optional[str]]] = set()

    def subscribe(self, job_id: Optional[str] = None) -> tuple[asyncio.Queue[ProgressEvent], Optional[str]]:
        entry: tuple[asyncio.Queue[ProgressEvent], Optional[str]] = (asyncio.Queue(maxsize=1000), job_id)
        self._subscribers.add(entry)
        return entry

    def unsubscribe(self, entry: tuple[asyncio.Queue[ProgressEvent], Optional[str]]) -> None:
        self._subscribers.discard(entry)

    def publish(self, event: ProgressEvent) -> None:
        for queue, job_filter in list(self._subscribers):
            if job_filter and job_filter != event.job_id:
                continue
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                log.warning("Dropping progress event for slow subscriber (job %s)", event.job_id)


class JobManager:
    def __init__(self, hub: ProgressHub) -> None:
        self.hub = hub
        self.jobs: dict[str, Job] = {}

    def get(self, job_id: str) -> Optional[Job]:
        return self.jobs.get(job_id)

    def _record(self, job: Job, data: dict[str, Any]) -> ProgressEvent:
        payload = {"kind": job.kind, **data, "job_id": job.job_id}
        payload["progress"] = min(max(float(payload.get("progress", job.progress)), 0.0), 1.0)
        event = ProgressEvent.model_validate(payload)
        job.progress = event.progress
        job.events.append(event)
        self.hub.publish(event)
        return event

    def start(self, kind: JobKind, body: JobBody) -> Job:
        job = Job(job_id=f"job_{uuid.uuid4().hex[:8]}", kind=kind)
        self.jobs[job.job_id] = job

        async def emit(data: dict[str, Any]) -> None:
            self._record(job, data)

        async def runner() -> None:
            job.status = "running"
            await emit({"stage": "queued", "status": "running", "progress": 0.0, "message": f"{kind} job started"})
            try:
                result = await body(emit)
            except asyncio.CancelledError:
                job.status = "failed"
                job.error = "cancelled"
                await emit({"stage": "done", "status": "failed", "message": "Job cancelled"})
                raise
            except Exception as exc:  # noqa: BLE001 - surface every failure to the UI
                log.exception("Job %s failed", job.job_id)
                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}"
                await emit({"stage": "done", "status": "failed", "message": job.error})
                return
            job.status = "completed"
            job.result = result
            await emit({"stage": "done", "status": "completed", "progress": 1.0, "message": "Done", "result": result})

        job.task = asyncio.create_task(runner())
        return job

    def cancel(self, job_id: str) -> bool:
        job = self.jobs.get(job_id)
        if job and job.task and not job.task.done():
            job.task.cancel()
            return True
        return False


hub = ProgressHub()
jobs = JobManager(hub)
