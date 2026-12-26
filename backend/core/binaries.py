"""Cross-platform resolution of ``ffmpeg`` / ``ffprobe`` / ``blender`` and H.264 encoder selection.

Order (CLAUDE.md rule 7): explicit settings path -> ``shutil.which`` -> standard per-OS install paths.
"""

from __future__ import annotations

import functools
import logging
import os
import platform
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Optional

log = logging.getLogger(__name__)

BinarySource = Literal["settings", "path", "standard_location", "not_found"]
H264_ENCODERS = ("h264_nvenc", "h264_amf", "h264_qsv", "h264_vaapi", "h264_videotoolbox", "libx264")


@dataclass(frozen=True)
class ResolvedBinary:
    path: Optional[str] = None
    source: BinarySource = "not_found"

    def model_dump(self) -> dict[str, Optional[str]]:
        return {"path": self.path, "source": self.source}


def _program_files() -> list[Path]:
    roots = [os.environ.get("ProgramFiles"), os.environ.get("ProgramW6432"), "C:/Program Files"]
    seen: list[Path] = []
    for root in roots:
        if root and Path(root) not in seen:
            seen.append(Path(root))
    return seen


def standard_ffmpeg_paths(name: str = "ffmpeg") -> list[Path]:
    system = platform.system()
    if system == "Windows":
        exe = f"{name}.exe"
        candidates = [pf / "ffmpeg" / "bin" / exe for pf in _program_files()]
        candidates += [Path("C:/ffmpeg/bin") / exe, Path.home() / "scoop" / "shims" / exe]
        winget = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Microsoft" / "WinGet"
        candidates.append(winget / "Links" / exe)
        packages = winget / "Packages"
        if packages.is_dir():
            # winget installs Gyan/BtbN builds here without always adding them to PATH
            candidates += sorted(packages.glob(f"*FFmpeg*/*/bin/{exe}"), reverse=True)
        return candidates
    if system == "Darwin":
        return [Path("/opt/homebrew/bin") / name, Path("/usr/local/bin") / name]
    return [Path("/usr/bin") / name, Path("/usr/local/bin") / name, Path("/snap/bin") / name]


def standard_blender_paths() -> list[Path]:
    system = platform.system()
    if system == "Windows":
        found: list[Path] = []
        for pf in _program_files():
            root = pf / "Blender Foundation"
            if root.is_dir():
                found += sorted(root.glob("Blender*/blender.exe"), reverse=True)
        return found
    if system == "Darwin":
        return [Path("/Applications/Blender.app/Contents/MacOS/Blender")]
    return [Path("/usr/bin/blender"), Path("/usr/local/bin/blender"), Path("/snap/bin/blender")]


def resolve_binary(name: str, configured: Optional[str], standard: list[Path]) -> ResolvedBinary:
    if configured:
        configured_path = Path(configured).expanduser()
        if configured_path.is_file():
            return ResolvedBinary(configured_path.as_posix(), "settings")
        log.warning("Configured %s path %s does not exist; falling back to auto-detect", name, configured_path)
    found = shutil.which(name)
    if found:
        return ResolvedBinary(Path(found).as_posix(), "path")
    for candidate in standard:
        if candidate.is_file():
            return ResolvedBinary(candidate.as_posix(), "standard_location")
    return ResolvedBinary()


# Homebrew's plain "ffmpeg" formula has no freetype/libass since 2025, so it lacks the ``drawtext`` filter the
# captions need. "ffmpeg-full" has it but is keg-only (not on PATH), so look for it first on a Mac.
MAC_FFMPEG_FULL_DIRS = (Path("/opt/homebrew/opt/ffmpeg-full/bin"), Path("/usr/local/opt/ffmpeg-full/bin"))


def resolve_ffmpeg(configured: Optional[str] = None) -> ResolvedBinary:
    if not configured and platform.system() == "Darwin":
        for folder in MAC_FFMPEG_FULL_DIRS:
            if (folder / "ffmpeg").is_file():
                return ResolvedBinary((folder / "ffmpeg").as_posix(), "standard_location")
    return resolve_binary("ffmpeg", configured, standard_ffmpeg_paths("ffmpeg"))


def resolve_ffprobe(ffmpeg_path: Optional[str] = None) -> ResolvedBinary:
    """Prefer the ffprobe that sits next to the resolved ffmpeg."""
    if ffmpeg_path:
        ff = Path(ffmpeg_path)
        sibling = ff.with_name(ff.name.replace("ffmpeg", "ffprobe"))
        if sibling.is_file():
            return ResolvedBinary(sibling.as_posix(), "settings")
    return resolve_binary("ffprobe", None, standard_ffmpeg_paths("ffprobe"))


def resolve_blender(configured: Optional[str] = None) -> ResolvedBinary:
    return resolve_binary("blender", configured, standard_blender_paths())


