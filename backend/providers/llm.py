"""Showrunner LLM providers (CLAUDE.md rule 4: local first, cloud optional).

Every provider turns ``(system prompt, chat messages, JSON schema)`` into JSON text through the
provider's own structured-output feature. The Showrunner validates the result with
``normalize_plan`` and falls back to the next provider on failure (``api/showrunner.py``).

* Local: Ollama (``format`` = JSON schema) and any OpenAI-compatible server (LM Studio,
  llama.cpp ``llama-server``, vLLM) by base URL.
* Cloud, by API key from the OS keychain (``keystore``): Anthropic (forced tool call), OpenAI
  (Responses API ``text.format`` json_schema), Google Gemini (``responseJsonSchema``) and
  OpenRouter (Chat Completions ``response_format`` json_schema).
* Subscription CLIs (``llm_cli``): the user's own signed-in command-line app.
"""

from __future__ import annotations

import abc
import asyncio
import copy
import json
import time
import weakref
from dataclasses import dataclass, field
from typing import Any, Literal, Optional

import httpx

from . import keystore

ProviderKind = Literal["local", "cloud", "cli"]


class ProviderError(RuntimeError):
    """Configuration or transport problem with one provider (the caller tries the next one)."""


@dataclass
class LLMRequest:
    system: str
    messages: list[dict[str, str]]  # {"role": "user"|"assistant", "content": str}; last one is the user turn
    # JSON schema for structured output; None = plain text
    schema: Optional[dict[str, Any]] = None
    schema_name: str = "production_plan"
    temperature: float = 0.7
    max_tokens: int = 8192
    # Per-call model; None = the model chosen in Settings for this provider
    model: Optional[str] = None


@dataclass
class ModelOption:
    id: str
    label: str
    note: str = ""


@dataclass
class TestResult:
    ok: bool
    message: str
    latency_ms: int = 0
    models: list[str] = field(default_factory=list)


def strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Variant for OpenAI-style ``strict`` structured outputs.

    Every object lists all its properties as required (optional ones become nullable) with
    ``additionalProperties: false``; length/count keywords strict mode may reject are dropped.
    """
    out = copy.deepcopy(schema)

    def walk(node: Any) -> None:
        if not isinstance(node, dict):
            return
        for key in ("minLength", "maxLength", "maxItems", "minItems"):
            node.pop(key, None)
        if node.get("type") == "object" and isinstance(node.get("properties"), dict):
            required = set(node.get("required") or [])
            for name, prop in node["properties"].items():
                walk(prop)
                if name not in required and isinstance(prop, dict):
                    kind = prop.get("type")
                    if isinstance(kind, str) and kind != "null":
                        prop["type"] = [kind, "null"]
                        if isinstance(prop.get("enum"), list) and None not in prop["enum"]:
                            prop["enum"] = [*prop["enum"], None]  # a nullable enum must allow null itself
            node["required"] = list(node["properties"])
            node["additionalProperties"] = False
        if "items" in node:
            walk(node["items"])

    walk(out)
    return out


def extract_json_text(text: str) -> str:
    """Strip Markdown code fences and prose around a JSON object."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0]
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if start != -1 and end > start else text


