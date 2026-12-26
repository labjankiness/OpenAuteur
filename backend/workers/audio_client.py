"""Parent side of the audio worker process (:mod:`workers.audio_server`).

* One persistent process per Python interpreter: the backend's own (Kokoro + faster-whisper, and
  AudioCraft if installed there) and optionally ``settings.audiocraft_python`` for music/SFX.
* Models stay loaded between jobs (warm starts); an idle process exits after
  ``OPENAUTEUR_AUDIO_IDLE_SEC`` seconds (default 600) to hand its memory back.
* Cancelling the awaiting task kills the process, which stops inference immediately and returns
  all of its RAM/VRAM to the OS; the next call starts a fresh one.
* Requests run in a thread (plain ``subprocess``, so any asyncio loop works on Windows) and are
  serialised per process.
* :func:`start_prewarm` loads the models a drafted plan will need in the background (the API calls it
  after ``POST /api/plan/generate``; it only loads models and never renders anything), and
  :func:`status` reports every process without waiting for a busy one.
"""

from __future__ import annotations

import asyncio
import atexit
import itertools
import json
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

from core.proc import kill_process

from .base import GeneratedMedia, WorkerUnavailable

log = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parent.parent
IDLE_SHUTDOWN_SEC = float(os.environ.get("OPENAUTEUR_AUDIO_IDLE_SEC", "600"))


class AudioWorkerCrashed(RuntimeError):
    """The worker process exited while handling a request (crash, OOM, or killed)."""


