"""Start OpenAuteur with one command: backend, frontend, then the browser.

    python launch.py [--comfyui DIR] [--no-browser] [--built]

With Node and ``frontend/node_modules`` the editor runs on the Vite dev server (port 5173); otherwise
(or with ``--built``) the backend serves ``frontend/dist`` itself on port 8000, which is how the
installed app runs. The ComfyUI folder defaults to ``comfyui_dir`` in ``backend/settings.json``.
Ollama is started when it is installed but not running, and ComfyUI when its folder is given
(``--comfyui`` or ``OPENAUTEUR_COMFYUI_DIR``), with the memory flags of the hardware tier in
``shared/model_catalog.json`` (e.g. ``--lowvram`` on a 6 GB GPU; override with ``OPENAUTEUR_COMFYUI_FLAGS``). Anything already running is reused and left alone;
Ctrl+C (or closing the window) stops only what this script started. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import Optional

HOST = "127.0.0.1"


class LaunchError(RuntimeError):
    pass


def venv_python(venv: Path) -> Optional[Path]:
    for candidate in (venv / "Scripts" / "python.exe", venv / "bin" / "python"):
        if candidate.is_file():
            return candidate
    return None


def backend_python(root: Path) -> Path:
    """``OPENAUTEUR_VENV`` if set (desktop app), else the backend venv of ``root`` or of a parent folder
    (git worktrees live inside the main checkout)."""
    if os.environ.get("OPENAUTEUR_VENV"):
        found = venv_python(Path(os.environ["OPENAUTEUR_VENV"]))
        if found:
            return found
        raise LaunchError(f"No Python environment in {os.environ['OPENAUTEUR_VENV']} (OPENAUTEUR_VENV).")
    for folder in (root, *root.parents):
        found = venv_python(folder / "backend" / ".venv")
        if found:
            return found
    raise LaunchError(f"No backend/.venv found for {root}. See docs/SETUP_CHECKLIST.md.")


def backend_command(root: Path, python: Path, port: int) -> list[str]:
    return [str(python), "-m", "uvicorn", "main:app", "--host", HOST, "--port", str(port),
            "--app-dir", str(root / "backend")]


def has_built_editor(root: Path) -> bool:
    """``frontend/dist`` from ``npm run build``: the backend serves it, so no Node is needed (installed app)."""
    return (root / "frontend" / "dist" / "index.html").is_file()


def has_dev_frontend(root: Path) -> bool:
    return (root / "frontend" / "node_modules" / "vite" / "bin" / "vite.js").is_file()


def settings_comfyui_dir(root: Path) -> Optional[str]:
    """``comfyui_dir`` from the settings file (``OPENAUTEUR_SETTINGS`` or ``backend/settings.json``), if any."""
    path = Path(os.environ["OPENAUTEUR_SETTINGS"]) if os.environ.get("OPENAUTEUR_SETTINGS") else root / "backend" / "settings.json"
    try:
        value = json.loads(path.read_text(encoding="utf-8")).get("comfyui_dir")
    except (OSError, ValueError, AttributeError):
        return None
    return value if isinstance(value, str) and value.strip() else None


def frontend_command(root: Path, node: str, port: int) -> list[str]:
    vite = root / "frontend" / "node_modules" / "vite" / "bin" / "vite.js"
    if not vite.is_file():
        raise LaunchError(f"Frontend packages are missing. Run `npm ci` in {root / 'frontend'}.")
    return [node, str(vite), "--host", HOST, "--port", str(port), "--strictPort"]


def gpu0_vram_gb() -> Optional[float]:
    """Memory of the first NVIDIA GPU (the one ComfyUI runs on) from nvidia-smi, in GB."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--query-gpu=memory.total", "--format=csv,noheader,nounits", "--id=0"],
                             capture_output=True, text=True, timeout=15, check=False).stdout.strip()
        return round(float(out.splitlines()[0]) / 1024, 1)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def comfyui_tier_flags(root: Path, vram_gb: Optional[float] = None) -> list[str]:
    """ComfyUI flags for this machine: ``OPENAUTEUR_COMFYUI_FLAGS`` if set, else the tier's flags from
    ``shared/model_catalog.json`` for the VRAM group matching the GPU's memory."""
    override = os.environ.get("OPENAUTEUR_COMFYUI_FLAGS")
    if override is not None:
        return shlex.split(override, posix=True)
    try:
        tiers = json.loads((root / "shared" / "model_catalog.json").read_text(encoding="utf-8"))["tiers"]
    except (OSError, ValueError, KeyError):
        return []
    vram = vram_gb if vram_gb is not None else gpu0_vram_gb()
    if not vram:
        return []  # no NVIDIA GPU found: leave ComfyUI's own memory management alone
    tier = next((t for t in tiers if vram >= t["min_vram_gb"] and (t.get("max_vram_gb") is None or vram < t["max_vram_gb"])), tiers[-1])
    return list(tier.get("comfyui_flags", []))


def comfyui_command(folder: Path, extra_flags: Optional[list[str]] = None) -> list[str]:
    python = venv_python(folder / "venv") or venv_python(folder / ".venv")
    if python is None or not (folder / "main.py").is_file():
        raise LaunchError(f"{folder} is not a ComfyUI folder with its own venv.")
    command = [str(python), "main.py", "--listen", HOST, "--port", "8188", "--disable-auto-launch", "--cuda-device", "0"]
    if has_sageattention(python):
        command.append("--use-sage-attention")  # faster attention; see docs/SETUP_CHECKLIST.md
    command.extend(extra_flags or [])
    return command


