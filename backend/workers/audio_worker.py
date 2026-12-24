"""Local audio generation: Kokoro TTS narration, MusicGen/AudioGen stems, faster-whisper word timings.

All functions are synchronous and potentially slow (model inference); the scheduler runs them
via ``asyncio.to_thread``. Models are cached per device and released by :func:`unload`.
Missing optional packages raise :class:`WorkerUnavailable` with an install hint.
"""

from __future__ import annotations

import gc
import logging
import os
import re
import threading
from pathlib import Path
from typing import Any, TypedDict

from .base import GeneratedMedia, WorkerUnavailable

log = logging.getLogger(__name__)

KOKORO_SAMPLE_RATE = 24_000
KOKORO_REPO = "hexgrad/Kokoro-82M"
# Defaults; the `musicgen_model` / `audiogen_model` settings override them per request.
MUSICGEN_MODEL = os.environ.get("OPENAUTEUR_MUSICGEN_MODEL", "facebook/musicgen-small")
# AudioGen has a single public checkpoint (1.5B params, ~6 GB download incl. its T5 encoder); there is
# no "small" variant, so the override exists for fine-tunes / local checkpoint folders.
AUDIOGEN_MODEL = os.environ.get("OPENAUTEUR_AUDIOGEN_MODEL", "facebook/audiogen-medium")
WHISPER_MODEL = os.environ.get("OPENAUTEUR_WHISPER_MODEL", "small")
MAX_GEN_SECONDS = 30.0  # MusicGen/AudioGen practical limit; the compiler loops music beds

_cache: dict[tuple[str, str], Any] = {}
_lock = threading.Lock()


class Word(TypedDict):
    word: str
    start: float
    end: float


def torch_compat() -> None:
    """PyTorch 2.16 stopped exporting ``torch.jit.script`` (TorchScript is deprecated), but Kokoro's dependencies
    still call it at import time ("module 'torch.jit' has no attribute 'script'"). Put the function back when
    torch still ships it internally. New installs pin torch < 2.16 (``setup_check.TORCH_AUDIO_PACKAGES``)."""
    try:
        import torch  # type: ignore[import-not-found]
    except ImportError:
        return
    jit = getattr(torch, "jit", None)
    if jit is not None and not hasattr(jit, "script"):
        try:
            from torch.jit._script import script  # type: ignore[import-not-found]
        except ImportError:
            return
        jit.script = script
        log.info("torch %s: restored torch.jit.script for Kokoro", getattr(torch, "__version__", "?"))


def _write_wav(path: Path, samples: Any, sample_rate: int) -> None:
    try:
        import soundfile as sf  # type: ignore[import-not-found]
    except ImportError as exc:
        raise WorkerUnavailable("Audio output needs `pip install soundfile`.") from exc
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), samples, sample_rate)


# --------------------------------------------------------------------------- TTS (Kokoro)
def _kokoro_pipeline(lang_code: str, device: str) -> Any:
    key = ("kokoro", f"{lang_code}@{device}")
    with _lock:
        if key in _cache:
            return _cache[key]
        try:
            torch_compat()
            from kokoro import KPipeline  # type: ignore[import-not-found]
        except ImportError as exc:
            raise WorkerUnavailable("Narration needs Kokoro TTS: `pip install kokoro soundfile` (F5-TTS is not wired yet).") from exc
        from core.devices import torch_device

        try:
            pipeline = KPipeline(lang_code=lang_code, repo_id=KOKORO_REPO, device=torch_device(device))
        except TypeError:  # older kokoro without the device argument
            pipeline = KPipeline(lang_code=lang_code)
        except RuntimeError as exc:  # e.g. an op DirectML can't run
            log.warning("Kokoro on %s failed (%s); using CPU", device, exc)
            pipeline = KPipeline(lang_code=lang_code, repo_id=KOKORO_REPO, device="cpu")
        _cache[key] = pipeline
        return pipeline


DEFAULT_VOICE = "af_heart"
# The English Kokoro-82M voices (American "a", British "b"; f = female, m = male). The Showrunner's LLM
# schema offers exactly these; kokoro_voice() still lets any other well-formed id through (other languages).
KOKORO_VOICES: tuple[str, ...] = (
    "af_heart", "af_alloy", "af_aoede", "af_bella", "af_jessica", "af_kore", "af_nicole", "af_nova", "af_river",
    "af_sarah", "af_sky",
    "am_adam", "am_echo", "am_eric", "am_fenrir", "am_liam", "am_michael", "am_onyx", "am_puck", "am_santa",
    "bf_alice", "bf_emma", "bf_isabella", "bf_lily",
    "bm_daniel", "bm_fable", "bm_george", "bm_lewis",
)
# Kokoro voice ids: <language code><f|m>_<name>; the language code picks the G2P pipeline.
_KOKORO_VOICE = re.compile(r"^[abefhijpz][fm]_[a-z0-9]+$")


