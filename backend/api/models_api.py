"""``/api/models``: the model catalog with install status, the active hardware profile, and click-to-download.

* ``GET /api/models`` — tasks, tiers, every catalog model with ``installed`` / ``missing_files`` /
  ``missing_nodes`` (checked against the running ComfyUI and Ollama), the profile (detected tier, chosen model per
  task, ComfyUI flags and whether the running ComfyUI has them) and the download list.
* ``POST /api/models/download`` ``{"model_id"}`` — downloads that model's ComfyUI files into
  ``<comfyui_dir>/models/<folder>/``. Only ever started by the user's click; never automatic.
* ``GET /api/models/downloads`` — progress; ``POST /api/models/downloads/{id}/cancel``.
* ``POST /api/models/custom`` ``{"task", "base", "repo", "file", "name"}`` — add a Hugging Face file (e.g. a GGUF) that
  runs on a bundled model's workflow. Only reads the file's size from Hugging Face; nothing is downloaded.
  ``DELETE /api/models/custom/{id}`` removes it from the list (files on disk stay).

Files come only from the catalog's URLs; each is written to ``<name>.part`` and renamed when complete. A failed,
cancelled or truncated download keeps its ``.part``: the next attempt resumes it with an HTTP ``Range`` request (a
server that ignores ``Range`` restarts the file from zero). A catalog file with a ``sha256`` is verified before the
rename; a mismatch deletes the ``.part`` and fails the download.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import shutil
import time
import uuid
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Optional

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core import model_catalog
from models.settings import AppSettings

from .settings_store import load_settings, save_settings

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/models", tags=["models"])

ALLOWED_FOLDERS = {"checkpoints", "diffusion_models", "unet", "text_encoders", "vae", "loras", "upscale_models", "clip_vision"}
ClientFactory = Callable[[], httpx.AsyncClient]


def _default_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=120.0), follow_redirects=True)


client_factory: ClientFactory = _default_client  # tests replace this with a MockTransport client


def comfyui_models_dir(settings: AppSettings) -> Optional[Path]:
    """``<ComfyUI folder>/models`` from Settings (``comfyui_dir``) or ``OPENAUTEUR_COMFYUI_DIR`` (the launcher's)."""
    folder = getattr(settings, "comfyui_dir", None) or os.environ.get("OPENAUTEUR_COMFYUI_DIR")
    if not folder:
        return None
    models = Path(folder).expanduser() / "models"
    return models if models.is_dir() else None


def _basename(name: str) -> str:
    return PurePosixPath(name.replace("\\", "/")).name


# --------------------------------------------------------------------------- downloads
class DownloadManager:
    """One background download per model; progress kept in memory for ``GET /api/models/downloads``."""

    def __init__(self) -> None:
        self.items: dict[str, dict[str, Any]] = {}
        self.tasks: dict[str, asyncio.Task[None]] = {}

    def list(self) -> list[dict[str, Any]]:
        return sorted(self.items.values(), key=lambda d: d["started_at"], reverse=True)

    def active_for(self, model_id: str) -> Optional[dict[str, Any]]:
        return next((d for d in self.items.values() if d["model_id"] == model_id and d["status"] in {"queued", "running"}), None)

    def start(self, model: dict[str, Any], models_dir: Path, factory: ClientFactory) -> dict[str, Any]:
        files = [f for f in model.get("files", []) if f.get("url")]
        if not files:
            raise ValueError(f"{model['name']} has no files OpenAuteur can download.")
        for f in files:
            if f["folder"] not in ALLOWED_FOLDERS or _basename(f["file"]) != f["file"]:
                raise ValueError(f"Refusing to write {f['folder']}/{f['file']}.")
        if self.active_for(model["id"]):
            raise ValueError(f"{model['name']} is already downloading.")
        missing = [f for f in files if not (models_dir / f["folder"] / f["file"]).is_file()]
        # A partial download from an earlier attempt is resumed, so only the rest needs disk space.
        need = sum(int(f.get("size_gb", 0) * 1e9) for f in missing)
        have = sum(_part_size(models_dir / f["folder"] / f["file"]) for f in missing)
        free = shutil.disk_usage(models_dir).free
        left = max(need - have, 0)
        if left and free < left * 1.05:
            raise ValueError(f"Not enough disk space: {left / 1e9:.1f} GB needed, {free / 1e9:.1f} GB free on {models_dir}.")
        item = {
            "id": uuid.uuid4().hex[:12],
            "model_id": model["id"],
            "name": model["name"],
            "status": "queued",
            "error": None,
            "bytes_total": need,
            "bytes_done": 0,
            "started_at": time.time(),
            "finished_at": None,
            "files": [
                {"folder": f["folder"], "file": f["file"], "url": f["url"], "status": "pending" if f in missing else "present",
                 "bytes_total": int(f.get("size_gb", 0) * 1e9), "bytes_done": 0, "sha256": (f.get("sha256") or "").lower() or None,
                 "resumed_from": 0}
                for f in files
            ],
        }
        self.items[item["id"]] = item
        self.tasks[item["id"]] = asyncio.get_running_loop().create_task(self._run(item, models_dir, factory))
        return item

    def cancel(self, download_id: str) -> dict[str, Any]:
        item = self.items.get(download_id)
        if item is None:
            raise KeyError(download_id)
        task = self.tasks.get(download_id)
        if task is not None and not task.done():
            task.cancel()
        return item

    async def _run(self, item: dict[str, Any], models_dir: Path, factory: ClientFactory) -> None:
        item["status"] = "running"
        try:
            async with factory() as client:
                for entry in item["files"]:
                    if entry["status"] == "present":
                        continue
                    await self._fetch(client, item, entry, models_dir / entry["folder"] / entry["file"])
            item["status"] = "done"
        except asyncio.CancelledError:
            item["status"] = "cancelled"
            raise
        except (httpx.HTTPError, OSError, ValueError) as exc:
            item["status"] = "failed"
            item["error"] = f"{type(exc).__name__}: {exc}"[:300]
            log.warning("Model download %s failed: %s", item["model_id"], exc)
        finally:
            item["finished_at"] = time.time()

    @staticmethod
    async def _fetch(client: httpx.AsyncClient, item: dict[str, Any], entry: dict[str, Any], dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        entry["status"] = "running"
        offset = _part_size(dest)
        try:
            headers = {"Range": f"bytes={offset}-"} if offset else {}
            async with client.stream("GET", entry["url"], headers=headers) as res:
                if res.status_code == 416 and offset:
                    # Nothing left to send: the .part is either complete (verified below) or out of date.
                    total = _range_total(res.headers.get("content-range"))
                    if total != offset:
                        part.unlink(missing_ok=True)
                        raise ValueError(f"{dest.name}: the partial file did not match the server's; try again")
                    _count(item, entry, offset, offset, offset)
                else:
                    res.raise_for_status()
                    resumed = offset > 0 and res.status_code == 206
                    if not resumed:
                        offset = 0  # the server ignored Range (or there was no partial file): start over
                    length = int(res.headers.get("content-length") or 0)
                    total = (_range_total(res.headers.get("content-range")) or offset + length) if length else 0
                    _count(item, entry, offset, total, offset)
                    with part.open("ab" if resumed else "wb") as fh:
                        async for chunk in res.aiter_bytes(1 << 20):
                            fh.write(chunk)
                            entry["bytes_done"] += len(chunk)
                            item["bytes_done"] += len(chunk)
            if total and entry["bytes_done"] != total:
                raise ValueError(f"{dest.name}: got {entry['bytes_done']} of {total} bytes (run it again to resume)")
            if entry.get("sha256"):
                entry["status"] = "verifying"
                digest = await asyncio.to_thread(sha256_of, part)
                if digest != entry["sha256"]:
                    part.unlink(missing_ok=True)
                    raise ValueError(f"{dest.name}: checksum mismatch, the file was discarded")
            os.replace(part, dest)
            entry["status"] = "done"
        except BaseException:
            entry["status"] = "failed"  # the .part stays so the next try resumes it (only a bad checksum deletes it)
            raise


def _part_size(dest: Path) -> int:
    part = dest.with_name(dest.name + ".part")
    try:
        return part.stat().st_size if part.is_file() else 0
    except OSError:
        return 0


def _range_total(content_range: Optional[str]) -> int:
    """Total size from ``Content-Range: bytes 100-199/1000`` or ``bytes */1000`` (0 when absent or unknown)."""
    try:
        return int((content_range or "").rsplit("/", 1)[-1])
    except ValueError:
        return 0


def _count(item: dict[str, Any], entry: dict[str, Any], done: int, total: int, resumed_from: int) -> None:
    """Start a file's counters at what is already on disk and replace the catalog's size estimate by the real one."""
    entry["bytes_done"] = done
    entry["resumed_from"] = resumed_from
    item["bytes_done"] += done
    if total:
        item["bytes_total"] += total - entry["bytes_total"]
        entry["bytes_total"] = total


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


downloads = DownloadManager()


# --------------------------------------------------------------------------- status
async def _comfy_state(settings: AppSettings, client: httpx.AsyncClient, folders: set[str], nodes: set[str]) -> dict[str, Any]:
    base = settings.comfyui_url.rstrip("/")
    state: dict[str, Any] = {"reachable": False, "argv": None, "listings": {}, "nodes": {}}
    try:
        res = await client.get(f"{base}/system_stats")
        res.raise_for_status()
        state["reachable"] = True
        state["argv"] = (res.json().get("system") or {}).get("argv")
        for folder in sorted(folders):
            res = await client.get(f"{base}/models/{folder}")
            state["listings"][folder] = {_basename(str(n)) for n in res.json()} if res.status_code == 200 else None
        for node in sorted(nodes):
            res = await client.get(f"{base}/object_info/{node}")
            state["nodes"][node] = res.status_code == 200 and bool(res.json())
    except (httpx.HTTPError, ValueError) as exc:
        state["error"] = type(exc).__name__
    return state


async def _ollama_models(settings: AppSettings, client: httpx.AsyncClient) -> Optional[list[str]]:
    try:
        res = await client.get(f"{settings.ollama_url.rstrip('/')}/api/tags")
        res.raise_for_status()
        return [str(m.get("name")) for m in res.json().get("models", []) if isinstance(m, dict)]
    except (httpx.HTTPError, ValueError, AttributeError):
        return None


def missing_flags(recommended: list[str], argv: Optional[list[str]]) -> Optional[list[str]]:
    """Recommended ``--flags`` absent from the running ComfyUI's command line (None when unknown)."""
    if argv is None:
        return None
    return [flag for flag in recommended if flag.startswith("--") and flag not in argv]


def model_status(model: dict[str, Any], comfy: dict[str, Any], ollama: Optional[list[str]]) -> dict[str, Any]:
    engine = model.get("engine")
    if engine == "comfyui":
        if not comfy["reachable"]:
            return {"installed": None, "missing_files": [], "missing_nodes": []}
        files = []
        for f in model.get("files", []):
            listing = comfy["listings"].get(f.get("check_folder") or model_catalog_alias(f["folder"]))
            if listing is None or f["file"] not in listing:
                files.append({"folder": f["folder"], "file": f["file"], "size_gb": f.get("size_gb"), "optional": bool(f.get("preset"))})
        nodes = [n for n in model.get("requires_nodes", []) if not comfy["nodes"].get(n["class_type"], False)]
        required_missing = [f for f in files if not f["optional"]]
        return {"installed": not required_missing and not nodes, "missing_files": files, "missing_nodes": nodes}
    if engine == "ollama":
        if ollama is None:
            return {"installed": None, "missing_files": [], "missing_nodes": []}
        tag = model.get("engine_model", model["id"])
        return {"installed": tag in ollama or f"{tag}:latest" in ollama, "missing_files": [], "missing_nodes": []}
    return {"installed": None if model.get("download") == "on_first_use" else True, "missing_files": [], "missing_nodes": []}


def model_catalog_alias(folder: str) -> str:
    return "diffusion_models" if folder == "unet" else folder


async def models_overview(settings: AppSettings, compute: dict[str, Any], client: Optional[httpx.AsyncClient] = None) -> dict[str, Any]:
    catalog = model_catalog.catalog_for(settings)
    profile = model_catalog.build_profile(settings, compute, catalog)
    folders = {f.get("check_folder") or model_catalog_alias(f["folder"]) for m in catalog["models"] for f in m.get("files", [])}
    nodes = {n["class_type"] for m in catalog["models"] for n in m.get("requires_nodes", [])}
    own = client is None
    client = client or httpx.AsyncClient(timeout=3.0)
    try:
        comfy, ollama = await asyncio.gather(_comfy_state(settings, client, folders, nodes), _ollama_models(settings, client))
    finally:
        if own:
            await client.aclose()
    models_dir = comfyui_models_dir(settings)
    return {
        "catalog_version": catalog["catalog_version"],
        "checked": catalog.get("checked"),
        "tasks": catalog["tasks"],
        "tiers": catalog["tiers"],
        "models": [{**m, "vram_group": model_catalog.vram_group(m, catalog), **model_status(m, comfy, ollama)}
                   for m in catalog["models"]],
        "custom_bases": model_catalog.custom_bases(catalog),
        "profile": profile,
        "comfyui": {
            "reachable": comfy["reachable"],
            "argv": comfy["argv"],
            "recommended_flags": profile["comfyui_flags"],
            "missing_flags": missing_flags(profile["comfyui_flags"], comfy["argv"]),
            "models_dir": models_dir.as_posix() if models_dir else None,
        },
        "downloads": downloads.list(),
    }


# --------------------------------------------------------------------------- routes
class DownloadRequest(BaseModel):
    model_id: str


@router.get("")
async def get_models() -> dict[str, Any]:
    from .hardware import detect_compute

    return await models_overview(load_settings(), detect_compute().model_dump())


@router.get("/downloads")
def get_downloads() -> list[dict[str, Any]]:
    return downloads.list()


@router.post("/download")
async def start_download(body: DownloadRequest) -> dict[str, Any]:
    model = model_catalog.find_model(body.model_id, load_settings())
    if model is None:
        raise HTTPException(404, f"Unknown model {body.model_id!r}")
    if model.get("engine") != "comfyui":
        hint = {"ollama": "Pull it from the AI providers section (ollama pull).",
                "none": "Nothing to download."}.get(model.get("download", ""), "It downloads itself the first time it is used.")
        raise HTTPException(400, f"{model['name']} is not a ComfyUI model. {hint}")
    models_dir = comfyui_models_dir(load_settings())
    if models_dir is None:
        raise HTTPException(400, "Set the ComfyUI folder in Settings → Models first (the folder that contains models/).")
    try:
        return downloads.start(model, models_dir, client_factory)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class CustomModelRequest(BaseModel):
    task: str
    base: str
    repo: str
    file: str
    name: Optional[str] = None


async def hf_file_size(repo: str, file: str) -> int:
    """Size in bytes of a file on Hugging Face (HEAD on its resolve URL); raises ValueError when it isn't there."""
    url = f"https://huggingface.co/{repo}/resolve/main/{file}"
    async with client_factory() as client:
        res = await client.head(url, follow_redirects=False)
        if res.status_code in (401, 403):
            raise ValueError("That repo is gated or private on Hugging Face; OpenAuteur can only download public files.")
        if res.status_code == 404:
            raise ValueError(f"{file} was not found in {repo}.")
        size = res.headers.get("x-linked-size") or res.headers.get("content-length")
        if res.status_code >= 400 or not size:
            raise ValueError(f"Hugging Face answered {res.status_code} for {file}.")
        return int(size)


@router.post("/custom")
async def add_custom_model(body: CustomModelRequest) -> dict[str, Any]:
    settings = load_settings()
    try:
        model_catalog.validate_custom(body.task, body.base, body.repo.strip(), body.file.strip())
        size = await hf_file_size(body.repo.strip(), body.file.strip())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Could not reach Hugging Face: {type(exc).__name__}") from exc
    slug = PurePosixPath(body.file).stem.lower().replace(" ", "-")
    item = {"id": f"{model_catalog.CUSTOM_PREFIX}{slug}", "task": body.task, "base": body.base, "repo": body.repo.strip(),
            "file": body.file.strip(), "name": (body.name or "").strip() or PurePosixPath(body.file).name,
            "size_gb": round(size / 1e9, 2)}
    settings.custom_models = [m for m in settings.custom_models if m.get("id") != item["id"]] + [item]
    save_settings(settings)
    return {"model": item, "custom_models": settings.custom_models}


@router.delete("/custom/{model_id:path}")
def remove_custom_model(model_id: str) -> dict[str, Any]:
    settings = load_settings()
    if not any(m.get("id") == model_id for m in settings.custom_models):
        raise HTTPException(404, "Unknown custom model")
    settings.custom_models = [m for m in settings.custom_models if m.get("id") != model_id]
    settings.model_choices = {k: v for k, v in settings.model_choices.items() if v != model_id}
    save_settings(settings)
    return {"custom_models": settings.custom_models, "model_choices": settings.model_choices}


@router.post("/downloads/{download_id}/cancel")
def cancel_download(download_id: str) -> dict[str, Any]:
    try:
        return downloads.cancel(download_id)
    except KeyError as exc:
        raise HTTPException(404, "Unknown download") from exc
