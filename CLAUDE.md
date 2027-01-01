# Project: OpenAuteur — Open-Source AI-Native NLE & 3D Studio

## Architecture & Core Rules
1. **Contract-First Monorepo:** `shared/timeline_schema.json` is the single source of truth. Never alter timeline fields without updating `shared/timeline_schema.json`, `backend/models/timeline.py`, and `frontend/src/types/timeline.ts` simultaneously. The same applies to settings (`shared/settings.example.json`, `backend/models/settings.py`, `frontend/src/types/api.ts`), plans (`shared/production_plan_schema.json`, `backend/models/plan.py`, `frontend/src/types/plan.ts`) and `shared/README.md`.
2. **Human-in-the-Loop Gate:** The Showrunner LLM NEVER triggers heavy rendering directly. It outputs a `ProductionPlan` JSON first; generation only starts after `POST /api/plan/approve`. The user picks how that approval happens with the Showrunner modes (`frontend/src/lib/showrunnerMode.ts`): **Chat** (no plan, nothing renders, `POST /api/showrunner/chat`), **Plan** (default: user edits and clicks Approve), **Auto** (approves after a visible, stoppable 10 s countdown; editing the plan stops it) and **Bypass** (the app approves the drafted plan at once; a one-time warning; never remembered, so a restart is back in Plan). Every mode still renders only through `POST /api/plan/approve`. Bypass/Auto are UI-only: the backend and MCP tools never auto-approve.
3. **Hardware-Aware & Cross-Platform Compute (`backend/core/gpu_scheduler.py`):**
   - **Backend Detection (`detect_compute_backend()`):** Check `torch.cuda.is_available()` (Windows/Linux NVIDIA -> `cuda:0`, `cuda:1`...), then `torch.backends.mps.is_available()` (macOS Apple Silicon -> `mps`), then fallback to `cpu` (or optional Cloud API).
   - **Single-GPU / Unified Memory Mode (1 CUDA GPU or macOS `mps`):** Execute jobs sequentially, by default visual first (`3D/Sim -> Video/Image -> Thumbnail -> Audio -> Captions`; setting `single_lane_audio` switches audio to first), explicitly clearing VRAM/unified memory (`torch.cuda.empty_cache()` / `torch.mps.empty_cache()` / model unload) between stages.
   - **Multi-GPU Mode (2+ CUDA GPUs):** Pin heavy Diffusion/3D tasks to `primary_visual_device` (`cuda:0`) and run Audio (TTS/Music/Whisper) + LLM tasks concurrently on `secondary_audio_llm_device` (`cuda:1`) or user-assigned device IDs.
4. **Local-First:** Default all workers to local execution (Ollama, ComfyUI, Kokoro, Faster-Whisper, Blender `bpy`). `backend/providers/` may hold optional cloud adapters for rendering, but the Showrunner has no cloud LLM API-key providers (Anthropic, OpenAI, Gemini, OpenRouter were removed).
   - **LLM providers (`backend/providers/llm.py`):** Ollama, OpenAI-compatible local servers (LM Studio, llama-server, vLLM), GGUF from Hugging Face via llama.cpp `llama-server` (`providers/gguf.py`) and the Codex CLI bridge. The OpenAI-compatible server's optional API key lives ONLY in the OS keychain (`providers/keystore.py`), never in `settings.json`, logs, errors or git.
   - **Account linking goes through the provider's own installed app/CLI, never a web login inside OpenAuteur.** Respect each provider's terms (Claude Code and Gemini CLI are not offered; see `providers/llm_cli.py`).
   - **Model choice is never locked:** every model picker lists all models from `shared/model_catalog.json` grouped by VRAM (≤ 6, 8–12, 16, 24, 48+ GB). The detected GPU only marks recommended defaults. Keep each model's licence (`commercial` field) accurate and surface non-commercial weights. macOS entries stay marked untested until run on a Mac.
   - **MCP:** `backend/mcp_server.py` exposes OpenAuteur to MCP clients (LM Studio, Claude Desktop). Its tools must respect the approval gate (rule 2).

