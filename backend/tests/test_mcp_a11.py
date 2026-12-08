"""A11: MCP server for LM Studio / Claude Desktop, and the chat-model picker.

The MCP server talks to the app in-process through FastAPI's TestClient; every LLM / Ollama /
LM Studio call is mocked. One test starts the real server as a subprocess (no network) because
that is exactly what Settings → "Test" and LM Studio do.
"""

from __future__ import annotations

import io
import json
import time
from typing import Any, Callable

import httpx
import pytest
from fastapi.testclient import TestClient

import mcp_server
from api import ai_providers, mcp_info, showrunner
from main import app
from providers import llm_cli, model_catalog

PLAN = {
    "title": "Lighthouse",
    "scenes": [
        {"duration_sec": 4, "visual_prompt": "A lighthouse at dawn", "camera": "static",
         "narration": "The keeper wakes before the sun.", "requires_3d": False, "requires_sim": False, "sfx": []},
        {"duration_sec": 4, "visual_prompt": "Waves on rocks", "camera": "slow dolly in",
         "narration": "The sea never sleeps at all.", "requires_3d": False, "requires_sim": False, "sfx": ["waves"]},
    ],
    "audio": {"voice": "af_heart", "music_prompt": "calm strings", "generate_captions": True},
    "thumbnail": {"prompt": "lighthouse key art"},
}

Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture()
def http(monkeypatch: pytest.MonkeyPatch) -> Callable[[Handler], list[httpx.Request]]:
    """Route every httpx.AsyncClient request (the backend's outgoing calls) to a handler."""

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
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(showrunner.scheduler_bridge, "prewarm_audio", lambda plan, settings: None)
    monkeypatch.setattr(llm_cli, "which", lambda name: None)
    with TestClient(app) as c:
        original = c.get("/api/settings").json()
        s = dict(original, llm_provider="ollama", llm_fallbacks=[], mock_mode=True)
        c.put("/api/settings", json=s)
        yield c
        c.put("/api/settings", json=original)


def ollama_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/api/chat":
        return httpx.Response(200, json={"message": {"role": "assistant", "content": json.dumps(PLAN)}})
    if request.url.path == "/api/tags":
        return httpx.Response(200, json={"models": [{"name": "qwen2.5:7b", "size": 4_700_000_000, "details": {"parameter_size": "7.6B"}}]})
    if request.url.path == "/v1/models":
        return httpx.Response(200, json={"object": "list", "data": [
            {"id": "qwen2.5-7b-instruct", "object": "model"}, {"id": "text-embedding-nomic-embed-text-v1.5", "object": "model"}]})
    return httpx.Response(404, json={"error": "not found"})


def mcp(client: TestClient) -> mcp_server.Server:
    return mcp_server.Server(mcp_server.Backend("http://testserver", client=client))


def call(server: mcp_server.Server, name: str, **arguments: Any) -> tuple[str, bool]:
    reply = server.handle({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
    assert reply is not None and "result" in reply, reply
    return reply["result"]["content"][0]["text"], reply["result"]["isError"]


def wait_job(client: TestClient, job_id: str) -> dict[str, Any]:
    for _ in range(200):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("completed", "failed"):
            return job
        time.sleep(0.02)
    raise AssertionError("job did not finish")


# --------------------------------------------------------------------------- protocol
def test_initialize_list_and_notifications() -> None:
    server = mcp_server.Server(mcp_server.Backend("http://127.0.0.1:1"))
    init = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                          "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}})
    assert init["result"]["protocolVersion"] == "2025-06-18"
    assert init["result"]["capabilities"] == {"tools": {"listChanged": False}}
    assert "approve" in init["result"]["instructions"]
    # unknown client version -> our newest
    other = server.handle({"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}})
    assert other["result"]["protocolVersion"] == mcp_server.PROTOCOL_VERSIONS[0]
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    tools = server.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})["result"]["tools"]
    names = {t["name"] for t in tools}
    assert names == {"list_projects", "open_project", "create_project", "draft_plan", "show_draft", "edit_draft",
                     "approve_plan", "render_status", "regenerate_clip", "export_video"}
    for tool in tools:
        assert tool["inputSchema"]["type"] == "object" and "annotations" in tool
    approve = next(t for t in tools if t["name"] == "approve_plan")
    assert approve["inputSchema"]["required"] == ["plan_id", "draft_version"]
    assert "ONLY when the user" in approve["description"]
    missing = server.handle({"jsonrpc": "2.0", "id": 4, "method": "nope"})
    assert missing["error"]["code"] == -32601


def test_stdio_loop_writes_one_json_line_per_request() -> None:
    server = mcp_server.Server(mcp_server.Backend("http://127.0.0.1:1"))
    stdin = io.StringIO(
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}) + "\n\nnot json\n"
        + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"
    )
    stdout = io.StringIO()
    mcp_server.serve(server, stdin, stdout)
    lines = stdout.getvalue().splitlines()
    assert json.loads(lines[0]) == {"jsonrpc": "2.0", "id": 1, "result": {}}
    assert json.loads(lines[1])["error"]["code"] == -32700
    assert len(lines) == 2


