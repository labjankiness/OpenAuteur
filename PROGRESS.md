# OpenAuteur — Project Progress & Task Tracker

## Overall Milestone Status
- [ ] **Slice 1:** Contract (`timeline_schema.json`), NLE Timeline UI & FFmpeg Exporter
- [ ] **Slice 2:** Showrunner LLM Plan Generation & Human Approval Gate
- [ ] **Slice 3:** Hardware-Aware GPU Scheduler & Local Workers (Audio, 3D/Sim, Video)
- [ ] **Slice 4:** Agentic Timeline Editing & Optional Cloud API Fallback

---

## Lane A: Frontend NLE, Contracts & FastAPI Routes (Owner: Claude)
*Claude: Log frontend/contract/API progress inside this `## Lane A` section.*

### Completed
- [x] Initial repository contract (`CLAUDE.md`, `GEMINI.md`, `shared/timeline_schema.json`, `PROGRESS.md`)
- [x] Contract v1.1.0: `shared/timeline_schema.json` (+`schema_version`, `track_state`, clip `source_in_sec`/`text`/`volume_db`), new `shared/production_plan_schema.json`, `shared/progress_event_schema.json`, `shared/settings.example.json`, field/enum reference `shared/README.md`
- [x] Generate `frontend/src/types/timeline.ts` and `backend/models/timeline.py` from `shared/timeline_schema.json` (+ `plan`, `events`, `settings` mirrors)
- [x] FastAPI routes (`GET /api/hardware`, `GET/PUT /api/settings`, `POST /api/plan/generate`, `POST /api/plan/approve`, `POST /api/clips/{id}/regenerate`, `POST /api/export`, `GET /api/jobs/{id}`, `GET /api/media`, `POST /api/media/upload`, `WS /ws/progress`) — 12 pytest tests passing
- [x] React NLE Workspace: Left Panel (Media Bin + Showrunner Chat + Plan Approval Card)
- [x] React NLE Workspace: Center Panel (Preview Monitor with `16:9`/`9:16`/`1:1` switcher, safe zones, X/Y/Scale)
- [x] React NLE Workspace: Right Panel (Clip Inspector: Regenerate, Extend +3s, Volume, Transitions, Keyframes)
- [x] React NLE Workspace: Bottom Panel (Multi-track Zustand timeline, Playhead, Zoom, Snap, Mute/Solo/Lock, Razor/Split, Trim, Export button)
- [x] Repo moved off Google Drive to a local disk. `npm ci` works in place now, and the Drive blocker is resolved
- [x] Prompt A2: preview audio playback (voiceover/SFX/music, honours mute/solo + `volume_db`), project save/load (`GET /api/projects`, `GET/PUT /api/projects/{id}`; New/Open/Save menu, Ctrl+S, unsaved marker, reopen-last-project, auto-save on approve), WebSocket reconnect with exponential backoff + resume of running jobs after a page reload
- [x] `scheduler_bridge.py` now uses Lane B's `GPUScheduler` / `compile_timeline` (mock only as fallback); Whisper-retimed captions flow back into the UI via `mergeServerTimeline`
- [x] Frontend verified (Node 26.13.1 LTS): `tsc --noEmit` clean, 12/12 vitest, `vite build` OK. Browser click-test against the mock backend passed: concept → template plan → Approve & Render → WS progress → all clips `ready`; Inspector, razor `C` + Ctrl+Z, Export (expected Lane B missing error), and Settings all work, with no console errors. `frontend/package-lock.json` committed

### In Progress / Remaining
- [ ] Preview rendering of `transition_in` (shown as a marker on the timeline only)
- [x] Git "dubious ownership" on `R:` resolved (user added `safe.directory`)
- [ ] No git remote is configured; add one (e.g. GitHub) before pushing. Local branch is `master`
- [ ] Jobs live in backend memory: a backend restart drops running jobs (the UI then forgets them). Consider persisting job state if long renders need to survive restarts

