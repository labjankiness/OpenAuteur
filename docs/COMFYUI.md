# ComfyUI in OpenAuteur

OpenAuteur generates video and images through [ComfyUI](https://github.com/comfyanonymous/ComfyUI) running on your own GPU (default `http://127.0.0.1:8188`). Mock mode needs no ComfyUI.

## Automatic install (desktop app and source)

On first start the **Setup check** opens. If ComfyUI is not running, its row shows **Install ComfyUI**:

1. Pick the folder. **Default: side by side with the app**, i.e. `ComfyUI` next to `OpenAuteur.exe` (`%LOCALAPPDATA%\Programs\OpenAuteur\ComfyUI` for the per-user installer). Outside the desktop app, or when that place is not writable, it falls back to `%APPDATA%\OpenAuteur\ComfyUI` (Windows), `~/Library/Application Support/OpenAuteur/ComfyUI` (macOS) or `~/.local/share/OpenAuteur/ComfyUI` (Linux). The desktop app passes the location in `OPENAUTEUR_COMFYUI_DEFAULT_DIR`. The folder must be new or empty.
2. Click **Install ComfyUI** and confirm. **Nothing is downloaded before you confirm.** The dialog lists every step, the source and the PyTorch build.
3. The app then:
   1. downloads the official ComfyUI source release from `github.com` (about 10 MB, no git needed, unpacked with a path-traversal check),
   2. creates ComfyUI's own Python environment (`<folder>/venv`),
   3. installs PyTorch + torchvision + torchaudio for your GPU (`cu128` for NVIDIA, `cpu` otherwise, plain PyPI on macOS; `cu130` is selectable for RTX 50-series with a CUDA 13 driver). Expect 2.5–3 GB,
   4. installs ComfyUI's `requirements.txt`,
   5. saves the folder as `comfyui_dir` in Settings and starts ComfyUI.
4. Then use the **Starter pack** below it to fetch the models (also click-only).

An existing ComfyUI is detected (Settings `comfyui_dir`, `OPENAUTEUR_COMFYUI_DIR`, the default folder, `~/ComfyUI`, `~/Documents/ComfyUI`) and shows **Start ComfyUI** instead. Cancelling keeps the partial folder; run the install again to continue.

**Updates and uninstall:** the installer only replaces its own files, so an update leaves `ComfyUI/` and its models in place. Uninstalling OpenAuteur does **not** delete `ComfyUI/` (it can hold tens of GB of models you downloaded); delete that folder yourself to reclaim the space.

## Starting automatically

When the backend starts (the desktop app, `launch.py` or `uvicorn`), it starts the configured ComfyUI if it is not already answering, with the memory flags for your GPU's VRAM group (`shared/model_catalog.json`; override with `OPENAUTEUR_COMFYUI_FLAGS`). It is skipped in **mock mode**, when no folder is configured, and when `OPENAUTEUR_NO_COMFYUI_AUTOSTART` is set. ComfyUI's output goes to `<folder>/comfyui.log`. Only a ComfyUI the app started itself is stopped when the app closes; one you started is left alone. If you turn mock mode off later, press **Start ComfyUI** in the Setup check (or restart the app).

## Manual install

If you prefer your own: install ComfyUI with its own `venv` (the app expects `<folder>/main.py` and `<folder>/venv` or `.venv`), set the folder in the Setup check's Settings (`comfyui_dir`) or start it yourself on port 8188. See `docs/SETUP_CHECKLIST.md` for the optional speed-ups (PyTorch cu130, SageAttention).

## API (used by the Setup check)

| Route | What it does |
|---|---|
| `GET /api/setup/comfyui` | detected folder, default folder, running, PyTorch index, the steps, job state |
| `POST /api/setup/comfyui/install` | `{confirm: true, folder?, torch_index?, start_after?}` starts the install job (400 without `confirm`) |
| `GET /api/setup/comfyui/install?after=<seq>` | job status + new log lines |
| `POST /api/setup/comfyui/install/cancel` | stop it |
| `POST /api/setup/comfyui/start` | start the detected/configured ComfyUI |

Code: `backend/api/comfyui_install.py`, `frontend/src/components/ComfyUiInstall.tsx`; tests: `backend/tests/test_comfyui_install.py` (mocked, no download).