def test_backend_down_is_a_readable_tool_error() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    backend = mcp_server.Backend("http://127.0.0.1:1", client=httpx.Client(transport=httpx.MockTransport(refuse), base_url="http://127.0.0.1:1"))
    text, is_error = call(mcp_server.Server(backend), "list_projects")
    assert is_error and "isn't running" in text


# --------------------------------------------------------------------------- tools end to end
def test_create_draft_edit_approve_flow(
    client: TestClient, http: Callable[[Handler], list[httpx.Request]], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = http(ollama_handler)

    async def fake_export(timeline: Any, settings: Any, output_path: Any, emit: Any) -> dict[str, Any]:
        return {"output_path": f"{timeline.project_id}/exports/{output_path.name}", "output_url": "/media/x.mp4"}

    monkeypatch.setattr(showrunner.scheduler_bridge, "run_export", fake_export)
    server = mcp(client)

    text, err = call(server, "create_project", title="Lighthouse Short", platform_preset="youtube_shorts")
    assert not err and "youtube_shorts" in text and "9:16" in text
    project_id = text.split()[2]
    assert client.get(f"/api/projects/{project_id}").json()["platform_preset"] == "youtube_shorts"

    text, err = call(server, "draft_plan", concept="a lighthouse keeper's morning", project_id=project_id)
    assert not err and "version 1" in text and "Nothing has rendered" in text
    assert any(r.url.path == "/api/chat" for r in seen)
    plan_id = server.session.last_plan_id
    draft = server.session.drafts[plan_id]
    assert draft.plan["project_id"] == project_id and draft.plan["aspect_ratio"] == "9:16"
    assert client.get("/api/jobs/none").status_code == 404  # drafting started no job
    n = len(draft.plan["scenes"])

    text, err = call(server, "edit_draft", title="Keeper", music_prompt="sea shanty",
                     scene_edits=[{"scene": 1, "narration": "Dawn again."}],
                     add_scenes=[{"visual_prompt": "Gulls over the tower", "duration_sec": 3, "after_scene": 1}])
    assert not err and "version 2" in text
    plan = server.session.drafts[plan_id].plan
    assert plan["title"] == "Keeper" and plan["audio"]["music_prompt"] == "sea shanty"
    assert plan["scenes"][0]["narration"] == "Dawn again."
    assert plan["scenes"][1]["visual_prompt"] == "Gulls over the tower" and len(plan["scenes"]) == n + 1
    assert [s["order"] for s in plan["scenes"]] == list(range(1, n + 2))

    text, err = call(server, "edit_draft", scene_edits=[{"scene": 99, "narration": "x"}])
    assert err and "doesn't exist" in text

    # The gate: an approval for the version the user saw before the edit is refused
    text, err = call(server, "approve_plan", plan_id=plan_id, draft_version=1)
    assert err and "version 2" in text

    text, err = call(server, "approve_plan", plan_id=plan_id, draft_version=2)
    assert not err and "Rendering started" in text
    job_id = server.session.jobs[project_id]
    assert wait_job(client, job_id)["status"] == "completed"
    saved = client.get(f"/api/projects/{project_id}").json()
    assert saved["title"] == "Keeper" and saved["tracks"]["video_main"]

    text, err = call(server, "approve_plan", plan_id=plan_id, draft_version=2)
    assert err and "already approved" in text
    text, err = call(server, "edit_draft", title="again")
    assert err

    text, err = call(server, "render_status", project_id=project_id)
    assert not err and "completed" in text and "clips:" in text

    text, err = call(server, "open_project", project_id=project_id)
    assert not err and "Keeper" in text
    clip_id = saved["tracks"]["video_main"][0]["id"]
    assert clip_id in text

    text, err = call(server, "regenerate_clip", project_id=project_id, clip_id=clip_id, prompt="stormy dawn")
    assert not err and "Regenerating" in text
    assert wait_job(client, server.session.last_job_id)["kind"] == "regenerate"

    text, err = call(server, "export_video", project_id=project_id, filename="keeper")
    assert not err and "Export started" in text
    assert wait_job(client, server.session.last_job_id)["status"] == "completed"
    text, _ = call(server, "render_status")
    assert "export" in text and "exports/keeper.mp4" in text

    text, err = call(server, "list_projects")
    assert project_id in text


def test_tool_errors_do_not_crash(client: TestClient) -> None:
    server = mcp(client)
    text, err = call(server, "show_draft")
    assert err and "draft_plan first" in text
    text, err = call(server, "open_project", project_id="does_not_exist")
    assert err and "404" in text
    text, err = call(server, "draft_plan")
    assert err and "concept" in text
    reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "rm_rf"}})
    assert reply["error"]["code"] == -32602


