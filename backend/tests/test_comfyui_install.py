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


# --------------------------------------------------------------------------- managed ComfyUI (pinned, update, repair)

BIN = "Scripts" if sys.platform == "win32" else "bin"
PY = "python.exe" if sys.platform == "win32" else "python"


REAL_CLIENT = httpx.Client


def mock_github(monkeypatch, zip_bytes: bytes, seen: list, *, tag_exists: bool = True):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url)))
        if request.url.host == "api.github.com":
            return httpx.Response(200, json={"tag_name": "v9.9.9"})
        if request.method == "HEAD":
            return httpx.Response(200 if tag_exists else 404)
        return httpx.Response(200, content=zip_bytes, headers={"content-length": str(len(zip_bytes))})

    monkeypatch.setattr(ci.httpx, "Client", lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler), **{k: v for k, v in kw.items() if k != "transport"}))


def test_pinned_version_is_a_real_tag_and_installs_that_tag_not_latest(monkeypatch):
    from version import COMFYUI_PINNED_VERSION

    assert COMFYUI_PINNED_VERSION.startswith("v0.47")
    monkeypatch.delenv("OPENAUTEUR_COMFYUI_VERSION", raising=False)
    seen: list = []
    mock_github(monkeypatch, b"", seen)
    with httpx.Client() as client:
        label, url = ci.resolve_source(client)
    assert label == COMFYUI_PINNED_VERSION
    assert url == f"https://codeload.github.com/comfyanonymous/ComfyUI/zip/refs/tags/{COMFYUI_PINNED_VERSION}"
    assert not any(host == "https://api.github.com/repos/comfyanonymous/ComfyUI/releases/latest" for _, host in seen)


def test_env_override_latest_and_tag_and_missing_tag_fallback(monkeypatch):
    seen: list = []
    mock_github(monkeypatch, b"", seen)
    monkeypatch.setenv("OPENAUTEUR_COMFYUI_VERSION", "latest")
    assert ci.desired_version() is None
    with httpx.Client() as client:
        assert ci.resolve_source(client)[0] == "v9.9.9"
    monkeypatch.setenv("OPENAUTEUR_COMFYUI_VERSION", "v0.46.0")
    assert ci.desired_version() == "v0.46.0"
    monkeypatch.setenv("OPENAUTEUR_COMFYUI_VERSION", "../evil?x")  # not a tag: ignored
    assert ci.desired_version() == ci.COMFYUI_PINNED_VERSION
    monkeypatch.delenv("OPENAUTEUR_COMFYUI_VERSION")
    mock_github(monkeypatch, b"", seen, tag_exists=False)  # the pinned tag is gone: latest release
    with httpx.Client() as client:
        assert ci.resolve_source(client)[0] == "v9.9.9"


def test_meta_file_round_trip(tmp_path):
    assert ci.read_meta(tmp_path) == {}
    meta = ci.write_meta(tmp_path, "0.47.0", "cu128")
    assert (tmp_path / ".openauteur-comfyui.json").is_file()
    back = ci.read_meta(tmp_path)
    assert back["installed_version"] == "v0.47.0" and back["torch_index"] == "cu128" and back["installed_at"] == meta["installed_at"]
    again = ci.write_meta(tmp_path, "v0.48.1", None)  # an update keeps the torch index
    assert again["torch_index"] == "cu128" and again["installed_version"] == "v0.48.1"
    assert ci.installed_version(tmp_path) == "v0.48.1"
    (tmp_path / "comfyui_version.py").write_text('# comment\n__version__ = "0.47.3"\n')  # ComfyUI's own file wins
    assert ci.installed_version(tmp_path) == "v0.47.3"


def test_update_available_logic():
    f = ci.is_update_available
    assert f("v0.46.4", "v0.47.0") and f("0.9", "v0.47.0")
    assert not f("v0.47.0", "v0.47.0") and not f("v0.47", "v0.47.0")
    assert not f("v0.48.2", "v0.47.0")  # never downgrades
    assert not f(None, "v0.47.0") and not f("master", "v0.47.0") and not f("v0.46.0", None)  # unknown / latest: no offer