def alternating(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    """Start with a user turn and merge repeated roles (APIs such as Anthropic's require it)."""
    out: list[dict[str, str]] = []
    for m in messages:
        if not out and m["role"] != "user":
            continue
        if out and out[-1]["role"] == m["role"]:
            out[-1] = {"role": m["role"], "content": out[-1]["content"] + "\n\n" + m["content"]}
        else:
            out.append(dict(m))
    return out


def _http_error(provider: str, exc: Exception, *secrets: Optional[str]) -> ProviderError:
    if isinstance(exc, httpx.HTTPStatusError):
        body = exc.response.text[:300]
        msg = f"{provider} returned HTTP {exc.response.status_code}: {body}"
    else:
        msg = f"{provider}: {type(exc).__name__}: {exc}"
    return ProviderError(keystore.scrub(msg, *secrets))


class LLMProvider(abc.ABC):
    id: str = "base"
    label: str = "Base"
    kind: ProviderKind = "local"
    needs_key: bool = False
    key_url: Optional[str] = None
    default_model: str = ""
    models: list[ModelOption] = []
    description: str = ""
    # Calls allowed at once (several chats may share a provider). A local GPU serves one at a time.
    default_concurrency: int = 1

    def __init__(self) -> None:
        # One semaphore per event loop, so the shared provider objects work under any loop (tests, workers).
        self._limits: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, tuple[int, asyncio.Semaphore]]" = (
            weakref.WeakKeyDictionary()
        )

    def model(self, settings: Any) -> str:
        return (getattr(settings, "llm_models", None) or {}).get(self.id) or self.default_model

    def resolve_model(self, req: LLMRequest, settings: Any) -> str:
        return req.model or self.model(settings)

    def concurrency(self, settings: Any) -> int:
        value = (getattr(settings, "llm_concurrency", None) or {}).get(self.id)
        return max(1, int(value)) if value else self.default_concurrency

    def _semaphore(self, settings: Any) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        limit = self.concurrency(settings)
        entry = self._limits.get(loop)
        if entry is None or entry[0] != limit:  # a changed limit applies to calls started after the change
            entry = (limit, asyncio.Semaphore(limit))
            self._limits[loop] = entry
        return entry[1]

    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        schema: Optional[dict[str, Any]] = None,
        system: str = "",
        settings: Any = None,
        model: Optional[str] = None,
        timeout: Optional[float] = None,
        temperature: float = 0.7,
        max_tokens: int = 8192,
        schema_name: str = "result",
    ) -> str:
        """Common entry point: chat ``messages`` in, text out (JSON text when ``schema`` is given).

        Safe to call from many concurrent tasks; at most ``concurrency(settings)`` calls run at
        once per provider, the rest wait their turn. ``settings`` defaults to the saved settings.
        """
        if settings is None:
            from core.settings import load_settings  # noqa: PLC0415 - avoid an import cycle at module load

            settings = load_settings()
        req = LLMRequest(system=system, messages=messages, schema=schema, schema_name=schema_name,
                         temperature=temperature, max_tokens=max_tokens, model=model)
        wait = timeout if timeout is not None else getattr(settings, "llm_timeout_sec", 120.0)
        return await self.run(req, settings, wait)

    async def run(self, req: LLMRequest, settings: Any, timeout: float) -> str:
        """``generate_json`` under this provider's concurrency limit."""
        async with self._semaphore(settings):
            return await self.generate_json(req, settings, timeout)

    def api_key(self) -> Optional[str]:
        return keystore.get_key(self.id) if self.needs_key else None

    def require_key(self) -> str:
        key = self.api_key()
        if not key:
            raise ProviderError(f"No {self.label} API key saved (Settings → AI Providers).")
        return key

    @abc.abstractmethod
    async def generate_json(self, req: LLMRequest, settings: Any, timeout: float) -> str:
        """One call: JSON text when ``req.schema`` is set (validated by the caller), else plain text.

        Call :meth:`complete` or :meth:`run` instead, which apply the concurrency limit.
        """

    @abc.abstractmethod
    async def test(self, settings: Any) -> TestResult: ...

    async def status(self, settings: Any) -> dict[str, Any]:
        """Cheap, offline status for the provider list (no network calls)."""
        if self.needs_key:
            info = keystore.key_info(self.id)
            return {"state": "ready" if info["set"] else "needs_key", "detail": "" if info["set"] else "Add an API key."}
        return {"state": "configured", "detail": ""}

    def describe(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "kind": self.kind,
            "needs_key": self.needs_key,
            "key_url": self.key_url,
            "default_model": self.default_model,
            "default_concurrency": self.default_concurrency,
            "models": [o.__dict__ for o in self.models],
            "description": self.description,
        }


async def _timed_get(url: str, headers: dict[str, str], timeout: float = 15.0) -> tuple[httpx.Response, int]:
    started = time.perf_counter()
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.get(url, headers=headers)
    return response, int((time.perf_counter() - started) * 1000)


