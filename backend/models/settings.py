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
