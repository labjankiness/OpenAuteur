"""A9 / A9b: Showrunner LLM providers. Every network and CLI call is mocked; no real keys."""

from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path
from typing import Any, Callable

import httpx
import pytest
from fastapi.testclient import TestClient

from api import showrunner
from api.paths import SETTINGS_PATH
from main import app
from providers import keystore, llm, llm_cli

FAKE_KEY = "sk-test-not-a-real-key-1234WXYZ"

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


class FakeKeyring:
    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, account: str) -> str | None:
        return self.store.get((service, account))

    def set_password(self, service: str, account: str, value: str) -> None:
        self.store[(service, account)] = value

    def delete_password(self, service: str, account: str) -> None:
        self.store.pop((service, account), None)


@pytest.fixture()
def fake_keyring(monkeypatch: pytest.MonkeyPatch) -> FakeKeyring:
    ring = FakeKeyring()
    monkeypatch.setattr(keystore, "_keyring", lambda: ring)
    return ring


Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture()
def http(monkeypatch: pytest.MonkeyPatch) -> Callable[[Handler], list[httpx.Request]]:
    """Route every httpx.AsyncClient request to a handler; returns the list of requests seen."""

    def install(handler: Handler) -> list[httpx.Request]:
        seen: list[httpx.Request] = []

        def record(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return handler(request)

        real = httpx.AsyncClient

        class MockClient(real):  # type: ignore[misc, valid-type]
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                kwargs["transport"] = httpx.MockTransport(record)
                super().__init__(*args, **kwargs)

        monkeypatch.setattr(httpx, "AsyncClient", MockClient)
        return seen

    return install


@pytest.fixture()
def client(fake_keyring: FakeKeyring, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(showrunner.scheduler_bridge, "prewarm_audio", lambda plan, settings: None)
    monkeypatch.setattr(llm_cli, "which", lambda name: None)  # no real CLIs unless a test says so
    with TestClient(app) as c:
        original = c.get("/api/settings").json()
        yield c
        c.put("/api/settings", json=original)


def _settings(c: TestClient, **patch: Any) -> None:
    s = c.get("/api/settings").json()
    s.update(patch)
    assert c.put("/api/settings", json=s).status_code == 200


def _body(request: httpx.Request) -> dict[str, Any]:
    return json.loads(request.content.decode("utf-8"))


# --------------------------------------------------------------------------- keys (only the optional OpenAI-compatible key is left)
COMPAT = {"openai_compat_url": "http://127.0.0.1:1234/v1", "llm_models": {"openai_compat": "qwen2.5-14b-instruct"}}


def test_key_goes_to_keychain_and_is_never_returned(client: TestClient, fake_keyring: FakeKeyring) -> None:
    res = client.put("/api/ai/providers/openai_compat/key", json={"key": FAKE_KEY})
    assert res.status_code == 200 and res.json() == {"set": True, "last4": "WXYZ"}
    assert fake_keyring.store[("OpenAuteur", "llm:openai_compat")] == FAKE_KEY

    listing = client.get("/api/ai/providers").text
    assert FAKE_KEY not in listing and "WXYZ" in listing
    assert FAKE_KEY not in client.get("/api/settings").text
    if SETTINGS_PATH.is_file():
        assert FAKE_KEY not in SETTINGS_PATH.read_text(encoding="utf-8")
    assert client.delete("/api/ai/providers/openai_compat/key").json() == {"set": False, "last4": None}


def test_key_save_fails_without_a_keychain(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken() -> Any:
        raise keystore.KeystoreError("No OS keychain is available to keyring on this system.")

    monkeypatch.setattr(keystore, "_keyring", broken)
    res = client.put("/api/ai/providers/openai_compat/key", json={"key": FAKE_KEY})
    assert res.status_code == 503 and FAKE_KEY not in res.text
    assert client.get("/api/ai/providers").json()["keychain"]["available"] is False


def test_unknown_provider_and_keyless_provider(client: TestClient) -> None:
    assert client.put("/api/ai/providers/nope/key", json={"key": "x"}).status_code == 404
    assert client.put("/api/ai/providers/ollama/key", json={"key": FAKE_KEY}).status_code == 400


def test_errors_never_leak_the_key(client: TestClient, http, caplog: pytest.LogCaptureFixture) -> None:
    client.put("/api/ai/providers/openai_compat/key", json={"key": FAKE_KEY})
    seen = http(lambda r: httpx.Response(401, json={"error": f"Incorrect API key provided: {FAKE_KEY}"}))
    _settings(client, llm_provider="openai_compat", llm_fallbacks=[], **COMPAT)
    with caplog.at_level(logging.DEBUG):
        res = client.post("/api/plan/generate", json={"concept": "a lighthouse"})
        test = client.post("/api/ai/providers/openai_compat/test")
    assert seen[0].headers["authorization"] == f"Bearer {FAKE_KEY}"
    assert res.status_code == 200 and res.json()["source"] == "mock"
    assert FAKE_KEY not in res.text and FAKE_KEY not in test.text and test.json()["ok"] is False
    assert FAKE_KEY not in caplog.text


# --------------------------------------------------------------------------- removed cloud providers
@pytest.mark.parametrize("retired", ["anthropic", "openai", "gemini", "openrouter", "claude_cli", "gemini_cli"])
def test_removed_cloud_providers_are_gone_and_old_settings_fall_back(client: TestClient, retired: str) -> None:
    ids = {p["id"] for p in client.get("/api/ai/providers").json()["providers"]}
    assert ids == {"ollama", "openai_compat", "codex_cli"}
    assert client.put(f"/api/ai/providers/{retired}/key", json={"key": FAKE_KEY}).status_code == 404
    _settings(client, llm_provider=retired, llm_polish_provider=retired, llm_fallbacks=[retired], llm_models={retired: "m", "openai_compat": "q"})
    saved = client.get("/api/settings").json()
    assert saved["llm_provider"] == "ollama" and saved["llm_polish_provider"] is None
    assert saved["llm_fallbacks"] == ["ollama"] and saved["llm_models"] == {"openai_compat": "q"}


def test_old_settings_file_with_a_cloud_provider_still_loads() -> None:
    from models.settings import AppSettings

    s = AppSettings.model_validate({"llm_provider": "anthropic", "llm_fallbacks": ["gemini", "codex_cli", "ollama"]})
    assert s.llm_provider == "ollama" and s.llm_fallbacks == ["codex_cli", "ollama"]


def test_local_openai_compatible_server_falls_back_to_json_mode(client: TestClient, http) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if _body(request)["response_format"]["type"] == "json_schema":
            return httpx.Response(400, json={"error": "response_format json_schema not supported"})
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(PLAN)}}]})

    seen = http(handler)
    _settings(client, llm_provider="openai_compat", llm_fallbacks=[], openai_compat_url="http://127.0.0.1:1234/v1",
              llm_models={"openai_compat": "qwen2.5-14b-instruct"})
    body = client.post("/api/plan/generate", json={"concept": "a lighthouse"}).json()
    assert body["source"] == "openai_compat"
    assert [_body(r)["response_format"]["type"] for r in seen] == ["json_schema", "json_object"]
    assert "authorization" not in seen[0].headers  # no key saved: none sent


