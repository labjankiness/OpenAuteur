# OpenAuteur — Agent Prompts & Next-Step Queue

## Claude Prompts — Lane A (Frontend NLE, Contracts & FastAPI Routes)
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
> **Mandatory Final Step:** Before ending every turn where you complete a task, update `## Lane A` in `PROGRESS.md` (checking off finished items, listing remaining tasks, and logging what changed) and append any newly created next-step prompts into `## Claude Prompts — Lane A` in `PROMPTS.md`.

### [2026-11-29] Prompt A2 — Verify & Polish the NLE Frontend
> Read `CLAUDE.md`, `PROGRESS.md` (Lane A) and `shared/README.md`. In `frontend/`, run `npm install`, `npm run typecheck`, `npm test` and `npm run build`, and fix every error without changing contract fields. Start the backend (`cd backend && uvicorn main:app --reload --port 8000`) and the frontend (`npm run dev`), then click-test end to end: concept → draft plan → edit → Approve & Render → live WebSocket progress turns clips `ready`; razor (`C`), trim, snap, mute/solo/lock, undo/redo, keyframes, aspect switcher, media import + drag-to-track, Settings (GPU mode, binary paths). Then add: (1) preview audio playback for `voiceover`/`sfx`/`music` clips that honours mute/solo and `volume_db`; (2) project save/load via new `backend/api` routes `GET/PUT /api/projects/{project_id}` persisting the timeline JSON under `backend/projects/<id>/timeline.json`; (3) WebSocket reconnect with backoff. Update `## Lane A` in `PROGRESS.md` and append follow-ups here.