### Latest Update Log (Claude)
- **[Init]:** Baseline files created. Ready to scaffold types, API routes, and NLE UI.
- **[2026-11-29] Prompt A (Slice 1 & 2):** Contract bumped to v1.1.0 (additive only: `schema_version`, `track_state`, `source_in_sec`, `text`, `volume_db`) and new plan/progress/settings contracts + `shared/README.md`. Backend: `backend/main.py`, `backend/models/{timeline,plan,events,settings}.py`, `backend/api/{hardware,showrunner,plan_builder,routes,jobs,scheduler_bridge,paths,settings_store}.py`, `backend/requirements.txt`, `backend/tests/` (12 passing). The HITL gate is enforced: `/plan/generate` only returns a draft, and `/plan/approve` is the only plan→render entry point. Until Lane B ships, the API runs a mock DAG (Audio/Captions → 3D/Sim → Visual → Thumbnail) via `scheduler_bridge.py`. Export reports a clear failure until `renderer/ffmpeg_compiler.py` exists. Frontend: Vite + React 19 + TS + Tailwind v4 + Zustand 5 app in `frontend/` (stores, pure `timelineOps.ts` + vitest suite, 4 panels, settings modal, shortcuts Space/C/S/Del/±/←→/Ctrl+Z). **Not yet compiled** (no Node on machine). Next: install Node, verify the build, then click-test.
- **[2026-11-29] Frontend verification:** Installed Node 26.13.1 LTS. Typecheck, unit tests, production build and the browser click-test all pass with no code changes needed. Added `frontend/package-lock.json`. New env blocker: `npm install` can't run inside the Google Drive folder. Next: relocate the repo (or `node_modules`) off Drive, then Prompt A2 polish (preview audio, project save/load, WS reconnect).
- **[2026-12-07] Prompt A2:** Added `backend/api/projects.py` (+ test; backend 13/13), `frontend/src/components/ProjectMenu.tsx`, reconnecting `subscribeProgress` + `getJob`/project calls in `lib/api.ts`, job resume via localStorage in `showrunnerStore.ts`, project actions + `hasUnsavedChanges` in `timelineStore.ts`, a shared `useMediaSync` hook + `AudioEngine` in `PreviewMonitor.tsx`, and Ctrl+S in `useKeyboardShortcuts.ts`. New projects get a random `proj_xxxxxx` id. Typecheck clean, vitest 13/13, build OK. Browser click-test passed: approve → reload mid-render → project reopens, job resumes and completes; uploaded WAV plays in sync and mutes with the Music track; Ctrl+S persists `track_state` and clips. Created `backend/.venv` (git-ignored). Next: transition preview, then wiring to Lane B when it lands.
- **[2026-12-07] Ownership change:** Claude now owns both lanes. Replaced every Antigravity reference in `CLAUDE.md`, `PROGRESS.md`, `PROMPTS.md` (sections renamed `## Claude Prompts — Lane A` / `— Lane B`), `SETUP_CHECKLIST.md`, `Info.txt` and `PROJECT_SUMMARY.md`. Lane A/B remain as work areas. Next: Prompt B (Lane B scheduler/workers/compiler).

---

## Lane B: GPU Scheduler, AI/3D Workers & FFmpeg Compiler (Owner: Claude)
*Claude: Log scheduler/worker/renderer progress inside this `## Lane B` section.*

