# OpenAuteur — Security & Desktop-Safety Audit (2026-12-09)

Scope: `master` @ `ef96a7a` (Electron desktop app + Inno Setup) plus the fixes from branch `claude/security-audit`.
OpenAuteur's engine is a FastAPI (Python) backend that serves a pre-built React editor. The Windows deliverable
(`installer/build.py`, default `--target desktop`) has three layers:
- an Electron window (`desktop/`);
- the PyInstaller-frozen engine (`installer/bootstrap.py` → `engine/OpenAuteur-engine.exe`, unpacked);
- the app files, all packed by Inno Setup into `OpenAuteur-Setup-<ver>.exe`.

Node is needed only at build time, plus the Electron runtime that ships.

## 1. Findings & fixes applied

| # | Severity | Finding | Fix (file:line) |
|---|---|---|---|
| F1 | **High** | **DNS rebinding.** The unauthenticated API on `127.0.0.1:8000` accepted any `Host` header. A web page whose domain re-resolves to 127.0.0.1 becomes "same-origin" with the API and can read and write everything, including `PUT /api/settings`, whose `ffmpeg_path` / `blender_path` / `llama_server_path` / `audiocraft_python` name programs the backend then runs. The chain ends in code execution if an attacker-controlled file exists on disk (e.g. a browser download). | New `backend/api/security.py` (`LocalOnlyMiddleware`): requests must name `localhost`, `127.0.0.1` or `[::1]`, otherwise `400`. Wired in `backend/main.py:29` as the outermost middleware. `OPENAUTEUR_ALLOWED_HOSTS` adds hosts for a deliberate LAN setup. |
| F2 | Medium | **Cross-site writes (CSRF) and WebSocket hijack.** CORS only stops other sites from *reading* responses. "Simple" requests still went through: multipart `POST /api/media/upload` and `/api/voice/transcribe`, bodiless POSTs such as `/api/jobs/{id}/cancel`, and the `/ws/progress` WebSocket, which streams prompts and paths. | Same middleware: `POST`/`PUT`/`PATCH`/`DELETE` and WebSocket handshakes with a non-loopback `Origin` (or `Sec-Fetch-Site: cross-site`) get `403`, and the WebSocket is closed with code 1008. Requests without `Origin` (MCP server, launcher, curl) still work. |
| F3 | Critical/Moderate (dev-only) | `npm audit` flagged dev deps: `tinypool` ≤2.1.1 (prototype-pollution → RCE, 2 critical) and `@vitest/mocker` (path traversal / code injection, moderate), via `vitest@3`. They are not shipped, but they run on the build machine. | `frontend/package.json:27` → `vitest ^5.1.2`; lockfile regenerated. `npm audit` now reports **0 vulnerabilities**, and 87/87 tests, `tsc` and the build pass. |
| F4 | Medium (AV readiness) | The engine was frozen `--onefile`, which unpacks its DLLs into `%TEMP%` at every start. Trend Micro blocked exactly that ("Failed to extract VCRUNTIME140.dll"). `master` had already moved the desktop target to `--onedir`. The `inno` target was still one-file, UPX was used automatically whenever it was on `PATH`, and neither exe had a version resource. | `installer/build.py:107` `freeze_command()`: `--onedir --noupx --version-file` for **both** targets (company/product/version from `version_resource()`, `:80`). |
| F5 | Low | The packaging ignore list did not exclude `.env*`, key/cert files or source maps, and nothing checked the staged tree. | `installer/build.py:39` (`BACKEND_IGNORE` adds `.env`, `.env.*`, `*.pem`, `*.key`, `*.pfx`, `*.p12`, `*.map`, caches). `audit_stage()` (`:127`) fails the build if any secret, env, venv, test, project or source map is staged (`:160`). `.gitignore` gains `.env*` / key patterns. |
| F8 | High/Moderate (build tooling, accepted) | `desktop/` `npm audit`: 12 advisories (1 high `tar` 7.5.24, 11 moderate `glob`/`minimatch`/…), all inside `electron-builder` 26.18.0's own dependency tree. `npm audit fix` (non-breaking) was applied. What remains would need a *downgrade* to electron-builder 25 or forcing `tar` 8 under it. These run only on the build machine, against Electron's checksummed downloads. | Accepted. Re-check when electron-builder moves to `tar` 8. `npm audit --omit=dev` = **0**: the desktop app has no runtime npm dependencies, and the Electron runtime it ships is 45.6.2 (current stable). |
| F6 | Low | Bandit B324 (High/High): SHA-1 used for a Blender render seed (not security). | `backend/workers/blender_3d_worker.py:65` `usedforsecurity=False`. |
| F7 | Info (this dev machine only) | `pip-audit` of the developer's `backend/.venv`: `filelock 4.2.4` (14 CVEs, fixed in 4.3.0) and `setuptools 78.1.0` (fixed in 84.1.0). Fresh installs (what the installer does) resolve clean. | Not changed automatically (other sessions use that venv). Run `backend\.venv\Scripts\python -m pip install -U filelock setuptools`. |

