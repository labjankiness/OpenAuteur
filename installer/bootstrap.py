"""``OpenAuteur.exe`` (``OpenAuteur-engine`` on macOS): first-run setup, then the normal launcher. Frozen with PyInstaller (``installer/build.py``).

The installer copies the app (backend source, ``shared/``, the built editor, ``launch.py``) next to this exe.
On every start this program:

1. finds the app's Python environment, ``backend/.venv``. If it is missing, it finds Python 3.10–3.13 on the
   machine (``py`` launcher or ``python`` on PATH), or offers to install Python 3.12 with winget (asks first),
   creates the environment and installs ``backend/requirements.txt``;
2. re-installs the requirements when that file changed (an app update), tracked by a hash in the venv;
3. runs ``launch.py --built`` with that Python, passing on any extra arguments.

Standard library only. Subprocesses get argument lists, never a shell (CLAUDE.md rule 6).
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional

MIN_PY = (3, 10)
MAX_PY = (3, 13)  # the AI packages (torch, kokoro) lag behind new Python releases
READY_MARKER = ".openauteur-requirements"


class SetupError(RuntimeError):
    pass


def app_root() -> Path:
    """The app folder (the one holding ``launch.py``): ``OPENAUTEUR_APP_ROOT`` if set (desktop app), else next
    to the frozen exe or one level up (the desktop app ships the engine unpacked in ``engine/``), or the
    repository when run as a script."""
    if os.environ.get("OPENAUTEUR_APP_ROOT"):
        return Path(os.environ["OPENAUTEUR_APP_ROOT"]).resolve()
    if getattr(sys, "frozen", False):
        here = Path(sys.executable).resolve().parent
        return here if (here / "launch.py").is_file() or not (here.parent / "launch.py").is_file() else here.parent
    return Path(__file__).resolve().parent.parent


def say(message: str) -> None:
    print(f"[OpenAuteur] {message}", flush=True)


def venv_python(venv: Path) -> Optional[Path]:
    for candidate in (venv / "Scripts" / "python.exe", venv / "bin" / "python"):
        if candidate.is_file():
            return candidate
    return None


def parse_version(text: str) -> Optional[tuple[int, int]]:
    match = re.search(r"(\d+)\.(\d+)", text)
    return (int(match.group(1)), int(match.group(2))) if match else None


def version_ok(version: Optional[tuple[int, int]]) -> bool:
    return version is not None and MIN_PY <= version <= MAX_PY


def python_candidates() -> list[list[str]]:
    """Commands that may start a suitable Python, best first."""
    found: list[list[str]] = []
    py = shutil.which("py")
    if py:
        found += [[py, f"-3.{minor}"] for minor in (12, 11, 13, 10)]
    if sys.platform == "darwin":
        # Homebrew (Apple Silicon, then Intel) and python.org installs. /usr/bin/python3 is skipped: it is an old
        # 3.9 at best, and without the Xcode command line tools it pops up an install dialog instead of running.
        for base in ("/opt/homebrew/bin", "/usr/local/bin"):
            found += [[f"{base}/python3.{minor}"] for minor in (12, 11, 13, 10) if Path(f"{base}/python3.{minor}").is_file()]
        frameworks = Path("/Library/Frameworks/Python.framework/Versions")
        found += [[str(frameworks / f"3.{minor}" / "bin" / "python3")] for minor in (12, 11, 13, 10)
                  if (frameworks / f"3.{minor}" / "bin" / "python3").is_file()]
    if sys.platform.startswith("linux"):
        found += [[exe] for exe in (shutil.which(f"python3.{minor}") for minor in (12, 11, 13, 10)) if exe]
    for name in ("python3", "python"):
        exe = shutil.which(name)
        if exe and "WindowsApps" not in exe and exe != "/usr/bin/python3":  # Store alias / macOS stub
            found.append([exe])
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Python"
    if local.is_dir():
        found += [[str(p)] for p in sorted(local.glob("Python3*/python.exe"), reverse=True)]
    return found


def probe(command: list[str]) -> Optional[tuple[int, int]]:
    try:
        out = subprocess.run([*command, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
                             capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_version(out.stdout) if out.returncode == 0 else None


def find_python(candidates: Optional[list[list[str]]] = None,
                probe_fn: Callable[[list[str]], Optional[tuple[int, int]]] = probe) -> Optional[list[str]]:
    for command in candidates if candidates is not None else python_candidates():
        if version_ok(probe_fn(command)):
            return command
    return None


def ask(question: str) -> bool:
    try:
        return input(f"[OpenAuteur] {question} [Y/n] ").strip().lower() in {"", "y", "yes"}
    except EOFError:
        return False


def install_python() -> None:
    """Install Python 3.12 for the user: winget on Windows, Homebrew on macOS."""
    if sys.platform == "darwin":
        brew = shutil.which("brew") or next((b for b in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew") if Path(b).is_file()), None)
        if not brew:
            raise SetupError("Python 3.12 is needed. Install it from https://www.python.org/downloads/macos/ and start OpenAuteur again.")
        say("Installing Python 3.12 with Homebrew...")
        subprocess.run([brew, "install", "python@3.12"], check=False)
        return
    install_python_with_winget()


LINUX_PYTHON_HELP = ("Python 3.10-3.13 with venv is needed. Install it with your package manager, e.g. "
                     "Ubuntu/Debian: sudo apt install python3 python3-venv; Fedora: sudo dnf install python3; "
                     "then start OpenAuteur again.")


def python_install_question() -> str:
    if sys.platform == "darwin":
        return "Python 3.10-3.13 was not found. Install Python 3.12 now with Homebrew (about 60 MB)?"
    return "Python 3.10-3.13 was not found. Install Python 3.12 now with winget (about 30 MB)?"


def install_python_with_winget() -> None:
    winget = shutil.which("winget")
    if not winget:
        raise SetupError("Python 3.12 is needed. Install it from https://www.python.org/downloads/ and start OpenAuteur again.")
    say("Installing Python 3.12 for your user with winget...")
    subprocess.run([winget, "install", "--id", "Python.Python.3.12", "-e", "--scope", "user", "--source", "winget",
                    "--accept-package-agreements", "--accept-source-agreements"], check=False)


def requirements_hash(requirements: Path) -> str:
    return hashlib.sha256(requirements.read_bytes()).hexdigest()


def needs_install(venv: Path, requirements: Path) -> bool:
    marker = venv / READY_MARKER
    try:
        return marker.read_text(encoding="utf-8").strip() != requirements_hash(requirements)
    except OSError:
        return True


def run_checked(command: list[str], what: str) -> None:
    if subprocess.run(command, check=False).returncode != 0:
        raise SetupError(f"{what} failed; see the messages above. Check your internet connection and start OpenAuteur again.")


def ensure_environment(root: Path) -> Path:
    """The app's venv with the requirements installed; returns its Python. ``OPENAUTEUR_VENV`` moves it out of
    the install folder (the desktop app keeps it in the user's data folder so updates don't wipe it)."""
    venv = Path(os.environ["OPENAUTEUR_VENV"]) if os.environ.get("OPENAUTEUR_VENV") else root / "backend" / ".venv"
    requirements = root / "backend" / "requirements.txt"
    python = venv_python(venv)
    if python is None:
        say("First start: setting up OpenAuteur's Python environment (a few minutes, needs internet).")
        base = find_python()
        if base is None:
            if sys.platform.startswith("linux"):
                raise SetupError(LINUX_PYTHON_HELP)
            if not ask(python_install_question()):
                raise SetupError("Python is needed. Install Python 3.12 from https://www.python.org/downloads/ and start OpenAuteur again.")
            install_python()
            base = find_python()
            if base is None:
                raise SetupError("Python was installed but can't be found yet. Close this window and start OpenAuteur again.")
        say(f"Creating the environment with {' '.join(base)}...")
        if subprocess.run([*base, "-m", "venv", str(venv)], check=False).returncode != 0:
            raise SetupError(LINUX_PYTHON_HELP if sys.platform.startswith("linux") else
                             "Creating the Python environment failed; see the messages above.")
        python = venv_python(venv)
        if python is None:
            raise SetupError(f"The Python environment in {venv} was not created.")
    if needs_install(venv, requirements):
        say("Installing OpenAuteur's Python packages...")
        run_checked([str(python), "-m", "pip", "install", "--disable-pip-version-check", "-r", str(requirements)],
                    "Installing the Python packages")
        (venv / READY_MARKER).write_text(requirements_hash(requirements), encoding="utf-8")
    return python


def main(argv: Optional[list[str]] = None) -> int:
    root = app_root()
    try:
        python = ensure_environment(root)
        return subprocess.run([str(python), str(root / "launch.py"), "--root", str(root), "--built",
                               *(argv if argv is not None else sys.argv[1:])], check=False).returncode
    except SetupError as exc:
        print(f"\n[OpenAuteur] {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    code = main()
    if code != 0 and getattr(sys, "frozen", False):
        try:
            input("\nPress Enter to close this window.")
        except EOFError:
            pass
    raise SystemExit(code)