### Completed
- [x] Initial repository contract (`CLAUDE.md`, `GEMINI.md`, `shared/timeline_schema.json`, `PROGRESS.md`)
- [x] `backend/core/gpu_scheduler.py`: `detect_compute_backend()` (CUDA multi-GPU, macOS MPS, CPU) + async DAG queue with `mock_mode=True`. Single lane (audio → captions → 3d → sim → visual → thumbnail) with model unload + `empty_cache()` between stages, or two concurrent lanes in multi-GPU mode (visual on `primary_visual_device`, audio/captions on `secondary_audio_llm_device`). Failed tasks skip their dependents only. Mock mode writes ffmpeg placeholder media when ffmpeg exists
- [x] `backend/workers/audio_worker.py`: Kokoro TTS narration, MusicGen/AudioGen stems, `faster-whisper` word timings → caption chunking (scheduler retimes `overlay_text` captions per voiceover)
- [x] `backend/workers/blender_3d_worker.py` + `blender_scripts/render_passes.py`: cross-platform Blender resolver + headless camera-tracked depth/normal passes and rigid-body sim (emission-material passes, so no dependency on the compositor API that changed in Blender 5.x)
- [x] `backend/workers/visual_worker.py`: async ComfyUI client (queue/poll/download/upload) with placeholder workflow templating, bundled Wan 2.1 T2V + Flux Schnell API workflows, Blender depth frame as `{{CONDITION_IMAGE}}`, and a `CloudProvider` fallback (`backend/providers/`)
- [x] `backend/renderer/ffmpeg_compiler.py`: verified hardware encoder pick (`nvenc`/`amf`/`qsv`/`vaapi`/`videotoolbox` → `libx264`), filter-graph timeline renderer (trims, fit/transform, keyframed x/y/rotation, crossfade/fade/dip/slide transitions, burned-in captions, clip gain, looped music bed side-chain ducked under voiceover, mute/solo), live `-progress` reporting
- [x] Shared `core/paths.py`, `core/settings.py`, `core/binaries.py`; the API now uses them (no duplicate resolvers). Settings contract +`comfy_video_workflow`, `comfy_image_workflow`, `caption_font_path`, `cloud_provider` (shared + Pydantic + TS + Settings UI)
- [x] **Real FFmpeg 9.1 export verified** (libx264, NVENC, AMF): 12 s 1080p H.264 + AAC with keyframed/rotated clips, PiP B-roll, crossfade, fade-from-black, dip-to-white, slide-in, re-timed captions and a Unicode/`%` title, all checked frame by frame. Fixes: `-/filter_complex` (FFmpeg ≥ 7.1 removed `-filter_complex_script`), `drawtext expansion=none`, skip text instead of crashing when Windows has no font, real error lines surfaced, winget package-folder lookup
- [x] **Real Blender 5.3 passes verified**: depth/normal for 3D camera moves and rigid-body sim (needed an explicit point-cache bake in headless mode; framing tuned so short clips show impacts)
- [x] **Mixed-vendor dual GPU** (RTX 5060 Ti + RX 580): torch-free detection (`core/gpu_detect.py`: nvidia-smi + DXGI via ctypes → `cuda:N` / `dml:N`). `auto`/`multi` runs visual on CUDA and audio/captions in parallel on the second GPU (DirectML if installed, else CPU), and exports are encoded on the AMD card (`h264_amf`) to keep the CUDA GPU free. API/Settings show the same lane resolution and the actual export encoder, with warnings. Verified in the UI end to end (dual-lane render → AMF export)
- [x] Tests: `backend/tests/test_lane_b.py` (20 tests: lanes, DAG, sequential vs concurrent execution, failure propagation, caption retiming, ComfyUI round trip via mock transport, Blender command, encoder preference, filter graph, keyframe expressions). Backend total 33/33

### In Progress / Remaining
- [x] Ollama 0.40.21 installed with `qwen2.5:7b`; the Showrunner returns real plans (no template fallback)
- [ ] MusicGen/AudioGen (AudioCraft) not installed, so music/SFX tasks fail with an install hint; try a separate venv
- [ ] First-load times are long (Flux 17 GB: about 10 min cold; Wan: about 9 min cold), and backend startup imports torch (about 40 s). Consider keeping ComfyUI warm / preloading
- [ ] Keyframed *scale* is static in export (first keyframe); `wipe_left` is rendered as a slide-in
- [ ] F5-TTS alternative to Kokoro not wired yet; no cloud adapters ship (interface only)
- [ ] Per-job cancellation should propagate into running workers (ComfyUI `/interrupt`, kill Blender/ffmpeg)

