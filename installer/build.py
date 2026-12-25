"""Build the Windows installer.

    backend/.venv/Scripts/python installer/build.py [--target desktop|inno] [--version 0.3.4] [--skip-frontend]
                                                    [--sign auto|require|off]

Steps: ``npm run build`` (the editor) -> PyInstaller freezes ``installer/bootstrap.py`` (first-start Python
setup + launcher) -> the app files are staged in ``build/installer/stage`` -> then either

* ``desktop`` (default): the Electron app in ``desktop/`` with the stage as its ``resources/app`` and the
  frozen engine unpacked in ``engine/OpenAuteur-engine.exe``; electron-builder makes the app folder and
  Inno Setup packs it (``installer/OpenAuteur-desktop.iss``);
* ``inno``: the browser-based preview, frozen as ``OpenAuteur.exe`` and packed by Inno Setup's ``ISCC``
  into ``dist/OpenAuteur-Setup-<v>.exe``.

Both targets freeze the engine ``--onedir`` (no self-extraction into %TEMP%, which antivirus blocks) and
``--noupx`` (UPX-packed binaries are flagged far more often), with a Windows version resource so the exe isn't
an anonymous binary. The staged app is checked before packing: no secrets, envs, tests or source maps.

Code signing (``installer/signing.py``, configured by environment variables): the engine exe right after
PyInstaller, the Electron ``OpenAuteur.exe`` before Inno Setup, and the setup plus the uninstaller it generates
through Inno Setup's sign tool. ``--sign auto`` (default) signs when it is configured and says so when it isn't;
``require`` stops the build if it can't sign.

The finished installer is copied to the top of the main project folder as ``OpenAuteur-Setup-<v>.exe``.
Needs Node (build only), ``pip install pyinstaller`` in the running Python, and Inno Setup 6.
Argument lists only, no shell (CLAUDE.md rule 6).
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import signing  # noqa: E402  (installer/signing.py)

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
# Must never reach the installer, whatever the ignore list missed (PyInstaller's ``_internal`` is exempt).
FORBIDDEN_NAMES = {".env", "settings.json", "render_timings.json", ".git"}
FORBIDDEN_SUFFIXES = {".map", ".pem", ".key", ".pfx", ".p12", ".log"}
FORBIDDEN_DIRS = {".venv", "venv", "node_modules", "projects", "gguf_models", "tests", "__pycache__", ".git"}


def app_version() -> str:
    """The version in ``backend/version.py`` (single source of truth; read as text so no import is needed)."""
    match = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', (ROOT / "backend" / "version.py").read_text(encoding="utf-8"))
    if not match:
        raise SystemExit("backend/version.py has no APP_VERSION.")
    return match.group(1)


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


SIGN_TOOL_NAME = "oasign"


def run(command: list[str], cwd: Path = ROOT) -> None:
    shown = [f"/S{SIGN_TOOL_NAME}=<sign command>" if a.startswith(f"/S{SIGN_TOOL_NAME}=") else a for a in command]
    print("[build]", " ".join(shown), flush=True)
    subprocess.run(command, cwd=str(cwd), check=True)


def build_frontend() -> None:
    npm = shutil.which("npm")
    if not npm:
        raise SystemExit("npm is needed to build the editor (https://nodejs.org).")
    run([npm, "run", "build"], ROOT / "frontend")


def version_tuple(version: str) -> tuple[int, int, int, int]:
    parts = [int(p) for p in version.split(".") if p.isdigit()][:4]
    return tuple(parts + [0] * (4 - len(parts)))  # type: ignore[return-value]


def version_resource(version: str, description: str = "OpenAuteur engine") -> str:
    """PyInstaller ``--version-file`` contents: the exe's Details tab (publisher, product, version)."""
    v = version_tuple(version)
    strings = {
        "CompanyName": "OpenAuteur contributors",
        "FileDescription": description,
        "FileVersion": version,
        "InternalName": "OpenAuteur",
        "LegalCopyright": "OpenAuteur contributors",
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


def freeze_command(name: str, version_file: Path, platform: str = sys.platform) -> list[str]:
    # --version-file (the exe's Details tab) exists only on Windows.
    version = ["--version-file", str(version_file)] if platform == "win32" else []
    return [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--noupx", "--console",
            "--name", name, *version, "--distpath", str(BUILD / "exe"),
            "--workpath", str(BUILD / "pyinstaller"), "--specpath", str(BUILD), str(ROOT / "installer" / "bootstrap.py")]


def freeze_bootstrap(name: str = "OpenAuteur", version: str = "0.0.0", signer: Optional[signing.Signer] = None) -> Path:
    """Freeze ``bootstrap.py`` unpacked (``--onedir``: a folder with the exe and ``_internal/``). A one-file exe
    unpacks its DLLs into %TEMP% on every start, which antivirus software can block ("Failed to extract
    VCRUNTIME140.dll: Permission denied" under Trend Micro)."""
    out = BUILD / "exe"
    if out.exists():
        shutil.rmtree(out)
    BUILD.mkdir(parents=True, exist_ok=True)
    version_file = BUILD / "version_info.txt"
    version_file.write_text(version_resource(version), encoding="utf-8")
    run(freeze_command(name, version_file))
    if signer:
        signing.sign_file(signer, out / name / f"{name}.exe")
    return out / name


def iscc_sign_args(signer: Optional[signing.Signer]) -> list[str]:
    """ISCC arguments that make Inno Setup sign the setup and its uninstaller (``#ifdef Sign`` in the .iss)."""
    return [f"/S{SIGN_TOOL_NAME}={signer.inno_command()}", "/DSign=1"] if signer else []


def check_installer_signature(installer: Path, signer: Optional[signing.Signer]) -> None:
    if signer:
        status = signing.signature_status(installer)
        if status in {"NotSigned", "HashMismatch"}:
            raise SystemExit(f"{installer.name} came out {status} although signing was configured.")


def audit_stage(stage_dir: Path) -> list[str]:
    """Files in the staged app that must not ship (secrets, local envs, user data, source maps)."""
    bad = []
    for path in stage_dir.rglob("*"):
        rel = path.relative_to(stage_dir)
        if "_internal" in rel.parts:
            continue  # the frozen engine's own Python runtime
        if path.is_file() and (path.name in FORBIDDEN_NAMES or path.name.startswith(".env")
                               or path.suffix.lower() in FORBIDDEN_SUFFIXES):
            bad.append(rel.as_posix())
        elif path.is_dir() and path.name in FORBIDDEN_DIRS:
            bad.append(rel.as_posix() + "/")
    return sorted(bad)


def stage(frozen: Path, engine_subdir: bool) -> Path:
    """Stage the app. The desktop app keeps the engine in ``engine/``; the browser preview puts
    ``OpenAuteur.exe`` + ``_internal/`` next to ``launch.py``."""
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
    if engine_subdir:
        shutil.copytree(frozen, STAGE / "engine")  # unpacked engine: engine/<name>.exe + engine/_internal/
    else:
        shutil.copytree(frozen, STAGE, dirs_exist_ok=True)  # OpenAuteur.exe + _internal/ at the top
    bad = audit_stage(STAGE)
    if bad:
        raise SystemExit("Refusing to package files that must not ship: " + ", ".join(bad))
    return STAGE


def compile_installer(version: str, signer: Optional[signing.Signer] = None) -> Path:
    iscc = find_iscc()
    if iscc is None:
        raise SystemExit("Inno Setup 6 (ISCC.exe) was not found: install it from https://jrsoftware.org/isdl.php.")
    DIST.mkdir(exist_ok=True)
    run([str(iscc), f"/DAppVersion={version}", f"/DStageDir={STAGE}", f"/O{DIST}", *iscc_sign_args(signer),
         str(ROOT / "installer" / "OpenAuteur.iss")])
    out = DIST / f"OpenAuteur-Setup-{version}.exe"
    check_installer_signature(out, signer)
    return out


def build_desktop(version: str, signer: Optional[signing.Signer] = None, edition: str = "") -> Path:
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
    if signer:
        signing.sign_file(signer, app_dir / "OpenAuteur.exe")
    iscc = find_iscc()
    if iscc is None:
        raise SystemExit("Inno Setup 6 (ISCC.exe) was not found: install it from https://jrsoftware.org/isdl.php.")
    edition_args: list[str] = []
    if edition:
        (app_dir / "edition.txt").write_text(edition + "\n", encoding="utf-8")  # the app reads this at start
        edition_args = [f"/DEdition={edition}"]
    run([str(iscc), f"/DAppVersion={version}", f"/DAppDir={app_dir}", f"/O{DIST}", *edition_args, *iscc_sign_args(signer),
         str(ROOT / "installer" / "OpenAuteur-desktop.iss")])
    out = DIST / (f"OpenAuteur-{edition.upper()}-Setup-{version}.exe" if edition else f"OpenAuteur-Setup-{version}.exe")
    check_installer_signature(out, signer)
    return out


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


def resolve_signer(mode: str, env=os.environ) -> Optional[signing.Signer]:
    """Checked before anything is built, so a signing mistake doesn't cost a full build."""
    if mode == "off":
        print("[build] code signing: off", flush=True)
        return None
    try:
        signer = signing.signer_from_env(env)
    except signing.SigningError as exc:
        raise SystemExit(f"Code signing is misconfigured: {exc}") from None
    if signer is None:
        if mode == "require":
            raise SystemExit("--sign require: no signing configured (see installer/signing.py).")
        print("[build] code signing: not configured, the installer will be UNSIGNED "
              "(fine for testing; sign anything you publish).", flush=True)
    else:
        print(f"[build] code signing: {signer.mode}", flush=True)
    return signer


def build_mac(version: str) -> Path:
    """macOS (Apple Silicon): electron-builder makes OpenAuteur.app and packs it into a DMG. Ad-hoc signed only
    (no Apple Developer ID), so the first start needs System Settings -> Privacy & Security -> Open Anyway."""
    npm = shutil.which("npm")
    if not npm:
        raise SystemExit("npm is needed to build the desktop app (https://nodejs.org).")
    desktop = ROOT / "desktop"
    if not (desktop / "node_modules" / "electron-builder").is_dir():
        run([npm, "ci" if (desktop / "package-lock.json").is_file() else "install", "--no-audit", "--no-fund"], desktop)
    run([npm, "run", "pack:mac", "--", f"-c.extraMetadata.version={version}"], desktop)
    out = DIST / "desktop" / f"OpenAuteur-{version}-arm64.dmg"
    if not out.is_file():
        raise SystemExit(f"{out.name} was not produced.")
    return out


def build_linux(version: str) -> Path:
    """Linux (x86_64): electron-builder AppImage. Experimental, built only by hand (linux-build.yml)."""
    npm = shutil.which("npm")
    if not npm:
        raise SystemExit("npm is needed to build the desktop app (https://nodejs.org).")
    desktop = ROOT / "desktop"
    if not (desktop / "node_modules" / "electron-builder").is_dir():
        run([npm, "ci" if (desktop / "package-lock.json").is_file() else "install", "--no-audit", "--no-fund"], desktop)
    run([npm, "run", "pack:linux", "--", f"-c.extraMetadata.version={version}"], desktop)
    out = DIST / "desktop" / f"OpenAuteur-{version}-x86_64.AppImage"
    if not out.is_file():
        raise SystemExit(f"{out.name} was not produced.")
    return out


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Build the OpenAuteur Windows installer.")
    parser.add_argument("--target", choices=["desktop", "inno", "mac", "linux"], default="desktop")
    parser.add_argument("--version", default=app_version(), help="default: APP_VERSION in backend/version.py")
    parser.add_argument("--edition", choices=["amd"], default="",
                        help="build a variant installer: amd = AMD beta (DirectML, image-only starter pack), desktop target only")
    parser.add_argument("--skip-frontend", action="store_true", help="reuse the existing frontend/dist")
    parser.add_argument("--sign", choices=["auto", "require", "off"], default="auto",
                        help="code signing (see installer/signing.py): auto signs when configured")
    args = parser.parse_args(argv)
    signer = resolve_signer(args.sign)
    if not args.skip_frontend:
        build_frontend()
    if args.target == "linux":
        stage(freeze_bootstrap("OpenAuteur-engine", args.version, None), engine_subdir=True)
        print(f"[build] linux app: {build_linux(args.version)}")
        return 0
    if args.target == "mac":
        stage(freeze_bootstrap("OpenAuteur-engine", args.version, None), engine_subdir=True)
        out = build_mac(args.version)
        print(f"[build] mac app: {out}")
        return 0
    if args.target == "desktop":
        stage(freeze_bootstrap("OpenAuteur-engine", args.version, signer), engine_subdir=True)
        out = build_desktop(args.version, signer, args.edition)
    else:
        stage(freeze_bootstrap("OpenAuteur", args.version, signer), engine_subdir=False)
        out = compile_installer(args.version, signer)
    print(f"[build] installer: {publish_to_project_folder(out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
