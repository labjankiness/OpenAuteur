<p align="center"><img src="docs/images/banner.svg" alt="OpenAuteur: describe a video, approve the plan, get the edit" width="100%"></p>

<p align="center">
  <b><a href="https://labjankiness.github.io/OpenAuteur/">Website</a></b> ·
  <a href="https://github.com/labjankiness/OpenAuteur/releases/latest/download/OpenAuteur-Setup.exe">Download</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#documentation">Docs</a>
</p>

<p align="center">
  <img alt="Status: in development" src="https://img.shields.io/badge/status-in%20development-orange">
  <img alt="Windows + NVIDIA tested" src="https://img.shields.io/badge/tested-Windows%20%2B%20NVIDIA-blue">
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-blue">
  <img alt="License: Apache 2.0" src="https://img.shields.io/badge/license-Apache%202.0-blue">
  <img alt="Local first" src="https://img.shields.io/badge/runs-on%20your%20GPU-5ee0c1">
</p>

**OpenAuteur is an open-source AI video studio.** Describe a video, check the plan, and get a finished edit for YouTube, Shorts or TikTok. Local models generate the clips on your own computer, and you keep a real multi-track timeline to fine-tune the result.

<p align="center"><img src="docs/images/editor.png" alt="The OpenAuteur editor: Showrunner chat, preview monitor and multi-track timeline (mock mode placeholder media)" width="100%"><br><sub>The editor in mock mode (placeholder media). Real renders use your local models.</sub></p>

## How it works

<p align="center"><img src="docs/images/pipeline.svg" alt="Describe, review the plan, approve, render locally, edit and export" width="100%"></p>

The AI **Showrunner** never renders on its own. It drafts a plan first, and nothing is generated until you approve it. Pick how much control you want: **Chat** (brainstorm only), **Plan** (review and approve, the default), **Auto** (starts after a 10 s countdown you can stop) or **Bypass**.

## Highlights

| | |
|---|---|
| **Pro editor** | Six tracks, snapping, razor, ripple, markers, keyframes, transitions, waveforms, undo/redo |
| **Platform presets** | YouTube, Shorts, TikTok, Reels: frame size, length, safe-zone captions, loudness |
| **Local first** | ComfyUI video, Kokoro voice, Whisper captions, AudioCraft music, FFmpeg export |
| **Any model** | Pickers grouped by GPU memory (≤ 6 GB to 48 GB+), local or cloud chat models |
| **Beginner or Pro** | One simple path, or every plan field and per-clip seed, steps and CFG |
| **Works with other AI apps** | MCP server for LM Studio and Claude Desktop, still behind approval |

More in [docs/FEATURES.md](docs/FEATURES.md).

## Quick start

**Desktop app (Windows, preview):** **[download OpenAuteur-Setup.exe](https://github.com/labjankiness/OpenAuteur/releases/latest/download/OpenAuteur-Setup.exe)** (always the latest; older versions stay on [Releases](https://github.com/labjankiness/OpenAuteur/releases)) (not code-signed, see the note below). On first start the **Setup check** installs ComfyUI next to the app, the voice packages and a starter pack of models, each after one confirm. Details: [docs/DESKTOP.md](docs/DESKTOP.md), [docs/COMFYUI.md](docs/COMFYUI.md).

> **Windows warning is expected.** The installer is not code-signed yet, so Windows shows *"Windows protected your PC"*. Click **More info**, then **Run anyway**. Each release lists a `.sha256` file if you want to verify the download. The source is open, and the installer is built from it by GitHub Actions.

**From source (any OS):** needs Python 3.12, Node.js 20+, FFmpeg and a chat provider such as [Ollama](https://ollama.com).

```bash
cd backend && python -m venv .venv && .venv/bin/pip install -r requirements.txt
cd ../frontend && npm ci
cd .. && python launch.py --comfyui <ComfyUI folder>   # backend :8000, editor :5173
```

On Windows use `.venv\Scripts\pip`, or double-click `OpenAuteur.bat`. The Setup check shows what is missing. More: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

<p align="center">
  <img src="docs/images/setup.png" alt="Setup check: one-click ComfyUI, audio packages and starter pack" width="49%">
  <img src="docs/images/editor-pro.png" alt="Pro mode: clip inspector with prompt, transitions and generation overrides" width="49%">
</p>

## Where is my exported video?

After **Export MP4** finishes, the bar under the preview shows **✓ Saved**, **Show in Finder / Explorer** (opens the folder with the file selected) and **Save a copy** (choose where to put a copy). The chat also says where it was saved. The file is kept here:

| System | Folder |
|---|---|
| Windows (desktop app) | `%APPDATA%\OpenAuteur\projects\<project>\exports\` |
| macOS (desktop app) | `~/Library/Application Support/OpenAuteur/projects/<project>/exports/` (in Finder: ⌘⇧G, paste the path) |
| Linux (AppImage) | `~/.config/OpenAuteur/projects/<project>/exports/` |
| From source | `backend/projects/<project>/exports/` |

`<project>` is the project's id, such as `project_gbxjtv`. Generated clips are in the same project folder.

## Documentation

| Topic | Where |
|---|---|
| Full feature list | [docs/FEATURES.md](docs/FEATURES.md) |
| Model licences: what you may monetise | [docs/MODEL_LICENSES.md](docs/MODEL_LICENSES.md) |
| macOS, Apple Silicon (beta, untested) | [docs/MAC.md](docs/MAC.md) |
| Linux AppImage (experimental, untested) | [docs/LINUX.md](docs/LINUX.md) |
| AMD / older GPUs (experimental beta) | [docs/AMD.md](docs/AMD.md) |
| Desktop app, installer, code signing | [docs/DESKTOP.md](docs/DESKTOP.md) |
| ComfyUI install, auto-start | [docs/COMFYUI.md](docs/COMFYUI.md) |
| Run from source, architecture, folder layout | [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) |
| Models, VRAM groups and licences | [shared/MODEL_CATALOG.md](shared/MODEL_CATALOG.md) |
| Data contracts (timeline, plan, settings) | [shared/README.md](shared/README.md) |
| Contributing | [CONTRIBUTING.md](CONTRIBUTING.md) |
| License | [Apache 2.0](LICENSE), third-party notes in [NOTICE](NOTICE) |
| Security audit | [docs/SECURITY_AUDIT.md](docs/SECURITY_AUDIT.md) |
| Progress tracker, setup checklist | [docs/PROGRESS.md](docs/PROGRESS.md), [docs/SETUP_CHECKLIST.md](docs/SETUP_CHECKLIST.md) |

## Status

In active development. **Windows + NVIDIA is the tested setup**, Linux should work, and macOS (Apple Silicon) is listed but untested. Some model weights are non-commercial (for example the CausVid speed-up, MusicGen and AudioGen): the plan card warns you before a monetised video uses one. Plans are drafted by a local model (Ollama, LM Studio or GGUF), so no cloud API keys are needed.

## License

OpenAuteur is licensed under the [Apache License 2.0](LICENSE). ComfyUI (GPL-3.0) and the AI models you download are separate and keep their own licences: see [NOTICE](NOTICE) and [shared/MODEL_CATALOG.md](shared/MODEL_CATALOG.md).
