"""``/api/setup/comfyui``: find, install and start ComfyUI from the Setup check (Prompt B13 part 2).

Nothing here downloads on its own. The install only starts from the user's confirmed click (``{"confirm": true}``)
and runs, in a background thread the UI polls:

1. download the official ComfyUI source (latest GitHub release, else ``master``) from ``codeload.github.com``,
   unpack it into the chosen folder (no git needed; the zip is checked against path traversal),
2. ``python -m venv <folder>/venv``,
3. PyTorch + torchvision + torchaudio from the wheel index that matches the GPU (``setup_check.torch_index_for``),
4. ``pip install -r <folder>/requirements.txt``,
5. save the folder as ``comfyui_dir`` in the settings and (optionally) start ComfyUI.

All subprocesses are argument lists (never a shell). ``ensure_running`` is what the backend calls at startup:
if a valid ``comfyui_dir`` is configured and ComfyUI is not answering, it starts it with the VRAM tier's flags.
"""

from __future__ import annotations

import json
import logging
import os
import platform
import shlex
import shutil
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from collections import deque
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core import model_catalog
from models.settings import AppSettings

from . import setup_check
from .settings_store import load_settings, save_settings

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/setup/comfyui", tags=["setup"])

REPO = "comfyanonymous/ComfyUI"
RELEASE_API = f"https://api.github.com/repos/{REPO}/releases/latest"
MASTER_ZIP = f"https://codeload.github.com/{REPO}/zip/refs/heads/master"
ALLOWED_HOSTS = {"api.github.com", "codeload.github.com", "github.com"}
PIP_FLAGS = ["--disable-pip-version-check", "--progress-bar", "off", "--no-input"]
MAX_LINES = 600
HOST, PORT = "127.0.0.1", 8188

_popen = subprocess.Popen  # tests replace this with a fake


# --------------------------------------------------------------------------- locating a ComfyUI folder

def _writable_parent(folder: Path) -> bool:
    """Whether ``folder`` can be created (its nearest existing parent is a writable directory)."""
    probe = folder
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return probe.is_dir() and os.access(probe, os.W_OK)


def default_dir() -> Path:
    """Where a fresh install goes unless the user picks a folder: side by side with the app.

    The desktop app sets ``OPENAUTEUR_COMFYUI_DEFAULT_DIR`` to ``<install folder>/ComfyUI`` (next to
    ``OpenAuteur.exe``); when that place is not writable, or outside the desktop app, it falls back to
    the app's data folder."""
    override = os.environ.get("OPENAUTEUR_COMFYUI_DEFAULT_DIR")
    if override and override.strip():
        side_by_side = Path(override.strip()).expanduser()
        if _writable_parent(side_by_side):
            return side_by_side
    system = platform.system()
    if system == "Windows":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif system == "Darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "OpenAuteur" / "ComfyUI"


def venv_python(folder: Path) -> Optional[Path]:
    for name in ("venv", ".venv"):
        for rel in (("Scripts", "python.exe"), ("bin", "python")):
            candidate = folder.joinpath(name, *rel)
            if candidate.is_file():
                return candidate
    return None


def is_comfyui_folder(folder: Path) -> bool:
    """A ComfyUI checkout with its own virtual environment (what ``launch.py`` and ``start`` need)."""
    return (folder / "main.py").is_file() and venv_python(folder) is not None


def candidate_folders(settings: AppSettings) -> list[Path]:
    seen: list[Path] = []
    raw = [settings.comfyui_dir, os.environ.get("OPENAUTEUR_COMFYUI_DIR"), default_dir(),
           Path.home() / "ComfyUI", Path.home() / "Documents" / "ComfyUI"]
    for item in raw:
        if item and str(item).strip():
            path = Path(str(item).strip()).expanduser()
            if path not in seen:
                seen.append(path)
    return seen


def find_installed(settings: AppSettings) -> Optional[Path]:
    return next((p for p in candidate_folders(settings) if is_comfyui_folder(p)), None)


# --------------------------------------------------------------------------- download + unpack

def _check_url(url: str) -> str:
    host = urlparse(url).hostname or ""
    if urlparse(url).scheme != "https" or not (host in ALLOWED_HOSTS or host.endswith(".githubusercontent.com")):
        raise RuntimeError(f"Refusing to download from {host or url!r}.")
    return url


