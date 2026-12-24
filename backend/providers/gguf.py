"""Chat models as GGUF files from Hugging Face, run by a local llama.cpp ``llama-server``.

* The user names a Hugging Face repo and a ``.gguf`` file (or picks a suggestion). Nothing is downloaded
  until they click Download. Files land in ``settings.gguf_dir`` (default ``backend/gguf_models``,
  git-ignored) as ``<owner>__<repo>/<file>.gguf``.
* ``llama-server`` speaks the OpenAI API, so the Showrunner reuses the ``openai_compat`` provider:
  starting a model points ``openai_compat_url`` at it and sets its model id.
* OpenAuteur never installs llama.cpp. If ``llama-server`` isn't found, the UI shows how to get it.
* Ollama can pull the same GGUFs directly as ``hf.co/<owner>/<repo>:<quant>`` (``ollama_tag``).

Subprocesses use argument lists only (CLAUDE.md rule 6); paths are ``pathlib.Path`` (rule 5).
"""

from __future__ import annotations

import atexit
import logging
import os
import platform
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional

from core.binaries import ResolvedBinary, resolve_binary

log = logging.getLogger(__name__)

HF_BASE = os.environ.get("OPENAUTEUR_HF_BASE", "https://huggingface.co").rstrip("/")
# Not backend/models (that is the Pydantic package); git-ignored
DEFAULT_GGUF_DIR = Path(os.environ["OPENAUTEUR_GGUF_DIR"]) if os.environ.get("OPENAUTEUR_GGUF_DIR") else Path(__file__).resolve().parent.parent / "gguf_models"
DEFAULT_PORT = 8081
REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,200}\.gguf$", re.IGNORECASE)
QUANT_RE = re.compile(r"(IQ\d_[A-Z0-9_]+?|Q\d_K_[A-Z]+|Q\d_K|Q\d_\d|BF16|F16|F32)(?=\.gguf$|[-.])", re.IGNORECASE)


@dataclass(frozen=True)
class GgufSuggestion:
    repo: str
    file: str
    label: str
    vram_gb: float
    license: str


# Instruct models from the makers' or well-known GGUF publishers' repos, Q4_K_M. Each file was
# confirmed to exist on Hugging Face on 2026-12-09 (HEAD on /resolve/main).
SUGGESTED: list[GgufSuggestion] = [
    GgufSuggestion("Qwen/Qwen2.5-3B-Instruct-GGUF", "qwen2.5-3b-instruct-q4_k_m.gguf", "Qwen 2.5 3B", 3, "Qwen Research (non-commercial)"),
    GgufSuggestion("bartowski/Llama-3.2-3B-Instruct-GGUF", "Llama-3.2-3B-Instruct-Q4_K_M.gguf", "Llama 3.2 3B", 3, "Llama 3.2 Community"),
    GgufSuggestion("bartowski/Qwen2.5-7B-Instruct-GGUF", "Qwen2.5-7B-Instruct-Q4_K_M.gguf", "Qwen 2.5 7B", 6, "Apache-2.0"),
    GgufSuggestion("Qwen/Qwen3-8B-GGUF", "Qwen3-8B-Q4_K_M.gguf", "Qwen 3 8B", 7, "Apache-2.0"),
    GgufSuggestion("bartowski/Meta-Llama-3.1-8B-Instruct-GGUF", "Meta-Llama-3.1-8B-Instruct-Q4_K_M.gguf", "Llama 3.1 8B", 7, "Llama 3.1 Community"),
    GgufSuggestion("bartowski/gemma-2-9b-it-GGUF", "gemma-2-9b-it-Q4_K_M.gguf", "Gemma 2 9B", 8, "Gemma terms"),
    GgufSuggestion("bartowski/Mistral-Nemo-Instruct-2407-GGUF", "Mistral-Nemo-Instruct-2407-Q4_K_M.gguf", "Mistral Nemo 12B", 10, "Apache-2.0"),
    GgufSuggestion("Qwen/Qwen3-14B-GGUF", "Qwen3-14B-Q4_K_M.gguf", "Qwen 3 14B", 11, "Apache-2.0"),
    GgufSuggestion("bartowski/Qwen2.5-32B-Instruct-GGUF", "Qwen2.5-32B-Instruct-Q4_K_M.gguf", "Qwen 2.5 32B", 22, "Apache-2.0"),
]


class GgufError(ValueError):
    """Bad repo/file name or a missing download (shown to the user as-is)."""


def check_names(repo: str, file: str) -> None:
    if not REPO_RE.fullmatch(repo) or ".." in repo:
        raise GgufError("The repo should look like owner/name, e.g. Qwen/Qwen2.5-7B-Instruct-GGUF.")
    if not FILE_RE.fullmatch(file) or ".." in file:
        raise GgufError("The file should be a single .gguf file name from that repo, e.g. qwen2.5-7b-instruct-q4_k_m.gguf.")


def download_url(repo: str, file: str) -> str:
    check_names(repo, file)
    return f"{HF_BASE}/{repo}/resolve/main/{file}?download=true"


def ollama_tag(repo: str, file: str) -> Optional[str]:
    """``hf.co/<repo>:<quant>`` for Ollama's direct Hugging Face pull (None if the quant can't be read)."""
    check_names(repo, file)
    match = QUANT_RE.search(file)
    return f"hf.co/{repo}:{match.group(1).upper()}" if match else None


def gguf_dir(settings: Any) -> Path:
    configured = getattr(settings, "gguf_dir", None)
    return Path(configured).expanduser() if configured else DEFAULT_GGUF_DIR


