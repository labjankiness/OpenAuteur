"""Prompt B13 part 2: finding, installing and starting ComfyUI. No network, no real pip, no real ComfyUI."""

import io
import sys
import time
import zipfile
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from api import comfyui_install as ci
from main import app
from models.settings import AppSettings


def make_zip(entries: dict[str, str], top: str = "comfyanonymous-ComfyUI-abc123") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, text in entries.items():
            zf.writestr(f"{top}/{name}" if top else name, text)
    return buf.getvalue()


def fake_comfy_folder(tmp_path: Path) -> Path:
    folder = tmp_path / "ComfyUI"
    (folder / "venv" / ("Scripts" if sys.platform == "win32" else "bin")).mkdir(parents=True)
    (folder / "venv" / ("Scripts" if sys.platform == "win32" else "bin") / ("python.exe" if sys.platform == "win32" else "python")).write_text("")
    (folder / "main.py").write_text("print('hi')")
    return folder


def test_safe_extract_strips_top_folder(tmp_path):
    archive = tmp_path / "a.zip"
    archive.write_bytes(make_zip({"main.py": "x", "comfy/a.py": "y", "requirements.txt": "torch"}))
    assert ci.safe_extract(archive, tmp_path / "out") == 3
    assert (tmp_path / "out" / "main.py").read_text() == "x"
    assert (tmp_path / "out" / "comfy" / "a.py").is_file()


def test_safe_extract_rejects_path_traversal(tmp_path):
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("top/ok.txt", "1")
        zf.writestr("top/../../escape.txt", "2")
    with pytest.raises(RuntimeError, match="Unsafe path"):
        ci.safe_extract(archive, tmp_path / "out")
    assert not (tmp_path / "escape.txt").exists()


def test_download_hosts_are_limited():
    assert ci._check_url("https://codeload.github.com/x/y.zip")
    for bad in ("http://codeload.github.com/x", "https://evil.example/x.zip"):
        with pytest.raises(RuntimeError):
            ci._check_url(bad)


def test_is_comfyui_folder_needs_main_and_venv(tmp_path):
    assert not ci.is_comfyui_folder(tmp_path)
    folder = fake_comfy_folder(tmp_path)
    assert ci.is_comfyui_folder(folder)
    (folder / "main.py").unlink()
    assert not ci.is_comfyui_folder(folder)


def test_find_installed_prefers_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(ci, "default_dir", lambda: tmp_path / "none")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    folder = fake_comfy_folder(tmp_path)
    assert ci.find_installed(AppSettings(comfyui_dir=str(folder))) == folder
    assert ci.find_installed(AppSettings()) is None


def test_tier_flags_env_override_and_vram(monkeypatch):
    monkeypatch.setenv("OPENAUTEUR_COMFYUI_FLAGS", "--lowvram --foo")
    assert ci.tier_flags(16.0) == ["--lowvram", "--foo"]
    monkeypatch.delenv("OPENAUTEUR_COMFYUI_FLAGS")
    assert ci.tier_flags(None) == []
    assert isinstance(ci.tier_flags(6.0), list)


class FakeProc:
    def __init__(self, argv, **kw):
        self.argv = argv
        self.stdout = iter(["Collecting torch\n", "Successfully installed\n"])
        self.returncode = 0

    def wait(self):
        return 0

    def poll(self):
        return None

    def terminate(self):
        pass


def wait_done(job, timeout=10):
    end = time.time() + timeout
    while job.status == "running" and time.time() < end:
        time.sleep(0.02)


