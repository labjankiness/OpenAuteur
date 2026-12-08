# Model catalog & hardware tiers (`model_catalog.json`, Prompt B10)

One JSON file read by the backend (`backend/core/model_catalog.py`), the launcher (`launch.py`), the Settings
UI (`frontend/src/components/ModelsSection.tsx`) and the chat-model picker (Prompt A11). Sizes and licences were
checked at the sources on the date in `checked` (Hugging Face model API, the ollama registry, GitHub).

## Tiers

The tier comes from the VRAM of the visual GPU (`primary_visual_device` after lane resolution), or from the
`hardware_tier` setting when the user forces one.

| Tier | VRAM | Video default | Image default | Captions | ComfyUI flags | Video size |
|---|---|---|---|---|---|---|
| `6gb` | < 7.5 GB | Wan 2.1 1.3B (fast) | SDXL-Lightning | Whisper base | `--lowvram --reserve-vram 0.5` | 360p |
| `12gb` | 7.5 – 13.5 | Wan 2.1 1.3B (fast) | SDXL-Lightning | Whisper small | `--reserve-vram 0.8` | 480p |
| `16gb` | 13.5 – 22 | Wan 2.1 1.3B (fast) | Flux Schnell fp8 | Whisper small | — | 480p |
| `24gb` | 22 – 40 | Wan 2.1 14B fp8 + lightx2v | Flux Schnell fp8 | Whisper large-v3-turbo | — | 480p |
| `48gb` | ≥ 40 | Wan 2.2 A14B fp8 + lightx2v | Flux Schnell fp8 | Whisper large-v3-turbo | `--highvram` | 720p |

All tiers run audio after the video on a single GPU and unload models between stages (48 GB keeps them).
`6gb` and `12gb` also ask Ollama to unload the plan writer (`keep_alive: 0`) before a render starts.
The launcher starts ComfyUI with the tier's flags (`OPENAUTEUR_COMFYUI_FLAGS` overrides them); Settings → Models
warns when the running ComfyUI lacks them.

## Model entries

| Field | Meaning |
|---|---|
| `id`, `task`, `name` | `task` ∈ `plan_llm, video, image, tts, captions, music, sfx, upscale` |
| `engine` | `comfyui`, `ollama`, `kokoro`, `faster_whisper`, `audiocraft`, `ffmpeg` (or a not-yet-wired one) |
| `engine_model` | what the engine loads (Ollama tag, Whisper size, Hugging Face id) |
| `supported` | `false` = listed for reference, not wired into a worker yet (F5-TTS, Stable Audio Open, Real-ESRGAN) |
| `verified` | `true` = run on real hardware in this project |
| `min_vram_gb`, `quality`, `speed` | rough guide; quality/speed are 1 – 5 |
| `license` | `name`, `commercial` (`yes` / `limited` / `no`), `note`, `url` |
| `files` | ComfyUI files: `folder` under `models/`, `file`, `size_gb`, `url`; `preset: "fast"` = only the fast graph needs it; `check_folder` = the listing ComfyUI shows it in (GGUF files: `unet_gguf`) |
| `workflows` | bundled graph per preset (`fast` / `quality`, images: `default`) in `backend/workers/comfy_workflows/` |
| `sampler` | default `steps` / `cfg` per preset (the `video_steps` / `video_cfg` settings override) |
| `fps`, `frame_step`, `size_multiple`, `native_resolution` | video geometry (Wan: 16 fps, 4k+1 frames, ×16; LTX: 24 fps, 8k+1, ×32; Wan 2.2 5B: 24 fps, ×32) |
| `image_sizes` | native image sizes per aspect ratio |
| `requires_nodes` | custom ComfyUI nodes (GGUF models need ComfyUI-GGUF) |
| `download` | non-ComfyUI models: `ollama` (pull), `on_first_use` (Hugging Face cache), `none` |

## Licences to watch

- **CausVid LoRA** (Wan 2.1 1.3B fast preset): CC BY-NC-SA 4.0, non-commercial. Use the quality preset, or a
  commercially licensed distillation, for monetised videos.
- **MusicGen / AudioGen** weights: CC BY-NC 4.0, non-commercial.
- **Flux.1 Dev**: non-commercial weights (outputs may be used commercially under its licence).
- **F5-TTS** weights: CC BY-NC 4.0.
- **LTX-Video 0.9.6+**: free under US$10M annual revenue. **SDXL-Turbo / Stable Audio Open**: free under US$1M.

## Settings

`hardware_tier` (null = detect), `model_choices` (task → model id; missing or unsupported = tier default),
`comfyui_dir` (ComfyUI folder for downloads; null = `OPENAUTEUR_COMFYUI_DIR`, which the launcher sets). An explicit
`comfy_video_workflow` / `comfy_image_workflow`, `musicgen_model` / `audiogen_model` or `video_resolution` still
wins over the catalog choice.

## API

`GET /api/models` (catalog + install status from the running ComfyUI/Ollama + profile + downloads),
`POST /api/models/download {model_id}` (ComfyUI files only, started by the user's click, written as `.part` then
renamed, disk space checked first), `GET /api/models/downloads`, `POST /api/models/downloads/{id}/cancel`.
The first-run check (`GET /api/status?setup=true`) lists the files of the *chosen* video/image models, with the
`model_id`, `url` and `size_gb` from this catalog.
