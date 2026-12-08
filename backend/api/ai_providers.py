"""``/api/ai/*``: Showrunner LLM providers (status, API keys, test connection, model lists).

API keys go straight into the OS keychain (``providers.keystore``) and are never returned:
responses carry only ``{"set": bool, "last4": str | null}``.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Optional

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from models.settings import AppSettings
from providers import keystore
from providers import llm as llm_providers
from providers import model_catalog

from .settings_store import load_settings

router = APIRouter(prefix="/api/ai", tags=["ai"])


def _provider(provider_id: str) -> llm_providers.LLMProvider:
    try:
        return llm_providers.get(provider_id)
    except llm_providers.ProviderError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


async def _entry(provider: llm_providers.LLMProvider, settings: Any) -> dict[str, Any]:
    try:
        status = await provider.status(settings)
    except Exception as exc:  # noqa: BLE001 - one broken provider must not hide the list
        status = {"state": "error", "detail": f"{type(exc).__name__}: {exc}"}
    key = keystore.key_info(provider.id) if provider.needs_key or provider.id == "openai_compat" else None
    return {**provider.describe(), "model": provider.model(settings), "status": status, "key": key}


@router.get("/providers")
async def list_providers() -> dict[str, Any]:
    settings = load_settings()
    providers = llm_providers.all_providers()
    entries = await asyncio.gather(*(_entry(p, settings) for p in providers))
    ok, why = keystore.available()
    return {
        "providers": entries,
        "keychain": {"available": ok, "detail": why},
        "large_open_models": llm_providers.LARGE_OPEN_MODELS,
        "plan_provider": settings.llm_provider,
        "polish_provider": settings.llm_polish_provider,
        "fallbacks": settings.llm_fallbacks,
    }


class KeyBody(BaseModel):
    key: str = Field(min_length=1, max_length=512)


@router.put("/providers/{provider_id}/key")
def save_key(provider_id: str, body: KeyBody) -> dict[str, Any]:
    provider = _provider(provider_id)
    if not (provider.needs_key or provider.id == "openai_compat"):
        raise HTTPException(status_code=400, detail=f"{provider.label} doesn't use an API key.")
    try:
        keystore.set_key(provider.id, body.key)
    except keystore.KeystoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return keystore.key_info(provider.id)


@router.delete("/providers/{provider_id}/key")
def delete_key(provider_id: str) -> dict[str, Any]:
    provider = _provider(provider_id)
    try:
        keystore.delete_key(provider.id)
    except keystore.KeystoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return keystore.key_info(provider.id)


class TestBody(BaseModel):
    # Unsaved settings from the Settings dialog, so a URL/model can be tested before saving
    settings: Optional[AppSettings] = None


@router.post("/providers/{provider_id}/test")
async def test_provider(provider_id: str, body: Optional[TestBody] = None) -> dict[str, Any]:
    """Cheap check (model list / key check / CLI sign-in status); generates nothing."""
    settings = body.settings if body and body.settings else load_settings()
    result = await _provider(provider_id).test(settings)
    return {"ok": result.ok, "message": result.message, "latency_ms": result.latency_ms, "models": result.models[:200]}


@router.get("/ollama/models")
async def ollama_models(url: Optional[str] = None) -> dict[str, Any]:
    provider = llm_providers.get("ollama")
    settings = load_settings()
    if url:
        settings = settings.model_copy(update={"ollama_url": url})
    try:
        models = await provider.list_models(settings)  # type: ignore[attr-defined]
    except llm_providers.ProviderError as exc:
        return {"reachable": False, "detail": str(exc), "models": [], "suggested": [o.__dict__ for o in provider.models]}
    return {"reachable": True, "detail": "", "models": models, "suggested": [o.__dict__ for o in provider.models]}


# --------------------------------------------------------------------------- A11: chat model picker
async def _lmstudio_models(settings: Any) -> dict[str, Any]:
    """Models the OpenAI-compatible server (LM Studio by default) lists at ``/v1/models``."""
    provider = llm_providers.get("openai_compat")
    url = provider.base_url(settings)  # type: ignore[attr-defined]
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            response = await client.get(f"{url}/models", headers=provider.headers())  # type: ignore[attr-defined]
            response.raise_for_status()
    except httpx.HTTPError as exc:
        return {"reachable": False, "url": url, "detail": f"{type(exc).__name__}", "models": []}
    names = [str(m.get("id")) for m in response.json().get("data") or [] if isinstance(m, dict) and m.get("id")]
    # LM Studio also lists embedding models; they can't chat
    names = [n for n in names if "embed" not in n.lower()]
    return {"reachable": True, "url": url, "detail": "", "models": sorted(names)}


@router.get("/chat-models")
async def chat_models() -> dict[str, Any]:
    """Chat models grouped by VRAM need, the recommended one for this GPU, and what's installed."""
    from .hardware import detect_compute

    settings = load_settings()
    vram = model_catalog.visual_vram_gb(detect_compute())
    ollama = llm_providers.get("ollama")
    try:
        installed = await ollama.list_models(settings)  # type: ignore[attr-defined]
        ollama_info = {"reachable": True, "detail": "", "installed": [m["name"] for m in installed]}
    except llm_providers.ProviderError as exc:
        ollama_info = {"reachable": False, "detail": str(exc), "installed": []}
    lmstudio = await _lmstudio_models(settings)
    tier = model_catalog.tier_for_vram(vram)
    return {
        "gpu_vram_gb": vram,
        "tier": tier,
        "recommended": tier["recommended"],
        "groups": model_catalog.grouped(vram, set(ollama_info["installed"])),
        "ollama": ollama_info,
        "lmstudio": lmstudio,
        "current": {"ollama": settings.ollama_model, "openai_compat": settings.llm_models.get("openai_compat", "")},
    }