# --------------------------------------------------------------------------- chain
def test_invalid_json_is_retried_once_then_the_next_provider_is_used(client: TestClient, http) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.port == 1234:
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"title": "no scenes", "scenes": []})}}]})
        assert request.url.path == "/api/chat"
        return httpx.Response(200, json={"message": {"content": json.dumps(PLAN)}})

    seen = http(handler)
    _settings(client, llm_provider="openai_compat", llm_fallbacks=["ollama"], ollama_url="http://127.0.0.1:11434", **COMPAT)
    body = client.post("/api/plan/generate", json={"concept": "a lighthouse"}).json()
    assert [r.url.port for r in seen] == [1234, 1234, 11434]
    assert body["source"] == "ollama" and body["attempts"][0]["provider"] == "openai_compat"
    assert "openai_compat failed" in body["warning"]


def test_failing_provider_skips_to_fallback_and_all_failing_returns_502(client: TestClient, http) -> None:
    http(lambda r: httpx.Response(503, text="down"))
    _settings(client, llm_provider="openai_compat", llm_fallbacks=["ollama"], **COMPAT)
    res = client.post("/api/plan/generate", json={"concept": "x", "allow_mock": False})
    assert res.status_code == 502
    assert "openai_compat" in res.json()["detail"] and "ollama" in res.json()["detail"]
    mock = client.post("/api/plan/generate", json={"concept": "x", "scene_count": 2}).json()
    assert mock["source"] == "mock" and [a["provider"] for a in mock["attempts"]] == ["openai_compat", "ollama"]


