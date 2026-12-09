"""Build the Windows installer ``dist/OpenAuteur-Setup-<version>.exe``.

    backend/.venv/Scripts/python installer/build.py [--version 0.1.0] [--skip-frontend]

Steps: ``npm run build`` (the editor) -> PyInstaller freezes ``installer/bootstrap.py`` into ``OpenAuteur.exe``
-> the app files are staged in ``build/installer/stage`` -> Inno Setup's ``ISCC`` compiles ``OpenAuteur.iss``.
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


def freeze_bootstrap() -> Path:
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--console",
         "--name", "OpenAuteur", "--distpath", str(BUILD / "exe"), "--workpath", str(BUILD / "pyinstaller"),
         "--specpath", str(BUILD), str(ROOT / "installer" / "bootstrap.py")])
    return BUILD / "exe" / "OpenAuteur.exe"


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
    shutil.copy2(exe, STAGE / "OpenAuteur.exe")
    return STAGE


def compile_installer(version: str) -> Path:
    iscc = find_iscc()
    if iscc is None:
        raise SystemExit("Inno Setup 6 (ISCC.exe) was not found: install it from https://jrsoftware.org/isdl.php.")
    DIST.mkdir(exist_ok=True)
    run([str(iscc), f"/DAppVersion={version}", f"/DStageDir={STAGE}", f"/O{DIST}",
         str(ROOT / "installer" / "OpenAuteur.iss")])
    return DIST / f"OpenAuteur-Setup-{version}.exe"


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Build the OpenAuteur Windows installer.")
    parser.add_argument("--version", default="0.1.0")
    parser.add_argument("--skip-frontend", action="store_true", help="reuse the existing frontend/dist")
    args = parser.parse_args(argv)
    if not args.skip_frontend:
        build_frontend()
    stage(freeze_bootstrap())
    out = compile_installer(args.version)
    print(f"[build] installer: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