Tests: `backend/tests/test_security.py` (Host/Origin rules, live app checks, staging audit, freeze flags,
`PrivilegesRequired=lowest`). Backend **216 passed, 1 skipped**, frontend **87/87**, `tsc` and build green.
Live smoke test of the staged app on port 8011: the editor's own requests work (settings, project create, upload,
WebSocket `101`); a rebinding Host gets `400`; cross-site upload, settings `PUT` and WebSocket get `403`.

### Reviewed, no change needed
- **Electron shell (`desktop/src/main.js`):** `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true` (`:55`). New windows and navigation away from the app open only `http(s)` URLs in the system browser (`:64`, `:68`). The engine is spawned with an argument list (`windowsHide`) and stopped with `taskkill /T` on an argument list. The window loads the engine from `127.0.0.1`, which the new Host/Origin guard accepts.
- **Subprocesses:** every call uses argument lists, with no `shell=True`, `os.system` or `cmd`/PowerShell strings (Bandit B603/B404 are informational). The only interpreter strings are the launcher's `python -c "print(version)"` probe.
- **No dynamic code:** no `eval`, `exec`, `pickle`, `yaml.load`, `new Function`, `innerHTML` or `dangerouslySetInnerHTML`.
- **No registry, persistence or elevation:** no `winreg`, Run keys, scheduled tasks, services or UAC requests. `ctypes` is only used to read the DXGI adapter list (GPU detection). Inno Setup runs with `PrivilegesRequired=lowest` and the exe carries PyInstaller's default `asInvoker` manifest.
- **Secrets:** gitleaks (47 commits + working tree) and the semgrep `p/secrets` pack found nothing. Provider API keys live only in the OS keychain (`backend/providers/keystore.py`): no plaintext fallback, masked to their last 4 characters in responses, and scrubbed from errors.
- **Paths:** uploads use `safe_name()` plus a media-type whitelist and a size cap. Project IDs are regex-checked. Static serving is confined to `backend/projects/` and `frontend/dist/`.
- **Frontend dependencies:** 198 packages, all from `registry.npmjs.org` with sha512 integrity. Only 3 runtime deps (react, react-dom, zustand), and `npm audit --omit=dev` reports 0. Install scripts: `esbuild` (binary fetch from npm) and `fsevents` (macOS only). NodeSecure's "react-dom manifest/tarball integrity" warning is a false positive: the lockfile sha512 equals the registry's `dist.integrity`.
- **Residual risk (by design):** any *local* process running as the user can call the API and point the binary settings at a program. That is the same trust as the user account itself. A per-launch API token would close it if multi-user machines matter later.

## 2. Scanners run

| Tool | Result |
|---|---|
| `npm audit --omit=dev` | 0 vulnerabilities (before and after) |
| `npm audit` (all, `frontend/`) | 3 (2 critical, 1 moderate, dev-only) → **0** after F3 |
| `npm audit` (`desktop/`) | `--omit=dev` 0; all deps: 12 (1 high, 11 moderate) in electron-builder tooling, see F8 |
| `npx @nodesecure/cli cwd` (3.1.0) | no vulns; flags: minified identifiers, MD5 in `react-dom/server` (unused), `scheduler` 0.x semver, one false-positive integrity warning |
| `pip-audit -r requirements.txt` / `requirements-ai.txt` | No known vulnerabilities |
| `pip-audit` (dev venv) | see F7 |
| `bandit -r backend installer launch.py` | 1 High (F6, fixed), 1 Medium (B310 `urlopen` on fixed `http://127.0.0.1` URLs, accepted), 42 Low (subprocess/assert/random, reviewed) |
| `semgrep` 1.188 (`p/python`, `p/typescript`, `p/react`, `p/javascript`, `p/secrets`; 163 files, run in WSL because the native Windows build crashes) | 1 result: F6 (the rule still matches the call) |
| `gitleaks` 8.30.1 (`git` + `dir`) | no leaks |
| `njsscan` | not run: semgrep's JS/TS packs cover the same ground |

## 3. External network & filesystem footprint (installed app)

**Listens:** `127.0.0.1:8000` (backend + editor; the desktop app picks the next free port if 8000 is taken). When the user starts a GGUF chat model, also `127.0.0.1:<llama_server_port>` (default 8081). Never `0.0.0.0`.

**Outbound, automatic:** none at startup apart from loopback health checks:
- Ollama `127.0.0.1:11434`
- ComfyUI `127.0.0.1:8188`
- LM Studio `127.0.0.1:1234`