# --------------------------------------------------------------------------- local
class OllamaProvider(LLMProvider):
    id = "ollama"
    label = "Ollama (local)"
    kind = "local"
    default_model = "qwen2.5:7b"
    description = "Runs on this computer. Pick any model you have pulled with `ollama pull`."
    models = [
        ModelOption("qwen2.5:7b", "Qwen 2.5 7B", "fits 8 GB+"),
        ModelOption("qwen3:8b", "Qwen 3 8B", "fits 8 GB+"),
        ModelOption("qwen3:14b", "Qwen 3 14B", "fits 16 GB"),
        ModelOption("llama3.1:8b", "Llama 3.1 8B", "fits 8 GB+"),
        ModelOption("mistral-nemo:12b", "Mistral Nemo 12B", "fits 12 GB+"),
        ModelOption("gemma3:12b", "Gemma 3 12B", "fits 12 GB+"),
    ]

    def model(self, settings: Any) -> str:
        return getattr(settings, "ollama_model", None) or self.default_model

    async def generate_json(self, req: LLMRequest, settings: Any, timeout: float) -> str:
        system = [{"role": "system", "content": req.system}] if req.system else []
        payload: dict[str, Any] = {
            "model": self.resolve_model(req, settings),
            "messages": [*system, *req.messages],
            "stream": False,
            "options": {"temperature": req.temperature},
        }
        if req.schema is not None:
            payload["format"] = req.schema
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(f"{settings.ollama_url.rstrip('/')}/api/chat", json=payload)
                response.raise_for_status()
        except httpx.HTTPError as exc:
            raise _http_error("Ollama", exc) from exc
        return response.json().get("message", {}).get("content", "")

    async def list_models(self, settings: Any) -> list[dict[str, Any]]:
        try:
            response, _ = await _timed_get(f"{settings.ollama_url.rstrip('/')}/api/tags", {}, timeout=5.0)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise _http_error("Ollama", exc) from exc
        out = []
        for entry in response.json().get("models") or []:
            size = entry.get("size") or 0
            details = entry.get("details") or {}
            out.append(
                {
                    "name": entry.get("name") or entry.get("model"),
                    "size_gb": round(size / 1024**3, 1) if size else None,
                    "parameter_size": details.get("parameter_size"),
                    "family": details.get("family"),
                }
            )
        return sorted(out, key=lambda m: str(m["name"]))

    async def test(self, settings: Any) -> TestResult:
        started = time.perf_counter()
        try:
            models = await self.list_models(settings)
        except ProviderError as exc:
            return TestResult(False, f"Ollama isn't reachable at {settings.ollama_url}: {exc}")
        ms = int((time.perf_counter() - started) * 1000)
        names = [str(m["name"]) for m in models]
        want = self.model(settings)
        if want not in names and f"{want}:latest" not in names:
            return TestResult(False, f"Ollama is running but '{want}' isn't pulled. Run: ollama pull {want}", ms, names)
        return TestResult(True, f"Ollama is running with {len(names)} model(s); '{want}' is ready.", ms, names)


def _chat_completions_text(data: dict[str, Any]) -> str:
    choices = data.get("choices") or []
    message = (choices[0] or {}).get("message", {}) if choices else {}
    return message.get("content") or ""


class OpenAICompatibleProvider(LLMProvider):
    """Any local server that speaks the OpenAI Chat Completions API."""

    id = "openai_compat"
    label = "OpenAI-compatible server (local)"
    kind = "local"
    default_model = ""
    description = "LM Studio (http://127.0.0.1:1234/v1), llama.cpp llama-server (http://127.0.0.1:8080/v1) or vLLM (http://127.0.0.1:8000/v1)."
    key_header = "Authorization"

    def base_url(self, settings: Any) -> str:
        return (getattr(settings, "openai_compat_url", None) or "http://127.0.0.1:1234/v1").rstrip("/")

    def api_key(self) -> Optional[str]:
        return keystore.get_key(self.id)  # optional for local servers

    def headers(self) -> dict[str, str]:
        key = self.api_key()
        return {"Authorization": f"Bearer {key}"} if key else {}

    def response_formats(self, req: LLMRequest) -> list[Optional[dict[str, Any]]]:
        if req.schema is None:
            return [None]
        # Not every local server supports json_schema; fall back to JSON mode, then plain prompting.
        return [
            {"type": "json_schema", "json_schema": {"name": req.schema_name, "schema": req.schema, "strict": False}},
            {"type": "json_object"},
            None,
        ]

    def extra_body(self) -> dict[str, Any]:
        return {}

    async def generate_json(self, req: LLMRequest, settings: Any, timeout: float) -> str:
        model = self.resolve_model(req, settings)
        if not model:
            raise ProviderError(f"Pick a model for {self.label}.")
        system = [{"role": "system", "content": req.system}] if req.system else []
        messages = [*system, *req.messages]
        last_exc: Optional[Exception] = None
        key = self.api_key()
        async with httpx.AsyncClient(timeout=timeout) as client:
            for fmt in self.response_formats(req):
                payload: dict[str, Any] = {"model": model, "messages": messages, "temperature": req.temperature, **self.extra_body()}
                if fmt is not None:
                    payload["response_format"] = fmt
                try:
                    response = await client.post(f"{self.base_url(settings)}/chat/completions", json=payload, headers=self.headers())
                    response.raise_for_status()
                    return _chat_completions_text(response.json())
                except httpx.HTTPStatusError as exc:
                    last_exc = exc
                    if exc.response.status_code not in (400, 422):  # only an unsupported format is worth retrying
                        break
                except httpx.HTTPError as exc:
                    last_exc = exc
                    break
        raise _http_error(self.label, last_exc or RuntimeError("no response"), key)

    async def test(self, settings: Any) -> TestResult:
        key = self.api_key()
        try:
            response, ms = await _timed_get(f"{self.base_url(settings)}/models", self.headers())
            response.raise_for_status()
        except httpx.ConnectError:
            return TestResult(False, f"Nothing is answering at {self.base_url(settings)}. Start the server (in LM Studio: Developer → Start server).")
        except httpx.HTTPError as exc:
            return TestResult(False, str(_http_error(self.label, exc, key)))
        names = [str(m.get("id")) for m in response.json().get("data") or [] if m.get("id")]
        want = self.model(settings)
        if want and names and want not in names:
            return TestResult(False, f"Connected, but '{want}' isn't loaded. Available: {', '.join(names[:8])}", ms, names)
        return TestResult(True, f"Connected to {self.base_url(settings)} ({len(names)} model(s)).", ms, names)

    async def status(self, settings: Any) -> dict[str, Any]:
        if not self.model(settings):
            return {"state": "needs_setup", "detail": "Set the server URL and model."}
        return {"state": "configured", "detail": self.base_url(settings)}