class AudioProcess:
    def __init__(self, python: str, label: str) -> None:
        self.python = python
        self.label = label
        self._proc: Optional[subprocess.Popen[str]] = None
        self._lock = threading.Lock()  # one request at a time; a thread lock works across event loops
        self._ids = itertools.count(1)
        self._idle: Optional[threading.Timer] = None
        self._idle_deadline: Optional[float] = None
        # Last known state, readable without the lock (a request can hold it for minutes).
        self.loaded: list[str] = []
        self.busy_op: Optional[str] = None
        self.worker_pid: Optional[int] = None
        self.started_at: Optional[float] = None
        self.last_used_at: Optional[float] = None

    # ------------------------------------------------------------------ lifecycle
    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def pid(self) -> Optional[int]:
        return self._proc.pid if self.running and self._proc else None

    def _ensure(self) -> subprocess.Popen[str]:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        # PCI bus order matches nvidia-smi, which the API uses to number cuda:N without importing torch.
        env = {"CUDA_DEVICE_ORDER": "PCI_BUS_ID", **os.environ, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}
        cmd = [self.python, "-m", "workers.audio_server"]
        log.info("Starting %s audio worker: %s", self.label, cmd)
        self._proc = subprocess.Popen(
            cmd,
            cwd=str(BACKEND_DIR),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=None,  # model logs go to the backend console
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        self.started_at, self.loaded, self.worker_pid = time.time(), [], None
        return self._proc

    def stop(self) -> None:
        """Kill the process (no-op if it isn't running). Its memory goes back to the OS."""
        self._cancel_idle()
        proc, self._proc = self._proc, None
        self.loaded, self.busy_op, self.worker_pid, self.started_at = [], None, None, None
        if proc is None:
            return
        kill_process(proc, grace_sec=2.0)
        for stream in (proc.stdin, proc.stdout):
            try:
                if stream:
                    stream.close()
            except OSError:
                pass
        log.info("Stopped %s audio worker", self.label)

    def _cancel_idle(self) -> None:
        if self._idle is not None:
            self._idle.cancel()
            self._idle = None
        self._idle_deadline = None

    def _arm_idle(self) -> None:
        self._cancel_idle()
        if IDLE_SHUTDOWN_SEC > 0:
            self._idle = threading.Timer(IDLE_SHUTDOWN_SEC, self._idle_stop)
            self._idle.daemon = True
            self._idle.start()
            self._idle_deadline = time.monotonic() + IDLE_SHUTDOWN_SEC

    def _idle_stop(self) -> None:
        if self._lock.acquire(blocking=False):  # never stop it under a running request
            try:
                self.stop()
            finally:
                self._lock.release()

    # ------------------------------------------------------------------ requests
    def request(self, op: str, args: dict[str, Any]) -> Any:
        """Blocking round trip; raises WorkerUnavailable / ValueError / RuntimeError like the in-process call."""
        with self._lock:
            self._cancel_idle()
            proc = self._ensure()
            rid = next(self._ids)
            self.busy_op = op
            try:
                assert proc.stdin is not None and proc.stdout is not None
                proc.stdin.write(json.dumps({"id": rid, "op": op, "args": args}) + "\n")
                proc.stdin.flush()
                line = proc.stdout.readline()
            except (OSError, ValueError) as exc:  # pipe closed under us (process killed)
                line = ""
                log.debug("audio worker pipe error: %s", exc)
            finally:
                self.busy_op = None
            if not line:
                code = proc.poll()
                if self._proc is proc:
                    self._proc = None
                    self.loaded, self.worker_pid = [], None
                raise AudioWorkerCrashed(f"{self.label} audio worker exited (code {code}) during '{op}'")
            reply = json.loads(line)
            self.loaded = list(reply.get("loaded") or [])
            self.worker_pid = reply.get("pid") or self.worker_pid
            self.last_used_at = time.time()
            self._arm_idle()
        if reply.get("ok"):
            return reply.get("result")
        kind, message = reply.get("kind"), reply.get("error", "audio worker error")
        if kind == "unavailable":
            raise WorkerUnavailable(message)
        if kind == "value":
            raise ValueError(message)
        raise RuntimeError(message)

    def snapshot(self) -> dict[str, Any]:
        """Non-blocking status for ``GET /api/status``."""
        running = self.running
        idle_in = None
        if running and self._idle_deadline is not None:
            idle_in = max(0.0, round(self._idle_deadline - time.monotonic(), 1))
        return {
            "label": self.label,
            "python": self.python,
            "running": running,
            "pid": self.pid,
            # On Windows a venv python.exe is a launcher, so the interpreter's own pid can differ.
            "worker_pid": self.worker_pid if running else None,
            "busy": self.busy_op if running else None,
            "loaded_models": list(self.loaded) if running else [],
            "started_at": self.started_at if running else None,
            "last_used_at": self.last_used_at,
            "idle_shutdown_in_sec": idle_in,
        }

    async def call(self, op: str, **args: Any) -> Any:
        try:
            return await asyncio.to_thread(self.request, op, args)
        except asyncio.CancelledError:
            # Stop the model mid-inference; the reader thread then sees EOF and exits.
            self.stop()
            raise


# ---------------------------------------------------------------------------- registry
_processes: dict[str, AudioProcess] = {}
_registry_lock = threading.Lock()


def sound_model_available(settings: Any) -> bool:
    """Can music/SFX be generated? AudioCraft in its own venv (``audiocraft_python``) or in the backend's Python."""
    import importlib.util

    configured = getattr(settings, "audiocraft_python", None)
    if configured:
        return Path(configured).is_file()
    return importlib.util.find_spec("audiocraft") is not None


SOUND_SKIPPED = "Skipped: no sound model installed (music and sound effects need AudioCraft)."


def get_process(python: Optional[str] = None) -> AudioProcess:
    """The worker for ``python`` (default: this backend's interpreter), created on first use."""
    exe = python or sys.executable
    if python and not Path(python).is_file():
        raise WorkerUnavailable(f"Audio worker Python not found: {python} (check `audiocraft_python` in Settings).")
    key = os.path.normcase(os.path.abspath(exe))
    with _registry_lock:
        proc = _processes.get(key)
        if proc is None:
            label = "main" if python is None else Path(exe).parent.parent.name or "custom"
            proc = _processes[key] = AudioProcess(exe, label)
        return proc


def shutdown_all() -> None:
    with _registry_lock:
        procs = list(_processes.values())
    for proc in procs:
        proc.stop()


atexit.register(shutdown_all)


def status() -> dict[str, Any]:
    """Every audio worker process (running or not) plus the idle timeout and the last pre-warm."""
    with _registry_lock:
        procs = list(_processes.values())
    return {
        "idle_timeout_sec": IDLE_SHUTDOWN_SEC,
        "workers": [p.snapshot() for p in procs],
        "prewarm": dict(_prewarm),
    }


async def unload_all() -> None:
    """Drop loaded models but keep the processes running (frees most memory, keeps imports warm)."""
    for proc in list(_processes.values()):
        if proc.running:
            await proc.call("unload")


# ---------------------------------------------------------------------------- typed helpers
def _media(result: dict[str, Any]) -> GeneratedMedia:
    return GeneratedMedia(Path(result["path"]), result.get("duration_sec"))


async def synthesize_speech(text: str, voice: str, out: Path, device: str) -> GeneratedMedia:
    return _media(await get_process().call("speech", text=text, voice=voice, out=str(out), device=device))


async def generate_music(
    prompt: str, duration: float, out: Path, device: str, python: Optional[str] = None, model: Optional[str] = None
) -> GeneratedMedia:
    return _media(await get_process(python).call("music", prompt=prompt, duration=duration, out=str(out), device=device, model=model))


async def generate_sfx(
    prompt: str, duration: float, out: Path, device: str, python: Optional[str] = None, model: Optional[str] = None
) -> GeneratedMedia:
    return _media(await get_process(python).call("sfx", prompt=prompt, duration=duration, out=str(out), device=device, model=model))


async def transcribe_words(audio_path: Path, device: str, model: Optional[str] = None) -> list[dict[str, Any]]:
    """``model``: faster-whisper size (``tiny`` / ``base`` / ``small`` / ``large-v3-turbo``); None = worker default."""
    return list(await get_process().call("transcribe", path=str(audio_path), device=device, model=model))


# ---------------------------------------------------------------------------- pre-warming
# One pre-warm at a time; ``_prewarm`` is the last one's state as shown by ``GET /api/status``.
_prewarm: dict[str, Any] = {"state": "idle"}
_prewarm_task: Optional["asyncio.Task[dict[str, Any]]"] = None


async def preload(items: list[dict[str, Any]], device: str, python: Optional[str] = None) -> dict[str, Any]:
    """Start the worker for ``python`` if needed and load ``items`` (see ``workers.audio_server``)."""
    return dict(await get_process(python).call("preload", device=device, items=items))


def _mark_running(groups: dict[Optional[str], list[dict[str, Any]]], device: str) -> float:
    started = time.time()
    _prewarm.clear()
    _prewarm.update({"state": "running", "device": device, "started_at": started, "finished_at": None,
                     "requested": [i.get("kind") for items in groups.values() for i in items],
                     "loaded": [], "errors": {}})
    return started


async def prewarm(
    groups: dict[Optional[str], list[dict[str, Any]]], device: str, *, _started: Optional[float] = None
) -> dict[str, Any]:
    """Preload every group (key = worker Python, None = the backend's) concurrently, one process each.

    Never raises: failures (e.g. AudioCraft missing) are recorded per model so the real job can still
    report them properly later.
    """
    started = _started if _started is not None else _mark_running(groups, device)

    async def one(python: Optional[str], items: list[dict[str, Any]]) -> dict[str, Any]:
        try:
            return await preload(items, device, python)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - WorkerUnavailable, crash, ...
            return {"loaded": [], "errors": {str(i.get("kind")): str(exc) for i in items}}

    try:
        results = await asyncio.gather(*(one(py, items) for py, items in groups.items() if items))
    except asyncio.CancelledError:
        _prewarm.update({"state": "cancelled", "finished_at": time.time()})
        raise
    loaded = [m for r in results for m in r.get("loaded", [])]
    errors = {k: v for r in results for k, v in (r.get("errors") or {}).items()}
    _prewarm.update({"state": "failed" if errors and not loaded else "done", "loaded": loaded, "errors": errors,
                     "finished_at": time.time(), "seconds": round(time.time() - started, 1)})
    log.info("Audio pre-warm finished in %.1f s: loaded %s, errors %s", time.time() - started, loaded, errors)
    return dict(_prewarm)


def start_prewarm(groups: dict[Optional[str], list[dict[str, Any]]], device: str) -> Optional["asyncio.Task[dict[str, Any]]"]:
    """Run :func:`prewarm` in the background on the current event loop.

    Returns None when there is nothing to load or a pre-warm is still running (requests are serialised
    per process, so a second one would only queue up behind the first).
    """
    global _prewarm_task
    if not any(groups.values()):
        return None
    if _prewarm_task is not None and not _prewarm_task.done():
        return None
    loop = asyncio.get_running_loop()  # raises RuntimeError outside a loop, before touching the state
    _prewarm_task = loop.create_task(prewarm(groups, device, _started=_mark_running(groups, device)))
    return _prewarm_task
