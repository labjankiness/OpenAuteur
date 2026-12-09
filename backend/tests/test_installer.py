"""The Windows installer pieces: ``installer/bootstrap.py`` (OpenAuteur.exe), ``installer/build.py`` and
the launcher's built-editor mode."""

import json
import shutil
import sys

from fastapi.testclient import TestClient

from conftest import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "installer"))
import bootstrap  # noqa: E402
import build  # noqa: E402
import launch  # noqa: E402


def test_python_versions_are_checked():
    assert bootstrap.parse_version("3.12\n") == (3, 12)
    assert bootstrap.version_ok((3, 12)) and bootstrap.version_ok((3, 10))
    assert not bootstrap.version_ok((3, 9)) and not bootstrap.version_ok((3, 14)) and not bootstrap.version_ok(None)
    versions = {"old": (3, 9), "new": (3, 14), "good": (3, 11)}
    assert bootstrap.find_python([["old"], ["new"], ["good"]], lambda c: versions[c[0]]) == ["good"]
    assert bootstrap.find_python([["old"]], lambda c: versions[c[0]]) is None


def test_requirements_are_reinstalled_only_when_they_change(tmp_path):
    venv, req = tmp_path / ".venv", tmp_path / "requirements.txt"
    venv.mkdir()
    req.write_text("fastapi\n")
    assert bootstrap.needs_install(venv, req)
    (venv / bootstrap.READY_MARKER).write_text(bootstrap.requirements_hash(req))
    assert not bootstrap.needs_install(venv, req)
    req.write_text("fastapi\nhttpx\n")  # an app update added a package
    assert bootstrap.needs_install(venv, req)


def test_missing_python_is_explained_when_the_user_declines(tmp_path, monkeypatch):
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "requirements.txt").write_text("")
    monkeypatch.setattr(bootstrap, "find_python", lambda *a, **k: None)
    monkeypatch.setattr(bootstrap, "ask", lambda q: False)
    monkeypatch.setattr(bootstrap.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("nothing may run")))
    monkeypatch.setattr(bootstrap, "app_root", lambda: tmp_path)
    assert bootstrap.main([]) == 1


def test_stage_never_ships_venvs_settings_or_projects(tmp_path):
    src = tmp_path / "backend"
    for rel in ("main.py", "api/routes.py", ".venv/x.py", "projects/p/timeline.json", "settings.json",
                "tests/test_x.py", "api/__pycache__/r.pyc", "gguf_models/m.gguf"):
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text("x")
    out = tmp_path / "stage"
    shutil.copytree(src, out, ignore=build.BACKEND_IGNORE)
    shipped = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    assert shipped == ["api/routes.py", "main.py"]


def test_launcher_uses_the_built_editor_without_node(tmp_path):
    assert not launch.has_built_editor(tmp_path)
    (tmp_path / "frontend" / "dist").mkdir(parents=True)
    (tmp_path / "frontend" / "dist" / "index.html").write_text("<html></html>")
    assert launch.has_built_editor(tmp_path) and not launch.has_dev_frontend(tmp_path)


def test_comfyui_folder_comes_from_settings(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAUTEUR_SETTINGS", raising=False)  # the test suite points it at a scratch file
    assert launch.settings_comfyui_dir(tmp_path) is None
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "settings.json").write_text(json.dumps({"comfyui_dir": "R:/AI/ComfyUI"}))
    assert launch.settings_comfyui_dir(tmp_path) == "R:/AI/ComfyUI"
    (tmp_path / "backend" / "settings.json").write_text(json.dumps({"comfyui_dir": "  "}))
    assert launch.settings_comfyui_dir(tmp_path) is None


def test_backend_serves_the_built_editor_without_hiding_the_api():
    from main import app

    with TestClient(app) as client:
        assert client.get("/api/health").json() == {"status": "ok"}
        if (REPO_ROOT / "frontend" / "dist" / "index.html").is_file():
            page = client.get("/")
            assert page.status_code == 200 and "<div id=\"root\"" in page.text


def test_desktop_app_keeps_the_python_environment_and_settings_in_user_data(tmp_path, monkeypatch):
    venv = tmp_path / "python-env"
    exe = venv / "Scripts" / "python.exe"
    exe.parent.mkdir(parents=True)
    exe.touch()
    monkeypatch.setenv("OPENAUTEUR_VENV", str(venv))
    assert launch.backend_python(tmp_path / "install") == exe
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"comfyui_dir": "D:/ComfyUI"}))
    monkeypatch.setenv("OPENAUTEUR_SETTINGS", str(settings))
    assert launch.settings_comfyui_dir(tmp_path / "install") == "D:/ComfyUI"
    monkeypatch.setenv("OPENAUTEUR_VENV", str(tmp_path / "missing"))
    try:
        launch.backend_python(tmp_path)
    except launch.LaunchError as exc:
        assert "OPENAUTEUR_VENV" in str(exc)
    else:
        raise AssertionError("a missing OPENAUTEUR_VENV must be reported")
