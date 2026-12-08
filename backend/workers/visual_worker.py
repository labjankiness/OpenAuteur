"""ComfyUI visual worker: text/image-to-video (Wan 2.1 / LTX) and thumbnails (Flux).

Workflows are ComfyUI graphs exported with *Save (API Format)*. String values may contain
placeholders that are filled per request:

``{{PROMPT}} {{NEGATIVE}} {{SEED}} {{WIDTH}} {{HEIGHT}} {{LENGTH}} {{FPS}} {{FILENAME_PREFIX}} {{CONDITION_IMAGE}}``

A value that is exactly one placeholder is replaced with the typed value (int stays int).
Bundled defaults live in ``comfy_workflows/``; point ``comfy_video_workflow`` /
``comfy_image_workflow`` in Settings at your own exports to use LTX, other Wan sizes, ControlNets, etc.
If ComfyUI is unreachable and ``cloud_provider`` is set, the cloud adapter is used instead.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import random
import uuid
from pathlib import Path
from typing import Any, Optional

import httpx

from providers import get_provider

from .base import GeneratedMedia, WorkerUnavailable

log = logging.getLogger(__name__)

WORKFLOW_DIR = Path(__file__).resolve().parent / "comfy_workflows"
DEFAULT_VIDEO_WORKFLOW = WORKFLOW_DIR / "wan21_t2v_api.json"
DEFAULT_IMAGE_WORKFLOW = WORKFLOW_DIR / "flux_schnell_t2i_api.json"
NEGATIVE_PROMPT = "blurry, low quality, distorted, watermark, text, jpeg artifacts, deformed"
VIDEO_FPS = 16  # Wan 2.1 native frame rate
VIDEO_SIZES = {"16:9": (832, 480), "9:16": (480, 832), "1:1": (624, 624)}
IMAGE_SIZES = {"16:9": (1280, 720), "9:16": (720, 1280), "1:1": (1024, 1024)}
VIDEO_EXTS = {".mp4", ".webm", ".mov", ".mkv", ".gif", ".webp"}


# --------------------------------------------------------------------------- workflow templating
def load_workflow(path: Optional[str], default: Path) -> dict[str, Any]:
    source = Path(path).expanduser() if path else default
    if not source.is_file():
        raise WorkerUnavailable(f"ComfyUI workflow not found: {source}")
    data = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not all(isinstance(v, dict) and "class_type" in v for v in data.values()):
        raise WorkerUnavailable(f"{source} is not an API-format workflow (use 'Save (API Format)' in ComfyUI).")
    return data


def fill_workflow(node: Any, values: dict[str, Any]) -> Any:
    if isinstance(node, dict):
        return {k: fill_workflow(v, values) for k, v in node.items()}
    if isinstance(node, list):
        return [fill_workflow(v, values) for v in node]
    if isinstance(node, str):
        stripped = node.strip()
        if stripped.startswith("{{") and stripped.endswith("}}") and stripped[2:-2] in values:
            return values[stripped[2:-2]]
        for key, value in values.items():
            node = node.replace("{{" + key + "}}", str(value))
        return node
    return node


def wan_length(duration_sec: float, fps: int = VIDEO_FPS) -> int:
    """Wan needs 4k+1 frames."""
    return 4 * max(1, math.ceil(duration_sec * fps / 4)) + 1


# --------------------------------------------------------------------------- ComfyUI client
class ComfyUIClient:
    def __init__(self, base_url: str, client: Optional[httpx.AsyncClient] = None, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.client_id = uuid.uuid4().hex
        self._client = client or httpx.AsyncClient(timeout=timeout)
        self._owns_client = client is None

    async def __aenter__(self) -> "ComfyUIClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def is_alive(self) -> bool:
        try:
            res = await self._client.get(f"{self.base_url}/system_stats", timeout=5.0)
            return res.status_code == 200
        except httpx.HTTPError:
            return False

    async def upload_image(self, path: Path) -> str:
        with path.open("rb") as fh:
            res = await self._client.post(
                f"{self.base_url}/upload/image",
                files={"image": (path.name, fh.read(), "image/png")},
                data={"overwrite": "true"},
            )
        res.raise_for_status()
        body = res.json()
        sub = body.get("subfolder") or ""
        return f"{sub}/{body['name']}" if sub else body["name"]

    async def queue(self, workflow: dict[str, Any]) -> str:
        res = await self._client.post(f"{self.base_url}/prompt", json={"prompt": workflow, "client_id": self.client_id})
        if res.status_code >= 400:
            raise RuntimeError(f"ComfyUI rejected the workflow ({res.status_code}): {res.text[:500]}")
        return res.json()["prompt_id"]

    async def cancel(self, prompt_id: str) -> None:
        """Stop one prompt: drop it from the queue if pending, interrupt it if it is running.

        ``/interrupt`` takes a ``prompt_id`` on current ComfyUI so other users' prompts keep running.
        Best effort: errors are logged, never raised (this runs while a job is being cancelled).
        """
        for path, body in (("/queue", {"delete": [prompt_id]}), ("/interrupt", {"prompt_id": prompt_id})):
            try:
                await self._client.post(f"{self.base_url}{path}", json=body, timeout=5.0)
            except httpx.HTTPError as exc:
                log.warning("ComfyUI %s for %s failed: %s", path, prompt_id, exc)

    async def wait(self, prompt_id: str, timeout_sec: float = 3600, poll_sec: float = 1.0) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_sec
        while loop.time() < deadline:
            res = await self._client.get(f"{self.base_url}/history/{prompt_id}")
            res.raise_for_status()
            entry = res.json().get(prompt_id)
            if entry:
                status = entry.get("status", {})
                if status.get("status_str") == "error":
                    raise RuntimeError(f"ComfyUI execution failed: {json.dumps(status.get('messages', []))[:500]}")
                if status.get("completed", True) and entry.get("outputs"):
                    return entry["outputs"]
            await asyncio.sleep(poll_sec)
        raise TimeoutError(f"ComfyUI job {prompt_id} did not finish in {timeout_sec}s")

    async def download(self, file_info: dict[str, Any], dest: Path) -> Path:
        params = {
            "filename": file_info["filename"],
            "subfolder": file_info.get("subfolder", ""),
            "type": file_info.get("type", "output"),
        }
        dest.parent.mkdir(parents=True, exist_ok=True)
        async with self._client.stream("GET", f"{self.base_url}/view", params=params) as res:
            res.raise_for_status()
            with dest.open("wb") as fh:
                async for chunk in res.aiter_bytes():
                    fh.write(chunk)
        return dest


def output_files(outputs: dict[str, Any]) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    for node_out in outputs.values():
        for key in ("videos", "gifs", "images", "video"):
            for item in node_out.get(key, []) or []:
                if isinstance(item, dict) and "filename" in item and item.get("type", "output") == "output":
                    files.append(item)
    return files


# --------------------------------------------------------------------------- public API
async def _run_workflow(
    base_url: str,
    workflow: dict[str, Any],
    values: dict[str, Any],
    out_stem: Path,
    want_video: bool,
    condition_image: Optional[Path],
    client: Optional[httpx.AsyncClient] = None,
) -> Path:
    async with ComfyUIClient(base_url, client=client) as comfy:
        if not await comfy.is_alive():
            raise ConnectionError(f"ComfyUI is not reachable at {base_url}")
        if condition_image is not None and "{{CONDITION_IMAGE}}" in json.dumps(workflow):
            values = {**values, "CONDITION_IMAGE": await comfy.upload_image(condition_image)}
        prompt_id = await comfy.queue(fill_workflow(workflow, values))
        try:
            outputs = await comfy.wait(prompt_id)
        except asyncio.CancelledError:
            # The job was cancelled: stop the GPU work instead of letting ComfyUI finish it.
            await comfy.cancel(prompt_id)
            raise
        files = output_files(outputs)
        if not files:
            raise RuntimeError("ComfyUI finished without saving any output (needs a Save* node).")
        if want_video:
            videos = [f for f in files if Path(f["filename"]).suffix.lower() in VIDEO_EXTS]
            chosen = videos[0] if videos else files[0]
        else:
            chosen = files[0]
        return await comfy.download(chosen, out_stem.with_suffix(Path(chosen["filename"]).suffix.lower()))


async def generate_video(
    prompt: str,
    duration_sec: float,
    aspect_ratio: str,
    out_stem: Path,
    comfyui_url: str,
    workflow_path: Optional[str] = None,
    condition_image: Optional[Path] = None,
    cloud_provider: Optional[str] = None,
    seed: Optional[int] = None,
    client: Optional[httpx.AsyncClient] = None,
) -> GeneratedMedia:
    width, height = VIDEO_SIZES.get(aspect_ratio, VIDEO_SIZES["16:9"])
    values = {
        "PROMPT": prompt,
        "NEGATIVE": NEGATIVE_PROMPT,
        "SEED": seed if seed is not None else random.randint(0, 2**31 - 1),
        "WIDTH": width,
        "HEIGHT": height,
        "LENGTH": wan_length(duration_sec),
        "FPS": VIDEO_FPS,
        "FILENAME_PREFIX": f"openauteur/{out_stem.name}",
        "CONDITION_IMAGE": "",
    }
    try:
        workflow = load_workflow(workflow_path, DEFAULT_VIDEO_WORKFLOW)
        path = await _run_workflow(comfyui_url, workflow, values, out_stem, True, condition_image, client)
    except (ConnectionError, httpx.ConnectError) as exc:
        provider = get_provider(cloud_provider)
        if provider is None:
            raise WorkerUnavailable(f"{exc}. Start ComfyUI or configure a cloud provider.") from exc
        log.info("ComfyUI unreachable; using cloud provider %s", provider.name)
        path = await provider.generate_video(prompt, duration_sec, width, height, out_stem, condition_image)
    return GeneratedMedia(path, None)


async def generate_image(
    prompt: str,
    aspect_ratio: str,
    out_stem: Path,
    comfyui_url: str,
    workflow_path: Optional[str] = None,
    cloud_provider: Optional[str] = None,
    seed: Optional[int] = None,
    client: Optional[httpx.AsyncClient] = None,
) -> GeneratedMedia:
    width, height = IMAGE_SIZES.get(aspect_ratio, IMAGE_SIZES["16:9"])
    values = {
        "PROMPT": prompt,
        "NEGATIVE": NEGATIVE_PROMPT,
        "SEED": seed if seed is not None else random.randint(0, 2**31 - 1),
        "WIDTH": width,
        "HEIGHT": height,
        "LENGTH": 1,
        "FPS": VIDEO_FPS,
        "FILENAME_PREFIX": f"openauteur/{out_stem.name}",
        "CONDITION_IMAGE": "",
    }
    try:
        workflow = load_workflow(workflow_path, DEFAULT_IMAGE_WORKFLOW)
        path = await _run_workflow(comfyui_url, workflow, values, out_stem, False, None, client)
    except (ConnectionError, httpx.ConnectError) as exc:
        provider = get_provider(cloud_provider)
        if provider is None:
            raise WorkerUnavailable(f"{exc}. Start ComfyUI or configure a cloud provider.") from exc
        path = await provider.generate_image(prompt, width, height, out_stem)
    return GeneratedMedia(path, None)


def unload() -> None:
    """Models live inside the ComfyUI process; use its /free endpoint via :func:`free_comfy_memory`."""


async def free_comfy_memory(comfyui_url: str) -> None:
    """Ask ComfyUI to unload models and free VRAM (used between scheduler stages)."""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            await client.post(f"{comfyui_url.rstrip('/')}/free", json={"unload_models": True, "free_memory": True})
    except httpx.HTTPError:
        pass
