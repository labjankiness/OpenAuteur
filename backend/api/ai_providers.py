"""``/api/ai/*``: Showrunner LLM providers (status, API keys, test connection, model lists).

API keys go straight into the OS keychain (``providers.keystore``) and are never returned:
responses carry only ``{"set": bool, "last4": str | null}``.
"""

from __future__ import annotations

import asyncio
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from models.settings import AppSettings
from providers import keystore
from providers import llm as llm_providers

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
