"""``/api/setup/ollama``: install and start Ollama (the chat model runner) from the Setup check.

Only after the user's confirmed click (``{"confirm": true}``), as argument lists (never a shell):

- macOS: ``brew install ollama`` then ``brew services start ollama`` (starts now and at login).
- Windows: ``winget install --id Ollama.Ollama``, then the Ollama tray app is started if it is not answering yet.
- Linux: not installed from here (Ollama's installer is a shell script that needs ``sudo``); the Setup check shows
  Ollama's official command instead.

Afterwards it waits until Ollama answers at the configured URL. The chat model itself is downloaded by the
Setup check's "Set up everything" (the starter pack), as before.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .ffmpeg_install import _brew
from .packages_install import InstallJob

router = APIRouter(prefix="/api/setup/ollama", tags=["setup"])

LINUX_COMMAND = "curl -fsSL https://ollama.com/install.sh | sh"
READY_TIMEOUT_SEC = 60.0


def install_plan(system: Optional[str] = None) -> dict[str, Any]:
    """``{"steps": [{"label", "argv"}] | None, "command": "...", "note": "..."}`` for this OS (None = by hand)."""
    system = system or platform.system()
    if system == "Darwin":
        brew = _brew()
        command = "brew install ollama && brew services start ollama"
        if not brew:
            return {"steps": None, "command": command,
                    "note": "Homebrew is not installed. Install it from brew.sh (or Ollama from ollama.com), then click Check again."}
        return {"steps": [{"label": "Install Ollama", "argv": [brew, "install", "ollama"]},
                          {"label": "Start Ollama", "argv": [brew, "services", "start", "ollama"]}],
                "command": command, "note": ""}
    if system == "Windows":
        winget = shutil.which("winget")
        argv = [winget or "winget", "install", "--id", "Ollama.Ollama", "-e", "--silent",
                "--accept-source-agreements", "--accept-package-agreements"]
        if not winget:
            return {"steps": None, "command": "winget install --id Ollama.Ollama -e",
                    "note": "winget (App Installer) was not found. Install Ollama from ollama.com, then click Check again."}
        return {"steps": [{"label": "Install Ollama", "argv": argv}], "command": "winget install --id Ollama.Ollama -e",
                "note": ""}
    return {"steps": None, "command": LINUX_COMMAND,
            "note": "Linux needs your password for this: run Ollama's official command in a terminal, then click Check again."}


def windows_ollama_apps() -> list[Path]:
    """Where the Windows installer puts Ollama (per-user), tray app first; PATH is not refreshed in this process."""
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Programs" / "Ollama"
    return [base / "ollama app.exe", base / "ollama.exe"]


def start_windows_ollama() -> Optional[str]:
    """Start the Ollama tray app (or ``ollama serve``) detached, so it outlives OpenAuteur like a normal install."""
    for exe in windows_ollama_apps():
        if exe.is_file():
            argv = [str(exe)] if exe.name == "ollama app.exe" else [str(exe), "serve"]
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=flags, close_fds=True)
            return str(exe)
    return None


def ollama_answers(url: str) -> bool:
    try:
        return httpx.get(url.rstrip("/") + "/api/tags", timeout=3.0).status_code == 200
    except httpx.HTTPError:
        return False


def wait_until_ready(url: str, timeout: float = READY_TIMEOUT_SEC, check: Callable[[str], bool] = ollama_answers,
                     sleep: Callable[[float], None] = time.sleep) -> bool:
    waited = 0.0
    while True:
        if check(url):
            return True
        if waited >= timeout:
            return False
        sleep(2.0)
        waited += 2.0


class OllamaJob(InstallJob):
    tool = "The installer"
    done_note = "Installed. Waiting for Ollama to answer..."

    def start_steps(self, steps: list[dict[str, Any]], url: str) -> None:
        if self.status == "running":
            raise RuntimeError("An install is already running.")
        self.reset()
        self.id = uuid.uuid4().hex[:12]
        self.status = "running"
        self.steps_total = len(steps)
        self.started_at = time.time()
        steps = [{**s, "note": ""} for s in steps]
        self.thread = threading.Thread(target=self._run_and_verify, args=(steps, url), name="ollama-install", daemon=True)
        self.thread.start()

    def _run_and_verify(self, steps: list[dict[str, Any]], url: str) -> None:
        self._run(steps)
        if self.status != "done":
            return
        if sys.platform == "win32" and not ollama_answers(url):
            started = start_windows_ollama()
            if started:
                self.log(f"Started {started}")
        if wait_until_ready(url):
            self.log(f"Verified: Ollama answers at {url}. Next: Set up everything downloads the chat model.")
        else:
            self.status = "failed"
            self.error = f"Ollama was installed but does not answer at {url} yet. Start Ollama, then click Check again."
            self.log(self.error)


job = OllamaJob()


class InstallRequest(BaseModel):
    confirm: bool = False


def _url() -> str:
    from .settings_store import load_settings

    return load_settings().ollama_url


@router.get("")
def ollama_status() -> dict[str, Any]:
    return {"plan": install_plan(), "running": ollama_answers(_url()), "job": job.snapshot()}


@router.post("/install")
def ollama_install(body: InstallRequest) -> dict[str, Any]:
    if not body.confirm:
        raise HTTPException(400, "Installing Ollama needs your confirmation (confirm: true).")
    plan = install_plan()
    if not plan["steps"]:
        raise HTTPException(400, plan["note"] or "Ollama can't be installed from here on this system.")
    try:
        job.start_steps(plan["steps"], _url())
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    return job.snapshot()


@router.get("/install")
def ollama_install_progress(after: int = 0) -> dict[str, Any]:
    return job.snapshot(after)


@router.post("/install/cancel")
def ollama_install_cancel() -> dict[str, Any]:
    job.cancel()
    return job.snapshot()
