"""Build the Windows installer ``dist/OpenAuteur-Setup-<version>.exe``.

    backend/.venv/Scripts/python installer/build.py [--version 0.1.0] [--skip-frontend]

Steps: ``npm run build`` (the editor) -> PyInstaller freezes ``installer/bootstrap.py`` into ``OpenAuteur.exe``
-> the app files are staged in ``build/installer/stage`` (and checked: no secrets, envs or source maps)
-> Inno Setup's ``ISCC`` compiles ``OpenAuteur.iss``.

Antivirus-friendly freezing: ``--onedir`` (no self-extraction into %TEMP% at every start, a common heuristic
trigger for packed PyInstaller apps), ``--noupx`` (UPX-packed binaries are flagged far more often), and a
Windows version resource (company, product, version) so the exe isn't an anonymous binary.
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
    ".venv", "venv", "__pycache__", "*.pyc", ".pytest_cache", ".mypy_cache", ".ruff_cache", "tests", "projects",
    "outputs", "temp", "settings.json", "settings.json.tmp", "render_timings.json", "gguf_models", "*.log",
    ".env", ".env.*", "*.pem", "*.key", "*.pfx", "*.p12", "*.map",
)
# Must never reach the installer, whatever the ignore list missed.
FORBIDDEN_NAMES = {".env", "settings.json", "render_timings.json", ".git"}
FORBIDDEN_SUFFIXES = {".map", ".pem", ".key", ".pfx", ".p12", ".log"}
FORBIDDEN_DIRS = {".venv", "venv", "node_modules", "projects", "gguf_models", "tests", "__pycache__", ".git"}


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


def version_tuple(version: str) -> tuple[int, int, int, int]:
    parts = [int(p) for p in version.split(".") if p.isdigit()][:4]
    return tuple(parts + [0] * (4 - len(parts)))  # type: ignore[return-value]


def version_resource(version: str) -> str:
    """PyInstaller ``--version-file`` contents: the exe's Details tab (publisher, product, version)."""
    v = version_tuple(version)
    strings = {
        "CompanyName": "OpenAuteur contributors",
        "FileDescription": "OpenAuteur launcher",
        "FileVersion": version,
        "InternalName": "OpenAuteur",
        "LegalCopyright": "OpenAuteur contributors",
        "OriginalFilename": "OpenAuteur.exe",
        "ProductName": "OpenAuteur",
        "ProductVersion": version,
    }
    entries = ",\n".join(f"        StringStruct({k!r}, {val!r})" for k, val in strings.items())
    return (
        "VSVersionInfo(\n"
        f"  ffi=FixedFileInfo(filevers={v}, prodvers={v}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0,"
        " date=(0, 0)),\n"
        "  kids=[\n"
        "    StringFileInfo([StringTable('040904B0', [\n"
        f"{entries}\n"
        "    ])]),\n"
        "    VarFileInfo([VarStruct('Translation', [1033, 1200])])\n"
        "  ]\n"
        ")\n"
    )


def freeze_command(version_file: Path) -> list[str]:
    return [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--noupx", "--console",
            "--name", "OpenAuteur", "--version-file", str(version_file),
            "--distpath", str(BUILD / "exe"), "--workpath", str(BUILD / "pyinstaller"),
            "--specpath", str(BUILD), str(ROOT / "installer" / "bootstrap.py")]


def freeze_bootstrap(version: str) -> Path:
    """Freeze the launcher into ``build/installer/exe/OpenAuteur/`` (``OpenAuteur.exe`` + ``_internal/``)."""
    BUILD.mkdir(parents=True, exist_ok=True)
    version_file = BUILD / "version_info.txt"
    version_file.write_text(version_resource(version), encoding="utf-8")
    run(freeze_command(version_file))
    return BUILD / "exe" / "OpenAuteur"


def audit_stage(stage_dir: Path) -> list[str]:
    """Files in the staged app that must not ship (secrets, local envs, user data, source maps)."""
    bad = []
    for path in stage_dir.rglob("*"):
        rel = path.relative_to(stage_dir)
        if path.is_file() and (path.name in FORBIDDEN_NAMES or path.name.startswith(".env")
                               or path.suffix.lower() in FORBIDDEN_SUFFIXES):
            bad.append(rel.as_posix())
        elif path.is_dir() and path.name in FORBIDDEN_DIRS and rel.parts[0] != "_internal":
            bad.append(rel.as_posix() + "/")
    return sorted(bad)


def stage(frozen: Path) -> Path:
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
    shutil.copy2(frozen / "OpenAuteur.exe", STAGE / "OpenAuteur.exe")
    shutil.copytree(frozen / "_internal", STAGE / "_internal")  # the frozen launcher's runtime (--onedir)
    bad = audit_stage(STAGE)
    if bad:
        raise SystemExit("Refusing to package files that must not ship: " + ", ".join(bad))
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
    stage(freeze_bootstrap(args.version))
    out = compile_installer(args.version)
    print(f"[build] installer: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
