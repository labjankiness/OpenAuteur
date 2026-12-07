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
MUSICGEN_MODEL = os.environ.get("OPENAUTEUR_MUSICGEN_MODEL", "facebook/musicgen-small")
AUDIOGEN_MODEL = os.environ.get("OPENAUTEUR_AUDIOGEN_MODEL", "facebook/audiogen-medium")
WHISPER_MODEL = os.environ.get("OPENAUTEUR_WHISPER_MODEL", "small")
MAX_GEN_SECONDS = 30.0  # MusicGen/AudioGen practical limit; the compiler loops music beds

_cache: dict[tuple[str, str], Any] = {}
_lock = threading.Lock()


class Word(TypedDict):
    word: str
    start: float
    end: float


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
            from kokoro import KPipeline  # type: ignore[import-not-found]
        except ImportError as exc:
            raise WorkerUnavailable("Narration needs Kokoro TTS: `pip install kokoro soundfile` (F5-TTS is not wired yet).") from exc
        from core.gpu_scheduler import torch_device

        try:
            pipeline = KPipeline(lang_code=lang_code, repo_id=KOKORO_REPO, device=torch_device(device))
        except TypeError:  # older kokoro without the device argument
            pipeline = KPipeline(lang_code=lang_code)
        except RuntimeError as exc:  # e.g. an op DirectML can't run
            log.warning("Kokoro on %s failed (%s); using CPU", device, exc)
            pipeline = KPipeline(lang_code=lang_code, repo_id=KOKORO_REPO, device="cpu")
        _cache[key] = pipeline
        return pipeline


def synthesize_speech(text: str, voice: str, out_path: Path, device: str) -> GeneratedMedia:
    """Kokoro voices are prefixed by language code (``af_heart`` -> American English ``a``)."""
    if not text.strip():
        raise ValueError("Narration text is empty")
    voice = voice or "af_heart"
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
        from core.gpu_scheduler import torch_device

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


def generate_music(prompt: str, duration: float, out_path: Path, device: str) -> GeneratedMedia:
    return _generate_stem("music", MUSICGEN_MODEL, prompt, duration, out_path, device)


def generate_sfx(prompt: str, duration: float, out_path: Path, device: str) -> GeneratedMedia:
    return _generate_stem("sfx", AUDIOGEN_MODEL, prompt, duration, out_path, device)


# --------------------------------------------------------------------------- captions (faster-whisper)
def _whisper(device: str) -> Any:
    # CTranslate2 supports CUDA and CPU only (no MPS).
    if device.startswith("cuda"):
        dev, index = "cuda", int(device.split(":")[1]) if ":" in device else 0
        compute_type = "float16"
    else:
        dev, index, compute_type = "cpu", 0, "int8"
    key = ("whisper", f"{WHISPER_MODEL}@{dev}:{index}")
    with _lock:
        if key in _cache:
            return _cache[key]
        try:
            from faster_whisper import WhisperModel  # type: ignore[import-not-found]
        except ImportError as exc:
            raise WorkerUnavailable("Captions need faster-whisper: `pip install faster-whisper`.") from exc
        model = WhisperModel(WHISPER_MODEL, device=dev, device_index=index, compute_type=compute_type)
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


def transcribe_words(audio_path: Path, device: str) -> list[Word]:
    model = _whisper(device)
    # Decode ourselves: faster-whisper's PyAV decoder breaks across PyAV releases (PyAV 19 dropped
    # an argument it passes), and soundfile handles the WAVs our workers write.
    segments, _info = model.transcribe(_load_16k_mono(audio_path), word_timestamps=True, vad_filter=True)
    words: list[Word] = []
    for segment in segments:
        for w in segment.words or []:
            text = w.word.strip()
            if text:
                words.append({"word": text, "start": float(w.start), "end": float(w.end)})
    return words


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


def unload() -> None:
    """Drop cached models so the next stage gets the VRAM / unified memory back."""
    with _lock:
        _cache.clear()
    gc.collect()
