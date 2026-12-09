"""Local-only API guard (``api/security.py``) and installer staging checks (``installer/build.py``)."""

import shutil
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from api.security import LOOPBACK_HOSTS, check_request, host_name, origin_host
from main import app

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("value", "expected"),
    [("127.0.0.1:8000", "127.0.0.1"), ("LOCALHOST", "localhost"), ("[::1]:8000", "::1"), ("::1", "::1"),
     ("evil.example:8000", "evil.example"), ("", "")],
)
def test_host_name(value, expected):
    assert host_name(value) == expected


def test_origin_host():
    assert origin_host("http://localhost:5173") == "localhost"
    assert origin_host("http://[::1]:8000") == "::1"
    assert origin_host("null") is None
    assert origin_host("file:///C:/x.html") is None


def test_dns_rebinding_host_is_refused():
    assert check_request("http", "GET", {"host": "attacker.example:8000"}, LOOPBACK_HOSTS)[0] == 400
    assert check_request("http", "GET", {"host": "127.0.0.1:8000"}, LOOPBACK_HOSTS) is None
    assert check_request("http", "GET", {}, LOOPBACK_HOSTS)[0] == 400  # no Host at all


def test_cross_site_writes_and_websockets_are_refused():
    local = {"host": "127.0.0.1:8000"}
    evil = {**local, "origin": "https://evil.example"}
    assert check_request("http", "POST", evil, LOOPBACK_HOSTS)[0] == 403
    assert check_request("http", "PUT", {**local, "origin": "null"}, LOOPBACK_HOSTS)[0] == 403
    assert check_request("websocket", "GET", evil, LOOPBACK_HOSTS)[0] == 403
    assert check_request("http", "POST", {**local, "sec-fetch-site": "cross-site"}, LOOPBACK_HOSTS)[0] == 403
    # Reads are left to CORS (other origins can't read the response); the editor itself is allowed.
    assert check_request("http", "GET", evil, LOOPBACK_HOSTS) is None
    for origin in ("http://localhost:5173", "http://127.0.0.1:8000"):
        assert check_request("http", "POST", {**local, "origin": origin}, LOOPBACK_HOSTS) is None
        assert check_request("websocket", "GET", {**local, "origin": origin}, LOOPBACK_HOSTS) is None
    # Tools without a browser (MCP server, launcher, curl) send no Origin.
    assert check_request("http", "POST", local, LOOPBACK_HOSTS) is None


def test_app_enforces_the_guard():
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        assert c.get("/api/health").status_code == 200
        assert c.get("/api/health", headers={"host": "rebind.attacker.example"}).status_code == 400
        upload = c.post("/api/media/upload", headers={"origin": "https://evil.example"},
                        files={"file": ("a.wav", b"RIFF", "audio/wav")})
        assert upload.status_code == 403
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("/ws/progress", headers={"origin": "https://evil.example"}) as ws:
                ws.receive_text()


def _build():
    sys.path.insert(0, str(REPO / "installer"))
    try:
        import build  # noqa: PLC0415
    finally:
        sys.path.pop(0)
    return build


def test_stage_audit_flags_secrets_envs_and_source_maps(tmp_path):
    build = _build()
    (tmp_path / "backend" / ".venv").mkdir(parents=True)
    (tmp_path / "backend" / ".env").write_text("KEY=x")
    (tmp_path / "frontend" / "dist" / "assets").mkdir(parents=True)
    (tmp_path / "frontend" / "dist" / "assets" / "index.js.map").write_text("{}")
    (tmp_path / "engine" / "_internal" / "tests").mkdir(parents=True)  # PyInstaller runtime folders are fine
    (tmp_path / "engine" / "_internal" / "x.log").write_text("")
    (tmp_path / "OpenAuteur.exe").write_bytes(b"MZ")
    assert build.audit_stage(tmp_path) == ["backend/.env", "backend/.venv/", "frontend/dist/assets/index.js.map"]


def test_backend_ignore_drops_env_and_key_files(tmp_path):
    build = _build()
    src = tmp_path / "src"
    src.mkdir()
    for name in (".env", ".env.local", "cert.pem", "signing.pfx", "main.py"):
        (src / name).write_text("x")
    shutil.copytree(src, tmp_path / "out", ignore=build.BACKEND_IGNORE)
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["main.py"]


def test_frozen_launcher_is_not_packed_or_self_extracting(tmp_path):
    build = _build()
    cmd = build.freeze_command("OpenAuteur-engine", tmp_path / "v.txt")
    assert "--onedir" in cmd and "--noupx" in cmd and "--onefile" not in cmd
    assert "--uac-admin" not in cmd  # runs as the standard user
    resource = build.version_resource("1.2.3")
    assert "filevers=(1, 2, 3, 0)" in resource and "'ProductName', 'OpenAuteur'" in resource
    for name in ("OpenAuteur.iss", "OpenAuteur-desktop.iss"):
        assert "PrivilegesRequired=lowest" in (REPO / "installer" / name).read_text(encoding="utf-8")
