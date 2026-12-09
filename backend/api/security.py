"""Keep the local API local: block DNS-rebinding and cross-site requests from web pages.

The backend has no login: it trusts whoever can reach it, which ``launch.py`` limits to this machine
(``--host 127.0.0.1``). A web page the user visits can still reach ``127.0.0.1`` through the browser, so:

* **Host check (DNS rebinding):** a hostile domain that re-resolves to 127.0.0.1 would make the browser treat
  this API as same-origin and read every response. Requests must therefore name a loopback host
  (``localhost``, ``127.0.0.1``, ``[::1]``, any port); others get ``400``.
* **Origin check (CSRF):** CORS stops other sites from *reading* responses, but not from *sending* "simple"
  requests (multipart uploads, bodiless POSTs) or opening WebSockets. State-changing requests and WebSocket
  handshakes that carry an ``Origin`` must come from a loopback origin; others get ``403``. Requests without
  ``Origin`` (curl, the MCP server, the launcher) are allowed unless the browser marks them ``cross-site``.

``OPENAUTEUR_ALLOWED_HOSTS`` (comma-separated host names) adds hosts, e.g. for a deliberate LAN setup.
Pure ASGI middleware, so it also covers the WebSocket route and the static mounts.
"""

from __future__ import annotations

import os
from typing import Any, Awaitable, Callable, Iterable, Optional
from urllib.parse import urlsplit

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

Scope = dict[str, Any]
Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]


def allowed_hosts(extra: Optional[str] = None) -> frozenset[str]:
    raw = os.environ.get("OPENAUTEUR_ALLOWED_HOSTS", "") if extra is None else extra
    return LOOPBACK_HOSTS | {h.strip().lower() for h in raw.split(",") if h.strip()}


def host_name(value: str) -> str:
    """``"127.0.0.1:8000"`` → ``"127.0.0.1"``, ``"[::1]:8000"`` → ``"::1"`` (lower-cased, port dropped)."""
    value = value.strip().lower()
    if value.startswith("["):
        return value[1 : value.find("]")] if "]" in value else value
    return value.rsplit(":", 1)[0] if value.count(":") == 1 else value


def origin_host(origin: str) -> Optional[str]:
    """Host of an ``Origin`` header, or None for ``null`` / malformed values."""
    try:
        parts = urlsplit(origin.strip())
    except ValueError:
        return None
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return None
    return parts.hostname.lower()


def _headers(scope: Scope) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}


def check_request(scope_type: str, method: str, headers: dict[str, str], hosts: Iterable[str]) -> Optional[tuple[int, str]]:
    """``None`` when the request may proceed, else ``(status, reason)``."""
    hosts = frozenset(hosts)
    if host_name(headers.get("host", "")) not in hosts:
        return 400, "Invalid Host header: OpenAuteur only answers on localhost."
    origin = headers.get("origin")
    guarded = scope_type == "websocket" or method.upper() in UNSAFE_METHODS
    if guarded and origin is not None and origin_host(origin) not in hosts:
        return 403, "Cross-site request refused: OpenAuteur only accepts requests from its own editor."
    if guarded and origin is None and headers.get("sec-fetch-site", "").lower() == "cross-site":
        return 403, "Cross-site request refused: OpenAuteur only accepts requests from its own editor."
    return None


class LocalOnlyMiddleware:
    def __init__(self, app: ASGIApp, hosts: Optional[Iterable[str]] = None) -> None:
        self.app = app
        self.hosts = frozenset(hosts) if hosts is not None else allowed_hosts()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return
        refused = check_request(scope["type"], scope.get("method", "GET"), _headers(scope), self.hosts)
        if refused is None:
            await self.app(scope, receive, send)
            return
        status, reason = refused
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008, "reason": reason})
            return
        body = ('{"detail": "%s"}' % reason).encode("utf-8")
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})
