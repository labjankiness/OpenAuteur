"""``/api/mcp/*``: Settings → "Use from LM Studio" (Prompt A11).

Shows the ``mcp.json`` entry that launches ``backend/mcp_server.py`` with this backend's Python, and
tests it by starting the server (argument list, no shell) and asking for its tool list over stdio.
"""

from __future__ import annotations

import asyncio
import json
import platform
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request

router = APIRouter(prefix="/api/mcp", tags=["mcp"])

SERVER_KEY = "openauteur"
MCP_SERVER_PATH = Path(__file__).resolve().parent.parent / "mcp_server.py"
TEST_TIMEOUT_SEC = 20.0


def api_url(request: Request) -> str:
    """This backend's own URL as the MCP server should call it (loopback, same port)."""
    port = request.url.port or (443 if request.url.scheme == "https" else 80)
    return f"{request.url.scheme}://127.0.0.1:{port}"


def server_command(url: str) -> list[str]:
    return [str(Path(sys.executable)), str(MCP_SERVER_PATH), "--api", url]


def mcp_entry(url: str) -> dict[str, Any]:
    command, *args = server_command(url)
    # Paths stay native (C:\...) because LM Studio launches them directly; json.dumps escapes backslashes.
    return {"command": command, "args": args, "env": {"PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}}


@router.get("/config")
def mcp_config(request: Request) -> dict[str, Any]:
    url = api_url(request)
    entry = mcp_entry(url)
    return {
        "server_key": SERVER_KEY,
        "api_url": url,
        "entry": entry,
        "mcp_json": json.dumps({"mcpServers": {SERVER_KEY: entry}}, indent=2),
        "server_exists": MCP_SERVER_PATH.is_file(),
        "platform": platform.system(),
        # Tested on Windows (scripted MCP client); macOS is untested
        "untested": "Untested on Mac: LM Studio for macOS should accept this entry, but nobody has tried it yet."
        if platform.system() == "Darwin" else None,
        "steps": [
            "Open LM Studio (0.3.17 or newer) and load a model that supports tool use (Qwen, Llama 3.1+, Mistral...).",
            "In the right-hand sidebar open the Program tab, then Install → Edit mcp.json.",
            "Paste the \"openauteur\" entry inside \"mcpServers\" (or replace the whole file if it is empty) and save.",
            "Turn on the openauteur integration in the chat and keep OpenAuteur running while you chat.",
        ],
    }


def _handshake_input() -> bytes:
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "openauteur-settings-test", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ]
    return "".join(json.dumps(m) + "\n" for m in messages).encode("utf-8")


def run_tool_listing(command: list[str], timeout: float = TEST_TIMEOUT_SEC) -> dict[str, Any]:
    """Start the MCP server like LM Studio would, list its tools, and close its stdin so it exits."""
    started = time.perf_counter()
    try:
        proc = subprocess.run(  # noqa: S603 - argument list, no shell (CLAUDE.md rule 6)
            command, input=_handshake_input(), capture_output=True, timeout=timeout, check=False,
        )
    except FileNotFoundError as exc:
        return {"ok": False, "message": f"Couldn't start the server: {exc}", "tools": []}
    except subprocess.TimeoutExpired:
        return {"ok": False, "message": f"The server didn't answer within {timeout:.0f} s.", "tools": []}
    ms = int((time.perf_counter() - started) * 1000)
    replies: dict[int, dict[str, Any]] = {}
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            return {"ok": False, "message": f"The server wrote something that isn't MCP to stdout: {line[:120]}", "tools": []}
        if isinstance(msg, dict) and isinstance(msg.get("id"), int):
            replies[msg["id"]] = msg
    init, listing = replies.get(1, {}), replies.get(2, {})
    tools = [t.get("name") for t in (listing.get("result") or {}).get("tools", [])]
    if not tools:
        err = proc.stderr.decode("utf-8", "replace").strip().splitlines()[-3:]
        return {"ok": False, "message": "No tool list came back. " + " | ".join(err), "tools": [], "latency_ms": ms}
    version = (init.get("result") or {}).get("protocolVersion")
    return {"ok": True, "message": f"The server started and offers {len(tools)} tools (MCP {version}).",
            "tools": tools, "latency_ms": ms}


@router.post("/test")
async def mcp_test(request: Request) -> dict[str, Any]:
    return await asyncio.to_thread(run_tool_listing, server_command(api_url(request)))