def test_approve_endpoint_saves_project_only_when_asked(client: TestClient) -> None:
    plan = {"plan_id": "plan_t1", "project_id": "a11_approve", "scenes": [{"id": "s1", "order": 1, "visual_prompt": "x"}]}
    res = client.post("/api/plan/approve", json={"plan": plan})
    wait_job(client, res.json()["job_id"])
    plan2 = dict(plan, project_id="a11_approve_saved")
    res = client.post("/api/plan/approve", json={"plan": plan2, "save_project": True})
    assert client.get("/api/projects/a11_approve_saved").status_code == 200
    wait_job(client, res.json()["job_id"])


def test_create_project_conflict_and_bad_id(client: TestClient) -> None:
    res = client.post("/api/projects", json={"title": "X", "project_id": "a11_dupe"})
    assert res.status_code == 200 and res.json()["timeline"]["platform_preset"] == "youtube"
    assert client.post("/api/projects", json={"title": "X", "project_id": "a11_dupe"}).status_code == 409
    assert client.post("/api/projects", json={"title": "X", "project_id": "../etc"}).status_code == 400


# --------------------------------------------------------------------------- Settings → Use from LM Studio
def test_mcp_config_snippet(client: TestClient) -> None:
    data = client.get("/api/mcp/config").json()
    snippet = json.loads(data["mcp_json"])
    entry = snippet["mcpServers"]["openauteur"]
    assert entry == data["entry"]
    assert entry["args"][0].endswith("mcp_server.py") and entry["args"][1:] == ["--api", "http://127.0.0.1:80"]
    assert data["server_exists"] and any("Edit mcp.json" in s for s in data["steps"])