## Strict Cross-Platform Rules (Windows, Linux & macOS)
5. **Path Handling:** Always use `pathlib.Path` in Python—NEVER hardcode `/` or `\` string concatenation for filesystem paths. Normalize asset paths to forward-slash relative URLs when sending to the React frontend.
6. **Subprocess Safety:** NEVER use `shell=True` or OS-specific shell commands (`rm -rf`, `export`, `grep`) in `subprocess`. Always pass argument lists (`subprocess.run(["ffmpeg", "-i", ...])`) and use Python's `shutil` and `os.environ`.
7. **Binary & Encoder Auto-Resolution:**
   - Resolve `ffmpeg` and `blender` via `shutil.which()` first, falling back to standard Windows (`C:\Program Files\Blender Foundation\...`), macOS (`/Applications/Blender.app/Contents/MacOS/Blender`), and Linux paths, or a user-configurable `settings.json`.
   - Auto-select FFmpeg hardware video encoders by platform: `h264_nvenc` (NVIDIA), `h264_amf` / `h264_vaapi` (AMD/Intel), `h264_videotoolbox` (macOS), falling back to `libx264`.

## Mandatory Progress Logging (`docs/PROGRESS.md`)
8. **Auto-Update Tracker:** At the end of EVERY completed task or feature slice—before finishing your response—you MUST update `docs/PROGRESS.md`:
   - Check off completed items (`- [ ]` -> `- [x]`) under the lane you worked in (`## Lane A` for frontend/contracts/API work, `## Lane B` for scheduler/workers/renderer work). Claude owns both lanes.
   - Add any newly discovered subtasks or blockers under `### In Progress / Remaining`.
   - Append a concise timestamped bullet under your `### Latest Update Log` summarizing what was built, files modified, and what remains next.
   - Keep each lane's checklist and log inside its own section so the two work streams stay readable.

9. **Prompt Archive & Next-Step Prompts (`docs/PROMPTS.md`):**
   - Whenever you create, refine, or recommend follow-up prompts for subsequent slices, new features, or cross-lane handoffs, append them into `docs/PROMPTS.md` under the matching section (`## Claude Prompts — Lane A` or `## Claude Prompts — Lane B`) with a clear title and timestamp.
   - Never delete or overwrite earlier prompts; append new ones.

## Ownership & Lanes
Claude owns the whole repository, organised into two lanes:
- **Lane A (Claude):** `shared/`, `frontend/` (React + TypeScript + Tailwind + Zustand NLE UI), `backend/api/` (FastAPI routes & WebSocket state sync), `backend/providers/` (LLM providers) and `backend/mcp_server.py`.
- **Lane B (Claude):** `backend/core/` (`gpu_scheduler.py`, devices, binaries, model catalog), `backend/workers/` (ComfyUI, Blender `bpy`, Simulation, Kokoro TTS, Whisper, AudioCraft), `backend/renderer/ffmpeg_compiler.py` and `launch.py`.

## Releases & Updates (read `docs/RELEASING.md` first)
10. **Before bumping a version, building an installer or publishing a release, read `docs/RELEASING.md`.** It lists every file that holds the version number, the branch -> PR -> owner merges -> owner publishes tag `vX.Y.Z` -> GitHub Actions builds the installer flow, and what Claude can and cannot do. The owner works from many machines through the cloud chat: never ask them to move files between machines; the repo and GitHub Actions are the source of truth.

## Run Commands
- Everything (Windows): double-click `OpenAuteur.bat`; any OS: `python launch.py --comfyui <ComfyUI folder>` (starts Ollama/ComfyUI if needed, backend :8000, frontend :5173)
- Backend only: `cd backend && uvicorn main:app --reload --port 8000`
- Frontend only: `cd frontend && npm run dev`
- Tests: `cd backend && python -m pytest`; `cd frontend && npx tsc -b && npx vitest run && npm run build`

## Working Rules
- Ask the user before downloading anything into their environment (model weights, pip/npm packages, installers).
- Keep the landing page (`landing/index.html`, GitHub Pages) current: when a slice changes what users see or can install (platforms, install steps, features), update its text and the "journey so far" roadmap section in the same PR.
- Never commit secrets; never stop the user's running app (ports 8000/5173/8188) without their OK; parallel sessions use their own ports.