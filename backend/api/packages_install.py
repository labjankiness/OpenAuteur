"""``/api/setup/packages``: install the local audio stack (``requirements-ai.txt``) from the Setup check.

Only ever started by the user's confirmed click (``{"confirm": true}``). It runs ``<this Python> -m pip install ...``
as an argument list (never a shell) in the backend's own environment:

1. PyTorch + torchaudio from the wheel index that matches the GPU (``setup_check.torch_index_for``; skipped when
   PyTorch is already installed, because replacing a loaded torch fails on Windows), then
2. ``pip install -r backend/requirements-ai.txt`` (Kokoro, faster-whisper, soundfile).

The job runs in a background thread so closing the dialog doesn't kill pip; ``GET`` returns the status and the log
lines after a cursor (``?after=<seq>``), which the UI polls.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import importlib.util
import logging
import os
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import setup_check

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/setup/packages", tags=["setup"])

PIP_FLAGS = ["--disable-pip-version-check", "--progress-bar", "off", "--no-input"]
MAX_LINES = 600

_popen = subprocess.Popen  # tests replace this with a fake


def installed_torch_version() -> Optional[str]:
    """``2.7.0+cu128`` style version of the installed PyTorch without importing it (None when absent)."""
    try:
        return importlib.metadata.version("torch")
    except importlib.metadata.PackageNotFoundError:
        return None


def torch_too_new(version: str) -> bool:
    """Whether an installed torch is 2.16+ (no ``torch.jit.script``; the voice packages need an older one)."""
    try:
        major, minor = (int(p) for p in version.split("+")[0].split(".")[:2])
    except ValueError:
        return False
    return (major, minor) >= (2, 16)


def build_steps(index: str, torch_version: Optional[str], requirements: Path) -> list[dict[str, Any]]:
    """The pip invocations to run, as ``{"label", "argv" | None, "note"}``; ``argv`` None = step skipped."""
    py = sys.executable
    steps: list[dict[str, Any]] = []
    if torch_version and not torch_too_new(torch_version):
        steps.append({"label": "PyTorch", "argv": None, "note": f"PyTorch {torch_version} is already installed; keeping it."})
    else:
        steps.append({"label": f"PyTorch ({index})", "argv": [py, "-m", "pip", "install", *PIP_FLAGS, *setup_check.torch_install_args(index)], "note": ""})
    steps.append({"label": "Voice and caption packages", "argv": [py, "-m", "pip", "install", *PIP_FLAGS, "-r", str(requirements)], "note": ""})
    return steps


class InstallJob:
    """One install at a time; ``lines`` keeps the last log lines with a running sequence number."""

    tool = "pip"
    done_note = "Done. Restart OpenAuteur if a voice or caption task still reports a missing package."

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self.id: Optional[str] = None
        self.status = "idle"  # idle | running | done | failed | cancelled
        self.step = 0
        self.steps_total = 0
        self.step_label = ""
        self.index = ""
        self.error: Optional[str] = None
        self.started_at: Optional[float] = None
        self.finished_at: Optional[float] = None
        self.lines: deque[tuple[int, str]] = deque(maxlen=MAX_LINES)
        self.seq = 0
        self.proc: Optional[Any] = None
        self.thread: Optional[threading.Thread] = None
        self.cancelled = False

    def log(self, text: str) -> None:
        with self.lock:
            self.seq += 1
            self.lines.append((self.seq, text.rstrip("\r\n")[:500]))

    def snapshot(self, after: int = 0) -> dict[str, Any]:
        with self.lock:
            return {
                "id": self.id, "status": self.status, "step": self.step, "steps_total": self.steps_total,
                "step_label": self.step_label, "torch_index": self.index, "error": self.error,
                "started_at": self.started_at, "finished_at": self.finished_at,
                "lines": [{"seq": n, "text": t} for n, t in self.lines if n > after], "last_seq": self.seq,
            }

    def start(self, index: str, requirements: Path) -> None:
        if self.status == "running":
            raise RuntimeError("An install is already running.")
        steps = build_steps(index, installed_torch_version(), requirements)
        self.reset()
        self.id = uuid.uuid4().hex[:12]
        self.status = "running"
        self.index = index
        self.steps_total = len(steps)
        self.started_at = time.time()
        self.thread = threading.Thread(target=self._run, args=(steps,), name="pip-install", daemon=True)
        self.thread.start()

    def cancel(self) -> None:
        self.cancelled = True
        proc = self.proc
        if proc is not None:
            try:
                proc.terminate()
            except OSError:
                pass

    def _run(self, steps: list[dict[str, Any]]) -> None:
        try:
            for number, step in enumerate(steps, 1):
                self.step, self.step_label = number, step["label"]
                if step["argv"] is None:
                    self.log(step["note"])
                    continue
                self.log(f"[{number}/{len(steps)}] {step['label']}: " + " ".join(step["argv"]))
                code = self._run_pip(step["argv"])
                if self.cancelled:
                    self.status = "cancelled"
                    return
                if code != 0:
                    raise RuntimeError(f"{self.tool} exited with code {code} while installing: {step['label']}")
            importlib.invalidate_caches()  # so "Check again" sees the new packages without a restart
            self.log(self.done_note)
            self.status = "done"
        except (OSError, RuntimeError) as exc:
            self.error = str(exc)[:300]
            self.status = "failed"
            self.log(f"Failed: {self.error}")
        finally:
            self.proc = None
            self.finished_at = time.time()

    def _run_pip(self, argv: list[str]) -> int:
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "PIP_NO_INPUT": "1"}
        kwargs: dict[str, Any] = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = _popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True,
                      encoding="utf-8", errors="replace", env=env, **kwargs)
        self.proc = proc
        assert proc.stdout is not None
        for raw in proc.stdout:
            if raw.strip():
                self.log(raw)
        return proc.wait()


job = InstallJob()


class InstallRequest(BaseModel):
    confirm: bool = False
    torch_index: Optional[str] = None  # override of the detected index, one of setup_check.TORCH_INDEXES


def _detected_index() -> str:
    from .hardware import detect_compute

    return setup_check.torch_index_for(detect_compute().model_dump())


@router.get("")
def packages_status() -> dict[str, Any]:
    """What is installed, which PyTorch index would be used, and the exact commands (for the confirm dialog)."""
    index = _detected_index()
    steps = build_steps(index, installed_torch_version(), setup_check.REQUIREMENTS_AI)
    return {
        "packages": {name: importlib.util.find_spec(name) is not None for name in setup_check.AUDIO_PACKAGES},
        "torch_version": installed_torch_version(),
        "torch_index": index,
        "torch_indexes": list(setup_check.TORCH_INDEXES),
        "requirements": setup_check.REQUIREMENTS_AI.as_posix(),
        "requirements_found": setup_check.REQUIREMENTS_AI.is_file(),
        "commands": [" ".join(s["argv"]) if s["argv"] else s["note"] for s in steps],
        "job": job.snapshot(),
    }


@router.post("/install")
def packages_install(body: InstallRequest) -> dict[str, Any]:
    if not body.confirm:
        raise HTTPException(400, "Installing packages needs your confirmation (confirm: true).")
    index = body.torch_index or _detected_index()
    if index not in setup_check.TORCH_INDEXES:
        raise HTTPException(400, f"Unknown PyTorch index {index!r}; use one of {', '.join(setup_check.TORCH_INDEXES)}.")
    if not setup_check.REQUIREMENTS_AI.is_file():
        raise HTTPException(400, f"{setup_check.REQUIREMENTS_AI.name} was not found next to the backend.")
    try:
        job.start(index, setup_check.REQUIREMENTS_AI)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    return job.snapshot()


@router.get("/install")
def packages_install_progress(after: int = 0) -> dict[str, Any]:
    return job.snapshot(after)


@router.post("/install/cancel")
def packages_install_cancel() -> dict[str, Any]:
    job.cancel()
    return job.snapshot()
