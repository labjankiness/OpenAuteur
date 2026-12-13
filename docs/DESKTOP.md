# Desktop app (Windows, preview)

OpenAuteur runs as a desktop app (Electron, in `desktop/`): its own window and taskbar icon, no browser.

* **Build:** `backend/.venv/Scripts/python installer/build.py`. The finished installer, `OpenAuteur-Setup-<version>.exe` (about 130 MB), is copied to the top of the project folder. The build needs Node, PyInstaller and Inno Setup 6, and runs `npm install` in `desktop/` the first time. Electron makes the app folder and Inno Setup packs it (`installer/OpenAuteur-desktop.iss`).
* **Install:** per user, with no admin prompt. It adds Start menu and desktop shortcuts, and offers to remove earlier test versions first.
* **First start:** a loading screen shows the setup progress. The bundled engine (`OpenAuteur-engine.exe`, frozen from `installer/bootstrap.py`) uses the Python runtime bundled in `runtime/` (build with `--python-runtime`) or Python 3.10–3.13 already on the machine (it no longer installs Python itself; if none is found it points to python.org), then sets up the app's Python packages. The editor then opens in the window. The backend serves the built editor on `127.0.0.1:8000`, or the next free port.
* **Updates:** the app checks GitHub for a newer release (opt out in Settings). A notice offers **Update now** or **Later**. *Update now* asks once, downloads the installer, verifies its SHA-256 against the release's checksum file, then waits for **Restart and update**; the app closes, the installer runs silently over the same folder and OpenAuteur reopens. Projects and settings are kept. *Later* hides the notice for a day. Versions before 0.3.2 only link to the download; update those by hand once.
* **Your data:** projects, settings, the Python environment and downloaded GGUF models live in `%APPDATA%\OpenAuteur`, so updates and uninstalls keep them. **Help → Open data folder** opens it.
* **Closing:** closing the window stops the engine and everything it started.
* **Microphone:** allowed for the editor only, for voice input.
* **Not bundled:** ComfyUI, models and the AI audio packages. The first-start **Setup check** installs ComfyUI (own venv + PyTorch for your GPU, one confirmed click, see `docs/COMFYUI.md`), the voice/audio packages and a starter pack of models, and the app starts ComfyUI for you afterwards.
* **Code signing:** optional and off until you set it up. Builds are unsigned by default, and Windows SmartScreen or antivirus software may warn about or block them. To sign, set one of the environment variables described in `installer/signing.py` and build with `--sign require`. It works with a certificate in your Windows certificate store (`OPENAUTEUR_SIGN_CERT_SHA1`), Azure Trusted Signing (`OPENAUTEUR_SIGN_DLIB` + `OPENAUTEUR_SIGN_METADATA`) or any other signer (`OPENAUTEUR_SIGN_COMMAND`). The build then signs the engine, the app, the setup and its uninstaller.
* **Older preview:** `installer/build.py --target inno` still builds the browser-based Inno Setup installer.
* **Development:** in `desktop/`, run `npm install`, then `npm start`. Set `OPENAUTEUR_PYTHON` to your backend venv's Python.

See also [COMFYUI.md](COMFYUI.md) for the ComfyUI install and auto-start.
