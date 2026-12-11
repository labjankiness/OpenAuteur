"""``/api/ai/*``: Showrunner LLM providers (status, API keys, test connection, model lists).

API keys go straight into the OS keychain (``providers.keystore``) and are never returned:
responses carry only ``{"set": bool, "last4": str | null}``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, Optional

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from models.settings import AppSettings
from providers import keystore
from providers import llm as llm_providers
from providers import gguf, model_catalog

from .settings_store import load_settings

log = logging.getLogger(__name__)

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


# --------------------------------------------------------------------------- A11: GGUF from Hugging Face + llama-server
def _gguf_error(exc: gguf.GgufError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


@router.get("/gguf")
def gguf_status() -> dict[str, Any]:
    """llama-server availability, downloaded GGUF files, suggestions and the running server."""
    settings = load_settings()
    binary = gguf.resolve_llama_server(settings)
    return {
        "llama_server": {**binary.model_dump(), "found": binary.path is not None},
        "install_help": gguf.install_help(),
        "gguf_dir": gguf.gguf_dir(settings).as_posix(),
        "downloaded": gguf.list_downloaded(settings),
        "suggested": gguf.suggestions(),
        "server": gguf.server.status(),
        "port": settings.llama_server_port,
    }


@router.get("/gguf/files")
async def gguf_files(repo: str) -> dict[str, Any]:
    """The .gguf files in a Hugging Face repo (asked for by the user's "List files" click)."""
    try:
        gguf.check_names(repo, "x.gguf")
    except gguf.GgufError as exc:
        raise _gguf_error(exc) from exc
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            response = await client.get(f"{gguf.HF_BASE}/api/models/{repo}/tree/main")
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Couldn't reach Hugging Face: {type(exc).__name__}") from exc
    if response.status_code in (401, 403, 404):
        raise HTTPException(status_code=404, detail=f"Hugging Face has no public repo {repo!r} (private or gated repos aren't supported yet).")
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=f"Hugging Face returned HTTP {response.status_code}.")
    files = gguf.parse_tree(response.json())
    return {"repo": repo, "files": files, "ollama_tags": {f["file"]: gguf.ollama_tag(repo, f["file"]) for f in files}}


class GgufBody(BaseModel):
    repo: str = Field(min_length=3, max_length=200)
    file: str = Field(min_length=6, max_length=220)


@router.post("/gguf/download")
async def gguf_download(body: GgufBody) -> StreamingResponse:
    """Download one .gguf after the user clicked Download; streams NDJSON ``{completed, total, percent, done}``."""
    settings = load_settings()
    try:
        url = gguf.download_url(body.repo, body.file)
        target = gguf.local_path(settings, body.repo, body.file)
    except gguf.GgufError as exc:
        raise _gguf_error(exc) from exc

    async def lines() -> Any:
        if target.is_file():
            yield json.dumps({"status": "already downloaded", "done": True, "path": target.as_posix()}) + "\n"
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=120.0), follow_redirects=True) as client:
                async with client.stream("GET", url) as response:
                    if response.status_code >= 400:
                        yield json.dumps({"error": f"Hugging Face returned HTTP {response.status_code} for {body.file}.", "done": True}) + "\n"
                        return
                    total = int(response.headers.get("content-length") or 0)
                    completed, last_pct = 0, -1.0
                    with part.open("wb") as fh:
                        async for chunk in response.aiter_bytes(1024 * 1024):
                            fh.write(chunk)
                            completed += len(chunk)
                            pct = round(100 * completed / total, 1) if total else None
                            if pct is None or pct - last_pct >= 0.5:
                                last_pct = pct if pct is not None else last_pct
                                yield json.dumps({"status": "downloading", "completed": completed, "total": total, "percent": pct, "done": False}) + "\n"
            if total and completed != total:
                yield json.dumps({"error": "The download was cut short. Try again.", "done": True}) + "\n"
                return
            part.replace(target)
        except (httpx.HTTPError, OSError) as exc:
            yield json.dumps({"error": f"Download failed: {type(exc).__name__}: {exc}", "done": True}) + "\n"
            return
        finally:
            if part.exists() and not target.exists():
                try:
                    part.unlink()
                except OSError as exc:
                    log.warning("Could not remove partial download %s: %s", part, exc)
        yield json.dumps({"status": "success", "done": True, "path": target.as_posix(), "percent": 100.0}) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson")


@router.post("/gguf/start")
async def gguf_start(body: GgufBody) -> dict[str, Any]:
    """Start llama-server with a downloaded GGUF and point the openai_compat provider at it."""
    settings = load_settings()
    try:
        model_path = gguf.local_path(settings, body.repo, body.file)
    except gguf.GgufError as exc:
        raise _gguf_error(exc) from exc
    if not model_path.is_file():
        raise HTTPException(status_code=404, detail="Download that file first.")
    binary = gguf.resolve_llama_server(settings)
    if binary.path is None:
        help_ = gguf.install_help()
        raise HTTPException(status_code=409, detail=f"llama-server isn't installed. Get it with `{help_['command']}` or from {help_['url']}.")
    alias = model_path.stem
    port = settings.llama_server_port
    try:
        command = gguf.server.start(binary.path, model_path, port, alias)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Couldn't start llama-server: {exc}") from exc
    await asyncio.sleep(0.5)  # catch an immediate crash (bad file, port in use)
    status = gguf.server.status()
    if not status["running"]:
        raise HTTPException(status_code=500, detail=f"llama-server stopped right away (exit {status['exit_code']}). {status['log'][-300:]}")
    from .hardware import put_settings

    url = f"http://127.0.0.1:{port}/v1"
    saved = put_settings(settings.model_copy(update={"openai_compat_url": url, "llm_models": {**settings.llm_models, "openai_compat": alias}}))
    return {"server": status, "command": command, "openai_compat_url": saved.openai_compat_url, "model": alias,
            "note": "Loading can take a minute for large models; use Test connection on the OpenAI-compatible server."}


@router.post("/gguf/stop")
def gguf_stop() -> dict[str, Any]:
    return {"stopped": gguf.server.stop(), "server": gguf.server.status()}
