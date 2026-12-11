# OpenAuteur

**Open-source, local-GPU-first AI video studio: describe a video, check the plan, get a finished edit for YouTube, Shorts or TikTok.**

OpenAuteur is a cross-platform non-linear editor (NLE) with an AI **Showrunner**. You describe a video by typing or speaking. The Showrunner drafts a `ProductionPlan` (scenes, camera, narration, music, sound effects, captions, thumbnail). Nothing renders until you approve it. Local models then generate every clip on your own hardware, and you keep full manual control of the multi-track timeline and the export.

> Status: in active development. Windows + NVIDIA is the tested setup. Linux should work; macOS (Apple Silicon) options are listed but **untested**.

---

## Key Features

* **AI Showrunner with a human-in-the-loop gate:** Plans come first. Generation starts only after `POST /api/plan/approve`. Each scene can be edited, or "polished" by the LLM, before approval.
* **Showrunner modes:** **Chat** to brainstorm hooks and scripts (nothing renders), **Plan** to review every plan (default), **Auto** to start after a 10-second countdown you can stop, and **Bypass** to start rendering as soon as the plan is drafted. Bypass resets to Plan on restart, and MCP clients always need approval.
* **Voice input:** Click the mic in the chat and speak; your local Whisper transcribes it into the concept box. Needs `localhost` or https.
* **Beginner and Pro modes:** Beginner shows one simple path: describe, pick a platform, make the video. Pro exposes every plan field, per-clip model/seed/steps/CFG, captions and encoder settings.
* **Platform presets:** YouTube 16:9 (1080p/4K), YouTube Shorts, TikTok and Instagram Reels (9:16). Each sets the frame, the target length, bold safe-zone captions, H.264 settings, −14 LUFS loudness and the thumbnail size.
* **Professional NLE:** Six tracks (`Overlay/Captions`, `B-Roll`, `Video`, `Voiceover`, `SFX`, `Music`), plus:
  * editing: snapping, razor, ripple/insert edits, marquee and group moves, markers, keyframe transforms
  * transitions: fade, crossfade, wipe, with adjustable length
  * playback: waveforms, safe zones, undo/redo
* **Any model, grouped by GPU memory:** Every model picker (chat, video, image, voice, captions, music, SFX, upscale) lists all models under VRAM headings (≤ 6 GB, 8–12, 16, 24, 48 GB+). Your detected GPU only marks the recommended ones, and nothing is locked. Models can be added from Hugging Face. Licences are listed in `shared/MODEL_CATALOG.md`; some weights are non-commercial.
* **Chat models, local or cloud:**
  * Local: Ollama, any OpenAI-compatible server (LM Studio, llama-server, vLLM), and GGUF files from Hugging Face run with llama.cpp `llama-server`.
  * Cloud, by API key: Anthropic Claude, OpenAI, Google Gemini, OpenRouter. Keys are stored only in the OS keychain.
  * Through the OpenAI Codex CLI, using your own ChatGPT plan.
* **Drive OpenAuteur from LM Studio (MCP):** `backend/mcp_server.py` is an MCP server, so LM Studio, Claude Desktop or any MCP client can draft plans and start approved renders.
* **Local-first pipeline:**
  * Visuals: ComfyUI (Wan 2.1 1.3B + optional CausVid fast preset by default; larger models for 16–48 GB cards).
  * Narration and captions: Kokoro TTS and faster-whisper word timings.
  * Music and SFX: AudioCraft (MusicGen / AudioGen).
  * 3D: headless Blender `bpy`.
  * Export: FFmpeg with automatic hardware encoders (`h264_nvenc`, `h264_amf`, `h264_vaapi`, `h264_videotoolbox`, falling back to `libx264`).
* **Hardware-aware scheduler:**
  * Single GPU / Apple Silicon: stages run one at a time with memory cleared between them. By default the visuals go first, then the thumbnail, audio and captions; `single_lane_audio` in the settings switches audio to first.
  * Multi-GPU: audio, captions and the LLM run on a second device while the main GPU renders.
  * Mock mode renders placeholders, so the app can be tried without models.

---

## Desktop App (Windows, preview)

OpenAuteur runs as a desktop app (Electron, in `desktop/`): its own window and taskbar icon, no browser.

