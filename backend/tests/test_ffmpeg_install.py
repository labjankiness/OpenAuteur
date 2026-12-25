import subprocess
from types import SimpleNamespace

from fastapi.testclient import TestClient

from api import ffmpeg_install
from core import binaries


def test_drawtext_check_reads_the_filter_list(monkeypatch):
    out = " ... drawbox          V->V       Draw a colored box\n T.C drawtext         V->V       Draw text\n"
    monkeypatch.setattr(binaries.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout=out))
    binaries.ffmpeg_has_filter.cache_clear()
    assert binaries.ffmpeg_has_filter("/x/ffmpeg") is True
    monkeypatch.setattr(binaries.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout=" ... drawbox V->V x\n"))
    binaries.ffmpeg_has_filter.cache_clear()
    assert binaries.ffmpeg_has_filter("/x/ffmpeg") is False

    def boom(*a, **k):
        raise OSError("missing")
    monkeypatch.setattr(binaries.subprocess, "run", boom)
    binaries.ffmpeg_has_filter.cache_clear()
    assert binaries.ffmpeg_has_filter("/x/ffmpeg") is None


def test_install_plan_per_os(monkeypatch):
    monkeypatch.setattr(ffmpeg_install.shutil, "which", lambda n: "/opt/homebrew/bin/brew" if n == "brew" else None)
    mac = ffmpeg_install.install_plan("Darwin")
    assert mac["argv"] == ["/opt/homebrew/bin/brew", "install", "ffmpeg-full"]
    monkeypatch.setattr(ffmpeg_install.shutil, "which", lambda n: "C:/winget.exe" if n == "winget" else None)
    win = ffmpeg_install.install_plan("Windows")
    assert win["argv"][:4] == ["C:/winget.exe", "install", "--id", "Gyan.FFmpeg"] and "--accept-package-agreements" in win["argv"]
    assert ffmpeg_install.install_plan("Linux")["argv"] is None
    monkeypatch.setattr(ffmpeg_install.shutil, "which", lambda n: None)
    monkeypatch.setattr(ffmpeg_install, "BREW_PATHS", ())
    assert ffmpeg_install.install_plan("Darwin")["argv"] is None


def test_install_needs_confirm_and_saves_a_verified_path(monkeypatch):
    from main import app

    client = TestClient(app)
    assert client.post("/api/setup/ffmpeg/install", json={}).status_code == 400

    saved = {}
    settings = SimpleNamespace(ffmpeg_path="/opt/homebrew/bin/ffmpeg",
                               model_copy=lambda update: SimpleNamespace(ffmpeg_path=update["ffmpeg_path"]))
    import api.settings_store as store
    monkeypatch.setattr(store, "load_settings", lambda: settings)
    monkeypatch.setattr(store, "save_settings", lambda s: saved.update(path=s.ffmpeg_path))
    full = "/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg"
    monkeypatch.setattr(ffmpeg_install, "verify", lambda p: {"path": p or full, "captions": p is None})
    assert ffmpeg_install.save_verified_path() == {"path": full, "captions": True}
    assert saved == {"path": full}

    calls = []

    class FakeProc:
        stdout = iter(["==> Pouring ffmpeg-full\n"])

        def wait(self):
            return 0
    monkeypatch.setattr("api.packages_install._popen", lambda argv, **k: (calls.append(argv), FakeProc())[1])
    monkeypatch.setattr(ffmpeg_install, "install_plan", lambda: {"argv": ["brew", "install", "ffmpeg-full"], "command": "", "note": ""})
    monkeypatch.setattr(ffmpeg_install, "save_verified_path", lambda: {"path": full, "captions": True})
    ffmpeg_install.job.reset()
    assert client.post("/api/setup/ffmpeg/install", json={"confirm": True}).status_code == 200
    ffmpeg_install.job.thread.join(5)
    snap = client.get("/api/setup/ffmpeg/install").json()
    assert calls == [["brew", "install", "ffmpeg-full"]] and snap["status"] == "done"
    assert any("Verified" in line["text"] for line in snap["lines"])