def test_start_command_hides_comfyui_and_binds_loopback(tmp_path, monkeypatch):
    folder = fake_comfy_folder(tmp_path)
    captured = {}
    monkeypatch.setattr(ci, "reachable", lambda url, timeout=2.0: False)
    monkeypatch.setattr(ci, "gpu0_vram_gb", lambda: None)
    monkeypatch.setattr(ci, "_started", None)
    monkeypatch.setattr(ci, "_popen", lambda argv, **kw: captured.setdefault("argv", argv) and FakeProc(argv))
    assert "Started ComfyUI" in ci.start_comfyui(folder, AppSettings(comfyui_url="http://127.0.0.1:8188"))
    argv = captured["argv"]
    assert "--disable-auto-launch" in argv and argv[argv.index("--listen") + 1] == "127.0.0.1"


def test_directml_install_starts_comfyui_in_directml_mode(tmp_path, monkeypatch):
    folder = fake_comfy_folder(tmp_path)
    ci.write_meta(folder, "v0.47.5", "directml")
    captured = {}
    monkeypatch.setattr(ci, "reachable", lambda url, timeout=2.0: False)
    monkeypatch.setattr(ci, "gpu0_vram_gb", lambda: None)
    monkeypatch.setattr(ci, "_started", None)
    monkeypatch.setattr(ci, "_popen", lambda argv, **kw: captured.setdefault("argv", argv) and FakeProc(argv))
    assert "Started ComfyUI" in ci.start_comfyui(folder, AppSettings(comfyui_url="http://127.0.0.1:8188"))
    assert "--directml" in captured["argv"] and "--lowvram" in captured["argv"]
    assert ci._torch_pip_args("directml")[0] == "torch-directml" and ci._torch_pip_args("cpu")[:3] == ["torch", "torchvision", "torchaudio"]


def populated_install(tmp_path: Path, version: str = "0.46.0") -> Path:
    folder = fake_comfy_folder(tmp_path)
    (folder / "comfyui_version.py").write_text(f'__version__ = "{version}"\n')
    (folder / "requirements.txt").write_text("old\n")
    for rel, text in {"models/checkpoints/big.safetensors": "WEIGHTS", "custom_nodes/MyNode/node.py": "NODE",
                      "user/default/workflow.json": "WF", "output/clip.mp4": "OUT", "input/ref.png": "IN",
                      "extra_model_paths.yaml": "paths", "comfy/stale.py": "stale"}.items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(text)
    return folder


def fake_probe_factory(state: dict):
    def probe(argv, timeout):
        code = argv[2] if len(argv) > 2 else ""
        if "m.version" in code:  # torch constraints
            return 0, "torch==2.11.0+cu128\ntorchvision==0.26.0+cu128"
        if "import torch" in code:
            return (0, "2.11.0") if state.get("torch_ok", True) else (1, "")
        if "import sys" in code:
            return (0, "") if state.get("venv_ok", True) else (1, "")
        return 0, ""

    return probe


def test_update_keeps_models_custom_nodes_user_and_torch(tmp_path, monkeypatch):
    folder = populated_install(tmp_path)
    ci.write_meta(folder, "0.46.0", "cu128")
    new = make_zip({"main.py": "print('new')", "comfyui_version.py": '__version__ = "0.47.0"\n', "requirements.txt": "numpy\n",
                    "comfy/new.py": "NEW", "models/checkpoints/put_checkpoints_here": "", "custom_nodes/example_node.py.example": "ex",
                    "input/example.png": "png", "extra_model_paths.yaml.example": "ex"})
    seen: list = []
    mock_github(monkeypatch, new, seen)
    monkeypatch.delenv("OPENAUTEUR_COMFYUI_VERSION", raising=False)
    calls: list = []
    monkeypatch.setattr(ci, "_popen", lambda argv, **kw: calls.append(argv) or FakeProc(argv))
    monkeypatch.setattr(ci, "run_probe", fake_probe_factory({}))
    monkeypatch.setattr(ci, "load_settings", lambda: AppSettings())
    monkeypatch.setattr(ci, "start_comfyui", lambda f, s: "started")

    job = ci.ComfyInstallJob()
    job.start(folder, "cu128", False, kind="update")
    wait_done(job)
    snap = job.snapshot()
    assert snap["status"] == "done" and snap["kind"] == "update", snap
    # ComfyUI's own files moved to the new release, stale files are gone
    assert (folder / "main.py").read_text() == "print('new')" and (folder / "comfy" / "new.py").is_file()
    assert not (folder / "comfy" / "stale.py").exists()
    # the user's data is exactly as it was
    assert (folder / "models/checkpoints/big.safetensors").read_text() == "WEIGHTS"
    assert not (folder / "models/checkpoints/put_checkpoints_here").exists()
    assert (folder / "custom_nodes/MyNode/node.py").read_text() == "NODE"
    assert not (folder / "custom_nodes/example_node.py.example").exists()
    assert (folder / "user/default/workflow.json").read_text() == "WF" and (folder / "output/clip.mp4").read_text() == "OUT"
    assert (folder / "input/ref.png").read_text() == "IN" and not (folder / "input/example.png").exists()
    assert (folder / "extra_model_paths.yaml").read_text() == "paths" and (folder / "venv").is_dir()
    # the pinned tag was fetched; torch was not reinstalled, requirements ran under a torch constraint
    assert any(f"/refs/tags/{ci.COMFYUI_PINNED_VERSION}" in url for _, url in seen)
    flat = [" ".join(a) for a in calls]
    assert len(flat) == 1 and "-r" in flat[0] and "-c" in flat[0] and "torch" not in flat[0].replace("constraints", "").replace("-c", "")
    assert not (folder / ".openauteur-constraints.txt").exists() and not (tmp_path / "ComfyUI.update-tmp").exists()
    meta = ci.read_meta(folder)
    assert meta["installed_version"] == "v0.47.0" and meta["torch_index"] == "cu128"


