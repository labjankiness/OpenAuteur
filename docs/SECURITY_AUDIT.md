# OpenAuteur — Security & Desktop-Safety Audit (2026-12-09)

Scope: `master` @ `99d44d6` (Windows installer commit) plus the fixes on branch `claude/security-audit`.
OpenAuteur is **not** a Node app at runtime: it is a FastAPI (Python) backend that serves a pre-built React editor.
Node is only used at build time (`npm run build`). The Windows deliverable is a PyInstaller-frozen launcher
(`installer/bootstrap.py` → `OpenAuteur.exe`) wrapped by an Inno Setup installer (`OpenAuteur-Setup-<ver>.exe`).

## 1. Findings & fixes applied

| # | Severity | Finding | Fix (file:line) |
|---|---|---|---|
| F1 | **High** | **DNS rebinding.** The unauthenticated API on `127.0.0.1:8000` accepted any `Host` header. A web page whose domain re-resolves to 127.0.0.1 becomes "same-origin" with the API and can read and write everything, including `PUT /api/settings`, whose `ffmpeg_path` / `blender_path` / `llama_server_path` / `audiocraft_python` name programs the backend then runs. The chain ends in code execution if an attacker-controlled file exists on disk (e.g. a browser download). | New `backend/api/security.py` (`LocalOnlyMiddleware`): requests must name `localhost`, `127.0.0.1` or `[::1]`, otherwise `400`. Wired in `backend/main.py:29` as the outermost middleware. `OPENAUTEUR_ALLOWED_HOSTS` adds hosts for a deliberate LAN setup. |
| F2 | Medium | **Cross-site writes (CSRF) and WebSocket hijack.** CORS only stops other sites from *reading* responses. "Simple" requests still went through: multipart `POST /api/media/upload` and `/api/voice/transcribe`, bodiless POSTs such as `/api/jobs/{id}/cancel`, and the `/ws/progress` WebSocket, which streams prompts and paths. | Same middleware: `POST`/`PUT`/`PATCH`/`DELETE` and WebSocket handshakes with a non-loopback `Origin` (or `Sec-Fetch-Site: cross-site`) get `403`, and the WebSocket is closed with code 1008. Requests without `Origin` (MCP server, launcher, curl) still work. |
| F3 | Critical/Moderate (dev-only) | `npm audit` flagged dev deps: `tinypool` ≤2.1.1 (prototype-pollution → RCE, 2 critical) and `@vitest/mocker` (path traversal / code injection, moderate), via `vitest@3`. They are not shipped, but they run on the build machine. | `frontend/package.json:27` → `vitest ^5.1.2`; lockfile regenerated. `npm audit` now reports **0 vulnerabilities**, and 87/87 tests, `tsc` and the build pass. |
| F4 | Medium (AV readiness) | The launcher was frozen `--onefile`, which unpacks a Python runtime into `%TEMP%` at every start (a top heuristic trigger for AV, Trend Micro included). UPX was used automatically whenever it was on `PATH`, and the exe had no version resource. | `installer/build.py:101` `freeze_command()`: `--onedir --noupx --version-file` (company/product/version from `version_resource()`, `:73`). Stage copies `OpenAuteur.exe` + `_internal/` (`:143`). |
| F5 | Low | The packaging ignore list did not exclude `.env*`, key/cert files or source maps, and nothing checked the staged tree. | `installer/build.py:32` (`BACKEND_IGNORE` adds `.env`, `.env.*`, `*.pem`, `*.key`, `*.pfx`, `*.p12`, `*.map`, caches). `audit_stage()` (`:117`) fails the build if any secret, env, venv, test, project or source map is staged (`:144`). `.gitignore` gains `.env*` / key patterns. |
| F6 | Low | Bandit B324 (High/High): SHA-1 used for a Blender render seed (not security). | `backend/workers/blender_3d_worker.py:65` `usedforsecurity=False`. |
| F7 | Info (this dev machine only) | `pip-audit` of the developer's `backend/.venv`: `filelock 4.2.4` (14 CVEs, fixed in 4.3.0) and `setuptools 78.1.0` (fixed in 84.1.0). Fresh installs (what the installer does) resolve clean. | Not changed automatically (other sessions use that venv). Run `backend\.venv\Scripts\python -m pip install -U filelock setuptools`. |

