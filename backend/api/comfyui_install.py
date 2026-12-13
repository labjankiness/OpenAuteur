"""``/api/setup/comfyui``: find, install and start ComfyUI from the Setup check (Prompt B13 part 2).

Nothing here downloads on its own. The install only starts from the user's confirmed click (``{"confirm": true}``)
and runs, in a background thread the UI polls:

1. download the official ComfyUI source of the PINNED release (``version.COMFYUI_PINNED_VERSION``, else the latest
   release if that tag is missing) from ``codeload.github.com``,
   unpack it into the chosen folder (no git needed; the zip is checked against path traversal),
2. ``python -m venv <folder>/venv``,
3. PyTorch + torchvision + torchaudio from the wheel index that matches the GPU (``setup_check.torch_index_for``),
4. ``pip install -r <folder>/requirements.txt``,
5. save the folder as ``comfyui_dir`` in the settings and (optionally) start ComfyUI.

The install is "managed": ``<folder>/.openauteur-comfyui.json`` records the installed version, date and PyTorch index;
``POST /update`` moves an existing install to the pinned release in place (models, custom nodes, user data and the venv's
PyTorch stay untouched) and ``POST /repair`` rebuilds a broken venv / reinstalls the requirements. Both are click-only jobs
of the same kind as the install. ComfyUI is started with ``--disable-auto-launch`` on 127.0.0.1: the app never opens its UI.

All subprocesses are argument lists (never a shell). ``ensure_running`` is what the backend calls at startup:
if a valid ``comfyui_dir`` is configured and ComfyUI is not answering, it starts it with the VRAM tier's flags.
"""

from __future__ import annotations

import json
import logging
import os
import platform
import re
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
from version import COMFYUI_PINNED_VERSION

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
META_FILE = ".openauteur-comfyui.json"
# Never replaced or deleted by an update: the user's models, custom nodes, workflows/settings, renders, inputs and venvs.
PRESERVED = frozenset({"models", "custom_nodes", "user", "output", "input", "temp", "venv", ".venv", ".git",
                       "extra_model_paths.yaml", "comfyui.log", META_FILE})
TORCH_PACKAGES = ("torch", "torchvision", "torchaudio")


def _torch_pip_args(index: str) -> list[str]:
    """pip arguments that install PyTorch + torchvision + torchaudio from ``index`` (torch-directml has its own set)."""
    args = setup_check.torch_install_args(index)
    return args if index == "directml" else [*TORCH_PACKAGES] + args[2:]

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


def find_broken(settings: AppSettings) -> Optional[Path]:
    """A ComfyUI folder whose venv is gone (main.py and comfy/ are there): what Repair can fix."""
    return next((p for p in candidate_folders(settings) if (p / "main.py").is_file() and (p / "comfy").is_dir()
                 and venv_python(p) is None), None)


# --------------------------------------------------------------------------- download + unpack

def _check_url(url: str) -> str:
    host = urlparse(url).hostname or ""
    if urlparse(url).scheme != "https" or not (host in ALLOWED_HOSTS or host.endswith(".githubusercontent.com")):
        raise RuntimeError(f"Refusing to download from {host or url!r}.")
    return url


_TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def desired_version() -> Optional[str]:
    """The ComfyUI release tag the app installs/updates to: ``COMFYUI_PINNED_VERSION``; the env var
    ``OPENAUTEUR_COMFYUI_VERSION`` overrides it (``latest`` returns None = newest release). No setting involved."""
    raw = (os.environ.get("OPENAUTEUR_COMFYUI_VERSION") or "").strip()
    if raw.lower() == "latest":
        return None
    return raw if _TAG_RE.match(raw) else COMFYUI_PINNED_VERSION


def tag_zip_url(tag: str) -> str:
    return f"https://codeload.github.com/{REPO}/zip/refs/tags/{tag}"


def _latest_release(client: httpx.Client) -> tuple[str, str]:
    try:
        res = client.get(RELEASE_API, headers={"Accept": "application/vnd.github+json"})
        if res.status_code == 200:
            tag = str(res.json().get("tag_name") or "")
            if tag and _TAG_RE.match(tag):
                return tag, tag_zip_url(tag)
    except (httpx.HTTPError, ValueError):
        pass
    return "master", MASTER_ZIP