def local_path(settings: Any, repo: str, file: str) -> Path:
    check_names(repo, file)
    root = gguf_dir(settings)
    target = (root / repo.replace("/", "__") / file).resolve()
    if not target.is_relative_to(root.resolve()):  # check_names already blocks this; defence in depth
        raise GgufError("That file name points outside the models folder.")
    return target


def list_downloaded(settings: Any) -> list[dict[str, Any]]:
    root = gguf_dir(settings)
    if not root.is_dir():
        return []
    out = []
    for path in sorted(root.glob("*/*.gguf")):
        out.append(
            {
                "repo": path.parent.name.replace("__", "/", 1),
                "file": path.name,
                "size_gb": round(path.stat().st_size / 1024**3, 2),
                "path": path.as_posix(),
            }
        )
    return out


# --------------------------------------------------------------------------- llama-server
def standard_llama_server_paths() -> list[Path]:
    system = platform.system()
    if system == "Windows":
        exe = "llama-server.exe"
        local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        candidates = [local / "Microsoft" / "WinGet" / "Links" / exe, Path.home() / "scoop" / "shims" / exe]
        packages = local / "Microsoft" / "WinGet" / "Packages"
        if packages.is_dir():
            candidates += sorted(packages.glob(f"*llama*/{exe}"), reverse=True)
        return candidates
    if system == "Darwin":  # untested on Mac
        return [Path("/opt/homebrew/bin/llama-server"), Path("/usr/local/bin/llama-server")]
    return [Path("/usr/local/bin/llama-server"), Path("/usr/bin/llama-server"), Path.home() / ".local" / "bin" / "llama-server"]


def resolve_llama_server(settings: Any) -> ResolvedBinary:
    return resolve_binary("llama-server", getattr(settings, "llama_server_path", None), standard_llama_server_paths())


def install_help() -> dict[str, Any]:
    """How to get llama-server on this OS (OpenAuteur never installs it)."""
    system = platform.system()
    releases = "https://github.com/ggml-org/llama.cpp/releases"
    if system == "Windows":
        return {"os": "Windows", "command": "winget install llama.cpp", "url": releases, "untested": False,
                "note": "Release builds: CUDA for NVIDIA, Vulkan for AMD/Intel."}
    if system == "Darwin":
        return {"os": "macOS", "command": "brew install llama.cpp", "url": releases, "untested": True,
                "note": "Untested on Mac. Homebrew builds use Metal on Apple Silicon."}
    return {"os": "Linux", "command": "brew install llama.cpp", "url": releases, "untested": False,
            "note": "Or use a release build, or build it with CUDA."}


def server_command(binary: str, model: Path, port: int, alias: str, ctx: int = 8192, gpu_layers: int = 999) -> list[str]:
    return [binary, "-m", str(model), "--host", "127.0.0.1", "--port", str(port), "--alias", alias,
            "-c", str(ctx), "-ngl", str(gpu_layers), "--jinja"]


class LlamaServer:
    """At most one llama-server started by OpenAuteur; stopped when the backend exits."""

    def __init__(self) -> None:
        self.proc: Optional[subprocess.Popen[bytes]] = None
        self.model: Optional[str] = None
        self.port: Optional[int] = None
        self.log_path: Optional[Path] = None

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def status(self) -> dict[str, Any]:
        if self.proc is not None and not self.running():
            code = self.proc.returncode
            return {"running": False, "model": self.model, "port": self.port, "exit_code": code, "log": self._tail()}
        return {"running": self.running(), "model": self.model, "port": self.port, "exit_code": None, "log": ""}

    def _tail(self) -> str:
        try:
            return self.log_path.read_text(encoding="utf-8", errors="replace")[-800:] if self.log_path else ""
        except OSError:
            return ""

    def start(self, binary: str, model: Path, port: int, alias: str) -> list[str]:
        self.stop()
        command = server_command(binary, model, port, alias)
        self.log_path = model.parent / "llama-server.log"
        log_file = self.log_path.open("wb")
        flags = subprocess.CREATE_NO_WINDOW if platform.system() == "Windows" else 0  # type: ignore[attr-defined]
        self.proc = subprocess.Popen(command, stdout=log_file, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=flags)  # noqa: S603
        log_file.close()
        self.model, self.port = alias, port
        log.info("Started llama-server (pid %s) on port %s with %s", self.proc.pid, port, model.name)
        return command

    def stop(self) -> bool:
        if self.proc is None or not self.running():
            return False
        self.proc.terminate()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        log.info("Stopped llama-server")
        return True


server = LlamaServer()
atexit.register(server.stop)


def parse_tree(entries: Any) -> list[dict[str, Any]]:
    """``.gguf`` files from Hugging Face's ``/api/models/<repo>/tree/main`` listing (split parts skipped)."""
    out = []
    for entry in entries if isinstance(entries, list) else []:
        path = str(entry.get("path", "")) if isinstance(entry, dict) else ""
        if entry.get("type") != "file" or not path.lower().endswith(".gguf") or "/" in path:
            continue
        if re.search(r"-\d{5}-of-\d{5}\.gguf$", path):  # multi-part files need every part; not offered
            continue
        size = (entry.get("lfs") or {}).get("size") or entry.get("size") or 0
        out.append({"file": path, "size_gb": round(size / 1024**3, 2) if size else None, "quant": (QUANT_RE.search(path) or [None, None])[1]})
    return sorted(out, key=lambda f: f["file"].lower())


def suggestions() -> list[dict[str, Any]]:
    return [{**asdict(s), "ollama_tag": ollama_tag(s.repo, s.file)} for s in SUGGESTED]