# --------------------------------------------------------------------------- cloud
class AnthropicProvider(LLMProvider):
    default_concurrency = 4  # hosted: limited by rate limits, not a local GPU
    id = "anthropic"
    label = "Anthropic (Claude)"
    kind = "cloud"
    needs_key = True
    key_url = "https://console.anthropic.com/settings/keys"
    default_model = "claude-sonnet-5-5"
    description = "Claude by API key (billed by Anthropic per token). Uses a forced tool call for the plan JSON."
    models = [
        ModelOption("claude-sonnet-5-5", "Claude Sonnet 5.5", "balanced"),
        ModelOption("claude-opus-5-5", "Claude Opus 5.5", "most capable"),
        ModelOption("claude-haiku-5-5", "Claude Haiku 5.5", "fastest, cheapest"),
    ]
    base = "https://api.anthropic.com/v1"
    version = "2023-06-01"

    def _headers(self, key: str) -> dict[str, str]:
        return {"x-api-key": key, "anthropic-version": self.version, "content-type": "application/json"}

    async def generate_json(self, req: LLMRequest, settings: Any, timeout: float) -> str:
        key = self.require_key()
        payload: dict[str, Any] = {
            "model": self.resolve_model(req, settings),
            "max_tokens": req.max_tokens,
            "messages": alternating(req.messages),
        }
        if req.system:
            payload["system"] = req.system
        if req.schema is not None:
            tool = {"name": "submit_plan", "description": "Submit the result as structured JSON.", "input_schema": req.schema}
            payload["tools"] = [tool]
            payload["tool_choice"] = {"type": "tool", "name": "submit_plan"}
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(f"{self.base}/messages", json=payload, headers=self._headers(key))
                response.raise_for_status()
        except httpx.HTTPError as exc:
            raise _http_error(self.label, exc, key) from exc
        blocks = response.json().get("content") or []
        if req.schema is None:
            return "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        for block in blocks:
            if block.get("type") == "tool_use":
                return json.dumps(block.get("input") or {})
            if block.get("type") == "text" and block.get("text", "").strip().startswith("{"):
                return block["text"]
        raise ProviderError(f"{self.label} returned no structured output.")

    async def test(self, settings: Any) -> TestResult:
        key = self.api_key()
        if not key:
            return TestResult(False, "No API key saved.")
        try:
            response, ms = await _timed_get(f"{self.base}/models", self._headers(key))
            response.raise_for_status()
        except httpx.HTTPError as exc:
            return TestResult(False, str(_http_error(self.label, exc, key)))
        names = [str(m.get("id")) for m in response.json().get("data") or []]
        return TestResult(True, f"Key accepted ({len(names)} models available).", ms, names)


