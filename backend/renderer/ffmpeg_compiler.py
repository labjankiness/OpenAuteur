"""Cross-platform FFmpeg timeline compiler: Timeline JSON -> MP4.

* Encoder: best working H.264 encoder for this OS/GPU (``h264_nvenc`` / ``h264_amf`` / ``h264_qsv`` /
  ``h264_vaapi`` / ``h264_videotoolbox``), verified with a test encode, else ``libx264``.
* Video: black canvas, then ``video_main`` -> ``b_roll`` overlays (fit + transform, keyframed x/y/rotation,
  ``source_in_sec`` trims, freeze-frame padding), transitions (``crossfade`` holds the previous clip
  and alpha-fades the next in, ``fade_black`` / ``dip_white`` colour fades, ``wipe_left`` reveals the clip
  from the right edge with a ``geq`` alpha mask), then burned-in ``overlay_text`` captions via ``drawtext``
  (text passed through files, so no escaping; titles with a transition fade in).
* Audio: per-clip trim/gain/delay; music beds loop; music is side-chain ducked under the voiceover.
* ``track_state``: muted tracks are skipped; if any track is solo, only soloed tracks render.
* Keyframes animate x/y/rotation and scale. Animated scale re-scales every frame (``scale ... eval=frame``)
  and pads into a fixed transparent box sized for the largest scale, so later filters see a constant size.

The filter graph is written to a script file (``-/filter_complex``, or ``-filter_complex_script`` before
FFmpeg 7.1) to avoid Windows command-line limits, and ffmpeg runs with an argument list (no shell).
"""

from __future__ import annotations

import asyncio
import logging
import math
import platform
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from core import paths
from core.binaries import filter_script_flag, resolve_ffmpeg, resolve_ffprobe, select_working_encoder
from core.proc import kill_process
from models.settings import AppSettings
from models.timeline import Clip, Keyframe, Timeline
from workers.base import has_audio_stream

log = logging.getLogger(__name__)

Emit = Callable[[dict[str, Any]], Awaitable[None]]

RESOLUTIONS = {"16:9": (1920, 1080), "9:16": (1080, 1920), "1:1": (1080, 1080)}
TRANSITION_SEC = 0.5  # default transition length (contract default of transition_duration_sec)


