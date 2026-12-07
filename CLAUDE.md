# Project: OpenAuteur — Open-Source AI-Native NLE & 3D Studio

## Architecture & Core Rules
1. **Contract-First Monorepo:** `shared/timeline_schema.json` is the single source of truth. Never alter timeline fields without updating `shared/timeline_schema.json`, `backend/models/timeline.py`, and `frontend/src/types/timeline.ts` simultaneously.
2. **Human-in-the-Loop Gate:** The Showrunner LLM NEVER triggers heavy rendering directly. It outputs a `ProductionPlan` JSON first; generation only starts after `POST /api/plan/approve`.
3. **Hardware-Aware & Cross-Platform Compute (`backend/core/gpu_scheduler.py`):**
   - **Backend Detection (`detect_compute_backend()`):** Check `torch.cuda.is_available()` (Windows/Linux NVIDIA -> `cuda:0`, `cuda:1`...), then `torch.backends.mps.is_available()` (macOS Apple Silicon -> `mps`), then fallback to `cpu` (or optional Cloud API).
   - **Single-GPU / Unified Memory Mode (1 CUDA GPU or macOS `mps`):** Execute jobs sequentially (`Audio/Captions -> 3D/Sim -> Video/Image`), explicitly clearing VRAM/unified memory (`torch.cuda.empty_cache()` / `torch.mps.empty_cache()` / model unload) between stages.
   - **Multi-GPU Mode (2+ CUDA GPUs):** Pin heavy Diffusion/3D tasks to `primary_visual_device` (`cuda:0`) and run Audio (TTS/Music/Whisper) + LLM tasks concurrently on `secondary_audio_llm_device` (`cuda:1`) or user-assigned device IDs.
4. **Local-First, Cloud-Optional:** Default all workers to local execution (Ollama, ComfyUI, Kokoro, Faster-Whisper, Blender `bpy`). Support optional Cloud API adapters via `backend/providers/`.

## Strict Cross-Platform Rules (Windows, Linux & macOS)
5. **Path Handling:** Always use `pathlib.Path` in Python—NEVER hardcode `/` or `\` string concatenation for filesystem paths. Normalize asset paths to forward-slash relative URLs when sending to the React frontend.
6. **Subprocess Safety:** NEVER use `shell=True` or OS-specific shell commands (`rm -rf`, `export`, `grep`) in `subprocess`. Always pass argument lists (`subprocess.run(["ffmpeg", "-i", ...])`) and use Python's `shutil` and `os.environ`.
7. **Binary & Encoder Auto-Resolution:**
   - Resolve `ffmpeg` and `blender` via `shutil.which()` first, falling back to standard Windows (`C:\Program Files\Blender Foundation\...`), macOS (`/Applications/Blender.app/Contents/MacOS/Blender`), and Linux paths, or a user-configurable `settings.json`.
   - Auto-select FFmpeg hardware video encoders by platform: `h264_nvenc` (NVIDIA), `h264_amf` / `h264_vaapi` (AMD/Intel), `h264_videotoolbox` (macOS), falling back to `libx264`.

## Mandatory Progress Logging (`PROGRESS.md`)
8. **Auto-Update Tracker:** At the end of EVERY completed task or feature slice—before finishing your response—you MUST update `PROGRESS.md`:
   - Check off completed items (`- [ ]` -> `- [x]`) under the lane you worked in (`## Lane A` for frontend/contracts/API work, `## Lane B` for scheduler/workers/renderer work). Claude owns both lanes.
   - Add any newly discovered subtasks or blockers under `### In Progress / Remaining`.
   - Append a concise timestamped bullet under your `### Latest Update Log` summarizing what was built, files modified, and what remains next.
   - Keep each lane's checklist and log inside its own section so the two work streams stay readable.

9. **Prompt Archive & Next-Step Prompts (`PROMPTS.md`):**
   - Whenever you create, refine, or recommend follow-up prompts for subsequent slices, new features, or cross-lane handoffs, append them into `PROMPTS.md` under the matching section (`## Claude Prompts — Lane A` or `## Claude Prompts — Lane B`) with a clear title and timestamp.
   - Never delete or overwrite earlier prompts; append new ones.

## Ownership & Lanes
Claude owns the whole repository, organised into two lanes:
- **Lane A (Claude):** `shared/`, `frontend/` (React + TypeScript + Tailwind + Zustand NLE UI), and `backend/api/` (FastAPI routes & WebSocket state sync).
- **Lane B (Claude):** `backend/core/gpu_scheduler.py`, `backend/workers/` (ComfyUI, Blender `bpy`, Simulation, Kokoro TTS, Whisper), and `backend/renderer/ffmpeg_compiler.py`.

## Run Commands
- Backend: `cd backend && uvicorn main:app --reload --port 8000`
- Frontend: `cd frontend && npm run dev`