def kokoro_voice(voice: str | None) -> str:
    """A valid Kokoro voice id; anything else (e.g. an LLM-written "calm male narrator") -> the default."""
    v = (voice or "").strip().lower()
    if _KOKORO_VOICE.match(v):
        return v
    if v:
        log.warning("Unknown Kokoro voice %r; using %s", voice, DEFAULT_VOICE)
    return DEFAULT_VOICE


def synthesize_speech(text: str, voice: str, out_path: Path, device: str) -> GeneratedMedia:
    """Kokoro voices are prefixed by language code (``af_heart`` -> American English ``a``)."""
    if not text.strip():
        raise ValueError("Narration text is empty")
    voice = kokoro_voice(voice)
    pipeline = _kokoro_pipeline(voice[0], device)
    import numpy as np  # kokoro depends on numpy

    chunks = []
    for result in pipeline(text, voice=voice):
        audio = getattr(result, "audio", None)
        if audio is None and isinstance(result, tuple):
            audio = result[-1]
        if audio is not None:
            chunks.append(audio.detach().cpu().numpy() if hasattr(audio, "detach") else np.asarray(audio))
    if not chunks:
        raise RuntimeError("Kokoro returned no audio")
    samples = np.concatenate(chunks)
    out = out_path.with_suffix(".wav")
    _write_wav(out, samples, KOKORO_SAMPLE_RATE)
    return GeneratedMedia(out, len(samples) / KOKORO_SAMPLE_RATE)


# --------------------------------------------------------------------------- music / sfx (AudioCraft)
def _audiocraft_model(kind: str, name: str, device: str) -> Any:
    key = (kind, f"{name}@{device}")
    with _lock:
        if key in _cache:
            return _cache[key]
        try:
            if kind == "music":
                from audiocraft.models import MusicGen as Model  # type: ignore[import-not-found]
            else:
                from audiocraft.models import AudioGen as Model  # type: ignore[import-not-found]
        except ImportError as exc:
            raise WorkerUnavailable("Music/SFX generation needs AudioCraft: `pip install audiocraft soundfile`.") from exc
        from core.devices import torch_device

        target = torch_device(device)
        try:
            model = Model.get_pretrained(name, device=target)
        except RuntimeError as exc:
            log.warning("%s on %s failed (%s); using CPU", name, device, exc)
            model = Model.get_pretrained(name, device="cpu")
        _cache[key] = model
        return model


def _generate_stem(kind: str, model_name: str, prompt: str, duration: float, out_path: Path, device: str) -> GeneratedMedia:
    if not prompt.strip():
        raise ValueError(f"{kind} prompt is empty")
    model = _audiocraft_model(kind, model_name, device)
    seconds = max(1.0, min(duration, MAX_GEN_SECONDS))
    model.set_generation_params(duration=seconds)
    wav = model.generate([prompt])  # (batch, channels, samples)
    samples = wav[0].detach().cpu().numpy().T
    out = out_path.with_suffix(".wav")
    _write_wav(out, samples, model.sample_rate)
    return GeneratedMedia(out, samples.shape[0] / model.sample_rate)


def generate_music(prompt: str, duration: float, out_path: Path, device: str, model: str | None = None) -> GeneratedMedia:
    return _generate_stem("music", model or MUSICGEN_MODEL, prompt, duration, out_path, device)


def generate_sfx(prompt: str, duration: float, out_path: Path, device: str, model: str | None = None) -> GeneratedMedia:
    return _generate_stem("sfx", model or AUDIOGEN_MODEL, prompt, duration, out_path, device)


# --------------------------------------------------------------------------- captions (faster-whisper)
_whisper_cuda_broken = False


def _run_whisper(device: str, fn: Any, model: str | None = None) -> Any:
    """Run ``fn(model)`` on ``device``; if CUDA fails (e.g. "cublas64_12.dll is not found" when the CUDA 12
    runtime libraries CTranslate2 needs aren't installed), remember that and use the CPU from then on."""
    global _whisper_cuda_broken
    if device.startswith("cuda") and not _whisper_cuda_broken:
        try:
            return fn(_whisper(device, model))
        except RuntimeError as exc:
            _whisper_cuda_broken = True
            log.warning("faster-whisper on %s failed (%s); using CPU", device, exc)
    return fn(_whisper("cpu", model))


def _whisper(device: str, model_name: str | None = None) -> Any:
    # CTranslate2 supports CUDA and CPU only (no MPS).
    if device.startswith("cuda"):
        dev, index = "cuda", int(device.split(":")[1]) if ":" in device else 0
        compute_type = "float16"
    else:
        dev, index, compute_type = "cpu", 0, "int8"
    name = model_name or WHISPER_MODEL
    key = ("whisper", f"{name}@{dev}:{index}")
    with _lock:
        if key in _cache:
            return _cache[key]
        try:
            torch_compat()
            from faster_whisper import WhisperModel  # type: ignore[import-not-found]
        except ImportError as exc:
            raise WorkerUnavailable("Captions need faster-whisper: `pip install faster-whisper`.") from exc
        model = WhisperModel(name, device=dev, device_index=index, compute_type=compute_type)
        _cache[key] = model
        return model


