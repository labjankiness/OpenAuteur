"""``/api/updates/download``: fetch the new installer for an in-app update (click-only, checksum-verified).

* ``POST {"confirm": true}`` downloads ``OpenAuteur-Setup-<version>.exe`` from the latest GitHub release into the
  updates folder (``OPENAUTEUR_UPDATES_DIR``, else next to ``settings.json``) and checks it against the release's
  ``.sha256`` file. No checksum file, or a mismatch, deletes the download and fails. Nothing runs here.
* ``GET`` reports progress. When ``state`` is ``ready`` the desktop app (not this backend) starts the installer
  and restarts itself, after re-checking the file against the ``<name>.sha256`` sidecar written here.

Nothing downloads without ``confirm`` (CLAUDE.md: ask before downloading), and only https GitHub links are used.
"""

from __future__ import annotations

import hashlib
import os
import re
import threading
from pathlib import Path
from typing import Any, Optional

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core import paths

from . import updates

router = APIRouter(prefix="/api/updates/download", tags=["updates"])

MAX_BYTES = 800 * 1024 * 1024
_HEX = re.compile(r"\b([0-9a-fA-F]{64})\b")
_NAME = re.compile(r"^OpenAuteur-Setup-\d+\.\d+\.\d+\.exe$")


def updates_dir() -> Path:
    override = os.environ.get("OPENAUTEUR_UPDATES_DIR")
    return Path(override) if override else paths.SETTINGS_PATH.parent / "updates"


def parse_checksum(text: str) -> Optional[str]:
    match = _HEX.search(text or "")
    return match.group(1).lower() if match else None


class UpdateDownload:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self.state = "idle"  # idle | running | ready | failed
        self.version: Optional[str] = None
        self.name: Optional[str] = None
        self.bytes_done = 0
        self.bytes_total = 0
        self.error: Optional[str] = None

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return {"state": self.state, "version": self.version, "name": self.name, "bytes_done": self.bytes_done,
                    "bytes_total": self.bytes_total, "error": self.error}

    def start(self, version: str, installer: dict[str, str]) -> None:
        with self.lock:
            if self.state == "running":
                raise RuntimeError("An update is already downloading.")
            self.reset()
            self.state, self.version, self.name = "running", version, installer["name"]
        threading.Thread(target=self._run, args=(installer,), daemon=True).start()

    def _fail(self, message: str) -> None:
        with self.lock:
            self.state, self.error = "failed", message

    def _run(self, installer: dict[str, str]) -> None:
        folder = updates_dir()
        final = folder / installer["name"]
        part = final.with_name(final.name + ".part")
        try:
            folder.mkdir(parents=True, exist_ok=True)
            for old in folder.glob("OpenAuteur-Setup-*"):  # earlier downloads are never reused
                old.unlink(missing_ok=True)
            headers = {"User-Agent": "OpenAuteur-update"}
            with httpx.Client(follow_redirects=True, timeout=30.0, headers=headers) as client:
                expected = parse_checksum(client.get(installer["sha256_url"]).text) if installer.get("sha256_url") else None
                if not expected:
                    raise ValueError("This release has no checksum file, so the update can't be verified.")
                digest = hashlib.sha256()
                with client.stream("GET", installer["url"]) as response:
                    response.raise_for_status()
                    with self.lock:
                        self.bytes_total = int(response.headers.get("content-length") or 0)
                    with part.open("wb") as fh:
                        for chunk in response.iter_bytes(1 << 20):
                            digest.update(chunk)
                            fh.write(chunk)
                            with self.lock:
                                self.bytes_done += len(chunk)
                            if self.bytes_done > MAX_BYTES:
                                raise ValueError("The download is larger than expected.")
            if digest.hexdigest() != expected:
                raise ValueError("The download does not match its checksum, so it was discarded.")
            part.replace(final)
            final.with_name(final.name + ".sha256").write_text(expected + "\n", encoding="ascii")
            with self.lock:
                self.state = "ready"
        except (httpx.HTTPError, OSError, ValueError) as exc:
            part.unlink(missing_ok=True)
            final.unlink(missing_ok=True)
            self._fail(str(exc) if isinstance(exc, ValueError) else f"Download failed: {type(exc).__name__}")


job = UpdateDownload()


class DownloadRequest(BaseModel):
    confirm: bool = False


@router.get("")
def download_status() -> dict[str, Any]:
    return job.snapshot()


@router.post("")
def download_update(body: DownloadRequest) -> dict[str, Any]:
    if not body.confirm:
        raise HTTPException(400, "Downloading needs your confirmation (confirm: true).")
    info = updates.build_response(force=True)
    installer = info.get("installer")
    if not info["update_available"] or not info["latest"] or not installer:
        raise HTTPException(409, "There is no newer installer to download.")
    if not _NAME.match(installer["name"]) or installer["name"] != f"OpenAuteur-Setup-{info['latest']}.exe":
        raise HTTPException(409, "The release's installer has an unexpected name; use the release page instead.")
    try:
        job.start(info["latest"], installer)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    return job.snapshot()
