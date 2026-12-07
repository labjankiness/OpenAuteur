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
- [x] Frontend verified (Node 26.13.1 LTS): `tsc --noEmit` clean, 12/12 vitest, `vite build` OK. Browser click-test against the mock backend passed: concept → template plan → Approve & Render → WS progress → all clips `ready`; Inspector, razor `C` + Ctrl+Z, Export (expected Lane B missing error), and Settings all work, with no console errors. `frontend/package-lock.json` committed

### In Progress / Remaining
- [ ] Preview rendering of `transition_in` (shown as a marker on the timeline only)
- [ ] Git refuses to run in the new location ("dubious ownership" on `R:`). Run `git config --global --add safe.directory "R:/Personal Projects/OpenSourceProject/OpenAuteur"` once (user action)
- [ ] Jobs live in backend memory: a backend restart drops running jobs (the UI then forgets them). Consider persisting job state if long renders need to survive restarts
- [ ] Swap `backend/api/scheduler_bridge.py` mock for Lane B's `GPUScheduler.run_timeline` / `compile_timeline` once they land (interface in `PROMPTS.md` → "Lane B Interface Contract")
- [ ] Use Whisper word timings (Lane B) to retime the placeholder `caption` clips that `plan_builder.py` creates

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

### In Progress / Remaining
- [ ] `backend/core/gpu_scheduler.py`: `detect_compute_backend()` (CUDA multi-GPU, macOS MPS, CPU) + async DAG queue with `mock_mode=True`
- [ ] `backend/workers/audio_worker.py`: Local TTS (Kokoro/F5), BGM/SFX stems, and `faster-whisper` word-level captions
- [ ] `backend/workers/blender_3d_worker.py`: Cross-platform Blender binary resolver + headless `bpy` camera depth/sim pass generator
- [ ] `backend/workers/visual_worker.py`: ComfyUI async API client (Flux thumbnail + Wan 2.1/LTX video) + `CloudProvider` fallback interface
- [ ] `backend/renderer/ffmpeg_compiler.py`: Cross-platform encoder resolver (`nvenc`/`amf`/`vaapi`/`videotoolbox`/`libx264`) + timeline MP4 renderer

### Latest Update Log (Claude — Lane B)
- **[Init]:** Baseline files created. Waiting for `backend/models/timeline.py` from Lane A before wiring workers.