def test_provider_chain_dedupes() -> None:
    from models.settings import AppSettings

    s = AppSettings(llm_provider="openai_compat", llm_fallbacks=["openai_compat", "ollama", "mock", "ollama"])
    assert showrunner.provider_chain(None, s) == ["openai_compat", "ollama"]
    assert showrunner.provider_chain("codex_cli", s) == ["codex_cli", "openai_compat", "ollama"]


def test_strict_schema_makes_every_field_required() -> None:
    strict = llm.strict_schema(showrunner.LLM_PLAN_SCHEMA)
    scene = strict["properties"]["scenes"]["items"]
    assert set(scene["required"]) == set(scene["properties"]) and scene["additionalProperties"] is False
    assert "minLength" not in scene["properties"]["narration"]
    assert strict["properties"]["audio"]["properties"]["voice"]["type"] == ["string", "null"]
    assert showrunner.LLM_PLAN_SCHEMA["properties"]["scenes"]["items"]["properties"]["narration"]["minLength"] == 8


def test_polish_uses_its_own_provider(client: TestClient, http) -> None:
    seen = http(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"prompt": "A weathered lighthouse at golden hour, 35mm"})}}]}))
    _settings(client, llm_provider="ollama", llm_polish_provider="openai_compat", llm_fallbacks=[], **COMPAT)
    body = client.post("/api/prompt/polish", json={"prompt": "lighthouse"}).json()
    assert body == {"prompt": "A weathered lighthouse at golden hour, 35mm", "source": "openai_compat",
                    "model": "qwen2.5-14b-instruct", "attempts": []}
    assert seen[0].url.port == 1234


# --------------------------------------------------------------------------- test connection / models
def test_ollama_models_and_test_connection(client: TestClient, http) -> None:
    tags = {"models": [{"name": "qwen2.5:7b", "size": 4_700_000_000, "details": {"parameter_size": "7.6B", "family": "qwen2"}}]}
    http(lambda r: httpx.Response(200, json=tags))
    _settings(client, ollama_model="qwen2.5:7b", ollama_url="http://127.0.0.1:11434")
    models = client.get("/api/ai/ollama/models").json()
    assert models["reachable"] and models["models"][0] == {"name": "qwen2.5:7b", "size_gb": 4.4, "parameter_size": "7.6B", "family": "qwen2"}
    assert client.post("/api/ai/providers/ollama/test").json()["ok"] is True
    _settings(client, ollama_model="llama3.1:8b")
    res = client.post("/api/ai/providers/ollama/test").json()
    assert res["ok"] is False and "ollama pull llama3.1:8b" in res["message"]
    unsaved = {**client.get("/api/settings").json(), "ollama_model": "qwen2.5:7b"}
    assert client.post("/api/ai/providers/ollama/test", json={"settings": unsaved}).json()["ok"] is True


def test_ollama_unreachable(client: TestClient, http) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    seen = http(refuse)
    body = client.get("/api/ai/ollama/models", params={"url": "http://10.0.0.5:11434"}).json()
    assert seen[0].url.host == "10.0.0.5"
    assert body["reachable"] is False and body["suggested"]


def test_openai_compatible_test_connection(client: TestClient, http) -> None:
    seen = http(lambda r: httpx.Response(200, json={"data": [{"id": "qwen2.5-14b-instruct"}]}))
    _settings(client, **COMPAT)
    res = client.post("/api/ai/providers/openai_compat/test").json()
    assert res["ok"] and res["models"] == ["qwen2.5-14b-instruct"] and seen[0].method == "GET"


def test_large_open_models_are_listed_as_server_only(client: TestClient) -> None:
    body = client.get("/api/ai/providers").json()
    assert any(m["name"] == "Kimi K2" for m in body["large_open_models"])


# --------------------------------------------------------------------------- CLI bridge (A9b)
class FakeRunner:
    def __init__(self, *, logged_in: bool = True, plan: dict[str, Any] | None = PLAN, exec_rc: int = 0, timeout: bool = False):
        self.calls: list[dict[str, Any]] = []
        self.logged_in, self.plan, self.exec_rc, self.timeout = logged_in, plan, exec_rc, timeout

    def __call__(self, args: list[str], *, stdin: str | None = None, cwd: Path | None = None, timeout: float) -> subprocess.CompletedProcess[str]:
        assert isinstance(args, list) and all(isinstance(a, str) for a in args)
        self.calls.append({"args": args, "stdin": stdin, "cwd": cwd, "timeout": timeout})
        if args[1:] == ["login", "status"]:
            text = "Logged in using ChatGPT" if self.logged_in else "Not logged in"
            return subprocess.CompletedProcess(args, 0 if self.logged_in else 1, text, "")
        if self.timeout:
            raise subprocess.TimeoutExpired(args, timeout)
        assert cwd is not None and (Path(cwd) / "schema.json").is_file()
        if self.plan is not None:
            (Path(cwd) / "plan.json").write_text(json.dumps(self.plan), encoding="utf-8")
        return subprocess.CompletedProcess(args, self.exec_rc, "", "error: boom" if self.exec_rc else "")


