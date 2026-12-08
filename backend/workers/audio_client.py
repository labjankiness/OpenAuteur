"""Parent side of the audio worker process (:mod:`workers.audio_server`).

* One persistent process per Python interpreter: the backend's own (Kokoro + faster-whisper, and
  AudioCraft if installed there) and optionally ``settings.audiocraft_python`` for music/SFX.
* Models stay loaded between jobs (warm starts); an idle process exits after
  ``OPENAUTEUR_AUDIO_IDLE_SEC`` seconds (default 600) to hand its memory back.
* Cancelling the awaiting task kills the process, which stops inference immediately and returns
  all of its RAM/VRAM to the OS; the next call starts a fresh one.
* Requests run in a thread (plain ``subprocess``, so any asyncio loop works on Windows) and are
  serialised per process.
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
        return self._proc

    def stop(self) -> None:
        """Kill the process (no-op if it isn't running). Its memory goes back to the OS."""
        self._cancel_idle()
        proc, self._proc = self._proc, None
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

    def _arm_idle(self) -> None:
        self._cancel_idle()
        if IDLE_SHUTDOWN_SEC > 0:
            self._idle = threading.Timer(IDLE_SHUTDOWN_SEC, self._idle_stop)
            self._idle.daemon = True
            self._idle.start()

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
            try:
                assert proc.stdin is not None and proc.stdout is not None
                proc.stdin.write(json.dumps({"id": rid, "op": op, "args": args}) + "\n")
                proc.stdin.flush()
                line = proc.stdout.readline()
            except (OSError, ValueError) as exc:  # pipe closed under us (process killed)
                line = ""
                log.debug("audio worker pipe error: %s", exc)
            if not line:
                code = proc.poll()
                if self._proc is proc:
                    self._proc = None
                raise AudioWorkerCrashed(f"{self.label} audio worker exited (code {code}) during '{op}'")
            self._arm_idle()
        reply = json.loads(line)
        if reply.get("ok"):
            return reply.get("result")
        kind, message = reply.get("kind"), reply.get("error", "audio worker error")
        if kind == "unavailable":
            raise WorkerUnavailable(message)
        if kind == "value":
            raise ValueError(message)
        raise RuntimeError(message)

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


async def generate_music(prompt: str, duration: float, out: Path, device: str, python: Optional[str] = None) -> GeneratedMedia:
    return _media(await get_process(python).call("music", prompt=prompt, duration=duration, out=str(out), device=device))


async def generate_sfx(prompt: str, duration: float, out: Path, device: str, python: Optional[str] = None) -> GeneratedMedia:
    return _media(await get_process(python).call("sfx", prompt=prompt, duration=duration, out=str(out), device=device))


async def transcribe_words(audio_path: Path, device: str) -> list[dict[str, Any]]:
    return list(await get_process().call("transcribe", path=str(audio_path), device=device))