def resolve_source(client: httpx.Client, version: Optional[str] = None) -> tuple[str, str]:
    """``(version label, zip url)``. ``version`` is a release tag (default: ``desired_version()``, i.e. the pinned one);
    None/``latest`` means the newest release. A pinned tag that does not exist (HTTP 404) falls back to the latest
    release, then to ``master`` if the API is unreachable."""
    if version is None:
        version = desired_version()
    if version is None:
        return _latest_release(client)
    url = tag_zip_url(version)
    try:
        if client.head(url).status_code == 404:
            log.warning("ComfyUI tag %s not found; using the latest release.", version)
            return _latest_release(client)
    except httpx.HTTPError:
        pass  # offline checks fail later with a clear download error
    return version, url


def parse_version(value: Optional[str]) -> Optional[tuple[int, ...]]:
    match = re.match(r"^v?(\d+(?:\.\d+)*)", (value or "").strip())
    return tuple(int(p) for p in match.group(1).split(".")) if match else None


def normalise_version(value: Optional[str]) -> Optional[str]:
    parsed = parse_version(value)
    return "v" + ".".join(map(str, parsed)) if parsed else (value or None)


def is_update_available(installed: Optional[str], target: Optional[str]) -> bool:
    """True when the installed ComfyUI is older than the target (pinned) release. Unknown/unparsable versions and a
    target of ``latest`` never offer an update (no network in the status call); newer installs are not downgraded."""
    have, want = parse_version(installed), parse_version(target)
    if have is None or want is None:
        return False
    width = max(len(have), len(want))
    pad = lambda t: t + (0,) * (width - len(t))  # noqa: E731
    return pad(have) < pad(want)


# --------------------------------------------------------------------------- the managed-install record