def _install_cli(monkeypatch: pytest.MonkeyPatch, runner: FakeRunner, installed: set[str] = {"codex"}) -> None:
    monkeypatch.setattr(llm_cli, "which", lambda name: f"/opt/bin/{name}" if name in installed else None)
    monkeypatch.setattr(llm_cli, "runner", runner)


def _cli_status(c: TestClient) -> dict[str, str]:
    return {p["id"]: p["status"]["state"] for p in c.get("/api/ai/providers").json()["providers"] if p["kind"] == "cli"}


def test_cli_statuses(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _cli_status(client) == {"codex_cli": "not_installed"}
    _install_cli(monkeypatch, FakeRunner(logged_in=False))
    assert _cli_status(client) == {"codex_cli": "not_signed_in"}
    _install_cli(monkeypatch, FakeRunner(logged_in=True))
    assert _cli_status(client)["codex_cli"] == "ready"
    entry = next(p for p in client.get("/api/ai/providers").json()["providers"] if p["id"] == "codex_cli")
    assert entry["cli"]["subscription_allowed"] is True and "api_key_provider" not in entry["cli"]


def test_codex_exec_drafts_the_plan(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    runner = FakeRunner()
    _install_cli(monkeypatch, runner)
    _settings(client, llm_provider="codex_cli", llm_fallbacks=[], llm_timeout_sec=90)
    body = client.post("/api/plan/generate", json={"concept": "a lighthouse"}).json()
    assert body["source"] == "codex_cli" and body["plan"]["source"] == "codex_cli"
    call = runner.calls[-1]
    assert call["args"][:2] == ["/opt/bin/codex", "exec"] and call["args"][-1] == "-"
    assert "--output-schema" in call["args"] and "--sandbox" in call["args"]
    assert all("openauteur_codex_" not in a for a in call["args"])  # temp paths stay out of argv
    assert call["timeout"] == 90 and '"scenes"' in call["stdin"] and "a lighthouse" in call["stdin"]


def test_codex_failures_fall_back(client: TestClient, monkeypatch: pytest.MonkeyPatch, http) -> None:
    http(lambda r: httpx.Response(200, json={"message": {"content": json.dumps(PLAN)}}))
    _settings(client, llm_provider="codex_cli", llm_fallbacks=["ollama"], ollama_url="http://127.0.0.1:11434")

    _install_cli(monkeypatch, FakeRunner(timeout=True))
    body = client.post("/api/plan/generate", json={"concept": "x"}).json()
    assert body["source"] == "ollama" and "longer than" in body["attempts"][0]["error"]

    runner = FakeRunner(plan={"title": "bad"})
    _install_cli(monkeypatch, runner)
    body = client.post("/api/plan/generate", json={"concept": "x"}).json()
    assert body["source"] == "ollama"
    assert sum(1 for c in runner.calls if c["args"][1] == "exec") == 2  # one retry on an invalid plan

    _install_cli(monkeypatch, FakeRunner(exec_rc=1, plan=None))
    body = client.post("/api/plan/generate", json={"concept": "x"}).json()
    assert body["source"] == "ollama" and "exited with 1" in body["attempts"][0]["error"]


def test_complete_limits_concurrency_and_allows_plain_text(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from models.settings import AppSettings

    provider = llm.get("ollama")
    running, peak = 0, 0

    async def fake(req: llm.LLMRequest, settings: Any, timeout: float) -> str:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.01)
        running -= 1
        return f"{req.model}:{req.schema is None}"

    monkeypatch.setattr(provider, "generate_json", fake)

    async def main() -> list[str]:
        s = AppSettings()
        return await asyncio.gather(*(provider.complete([{"role": "user", "content": "hi"}], settings=s, model=f"m{i}") for i in range(4)))

    assert asyncio.run(main()) == ["m0:True", "m1:True", "m2:True", "m3:True"]
    assert peak == 1  # local Ollama: one call at a time


def test_chat_mode_replies_without_drafting_or_rendering(client: TestClient, http, monkeypatch: pytest.MonkeyPatch) -> None:
    """Chat mode is text only: it never drafts a plan, pre-warms models or reaches the scheduler."""
    monkeypatch.setattr(showrunner.scheduler_bridge, "prewarm_audio", lambda *a: pytest.fail("chat must not pre-warm"))
    seen = http(lambda r: httpx.Response(200, json={"message": {"content": "Open with the 2am panic."}}))
    _settings(client, llm_provider="ollama", llm_fallbacks=[])
    body = client.post("/api/showrunner/chat", json={
        "message": "hook ideas for exam tips?", "platform_preset": "tiktok",
        "history": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}, {"role": "system", "content": "x"}],
    }).json()
    assert body["reply"] == "Open with the 2am panic." and body["source"] == "ollama"
    sent = _body(seen[0])
    assert [m["role"] for m in sent["messages"]] == ["system", "user", "assistant", "user"]
    assert "TikTok" in sent["messages"][-1]["content"]
    assert "format" not in sent  # plain text, no JSON schema