def resolve_source(client: httpx.Client) -> tuple[str, str]:
    """``(version label, zip url)`` of the latest ComfyUI release; ``master`` if the API is unreachable."""
    try:
        res = client.get(RELEASE_API, headers={"Accept": "application/vnd.github+json"})
        if res.status_code == 200:
            data = res.json()
            tag = str(data.get("tag_name") or "")
            if tag:
                return tag, f"https://codeload.github.com/{REPO}/zip/refs/tags/{tag}"
    except (httpx.HTTPError, ValueError):
        pass
    return "master", MASTER_ZIP


def safe_extract(archive: Path, target: Path) -> int:
    """Unpack a GitHub source zip into ``target``, dropping its single top-level folder. Returns the file count."""
    target = target.resolve()
    count = 0
    with zipfile.ZipFile(archive) as zf:
        names = [n for n in zf.namelist() if n and not n.startswith("__MACOSX")]
        top = {n.split("/", 1)[0] for n in names}
        strip = len(top) == 1
        for info in zf.infolist():
            name = info.filename
            if name not in names:
                continue
            rel = name.split("/", 1)[1] if strip and "/" in name else ("" if strip else name)
            if not rel:
                continue
            dest = (target / rel).resolve()
            if target != dest and target not in dest.parents:
                raise RuntimeError(f"Unsafe path in the ComfyUI archive: {name}")
            if info.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, dest.open("wb") as out:
                shutil.copyfileobj(src, out)
            count += 1
    return count


# --------------------------------------------------------------------------- the install job

class InstallCancelled(Exception):
    pass


class ComfyInstallJob:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self.id: Optional[str] = None
        self.status = "idle"  # idle | running | done | failed | cancelled
        self.step = 0
        self.steps_total = 0
        self.step_label = ""
        self.folder: Optional[str] = None
        self.index = ""
        self.error: Optional[str] = None
        self.started_at: Optional[float] = None
        self.finished_at: Optional[float] = None
        self.lines: deque[tuple[int, str]] = deque(maxlen=MAX_LINES)
        self.seq = 0
        self.proc: Optional[Any] = None
        self.cancelled = False
        self.thread: Optional[threading.Thread] = None

    def log(self, text: str) -> None:
        with self.lock:
            self.seq += 1
            self.lines.append((self.seq, text.rstrip("\r\n")[:500]))

    def snapshot(self, after: int = 0) -> dict[str, Any]:
        with self.lock:
            return {
                "id": self.id, "status": self.status, "step": self.step, "steps_total": self.steps_total,
                "step_label": self.step_label, "folder": self.folder, "torch_index": self.index, "error": self.error,
                "started_at": self.started_at, "finished_at": self.finished_at,
                "lines": [{"seq": n, "text": t} for n, t in self.lines if n > after], "last_seq": self.seq,
            }

    def start(self, folder: Path, index: str, start_after: bool) -> None:
        if self.status == "running":
            raise RuntimeError("A ComfyUI install is already running.")
        self.reset()
        self.id = uuid.uuid4().hex[:12]
        self.status = "running"
        self.folder = str(folder)
        self.index = index
        self.steps_total = 5
        self.started_at = time.time()
        self.thread = threading.Thread(target=self._run, args=(folder, index, start_after), name="comfyui-install", daemon=True)
        self.thread.start()

    def cancel(self) -> None:
        self.cancelled = True
        proc = self.proc
        if proc is not None:
            try:
                proc.terminate()
            except OSError:
                pass

    def _begin(self, number: int, label: str) -> None:
        if self.cancelled:
            raise InstallCancelled()
        self.step, self.step_label = number, label
        self.log(f"[{number}/{self.steps_total}] {label}")

    def _run(self, folder: Path, index: str, start_after: bool) -> None:
        try:
            self._download_and_unpack(folder)
            self._make_venv(folder)
            py = venv_python(folder)
            if py is None:
                raise RuntimeError("The virtual environment was not created.")
            self._begin(3, f"PyTorch ({index})")
            self._pip(py, ["torch", "torchvision", "torchaudio"] + setup_check.torch_install_args(index)[2:])
            self._begin(4, "ComfyUI requirements")
            self._pip(py, ["-r", str(folder / "requirements.txt")])
            self._begin(5, "Saving the folder in Settings")
            settings = load_settings()
            save_settings(settings.model_copy(update={"comfyui_dir": str(folder)}))
            if start_after:
                self.log(start_comfyui(folder, load_settings()) or "ComfyUI is already running or could not be started; see the log.")
            self.log("Done. ComfyUI is installed; download its models from the starter pack below.")
            self.status = "done"
        except InstallCancelled:
            self.status = "cancelled"
            self.log("Cancelled. Partial files stay in the folder; run the install again to continue.")
        except (OSError, RuntimeError, httpx.HTTPError, zipfile.BadZipFile) as exc:
            self.error = str(exc)[:300]
            self.status = "failed"
            self.log(f"Failed: {self.error}")
        finally:
            self.proc = None
            self.finished_at = time.time()

    # -- steps
    def _download_and_unpack(self, folder: Path) -> None:
        self._begin(1, "Download ComfyUI")
        if (folder / "main.py").is_file():
            self.log(f"{folder} already holds ComfyUI; keeping it.")
            return
        folder.mkdir(parents=True, exist_ok=True)
        archive = folder.parent / f"{folder.name}.download.zip"
        with httpx.Client(timeout=httpx.Timeout(30.0, read=120.0), follow_redirects=True) as client:
            label, url = resolve_source(client)
            self.log(f"ComfyUI {label}: {_check_url(url)}")
            with client.stream("GET", url) as res:
                res.raise_for_status()
                _check_url(str(res.url))
                total = int(res.headers.get("content-length") or 0)
                done, last = 0, 0
                with archive.open("wb") as out:
                    for chunk in res.iter_bytes(1 << 16):
                        if self.cancelled:
                            raise InstallCancelled()
                        out.write(chunk)
                        done += len(chunk)
                        if done - last >= 4 << 20:
                            last = done
                            self.log(f"  {done / 1e6:.0f} MB" + (f" of {total / 1e6:.0f} MB" if total else ""))
        self.log("Unpacking…")
        files = safe_extract(archive, folder)
        archive.unlink(missing_ok=True)
        if not (folder / "main.py").is_file():
            raise RuntimeError("The downloaded archive does not look like ComfyUI (no main.py).")
        self.log(f"Unpacked {files} files.")

    def _make_venv(self, folder: Path) -> None:
        self._begin(2, "Create ComfyUI's own Python environment")
        if venv_python(folder) is not None:
            self.log("A venv already exists; keeping it.")
            return
        if self._run_cmd([sys.executable, "-m", "venv", str(folder / "venv")]) != 0:
            raise RuntimeError("Could not create the virtual environment (is the python 'venv' module available?).")

    def _pip(self, py: Path, args: list[str]) -> None:
        argv = [str(py), "-m", "pip", "install", *PIP_FLAGS, *args]
        self.log(" ".join(argv))
        code = self._run_cmd(argv)
        if self.cancelled:
            raise InstallCancelled()
        if code != 0:
            raise RuntimeError(f"pip exited with code {code} ({' '.join(args[:2])}…)")

    def _run_cmd(self, argv: list[str]) -> int:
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


