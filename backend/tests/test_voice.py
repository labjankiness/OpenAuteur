"""Voice input for the Showrunner chat (``POST /api/voice/transcribe``)."""

import math
import struct
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import voice
from core import binaries
from main import app


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(voice, "resolve_ffmpeg", lambda settings: binaries.ResolvedBinary("ffmpeg", "path"))
    with TestClient(app) as c:
        yield c


def _fake_convert(ffmpeg, src, dst):
    dst.write_bytes(b"RIFF")


def test_transcribe_returns_joined_text(client, monkeypatch):
    seen = {}

    async def fake_words(path, device):
        seen["path"], seen["device"] = Path(path), device
        assert seen["path"].suffix == ".wav" and seen["path"].is_file()
        return [{"word": "A", "start": 0, "end": 0.2}, {"word": " fox", "start": 0.2, "end": 0.5}, {"word": "runs.", "start": 0.5, "end": 1}]

    monkeypatch.setattr(voice, "to_wav", _fake_convert)
    monkeypatch.setattr(voice.audio_client, "transcribe_words", fake_words)
    monkeypatch.setattr(voice, "voice_device", lambda: "cpu")
    res = client.post("/api/voice/transcribe", files={"file": ("speech.webm", b"opus-bytes", "audio/webm;codecs=opus")})
    assert res.status_code == 200
    assert res.json() == {"text": "A fox runs.", "device": "cpu"}
    assert not seen["path"].exists()  # the temp folder is cleaned up


def test_empty_recording_and_missing_whisper_are_explained(client, monkeypatch):
    monkeypatch.setattr(voice, "to_wav", _fake_convert)
    monkeypatch.setattr(voice, "voice_device", lambda: "cpu")
    assert client.post("/api/voice/transcribe", files={"file": ("a.webm", b"", "audio/webm")}).status_code == 422

    async def broken(path, device):
        raise RuntimeError("faster-whisper is not installed")

    monkeypatch.setattr(voice.audio_client, "transcribe_words", broken)
    res = client.post("/api/voice/transcribe", files={"file": ("a.webm", b"x", "audio/webm")})
    assert res.status_code == 503 and "faster-whisper" in res.json()["detail"]


def test_missing_ffmpeg_is_explained(monkeypatch):
    monkeypatch.setattr(voice, "resolve_ffmpeg", lambda settings: binaries.ResolvedBinary())
    with TestClient(app) as c:
        res = c.post("/api/voice/transcribe", files={"file": ("a.webm", b"x", "audio/webm")})
    assert res.status_code == 503 and "FFmpeg" in res.json()["detail"]


def test_voice_uses_cpu_while_a_single_gpu_render_runs(monkeypatch):
    monkeypatch.setattr(voice, "effective_gpu_config", lambda s, c: {"mode": "single", "secondary_audio_llm_device": "cuda:0"})
    monkeypatch.setattr(voice.jobs, "jobs", {})
    assert voice.voice_device() == "cuda:0"

    class Busy:
        kind, status = "render", "running"

    monkeypatch.setattr(voice.jobs, "jobs", {"j": Busy()})
    assert voice.voice_device() == "cpu"


@pytest.mark.skipif(not binaries.resolve_ffmpeg().path, reason="needs ffmpeg")
def test_to_wav_converts_to_16k_mono(tmp_path):
    src = tmp_path / "in.wav"
    with wave.open(str(src), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"".join(struct.pack("<hh", int(8000 * math.sin(i / 20)), 0) for i in range(4410)))
    dst = tmp_path / "out.wav"
    voice.to_wav(binaries.resolve_ffmpeg().path, src, dst)
    with wave.open(str(dst)) as w:
        assert (w.getnchannels(), w.getframerate()) == (1, 16000)
