"""``GET /api/updates``: is a newer OpenAuteur release on GitHub? (Prompt B13 part 5)

Asks ``api.github.com`` for the latest release of ``labjankiness/OpenAuteur`` (short timeout, cached for
~6 h, quiet when offline) and compares its tag with ``version.APP_VERSION``. It only *reports*: nothing is
downloaded or installed here. The UI links to the release page, or offers the installer asset as a plain
click-only download link. Opt out with the ``check_updates`` setting (then no request is made at all).
"""

from __future__ import annotations

import re
import sys
import threading
import time
from typing import Any, Optional
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter

from version import APP_VERSION

from .settings_store import load_settings

router = APIRouter(prefix="/api/updates", tags=["updates"])

REPO = "labjankiness/OpenAuteur"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
TIMEOUT_SEC = 4.0
CACHE_TTL_SEC = 6 * 3600.0
FAILURE_TTL_SEC = 15 * 60.0  # offline: don't retry on every Settings open, but sooner than a good answer expires
MAX_NOTES_CHARS = 4000
_TRUSTED_HOSTS = ("github.com", "githubusercontent.com")
IN_APP_INSTALL = sys.platform == "win32"  # the in-app updater runs the Windows installer; other systems get links

_SEMVER = re.compile(r"^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")

# (fetched_at monotonic seconds, ttl, payload) of the last GitHub answer or failure.
_cache: Optional[tuple[float, float, dict[str, Any]]] = None
_lock = threading.Lock()


def parse_version(text: str) -> Optional[tuple[tuple[int, int, int], tuple[Any, ...]]]:
    """``v1.2.3-beta.1`` -> ``((1, 2, 3), prerelease identifiers)``; ``None`` if it isn't a version."""
    match = _SEMVER.match((text or "").strip())
    if not match:
        return None
    major, minor, patch, pre = match.groups()
    ident = tuple(int(p) if p.isdigit() else p for p in pre.split(".")) if pre else ()
    return (int(major), int(minor or 0), int(patch or 0)), ident


def _pre_key(ident: tuple[Any, ...]) -> tuple[Any, ...]:
    # semver: numeric identifiers sort below alphanumeric ones; a longer set wins when the prefix is equal
    return tuple((0, i, "") if isinstance(i, int) else (1, 0, i) for i in ident)


def compare_versions(a: str, b: str) -> Optional[int]:
    """-1 / 0 / 1 like ``cmp(a, b)`` by semver (a release beats its own pre-release); ``None`` if unparseable."""
    pa, pb = parse_version(a), parse_version(b)
    if pa is None or pb is None:
        return None
    if pa[0] != pb[0]:
        return -1 if pa[0] < pb[0] else 1
    if pa[1] == pb[1]:
        return 0
    if not pa[1]:
        return 1
    if not pb[1]:
        return -1
    ka, kb = _pre_key(pa[1]), _pre_key(pb[1])
    return -1 if ka < kb else 1


def is_newer(latest: str, current: str) -> bool:
    return compare_versions(latest, current) == 1


def _trusted_url(url: Any) -> Optional[str]:
    """Only https links on GitHub are passed on to the UI (the response comes from the network)."""
    if not isinstance(url, str):
        return None
    parts = urlparse(url)
    host = (parts.hostname or "").lower()
    if parts.scheme == "https" and any(host == h or host.endswith("." + h) for h in _TRUSTED_HOSTS):
        return url
    return None


_VERSIONED_SETUP = re.compile(r"^OpenAuteur-Setup-\d+\.\d+\.\d+\.exe$")


def pick_installer(assets: Any) -> Optional[dict[str, str]]:
    """The Windows installer among a release's assets: its name, download link and (when published) the link of
    its ``.sha256`` file. The versioned ``OpenAuteur-Setup-<v>.exe`` wins: its checksum file names that exact file."""
    if not isinstance(assets, list):
        return None
    named = {str(a.get("name", "")): a for a in assets if isinstance(a, dict)}
    exes = [n for n in named if n.lower().endswith(".exe")]
    exes.sort(key=lambda n: 0 if _VERSIONED_SETUP.match(n) else 1 if "setup" in n.lower() else 2)
    for name in exes:
        url = _trusted_url(named[name].get("browser_download_url"))
        if url:
            sha = named.get(name + ".sha256")
            return {"name": name, "url": url, "sha256_url": (_trusted_url(sha.get("browser_download_url")) if sha else None) or ""}
    return None


