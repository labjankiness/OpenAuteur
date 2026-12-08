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

## Timeline (`timeline_schema.json`, v1.3.0)

| Field | Type / Enum | Notes |
|---|---|---|
| `aspect_ratio` | `"16:9" \| "9:16" \| "1:1"` | Output frame. |
| `fps` | int | Default 24. |
| `gpu_config.mode` | `"auto" \| "single" \| "multi"` | `single` = sequential with memory cleanup; `multi` = visual on primary, audio/LLM on secondary. |
| `track_state.<track>` | `{muted, solo, locked}` | Exporter must skip muted tracks; if any track is `solo`, only soloed tracks render. |
| `tracks` | keys: `overlay_text`, `b_roll`, `video_main`, `voiceover`, `sfx`, `music` | Each is an ordered list of clips (sorted by `start_sec`). |
| `markers` | `[{id, time_sec, label, color}]` | *v1.3.0.* Named points on the timeline (sorted by `time_sec`, `time_sec` ≥ 0, `color` a CSS hex such as `#f59e0b`). Used for navigation and snapping only; the exporter ignores them. Older projects load with `[]`. |
| `thumbnail.status` | clip status enum | |

### Clip

| Field | Type / Enum | Notes |
|---|---|---|
| `id` | string | Unique across the timeline. |
| `type` | `"ai_video" \| "ai_image" \| "media_video" \| "media_image" \| "media_audio" \| "tts" \| "music" \| "sfx" \| "caption" \| "text"` | |
| `start_sec`, `duration_sec` | float ≥ 0 | Position on the timeline. |
| `source_path` | string \| null | **Forward-slash path relative to the backend media root** (served at `/media/<source_path>`). Never an absolute OS path. |
| `source_in_sec` | float ≥ 0 (default 0) | Offset into the source media (set by trim-left and razor split). |
| `prompt` | string | Generation prompt (AI clip types). |
| `text` | string \| null | Narration text (`tts`) or on-screen text (`caption`/`text`). |
| `requires_3d`, `requires_sim` | bool | Routes the clip through the Blender worker first. |
| `status` | `"planned" \| "queued" \| "generating" \| "ready" \| "failed"` | |
| `volume_db` | float (default 0.0) | Clip gain in dB; −60 or lower = silent. |
| `transform` | `{x, y, scale, rotation}` | x/y in output pixels from centre, scale multiplier, rotation degrees. |
| `transition_in` | `"none" \| "crossfade" \| "fade_black" \| "dip_white" \| "wipe_left"` | Applied at the clip's head. |
| `transition_duration_sec` | float 0.1–3.0 (default 0.5) | *v1.2.0.* Length of `transition_in`; rendering clamps it to the clip's length. A crossfade holds the previous clip's last frame for this long. |
| `keyframes` | `[{time_sec, x, y, scale, rotation, easing}]` | `time_sec` is relative to clip start; `easing` ∈ `"linear" \| "ease_in" \| "ease_out" \| "ease_in_out"`. Linear interpolation between keyframes overrides `transform`. |

## Production Plan (`production_plan_schema.json`)

Output of `POST /api/plan/generate`. Nothing renders until the (possibly user-edited) plan is
sent to `POST /api/plan/approve` — the Human-in-the-Loop gate (CLAUDE.md rule 2).

- `status`: `"draft" \| "approved" \| "rendering" \| "complete" \| "failed"`
- `source`: `"ollama" \| "mock"` — `mock` means Ollama was unreachable and a template plan was used.
- `scenes[]` map to `video_main` clips laid end-to-end; `narration` → `voiceover` `tts` clips (+ `overlay_text` captions when `audio.generate_captions`); `sfx[]` → `sfx` clips; `audio.music_prompt` → one `music` clip spanning the whole timeline.

## Progress Event (`progress_event_schema.json`)

Streamed over `ws://<host>/ws/progress` (optionally `?job_id=`).

- `kind`: `"render" \| "regenerate" \| "export"`
- `stage`: `"queued" \| "audio" \| "captions" \| "3d" \| "sim" \| "visual" \| "thumbnail" \| "export" \| "done"`
- `status`: `"pending" \| "running" \| "completed" \| "failed"`
- `progress`: 0.0–1.0 (job-level)
- `result`: optional object. A `completed` audio/visual task event carries `{"clip": {"id", "source_path", "source_in_sec", "duration_sec"}}` so the clip plays before the job ends. On the final `done` event it carries `{"timeline": <Timeline>}` (render/regenerate) or `{"output_url": "<relative url>"}` (export).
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
backend's own Python). Render speed (B7): `video_preset` `"fast"` (default) adds a step-distillation LoRA
(`video_fast_lora`, null = `Wan21_CausVid_bidirect2_T2V_1_3B_lora_rank32.safetensors` in ComfyUI `models/loras`)
and samples ~8 steps at cfg 1, falling back to `"quality"` (30 steps, cfg 6) when the LoRA is missing;
`video_steps` / `video_cfg` / `video_resolution` (`"360p" | "480p" | "720p"`) override the preset (null = preset
value). `thumbnail_source` `"frame"` (default) takes the thumbnail from the rendered video, `"flux"` generates it.
In `auto` mode a `dml:N` GPU without torch-directml doesn't count as a second lane: audio runs on the CUDA GPU,
`single_lane_audio` `"after_visual"` (default) or `"before_visual"` the video. `musicgen_model` / `audiogen_model` pick the AudioCraft checkpoints (Hugging Face id
or local folder; `null` = `facebook/musicgen-small` / `facebook/audiogen-medium`, or the
`OPENAUTEUR_MUSICGEN_MODEL` / `OPENAUTEUR_AUDIOGEN_MODEL` env vars). AudioGen has only the one public
checkpoint (~6 GB with its text encoder), so there is no smaller default.
