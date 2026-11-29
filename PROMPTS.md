# OpenAuteur — Agent Prompts & Next-Step Queue

## Claude Prompts (Frontend NLE, Contracts & FastAPI Routes)
*Claude: Append any newly generated follow-up prompts or handoff prompts inside this section.*

### [Kickoff] Prompt A — Slice 1 & 2 (Contracts, API & NLE UI)
> Read `CLAUDE.md` and `shared/timeline_schema.json`. Your strict ownership is `shared/`, `frontend/`, and `backend/api/`. Follow all cross-platform rules in `CLAUDE.md` (`pathlib.Path` only, no `shell=True`, normalized URLs for frontend media). Do NOT write worker implementations inside `backend/workers/`—import clean interface stubs from them instead.
>
> Build Slice 1 & 2 of **OpenAuteur**:
> 1. **TypeScript & Pydantic Contracts:** Generate matching types in `frontend/src/types/timeline.ts` and `backend/models/timeline.py` from `shared/timeline_schema.json`.
> 2. **FastAPI + WebSocket Shell (`backend/api/`):**
>    - `GET /api/hardware` (returns OS platform, detected compute backend—CUDA devices, Apple Silicon `mps`, or CPU—and allows toggling Single-GPU vs. Dual-GPU lane assignment in Settings, plus custom binary paths for FFmpeg/Blender).
>    - `POST /api/plan/generate` (calls local Ollama to output a structured Production Plan JSON with scenes, audio/captions, optional 3D/sim flags, and thumbnail prompt).
>    - `POST /api/plan/approve` (sends the user-approved plan to the GPU scheduler and streams live progress over WebSockets).
> 3. **React NLE Workspace (`frontend/`):**
>    - **Left Panel:** Media Bin (assets + generated thumbnail preview) & AI Showrunner Chat (with a **Plan Approval Card** where the user can edit prompts or toggle 3D/Sim before clicking "Approve & Render").
>    - **Center Panel:** Preview Monitor with `16:9` / `9:16` / `1:1` aspect switcher, safe-zone overlays, and X/Y/Scale controls.
>    - **Right Panel:** Clip Inspector (Regenerate Clip, Extend +3s, Volume dB, Transitions, Keyframes).
>    - **Bottom Panel:** Multi-track timeline (`Overlay/Captions`, `B-Roll`, `Video`, `Voiceover`, `SFX`, `Music`) using Zustand, complete with Playhead scrubbing, Zoom, Snap toggle, Mute/Solo/Lock, Razor/Split (`C`), Trim, and an Export MP4 button.
>
> **Mandatory Final Step:** Before ending every turn where you complete a task, update `## Lane A` in `PROGRESS.md` (checking off finished items, listing remaining tasks, and logging what changed) and append any newly created next-step prompts into `## Claude Prompts` in `PROMPTS.md` without touching Antigravity's sections.

---

## Antigravity Prompts (Multi-GPU Scheduler, Workers & FFmpeg)
*Antigravity: Append any newly generated follow-up prompts or handoff prompts inside this section.*

### [Kickoff] Prompt B — Cross-Platform GPU Scheduler, AI/3D Workers & FFmpeg
> Read `CLAUDE.md` and `shared/timeline_schema.json`. Your strict ownership is `backend/core/`, `backend/workers/`, and `backend/renderer/`. Do NOT touch `frontend/`. Strictly follow all cross-platform rules in `CLAUDE.md` for Windows, Linux, and macOS (`pathlib.Path` everywhere, no `shell=True`, argument-list `subprocess` calls, and OS-aware binary/encoder resolution).
>
> Build the cross-platform local GPU execution engine and workers for **OpenAuteur** matching `shared/timeline_schema.json`:
> 1. **Hardware-Aware Compute Scheduler (`backend/core/gpu_scheduler.py`):**
>    - Implement `detect_compute_backend()` supporting NVIDIA CUDA (`cuda:0`, `cuda:1`...), Apple Silicon MPS (`mps`), and CPU fallback.
>    - Implement an async DAG queue with `mock_mode=True` support for fast testing: if only 1 CUDA GPU or macOS `mps` exists, run `Audio/Captions -> 3D/Sim -> Visual/Thumbnail` sequentially with explicit memory cleanup (`torch.cuda.empty_cache()` / `torch.mps.empty_cache()`) between tasks. If 2+ CUDA GPUs exist, run `Visual/3D/Sim` on `primary_visual_device` (`cuda:0`) in parallel with `Audio/Captions` on `secondary_audio_llm_device` (`cuda:1`).
> 2. **Modular Cross-Platform Workers (`backend/workers/`):**
>    - `visual_worker.py`: Async client for local ComfyUI API (`127.0.0.1:8188`) supporting Text/Image-to-Video (Wan 2.1 / LTX) and thumbnail generation (Flux), plus a clean `CloudProvider` fallback interface.
>    - `blender_3d_worker.py`: Auto-locates the Blender executable across Windows, macOS, and Linux (`shutil.which` + standard install paths / `settings.json`) and runs headless Blender (`blender -b -P script.py`) when `requires_3d` or `requires_sim` is `true` to generate camera-tracked depth/normal passes or rigid-body simulation renders.
>    - `audio_worker.py`: Generates narration via local TTS (Kokoro/F5), BGM/SFX stems, and word-level timestamps via `faster-whisper` for the `overlay_text` caption track.
> 3. **Cross-Platform FFmpeg NLE Compiler (`backend/renderer/ffmpeg_compiler.py`):**
>    - Auto-resolves `ffmpeg` and selects the best hardware H.264 encoder for the host OS (`h264_nvenc`, `h264_amf`, `h264_vaapi`, `h264_videotoolbox`, or `libx264` fallback).
>    - Takes any valid `timeline_schema.json`, applies cuts, trims, crossfades, audio volume/ducking, and burned-in captions using safe `pathlib.Path` inputs, and renders the final MP4.
>
> **Mandatory Final Step:** Before ending every turn where you complete a task, update `## Lane B` in `PROGRESS.md` (checking off finished items, listing remaining tasks, and logging what changed) and append any newly created next-step prompts into `## Antigravity Prompts` in `PROMPTS.md` without touching Claude's sections.