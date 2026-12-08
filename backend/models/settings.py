"""Pydantic v2 mirror of ``shared/settings.example.json``.

Persisted at ``backend/settings.json`` (git-ignored).
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict

from .timeline import GpuMode


class AppSettings(BaseModel):
    model_config = ConfigDict(extra="allow")

    gpu_mode: GpuMode = "auto"
    primary_visual_device: str = "cuda:0"
    secondary_audio_llm_device: str = "cuda:1"
    mock_mode: bool = True
    ffmpeg_path: Optional[str] = None
    blender_path: Optional[str] = None
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:7b"
    comfyui_url: str = "http://127.0.0.1:8188"
    # ComfyUI workflows exported with "Save (API Format)"; null = bundled templates in backend/workers/comfy_workflows/
    comfy_video_workflow: Optional[str] = None
    comfy_image_workflow: Optional[str] = None
    # TTF/OTF used for burned-in captions; null = OS default font
    caption_font_path: Optional[str] = None
    # Registered name in backend/providers/ used when local ComfyUI is unreachable; null = local only
    cloud_provider: Optional[str] = None
    # Python of a separate venv with AudioCraft (it pins an old torch); null = the backend's own Python
    audiocraft_python: Optional[str] = None
    # AudioCraft checkpoints (Hugging Face id or local folder); null = facebook/musicgen-small / facebook/audiogen-medium
    musicgen_model: Optional[str] = None
    audiogen_model: Optional[str] = None