job = ComfyInstallJob()


# --------------------------------------------------------------------------- starting ComfyUI

_started: Optional[Any] = None  # the process this backend started (stopped again at shutdown)


def reachable(url: str, timeout: float = 2.0) -> bool:
    try:
        return httpx.get(f"{url.rstrip('/')}/system_stats", timeout=timeout).status_code == 200
    except httpx.HTTPError:
        return False


def tier_flags(vram_gb: Optional[float]) -> list[str]:
    """ComfyUI memory flags for the GPU's VRAM group (``OPENAUTEUR_COMFYUI_FLAGS`` overrides, like ``launch.py``)."""
    override = os.environ.get("OPENAUTEUR_COMFYUI_FLAGS")
    if override is not None:
        return shlex.split(override, posix=True)
    if not vram_gb:
        return []
    return list(model_catalog.tier_for_vram(vram_gb).get("comfyui_flags", []))


def gpu0_vram_gb() -> Optional[float]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--query-gpu=memory.total", "--format=csv,noheader,nounits", "--id=0"],
                             capture_output=True, text=True, timeout=15, check=False).stdout.strip()
        return round(float(out.splitlines()[0]) / 1024, 1)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def start_comfyui(folder: Path, settings: AppSettings) -> Optional[str]:
    """Start ComfyUI from ``folder`` unless it already answers. Returns a one-line message, or None if nothing was done."""
    global _started
    if reachable(settings.comfyui_url):
        return None
    py = venv_python(folder)
    if py is None or not (folder / "main.py").is_file():
        return f"{folder} is not a ComfyUI folder with its own venv."
    if _started is not None and _started.poll() is None:
        return "ComfyUI is starting."
    command = [str(py), "main.py", "--listen", HOST, "--port", str(urlparse(settings.comfyui_url).port or PORT)]
    command += tier_flags(gpu0_vram_gb())
    kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        log_file = (folder / "comfyui.log").open("ab")
        _started = _popen(command, cwd=str(folder), stdout=log_file, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **kwargs)
    except OSError as exc:
        return f"Could not start ComfyUI: {exc}"
    return f"Started ComfyUI from {folder} (log: {folder / 'comfyui.log'})."


