"""Pydantic v2 mirror of ``shared/settings.example.json``.

Persisted at ``backend/settings.json`` (git-ignored).
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .timeline import GpuMode

# Cloud API-key providers (and the CLI rows that pointed to them) that earlier versions offered. They were
# removed; a saved settings.json that still names one is cleaned up on load so plans fall back to Ollama.
RETIRED_LLM_PROVIDERS = frozenset({"anthropic", "openai", "gemini", "openrouter", "claude_cli", "gemini_cli"})


class AppSettings(BaseModel):
    model_config = ConfigDict(extra="allow")

    gpu_mode: GpuMode = "auto"
    primary_visual_device: str = "cuda:0"
    secondary_audio_llm_device: str = "cuda:1"
    mock_mode: bool = False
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
    # Render speed (Prompt B7). "fast" = step-distillation LoRA, ~8 steps at cfg 1; "quality" = 30 steps, cfg 6
    # "quality" by default: safe to monetise. "fast" needs the CausVid LoRA (CC BY-NC-SA, not for monetised videos).
    video_preset: Literal["fast", "quality"] = "quality"
    # Pro overrides; null = the preset's value. Resolution: "360p" | "480p" | "720p" (Wan 2.1 1.3B is trained at 480p)
    video_steps: Optional[int] = None
    video_cfg: Optional[float] = None
    video_resolution: Optional[Literal["360p", "480p", "720p"]] = None
    # LoRA file in ComfyUI models/loras used by the fast preset; null = the bundled CausVid 1.3B name
    video_fast_lora: Optional[str] = None
    # "frame" = best frame of the rendered video (seconds); "flux" = Flux image (minutes, loads another model)
    thumbnail_source: Literal["frame", "flux"] = "frame"
    # Without a usable second accelerator: run narration/music/SFX/captions after the video ("after_visual",
    # shows the picture sooner) or before it ("before_visual")
    single_lane_audio: Literal["after_visual", "before_visual"] = "after_visual"
    # --- Showrunner LLM providers (backend/providers/llm.py). API keys live in the OS keychain, never here.
    # Provider for plan drafting: ollama | openai_compat | codex_cli (cloud API-key providers were removed)
    llm_provider: str = "ollama"
    # Provider for prompt polishing; null = same as llm_provider
    llm_polish_provider: Optional[str] = None
    # Tried in order when the chosen provider fails; the template plan comes last (if allowed)
    llm_fallbacks: list[str] = Field(default_factory=lambda: ["ollama"])
    # Model per provider id (ollama uses ollama_model); missing = the provider's default
    llm_models: dict[str, str] = Field(default_factory=dict)
    # Base URL of a local OpenAI-compatible server (LM Studio, llama.cpp llama-server, vLLM)
    openai_compat_url: str = "http://127.0.0.1:1234/v1"
    llm_timeout_sec: float = Field(default=300.0, gt=0, le=900)
    # --- GGUF chat models from Hugging Face run by llama.cpp llama-server (A11; providers/gguf.py)
    # Folder for downloaded .gguf files; null = backend/gguf_models
    gguf_dir: Optional[str] = None
    # llama-server executable; null = auto-resolve (PATH, then standard install locations)
    llama_server_path: Optional[str] = None
    # Port OpenAuteur starts llama-server on (bound to 127.0.0.1)
    llama_server_port: int = Field(default=8081, ge=1024, le=65535)
    # --- Hardware tiers & per-task models (Prompt B10, shared/model_catalog.json)
    # Catalog model id per task (plan_llm, video, image, tts, captions, music, sfx, upscale); missing = tier default
    model_choices: dict[str, str] = Field(default_factory=dict)
    # ComfyUI install folder (holds models/); used by the model Download buttons. null = OPENAUTEUR_COMFYUI_DIR
    comfyui_dir: Optional[str] = None
    # Models the user added from Hugging Face: {id, task, base, repo, file, name, size_gb}. ``base`` is the catalog
    # model whose bundled workflow loads the file (e.g. a Wan GGUF on the Wan 2.1 14B graph). Added via POST /api/models/custom.
    custom_models: list[dict[str, Any]] = Field(default_factory=list)
    # Update check (B13): GET /api/updates asks GitHub Releases whether a newer OpenAuteur exists (cached ~6 h). It never
    # downloads or installs anything; false = opt out, no request is made.
    check_updates: bool = True

    @model_validator(mode="after")
    def _drop_retired_llm_providers(self) -> "AppSettings":
        """Point settings saved by older versions away from the removed cloud providers."""
        if self.llm_provider in RETIRED_LLM_PROVIDERS:
            self.llm_provider = "ollama"
        if self.llm_polish_provider in RETIRED_LLM_PROVIDERS:
            self.llm_polish_provider = None
        if any(p in RETIRED_LLM_PROVIDERS for p in self.llm_fallbacks):
            self.llm_fallbacks = [p for p in self.llm_fallbacks if p not in RETIRED_LLM_PROVIDERS] or ["ollama"]
        if any(p in RETIRED_LLM_PROVIDERS for p in self.llm_models):
            self.llm_models = {k: v for k, v in self.llm_models.items() if k not in RETIRED_LLM_PROVIDERS}
        return self