### [2026-11-29] Lane B Interface Contract — Interfaces the Lane A API Imports
> *(Reference for Claude's Lane B work.)* `backend/api/scheduler_bridge.py` and `backend/api/hardware.py` import these when they exist and fall back to a mock otherwise:
> - `core.gpu_scheduler.detect_compute_backend() -> dict` → `{"backend": "cuda"|"mps"|"cpu", "devices": [{"id": "cuda:0", "name": str, "memory_gb": float}], "torch_available": bool}` (a bare device string is also accepted).
> - `core.gpu_scheduler.GPUScheduler(mock_mode: bool = True, gpu_config: dict | None = None)` with `async run_timeline(timeline: dict, emit, clip_ids: list[str] | None = None) -> dict`. It receives/returns a Timeline dict (`shared/timeline_schema.json` v1.1.0), sets each clip's `status`/`source_path`, and only processes `clip_ids` when they're given (per-clip Regenerate). `emit` is `async (dict) -> None` taking ProgressEvent fields (`stage` ∈ `audio|captions|3d|sim|visual|thumbnail`, `task_id`, `clip_id`, `status` ∈ `running|completed|failed`, `progress` 0–1, `device`, `message`). The API adds `job_id`/`kind` and sends the final `done` event itself.
> - `renderer.ffmpeg_compiler.compile_timeline(timeline: dict, output_path: pathlib.Path, emit, ffmpeg_path: str | None = None) -> pathlib.Path` (async preferred). Honour `track_state` (skip muted tracks; if any track is solo, render only soloed tracks), `volume_db`, `source_in_sec`, `transition_in`, and `keyframes`.
> - `source_path` values may be absolute; the API normalizes paths under `backend/projects/` into forward-slash relative paths for the frontend. Settings live in `backend/settings.json` (shape: `shared/settings.example.json`), so workers should read `ffmpeg_path`/`blender_path`/`comfyui_url` from there.

### [2026-12-07] Prompt A3 — Transitions Preview, Clip UX & Lane B Integration
> Read `CLAUDE.md`, `PROGRESS.md` (Lane A) and `shared/README.md`. Lane A only (`shared/`, `frontend/`, `backend/api/`). (1) Render `transition_in` in the Preview Monitor (`crossfade` blends with the previous clip on the same track, `fade_black`/`dip_white` via overlay opacity, `wipe_left` via clip-path), using the clip's first 0.5s. (2) Timeline UX: multi-select (Shift-click), copy/paste (Ctrl+C/V at playhead), ripple delete (Shift+Delete), and waveform thumbnails for audio clips with a `source_path`. (3) Once Lane B ships `core/gpu_scheduler.py` and `renderer/ffmpeg_compiler.py`, run the full stack with `mock_mode=false`, confirm `scheduler_bridge.py` picks them up (`GET /api/status`), and fix any contract mismatch in `shared/` together with both mirrors. Keep backend `pytest` and frontend `tsc`/`vitest`/`build` green, update `## Lane A` in `PROGRESS.md`, and append follow-ups here.

### [2026-12-08] Prompt A4 — Group Editing, Linked Captions & Timeline Polish
> Read `CLAUDE.md`, `PROGRESS.md` (Lane A) and `shared/README.md`. Lane A only unless noted. (1) Group drag: moving any clip of a multi-selection moves the whole selection (one undo step, snapping on the dragged clip, locked tracks excluded). (2) Marquee selection: drag on empty lane space to box-select clips. (3) Linked ripple: an option (toolbar toggle, default on) so ripple delete on `voiceover` also shifts its `caption` clips on `overlay_text` that fall after the cut. (4) Show transition length on the timeline (0.5 s wedge instead of the fixed marker) and a hover preview of the transition type. (5) Keep pure logic in `lib/timelineOps.ts` with vitest coverage; keep backend `pytest` and frontend `tsc`/`vitest`/`build` green; click-test in the browser; update `## Lane A` in `PROGRESS.md` and append follow-ups here.

### [2026-12-08] Prompt A5 — Adjustable Transitions & Faster Editing
> Read `CLAUDE.md`, `PROGRESS.md` (Lane A) and `shared/README.md`. Mostly Lane A; section 1 touches the contract and the compiler. (1) Per-clip transition length: add `transition_duration_sec` (default 0.5, 0.1-3.0) to `shared/timeline_schema.json`, `backend/models/timeline.py` and `frontend/src/types/timeline.ts` together (bump the schema minor version), use it in the Preview Monitor, the timeline wedge (drag its edge to resize) and `renderer/ffmpeg_compiler.py` (replacing `TRANSITION_SEC`). (2) Alt-drag duplicates the dragged clip or selection. (3) Alt+←/→ nudges the selection by one frame (Shift = 1 s), one undo step per key press. (4) Right-click context menu on clips: Split here, Duplicate, Copy, Delete, Ripple delete, Transition ▸. Keep pure logic in `lib/timelineOps.ts` with vitest coverage, keep backend `pytest` and frontend `tsc`/`vitest`/`build` green, click-test in the browser, update `## Lane A` in `PROGRESS.md` and append follow-ups here.

---

## Claude Prompts — Lane B (Multi-GPU Scheduler, Workers & FFmpeg)
*Claude: Append Lane B follow-up prompts inside this section.*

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
> **Mandatory Final Step:** Before ending every turn where you complete a task, update `## Lane B` in `PROGRESS.md` (checking off finished items, listing remaining tasks, and logging what changed) and append any newly created next-step prompts into `## Claude Prompts — Lane B` in `PROMPTS.md`.

### [2026-12-07] Prompt B2 — Real-Engine Verification & Hardening
> Read `CLAUDE.md`, `PROGRESS.md` (Lane B) and `shared/README.md`. With FFmpeg installed: run a mock-mode render (placeholder media) and export it via the UI. Fix any filter-graph errors in `backend/renderer/ffmpeg_compiler.py` until the MP4 plays with crossfades, captions and ducked music. Then try each installed engine with `mock_mode=false`: Kokoro + faster-whisper (`pip install -r backend/requirements-ai.txt`), Blender (`render_passes.py` on 4.x and 5.x), and ComfyUI with the bundled Wan 2.1 / Flux workflows. Fix node names/inputs in `backend/workers/comfy_workflows/` against the installed ComfyUI. Add animated scale keyframes to the compiler, a true `wipe_left` (`xfade`-style mask), and job cancellation that propagates into ComfyUI (`/interrupt`) and subprocesses. Keep backend `pytest` and frontend checks green, update `## Lane B` in `PROGRESS.md`, and append follow-ups here.


### [2026-12-07] Prompt B3 — Real Models on the RTX 5060 Ti + RX 580 Rig
> Read `CLAUDE.md`, `PROGRESS.md` (Lane B) and `backend/requirements-ai.txt`. The FFmpeg export and Blender passes are already verified (see Lane B log), so skip those parts of Prompt B2. In `backend/.venv`, install PyTorch with CUDA 12.8 wheels (needed for the RTX 5060 Ti / Blackwell), then `kokoro`, `soundfile` and `faster-whisper`. Confirm `GET /api/hardware` reports `torch_available: true` with `cuda:0` + `dml:1`. Run a render with `mock_mode=false`: narration and captions on the audio lane (CPU, in parallel with video), video on `cuda:0` via ComfyUI. Verify the bundled Wan 2.1 / Flux workflows against the installed ComfyUI and fix node names/inputs. Measure the dual-lane speed-up against `gpu_mode=single`. Optionally put MusicGen in a separate venv, and run Ollama on the RX 580 with its Vulkan backend. Keep all tests green, update `## Lane B` in `PROGRESS.md`, and append follow-ups here.

### [2026-12-08] Prompt B4 — Responsive Workers & Faster Starts
> Read `CLAUDE.md`, `PROGRESS.md` (Lane B) and `shared/README.md`. Lane B only (`backend/core/`, `backend/workers/`, `backend/renderer/`). (1) Run Kokoro TTS, faster-whisper and AudioCraft in a worker subprocess (argument-list launch, `core/proc.py` cancel semantics) so a cancelled job stops them immediately and their memory is returned to the OS. (2) Warm starts: keep a persistent audio worker process between jobs and stop importing torch at backend startup (lazy import), measuring the startup time before and after. (3) AudioCraft in its own venv (it pins old torch), selected via a `settings.json` path, with the music/SFX tasks routed to it. (4) Verify `render_passes.py` on Blender 4.x if available, else document the minimum version. Keep backend `pytest` and frontend checks green, update `## Lane B` in `PROGRESS.md`, and append follow-ups here.

### [2026-12-08] Prompt B5 — Pre-warming, SFX & Worker Health
> Read `CLAUDE.md`, `PROGRESS.md` (Lane B) and `shared/README.md`. Lane B, plus a small API hook in `backend/api/`. (1) Pre-warm: when `POST /api/plan/generate` returns a plan that has narration/music, start the audio worker in the background and preload the models it will need (new `preload` op), so the user's approval doesn't wait for the 1-2 min cold start; never start rendering before `POST /api/plan/approve`. (2) Run AudioGen (SFX) through the AudioCraft venv end to end and tune the default model (AudioGen-medium is ~6 GB; consider a smaller default with a setting). (3) Worker health in `GET /api/status`: audio worker pid/interpreter/loaded models/idle timeout, ComfyUI reachability, and a warning when `audiocraft_python` is unset but music/SFX clips exist. (4) Show that status in the Settings modal (Lane A touch: read-only). Keep backend `pytest` and frontend checks green, update `## Lane B` in `PROGRESS.md`, and append follow-ups here.