def test_chat_mode_all_providers_failing_is_502(client: TestClient, http) -> None:
    http(lambda r: httpx.Response(503, text="down"))
    _settings(client, llm_provider="ollama", llm_fallbacks=[])
    res = client.post("/api/showrunner/chat", json={"message": "hi"})
    assert res.status_code == 502 and "ollama" in res.json()["detail"]


def test_template_plan_uses_a_short_subject_not_the_whole_prompt() -> None:
    long = ('Act as a viral TikTok content strategist specializing in StudyTok. Write a 30-second TikTok based on the '
            'concept: "How to compress 5 weeks of messy lecture slides onto a single 1-page formula cheat sheet." '
            'Keep the tone punchy, practical, zero-fluff.')
    assert showrunner.concept_subject(long) == "How to compress 5 weeks of messy lecture slides onto a single…"
    assert showrunner.concept_subject("Act as a chef. Make a video about baking sourdough at home.") == "baking sourdough at home"
    assert showrunner.concept_subject("A lighthouse in a storm") == "A lighthouse in a storm"
    plan = showrunner.mock_plan(showrunner.GeneratePlanRequest(concept=long, target_duration_sec=8))
    assert plan.title.startswith("How to compress") and len(plan.title) <= 60
    assert all("Act as" not in sc.visual_prompt for sc in plan.scenes)
    assert "Act as" not in plan.audio.music_prompt


def test_words_are_kept_out_of_what_the_video_model_draws() -> None:
    """Video models draw quoted labels as garbled pseudo-letters: the words move to the on-screen text overlay."""
    sheet = ("A 1-page cheat sheet on a desk. Three sections with glowing borders: 'CORE FORMULAS' (left), "
             "'WORKED TRAP EXAMPLE' (center), 'KEY DEFINITIONS' (right). 2x timelapse of ink filling the sheet.")
    visual, words = showrunner.strip_drawn_text(sheet)
    assert words == ["CORE FORMULAS", "WORKED TRAP EXAMPLE", "KEY DEFINITIONS"]
    assert "'" not in visual and "(left)" not in visual and ":." not in visual and ",." not in visual
    assert visual.endswith(showrunner.NO_TEXT_HINT)

    final = 'The sheet held up with a smile. Text overlay: "Exam day? 1 page. Done." Background blurred.'
    visual, words = showrunner.strip_drawn_text(final)
    assert words == ["Exam day? 1 page. Done."] and "Background blurred" in visual and "Exam" not in visual

    assert showrunner.strip_drawn_text("A lighthouse in a storm at night") == ("A lighthouse in a storm at night", [])

    req = showrunner.GeneratePlanRequest(concept="x", target_duration_sec=8)
    plan = showrunner.normalize_plan({"title": "t", "scenes": [
        {"duration_sec": 4, "visual_prompt": final, "camera": "static", "narration": "Done.", "requires_3d": False, "requires_sim": False},
        {"duration_sec": 4, "visual_prompt": sheet, "camera": "static", "narration": "Three zones.", "on_screen_text": "3 zones",
         "requires_3d": False, "requires_sim": False},
    ], "audio": {"music_prompt": "lofi"}, "thumbnail": {"prompt": "sheet"}}, req, "ollama")
    assert plan.scenes[0].on_screen_text == "Exam day? 1 page. Done."  # moved from the picture to the overlay
    assert plan.scenes[1].on_screen_text == "3 zones"  # the LLM's own overlay text wins
    assert all("'" not in sc.visual_prompt and '"' not in sc.visual_prompt for sc in plan.scenes)