Tests: `backend/tests/test_security.py` (Host/Origin rules, live app checks, staging audit, freeze flags,
`PrivilegesRequired=lowest`). Backend **216 passed, 1 skipped**, frontend **87/87**, `tsc` and build green.
Live smoke test of the staged app on port 8011: the editor's own requests work (settings, project create, upload,
WebSocket `101`); a rebinding Host gets `400`; cross-site upload, settings `PUT` and WebSocket get `403`.

### Reviewed, no change needed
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
| `npm audit` (all) | 3 (2 critical, 1 moderate, dev-only) → **0** after F3 |
| `npx @nodesecure/cli cwd` (3.1.0) | no vulns; flags: minified identifiers, MD5 in `react-dom/server` (unused), `scheduler` 0.x semver, one false-positive integrity warning |
| `pip-audit -r requirements.txt` / `requirements-ai.txt` | No known vulnerabilities |
| `pip-audit` (dev venv) | see F7 |
| `bandit -r backend installer launch.py` | 1 High (F6, fixed), 1 Medium (B310 `urlopen` on fixed `http://127.0.0.1` URLs, accepted), 42 Low (subprocess/assert/random, reviewed) |
| `semgrep` 1.188 (`p/python`, `p/typescript`, `p/react`, `p/javascript`, `p/secrets`; 163 files, run in WSL because the native Windows build crashes) | 1 result: F6 (the rule still matches the call) |
| `gitleaks` 8.30.1 (`git` + `dir`) | no leaks |
| `njsscan` | not run: semgrep's JS/TS packs cover the same ground |

## 3. External network & filesystem footprint (installed app)

**Listens:** `127.0.0.1:8000` (backend + editor). When the user starts a GGUF chat model, also `127.0.0.1:<llama_server_port>` (default 8081). Never `0.0.0.0`.

**Outbound, automatic:** none at startup apart from loopback health checks:
- Ollama `127.0.0.1:11434`
- ComfyUI `127.0.0.1:8188`
- LM Studio `127.0.0.1:1234`

**Outbound, on user action only:**
- First start: `pypi.org` / `files.pythonhosted.org` (`pip install -r backend/requirements.txt`). If Python is missing and the user says yes, `winget install Python.Python.3.12 --scope user`.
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
| `%LOCALAPPDATA%\Programs\OpenAuteur\` | install dir, per user |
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

Built with `installer/build.py --version 0.1.0` (PyInstaller 6.22.3, Inno Setup 6, Python 3.12):

| File | SHA-256 | Signed |
|---|---|---|
| `dist/OpenAuteur-Setup-0.1.0.exe` (7,792,291 B) | `8BC64199E60FD7495C90E05E31BFB05185596A555BDC1C42468A6306A670D125` | No |
| `OpenAuteur.exe` inside it (1,682,696 B) | `859A823C9A70757472D0C4711E60EA2FA4E0830154A534D6DF63CDDDB0234B9B` | No |

These hashes belong to this specific build. PyInstaller and Inno Setup output is not byte-reproducible, so rebuild and re-hash, then sign, before publishing.

Checklist:
- [x] No admin elevation (`PrivilegesRequired=lowest`, `asInvoker`); installs per user
- [x] No self-extraction to `%TEMP%` (`--onedir`), no UPX packing
- [x] Version resource (company/product/version) on the launcher and the setup
- [x] No `.env`, settings, keys, source maps, tests or venvs in the package (enforced by `audit_stage`)
- [x] No persistence, registry writes beyond the uninstaller, hidden windows, or shell strings
- [x] The server binds to loopback only, with Host/Origin checks
- [ ] **Code-sign both executables** (Authenticode, SHA-256, RFC 3161 timestamp). An EV cert or Azure Trusted Signing builds SmartScreen/AV reputation fastest. Sign `OpenAuteur.exe` before `ISCC` runs and the setup afterwards: add a `SignTool=` line to `OpenAuteur.iss` and a `signtool sign /fd SHA256 /tr <tsa> /td SHA256` step in `build.py`.
- [ ] **Submit to Trend Micro** (Threat Encyclopedia → "Submit a suspicious file / false positive") *if* a scan flags it. Also check it on VirusTotal before release. Unsigned PyInstaller apps that run `pip`/`winget` on first start are common heuristic hits, so submitting proactively once per release is reasonable until the cert has reputation.
- [ ] Publish the SHA-256 values next to the download (and in the GitHub release notes).