**Outbound, on user action only:**
- First start: `pypi.org` / `files.pythonhosted.org` (`pip install -r backend/requirements.txt`). No winget or other installer is run any more (av-experiment branch): Python comes from the bundled `runtime/` (`build.py --python-runtime`) or the machine, otherwise the app explains where to get it.
- Model downloads: `huggingface.co` (catalog models, GGUF files, Whisper/Kokoro weights on first use). Ollama pulls go through the user's own local Ollama.
- Cloud LLMs, only when a key is set and that provider is chosen:
  - `api.openai.com`
  - `api.anthropic.com`
  - `generativelanguage.googleapis.com`
  - `openrouter.ai`
  - or a user-set OpenAI-compatible URL
- Optional CLI providers (`claude`, `codex`, `gemini`), if installed and selected.
- Help links open in the user's browser.

**Processes started:**
- `python` (venv), `uvicorn`
- `ffmpeg`, `blender -b --factory-startup`, `llama-server`, `ollama serve`, ComfyUI, `nvidia-smi`
- the audio worker (`python workers/audio_server.py`)
- the default browser, via `webbrowser.open`

All are launched with argument lists, and all stop when the launcher window closes.

**Writes:**

| Location | What |
|---|---|
| `%LOCALAPPDATA%\Programs\OpenAuteur\` | install dir, per user (Electron app + `resources\app\`) |
| `%APPDATA%\OpenAuteur\` (desktop app) | `python-env\`, `settings.json`, `projects\`, `gguf_models\`; kept on uninstall. The browser-preview (`inno`) build keeps these under the install dir's `backend\` instead |
| `…\backend\.venv\` | Python env, removed on uninstall |
| `…\backend\settings.json` | settings |
| `…\backend\render_timings.json` | render timings |
| `…\backend\projects\` | timelines, uploads, renders, exports; kept on uninstall |
| `…\backend\gguf_models\` | or the user-chosen `gguf_dir` |
| the user-chosen ComfyUI folder's `models\` | model downloads |
| `%TEMP%\oa_voice_*`, `%TEMP%\openauteur_codex_*`, `.oa_export_*` next to the export | temporary, deleted after use |
| Hugging Face / torch caches under `%USERPROFILE%\.cache` | written by the model libraries |
| Windows Credential Manager, service `OpenAuteur` | API keys |

Shortcuts go in the Start Menu, plus the Desktop if the user opts in. Nothing in the registry beyond Inno Setup's own per-user uninstall entry (HKCU).

## 4. Build output & Trend Micro readiness

Built from the merged code with `installer/build.py --target desktop --version 0.2.1` (PyInstaller 6.22.3,
electron-builder 26.18.0, Electron 45.6.2, Inno Setup 6, Python 3.12):

| File | SHA-256 | Signed |
|---|---|---|
| `OpenAuteur-Setup-0.2.1.exe` (121,445,726 B) | `92256626941CDA150268CB8E049F2DE09534F7DC348A7BCDC56C280EAA1D0738` | No |
| `OpenAuteur.exe` (Electron window, 250,661,888 B) | `71DE658BB662E25E76BC0EA910AC7F36CDC3CC6F7CEF9486073DB10C71C2F161` | No |
| `resources\app\engine\OpenAuteur-engine.exe` (1,683,108 B) | `58677641DE16702347F3A7B20C2B6CA1274E379BC0DEC368DEBF0167ED59C930` | No |

All three carry version info (company "OpenAuteur contributors", version 0.2.1). The engine is unpacked
(`engine\_internal\`), not UPX-packed. The staged app passed `audit_stage`: no `.env`, maps, settings, venvs or tests.

These hashes belong to this specific build. PyInstaller and Inno Setup output is not byte-reproducible, so rebuild and re-hash, then sign, before publishing.

Checklist:
- [x] No admin elevation (`PrivilegesRequired=lowest`, `asInvoker`); installs per user
- [x] No self-extraction to `%TEMP%` (`--onedir`), no UPX packing
- [x] Version resource (company/product/version) on the launcher and the setup
- [x] No `.env`, settings, keys, source maps, tests or venvs in the package (enforced by `audit_stage`)
- [x] No persistence, registry writes beyond the uninstaller, hidden windows, or shell strings
- [x] The server binds to loopback only, with Host/Origin checks
- [ ] **Code-sign all three executables**: the build already supports it (`installer/signing.py`, `build.py --sign require`). It signs the engine after PyInstaller, `OpenAuteur.exe` after electron-builder, and the setup plus its uninstaller through Inno Setup's `SignTool`, all with SHA-256 and an RFC 3161 timestamp, then checks each file with `Get-AuthenticodeSignature`. What's missing is the certificate itself. An EV/OV certificate or Azure Trusted Signing (with `signtool` from the Windows SDK) builds SmartScreen/AV reputation fastest. The flow was tested end to end with a throwaway self-signed certificate.
- [ ] **Submit to Trend Micro** (Threat Encyclopedia → "Submit a suspicious file / false positive") *if* a scan flags it. Also check it on VirusTotal before release. Unsigned PyInstaller apps that run `pip`/`winget` on first start are common heuristic hits, so submitting proactively once per release is reasonable until the cert has reputation.
- [ ] Publish the SHA-256 values next to the download (and in the GitHub release notes).