WHISPER_SAMPLE_RATE = 16_000


def _load_16k_mono(path: Path) -> Any:
    """float32 mono samples at 16 kHz, as faster-whisper expects for array input."""
    try:
        import numpy as np
        import soundfile as sf  # type: ignore[import-not-found]
    except ImportError as exc:
        raise WorkerUnavailable("Captions need `pip install soundfile numpy`.") from exc
    data, rate = sf.read(str(path), dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    if rate != WHISPER_SAMPLE_RATE and len(mono):
        n_out = max(1, round(len(mono) * WHISPER_SAMPLE_RATE / rate))
        mono = np.interp(np.linspace(0, len(mono) - 1, n_out), np.arange(len(mono)), mono).astype("float32")
    return mono


def transcribe_words(audio_path: Path, device: str, model: str | None = None) -> list[Word]:
    # Decode ourselves: faster-whisper's PyAV decoder breaks across PyAV releases (PyAV 19 dropped
    # an argument it passes), and soundfile handles the WAVs our workers write.
    samples = _load_16k_mono(audio_path)

    def run(model: Any) -> list[Word]:
        segments, _info = model.transcribe(samples, word_timestamps=True, vad_filter=True)
        words: list[Word] = []
        for segment in segments:  # lazy: inference happens here, so CUDA errors surface inside run()
            for w in segment.words or []:
                text = w.word.strip()
                if text:
                    words.append({"word": text, "start": float(w.start), "end": float(w.end)})
        return words

    return _run_whisper(device, run, model)


def even_word_timings(text: str, duration: float) -> list[Word]:
    """Fallback timings: spread words evenly (used in mock mode and when Whisper is unavailable)."""
    tokens = text.split()
    if not tokens or duration <= 0:
        return []
    step = duration / len(tokens)
    return [{"word": t, "start": i * step, "end": (i + 1) * step} for i, t in enumerate(tokens)]


_SENTENCE_END = re.compile(r"[.!?…,;:]$")


def chunk_words(words: list[Word], max_words: int = 6, max_seconds: float = 2.5) -> list[tuple[str, float, float]]:
    """Group words into caption lines: break on punctuation, word count or duration."""
    lines: list[tuple[str, float, float]] = []
    current: list[Word] = []
    for w in words:
        current.append(w)
        span = current[-1]["end"] - current[0]["start"]
        if len(current) >= max_words or span >= max_seconds or _SENTENCE_END.search(w["word"]):
            lines.append((" ".join(x["word"] for x in current), current[0]["start"], current[-1]["end"]))
            current = []
    if current:
        lines.append((" ".join(x["word"] for x in current), current[0]["start"], current[-1]["end"]))
    return lines


# --------------------------------------------------------------------------- pre-warming
PRELOAD_KINDS = ("speech", "transcribe", "music", "sfx")


def preload(kind: str, device: str, voice: str = "af_heart", model: str | None = None) -> str:
    """Load (and download if needed) the model a later ``kind`` request on ``device`` will use.

    Uses the same cache keys as the generate functions, so the first real request is warm. Speech also
    runs a one-word synthesis so the voice pack and the device kernels are initialised. Returns a label
    for the loaded model.
    """
    if kind == "speech":
        voice = kokoro_voice(voice)
        pipeline = _kokoro_pipeline(voice[0], device)
        for _ in pipeline("Ready.", voice=voice):
            pass
        return f"kokoro:{voice}@{device}"
    if kind == "transcribe":
        import numpy as np

        # One pass over a second of silence also loads the VAD model that the first real call would.
        silence = np.zeros(WHISPER_SAMPLE_RATE, dtype="float32")
        _run_whisper(device, lambda m: list(m.transcribe(silence, vad_filter=True)[0]), model)
        return f"whisper:{model or WHISPER_MODEL}@{'cpu' if _whisper_cuda_broken else device}"
    if kind == "music":
        name = model or MUSICGEN_MODEL
        _audiocraft_model("music", name, device)
        return f"{name}@{device}"
    if kind == "sfx":
        name = model or AUDIOGEN_MODEL
        _audiocraft_model("sfx", name, device)
        return f"{name}@{device}"
    raise ValueError(f"Unknown preload kind {kind!r} (expected one of {', '.join(PRELOAD_KINDS)})")


def loaded_models() -> list[str]:
    """``kind:name@device`` for every cached model (what a status report shows)."""
    with _lock:
        return sorted(f"{kind}:{name}" for kind, name in _cache)


def unload() -> None:
    """Drop cached models so the next stage gets the VRAM / unified memory back."""
    with _lock:
        _cache.clear()
    gc.collect()
