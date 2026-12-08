"""A11: GGUF chat models from Hugging Face, run by llama.cpp llama-server. No real downloads or processes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

import httpx
import pytest
from fastapi.testclient import TestClient

from api import showrunner
from core.binaries import ResolvedBinary
from main import app
from providers import gguf, llm_cli

REPO, FILE = "Qwen/Qwen3-8B-GGUF", "Qwen3-8B-Q4_K_M.gguf"
Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture()
def http(monkeypatch: pytest.MonkeyPatch) -> Callable[[Handler], list[httpx.Request]]:
    def install(handler: Handler) -> list[httpx.Request]:
        seen: list[httpx.Request] = []
        real = httpx.AsyncClient

        def record(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return handler(request)

        class MockClient(real):  # type: ignore[misc, valid-type]
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                kwargs["transport"] = httpx.MockTransport(record)
                super().__init__(*args, **kwargs)

        monkeypatch.setattr(httpx, "AsyncClient", MockClient)
        return seen

    return install


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setattr(showrunner.scheduler_bridge, "prewarm_audio", lambda plan, settings: None)
    monkeypatch.setattr(llm_cli, "which", lambda name: None)
    with TestClient(app) as c:
        original = c.get("/api/settings").json()
        c.put("/api/settings", json=dict(original, gguf_dir=str(tmp_path / "gguf"), llama_server_port=18081))
        yield c
        c.put("/api/settings", json=original)
    gguf.server.stop()


class FakeProc:
    def __init__(self, command: list[str], **kwargs: Any) -> None:
        self.command, self.kwargs = command, kwargs
        self.pid, self.returncode, self.terminated = 4242, None, False

    def poll(self) -> Any:
        return self.returncode

    def terminate(self) -> None:
        self.terminated, self.returncode = True, 0

    def wait(self, timeout: float = 0) -> int:
        return 0

    def kill(self) -> None:
        self.returncode = -9


# --------------------------------------------------------------------------- pure helpers
def test_names_urls_and_ollama_tags() -> None:
    assert gguf.download_url(REPO, FILE) == f"{gguf.HF_BASE}/{REPO}/resolve/main/{FILE}?download=true"
    assert gguf.ollama_tag(REPO, FILE) == "hf.co/Qwen/Qwen3-8B-GGUF:Q4_K_M"
    assert gguf.ollama_tag("Qwen/Qwen2.5-3B-Instruct-GGUF", "qwen2.5-3b-instruct-q4_k_m.gguf") == "hf.co/Qwen/Qwen2.5-3B-Instruct-GGUF:Q4_K_M"
    assert gguf.ollama_tag("a/b", "model-IQ4_XS.gguf") == "hf.co/a/b:IQ4_XS"
    assert gguf.ollama_tag("a/b", "model.Q8_0.gguf") == "hf.co/a/b:Q8_0"
    assert gguf.ollama_tag("a/b", "model.gguf") is None
    for repo, file in [("../etc", FILE), ("noslash", FILE), (REPO, "../x.gguf"), (REPO, "a/b.gguf"), (REPO, "model.bin"), ("a/..", FILE)]:
        with pytest.raises(gguf.GgufError):
            gguf.check_names(repo, file)
    for s in gguf.SUGGESTED:
        gguf.check_names(s.repo, s.file)
        assert gguf.ollama_tag(s.repo, s.file)


def test_parse_tree_skips_split_and_nested_files() -> None:
    entries = [
        {"type": "file", "path": "README.md", "size": 10},
        {"type": "file", "path": "Qwen3-8B-Q4_K_M.gguf", "size": 135, "lfs": {"size": 5_027_783_488}},
        {"type": "file", "path": "big-Q8_0-00001-of-00002.gguf", "size": 1},
        {"type": "file", "path": "sub/x.gguf", "size": 1},
        {"type": "directory", "path": "y.gguf"},
    ]
    assert gguf.parse_tree(entries) == [{"file": "Qwen3-8B-Q4_K_M.gguf", "size_gb": 4.68, "quant": "Q4_K_M"}]
    assert gguf.parse_tree({"error": "x"}) == []


def test_server_command_is_an_argument_list() -> None:
    cmd = gguf.server_command("/opt/llama-server", Path("/m/a.gguf"), 8081, "a")
    assert cmd[:3] == ["/opt/llama-server", "-m", str(Path("/m/a.gguf"))]
    assert cmd[cmd.index("--host") + 1] == "127.0.0.1" and cmd[cmd.index("--port") + 1] == "8081"
    assert all(isinstance(x, str) for x in cmd)


def test_install_help_marks_mac_untested(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gguf.platform, "system", lambda: "Darwin")
    help_ = gguf.install_help()
    assert help_["untested"] and "Untested on Mac" in help_["note"] and help_["command"] == "brew install llama.cpp"
    assert all(p.as_posix().startswith(("/opt/homebrew", "/usr/local")) for p in gguf.standard_llama_server_paths())
    monkeypatch.setattr(gguf.platform, "system", lambda: "Windows")
    assert gguf.install_help()["command"] == "winget install llama.cpp" and not gguf.install_help()["untested"]


# --------------------------------------------------------------------------- routes
def test_status_lists_downloads_and_missing_server(client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(gguf, "resolve_llama_server", lambda settings: ResolvedBinary())
    folder = tmp_path / "gguf" / "Qwen__Qwen3-8B-GGUF"
    folder.mkdir(parents=True)
    (folder / FILE).write_bytes(b"GGUF")
    data = client.get("/api/ai/gguf").json()
    assert data["llama_server"]["found"] is False and data["install_help"]["url"].startswith("https://github.com/ggml-org/llama.cpp")
    assert data["downloaded"][0]["repo"] == REPO and data["downloaded"][0]["file"] == FILE
    assert data["suggested"] and data["server"]["running"] is False and data["port"] == 18081


def test_list_repo_files(client: TestClient, http: Callable[[Handler], list[httpx.Request]]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/api/models/{REPO}/tree/main":
            return httpx.Response(200, json=[{"type": "file", "path": FILE, "size": 1, "lfs": {"size": 1024**3}}])
        return httpx.Response(404)

    http(handler)
    data = client.get("/api/ai/gguf/files", params={"repo": REPO}).json()
    assert data["files"] == [{"file": FILE, "size_gb": 1.0, "quant": "Q4_K_M"}]
    assert data["ollama_tags"][FILE] == "hf.co/Qwen/Qwen3-8B-GGUF:Q4_K_M"
    assert client.get("/api/ai/gguf/files", params={"repo": "nobody/none"}).status_code == 404
    assert client.get("/api/ai/gguf/files", params={"repo": "../x"}).status_code == 400


def test_download_streams_progress_and_saves(client: TestClient, http: Callable[[Handler], list[httpx.Request]], tmp_path: Path) -> None:
    payload = b"G" * (3 * 1024 * 1024 + 5)
    seen = http(lambda r: httpx.Response(200, content=payload, headers={"content-length": str(len(payload))}))
    res = client.post("/api/ai/gguf/download", json={"repo": REPO, "file": FILE})
    lines = [json.loads(x) for x in res.text.splitlines()]
    assert lines[-1]["done"] and lines[-1]["status"] == "success" and lines[-1]["percent"] == 100.0
    assert any(0 < (x.get("percent") or 0) < 100 for x in lines[:-1])
    target = tmp_path / "gguf" / "Qwen__Qwen3-8B-GGUF" / FILE
    assert target.read_bytes() == payload and not target.with_name(FILE + ".part").exists()
    assert str(seen[0].url).endswith(f"/{REPO}/resolve/main/{FILE}?download=true")
    again = [json.loads(x) for x in client.post("/api/ai/gguf/download", json={"repo": REPO, "file": FILE}).text.splitlines()]
    assert again == [{"status": "already downloaded", "done": True, "path": target.as_posix()}]
    assert len(seen) == 1


def test_download_errors_leave_no_partial_file(client: TestClient, http: Callable[[Handler], list[httpx.Request]], tmp_path: Path) -> None:
    assert client.post("/api/ai/gguf/download", json={"repo": REPO, "file": "../../evil.gguf"}).status_code == 400
    mode = {"status": 404}

    def handler(request: httpx.Request) -> httpx.Response:
        if mode["status"] == 0:
            raise httpx.ConnectError("refused", request=request)
        if mode["status"] == 206:  # server says 10 bytes but sends 4
            return httpx.Response(200, content=b"GGUF", headers={"content-length": "10"})
        return httpx.Response(mode["status"])

    http(handler)
    lines = [json.loads(x) for x in client.post("/api/ai/gguf/download", json={"repo": REPO, "file": FILE}).text.splitlines()]
    assert "HTTP 404" in lines[0]["error"]
    mode["status"] = 0
    lines = [json.loads(x) for x in client.post("/api/ai/gguf/download", json={"repo": REPO, "file": FILE}).text.splitlines()]
    assert "Download failed" in lines[0]["error"]
    folder = tmp_path / "gguf" / "Qwen__Qwen3-8B-GGUF"
    assert not list(folder.glob("*")) if folder.exists() else True


def test_start_and_stop_llama_server(client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    started: list[FakeProc] = []

    def fake_popen(command: list[str], **kwargs: Any) -> FakeProc:
        assert "shell" not in kwargs
        started.append(FakeProc(command, **kwargs))
        return started[-1]

    monkeypatch.setattr(gguf.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(gguf, "resolve_llama_server", lambda settings: ResolvedBinary("/usr/bin/llama-server", "path"))
    assert client.post("/api/ai/gguf/start", json={"repo": REPO, "file": FILE}).status_code == 404  # not downloaded
    folder = tmp_path / "gguf" / "Qwen__Qwen3-8B-GGUF"
    folder.mkdir(parents=True)
    (folder / FILE).write_bytes(b"GGUF")

    data = client.post("/api/ai/gguf/start", json={"repo": REPO, "file": FILE}).json()
    assert data["server"]["running"] and data["model"] == "Qwen3-8B-Q4_K_M"
    assert data["openai_compat_url"] == "http://127.0.0.1:18081/v1"
    assert started[0].command[0] == "/usr/bin/llama-server" and "--alias" in started[0].command
    settings = client.get("/api/settings").json()
    assert settings["openai_compat_url"] == "http://127.0.0.1:18081/v1" and settings["llm_models"]["openai_compat"] == "Qwen3-8B-Q4_K_M"

    stopped = client.post("/api/ai/gguf/stop").json()
    assert stopped["stopped"] and started[0].terminated
    assert client.post("/api/ai/gguf/stop").json()["stopped"] is False


def test_start_without_llama_server_explains(client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(gguf, "resolve_llama_server", lambda settings: ResolvedBinary())
    folder = tmp_path / "gguf" / "Qwen__Qwen3-8B-GGUF"
    folder.mkdir(parents=True)
    (folder / FILE).write_bytes(b"GGUF")
    res = client.post("/api/ai/gguf/start", json={"repo": REPO, "file": FILE})
    assert res.status_code == 409 and "isn't installed" in res.json()["detail"]


def test_start_reports_an_immediate_crash(client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def crashing(command: list[str], **kwargs: Any) -> FakeProc:
        proc = FakeProc(command, **kwargs)
        proc.returncode = 1
        return proc

    monkeypatch.setattr(gguf.subprocess, "Popen", crashing)
    monkeypatch.setattr(gguf, "resolve_llama_server", lambda settings: ResolvedBinary("/usr/bin/llama-server", "path"))
    folder = tmp_path / "gguf" / "Qwen__Qwen3-8B-GGUF"
    folder.mkdir(parents=True)
    (folder / FILE).write_bytes(b"GGUF")
    (folder / "llama-server.log").write_text("error: port in use", encoding="utf-8")
    res = client.post("/api/ai/gguf/start", json={"repo": REPO, "file": FILE})
    assert res.status_code == 500 and "stopped right away" in res.json()["detail"]