### Latest Update Log (Claude — Lane B)
- **[Init]:** Baseline files created. Waiting for `backend/models/timeline.py` from Lane A before wiring workers.
- **[2026-12-07] Prompt B:** Built `backend/core/{gpu_scheduler,binaries,paths,settings}.py`, `backend/workers/{base,audio_worker,blender_3d_worker,visual_worker}.py` (+ `blender_scripts/`, `comfy_workflows/`), `backend/providers/`, `backend/renderer/ffmpeg_compiler.py`, `backend/requirements-ai.txt`, and `backend/tests/test_lane_b.py`. `scheduler_bridge.py` now picks up the real scheduler and compiler automatically. Lane A follow-ups: `mergeServerTimeline` adopts retimed captions + real narration length (+ test), and Settings UI shows the new fields. Backend 33/33, frontend 14/14, tsc + build clean. Next: install FFmpeg and run a real export, then real-model smoke tests.
- **[2026-12-07] FFmpeg + dual GPU:** FFmpeg 9.1 was already installed via winget (not on PATH; resolver now checks the winget package folder). First real export failed (`-filter_complex_script` removed in FFmpeg 8+, `%` in drawtext); fixed and verified with libx264/NVENC/AMF. Blender 5.3 found and verified (sim needed explicit bake). Per the user's request to use both GPUs: added `core/gpu_detect.py`, mixed-vendor lanes in `resolve_lanes`, `torch_device()` DirectML mapping in the audio worker, `choose_encoder()` (AMF on the RX 580 in dual mode), and API/Settings updates (`ComputeDevice.vendor/runtime`, effective lane + export encoder shown). Backend 39/39, frontend 14/14. Next: PyTorch cu128 + real models, ComfyUI workflow verification.
- **[2026-12-07] Local AI setup (in progress, stopped early for usage limit):** Started in the background, no admin needed: PyTorch cu128 + `requirements-ai.txt` into `backend/.venv`; ComfyUI cloned to `R:\AI\ComfyUI`; Wan 2.1 (1.3B fp16, umt5 fp8, VAE) + Flux Schnell fp8 downloading into `R:\AI\ComfyUI\models\...` with `curl -C -` (re-run to resume). Fixed the bundled Wan workflow for current ComfyUI (`SaveVideo` now takes `"format": "mp4", "format.codec": "h264"`). **Next:** confirm the downloads finished; create the ComfyUI venv (`py -3.12 -m venv R:\AI\ComfyUI\venv`, install torch cu128 + `requirements.txt`); start ComfyUI and run Prompt B3. Ollama needs an installer that may ask for admin, so leave it until the user is home.
- **[2026-12-08] Real models verified (Prompt B3):** PyTorch 2.11+cu128 sees the RTX 5060 Ti; Kokoro TTS + faster-whisper word timings work (fixed: decode audio with soundfile because PyAV 19 broke faster-whisper's decoder; pass Kokoro `repo_id`). ComfyUI 0.47 is set up at `R:\AI\ComfyUI` (own venv) with Wan 2.1 1.3B + Flux Schnell; the bundled workflows work after updating `SaveVideo` (`format`/`format.codec`). Full `mock_mode=false` render: narration + Whisper captions on the RX 580/CPU lane finished at 104 s while Wan rendered on the 5060 Ti until 404 s, then an AMF export to 1080p with word-timed captions. Compiler: AI clips now fill the frame (scale up + crop) instead of showing bars. Backend 39 passed / 1 skipped. Start ComfyUI with `R:\AI\ComfyUI\venv\Scripts\python main.py --cuda-device 0`.
- **[2026-12-08] Ollama Showrunner verified:** User installed Ollama 0.40.21; pulled `qwen2.5:7b`. `generate_plan(allow_mock=False)` for a 15 s concept returned a 6-scene `source="ollama"` draft whose durations sum to exactly 15 s (about 78 s including the cold model load). Housekeeping: deleted the merged `lane-a/slice-1-2`, `lane-b/scheduler-workers-renderer`, `lane-b/real-models` branches; `Info.txt` and `PROJECT_SUMMARY.md` are excluded locally via `.git/info/exclude`. No code changes. Next: Prompt A3 or the B2 leftovers (scale keyframes, true wipe, cancellation into workers).