def has_sageattention(python: Path) -> bool:
    """Whether the venv that owns ``python`` has the ``sageattention`` package (checked on disk, no import)."""
    venv = python.parent.parent
    candidates = [venv / "Lib" / "site-packages", *(venv / "lib").glob("python3*/site-packages")]
    return any((site / "sageattention").is_dir() for site in candidates)


def responds(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2):
            return True
    except (urllib.error.URLError, OSError, ValueError):
        return False


def port_in_use(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex((HOST, port)) == 0


def wait_for(url: str, proc: subprocess.Popen[bytes], name: str, timeout: float = 120.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if responds(url):
            return
        if proc.poll() is not None:
            raise LaunchError(f"{name} stopped while starting (exit code {proc.returncode}); see its messages above.")
        time.sleep(0.5)
    raise LaunchError(f"{name} did not answer at {url} within {timeout:.0f} s.")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Start OpenAuteur.")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent, help="repository folder to run")
    parser.add_argument("--comfyui", type=Path, default=os.environ.get("OPENAUTEUR_COMFYUI_DIR"))
    parser.add_argument("--backend-port", type=int, default=8000)
    parser.add_argument("--frontend-port", type=int, default=5173)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--built", action="store_true",
                        help="serve the built editor (frontend/dist) from the backend instead of the Vite dev server")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if not args.comfyui:
        found = settings_comfyui_dir(root)
        args.comfyui = Path(found) if found else None
    backend_url = f"http://{HOST}:{args.backend_port}"
    node = shutil.which("node")
    # Developers get Vite (hot reload); the installed app, or a machine without Node, gets the built editor.
    use_dev = not args.built and node is not None and has_dev_frontend(root)
    app_url = f"http://{HOST}:{args.frontend_port}" if use_dev else backend_url
    started: list[tuple[str, subprocess.Popen[bytes]]] = []

    def start(name: str, command: list[str], cwd: Path, env: Optional[dict[str, str]] = None) -> subprocess.Popen[bytes]:
        print(f"[OpenAuteur] starting {name}...", flush=True)
        proc = subprocess.Popen(command, cwd=str(cwd), env=env)
        started.append((name, proc))
        return proc

    try:
        if not use_dev and not has_built_editor(root):
            if node is None:
                raise LaunchError("Node.js is not installed (https://nodejs.org), and there is no built editor in frontend/dist.")
            frontend_command(root, node, args.frontend_port)  # raises with the `npm ci` hint
            raise LaunchError(f"No built editor in {root / 'frontend' / 'dist'}. Run `npm run build` in {root / 'frontend'}.")

        # Optional helpers: a problem here must not stop the editor from opening.
        if not responds(f"http://{HOST}:11434/api/tags"):
            ollama = shutil.which("ollama")
            if ollama:
                start("Ollama", [ollama, "serve"], root)
            else:
                print("[OpenAuteur] Ollama not found: plans will use the built-in template.")
        if not responds(f"http://{HOST}:8188/system_stats"):
            if args.comfyui:
                try:
                    flags = comfyui_tier_flags(root)
                    if flags:
                        print(f"[OpenAuteur] ComfyUI memory flags for this GPU: {' '.join(flags)}")
                    start("ComfyUI", comfyui_command(Path(args.comfyui), flags), Path(args.comfyui))
                except (LaunchError, OSError) as exc:
                    # Optional helper: report why (with the folder) on stderr and keep launching the editor.
                    print(f"[OpenAuteur] ComfyUI not started from {args.comfyui} ({type(exc).__name__}): {exc}",
                          file=sys.stderr)
            else:
                print("[OpenAuteur] ComfyUI is not running: real video generation needs it (mock mode does not).")

        # Never reuse a backend or frontend that is already there: it may be running older code.
        for port in (args.backend_port, *([args.frontend_port] if use_dev else [])):
            if port_in_use(port):
                raise LaunchError(f"Port {port} is already in use. Is OpenAuteur already open? Close it and try again.")
        backend_env = {**os.environ, **({"OPENAUTEUR_COMFYUI_DIR": str(args.comfyui)} if args.comfyui else {})}
        backend = start("backend", backend_command(root, backend_python(root), args.backend_port), root / "backend",
                        backend_env)
        frontend = None
        if use_dev:
            assert node is not None
            frontend = start("frontend", frontend_command(root, node, args.frontend_port), root / "frontend",
                             {**os.environ, "OPENAUTEUR_BACKEND": backend_url})
        wait_for(f"{backend_url}/api/settings", backend, "The backend")
        if frontend is not None:
            wait_for(app_url, frontend, "The frontend")
        print(f"\n[OpenAuteur] ready at {app_url} - keep this window open; close it to quit.\n", flush=True)
        if not args.no_browser:
            webbrowser.open(app_url)
        while backend.poll() is None and (frontend is None or frontend.poll() is None):
            time.sleep(1)
        raise LaunchError("The backend or frontend stopped; see its messages above.")
    except LaunchError as exc:
        print(f"\n[OpenAuteur] {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        for _, proc in reversed(started):
            if proc.poll() is None:
                proc.terminate()


if __name__ == "__main__":
    raise SystemExit(main())
