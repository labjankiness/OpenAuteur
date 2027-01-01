# `shared/` — OpenAuteur Contracts

These JSON files are canonical **example documents** for every payload that crosses the
frontend ⇄ API ⇄ scheduler/worker boundary. Field names, enums and defaults here are the
single source of truth. Mirrors:

| Contract | Python (Pydantic v2) | TypeScript |
|---|---|---|
| `timeline_schema.json` | `backend/models/timeline.py` | `frontend/src/types/timeline.ts` |
| `production_plan_schema.json` | `backend/models/plan.py` | `frontend/src/types/plan.ts` |
| `progress_event_schema.json` | `backend/models/events.py` | `frontend/src/types/api.ts` |
| `settings.example.json` | `backend/models/settings.py` | `frontend/src/types/api.ts` |

Changing any field means updating **all three** places in the same change (CLAUDE.md rule 1).

## Timeline (`timeline_schema.json`, v1.4.0)

| Field | Type / Enum | Notes |
|---|---|---|
| `aspect_ratio` | `"16:9" \| "9:16" \| "1:1"` | Output frame. |
| `fps` | int | Default 24. |
| `gpu_config.mode` | `"auto" \| "single" \| "multi"` | `single` = sequential with memory cleanup; `multi` = visual on primary, audio/LLM on secondary. |
| `track_state.<track>` | `{muted, solo, locked}` | Exporter must skip muted tracks; if any track is `solo`, only soloed tracks render. |
| `tracks` | keys: `overlay_text`, `b_roll`, `video_main`, `voiceover`, `sfx`, `music` | Each is an ordered list of clips (sorted by `start_sec`). |
| `markers` | `[{id, time_sec, label, color}]` | *v1.3.0.* Named points on the timeline (sorted by `time_sec`, `time_sec` ≥ 0, `color` a CSS hex such as `#f59e0b`). Used for navigation and snapping only; the exporter ignores them. Older projects load with `[]`. |
| `thumbnail.status` | clip status enum | |
| `platform_preset` | `"custom" \| "youtube" \| "youtube_shorts" \| "tiktok" \| "instagram_reels"` | *v1.4.0.* The platform the video is for. Choosing a preset sets `aspect_ratio`, `target_duration_sec`, `caption_style` and `export_settings` from `platform_presets.json`; `custom` means hand-picked settings. Older projects load as `custom`. |
| `target_duration_sec` | float > 0 \| null | *v1.4.0.* Intended length (pre-fills the Showrunner's length). `null` = not set. |
| `caption_style` | `"standard" \| "bold_centered"` | *v1.4.0.* `standard`: boxed captions near the bottom. `bold_centered`: large bold white text with a black outline, wrapped and placed inside the short-form safe zone (clear of the top bar, bottom caption/CTA area and right action rail). Titles (`text` clips) are unaffected. |
| `export_settings` | object, below | *v1.4.0.* Older projects load with the defaults shown. |

### Export settings (v1.4.0)

| Field | Type / Enum | Default | Notes |
|---|---|---|---|
| `resolution` | `"720p" \| "1080p" \| "1440p" \| "2160p"` | `1080p` | Short side of the frame (16:9 1080p = 1920×1080, 9:16 1080p = 1080×1920). Clip `transform`/keyframe x/y are in 1080p units and scale with it. |
| `video_codec` | `"h264"` | `h264` | Encoder auto-selected per OS/GPU (CLAUDE.md rule 7). |
| `h264_profile` | `"baseline" \| "main" \| "high"` | `high` | Passed as `-profile:v`. |
| `video_bitrate_kbps` | int \| null | `null` | `null` = constant quality; else a target bitrate (`-b:v`, with `-maxrate`/`-bufsize`). |
| `audio_codec` | `"aac"` | `aac` | |
| `audio_bitrate_kbps` | int 64–512 | `192` | |
| `audio_sample_rate` | `44100 \| 48000` | `48000` | |
| `loudness_lufs` | float −30…−5 \| null | `-14.0` | Integrated loudness target (single-pass `loudnorm`); `null` = off. |
| `true_peak_db` | float −9…0 | `-1.0` | Loudness true-peak ceiling. |
| `max_duration_sec` | float \| null | `null` | Platform length limit; a longer export still renders but warns. |
| `thumbnail_width`, `thumbnail_height` | int | `1280`, `720` | The generated thumbnail is scale-cropped to this size after a render. |

### Platform presets (`platform_presets.json`)

The preset table. Mirrors: `backend/models/presets.py` and `frontend/src/lib/presets.ts` (tests on both sides fail if
they drift from this file). Each entry: `id`, `label`, `description`, `aspect_ratio`, `target_duration_sec`,
`caption_style`, `resolutions` (choices offered in the UI) and a full `export_settings` object.

### Clip

| Field | Type / Enum | Notes |
|---|---|---|
| `id` | string | Unique across the timeline. |
| `type` | `"ai_video" \| "ai_image" \| "media_video" \| "media_image" \| "media_audio" \| "tts" \| "music" \| "sfx" \| "caption" \| "text"` | |
| `start_sec`, `duration_sec` | float ≥ 0 | Position on the timeline. |
| `source_path` | string \| null | **Forward-slash path relative to the backend media root** (served at `/media/<source_path>`). Never an absolute OS path. |
| `source_original_path` | string \| null | *v1.4.x.* Set when an AI clip was upscaled to the export resolution (Real-ESRGAN via ComfyUI, `model_choices.upscale`): the generated file `source_path` was made from, same path rules; kept so the clip can be upscaled again at another size. `null`/absent = not upscaled (the exporter then scales with Lanczos + a mild sharpen). Older projects load with `null`. |
| `source_in_sec` | float ≥ 0 (default 0) | Offset into the source media (set by trim-left and razor split). |
| `prompt` | string | Generation prompt (AI clip types). |
| `text` | string \| null | Narration text (`tts`) or on-screen text (`caption`/`text`). |
| `requires_3d`, `requires_sim` | bool | Routes the clip through the Blender worker first. |
| `status` | `"planned" \| "queued" \| "generating" \| "ready" \| "failed"` | |
| `volume_db` | float (default 0.0) | Clip gain in dB; −60 or lower = silent. |
| `transform` | `{x, y, scale, rotation}` | x/y in output pixels from centre, scale multiplier, rotation degrees. |
| `transition_in` | `"none" \| "crossfade" \| "fade_black" \| "dip_white" \| "wipe_left"` | Applied at the clip's head. |
| `transition_duration_sec` | float 0.1–3.0 (default 0.5) | *v1.2.0.* Length of `transition_in`; rendering clamps it to the clip's length. A crossfade holds the previous clip's last frame for this long. |
| `gen_overrides` | `{model, seed, steps, cfg}` \| null | *v1.4.0.* Pro-mode generation overrides for AI clips; each field `null` = the workflow's own value (`seed` ≥ 0, `steps` 1–200, `cfg` 0–30, `model` a checkpoint / UNet file name that ComfyUI lists, else the clip fails with "model not installed"). Applied on the next generation; for a clip that has overrides, the renderer writes the seed it used back into `seed` so the result can be reproduced (clear it for a new random one). Older projects load with `null`. |
| `keyframes` | `[{time_sec, x, y, scale, rotation, easing}]` | `time_sec` is relative to clip start; `easing` ∈ `"linear" \| "ease_in" \| "ease_out" \| "ease_in_out"`. Linear interpolation between keyframes overrides `transform`. |

## Production Plan (`production_plan_schema.json`)

Output of `POST /api/plan/generate`. Nothing renders until the (possibly user-edited) plan is
sent to `POST /api/plan/approve` — the Human-in-the-Loop gate (CLAUDE.md rule 2).

- `status`: `"draft" \| "approved" \| "rendering" \| "complete" \| "failed"`
- `source`: the Showrunner provider that drafted the plan — `"ollama" \| "openai_compat" \| "anthropic" \| "openai" \| "gemini" \| "openrouter" \| "codex_cli" \| "mock"` (the four cloud ids only appear in plans saved by older versions). `mock` means every configured provider failed and a template plan was used. Older plans (`"ollama"` / `"mock"`) stay valid.
- `platform_preset` (v1.4.0, default `custom`): the platform chosen in the Showrunner. `POST /api/plan/approve` builds the
  timeline with that preset, then applies the request's optional `export_settings` / `caption_style` (the editor sends
  the open project's, so Pro-mode changes survive approval).
- `scenes[]` map to `video_main` clips laid end-to-end; `narration` → `voiceover` `tts` clips (+ `overlay_text` captions when `audio.generate_captions`); `sfx[]` → `sfx` clips; `audio.music_prompt` → one `music` clip spanning the whole timeline.

**Approval request extras.** `POST /api/plan/approve` also takes `save_project: bool` (default `false`, A11): when
true the backend writes the new timeline into the plan's project before rendering starts. The editor saves its own
copy and leaves it off; the MCP server (`backend/mcp_server.py`) sets it. `POST /api/projects` `{title,
platform_preset, project_id?}` creates an empty project with the preset applied (409 if the id exists).

**Licence check.** `POST /api/plan/licence-check` `{plan}` is read-only (no job, no settings change). It resolves the
models the plan would use (video always, narration → `tts`, `audio.music_prompt` → `music`, scene `sfx` → `sfx`, Flux
thumbnail → `image`, `upscale`) from `settings.model_choices` / the hardware tier and the `license.commercial` field
(and `preset_licenses.fast` for the fast preset's LoRA) of `model_catalog.json`. Response: `platform_preset`,
`monetisable` (YouTube, YouTube Shorts, TikTok, Instagram Reels), `video_preset`, `offending[]` (`task`, `model_id`,
`name`, `part`, `licence`, `note`, `url`, `via_preset`, `alternatives[]`), `warn` (`offending` is non-empty and the
platform is monetisable) and `actions[]` (`kind`: `video_preset` | `model_choice` | `clear_music`, `value`, `label`).
The approval card shows the warning and applies an action only when the user clicks it.

## MCP server (`backend/mcp_server.py`, A11)

stdio MCP server for LM Studio, Claude Desktop and other MCP clients; it only calls the backend's HTTP API
(`--api`, default `http://127.0.0.1:8000`). Tools: `list_projects`, `open_project`, `create_project`,
`draft_plan`, `show_draft`, `edit_draft`, `approve_plan`, `render_status`, `regenerate_clip`, `export_video`.
Drafts live in the server process; `approve_plan` needs `plan_id` and the `draft_version` the user saw, so the
gate above still holds. `GET /api/mcp/config` returns the `mcp.json` entry (`{"mcpServers": {"openauteur":
{command, args, env}}}`) and `POST /api/mcp/test` starts the server and lists its tools.

## Progress Event (`progress_event_schema.json`)

Streamed over `ws://<host>/ws/progress` (optionally `?job_id=`).

- `kind`: `"render" \| "regenerate" \| "export"`
- `stage`: `"queued" \| "audio" \| "captions" \| "3d" \| "sim" \| "visual" \| "thumbnail" \| "export" \| "done"`
- `status`: `"pending" \| "running" \| "completed" \| "failed"`
- `progress`: 0.0–1.0 (job-level)
- `result`: optional object. A `completed` audio/visual task event carries `{"clip": {"id", "source_path", "source_in_sec", "duration_sec", "source_original_path"}}` so the clip plays before the job ends. On the final `done` event it carries `{"timeline": <Timeline>}` (render/regenerate) or `{"output_url": "<relative url>"}` (export).
- Timings (scheduler task events, optional): `elapsed_sec` (how long the task took, on `completed`/`failed`), `eta_sec` (estimated seconds left for the whole job), `eta_source` (`"history"` = this machine's past renders, stored in `backend/render_timings.json`; `"default"` = built-in guess), `stage_timings` (seconds per stage so far). A finished render's `result` also has `stage_timings`.

## Settings (`settings.example.json`)

Persisted at `backend/settings.json` (git-ignored). Device ids: `cuda:N` (NVIDIA), `mps` (Apple Silicon),
`cpu`, and `dml:N` (a non-NVIDIA GPU on Windows, N = DXGI adapter index). `gpu_mode` `auto`/`multi` runs two
lanes when there is a CUDA GPU plus a second GPU: visual on `primary_visual_device`, audio/captions on
`secondary_audio_llm_device`. A `dml:N` audio lane runs models through torch-directml when installed (else
on the CPU, still in parallel), and exports are encoded on that GPU (AMF / QSV). Read by the API and available to Lane B
workers for binary/device resolution. `ffmpeg_path` / `blender_path` of `null` mean "auto-resolve"
(`shutil.which` → standard per-OS install paths). `comfy_video_workflow` / `comfy_image_workflow` point
to ComfyUI workflows exported via *Save (API Format)*; `null` uses the bundled templates in
`backend/workers/comfy_workflows/`. `caption_font_path` (`null` = OS default font) is used for burned-in
captions. `cloud_provider` names an adapter in `backend/providers/` that is tried when local ComfyUI is
unreachable (`null` = local only). `audiocraft_python` is the Python executable of a separate venv with
AudioCraft (it pins an old torch); music/SFX run in a worker process started with it (`null` = the
backend's own Python). Render speed (B7): `video_preset` `"quality"` (default since 0.3.5: commercially licensed, safe to monetise) runs
30 steps at cfg 6; `"fast"` (opt-in, **not for monetised videos**: the LoRA is CC BY-NC-SA 4.0) adds a step-distillation LoRA
(`video_fast_lora`, null = `Wan21_CausVid_bidirect2_T2V_1_3B_lora_rank32.safetensors` in ComfyUI `models/loras`)
and samples ~8 steps at cfg 1, falling back to `"quality"` (30 steps, cfg 6) when the LoRA is missing;
`video_steps` / `video_cfg` / `video_resolution` (`"360p" | "480p" | "720p"`) override the preset (null = preset
value). `thumbnail_source` `"frame"` (default) takes the thumbnail from the rendered video, `"flux"` generates it.
In `auto` mode a `dml:N` GPU without torch-directml doesn't count as a second lane: audio runs on the CUDA GPU,
`single_lane_audio` `"after_visual"` (default) or `"before_visual"` the video. `musicgen_model` / `audiogen_model` pick the AudioCraft checkpoints (Hugging Face id
or local folder; `null` = `facebook/musicgen-small` / `facebook/audiogen-medium`, or the
`OPENAUTEUR_MUSICGEN_MODEL` / `OPENAUTEUR_AUDIOGEN_MODEL` env vars). AudioGen has only the one public
checkpoint (~6 GB with its text encoder), so there is no smaller default.


**Updates (B13).** `check_updates` (default `true`; opt-out) lets `GET /api/updates` ask GitHub Releases
(`labjankiness/OpenAuteur`, `releases/latest`, 4 s timeout, cached ~6 h, quiet when offline) whether a newer version
than `backend/version.py` `APP_VERSION` (the single version source; `desktop/package.json` and the installer build
follow it) exists. Response: `{current, latest, update_available, checked, enabled, release_url,
installer_asset_url|null, notes|null, error|null}` (`?force=true` skips the cache). With `false` no request is made.
It never downloads or installs: the UI only links to the release page or offers the installer as a click-only download.

**Models & VRAM groups (B10).** `model_choices` (task → catalog or `custom:` model id; any model can be picked,
the visual GPU's VRAM only sets the recommended default), `custom_models` (Hugging Face files the user added) and
`comfyui_dir` (where model downloads go) are described in `MODEL_CATALOG.md`, with
the catalog itself in `model_catalog.json`.

**Showrunner LLM providers.** `llm_provider` picks who drafts plans: `ollama` (local, model =
`ollama_model`), `openai_compat` (a local OpenAI-compatible server at `openai_compat_url` — LM Studio,
llama.cpp `llama-server`, vLLM) or
`codex_cli` (the user's own signed-in OpenAI Codex CLI, using their ChatGPT plan limits).
`llm_polish_provider` does the same for prompt polishing (`null` = same as `llm_provider`).
`llm_fallbacks` are tried in order when the chosen provider fails or returns an invalid plan; the
template plan comes last. `llm_models` maps a provider id to a model id (missing = the provider's
default); `llm_timeout_sec` caps each call. The cloud API-key providers (`anthropic`, `openai`, `gemini`,
`openrouter`) and the Claude Code / Gemini CLI rows were removed: a settings file that still names one is
cleaned up on load (`ollama`, `null`, dropped from `llm_fallbacks` and `llm_models`). **API keys are never stored
here**: the OpenAI-compatible server's optional key goes in the OS keychain via `PUT
/api/ai/providers/openai_compat/key` (`keyring`), and the API only ever returns whether a key is set and its last
4 characters.

**GGUF from Hugging Face (A11).** `gguf_dir` (`null` = `backend/gguf_models`, git-ignored) holds `.gguf` files
the user downloads from Hugging Face (only after clicking Download), as `<owner>__<repo>/<file>`.
`llama_server_path` (`null` = `shutil.which("llama-server")`, then standard per-OS locations; the macOS ones are
untested) and `llama_server_port` (default 8081, bound to 127.0.0.1) are used to start llama.cpp `llama-server`
with an argument list; starting a model sets `openai_compat_url` and `llm_models.openai_compat` so the
`openai_compat` provider drafts plans with it. OpenAuteur never installs llama.cpp.

## Setup check: starter pack and package install (Prompt B13)

No timeline, settings or plan fields changed. New click-only endpoints (each needs `"confirm": true`; nothing starts by itself):
`GET /api/setup/starter-pack` (plan for the detected VRAM group: one commercially licensed small chat model, Wan 2.1 1.3B
model + text encoder + VAE, Kokoro, Whisper small, with sizes, licences and installed state; the non-commercial CausVid
LoRA is listed under `optional`), `POST /api/setup/starter-pack/download` (`{confirm, include_causvid, set_quality_preset}`
→ ComfyUI file downloads via `models_api.downloads`; the chat model is pulled by the UI through `POST /api/ai/ollama/pull`),
`GET /api/setup/packages`, `POST /api/setup/packages/install` (`{confirm, torch_index?}`, runs `sys.executable -m pip` as an
argument list), `GET /api/setup/packages/install?after=<seq>` (status + log lines) and `POST /api/setup/packages/install/cancel`.
Types: `StarterPack`, `PackagesStatus`, `PackageInstallJob` in `frontend/src/types/api.ts`.
Catalog files may carry an optional `sha256` (verified before the `.part` is renamed) and a per-file `license` (the CausVid LoRA).
