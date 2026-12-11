"""Update check (B13 part 5): semver compare, quiet offline failure, cache, opt-out, single version source."""

import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from api import updates
from conftest import REPO_ROOT
from main import app
from version import APP_VERSION

client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh_cache():
    updates.clear_cache()
    yield
    updates.clear_cache()


def release(tag="v9.0.0", **extra):
    return {
        "tag_name": tag, "html_url": f"https://github.com/labjankiness/OpenAuteur/releases/tag/{tag}",
        "body": "What's new", "assets": [
            {"name": "OpenAuteur-Setup-9.0.0.exe", "browser_download_url": "https://github.com/labjankiness/OpenAuteur/releases/download/v9.0.0/OpenAuteur-Setup-9.0.0.exe"},
            {"name": "notes.txt", "browser_download_url": "https://github.com/x/notes.txt"},
        ], **extra,
    }


def mock_github(monkeypatch, handler):
    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return handler(httpx.Request("GET", url))

    monkeypatch.setattr(updates.httpx, "get", fake_get)
    return calls


def ok(payload, status=200):
    return lambda request: httpx.Response(status, json=payload, request=request)


def test_semver_comparison():
    cmp = updates.compare_versions
    assert cmp("0.10.0", "0.9.9") == 1 and cmp("1.0.0", "1.0.0") == 0 and cmp("v1.2", "1.2.0") == 0
    assert cmp("0.2.0", "0.10.0") == -1  # numeric, not lexical
    assert cmp("1.0.0", "1.0.0-rc.1") == 1 and cmp("1.0.0-rc.1", "1.0.0") == -1
    assert cmp("1.0.0-alpha.2", "1.0.0-alpha.10") == -1 and cmp("1.0.0-alpha", "1.0.0-alpha.1") == -1
    assert cmp("1.0.0-1", "1.0.0-alpha") == -1
    assert cmp("1.0.0+build5", "1.0.0") == 0
    assert cmp("nightly", "1.0.0") is None and cmp("", "1.0.0") is None
    assert updates.is_newer("0.3.0", "0.2.0") and not updates.is_newer("0.2.0", "0.2.0") and not updates.is_newer("junk", "0.2.0")


def test_reports_a_newer_release_with_links_only(monkeypatch):
    calls = mock_github(monkeypatch, ok(release("v9.0.0")))
    body = client.get("/api/updates").json()
    assert body["current"] == APP_VERSION and body["latest"] == "9.0.0" and body["update_available"] is True
    assert body["release_url"].endswith("/releases/tag/v9.0.0")
    assert body["installer_asset_url"].endswith("OpenAuteur-Setup-9.0.0.exe")
    assert body["notes"] == "What's new" and body["error"] is None
    assert len(calls) == 1 and calls[0][0] == updates.LATEST_URL and calls[0][1]["timeout"] <= 5


def test_same_or_older_release_is_not_an_update(monkeypatch):
    mock_github(monkeypatch, ok(release(f"v{APP_VERSION}")))
    assert client.get("/api/updates").json()["update_available"] is False
    updates.clear_cache()
    mock_github(monkeypatch, ok(release("v0.0.1")))
    assert client.get("/api/updates").json()["update_available"] is False


def test_offline_fails_quietly(monkeypatch):
    def boom(request):
        raise httpx.ConnectError("no network", request=request)

    mock_github(monkeypatch, boom)
    response = client.get("/api/updates")
    body = response.json()
    assert response.status_code == 200
    assert body["update_available"] is False and body["latest"] is None and body["checked"] is False
    assert body["current"] == APP_VERSION and body["error"] and body["release_url"] == updates.RELEASES_PAGE


def test_rate_limit_bad_json_and_missing_release_do_not_raise(monkeypatch):
    for handler in (ok({"message": "rate limited"}, 403), lambda r: httpx.Response(200, content=b"<html>", request=r),
                    ok({"tag_name": "nightly"}), ok({}, 404)):
        updates.clear_cache()
        mock_github(monkeypatch, handler)
        body = client.get("/api/updates").json()
        assert body["update_available"] is False and body["latest"] is None


def test_answers_are_cached_and_force_bypasses(monkeypatch):
    calls = mock_github(monkeypatch, ok(release()))
    client.get("/api/updates")
    client.get("/api/updates")
    assert len(calls) == 1
    client.get("/api/updates?force=true")
    assert len(calls) == 2
    clock = [updates.time.monotonic()]
    monkeypatch.setattr(updates.time, "monotonic", lambda: clock[0] + updates.CACHE_TTL_SEC + 1)
    client.get("/api/updates")
    assert len(calls) == 3  # expired after ~6 h


def test_failures_are_cached_briefly_and_keep_the_last_good_answer(monkeypatch):
    calls = mock_github(monkeypatch, ok(release()))
    client.get("/api/updates")

    def boom(request):
        raise httpx.ReadTimeout("slow", request=request)

    mock_github(monkeypatch, boom)
    body = client.get("/api/updates?force=true").json()
    assert body["latest"] == "9.0.0" and body["update_available"] is True and body["error"]  # stale but still shown
    failing = mock_github(monkeypatch, boom)
    client.get("/api/updates")
    assert failing == []  # the failure is cached, no hammering while offline
    assert len(calls) == 1


def test_opt_out_makes_no_request(monkeypatch):
    calls = mock_github(monkeypatch, ok(release()))
    from api.settings_store import load_settings, save_settings
    current = load_settings()
    try:
        save_settings(current.model_copy(update={"check_updates": False}))
        body = client.get("/api/updates").json()
        assert body["enabled"] is False and body["update_available"] is False and calls == []
    finally:
        save_settings(current)


def test_untrusted_links_from_the_network_are_dropped(monkeypatch):
    evil = release("v9.0.0")
    evil["html_url"] = "https://evil.example/phish"
    evil["assets"] = [{"name": "OpenAuteur-Setup.exe", "browser_download_url": "http://github.com/a.exe"},
                      {"name": "x.exe", "browser_download_url": "https://github.com.evil.example/x.exe"}]
    mock_github(monkeypatch, ok(evil))
    body = client.get("/api/updates").json()
    assert body["release_url"] == updates.RELEASES_PAGE and body["installer_asset_url"] is None


def test_notes_are_truncated(monkeypatch):
    mock_github(monkeypatch, ok({**release(), "body": "x" * 10000}))
    assert len(client.get("/api/updates").json()["notes"]) == updates.MAX_NOTES_CHARS


def test_version_has_one_source_of_truth():
    assert updates.parse_version(APP_VERSION) is not None
    desktop = json.loads((REPO_ROOT / "desktop" / "package.json").read_text(encoding="utf-8"))
    assert desktop["version"] == APP_VERSION
    assert app.version == APP_VERSION
    import sys
    sys.path.insert(0, str(REPO_ROOT / "installer"))
    import build
    assert build.app_version() == APP_VERSION
    example = json.loads((REPO_ROOT / "shared" / "settings.example.json").read_text(encoding="utf-8"))
    assert example["check_updates"] is True
    assert re.fullmatch(r"\d+\.\d+\.\d+", APP_VERSION)