# --------------------------------------------------------------------------- versions
@functools.lru_cache(maxsize=4)
def ffmpeg_version(ffmpeg_path: str) -> Optional[tuple[int, int]]:
    """(major, minor) from ``ffmpeg -version``; None for git/nightly builds or on error."""
    try:
        proc = subprocess.run([ffmpeg_path, "-hide_banner", "-version"], capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"ffmpeg version n?(\d+)\.(\d+)", proc.stdout)
    return (int(match.group(1)), int(match.group(2))) if match else None


@functools.lru_cache(maxsize=8)
def ffmpeg_has_filter(ffmpeg_path: str, name: str = "drawtext") -> Optional[bool]:
    """Whether this FFmpeg build has a filter (``drawtext`` burns in the captions); None if it could not be run."""
    try:
        proc = subprocess.run([ffmpeg_path, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return any(len(parts) > 1 and parts[1] == name for parts in (line.split() for line in proc.stdout.splitlines()))


def filter_script_flag(ffmpeg_path: str) -> str:
    """``-/filter_complex <file>`` since FFmpeg 7.1; ``-filter_complex_script`` (removed in 8.x) before."""
    version = ffmpeg_version(ffmpeg_path)
    return "-filter_complex_script" if version is not None and version < (7, 1) else "-/filter_complex"


# --------------------------------------------------------------------------- encoders
@functools.lru_cache(maxsize=4)
def compiled_h264_encoders(ffmpeg_path: str) -> tuple[str, ...]:
    """H.264 encoders compiled into this ffmpeg build (not necessarily usable on this hardware)."""
    try:
        proc = subprocess.run(
            [ffmpeg_path, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=15, check=False
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Could not list ffmpeg encoders: %s", exc)
        return ()
    tokens = {line.split()[1] for line in proc.stdout.splitlines() if len(line.split()) >= 2}
    return tuple(enc for enc in H264_ENCODERS if enc in tokens)


def encoder_preference(system: str, compute_backend: str) -> list[str]:
    if system == "Darwin":
        return ["h264_videotoolbox", "libx264"]
    if compute_backend == "cuda":
        return ["h264_nvenc", "h264_amf", "h264_qsv", "h264_vaapi", "libx264"]
    # Without torch we can't see the GPU vendor; NVENC is tried first and select_working_encoder()
    # test-encodes each candidate, so absent hardware is skipped.
    if system == "Windows":
        return ["h264_nvenc", "h264_amf", "h264_qsv", "libx264"]
    return ["h264_nvenc", "h264_vaapi", "h264_qsv", "libx264"]


def preferred_encoder(available: tuple[str, ...] | list[str], compute_backend: str, system: str | None = None) -> str:
    order = encoder_preference(system or platform.system(), compute_backend)
    return next((enc for enc in order if enc in available), "libx264")


@functools.lru_cache(maxsize=16)
def encoder_works(ffmpeg_path: str, encoder: str) -> bool:
    """Encode 0.2s of black frames to null to prove a hardware encoder actually runs on this machine."""
    return encoder_test_error(ffmpeg_path, encoder) is None


def nvenc_driver_hint(error: Optional[str]) -> Optional[str]:
    """``"610.00"`` style minimum driver from FFmpeg's NVENC error, or None if it failed for another reason."""
    match = re.search(r"minimum required Nvidia driver for nvenc is ([\d.]+)", error or "", re.I)
    return match.group(1) if match else None


@functools.lru_cache(maxsize=16)
def encoder_test_error(ffmpeg_path: str, encoder: str) -> Optional[str]:
    """None when the test encode works, else FFmpeg's error text (last lines)."""
    if encoder == "libx264":
        return None
    args = [ffmpeg_path, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=256x256:r=25:d=0.2"]
    if encoder == "h264_vaapi":
        args = [ffmpeg_path, "-hide_banner", "-loglevel", "error", "-vaapi_device", "/dev/dri/renderD128",
                "-f", "lavfi", "-i", "color=c=black:s=256x256:r=25:d=0.2", "-vf", "format=nv12,hwupload", "-c:v", encoder]
    else:
        args += ["-c:v", encoder]
    args += ["-f", "null", "-"]
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"{type(exc).__name__}: {exc}"
    if proc.returncode == 0:
        return None
    return "\n".join((proc.stderr or "").strip().splitlines()[-6:]) or f"exit code {proc.returncode}"


def select_working_encoder(ffmpeg_path: str, compute_backend: str, system: str | None = None) -> str:
    """Best encoder for this OS/GPU that is compiled in *and* passes a test encode; ``libx264`` fallback."""
    available = compiled_h264_encoders(ffmpeg_path)
    for enc in encoder_preference(system or platform.system(), compute_backend):
        if enc in available and encoder_works(ffmpeg_path, enc):
            return enc
    return "libx264"


def clear_caches() -> None:
    ffmpeg_version.cache_clear()
    compiled_h264_encoders.cache_clear()
    encoder_works.cache_clear()
    encoder_test_error.cache_clear()