OLLAMA_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-/]{0,120}(:[A-Za-z0-9._\-]{1,60})?$")


class PullBody(BaseModel):
    model: str = Field(min_length=1, max_length=200)


@router.post("/ollama/pull")
async def ollama_pull(body: PullBody) -> StreamingResponse:
    """Pull an Ollama model after the user clicked "Pull"; streams NDJSON progress lines.

    Each line is ``{"status", "completed", "total", "percent"}``; the last one has ``"done": true``
    (or ``"error"``). Nothing is downloaded unless the user asked for this model.
    """
    if not OLLAMA_NAME_RE.fullmatch(body.model):
        raise HTTPException(status_code=400, detail="That doesn't look like an Ollama model name.")
    settings = load_settings()
    url = f"{settings.ollama_url.rstrip('/')}/api/pull"

    async def lines() -> Any:
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=None)) as client:
                async with client.stream("POST", url, json={"model": body.model, "stream": True}) as response:
                    if response.status_code >= 400:
                        text = (await response.aread()).decode("utf-8", "replace")[:300]
                        yield json.dumps({"error": f"Ollama returned HTTP {response.status_code}: {text}", "done": True}) + "\n"
                        return
                    async for raw in response.aiter_lines():
                        if not raw.strip():
                            continue
                        try:
                            data = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        if data.get("error"):
                            yield json.dumps({"error": str(data["error"]), "done": True}) + "\n"
                            return
                        total, completed = data.get("total") or 0, data.get("completed") or 0
                        yield json.dumps(
                            {
                                "status": data.get("status", ""),
                                "total": total,
                                "completed": completed,
                                "percent": round(100 * completed / total, 1) if total else None,
                                "done": data.get("status") == "success",
                            }
                        ) + "\n"
        except httpx.HTTPError as exc:
            yield json.dumps({"error": f"Ollama isn't reachable at {settings.ollama_url}: {type(exc).__name__}", "done": True}) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson")