def test_update_refuses_a_git_checkout_and_a_failed_download_keeps_files(tmp_path, monkeypatch):
    folder = populated_install(tmp_path)
    (folder / ".git").mkdir()
    monkeypatch.setattr(ci, "_popen", lambda argv, **kw: pytest.fail("nothing should run"))
    monkeypatch.setattr(ci, "load_settings", lambda: AppSettings())
    mock_github(monkeypatch, b"not a zip", [])
    job = ci.ComfyInstallJob()
    job.start(folder, "cu128", False, kind="update")
    wait_done(job)
    assert job.status == "failed" and "git checkout" in (job.error or "")
    (folder / ".git").rmdir()
    job.start(folder, "cu128", False, kind="update")
    wait_done(job)
    assert job.status == "failed"  # bad archive
    assert (folder / "main.py").read_text() == "print('hi')" and (folder / "models/checkpoints/big.safetensors").is_file()


def test_repair_recreates_broken_venv_reinstalls_torch_and_requirements(tmp_path, monkeypatch):
    folder = populated_install(tmp_path)
    state = {"venv_ok": False, "torch_ok": False}
    calls: list = []

    def popen(argv, **kw):
        calls.append(argv)
        if argv[1:3] == ["-m", "venv"]:
            (Path(argv[3]) / BIN).mkdir(parents=True)
            (Path(argv[3]) / BIN / PY).write_text("")
            state["venv_ok"] = True
        elif "--force-reinstall" in argv:
            state["torch_ok"] = True
        return FakeProc(argv)

    monkeypatch.setattr(ci, "_popen", popen)
    monkeypatch.setattr(ci, "run_probe", fake_probe_factory(state))
    monkeypatch.setattr(ci, "load_settings", lambda: AppSettings())
    monkeypatch.setattr(ci, "start_comfyui", lambda f, s: "started")
    (folder / "venv" / BIN / "marker.txt").write_text("old broken venv")
    job = ci.ComfyInstallJob()
    job.start(folder, "cu128", False, kind="repair")
    wait_done(job)
    snap = job.snapshot()
    assert snap["status"] == "done" and snap["kind"] == "repair", snap
    assert not (folder / "venv" / BIN / "marker.txt").exists()  # the old venv was replaced
    flat = [" ".join(a) for a in calls]
    assert any("-m venv" in c for c in flat)
    assert any("--force-reinstall torch torchvision torchaudio" in c and "whl/cu128" in c for c in flat)
    assert any("-r" in c and "requirements.txt" in c for c in flat)
    assert (folder / "models/checkpoints/big.safetensors").read_text() == "WEIGHTS" and (folder / "custom_nodes/MyNode/node.py").is_file()
    assert ci.read_meta(folder)["torch_index"] == "cu128"


def test_repair_with_a_healthy_venv_only_reinstalls_requirements(tmp_path, monkeypatch):
    folder = populated_install(tmp_path)
    calls: list = []
    monkeypatch.setattr(ci, "_popen", lambda argv, **kw: calls.append(argv) or FakeProc(argv))
    monkeypatch.setattr(ci, "run_probe", fake_probe_factory({}))
    monkeypatch.setattr(ci, "load_settings", lambda: AppSettings())
    job = ci.ComfyInstallJob()
    job.start(folder, "", False, kind="repair")
    wait_done(job)
    assert job.status == "done"
    assert len(calls) == 1 and "-r" in calls[0]