def test_mcp_test_endpoint_uses_an_argument_list(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def fake(command: list[str], timeout: float = 0) -> dict[str, Any]:
        seen.append(command)
        return {"ok": True, "message": "fine", "tools": ["list_projects"]}

    monkeypatch.setattr(mcp_info, "run_tool_listing", fake)
    assert client.post("/api/mcp/test").json()["ok"]
    assert isinstance(seen[0], list) and seen[0][1].endswith("mcp_server.py")


def test_real_server_subprocess_lists_tools() -> None:
    """What LM Studio does: start the server and list tools over stdio (no backend needed)."""
    result = mcp_info.run_tool_listing(mcp_info.server_command("http://127.0.0.1:9"))
    assert result["ok"], result
    assert "approve_plan" in result["tools"] and len(result["tools"]) == 10


def test_tool_listing_reports_garbage_on_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess
    import sys

    result = mcp_info.run_tool_listing([sys.executable, "-c", "print('hello')"])
    assert not result["ok"] and "isn't MCP" in result["message"]
    result = mcp_info.run_tool_listing(["definitely-not-a-real-binary-a11"])
    assert not result["ok"]
    _ = subprocess  # imported for clarity: run_tool_listing never uses a shell


# --------------------------------------------------------------------------- chat-model picker
@pytest.fixture()
def no_shared_catalog(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    """Use the fallback tiers, whether or not B10's shared/model_catalog.json exists in this checkout."""
    monkeypatch.setattr(model_catalog, "SHARED_CATALOG", tmp_path / "missing.json")


def test_fallback_tiers_and_headings(no_shared_catalog: None) -> None:
    assert model_catalog.tier_for_vram(None)["id"] == "6gb"
    assert model_catalog.tier_for_vram(6)["recommended"] == "llama3.2:3b"
    assert model_catalog.tier_for_vram(8)["recommended"] == "qwen2.5:7b"
    assert model_catalog.tier_for_vram(15.9)["id"] == "16gb"
    assert model_catalog.tier_for_vram(24)["recommended"] == "qwen2.5:14b"
    assert model_catalog.tier_for_vram(80)["id"] == "48gb"
    assert model_catalog.tier_for_vram(8)["source"] == "fallback"
    for _, _, _, rec in model_catalog._FALLBACK_TIERS:
        assert rec in model_catalog.CATALOG_BY_ID
    groups = model_catalog.grouped(8, {"qwen2.5:7b"})
    assert [g["label"] for g in groups] == ["Up to 6 GB", "8 to 12 GB", "16 GB", "24 GB", "48 GB or more"]
    flat = [m for g in groups for m in g["models"]]
    # Nothing is hidden or locked: every model is listed for every GPU, "fits" only marks it
    assert len(flat) == len(model_catalog.CATALOG)
    assert len([m for g in model_catalog.grouped(None, set()) for m in g["models"]]) == len(flat)
    assert {"qwen", "llama", "gemma", "mistral"} <= {m["family"] for m in flat}
    q7 = next(m for m in flat if m["id"] == "qwen2.5:7b")
    assert q7["fits"] and q7["installed"]
    assert not next(m for m in flat if m["id"] == "qwen3:32b")["fits"]
    assert {1.5, 3, 7, 14, 32} <= {m["params_b"] for m in flat if m["family"] == "qwen"}
    for g in groups:
        bound = g["max_vram_gb"] or 1e9
        assert all(m["vram_gb"] <= bound for m in g["models"])


def test_shared_catalog_from_b10_is_used(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    shared = tmp_path / "model_catalog.json"
    shared.write_text(json.dumps({
        "tiers": [
            {"id": "6gb", "label": "Up to 6 GB (e.g. RTX 2060)", "min_vram_gb": 0, "max_vram_gb": 7.5, "defaults": {"plan_llm": "llama3.2:3b"}},
            {"id": "12gb", "label": "8 to 12 GB", "min_vram_gb": 7.5, "max_vram_gb": 13.5, "defaults": {"plan_llm": "qwen2.5:7b"}},
            {"id": "16gb", "label": "16 GB", "min_vram_gb": 13.5, "max_vram_gb": 22, "defaults": {"plan_llm": "qwen2.5:7b"}},
            {"id": "24gb", "label": "24 GB", "min_vram_gb": 22, "max_vram_gb": 40, "defaults": {"plan_llm": "qwen2.5:14b"}},
            {"id": "48gb", "label": "48 GB or more", "min_vram_gb": 40, "max_vram_gb": None, "defaults": {"plan_llm": "qwen2.5:32b"}},
        ],
        "models": [
            {"id": "mistral-small3.2:24b", "task": "plan_llm", "name": "Mistral Small 3.2 24B", "engine": "ollama",
             "engine_model": "mistral-small3.2:24b", "min_vram_gb": 16, "notes": "big"},
            {"id": "wan21_1_3b", "task": "video", "engine": "comfyui"},
        ],
    }), encoding="utf-8")
    monkeypatch.setattr(model_catalog, "SHARED_CATALOG", shared)
    tier = model_catalog.tier_for_vram(16)
    assert tier == {"id": "16gb", "label": "16 GB", "vram_gb": 16, "recommended": "qwen2.5:7b", "source": "shared/model_catalog.json"}
    groups = model_catalog.grouped(16, set())
    assert groups[0]["label"] == "Up to 6 GB (e.g. RTX 2060)"
    extra = next(m for g in groups for m in g["models"] if m["id"] == "mistral-small3.2:24b")
    assert extra["family"] == "mistral" and extra["params_b"] == 24 and extra["vram_gb"] == 16
    shared.write_text("not json", encoding="utf-8")
    assert model_catalog.tier_for_vram(16)["source"] == "fallback"


def test_chat_models_endpoint(
    client: TestClient, http: Callable[[Handler], list[httpx.Request]], monkeypatch: pytest.MonkeyPatch, no_shared_catalog: None
) -> None:
    from api import hardware

    http(ollama_handler)
    fake = hardware.ComputeInfo(backend="cuda", devices=[hardware.ComputeDevice(id="cuda:0", name="RTX", memory_gb=16)],
                                torch_available=True, source="api_fallback")
    def detect() -> Any:
        return fake

    detect.cache_clear = lambda: None  # type: ignore[attr-defined]
    monkeypatch.setattr(hardware, "detect_compute", detect)
    data = client.get("/api/ai/chat-models").json()
    assert data["gpu_vram_gb"] == 16 and data["tier"]["id"] == "16gb" and data["recommended"] == "qwen2.5:7b"
    assert data["ollama"] == {"reachable": True, "detail": "", "installed": ["qwen2.5:7b"]}
    assert data["lmstudio"]["reachable"] and data["lmstudio"]["models"] == ["qwen2.5-7b-instruct"]  # embeddings dropped
    assert data["groups"][0]["label"] == "Up to 6 GB"


def test_chat_models_when_nothing_runs(client: TestClient, http: Callable[[Handler], list[httpx.Request]]) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    http(down)
    data = client.get("/api/ai/chat-models").json()
    assert not data["ollama"]["reachable"] and not data["lmstudio"]["reachable"]
    assert data["groups"]


def test_ollama_pull_streams_progress(client: TestClient, http: Callable[[Handler], list[httpx.Request]]) -> None:
    body = "\n".join(json.dumps(x) for x in [
        {"status": "pulling manifest"},
        {"status": "pulling abc", "total": 200, "completed": 50},
        {"status": "pulling abc", "total": 200, "completed": 200},
        {"status": "success"},
    ]) + "\n"
    seen = http(lambda r: httpx.Response(200, content=body.encode(), headers={"content-type": "application/x-ndjson"}))
    res = client.post("/api/ai/ollama/pull", json={"model": "qwen2.5:3b"})
    lines = [json.loads(x) for x in res.text.splitlines()]
    assert [x["percent"] for x in lines] == [None, 25.0, 100.0, None]
    assert lines[-1]["done"] and not lines[0]["done"]
    assert seen[0].url.path == "/api/pull" and json.loads(seen[0].content)["model"] == "qwen2.5:3b"


def test_ollama_pull_errors(client: TestClient, http: Callable[[Handler], list[httpx.Request]]) -> None:
    assert client.post("/api/ai/ollama/pull", json={"model": "qwen; rm -rf /"}).status_code == 400
    mode = {"down": False}

    def handler(request: httpx.Request) -> httpx.Response:
        if mode["down"]:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200, content=b'{"error":"pull model manifest: file does not exist"}\n')

    http(handler)  # one install per test: a second one would wrap the first
    lines = [json.loads(x) for x in client.post("/api/ai/ollama/pull", json={"model": "nope:1b"}).text.splitlines()]
    assert lines == [{"error": "pull model manifest: file does not exist", "done": True}]
    mode["down"] = True
    lines = [json.loads(x) for x in client.post("/api/ai/ollama/pull", json={"model": "qwen2.5:3b"}).text.splitlines()]
    assert "isn't reachable" in lines[0]["error"]


def test_vram_of_visual_gpu() -> None:
    from api import hardware

    info = hardware.ComputeInfo(backend="cpu", devices=[hardware.ComputeDevice(id="cpu", name="CPU", memory_gb=32)],
                                torch_available=False, source="api_fallback")
    assert model_catalog.visual_vram_gb(info) is None
    _ = ai_providers  # router module under test
