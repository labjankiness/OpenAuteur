# # OpenAuteur

**Open-Source, Local-GPU-First AI Video Editing & 3D Simulation Studio**

OpenAuteur is a cross-platform desktop Non-Linear Editor (NLE) and AI production studio where a central **Showrunner LLM** plans, orchestrates, and edits multi-track video, 3D/physics simulations, voiceovers, music, and captions—while giving you full manual timeline control and complete local hardware ownership.

---

## Key Features

* **AI Showrunner with Human-in-the-Loop Control:** Describe your video concept in natural language. The Showrunner LLM generates a structured `ProductionPlan` (scenes, camera directions, 3D/physics requirements, narration, BGM/SFX, and thumbnail prompt) for you to inspect, tweak, and approve before any GPU rendering starts.

* **Professional Multi-Track NLE Workspace:** Full React + TypeScript timeline editor featuring 6 dedicated tracks `Overlay/Captions`, `B-Roll`, `Video`, `Voiceover`, `SFX`, `Music`), playhead scrubbing, zoom, snapping, razor/split `C`), clip trimming, keyframe transforms `X/Y/Scale/Rotation`), aspect ratio switching `16:9`, `9:16`, `1:1`), and safe-zone overlays.

* **Local-First AI & 3D Pipeline (Zero Cloud Lock-In):**

  * **Showrunner Brain:** Local LLMs via **Ollama** `qwen2.5` / `llama3.1`) outputting strict JSON contracts.

  * **Visual & Thumbnail Generation:** Local **ComfyUI** integration (Wan 2.1 / LTX-Video for motion, Flux for keyframes/thumbnails) with optional Cloud API fallback adapters.

  * **3D & Physics Simulation:** Headless **Blender `bpy`)** worker that automatically generates camera-tracked depth/normal passes and rigid-body physics simulations when a scene requires 3D grounding.

  * **Audio & Captions:** Local **Kokoro / F5-TTS** voiceovers, BGM/SFX stems, and **Faster-Whisper** word-level subtitle timestamps.

* **Hardware-Aware Multi-GPU & Cross-Platform Scheduler:**

  * **Single-GPU / Apple Silicon `mps`) Mode:** Runs heavy stages sequentially `Audio/Captions -> 3D/Sim -> Visual`) with explicit VRAM/unified-memory cleanup between steps so 8GB–16GB consumer machines never OOM.

  * **Dual/Multi-GPU Mode:** Pins heavy diffusion and 3D rendering to your primary GPU `cuda:0`) while running audio, transcription, and LLM tasks in parallel on a secondary GPU `cuda:1`).

  * **Windows, Linux & macOS Ready:** Enforces `pathlib.Path` handling, argument-list subprocesses, and automatic hardware encoder selection `h264_nvenc`, `h264_amf`, `h264_vaapi`, `h264_videotoolbox`, or `libx264`).

---

## Architecture Overview

OpenAuteur uses a **Contract-First Hub-and-Spoke** architecture centered around `shared/timeline_schema.json`:

* **Frontend `frontend/`):** React + TypeScript + Tailwind + Zustand multi-track NLE UI receiving live progress via WebSockets.

* **API & Showrunner `backend/api/`):** FastAPI routes orchestrating Ollama plan generation and the human-in-the-loop approval gate.

* **Compute Scheduler `backend/core/`):** Hardware-aware async DAG queue `gpu_scheduler.py`) routing tasks across single/multi-GPU or Apple Silicon setups.

* **Workers `backend/workers/`):** Modular ComfyUI, Blender `bpy`), Kokoro/F5-TTS, and Faster-Whisper execution engines.

* **Compiler `backend/renderer/`):** Cross-platform FFmpeg timeline renderer `ffmpeg_compiler.py`) exporting the final MP4.

---

## Repository Structure

* `CLAUDE.md` — Architectural rules, cross-platform constraints & agent boundaries

* `PROGRESS.md` — Live dual-lane build tracker (Frontend/API vs. Workers/Scheduler)

* `PROMPTS.md` — Kickoff and next-step prompts for AI coding agents

* `SETUP_CHECKLIST.md` — Pre-kickoff environment & dependency checklist

* `README.md` — Project overview and documentation

* `shared/timeline_schema.json` — Single source of truth for timeline, tracks, and GPU settings

* `frontend/` — React + TypeScript + Tailwind + Zustand NLE interface

* `backend/` — FastAPI server, GPU scheduler, AI/3D workers, and FFmpeg compiler

---

## Quick Start (Once Built)

1. **Start Local Services:** Ensure **Ollama** `127.0.0.1:11434`) and **ComfyUI** `127.0.0.1:8188`) are running, and `ffmpeg` is available on your system `PATH`.

2. **Run Backend:** `cd backend` then `uvicorn main:app --reload --port 8000`

3. **Run Frontend:** `cd frontend` then `npm run dev`