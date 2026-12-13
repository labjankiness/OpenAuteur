# Run from source and project layout

## Run from source

**Requirements:** Python 3.12, Node.js 20+, FFmpeg, [Ollama](https://ollama.com) (or another chat provider), and [ComfyUI](https://github.com/comfyanonymous/ComfyUI) with the video models for real renders.

1. Install the backend: `cd backend`, `python -m venv .venv`, then install `requirements.txt` into it.
2. Install the frontend: `cd frontend`, then `npm ci`.
3. Start everything from the repository folder:
   * **Windows:** double-click `OpenAuteur.bat`.
   * **Any OS:** `python launch.py --comfyui <path to ComfyUI>`.

   The launcher starts Ollama and ComfyUI when needed (with memory flags for your GPU, and SageAttention when installed), then the backend on `:8000` and the editor on `:5173`, and opens the browser.
4. In the app, run **Setup check**. Ollama, ComfyUI and FFmpeg should show green. For tests or demos without models, start the backend with `OPENAUTEUR_MOCK=1` (placeholder clips).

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

---

## Releases (built in the cloud)

The Windows installer is built by GitHub Actions (`.github/workflows/release.yml`), so no machine has to carry the exe around.

1. Bump `APP_VERSION` in `backend/version.py` and `"version"` in `desktop/package.json` (and its lock), then merge to `master`.
2. Tag and push (`git tag v0.3.0 && git push origin v0.3.0`), or on GitHub: **Releases -> Draft a new release -> new tag `v0.3.0` -> Publish**. The workflow refuses a tag that does not match `APP_VERSION`.
3. Actions builds `OpenAuteur-Setup-<version>.exe` on a Windows runner and attaches it, with a SHA-256 file, to the Release. You can also run it by hand: **Actions -> Release -> Run workflow** with an existing tag.

`.github/workflows/ci.yml` runs the backend, frontend and desktop tests on every push to `master` and every pull request. The installer is unsigned (see `installer/signing.py` to add signing secrets later). The in-app update check reads the latest non-prerelease Release, so do not mark releases as pre-release.

