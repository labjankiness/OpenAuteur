"""Setup check: prefetch the Kokoro / Whisper weights. The audio worker is mocked."""

import time

from fastapi.testclient import TestClient

from api import audio_models
from main import app


def test_needs_confirmation_and_packages(monkeypatch):
    c = TestClient(app)
    assert c.post("/api/setup/audio-models", json={}).status_code == 400
    monkeypatch.setattr(audio_models, "packages_present", lambda: False)
    assert c.post("/api/setup/audio-models", json={"confirm": True}).status_code == 409


def test_preload_runs_and_reports(monkeypatch):
    calls = []

    async def fake_preload(items, device, python=None):
        calls.append((items, device))
        return {"loaded": ["kokoro:af_heart@cpu", "whisper:small@cpu"], "errors": {}}

    monkeypatch.setattr(audio_models, "packages_present", lambda: True)
    monkeypatch.setattr(audio_models.audio_client, "preload", fake_preload)
    monkeypatch.setitem(audio_models._state, "state", "idle")
    with TestClient(app) as c:
        assert c.post("/api/setup/audio-models", json={"confirm": True}).json()["state"] == "running"
        for _ in range(100):
            snap = c.get("/api/setup/audio-models").json()
            if snap["state"] != "running":
                break
            time.sleep(0.02)
    assert snap["state"] == "done" and len(snap["loaded"]) == 2
    assert calls and calls[0][1] == "cpu"