class OpenAIProvider(LLMProvider):
    default_concurrency = 4  # hosted: limited by rate limits, not a local GPU
    id = "openai"
    label = "OpenAI (ChatGPT models)"
    kind = "cloud"
    needs_key = True
    key_url = "https://platform.openai.com/api-keys"
    default_model = "gpt-6.2-sol"
    description = "OpenAI API by key (billed per token, separate from a ChatGPT subscription). Uses Structured Outputs."
    models = [
        ModelOption("gpt-6.2-sol", "GPT-6.2 Sol", "balanced"),
        ModelOption("gpt-6.2-astra", "GPT-6.2 Astra", "flagship"),
        ModelOption("gpt-6-luna", "GPT-6 Luna", "fastest, cheapest"),
    ]
    base = "https://api.openai.com/v1"

    async def generate_json(self, req: LLMRequest, settings: Any, timeout: float) -> str:
        key = self.require_key()
        payload: dict[str, Any] = {
            "model": self.resolve_model(req, settings),
            "input": req.messages,
            "max_output_tokens": req.max_tokens,
        }
        if req.system:
            payload["instructions"] = req.system
        if req.schema is not None:
            payload["text"] = {
                "format": {"type": "json_schema", "name": req.schema_name, "schema": strict_schema(req.schema), "strict": True}
            }
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(f"{self.base}/responses", json=payload, headers={"Authorization": f"Bearer {key}"})
                response.raise_for_status()
        except httpx.HTTPError as exc:
            raise _http_error(self.label, exc, key) from exc
        data = response.json()
        if isinstance(data.get("output_text"), str):
            return data["output_text"]
        parts = [
            part.get("text", "")
            for item in data.get("output") or []
            if item.get("type") == "message"
            for part in item.get("content") or []
            if part.get("type") == "output_text"
        ]
        if not parts:
            raise ProviderError(f"{self.label} returned no text (refusal or empty output).")
        return "".join(parts)

    async def test(self, settings: Any) -> TestResult:
        key = self.api_key()
        if not key:
            return TestResult(False, "No API key saved.")
        try:
            response, ms = await _timed_get(f"{self.base}/models", {"Authorization": f"Bearer {key}"})
            response.raise_for_status()
        except httpx.HTTPError as exc:
            return TestResult(False, str(_http_error(self.label, exc, key)))
        names = [str(m.get("id")) for m in response.json().get("data") or []]
        return TestResult(True, f"Key accepted ({len(names)} models available).", ms, names)


class GeminiProvider(LLMProvider):
    default_concurrency = 4  # hosted: limited by rate limits, not a local GPU
    id = "gemini"
    label = "Google Gemini"
    kind = "cloud"
    needs_key = True
    key_url = "https://aistudio.google.com/apikey"
    default_model = "gemini-4-hydrogen"
    description = "Gemini API by key from Google AI Studio. Uses JSON mode with a response schema."
    models = [
        ModelOption("gemini-4-hydrogen", "Gemini 4 Hydrogen", "recommended"),
        ModelOption("gemini-4-carbon", "Gemini 4 Carbon", "strongest reasoning"),
        ModelOption("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite", "fastest, cheapest"),
    ]
    base = "https://generativelanguage.googleapis.com/v1beta"

    async def generate_json(self, req: LLMRequest, settings: Any, timeout: float) -> str:
        key = self.require_key()
        contents = [
            {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]} for m in req.messages
        ]
        config: dict[str, Any] = {"temperature": req.temperature, "maxOutputTokens": req.max_tokens}
        if req.schema is not None:
            config.update({"responseMimeType": "application/json", "responseJsonSchema": req.schema})
        payload: dict[str, Any] = {"contents": contents, "generationConfig": config}
        if req.system:
            payload["systemInstruction"] = {"parts": [{"text": req.system}]}
        url = f"{self.base}/models/{self.resolve_model(req, settings)}:generateContent"
        headers = {"x-goog-api-key": key}
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(url, json=payload, headers=headers)
                if response.status_code == 400 and "responseJsonSchema" in response.text:
                    config.pop("responseJsonSchema")  # older model: JSON mode only, the schema is in the prompt
                    response = await client.post(url, json=payload, headers=headers)
                response.raise_for_status()
        except httpx.HTTPError as exc:
            raise _http_error(self.label, exc, key) from exc
        candidates = response.json().get("candidates") or []
        parts = (candidates[0].get("content") or {}).get("parts") or [] if candidates else []
        text = "".join(p.get("text", "") for p in parts)
        if not text:
            raise ProviderError(f"{self.label} returned no text (blocked or empty).")
        return text

    async def test(self, settings: Any) -> TestResult:
        key = self.api_key()
        if not key:
            return TestResult(False, "No API key saved.")
        try:
            response, ms = await _timed_get(f"{self.base}/models", {"x-goog-api-key": key})
            response.raise_for_status()
        except httpx.HTTPError as exc:
            return TestResult(False, str(_http_error(self.label, exc, key)))
        names = [str(m.get("name", "")).removeprefix("models/") for m in response.json().get("models") or []]
        return TestResult(True, f"Key accepted ({len(names)} models available).", ms, names)