* **Build:** `backend/.venv/Scripts/python installer/build.py`. The finished installer, `OpenAuteur-Setup-<version>.exe` (about 130 MB), is copied to the top of the project folder. The build needs Node, PyInstaller and Inno Setup 6, and runs `npm install` in `desktop/` the first time. Electron makes the app folder and Inno Setup packs it (`installer/OpenAuteur-desktop.iss`).
* **Install:** per user, with no admin prompt. It adds Start menu and desktop shortcuts, and offers to remove earlier test versions first.
* **First start:** a loading screen shows the setup progress. The bundled engine (`OpenAuteur-engine.exe`, frozen from `installer/bootstrap.py`) finds Python 3.10–3.13, or asks before installing 3.12 with winget, then sets up the app's Python packages. The editor then opens in the window. The backend serves the built editor on `127.0.0.1:8000`, or the next free port.
* **Your data:** projects, settings, the Python environment and downloaded GGUF models live in `%APPDATA%\OpenAuteur`, so updates and uninstalls keep them. **Help → Open data folder** opens it.
* **Closing:** closing the window stops the engine and everything it started.
* **Microphone:** allowed for the editor only, for voice input.
* **Not bundled:** ComfyUI, models and the AI audio packages. The first-start **Setup check** installs ComfyUI (own venv + PyTorch for your GPU, one confirmed click, see `docs/COMFYUI.md`), the voice/audio packages and a starter pack of models, and the app starts ComfyUI for you afterwards.
* **Code signing:** optional and off until you set it up. Builds are unsigned by default, and Windows SmartScreen or antivirus software may warn about or block them. To sign, set one of the environment variables described in `installer/signing.py` and build with `--sign require`. It works with a certificate in your Windows certificate store (`OPENAUTEUR_SIGN_CERT_SHA1`), Azure Trusted Signing (`OPENAUTEUR_SIGN_DLIB` + `OPENAUTEUR_SIGN_METADATA`) or any other signer (`OPENAUTEUR_SIGN_COMMAND`). The build then signs the engine, the app, the setup and its uninstaller.
* **Older preview:** `installer/build.py --target inno` still builds the browser-based Inno Setup installer.
* **Development:** in `desktop/`, run `npm install`, then `npm start`. Set `OPENAUTEUR_PYTHON` to your backend venv's Python.

## Quick Start (from source)

**Requirements:** Python 3.12, Node.js 20+, FFmpeg, [Ollama](https://ollama.com) (or another chat provider), and [ComfyUI](https://github.com/comfyanonymous/ComfyUI) with the video models for real renders.

1. Install the backend: `cd backend`, `python -m venv .venv`, then install `requirements.txt` into it.
2. Install the frontend: `cd frontend`, then `npm ci`.
3. Start everything from the repository folder:
   * **Windows:** double-click `OpenAuteur.bat`.
   * **Any OS:** `python launch.py --comfyui <path to ComfyUI>`.

   The launcher starts Ollama and ComfyUI when needed (with memory flags for your GPU, and SageAttention when installed), then the backend on `:8000` and the editor on `:5173`, and opens the browser.
4. In the app, run **Setup check**. Turn **Mock mode** off once Ollama, ComfyUI and FFmpeg show green.

Manual start, without the launcher:
* Backend: `cd backend`, then `uvicorn main:app --reload --port 8000`.
* Frontend: `cd frontend`, then `npm run dev`.

**LM Studio / MCP:** add an MCP server that runs `<backend python> backend/mcp_server.py --api http://127.0.0.1:8000`. **Settings → Use from LM Studio** shows the exact entry to paste.

---

## Architecture Overview

Contract-first hub and spoke around `shared/`:

* **`shared/`:** JSON contracts:
  * `timeline_schema.json`, `production_plan_schema.json`, `progress_event_schema.json`, `settings.example.json`
  * `platform_presets.json`
  * `model_catalog.json`: models, VRAM groups, licences
* **`frontend/`:** React + TypeScript + Tailwind + Zustand NLE, with live progress over WebSocket.
* **`backend/api/`:** FastAPI routes:
  * Showrunner and LLM providers
  * the approval gate
  * jobs, projects and media
  * setup check, models, voice, MCP info
* **`backend/providers/`:** LLM provider registry (HTTP adapters, CLI bridge, GGUF/llama-server, keychain).
* **`backend/core/`:** `gpu_scheduler.py` (hardware-aware DAG), device detection, binary resolution, the model catalog.
* **`backend/workers/`:** ComfyUI visual worker, audio worker process (Kokoro, Whisper, AudioCraft), Blender.
* **`backend/renderer/ffmpeg_compiler.py`:** Timeline to MP4 with loudness normalisation and platform export settings.

---

## Project Folder

* `OpenAuteur-Setup-<version>.exe`: the latest desktop installer, once built (not in git).
* `OpenAuteur.bat` / `launch.py`: run OpenAuteur from source.
* `README.md`, `CLAUDE.md`: overview, and the architecture rules for AI coding agents.
* `docs/`: `COMFYUI.md` (ComfyUI install and auto-start), `PROGRESS.md` (build tracker; Lane A frontend/contracts/API, Lane B scheduler/workers/renderer), `PROMPTS.md` (work-slice prompts), `SETUP_CHECKLIST.md` (environment checklist).
* `frontend/`: the editor (React + TypeScript).
* `backend/`: FastAPI server, GPU scheduler, AI/3D workers, FFmpeg compiler.
* `shared/`: JSON contracts and the model catalog.
* `desktop/`: the Electron desktop app.
* `landing/`: the static landing page (`index.html`, no build step; open it in a browser or host the folder, e.g. GitHub Pages).
* `installer/`: the first-start engine (`bootstrap.py`), the build script and the Inno Setup scripts.
