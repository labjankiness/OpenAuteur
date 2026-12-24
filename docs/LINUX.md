# Linux (x86_64, experimental)

An AppImage of the desktop app. **Status: built and started in the cloud (engine answered `/api/health`), not tested on real hardware.** Built only by hand and kept out of releases.

## Get it

GitHub -> **Actions** -> **Linux build** -> **Run workflow** (branch `master`). When it finishes, download **OpenAuteur-linux** from the run's **Artifacts** and unzip it.

## Run

```bash
sudo apt install python3 python3-venv ffmpeg libfuse2   # Ubuntu/Debian (Fedora: dnf install python3 ffmpeg fuse-libs)
chmod +x OpenAuteur-*-x86_64.AppImage
./OpenAuteur-*-x86_64.AppImage
```

- First start sets up Python in `~/.config/OpenAuteur/python-env` (a few minutes, needs internet).
- ComfyUI installs to `~/OpenAuteur/ComfyUI` (the AppImage itself is read-only).
- Ollama: `curl -fsSL https://ollama.com/install.sh | sh` (see https://ollama.com/download/linux).
- No `libfuse2`? Run `./OpenAuteur-*.AppImage --appimage-extract-and-run`.

## GPUs

- **NVIDIA (CUDA):** the supported path, same as Windows.
- **Intel/AMD integrated graphics** (e.g. ThinkPad L15 Gen 2): no CUDA, so video/image generation falls back to the CPU, which is very slow. Editing, captions (Whisper) and voice (Kokoro) still work.
- AMD ROCm is not wired up yet.

## Not done yet

Updates (the notice links GitHub; no in-app install), a `.deb`/Flatpak, an app icon, a desktop menu entry outside AppImage tools.
