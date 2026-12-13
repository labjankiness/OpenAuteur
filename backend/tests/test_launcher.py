"""The double-click launcher (``launch.py`` at the repository root)."""

import socket
import sys

import pytest

from conftest import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT))
import launch  # noqa: E402


def _fake_venv(folder):
    exe = folder / "Scripts" / "python.exe"
    exe.parent.mkdir(parents=True)
    exe.touch()
    return exe


def test_backend_python_is_found_from_a_worktree(tmp_path):
    exe = _fake_venv(tmp_path / "backend" / ".venv")
    assert launch.backend_python(tmp_path / ".claude" / "worktrees" / "x") == exe


def test_commands_are_argument_lists_and_missing_packages_are_explained(tmp_path):
    command = launch.backend_command(tmp_path, tmp_path / "python", 8000)
    assert command[1:4] == ["-m", "uvicorn", "main:app"] and str(tmp_path / "backend") == command[-1]
    with pytest.raises(launch.LaunchError, match="npm ci"):
        launch.frontend_command(tmp_path, "node", 5173)
    with pytest.raises(launch.LaunchError, match="not a ComfyUI folder"):
        launch.comfyui_command(tmp_path)


def test_comfyui_uses_sage_attention_only_when_installed(tmp_path):
    _fake_venv(tmp_path / "venv")
    (tmp_path / "main.py").touch()
    assert "--use-sage-attention" not in launch.comfyui_command(tmp_path)
    assert "--disable-auto-launch" in launch.comfyui_command(tmp_path)  # the app never opens ComfyUI's own UI
    (tmp_path / "venv" / "Lib" / "site-packages" / "sageattention").mkdir(parents=True)
    assert launch.comfyui_command(tmp_path)[-1] == "--use-sage-attention"


def test_busy_port_stops_the_launch(monkeypatch, capsys):
    monkeypatch.setattr(launch, "responds", lambda url: True)  # Ollama and ComfyUI count as running
    monkeypatch.setattr(launch.shutil, "which", lambda name: name)
    monkeypatch.setattr(launch, "has_built_editor", lambda root: True)  # no frontend/dist needed (CI)
    monkeypatch.setattr(launch, "frontend_command", lambda root, node, port: [node])  # no frontend/node_modules needed (CI)
    monkeypatch.setattr(launch.subprocess, "Popen", lambda *a, **k: pytest.fail("nothing should start"))
    with socket.socket() as busy:
        busy.bind((launch.HOST, 0))
        busy.listen()
        assert launch.main(["--backend-port", str(busy.getsockname()[1]), "--no-browser"]) == 1
    assert "already in use" in capsys.readouterr().err
