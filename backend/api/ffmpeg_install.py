"""``/api/setup/ffmpeg``: install an FFmpeg that can export with captions, from the Setup check.

Only after the user's confirmed click (``{"confirm": true}``), as an argument list (never a shell):

- macOS: ``brew install ffmpeg-full`` (Homebrew's plain ``ffmpeg`` has no ``drawtext``, so captions fail).
- Windows: ``winget install --id Gyan.FFmpeg`` (a full build with ``drawtext``).
- Linux: not installed from here (it needs ``sudo``); the Setup check shows the command instead.

Afterwards it finds the new binary, checks that it runs and has ``drawtext``, and saves its path in the settings
when auto-detection alone would not pick it.
"""

from __future__ import annotations

import platform
import shutil
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core import binaries

from .packages_install import InstallJob

router = APIRouter(prefix="/api/setup/ffmpeg", tags=["setup"])

BREW_PATHS = (Path("/opt/homebrew/bin/brew"), Path("/usr/local/bin/brew"))


def _brew() -> Optional[str]:
    found = shutil.which("brew")
    if found:
        return found
    return next((p.as_posix() for p in BREW_PATHS if p.is_file()), None)


def install_plan(system: Optional[str] = None) -> dict[str, Any]:
    """``{"argv": [...] | None, "command": "...", "note": "..."}`` for this OS (argv None = install by hand)."""
    system = system or platform.system()
    if system == "Darwin":
        brew = _brew()
        if not brew:
            return {"argv": None, "command": "brew install ffmpeg-full",
                    "note": "Homebrew is not installed. Install it from brew.sh, then click Check again."}
        return {"argv": [brew, "install", "ffmpeg-full"], "command": "brew install ffmpeg-full", "note": ""}
    if system == "Windows":
        winget = shutil.which("winget")
        argv = [winget or "winget", "install", "--id", "Gyan.FFmpeg", "-e", "--silent",
                "--accept-source-agreements", "--accept-package-agreements"]
        if not winget:
            return {"argv": None, "command": " ".join(argv[0:5]),
                    "note": "winget (App Installer) was not found. Install FFmpeg by hand, then click Check again."}
        return {"argv": argv, "command": "winget install --id Gyan.FFmpeg -e", "note": ""}
    return {"argv": None, "command": "sudo apt install ffmpeg   (or your distro's package manager)",
            "note": "Linux needs your password for this; run the command in a terminal, then click Check again."}


def verify(settings_ffmpeg: Optional[str]) -> dict[str, Any]:
    """The FFmpeg auto-detection now finds, whether it runs and can draw captions."""
    binaries.ffmpeg_has_filter.cache_clear()
    found = binaries.resolve_ffmpeg(settings_ffmpeg).path
    return {"path": found, "captions": binaries.ffmpeg_has_filter(found) if found else None}


class FfmpegJob(InstallJob):
    tool = "The installer"
    done_note = "Installed. Checking it..."

    def start_steps(self, argv: list[str]) -> None:
        if self.status == "running":
            raise RuntimeError("An install is already running.")
        import threading
        import time
        import uuid

        self.reset()
        self.id = uuid.uuid4().hex[:12]
        self.status = "running"
        self.steps_total = 1
        self.started_at = time.time()
        steps = [{"label": "FFmpeg", "argv": argv, "note": ""}]
        self.thread = threading.Thread(target=self._run_and_verify, args=(steps,), name="ffmpeg-install", daemon=True)
        self.thread.start()

    def _run_and_verify(self, steps: list[dict[str, Any]]) -> None:
        self._run(steps)
        if self.status != "done":
            return
        result = save_verified_path()
        if result["captions"]:
            self.log(f"Verified: {result['path']} runs and can burn in captions.")
        else:
            self.status = "failed"
            self.error = "FFmpeg was installed but could not be verified (no drawtext). Set its path in Settings → Binaries."
            self.log(self.error)


def save_verified_path() -> dict[str, Any]:
    """Point the settings at a verified FFmpeg: clear a saved path that lacks captions when a better one is found."""
    from .settings_store import load_settings, save_settings

    settings = load_settings()
    result = verify(settings.ffmpeg_path)
    if result["captions"]:
        return result
    auto = verify(None)
    if auto["captions"] and auto["path"] != settings.ffmpeg_path:
        save_settings(settings.model_copy(update={"ffmpeg_path": auto["path"]}))
        return auto
    return result


job = FfmpegJob()


class InstallRequest(BaseModel):
    confirm: bool = False


@router.get("")
def ffmpeg_status() -> dict[str, Any]:
    from .settings_store import load_settings

    return {"plan": install_plan(), "found": verify(load_settings().ffmpeg_path), "job": job.snapshot()}


@router.post("/install")
def ffmpeg_install(body: InstallRequest) -> dict[str, Any]:
    if not body.confirm:
        raise HTTPException(400, "Installing FFmpeg needs your confirmation (confirm: true).")
    plan = install_plan()
    if not plan["argv"]:
        raise HTTPException(400, plan["note"] or "FFmpeg can't be installed from here on this system.")
    try:
        job.start_steps(plan["argv"])
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    return job.snapshot()


@router.get("/install")
def ffmpeg_install_progress(after: int = 0) -> dict[str, Any]:
    return job.snapshot(after)


@router.post("/install/cancel")
def ffmpeg_install_cancel() -> dict[str, Any]:
    job.cancel()
    return job.snapshot()
