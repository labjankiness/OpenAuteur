import hashlib
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from api import update_install, updates
from main import app

DATA = b"fake installer bytes" * 1000
SHA = hashlib.sha256(DATA).hexdigest()
RELEASE = {
    "tag_name": "v9.9.9", "html_url": "https://github.com/labjankiness/OpenAuteur/releases/tag/v9.9.9", "body": "notes",
    "assets": [
        {"name": "OpenAuteur-Setup.exe", "browser_download_url": "https://github.com/x/OpenAuteur-Setup.exe"},
        {"name": "OpenAuteur-Setup-9.9.9.exe", "browser_download_url": "https://github.com/x/OpenAuteur-Setup-9.9.9.exe"},
        {"name": "OpenAuteur-Setup-9.9.9.exe.sha256", "browser_download_url": "https://github.com/x/OpenAuteur-Setup-9.9.9.exe.sha256"},
    ],
}


def fake_client(sha_text: str):
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith(".sha256"):
            return httpx.Response(200, text=sha_text)
        return httpx.Response(200, content=DATA, headers={"content-length": str(len(DATA))})

    real = httpx.Client
    return lambda **kw: real(transport=httpx.MockTransport(handler), **kw)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAUTEUR_UPDATES_DIR", str(tmp_path / "updates"))
    monkeypatch.setattr(updates, "IN_APP_INSTALL", True)
    updates.clear_cache()
    monkeypatch.setattr(updates, "fetch_latest", lambda: updates._result("9.9.9", RELEASE, None))
    update_install.job.reset()
    yield tmp_path
    updates.clear_cache()
    update_install.job.reset()


def wait_done():
    for _ in range(100):
        snap = update_install.job.snapshot()
        if snap["state"] != "running":
            return snap
        time.sleep(0.05)
    raise AssertionError("download did not finish")


def test_picks_the_versioned_installer_and_its_checksum():
    found = updates.pick_installer(RELEASE["assets"])
    assert found["name"] == "OpenAuteur-Setup-9.9.9.exe" and found["sha256_url"].endswith(".exe.sha256")


def test_needs_confirmation(env):
    assert TestClient(app).post("/api/updates/download", json={}).status_code == 400


def test_downloads_verifies_and_leaves_a_sidecar(env, monkeypatch):
    monkeypatch.setattr(update_install.httpx, "Client", fake_client(f"{SHA}  OpenAuteur-Setup-9.9.9.exe"))
    c = TestClient(app)
    assert c.post("/api/updates/download", json={"confirm": True}).status_code == 200
    snap = wait_done()
    assert snap["state"] == "ready" and snap["version"] == "9.9.9"
    exe = env / "updates" / "OpenAuteur-Setup-9.9.9.exe"
    assert exe.read_bytes() == DATA and (env / "updates" / (exe.name + ".sha256")).read_text().strip() == SHA
    assert c.get("/api/updates/download").json()["state"] == "ready"


def test_bad_checksum_is_discarded(env, monkeypatch):
    monkeypatch.setattr(update_install.httpx, "Client", fake_client("0" * 64))
    TestClient(app).post("/api/updates/download", json={"confirm": True})
    snap = wait_done()
    assert snap["state"] == "failed" and "checksum" in snap["error"]
    assert not list((env / "updates").glob("*.exe"))


def test_no_checksum_file_means_no_update(env, monkeypatch):
    no_sha = {**RELEASE, "assets": [a for a in RELEASE["assets"] if not a["name"].endswith(".sha256")]}
    monkeypatch.setattr(updates, "fetch_latest", lambda: updates._result("9.9.9", no_sha, None))
    updates.clear_cache()
    monkeypatch.setattr(update_install.httpx, "Client", fake_client(SHA))
    TestClient(app).post("/api/updates/download", json={"confirm": True})
    assert wait_done()["state"] == "failed"


def test_nothing_to_download_when_up_to_date(env, monkeypatch):
    monkeypatch.setattr(updates, "fetch_latest", lambda: updates._result("0.0.1", {**RELEASE, "tag_name": "v0.0.1"}, None))
    updates.clear_cache()
    assert TestClient(app).post("/api/updates/download", json={"confirm": True}).status_code == 409


def test_mac_gets_the_dmg_link_and_no_in_app_install():
    assets = RELEASE["assets"] + [
        {"name": "OpenAuteur-mac.dmg", "browser_download_url": "https://github.com/x/OpenAuteur-mac.dmg"},
        {"name": "OpenAuteur-9.9.9-arm64.dmg", "browser_download_url": "https://github.com/x/OpenAuteur-9.9.9-arm64.dmg"},
    ]
    assert updates.pick_installer_asset(assets, "darwin").endswith("OpenAuteur-9.9.9-arm64.dmg")
    assert updates.pick_installer_asset(assets, "win32").endswith("OpenAuteur-Setup-9.9.9.exe")