def read_meta(folder: Path) -> dict[str, Any]:
    try:
        data = json.loads((folder / META_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_meta(folder: Path, version: Optional[str], torch_index: Optional[str]) -> dict[str, Any]:
    """Record the installed ComfyUI version, the date and the PyTorch index (kept from before when not given)."""
    old = read_meta(folder)
    meta = {
        "installed_version": normalise_version(version) or old.get("installed_version"),
        "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "torch_index": torch_index or old.get("torch_index"),
        "installed_by": "OpenAuteur",
    }
    meta["first_installed_at"] = old.get("first_installed_at") or old.get("installed_at") or meta["installed_at"]
    (folder / META_FILE).write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return meta


def installed_version(folder: Path) -> Optional[str]:
    """The version ComfyUI itself reports (``comfyui_version.py``), else the one this app recorded."""
    try:
        text = (folder / "comfyui_version.py").read_text(encoding="utf-8")
        match = re.search(r"__version__\s*=\s*['\"]([^'\"]+)['\"]", text)
        if match:
            return normalise_version(match.group(1))
    except OSError:
        pass
    return normalise_version(read_meta(folder).get("installed_version"))


# --------------------------------------------------------------------------- health

def run_probe(argv: list[str], timeout: float) -> tuple[int, str]:
    """Run a short helper command (never a shell). ``(-1, '')`` means it could not run; ``(-2, '')`` a timeout."""
    kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        done = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                              stdin=subprocess.DEVNULL, check=False, **kwargs)
    except subprocess.TimeoutExpired:
        return -2, ""
    except (OSError, subprocess.SubprocessError):
        return -1, ""
    return done.returncode, (done.stdout or "").strip()


_torch_cache: dict[str, tuple[float, dict[str, Any]]] = {}
TORCH_CHECK_TIMEOUT = 15.0
TORCH_CACHE_SECONDS = 120.0


def check_torch(py: Path, use_cache: bool = True) -> dict[str, Any]:
    """Is PyTorch importable in the venv? ``ok`` is None when the check timed out (a cold import can be slow)."""
    key = str(py)
    hit = _torch_cache.get(key)
    if use_cache and hit and time.time() - hit[0] < TORCH_CACHE_SECONDS:
        return hit[1]
    code, out = run_probe([str(py), "-c", "import torch; print(torch.__version__)"], TORCH_CHECK_TIMEOUT)
    result: dict[str, Any] = {"ok": None if code == -2 else code == 0, "version": out.splitlines()[-1] if code == 0 and out else None}
    if code != -2:
        _torch_cache[key] = (time.time(), result)
    return result


def health(folder: Path, running: bool, *, probe_torch: bool = True) -> dict[str, Any]:
    """Summary of an installed folder: main.py + venv present, PyTorch importable (skipped while ComfyUI answers,
    which proves it works), running. ``ok`` is False when something needs a Repair."""
    py = venv_python(folder)
    main_ok = (folder / "main.py").is_file()
    problems: list[str] = []
    if not main_ok:
        problems.append("main.py is missing")
    if py is None:
        problems.append("the Python environment (venv) is missing")
    torch: dict[str, Any] = {"ok": None, "version": None}
    if py is not None and not running and probe_torch:
        torch = check_torch(py)
        if torch["ok"] is False:
            problems.append("PyTorch cannot be imported in the venv")
    elif running:
        torch = {"ok": True, "version": None}
    return {"ok": not problems, "main_py": main_ok, "venv": py is not None, "torch_importable": torch["ok"],
            "torch_version": torch["version"], "running": running, "problems": problems}


def safe_extract(archive: Path, target: Path, skip: frozenset[str] = frozenset()) -> int:
    """Unpack a GitHub source zip into ``target``, dropping its single top-level folder. Top-level names in ``skip`` are
    left out (used by updates so user data is never overwritten). Returns the file count."""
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
            if not rel or rel.split("/", 1)[0] in skip:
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


STEPS_TOTAL = {"install": 5, "update": 4, "repair": 5}


def _torch_constraints(py: Path, folder: Path) -> Optional[Path]:
    """A pip constraints file pinning the torch/torchvision/torchaudio versions installed in the venv, or None."""
    code = ("import importlib.metadata as m\n"
            f"for n in {list(TORCH_PACKAGES)!r}:\n"
            "    try: print(n + '==' + m.version(n))\n"
            "    except m.PackageNotFoundError: pass\n")
    rc, out = run_probe([str(py), "-c", code], 30)
    lines = [ln.strip() for ln in out.splitlines() if "==" in ln] if rc == 0 else []
    if not lines:
        return None
    path = folder / ".openauteur-constraints.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


class ComfyInstallJob:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self.id: Optional[str] = None
        self.status = "idle"  # idle | running | done | failed | cancelled
        self.kind = "install"  # install | update | repair (one job type, shared log polling)
        self.version: Optional[str] = None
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
                "id": self.id, "status": self.status, "kind": self.kind, "version": self.version, "step": self.step, "steps_total": self.steps_total,
                "step_label": self.step_label, "folder": self.folder, "torch_index": self.index, "error": self.error,
                "started_at": self.started_at, "finished_at": self.finished_at,
                "lines": [{"seq": n, "text": t} for n, t in self.lines if n > after], "last_seq": self.seq,
            }

    def start(self, folder: Path, index: str, start_after: bool, kind: str = "install") -> None:
        if self.status == "running":
            raise RuntimeError("A ComfyUI install is already running.")
        if kind not in STEPS_TOTAL:
            raise ValueError(f"Unknown job kind {kind!r}")
        self.reset()
        self.id = uuid.uuid4().hex[:12]
        self.status = "running"
        self.kind = kind
        self.folder = str(folder)
        self.index = index
        self.steps_total = STEPS_TOTAL[kind]
        self.started_at = time.time()
        self.thread = threading.Thread(target=self._run, args=(folder, index, start_after), name=f"comfyui-{kind}", daemon=True)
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
            {"install": self._do_install, "update": self._do_update, "repair": self._do_repair}[self.kind](folder, index, start_after)
            self.status = "done"
        except InstallCancelled:
            self.status = "cancelled"
            self.log("Cancelled. Partial files stay in the folder; run it again to continue.")
        except (OSError, RuntimeError, httpx.HTTPError, zipfile.BadZipFile) as exc:
            self.error = str(exc)[:300]
            self.status = "failed"
            self.log(f"Failed: {self.error}")
        finally:
            self.proc = None
            self.finished_at = time.time()
            _torch_cache.clear()

    def _do_install(self, folder: Path, index: str, start_after: bool) -> None:
        self._download_and_unpack(folder)
        self._make_venv(folder)
        py = venv_python(folder)
        if py is None:
            raise RuntimeError("The virtual environment was not created.")
        self._begin(3, f"PyTorch ({index})")
        self._pip(py, _torch_pip_args(index))
        self._begin(4, "ComfyUI requirements")
        self._pip(py, ["-r", str(folder / "requirements.txt")])
        self._begin(5, "Saving the folder in Settings")
        settings = load_settings()
        save_settings(settings.model_copy(update={"comfyui_dir": str(folder)}))
        write_meta(folder, installed_version(folder) or self.version, index)
        if start_after:
            self.log(start_comfyui(folder, load_settings()) or "ComfyUI is already running or could not be started; see the log.")
        self.log("Done. ComfyUI is installed; download its models from the starter pack below.")

    def _do_update(self, folder: Path, index: str, start_after: bool) -> None:
        """Move an existing install to the pinned release in place: models, custom nodes, user data, outputs and the
        venv's PyTorch stay as they are; only ComfyUI's own files are replaced and its requirements re-run."""
        py = venv_python(folder)
        if py is None or not (folder / "main.py").is_file():
            raise RuntimeError(f"{folder} is not a ComfyUI folder with its own venv; use Repair instead.")
        self._stop_ours()
        before = installed_version(folder)
        self._fetch_source(folder, 1, "Download the pinned ComfyUI release", replace=True)
        self._begin(3, "ComfyUI requirements (PyTorch is left as it is)")
        self._requirements(py, folder)
        self._begin(4, "Recording the version")
        meta = write_meta(folder, installed_version(folder) or self.version, None)
        self.log(f"ComfyUI {before or 'unknown'} -> {meta['installed_version']}. Models, custom nodes, user data and the venv's PyTorch were not touched.")
        if start_after:
            self.log(start_comfyui(folder, load_settings()) or "ComfyUI is already running or could not be started; see the log.")

    def _do_repair(self, folder: Path, index: str, start_after: bool) -> None:
        """Fix a broken install: missing ComfyUI files, a broken/missing venv, a PyTorch that cannot be imported,
        then reinstall the requirements. Models, custom nodes and user data are never touched."""
        self._stop_ours()
        self._begin(1, "Check ComfyUI's files")
        if (folder / "main.py").is_file():
            self.log("main.py is there.")
        else:
            self._fetch_source(folder, 1, "Download the pinned ComfyUI release", replace=True, counted=False)
        self._begin(2, "Check the Python environment")
        py = venv_python(folder)
        if py is not None and run_probe([str(py), "-c", "import sys"], 30)[0] == 0:
            self.log(f"The venv works ({py}).")
        else:
            if py is not None:
                venv_dir = py.parent.parent
                if venv_dir.name in ("venv", ".venv") and venv_dir.parent == folder:
                    self.log(f"The venv at {venv_dir} is broken; recreating it.")
                    shutil.rmtree(venv_dir, ignore_errors=True)
            if self._run_cmd([sys.executable, "-m", "venv", str(folder / "venv")]) != 0:
                raise RuntimeError("Could not create the virtual environment (is the python 'venv' module available?).")
            py = venv_python(folder)
            if py is None:
                raise RuntimeError("The virtual environment was not created.")
        self._begin(3, "Check PyTorch")
        if check_torch(py, use_cache=False)["ok"] is not False:
            self.log("PyTorch imports fine; keeping it.")
        else:
            index = index or read_meta(folder).get("torch_index") or _detected_index()
            self.log(f"PyTorch is missing or broken; reinstalling the {index} build.")
            self._pip(py, ["--force-reinstall", *_torch_pip_args(index)])
        self._begin(4, "ComfyUI requirements")
        self._requirements(py, folder)
        self._begin(5, "Recording the repair")
        write_meta(folder, installed_version(folder) or self.version, index or None)
        if start_after:
            self.log(start_comfyui(folder, load_settings()) or "ComfyUI is already running or could not be started; see the log.")
        self.log("Done. The Python environment and requirements are in order.")

    def _stop_ours(self) -> None:
        if _started is not None and _started.poll() is None:
            self.log("Stopping the ComfyUI this app started...")
            stop_started(wait=10.0)

    def _requirements(self, py: Path, folder: Path) -> None:
        """``pip install -r requirements.txt`` with the venv's current torch/torchvision/torchaudio pinned by a
        constraints file, so a newer ComfyUI cannot swap the CUDA build for a CPU one from PyPI."""
        constraints = _torch_constraints(py, folder)
        try:
            extra = ["-c", str(constraints)] if constraints else []
            if constraints:
                self.log("Keeping the installed PyTorch: " + ", ".join(constraints.read_text(encoding="utf-8").split()))
            self._pip(py, ["-r", str(folder / "requirements.txt"), *extra])
        finally:
            if constraints:
                constraints.unlink(missing_ok=True)

    # -- steps
    def _download_zip(self, archive: Path) -> str:
        """Download the pinned (or overridden) release source to ``archive``. Returns the version label."""
        with httpx.Client(timeout=httpx.Timeout(30.0, read=120.0), follow_redirects=True) as client:
            label, url = resolve_source(client)
            self.version = label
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
        return label

    def _download_and_unpack(self, folder: Path) -> None:
        self._begin(1, "Download ComfyUI")
        if (folder / "main.py").is_file():
            self.log(f"{folder} already holds ComfyUI; keeping it.")
            return
        folder.mkdir(parents=True, exist_ok=True)
        archive = folder.parent / f"{folder.name}.download.zip"
        self._download_zip(archive)
        self.log("Unpacking…")
        files = safe_extract(archive, folder)
        archive.unlink(missing_ok=True)
        if not (folder / "main.py").is_file():
            raise RuntimeError("The downloaded archive does not look like ComfyUI (no main.py).")
        self.log(f"Unpacked {files} files.")

    def _fetch_source(self, folder: Path, number: int, label: str, *, replace: bool, counted: bool = True) -> None:
        """Download the release and replace ComfyUI's own files in ``folder`` in place. The archive is unpacked into a
        staging folder first (so a failed download leaves the install as it was); ``PRESERVED`` names (models,
        custom_nodes, user, output, input, venvs, ...) are neither unpacked nor deleted."""
        if counted:
            self._begin(number, label)
        if (folder / ".git").exists():
            raise RuntimeError(f"{folder} is a git checkout; update it with git yourself (the app only manages its own downloads).")
        archive = folder.parent / f"{folder.name}.download.zip"
        staging = folder.parent / f"{folder.name}.update-tmp"
        shutil.rmtree(staging, ignore_errors=True)
        try:
            self._download_zip(archive)
            if self.cancelled:
                raise InstallCancelled()
            self.log("Unpacking...")
            files = safe_extract(archive, staging, skip=PRESERVED)
            if not (staging / "main.py").is_file():
                raise RuntimeError("The downloaded archive does not look like ComfyUI (no main.py).")
            if counted:
                self._begin(number + 1, "Replace ComfyUI's files (models, custom nodes and user data stay)")
            for entry in sorted(staging.iterdir()):
                dest = folder / entry.name
                if dest.is_dir() and not dest.is_symlink():
                    shutil.rmtree(dest)
                elif dest.exists() or dest.is_symlink():
                    dest.unlink()
                shutil.move(str(entry), str(dest))
            self.log(f"Replaced {files} files.")
        finally:
            archive.unlink(missing_ok=True)
            shutil.rmtree(staging, ignore_errors=True)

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