def pick_mac_asset(assets: Any) -> Optional[str]:
    """Download link of the macOS disk image (``OpenAuteur-<v>-arm64.dmg``, else the fixed-name copy)."""
    if not isinstance(assets, list):
        return None
    dmgs = [a for a in assets if isinstance(a, dict) and str(a.get("name", "")).lower().endswith(".dmg")]
    dmgs.sort(key=lambda a: 0 if re.search(r"\d+\.\d+\.\d+", str(a.get("name", ""))) else 1)
    for asset in dmgs:
        url = _trusted_url(asset.get("browser_download_url"))
        if url:
            return url
    return None


def pick_installer_asset(assets: Any, platform: str = sys.platform) -> Optional[str]:
    """Download link of this platform's installer (Windows ``OpenAuteur-Setup-<v>.exe``, macOS the ``.dmg``)."""
    if platform == "darwin":
        return pick_mac_asset(assets)
    found = pick_installer(assets)
    return found["url"] if found else None


def _result(latest: Optional[str], release: Optional[dict[str, Any]], error: Optional[str]) -> dict[str, Any]:
    release = release or {}
    notes = release.get("body")
    return {
        "latest": latest,
        "release_url": _trusted_url(release.get("html_url")) or RELEASES_PAGE,
        "installer_asset_url": pick_installer_asset(release.get("assets")),
        # In-app install is Windows-only for now; macOS gets the .dmg link instead.
        "installer": pick_installer(release.get("assets")) if IN_APP_INSTALL else None,
        "notes": notes[:MAX_NOTES_CHARS] if isinstance(notes, str) and notes.strip() else None,
        "error": error,
    }


def fetch_latest() -> dict[str, Any]:
    """One request to GitHub; never raises (offline, rate limit and bad answers become ``error``)."""
    try:
        response = httpx.get(LATEST_URL, timeout=TIMEOUT_SEC, follow_redirects=True,
                             headers={"Accept": "application/vnd.github+json", "User-Agent": "OpenAuteur-update-check"})
        if response.status_code == 404:  # no release published yet
            return _result(None, None, None)
        response.raise_for_status()
        release = response.json()
        tag = release.get("tag_name") if isinstance(release, dict) else None
        if not isinstance(tag, str) or parse_version(tag) is None:
            return _result(None, None, "GitHub's latest release has no usable version tag.")
        return _result(tag.lstrip("vV"), release, None)
    except (httpx.HTTPError, ValueError) as exc:
        return _result(None, None, f"Couldn't reach GitHub: {type(exc).__name__}")


def latest_release(force: bool = False) -> dict[str, Any]:
    global _cache
    with _lock:
        now = time.monotonic()
        if not force and _cache and now - _cache[0] < _cache[1]:
            return _cache[2]
    fetched = fetch_latest()
    with _lock:
        if fetched["error"] and _cache and _cache[2]["latest"]:
            fetched = {**_cache[2], "error": fetched["error"]}  # keep the last good answer while offline
        _cache = (time.monotonic(), FAILURE_TTL_SEC if fetched["error"] else CACHE_TTL_SEC, fetched)
        return fetched


def clear_cache() -> None:
    global _cache
    with _lock:
        _cache = None


def build_response(force: bool = False, enabled: bool = True) -> dict[str, Any]:
    base: dict[str, Any] = {"current": APP_VERSION, "latest": None, "update_available": False, "checked": False,
                            "enabled": enabled, "release_url": RELEASES_PAGE, "installer_asset_url": None,
                            "notes": None, "error": None}
    if not enabled:
        return base
    found = latest_release(force)
    latest = found["latest"]
    return {**base, **found, "checked": latest is not None,
            "update_available": bool(latest) and is_newer(latest, APP_VERSION)}


@router.get("")
def check_updates(force: bool = False) -> dict[str, Any]:
    """``force=true`` ("Check now") skips the cache; ``check_updates: false`` in settings makes no request."""
    return build_response(force=force, enabled=bool(getattr(load_settings(), "check_updates", True)))