def ensure_running() -> Optional[str]:
    """Called when the backend starts: bring up the configured ComfyUI so the installed app needs no console.
    Skipped for mock mode, when ``OPENAUTEUR_NO_COMFYUI_AUTOSTART`` is set, and when nothing is configured."""
    if os.environ.get("OPENAUTEUR_NO_COMFYUI_AUTOSTART"):
        return None
    settings = load_settings()
    if settings.mock_mode:
        return None
    raw = settings.comfyui_dir or os.environ.get("OPENAUTEUR_COMFYUI_DIR")
    if not raw or not is_comfyui_folder(Path(raw).expanduser()):
        return None
    message = start_comfyui(Path(raw).expanduser(), settings)
    if message:
        log.info("ComfyUI: %s", message)
    return message


def stop_started() -> None:
    """Stop the ComfyUI this backend started (never one the user started themselves)."""
    global _started
    proc, _started = _started, None
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except OSError:
            pass


# --------------------------------------------------------------------------- routes

class InstallRequest(BaseModel):
    confirm: bool = False
    folder: Optional[str] = None
    torch_index: Optional[str] = None
    start_after: bool = True


def _detected_index() -> str:
    from .hardware import detect_compute

    return setup_check.torch_index_for(detect_compute().model_dump())


@router.get("")
def comfyui_status() -> dict[str, Any]:
    settings = load_settings()
    found = find_installed(settings)
    return {
        "installed_folder": str(found) if found else None,
        "configured_folder": settings.comfyui_dir,
        "default_folder": str(default_dir()),
        "running": reachable(settings.comfyui_url),
        "url": settings.comfyui_url,
        "torch_index": _detected_index(),
        "torch_indexes": list(setup_check.TORCH_INDEXES),
        "source": f"https://github.com/{REPO} (official source release)",
        "steps": [
            "Download ComfyUI (about 10 MB) from github.com",
            "Create its own Python environment (venv)",
            "Install PyTorch (about 2.5-3 GB for CUDA builds)",
            "Install ComfyUI's requirements",
            "Save the folder in Settings and start ComfyUI",
        ],
        "job": job.snapshot(),
    }


@router.post("/install")
def comfyui_install(body: InstallRequest) -> dict[str, Any]:
    if not body.confirm:
        raise HTTPException(400, "Installing ComfyUI needs your confirmation (confirm: true).")
    index = body.torch_index or _detected_index()
    if index not in setup_check.TORCH_INDEXES:
        raise HTTPException(400, f"Unknown PyTorch index {index!r}; use one of {', '.join(setup_check.TORCH_INDEXES)}.")
    folder = Path(body.folder.strip()).expanduser() if body.folder and body.folder.strip() else default_dir()
    if not folder.is_absolute():
        raise HTTPException(400, "Choose an absolute folder path.")
    if folder.exists() and not folder.is_dir():
        raise HTTPException(400, f"{folder} is a file.")
    if folder.is_dir() and any(folder.iterdir()) and not (folder / "main.py").is_file():
        raise HTTPException(400, f"{folder} is not empty and is not a ComfyUI folder; pick an empty or new folder.")
    try:
        job.start(folder, index, body.start_after)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    return job.snapshot()


@router.get("/install")
def comfyui_install_progress(after: int = 0) -> dict[str, Any]:
    return job.snapshot(after)


@router.post("/install/cancel")
def comfyui_install_cancel() -> dict[str, Any]:
    job.cancel()
    return job.snapshot()


@router.post("/start")
def comfyui_start() -> dict[str, Any]:
    """Start the configured / detected ComfyUI (click-only from the Setup check)."""
    settings = load_settings()
    found = find_installed(settings)
    if found is None:
        raise HTTPException(404, "No ComfyUI folder with its own venv was found. Install it from the Setup check first.")
    if settings.comfyui_dir != str(found):
        settings = save_settings(settings.model_copy(update={"comfyui_dir": str(found)}))
    return {"message": start_comfyui(found, settings) or "ComfyUI is already running.", "folder": str(found)}