def comfyui_command(py: Path, port: int = PORT) -> list[str]:
    """Managed ComfyUI is hidden: loopback only and never opens its browser UI (``--disable-auto-launch``)."""
    return [str(py), "main.py", "--listen", HOST, "--port", str(port), "--disable-auto-launch"]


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
    command = comfyui_command(py, urlparse(settings.comfyui_url).port or PORT) + tier_flags(gpu0_vram_gb())
    if read_meta(folder).get("torch_index") == "directml" and "--directml" not in command:
        command += ["--directml"] + ([] if os.environ.get("OPENAUTEUR_COMFYUI_FLAGS") is not None else ["--lowvram"])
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


def owns_running() -> bool:
    """Whether the ComfyUI process this backend started is still alive."""
    return _started is not None and _started.poll() is None


def stop_started(wait: float = 0.0) -> None:
    """Stop the ComfyUI this backend started (never one the user started themselves); optionally wait for it to exit."""
    global _started
    proc, _started = _started, None
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except OSError:
            return
        end = time.time() + wait
        while wait and proc.poll() is None and time.time() < end:
            time.sleep(0.1)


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
    broken = None if found else find_broken(settings)
    managed = found or broken
    running = reachable(settings.comfyui_url)
    pinned = desired_version()
    have = installed_version(managed) if managed else None
    meta = read_meta(managed) if managed else {}
    return {
        "installed_folder": str(found) if found else None,
        "broken_folder": str(broken) if broken else None,
        "installed_version": have,
        "installed_at": meta.get("installed_at"),
        "installed_torch_index": meta.get("torch_index"),
        "pinned_version": pinned or "latest",
        "update_available": bool(found) and is_update_available(have, pinned),
        "health": health(managed, running) if managed else None,
        "configured_folder": settings.comfyui_dir,
        "default_folder": str(default_dir()),
        "running": running,
        "url": settings.comfyui_url,
        "torch_index": _detected_index(),
        "torch_indexes": list(setup_check.TORCH_INDEXES),
        "source": f"https://github.com/{REPO} (official source release {pinned or 'latest'})",
        "steps": [
            f"Download ComfyUI {pinned or 'latest'} (about 10 MB) from github.com",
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


class ManageRequest(BaseModel):
    confirm: bool = False
    torch_index: Optional[str] = None
    start_after: bool = True


def _managed_folder(body: ManageRequest, what: str) -> tuple[Path, str]:
    """Validate an update/repair request: needs confirmation, a found ComfyUI folder, and no ComfyUI we cannot stop."""
    if not body.confirm:
        raise HTTPException(400, f"{what} ComfyUI needs your confirmation (confirm: true).")
    settings = load_settings()
    folder = find_installed(settings) or (find_broken(settings) if what == "Repairing" else None)
    if folder is None:
        raise HTTPException(404, "No ComfyUI folder was found. Install it from the Setup check first.")
    if reachable(settings.comfyui_url) and not owns_running():
        raise HTTPException(409, "ComfyUI is running and was not started by OpenAuteur. Close it first, then try again.")
    index = body.torch_index or read_meta(folder).get("torch_index") or ""
    if index and index not in setup_check.TORCH_INDEXES:
        raise HTTPException(400, f"Unknown PyTorch index {index!r}; use one of {', '.join(setup_check.TORCH_INDEXES)}.")
    return folder, index


@router.post("/update")
def comfyui_update(body: ManageRequest) -> dict[str, Any]:
    """Click-only: update the installed ComfyUI to the pinned release in place (models, custom nodes, user data and the
    venv's PyTorch are not touched; only the requirements are re-run)."""
    folder, index = _managed_folder(body, "Updating")
    try:
        job.start(folder, index, body.start_after, kind="update")
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    return job.snapshot()


@router.post("/repair")
def comfyui_repair(body: ManageRequest) -> dict[str, Any]:
    """Click-only: recreate a broken venv, reinstall a broken PyTorch and the requirements. Nothing of the user's is touched."""
    folder, index = _managed_folder(body, "Repairing")
    try:
        job.start(folder, index, body.start_after, kind="repair")
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    return job.snapshot()
