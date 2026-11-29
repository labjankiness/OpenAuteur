# OpenAuteur — Project Progress & Task Tracker

## Overall Milestone Status
- [ ] **Slice 1:** Contract (`timeline_schema.json`), NLE Timeline UI & FFmpeg Exporter
- [ ] **Slice 2:** Showrunner LLM Plan Generation & Human Approval Gate
- [ ] **Slice 3:** Hardware-Aware GPU Scheduler & Local Workers (Audio, 3D/Sim, Video)
- [ ] **Slice 4:** Agentic Timeline Editing & Optional Cloud API Fallback

---

## Lane A: Frontend NLE, Contracts & FastAPI Routes (Owner: Claude)
*Claude: Only edit inside this `## Lane A` section when logging progress.*

### Completed
- [x] Initial repository contract (`CLAUDE.md`, `GEMINI.md`, `shared/timeline_schema.json`, `PROGRESS.md`)

### In Progress / Remaining
- [ ] Generate `frontend/src/types/timeline.ts` and `backend/models/timeline.py` from `shared/timeline_schema.json`
- [ ] FastAPI routes (`GET /api/hardware`, `POST /api/plan/generate`, `POST /api/plan/approve`, WebSocket progress stream)
- [ ] React NLE Workspace: Left Panel (Media Bin + Showrunner Chat + Plan Approval Card)
- [ ] React NLE Workspace: Center Panel (Preview Monitor with `16:9`/`9:16`/`1:1` switcher, safe zones, X/Y/Scale)
- [ ] React NLE Workspace: Right Panel (Clip Inspector: Regenerate, Extend +3s, Volume, Transitions, Keyframes)
- [ ] React NLE Workspace: Bottom Panel (Multi-track Zustand timeline, Playhead, Zoom, Snap, Mute/Solo/Lock, Razor/Split, Trim, Export button)

### Latest Update Log (Claude)
- **[Init]:** Baseline files created. Ready to scaffold types, API routes, and NLE UI.

---

## Lane B: GPU Scheduler, AI/3D Workers & FFmpeg Compiler (Owner: Antigravity)
*Antigravity: Only edit inside this `## Lane B` section when logging progress.*

### Completed
- [x] Initial repository contract (`CLAUDE.md`, `GEMINI.md`, `shared/timeline_schema.json`, `PROGRESS.md`)

### In Progress / Remaining
- [ ] `backend/core/gpu_scheduler.py`: `detect_compute_backend()` (CUDA multi-GPU, macOS MPS, CPU) + async DAG queue with `mock_mode=True`
- [ ] `backend/workers/audio_worker.py`: Local TTS (Kokoro/F5), BGM/SFX stems, and `faster-whisper` word-level captions
- [ ] `backend/workers/blender_3d_worker.py`: Cross-platform Blender binary resolver + headless `bpy` camera depth/sim pass generator
- [ ] `backend/workers/visual_worker.py`: ComfyUI async API client (Flux thumbnail + Wan 2.1/LTX video) + `CloudProvider` fallback interface
- [ ] `backend/renderer/ffmpeg_compiler.py`: Cross-platform encoder resolver (`nvenc`/`amf`/`vaapi`/`videotoolbox`/`libx264`) + timeline MP4 renderer

### Latest Update Log (Antigravity)
- **[Init]:** Baseline files created. Waiting for `backend/models/timeline.py` from Lane A before wiring workers.