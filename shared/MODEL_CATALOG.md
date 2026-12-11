# Model catalog & VRAM groups (`model_catalog.json`, Prompt B10)

One JSON file read by the backend (`backend/core/model_catalog.py`), the launcher (`launch.py`), the Settings
UI (`frontend/src/components/ModelsSection.tsx`) and the chat-model picker (Prompt A11). Sizes and licences were
checked at the sources on the date in `checked` (Hugging Face model API, the ollama registry, GitHub).

## VRAM groups and recommendations

Tiers are a **label on models, not a mode**. Every picker in Settings → Models (video, image/thumbnail, narration,
captions, music, SFX, upscale, plan writer) lists *all* catalog models, grouped under the headings
`≤ 6 GB`, `8–12 GB`, `16 GB`, `24 GB`, `48 GB +` (a model's group = the tier its `min_vram_gb` falls in).
Anyone can pick any model, including one above their card: it is marked ("needs 24 GB") and the profile carries a
warning, nothing is blocked. The VRAM of the visual GPU (`primary_visual_device` after lane resolution) only picks
the **recommended** default per task (★ in the list, and the "Recommended for your GPU" option).

| Tier | VRAM | Recommended video | Image | Captions | ComfyUI flags | Video size |
|---|---|---|---|---|---|---|
| `6gb` | < 7.5 GB | Wan 2.1 1.3B (fast) | SDXL-Lightning | Whisper base | `--lowvram --reserve-vram 0.5` | 360p |
| `12gb` | 7.5 – 13.5 | Wan 2.1 1.3B (fast) | SDXL-Lightning | Whisper small | `--reserve-vram 0.8` | 480p |
| `16gb` | 13.5 – 22 | Wan 2.1 1.3B (fast) | Flux Schnell fp8 | Whisper small | — | 480p |
| `24gb` | 22 – 40 | Wan 2.1 14B fp8 + lightx2v | Flux Schnell fp8 | Whisper large-v3-turbo | — | 480p |
| `48gb` | ≥ 40 | Wan 2.2 A14B fp8 + lightx2v | Flux Schnell fp8 | Whisper large-v3-turbo | `--highvram` | 720p |

All tiers run audio after the video on a single GPU and unload models between stages (48 GB keeps them).
`6gb` and `12gb` also ask Ollama to unload the plan writer (`keep_alive: 0`) before a render starts.
The launcher starts ComfyUI with the flags of the tier its GPU falls in (`OPENAUTEUR_COMFYUI_FLAGS` overrides them);
Settings → Models warns when the running ComfyUI lacks them.

**6 GB check (2026-12-09).** On the RTX 5060 Ti 16 GB limited with `--reserve-vram 10 --lowvram`, a 4 s Wan 2.1
1.3B fast clip at 360p took 330 s cold and 18.6 s warm. Sampling used about 5.2 GB above idle; the VAE decode
peaked at 6.65 GB above idle (7.25 GB on the cold run). The reserve is a soft budget, so a real 6 GB card relies on
ComfyUI's tiled-VAE fallback when the decode runs out of memory: not yet tried on a real 6 GB card.

## Hugging Face models you add (GGUF)

Settings → Models → "Add a model from Hugging Face" takes a task (video/image), a **base** model whose bundled graph
will run it (`custom_bases` in `GET /api/models`: ComfyUI models with one main file; Wan 2.2 A14B has two experts and
is not a base; checkpoint graphs only take `.safetensors`), a repo (`owner/name`) and a file (`.gguf` /
`.safetensors`). Only the file size is read then (a `HEAD` on the resolve URL; gated repos are refused with a
message). The entry is saved in `custom_models` with id `custom:<file stem>`, licence "unknown" (the user must check
it) and `min_vram_gb` estimated from the size. The file downloads only when the user clicks Download.
A `.gguf` goes to `models/unet` and swaps the graph's `UNETLoader` for `UnetLoaderGGUF`, which needs the
[ComfyUI-GGUF](https://github.com/city96/ComfyUI-GGUF) custom node (city96, Apache-2.0; installs into
`custom_nodes/` plus `pip install gguf`). The bundled GGUF entries (Wan 2.1 14B, Wan 2.2 5B and A14B, Flux Schnell)
use the same node. Installing it is a download, so OpenAuteur only links to it.

## macOS

Every entry has a `mac` note. None are tested on a Mac: ComfyUI runs on MPS (fp8 weights are upcast, so they need
more memory), faster-whisper has no MPS and runs on the CPU, AudioCraft on MPS is unreliable, Ollama uses Metal.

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
| `preset_licenses` | licence of a part a preset adds, judged on its own: `{fast: {part, name, commercial, note, url}}` (Wan 2.1 1.3B: the CausVid LoRA, `no`). `POST /api/plan/licence-check` uses it. |
| `files` | ComfyUI files: `folder` under `models/`, `file`, `size_gb`, `url`; `preset: "fast"` = only the fast graph needs it; `check_folder` = the listing ComfyUI shows it in (GGUF files: `unet_gguf`) |
| `files[].sha256`, `files[].license` | optional: a hash that the download verifies (a mismatch deletes the file), and a licence that overrides the model's for that one file (the CausVid LoRA is CC BY-NC-SA) |
| `workflows` | bundled graph per preset (`fast` / `quality`, images: `default`; upscale models: `video` / `image`) in `backend/workers/comfy_workflows/` |
| `sampler` | default `steps` / `cfg` per preset (the `video_steps` / `video_cfg` settings override) |
| `fps`, `frame_step`, `size_multiple`, `native_resolution` | video geometry (Wan: 16 fps, 4k+1 frames, ×16; LTX: 24 fps, 8k+1, ×32; Wan 2.2 5B: 24 fps, ×32) |
| `image_sizes` | native image sizes per aspect ratio |
| `requires_nodes` | custom ComfyUI nodes (GGUF models need ComfyUI-GGUF) |
| `mac` | macOS note (all "untested on Mac") |
| `download` | non-ComfyUI models: `ollama` (pull), `on_first_use` (Hugging Face cache), `none` |

## Licences to watch

- **CausVid LoRA** (Wan 2.1 1.3B fast preset): CC BY-NC-SA 4.0, non-commercial. Use the quality preset, or a
  commercially licensed model, for monetised videos: LTX-Video 2B distilled is fast and free below US$10M annual
  revenue, Wan 2.2 5B is Apache-2.0 but slower. The plan approval card warns about this (`/api/plan/licence-check`)
  and offers the switch; the defaults are never changed silently.
- **MusicGen / AudioGen** weights: CC BY-NC 4.0, non-commercial.
- **Flux.1 Dev**: non-commercial weights (outputs may be used commercially under its licence).
- **F5-TTS** weights: CC BY-NC 4.0.
- **LTX-Video 0.9.6+**: free under US$10M annual revenue. **SDXL-Turbo / Stable Audio Open**: free under US$1M.

## Settings

`model_choices` (task → model id, catalog or `custom:`; missing or unsupported = recommended default),
`custom_models` (the Hugging Face entries above: `id, task, base, repo, file, name, size_gb`),
`comfyui_dir` (ComfyUI folder for downloads; null = `OPENAUTEUR_COMFYUI_DIR`, which the launcher sets). An explicit
`comfy_video_workflow` / `comfy_image_workflow`, `musicgen_model` / `audiogen_model` or `video_resolution` still
wins over the catalog choice.

## API

`GET /api/models` (catalog + install status from the running ComfyUI/Ollama + profile + downloads),
`POST /api/models/download {model_id}` (ComfyUI files only, started by the user's click, written as `.part` then
renamed, disk space checked first), `GET /api/models/downloads`, `POST /api/models/downloads/{id}/cancel`,
`POST /api/models/custom {task, base, repo, file, name}` (reads the size only) and
`DELETE /api/models/custom/{model_id}` (also clears any choice pointing at it).
The first-run check (`GET /api/status?setup=true`) lists the files of the *chosen* video/image models, with the
`model_id`, `url` and `size_gb` from this catalog.

## Starter pack (Prompt B13)

Setup check → "Starter pack for <VRAM group>" offers one confirmed click for a minimal commercial-safe set: the tier's
chat model when it is Apache-2.0 and under 10 GB (else the largest such model that fits; 6 GB's Llama 3.2 is only
"limited" so Qwen 2.5 is used), Wan 2.1 1.3B + umt5 text encoder + VAE, Kokoro and Whisper small. The CausVid LoRA
(CC BY-NC-SA) is an unticked opt-in with its licence shown; without it the pack offers to switch the video preset to
Quality. ComfyUI downloads resume from `<file>.part` with an HTTP Range request (a server that ignores Range restarts the
file) and keep the `.part` after a failure or cancel; Kokoro and Whisper download from Hugging Face on first use.
