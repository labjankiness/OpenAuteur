"""Build the Windows installer.

    backend/.venv/Scripts/python installer/build.py [--target desktop|inno] [--version 0.2.0] [--skip-frontend]

Steps: ``npm run build`` (the editor) -> PyInstaller freezes ``installer/bootstrap.py`` (first-start Python
setup + launcher) -> the app files are staged in ``build/installer/stage`` -> then either

* ``desktop`` (default): the Electron app in ``desktop/`` with the stage as its ``resources/app`` and the
  frozen engine unpacked in ``engine/OpenAuteur-engine.exe``; electron-builder makes the app folder and
  Inno Setup packs it (``installer/OpenAuteur-desktop.iss``);
* ``inno``: the browser-based preview, frozen as ``OpenAuteur.exe`` and packed by Inno Setup's ``ISCC``
  into ``dist/OpenAuteur-Setup-<v>.exe``.

The finished installer is copied to the top of the main project folder as ``OpenAuteur-Setup-<v>.exe``.
Needs Node (build only), ``pip install pyinstaller`` in the running Python, and Inno Setup 6.
Argument lists only, no shell (CLAUDE.md rule 6).
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build" / "installer"
STAGE = BUILD / "stage"
DIST = ROOT / "dist"

# Never shipped: local environments, user data, secrets, caches, tests.
BACKEND_IGNORE = shutil.ignore_patterns(
    ".venv", "venv", "__pycache__", "*.pyc", ".pytest_cache", "tests", "projects", "outputs", "temp",
    "settings.json", "settings.json.tmp", "render_timings.json", "gguf_models", "*.log",
)


def find_iscc() -> Optional[Path]:
    found = shutil.which("ISCC") or shutil.which("iscc")
    if found:
        return Path(found)
    roots = [Path(os.environ.get("LOCALAPPDATA", "")) / "Programs",
             Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
             Path(os.environ.get("ProgramFiles", r"C:\Program Files"))]
    for base in roots:
        for candidate in sorted(base.glob("Inno Setup */ISCC.exe"), reverse=True):
            return candidate
    return None


def run(command: list[str], cwd: Path = ROOT) -> None:
    print("[build]", " ".join(command), flush=True)
    subprocess.run(command, cwd=str(cwd), check=True)


def build_frontend() -> None:
    npm = shutil.which("npm")
    if not npm:
        raise SystemExit("npm is needed to build the editor (https://nodejs.org).")
    run([npm, "run", "build"], ROOT / "frontend")


def freeze_bootstrap(name: str = "OpenAuteur", onedir: bool = False) -> Path:
    """Freeze ``bootstrap.py``. ``onedir`` ships it unpacked (a folder with the exe and its DLLs): a one-file
    exe unpacks its DLLs into %TEMP% on every start, which antivirus software can block ("Failed to extract
    VCRUNTIME140.dll: Permission denied" under Trend Micro)."""
    out = BUILD / "exe"
    if out.exists():
        shutil.rmtree(out)
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir" if onedir else "--onefile",
         "--console", "--name", name, "--distpath", str(out), "--workpath", str(BUILD / "pyinstaller"),
         "--specpath", str(BUILD), str(ROOT / "installer" / "bootstrap.py")])
    return out / name if onedir else out / f"{name}.exe"


def stage(exe: Path) -> Path:
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    shutil.copytree(ROOT / "backend", STAGE / "backend", ignore=BACKEND_IGNORE)
    shutil.copytree(ROOT / "shared", STAGE / "shared")
    dist = ROOT / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        raise SystemExit("frontend/dist is missing: run without --skip-frontend.")
    shutil.copytree(dist, STAGE / "frontend" / "dist")
    for name in ("launch.py", "README.md"):
        shutil.copy2(ROOT / name, STAGE / name)
    if exe.is_dir():
        shutil.copytree(exe, STAGE / "engine")  # unpacked engine: engine/<name>.exe + engine/_internal/
    else:
        shutil.copy2(exe, STAGE / exe.name)
    return STAGE


def compile_installer(version: str) -> Path:
    iscc = find_iscc()
    if iscc is None:
        raise SystemExit("Inno Setup 6 (ISCC.exe) was not found: install it from https://jrsoftware.org/isdl.php.")
    DIST.mkdir(exist_ok=True)
    run([str(iscc), f"/DAppVersion={version}", f"/DStageDir={STAGE}", f"/O{DIST}",
         str(ROOT / "installer" / "OpenAuteur.iss")])
    return DIST / f"OpenAuteur-Setup-{version}.exe"


def build_desktop(version: str) -> Path:
    """electron-builder makes the app folder (``--dir``: no NSIS, whose uninstaller step runs a freshly built
    exe that antivirus blocks); Inno Setup packs it into the installer."""
    npm = shutil.which("npm")
    if not npm:
        raise SystemExit("npm is needed to build the desktop app (https://nodejs.org).")
    desktop = ROOT / "desktop"
    if not (desktop / "node_modules" / "electron-builder").is_dir():
        run([npm, "ci" if (desktop / "package-lock.json").is_file() else "install", "--no-audit", "--no-fund"], desktop)
    run([npm, "run", "pack", "--", f"-c.extraMetadata.version={version}"], desktop)
    app_dir = DIST / "desktop" / "win-unpacked"
    iscc = find_iscc()
    if iscc is None:
        raise SystemExit("Inno Setup 6 (ISCC.exe) was not found: install it from https://jrsoftware.org/isdl.php.")
    run([str(iscc), f"/DAppVersion={version}", f"/DAppDir={app_dir}", f"/O{DIST}",
         str(ROOT / "installer" / "OpenAuteur-desktop.iss")])
    return DIST / f"OpenAuteur-Setup-{version}.exe"


def main_checkout() -> Path:
    """The main project folder, also when building from a git worktree inside ``.claude/worktrees``."""
    try:
        common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=str(ROOT),
                                capture_output=True, text=True, check=True).stdout.strip()
        return Path(common).parent
    except (OSError, subprocess.CalledProcessError):
        return ROOT


def publish_to_project_folder(installer: Path) -> Path:
    """Copy the installer to the top of the main project folder (git-ignored), replacing older ones there."""
    top = main_checkout()
    for old in top.glob("OpenAuteur-Setup-*.exe"):
        old.unlink()
    target = top / installer.name
    shutil.copy2(installer, target)
    return target


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Build the OpenAuteur Windows installer.")
    parser.add_argument("--target", choices=["desktop", "inno"], default="desktop")
    parser.add_argument("--version", default="0.2.0")
    parser.add_argument("--skip-frontend", action="store_true", help="reuse the existing frontend/dist")
    args = parser.parse_args(argv)
    if not args.skip_frontend:
        build_frontend()
    if args.target == "desktop":
        stage(freeze_bootstrap("OpenAuteur-engine", onedir=True))
        out = build_desktop(args.version)
    else:
        stage(freeze_bootstrap("OpenAuteur"))
        out = compile_installer(args.version)
    print(f"[build] installer: {publish_to_project_folder(out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