def transition_len(clip: Clip) -> float:
    """Effective ``transition_in`` length: the clip's ``transition_duration_sec``, at most the clip length."""
    return max(0.0, min(clip.transition_duration_sec, clip.duration_sec))
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
VISUAL_ORDER = ("video_main", "b_roll")
AUDIO_TRACKS = ("voiceover", "sfx", "music")
DEFAULT_FONTS = {
    "Windows": [Path("C:/Windows/Fonts/segoeuib.ttf"), Path("C:/Windows/Fonts/arialbd.ttf"), Path("C:/Windows/Fonts/arial.ttf")],
    "Darwin": [Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"), Path("/System/Library/Fonts/Helvetica.ttc")],
    "Linux": [
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"),
    ],
}

ENCODER_ARGS: dict[str, list[str]] = {
    "libx264": ["-preset", "medium", "-crf", "20"],
    "h264_nvenc": ["-preset", "p5", "-rc", "vbr", "-cq", "21", "-b:v", "0"],
    "h264_amf": ["-quality", "balanced", "-rc", "cqp", "-qp_i", "20", "-qp_p", "22"],
    "h264_qsv": ["-preset", "medium", "-global_quality", "22"],
    "h264_videotoolbox": ["-b:v", "12M", "-allow_sw", "1"],
    "h264_vaapi": ["-qp", "22"],
}


# =========================================================================== helpers
def active_tracks(timeline: Timeline) -> set[str]:
    """Tracks that render: not muted, and - if any track is soloed - soloed."""
    names = {"overlay_text", "b_roll", "video_main", "voiceover", "sfx", "music"}
    states = {name: timeline.track_state.get(name) for name in names}  # type: ignore[call-overload]
    unmuted = {n for n, st in states.items() if st is None or not st.muted}
    soloed = {n for n, st in states.items() if st is not None and st.solo}
    return unmuted & soloed if soloed else unmuted


def _label(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", text)


def escape_filter_value(value: str) -> str:
    """Quote a value for a filtergraph option (handles Windows drive colons and quotes)."""
    value = value.replace("\\", "/").replace(":", "\\:").replace("'", "'\\''")
    return f"'{value}'"


def _num(x: float) -> str:
    return f"{x:.4f}".rstrip("0").rstrip(".") or "0"


_EASE = {
    "linear": "{u}",
    "ease_in": "({u})*({u})",
    "ease_out": "(1-(1-({u}))*(1-({u})))",
    "ease_in_out": "if(lt({u},0.5),2*({u})*({u}),1-pow(-2*({u})+2,2)/2)",
}


def _even(value: float) -> int:
    """Round up to an even pixel size (yuv420p and most encoders need even dimensions)."""
    return max(2, int(math.ceil(value / 2.0)) * 2)


def keyframe_expr(keyframes: list[Keyframe], attr: str, static: float, time_var: str) -> str:
    """Piecewise-eased ffmpeg expression of ``time_var`` (clip-local seconds) for one transform attribute."""
    kfs = sorted(keyframes, key=lambda k: k.time_sec)
    if not kfs:
        return _num(static)
    if len(kfs) == 1:
        return _num(getattr(kfs[0], attr))
    expr = _num(getattr(kfs[-1], attr))
    for a, b in reversed(list(zip(kfs, kfs[1:]))):
        span = max(b.time_sec - a.time_sec, 1e-3)
        u = f"(({time_var})-{_num(a.time_sec)})/{_num(span)}"
        eased = _EASE.get(b.easing, "{u}").format(u=u)
        va, vb = getattr(a, attr), getattr(b, attr)
        segment = f"({_num(va)}+({_num(vb - va)})*{eased})"
        expr = f"if(lt({time_var},{_num(b.time_sec)}),{segment},{expr})"
    return f"if(lt({time_var},{_num(kfs[0].time_sec)}),{_num(getattr(kfs[0], attr))},{expr})"


def find_font(configured: Optional[str]) -> Optional[Path]:
    if configured and Path(configured).is_file():
        return Path(configured)
    for candidate in DEFAULT_FONTS.get(platform.system(), DEFAULT_FONTS["Linux"]):
        if candidate.is_file():
            return candidate
    return None


@dataclass
class CompilePlan:
    args: list[str]
    filter_script: str
    duration_sec: float
    text_files: dict[str, str] = field(default_factory=dict)
    missing_media: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# =========================================================================== graph builder
def build_ffmpeg_command(
    timeline: Timeline,
    output_path: Path,
    ffmpeg: str,
    encoder: str,
    workdir: Path,
    media_root: Optional[Path] = None,
    font: Optional[Path] = None,
    ffprobe: Optional[str] = None,
    script_flag: str = "-/filter_complex",
) -> CompilePlan:
    """Pure-ish builder (only touches the filesystem to check media exists / probe audio)."""
    width, height = RESOLUTIONS.get(timeline.aspect_ratio, RESOLUTIONS["16:9"])
    fps = timeline.fps
    live = active_tracks(timeline)
    duration = max(
        (c.end_sec for name, clips in timeline.tracks.by_name() if name in live for c in clips),
        default=0.0,
    )
    if duration <= 0:
        raise ValueError("Nothing to export: the timeline has no clips on active tracks")

    inputs: list[str] = []
    filters: list[str] = []
    missing: list[str] = []
    text_files: dict[str, str] = {}
    n_inputs = 0

    def add_input(args: list[str]) -> int:
        nonlocal n_inputs
        inputs.extend(args)
        n_inputs += 1
        return n_inputs - 1

    filters.append(f"color=c=black:s={width}x{height}:r={fps}:d={_num(duration)},format=rgba[base0]")
    base = "base0"
    audio_parts: dict[str, list[str]] = {"voice": [], "music": [], "other": []}
    layer = 0

    # ------------------------------------------------------------------ visual layers
    for track in VISUAL_ORDER:
        if track not in live:
            continue
        clips = sorted(getattr(timeline.tracks, track), key=lambda c: c.start_sec)
        for idx, clip in enumerate(clips):
            src = paths.resolve_media_path(clip.source_path, media_root)
            if src is None or not src.is_file():
                missing.append(clip.id)
                continue
            nxt = clips[idx + 1] if idx + 1 < len(clips) else None
            hold = transition_len(nxt) if nxt and nxt.transition_in == "crossfade" and abs(nxt.start_sec - clip.end_sec) < 0.05 else 0.0
            length = clip.duration_sec + hold
            is_image = src.suffix.lower() in IMAGE_EXTS
            if is_image:
                i = add_input(["-loop", "1", "-framerate", str(fps), "-t", _num(length), "-i", str(src)])
            else:
                i = add_input(["-ss", _num(clip.source_in_sec), "-t", _num(length), "-i", str(src)])

            kfs = clip.keyframes
            scales = [k.scale for k in kfs] if kfs else [clip.transform.scale]
            animated_scale = len(set(scales)) > 1
            # Static scale is baked into the fit; animated scale fits at 1.0 and scales per frame below.
            scale = 1.0 if animated_scale else scales[0]
            fit_w, fit_h = max(2, round(width * scale)), max(2, round(height * scale))
            if clip.type in ("ai_video", "ai_image"):
                # Generators output near-but-not-exact aspect ratios (Wan: 832x480 for 16:9), so
                # AI clips fill the frame (scale up + centre crop) instead of showing thin bars.
                sizing = [f"scale=w={fit_w}:h={fit_h}:force_original_aspect_ratio=increase", f"crop={fit_w}:{fit_h}"]
            else:  # imported media keeps its full picture
                sizing = [f"scale=w={fit_w}:h={fit_h}:force_original_aspect_ratio=decrease"]
            chain = [f"[{i}:v]fps={fps}", *sizing]
            if animated_scale:
                s_expr = keyframe_expr(kfs, "scale", clip.transform.scale, "t")
                max_s = max(scales)
                pad_w, pad_h = _even(fit_w * max_s), _even(fit_h * max_s)
                chain += [
                    f"scale=w='max(2,trunc(iw*({s_expr})/2)*2)':h='max(2,trunc(ih*({s_expr})/2)*2)':eval=frame",
                    "format=rgba",
                    f"pad=w={pad_w}:h={pad_h}:x='(ow-iw)/2':y='(oh-ih)/2':color=black@0:eval=frame",
                ]
            else:
                chain.append("format=rgba")
            max_angle = max((abs(k.rotation) for k in kfs), default=0.0) if kfs else abs(clip.transform.rotation)
            if max_angle:
                angle = keyframe_expr(kfs, "rotation", clip.transform.rotation, "t")
                bound = f"{_num(max_angle)}*PI/180"
                chain.append(f"rotate=a='({angle})*PI/180':c=none:ow='rotw({bound})':oh='roth({bound})'")
            chain.append(f"tpad=stop_mode=clone:stop_duration={_num(length)}")
            chain.append(f"trim=duration={_num(length)}")
            tr = clip.transition_in
            td = _num(transition_len(clip))
            if tr == "wipe_left":
                # Reveal from the right edge: pixels left of the moving edge are transparent.
                edge = f"W*(1-T/{td})"
                chain.append(
                    f"geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='if(gte(X,{edge}),alpha(X,Y),0)'"
                    f":enable='lt(t,{td})'"
                )
            elif tr == "crossfade":
                chain.append(f"fade=t=in:st=0:d={td}:alpha=1")
            elif tr == "fade_black":
                chain.append(f"fade=t=in:st=0:d={td}:color=black")
            elif tr == "dip_white":
                chain.append(f"fade=t=in:st=0:d={td}:color=white")
            chain.append(f"setpts=PTS-STARTPTS+{_num(clip.start_sec)}/TB")
            label = f"v{layer}"
            filters.append(",".join(chain) + f"[{label}]")

            local = f"(t-{_num(clip.start_sec)})"
            x = keyframe_expr(kfs, "x", clip.transform.x, local)
            y = keyframe_expr(kfs, "y", clip.transform.y, local)
            x_expr = f"(W-w)/2+({x})"
            y_expr = f"(H-h)/2+({y})"
            enable = f"between(t,{_num(clip.start_sec)},{_num(clip.start_sec + length)})"
            out = f"base{layer + 1}"
            filters.append(
                f"[{base}][{label}]overlay=x='{x_expr}':y='{y_expr}':eval=frame:eof_action=pass:enable='{enable}'[{out}]"
            )
            base = out
            layer += 1

            if not is_image and has_audio_stream(src, ffprobe):
                audio_parts["other"].append(_audio_chain(i, clip, f"av_{_label(clip.id)}", filters))

    # ------------------------------------------------------------------ captions / titles
    warnings: list[str] = []
    has_text = any((c.text or "").strip() for c in timeline.tracks.overlay_text)
    if "overlay_text" in live and has_text and font is None and platform.system() == "Windows":
        # drawtext without a font file needs fontconfig, which Windows builds lack (ffmpeg crashes).
        warnings.append("No caption font found - captions/titles skipped. Set caption_font_path in Settings.")
    elif "overlay_text" in live:
        font_opt = f"fontfile={escape_filter_value(font.as_posix())}:" if font else ""
        for n, clip in enumerate(sorted(timeline.tracks.overlay_text, key=lambda c: c.start_sec)):
            if not (clip.text or "").strip():
                continue
            text_path = workdir / f"text_{n:03d}.txt"
            text_files[str(text_path)] = clip.text or ""
            size = max(12, round(height * 0.05 * (clip.transform.scale or 1)))
            x = f"(w-text_w)/2+{_num(clip.transform.x)}"
            y = f"h*0.9-text_h+{_num(clip.transform.y)}" if clip.type == "caption" else f"(h-text_h)/2+{_num(clip.transform.y)}"
            out = f"base{layer + 1}"
            # Titles have no frame to colour-fade or wipe: any transition_in is an alpha fade-in.
            alpha = (
                f"alpha='min(1,max(0,(t-{_num(clip.start_sec)})/{_num(transition_len(clip))}))':"
                if clip.transition_in != "none"
                else ""
            )
            filters.append(
                f"[{base}]drawtext={font_opt}textfile={escape_filter_value(text_path.as_posix())}:expansion=none:"
                f"fontsize={size}:fontcolor=white:box=1:boxcolor=black@0.55:boxborderw={max(4, size // 4)}:{alpha}"
                f"x='{x}':y='{y}':enable='between(t,{_num(clip.start_sec)},{_num(clip.end_sec)})'[{out}]"
            )
            base = out
            layer += 1

    filters.append(f"[{base}]" + ("format=nv12,hwupload" if encoder == "h264_vaapi" else "format=yuv420p") + "[vout]")

    # ------------------------------------------------------------------ audio
    for track in AUDIO_TRACKS:
        if track not in live:
            continue
        for clip in getattr(timeline.tracks, track):
            src = paths.resolve_media_path(clip.source_path, media_root)
            if src is None or not src.is_file():
                missing.append(clip.id)
                continue
            loop = ["-stream_loop", "-1"] if track == "music" else []
            i = add_input([*loop, "-ss", _num(clip.source_in_sec), "-t", _num(clip.duration_sec), "-i", str(src)])
            role = "voice" if track == "voiceover" else "music" if track == "music" else "other"
            audio_parts[role].append(_audio_chain(i, clip, f"a_{_label(clip.id)}", filters))

    filters.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{_num(duration)}[asil]")
    mix_inputs = ["[asil]"]

    def group(role: str, label: str) -> Optional[str]:
        parts = audio_parts[role]
        if not parts:
            return None
        if len(parts) == 1:
            filters.append(f"{parts[0]}anull[{label}]")
        else:
            filters.append(f"{''.join(parts)}amix=inputs={len(parts)}:normalize=0:duration=longest[{label}]")
        return f"[{label}]"

    voice = group("voice", "gvoice")
    music = group("music", "gmusic")
    other = group("other", "gother")
    if voice and music:
        filters.append(f"{voice}asplit=2[gvoice_mix][gvoice_key]")
        filters.append(f"{music}[gvoice_key]sidechaincompress=threshold=0.05:ratio=8:attack=20:release=400[gduck]")
        mix_inputs += ["[gvoice_mix]", "[gduck]"]
    else:
        mix_inputs += [x for x in (voice, music) if x]
    if other:
        mix_inputs.append(other)
    filters.append(f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:normalize=0:duration=first,alimiter=limit=0.95[aout]")

    pre = ["-vaapi_device", "/dev/dri/renderD128"] if encoder == "h264_vaapi" else []
    script_path = workdir / "graph.txt"
    args = [
        ffmpeg, "-hide_banner", "-y", "-nostats", "-progress", "pipe:1",
        *pre, *inputs,
        script_flag, str(script_path),
        "-map", "[vout]", "-map", "[aout]",
        "-r", str(fps), "-c:v", encoder, *ENCODER_ARGS.get(encoder, []),
        *([] if encoder == "h264_vaapi" else ["-pix_fmt", "yuv420p"]),
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-t", _num(duration), "-movflags", "+faststart",
        str(output_path),
    ]
    return CompilePlan(args, ";\n".join(filters), duration, text_files, missing, warnings)


def _audio_chain(input_index: int, clip: Clip, label: str, filters: list[str]) -> str:
    delay_ms = max(0, round(clip.start_sec * 1000))
    filters.append(
        f"[{input_index}:a]aresample=48000,aformat=channel_layouts=stereo,"
        f"atrim=duration={_num(clip.duration_sec)},asetpts=PTS-STARTPTS,"
        f"volume={_num(clip.volume_db)}dB,afade=t=in:d=0.01,adelay={delay_ms}:all=1[{label}]"
    )
    return f"[{label}]"


# =========================================================================== encoder choice
SECONDARY_ENCODER = {"amd": "h264_amf", "intel": "h264_qsv"}


def choose_encoder(ffmpeg: str, compute: dict[str, Any], settings: AppSettings) -> str:
    """In mixed-vendor dual-GPU mode, encode on the secondary (non-NVIDIA) GPU so the CUDA card stays
    free for generation; otherwise the best working encoder for this OS/GPU."""
    from core.binaries import encoder_works
    from core.gpu_scheduler import resolve_lanes

    mode, _visual, audio = resolve_lanes(
        {"mode": settings.gpu_mode, "primary_visual_device": settings.primary_visual_device,
         "secondary_audio_llm_device": settings.secondary_audio_llm_device},
        compute,
    )
    if mode == "multi" and audio.startswith("dml"):
        vendor = next((d.get("vendor") for d in compute.get("devices", []) if d.get("id") == audio), None)
        candidate = SECONDARY_ENCODER.get(str(vendor))
        if candidate and encoder_works(ffmpeg, candidate):
            return candidate
    return select_working_encoder(ffmpeg, compute.get("backend", "cpu"))


# =========================================================================== runner
async def compile_timeline(
    timeline: dict[str, Any],
    output_path: Path,
    emit: Emit,
    ffmpeg_path: Optional[str] = None,
    encoder: Optional[str] = None,
    media_root: Optional[Path] = None,
    settings: Optional[AppSettings] = None,
) -> Path:
    from core.gpu_scheduler import detect_compute_backend
    from core.settings import load_settings

    settings = settings or load_settings()
    tl = Timeline.model_validate(timeline)
    ffmpeg = ffmpeg_path or resolve_ffmpeg(settings.ffmpeg_path).path
    if not ffmpeg:
        raise RuntimeError("FFmpeg not found. Install it (ffmpeg.org / winget install Gyan.FFmpeg) or set `ffmpeg_path` in Settings.")
    ffprobe = resolve_ffprobe(ffmpeg).path
    if encoder is None:
        compute = await asyncio.to_thread(detect_compute_backend)
        encoder = await asyncio.to_thread(choose_encoder, ffmpeg, compute, settings)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix=".oa_export_", dir=output_path.parent))
    try:
        plan = build_ffmpeg_command(
            tl, output_path, ffmpeg, encoder, workdir, media_root, find_font(settings.caption_font_path), ffprobe,
            await asyncio.to_thread(filter_script_flag, ffmpeg),
        )
        for path, text in plan.text_files.items():
            Path(path).write_text(text, encoding="utf-8")
        (workdir / "graph.txt").write_text(plan.filter_script, encoding="utf-8")
        for warning in plan.warnings:
            await emit({"stage": "export", "status": "running", "progress": 0.01, "message": warning})
        if plan.missing_media:
            await emit({"stage": "export", "status": "running", "progress": 0.01,
                        "message": f"{len(plan.missing_media)} clip(s) have no media yet and render as black/silence"})
        await emit({"stage": "export", "status": "running", "progress": 0.02,
                    "message": f"Encoding {plan.duration_sec:.1f}s with {encoder}"})
        try:
            await _run_ffmpeg(plan.args, plan.duration_sec, emit)
        except asyncio.CancelledError:
            output_path.unlink(missing_ok=True)  # don't leave a truncated MP4 behind
            raise
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return output_path


async def _run_ffmpeg(args: list[str], duration: float, emit: Emit) -> None:
    """Run ffmpeg in a thread (works with any asyncio loop on Windows) and stream -progress output."""
    loop = asyncio.get_running_loop()
    last_reported = [0.0]

    def report(fraction: float) -> None:
        if fraction - last_reported[0] >= 0.02 or fraction >= 1.0:
            last_reported[0] = fraction
            asyncio.run_coroutine_threadsafe(
                emit({"stage": "export", "status": "running", "progress": min(0.99, 0.02 + 0.97 * fraction),
                      "message": f"Encoding {fraction * 100:.0f}%"}),
                loop,
            )

    err = tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace")
    # Started here rather than in the reader thread so a job cancellation can kill it.
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=err, text=True, encoding="utf-8", errors="replace")

    def worker() -> tuple[int, str]:
        # Owns `err`: on cancellation the process is killed, stdout hits EOF and this still cleans up.
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                key, _, value = line.strip().partition("=")
                if key in ("out_time_us", "out_time_ms") and value.isdigit() and duration > 0:
                    report(min(1.0, int(value) / 1_000_000 / duration))
            code = proc.wait()
            err.seek(0)
            lines = err.read().splitlines()
        finally:
            err.close()
        # Encoder statistics drown the real error; prefer lines that report a problem.
        keys = ("error", "invalid", "stray", "no such", "unable", "failed", "not found")
        problems = [ln for ln in lines if any(k in ln.lower() for k in keys)]
        return code, "\n".join((problems or lines)[-20:])

    try:
        code, tail = await asyncio.to_thread(worker)
    except asyncio.CancelledError:
        kill_process(proc)
        raise
    if code != 0:
        raise RuntimeError(f"ffmpeg exited with {code}:\n{tail}")


__all__ = ["build_ffmpeg_command", "compile_timeline", "active_tracks", "keyframe_expr"]