class OpenRouterProvider(OpenAICompatibleProvider):
    default_concurrency = 4  # hosted: limited by rate limits, not a local GPU
    id = "openrouter"
    label = "OpenRouter"
    kind = "cloud"
    needs_key = True
    key_url = "https://openrouter.ai/keys"
    default_model = "openai/gpt-6.2-sol"
    description = "One key for many hosted models, including open ones too large for a home GPU (Kimi, DeepSeek, large Qwen)."
    models = [
        ModelOption("openai/gpt-6.2-sol", "OpenAI GPT-6.2 Sol"),
        ModelOption("anthropic/claude-sonnet-5.5", "Claude Sonnet 5.5"),
        ModelOption("google/gemini-4-neon", "Gemini 4 Neon"),
        ModelOption("moonshotai/kimi-k2", "Kimi K2", "1T-parameter open model: server/API only"),
        ModelOption("qwen/qwen3-235b-a22b", "Qwen3 235B", "too large for a 16 GB card"),
        ModelOption("deepseek/deepseek-chat", "DeepSeek V3", "too large for a 16 GB card"),
    ]

    def base_url(self, settings: Any) -> str:
        return "https://openrouter.ai/api/v1"

    def api_key(self) -> Optional[str]:
        return keystore.get_key(self.id)

    def headers(self) -> dict[str, str]:
        key = self.require_key()
        return {"Authorization": f"Bearer {key}", "X-Title": "OpenAuteur"}

    def response_formats(self, req: LLMRequest) -> list[Optional[dict[str, Any]]]:
        if req.schema is None:
            return [None]
        return [{"type": "json_schema", "json_schema": {"name": req.schema_name, "schema": req.schema, "strict": False}}, None]

    async def test(self, settings: Any) -> TestResult:
        key = self.api_key()
        if not key:
            return TestResult(False, "No API key saved.")
        try:
            response, ms = await _timed_get(f"{self.base_url(settings)}/key", {"Authorization": f"Bearer {key}"})
            response.raise_for_status()
        except httpx.HTTPError as exc:
            return TestResult(False, str(_http_error(self.label, exc, key)))
        return TestResult(True, "Key accepted.", ms)

    async def status(self, settings: Any) -> dict[str, Any]:
        return await LLMProvider.status(self, settings)


# --------------------------------------------------------------------------- registry
_PROVIDERS: dict[str, LLMProvider] = {}


def register(provider: LLMProvider) -> LLMProvider:
    _PROVIDERS[provider.id] = provider
    return provider


for _p in (OllamaProvider(), OpenAICompatibleProvider(), AnthropicProvider(), OpenAIProvider(), GeminiProvider(), OpenRouterProvider()):
    register(_p)


def get(provider_id: str) -> LLMProvider:
    try:
        return _PROVIDERS[provider_id]
    except KeyError as exc:
        raise ProviderError(f"Unknown LLM provider '{provider_id}'.") from exc


def all_providers() -> list[LLMProvider]:
    return list(_PROVIDERS.values())


# Open models people ask for that don't fit a 16 GB card: shown in the picker as "server or API".
LARGE_OPEN_MODELS = [
    {"name": "Kimi K2", "params": "1T (32B active)", "via": "OpenRouter (moonshotai/kimi-k2) or Moonshot's API"},
    {"name": "DeepSeek V3 / R1", "params": "671B", "via": "OpenRouter or a multi-GPU vLLM server"},
    {"name": "Qwen3 235B-A22B", "params": "235B", "via": "OpenRouter or a multi-GPU vLLM server"},
    {"name": "Llama 3.1 405B", "params": "405B", "via": "OpenRouter or a hosted server"},
]
