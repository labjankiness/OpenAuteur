# macOS (Apple Silicon, beta)

A Mac build of the desktop app for M1-M4 Macs. **Status: built in the cloud, not yet tested on a real Mac.**

## What is different from Windows

| | Windows | macOS |
|---|---|---|
| Download | `OpenAuteur-Setup.exe` | `OpenAuteur-mac.dmg` (Apple Silicon only) |
| GPU | NVIDIA CUDA | Apple GPU through PyTorch MPS (unified memory) |
| ComfyUI folder | next to the app | `~/OpenAuteur/ComfyUI` (never inside `OpenAuteur.app`) |
| Your data | `%APPDATA%\OpenAuteur` | `~/Library/Application Support/OpenAuteur` |
| Updates | in-app *Update now* | the notice links the new `.dmg`; drag it over the old app |
| Signing | not code-signed (SmartScreen) | ad-hoc only, no Apple Developer ID (Gatekeeper, see below) |

## Install

1. Open `OpenAuteur-mac.dmg` and drag **OpenAuteur** into **Applications**.
2. Open it once. macOS says it "cannot be opened" or "cannot verify" it. Click **Done** (not *Move to Bin*).
3. **System Settings -> Privacy & Security**, scroll down: *"OpenAuteur" was blocked* -> **Open Anyway** -> enter your password -> **Open**. Only needed the first time.
   - If macOS instead says the app "is damaged", run this once in Terminal: `xattr -dr com.apple.quarantine /Applications/OpenAuteur.app`
4. First start sets up Python (needs Python 3.10-3.13; it offers to install 3.12 with Homebrew), then opens the editor and the Setup check.

## Before testing, install (Terminal)

- Homebrew: see https://brew.sh
- `brew install ffmpeg-full python@3.12` (plain `ffmpeg` from Homebrew has no `drawtext`, so captions fail to export)
- Or let the app do it: the Setup check (and **Set up everything**) has **Install FFmpeg**, which runs `brew install ffmpeg-full`, checks that captions work and saves the path. On Windows the same button uses `winget install Gyan.FFmpeg`.
- **Ollama** (from 0.3.4): the Setup check's **Install Ollama** runs `brew install ollama` and `brew services start ollama`, waits until it answers, then **Set up everything** downloads the chat model. Windows uses `winget install Ollama.Ollama`; Linux shows Ollama's official install command to run yourself.
- Ollama for the chat model: https://ollama.com/download (open it once so it runs)

## Where is my exported video?

`~/Library/Application Support/OpenAuteur/projects/<project>/exports/`. In Finder press **⌘⇧G** and paste that path. From the next build, **Show in Finder** after an export opens it for you.

## Known limits

- Video models were sized for NVIDIA VRAM. On a Mac the GPU shares system memory: with 32 GB, the 8-16 GB tier models are the realistic choice, and generation is slower than on a comparable NVIDIA card.
- Some ComfyUI nodes and attention speed-ups are CUDA-only and are skipped on a Mac.
- No Intel Mac build.