def test_install_flow_with_mocks(tmp_path, monkeypatch):
    calls = []
    zip_bytes = make_zip({"main.py": "print(1)", "requirements.txt": "numpy\n"})

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            return httpx.Response(200, json={"tag_name": "v9.9.9"})
        return httpx.Response(200, content=zip_bytes, headers={"content-length": str(len(zip_bytes))})

    real_client = httpx.Client
    monkeypatch.setattr(ci.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler), **{k: v for k, v in kw.items() if k != "transport"}))

    def popen(argv, **kw):
        calls.append(argv)
        if argv[1:3] == ["-m", "venv"]:  # create the venv for real files
            bindir = Path(argv[3]) / ("Scripts" if sys.platform == "win32" else "bin")
            bindir.mkdir(parents=True)
            (bindir / ("python.exe" if sys.platform == "win32" else "python")).write_text("")
        return FakeProc(argv)

    monkeypatch.setattr(ci, "_popen", popen)
    monkeypatch.setattr(ci, "start_comfyui", lambda folder, settings: "started")
    saved = {}
    monkeypatch.setattr(ci, "load_settings", lambda: AppSettings())
    monkeypatch.setattr(ci, "save_settings", lambda s: saved.setdefault("s", s) or s)

    folder = tmp_path / "Comfy"
    job = ci.ComfyInstallJob()
    job.start(folder, "cu128", True)
    wait_done(job)
    snap = job.snapshot()
    assert snap["status"] == "done", snap
    assert (folder / "main.py").is_file()
    assert saved["s"].comfyui_dir == str(folder)
    flat = [" ".join(a) for a in calls]
    assert any("-m venv" in c for c in flat)
    torch_cmd = next(c for c in flat if "torchvision" in c)
    assert "torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128" in torch_cmd
    assert any("-r" in c and "requirements.txt" in c for c in flat)
    assert all(isinstance(a, list) for a in calls)  # argument lists, never a shell


def test_routes_require_confirmation_and_safe_folder(tmp_path):
    c = TestClient(app)
    assert c.post("/api/setup/comfyui/install", json={}).status_code == 400
    assert c.post("/api/setup/comfyui/install", json={"confirm": True, "folder": "relative/dir"}).status_code == 400
    busy = tmp_path / "busy"
    busy.mkdir()
    (busy / "file.txt").write_text("x")
    assert c.post("/api/setup/comfyui/install", json={"confirm": True, "folder": str(busy)}).status_code == 400
    assert c.post("/api/setup/comfyui/install", json={"confirm": True, "folder": str(tmp_path / "x"), "torch_index": "nope"}).status_code == 400
    status = c.get("/api/setup/comfyui").json()
    assert status["default_folder"] and "cu128" in status["torch_indexes"] and status["job"]["status"] in ("idle", "done", "failed")


def test_start_route_404_without_install(tmp_path, monkeypatch):
    monkeypatch.setattr(ci, "find_installed", lambda s: None)
    assert TestClient(app).post("/api/setup/comfyui/start").status_code == 404


def test_ensure_running_rules(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(ci, "start_comfyui", lambda f, s: started.append(f) or "ok")
    folder = fake_comfy_folder(tmp_path)
    monkeypatch.delenv("OPENAUTEUR_NO_COMFYUI_AUTOSTART", raising=False)
    monkeypatch.delenv("OPENAUTEUR_COMFYUI_DIR", raising=False)
    monkeypatch.setattr(ci, "load_settings", lambda: AppSettings(mock_mode=True, comfyui_dir=str(folder)))
    assert ci.ensure_running() is None  # mock mode: nothing starts
    monkeypatch.setattr(ci, "load_settings", lambda: AppSettings(mock_mode=False))
    assert ci.ensure_running() is None  # nothing configured
    monkeypatch.setattr(ci, "load_settings", lambda: AppSettings(mock_mode=False, comfyui_dir=str(folder)))
    assert ci.ensure_running() == "ok" and started == [folder]
    monkeypatch.setenv("OPENAUTEUR_NO_COMFYUI_AUTOSTART", "1")
    assert ci.ensure_running() is None


def test_default_dir_is_side_by_side_with_the_app(tmp_path, monkeypatch):
    install = tmp_path / "Programs" / "OpenAuteur"
    install.mkdir(parents=True)
    monkeypatch.setenv("OPENAUTEUR_COMFYUI_DEFAULT_DIR", str(install / "ComfyUI"))
    assert ci.default_dir() == install / "ComfyUI"


def test_default_dir_falls_back_when_not_writable(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAUTEUR_COMFYUI_DEFAULT_DIR", str(tmp_path / "ro" / "ComfyUI"))
    monkeypatch.setattr(ci.os, "access", lambda *a, **k: False)
    assert ci.default_dir().name == "ComfyUI" and ci.default_dir() != tmp_path / "ro" / "ComfyUI"
    monkeypatch.delenv("OPENAUTEUR_COMFYUI_DEFAULT_DIR")
    assert ci.default_dir().parent.name == "OpenAuteur"