def test_health_summary(tmp_path, monkeypatch):
    folder = populated_install(tmp_path)
    monkeypatch.setattr(ci, "run_probe", fake_probe_factory({"torch_ok": True}))
    ci._torch_cache.clear()
    ok = ci.health(folder, running=False)
    assert ok["ok"] and ok["main_py"] and ok["venv"] and ok["torch_importable"] is True and ok["torch_version"] == "2.11.0"
    monkeypatch.setattr(ci, "run_probe", fake_probe_factory({"torch_ok": False}))
    ci._torch_cache.clear()
    bad = ci.health(folder, running=False)
    assert not bad["ok"] and bad["torch_importable"] is False and "PyTorch" in bad["problems"][0]
    monkeypatch.setattr(ci, "run_probe", lambda argv, t: (-2, ""))  # a slow cold import is not a verdict
    ci._torch_cache.clear()
    assert ci.health(folder, running=False)["ok"]
    (folder / "main.py").unlink()
    assert not ci.health(folder, running=True)["ok"]


def test_status_route_reports_versions_update_and_health(tmp_path, monkeypatch):
    folder = populated_install(tmp_path, "0.46.0")
    ci.write_meta(folder, "0.46.0", "cu128")
    monkeypatch.delenv("OPENAUTEUR_COMFYUI_VERSION", raising=False)
    monkeypatch.setattr(ci, "find_installed", lambda s: folder)
    monkeypatch.setattr(ci, "reachable", lambda url, timeout=2.0: False)
    monkeypatch.setattr(ci, "run_probe", fake_probe_factory({}))
    ci._torch_cache.clear()
    data = TestClient(app).get("/api/setup/comfyui").json()
    assert data["installed_version"] == "v0.46.0" and data["pinned_version"] == ci.COMFYUI_PINNED_VERSION
    assert data["update_available"] is True and data["installed_torch_index"] == "cu128" and data["installed_at"]
    assert data["health"]["ok"] and data["health"]["running"] is False
    (folder / "comfyui_version.py").write_text(f'__version__ = "{ci.COMFYUI_PINNED_VERSION.lstrip("v")}"\n')
    assert TestClient(app).get("/api/setup/comfyui").json()["update_available"] is False


def test_update_and_repair_routes_are_click_only_and_safe(tmp_path, monkeypatch):
    c = TestClient(app)
    for route in ("update", "repair"):
        assert c.post(f"/api/setup/comfyui/{route}", json={}).status_code == 400  # no confirm, nothing starts
    folder = populated_install(tmp_path)
    started: list = []
    monkeypatch.setattr(ci.job, "start", lambda f, idx, after, kind="install": started.append((f, idx, after, kind)))
    monkeypatch.setattr(ci.job, "snapshot", lambda after=0: {"status": "running"})
    monkeypatch.setattr(ci, "find_installed", lambda s: None)
    monkeypatch.setattr(ci, "find_broken", lambda s: None)
    assert c.post("/api/setup/comfyui/update", json={"confirm": True}).status_code == 404
    monkeypatch.setattr(ci, "find_installed", lambda s: folder)
    monkeypatch.setattr(ci, "reachable", lambda url, timeout=2.0: True)
    monkeypatch.setattr(ci, "_started", None)
    assert c.post("/api/setup/comfyui/update", json={"confirm": True}).status_code == 409  # someone else's ComfyUI
    monkeypatch.setattr(ci, "reachable", lambda url, timeout=2.0: False)
    assert c.post("/api/setup/comfyui/update", json={"confirm": True, "torch_index": "nope"}).status_code == 400
    assert c.post("/api/setup/comfyui/update", json={"confirm": True}).status_code == 200
    assert c.post("/api/setup/comfyui/repair", json={"confirm": True}).status_code == 200
    assert [k[3] for k in started] == ["update", "repair"]


def test_repair_finds_a_folder_whose_venv_is_gone(tmp_path, monkeypatch):
    folder = tmp_path / "ComfyUI"
    (folder / "comfy").mkdir(parents=True)
    (folder / "main.py").write_text("x")
    assert ci.find_broken(AppSettings(comfyui_dir=str(folder))) == folder
    assert ci.find_installed(AppSettings(comfyui_dir=str(folder))) is None
