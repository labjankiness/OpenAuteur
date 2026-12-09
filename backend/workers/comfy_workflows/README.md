# Bundled ComfyUI workflows (API format)

| File | Model files ComfyUI must have | Used for |
|---|---|---|
| `wan21_t2v_fast_api.json` | same as below + `loras/Wan21_CausVid_bidirect2_T2V_1_3B_lora_rank32.safetensors` (Hugging Face `Kijai/WanVideo_comfy`) | AI video, **fast** preset (default): step-distillation LoRA, ~8 steps at cfg 1. Falls back to the quality graph when the LoRA isn't in ComfyUI. |
| `wan21_t2v_api.json` | `diffusion_models/wan2.1_t2v_1.3B_fp16.safetensors`, `text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors`, `vae/wan_2.1_vae.safetensors` | AI video clips (needs a ComfyUI recent enough to have core `CreateVideo` / `SaveVideo` nodes) |
| `flux_schnell_t2i_api.json` | `checkpoints/flux1-schnell-fp8.safetensors` | Thumbnails and `ai_image` clips |
| `ltxv_2b_t2v_api.json` | `checkpoints/ltxv-2b-0.9.8-distilled-fp8`, `text_encoders/t5xxl_fp8_e4m3fn_scaled` | LTX-Video 2B (B10), 24 fps, 8k+1 frames |
| `wan22_ti2v_5b_api.json` | `diffusion_models/wan2.2_ti2v_5B_fp16`, umt5 fp8, `vae/wan2.2_vae` | Wan 2.2 5B, 24 fps, 720p |
| `wan21_14b_t2v_fast_api.json` / `wan21_14b_t2v_api.json` | `diffusion_models/wan2.1_t2v_14B_fp8_scaled` (+ lightx2v LoRA for fast) | Wan 2.1 14B |
| `wan21_14b_t2v_gguf_fast_api.json` | `unet/wan2.1-t2v-14b-Q4_K_M.gguf` + lightx2v LoRA; needs ComfyUI-GGUF | Wan 2.1 14B on 12 GB |
| `wan22_t2v_14b_fast_api.json` / `wan22_t2v_14b_gguf_fast_api.json` | high/low-noise A14B experts + lightx2v 4-step LoRAs | Wan 2.2 A14B (`{{SPLIT_STEP}}` = half the steps) |
| `wan22_ti2v_5b_gguf_api.json` | `unet/Wan2.2-TI2V-5B-Q4_K_M.gguf` (QuantStack), umt5 fp8, `vae/wan2.2_vae`; needs ComfyUI-GGUF | Wan 2.2 5B on ≤ 6–8 GB |
| `flux_schnell_gguf_t2i_api.json` | `unet/flux1-schnell-Q4_K_S.gguf` (city96), `text_encoders/t5xxl_fp8_e4m3fn_scaled` + `clip_l`, `vae/ae.safetensors` (Comfy-Org/Lumina-Image-2, ungated); needs ComfyUI-GGUF | Flux Schnell on ≤ 8 GB |
| `sdxl_lightning_t2i_api.json`, `sdxl_turbo_t2i_api.json`, `flux_dev_t2i_api.json` | their checkpoint | image alternatives |

Which graph runs is picked from the chosen model in `shared/model_catalog.json` (see `shared/MODEL_CATALOG.md`).
The B10 graphs were checked against ComfyUI 0.47's `/object_info` (node names and inputs) but only the Wan 2.1 1.3B
and Flux Schnell graphs have rendered on real hardware so far.

Placeholders filled by `visual_worker.py`: `{{PROMPT}} {{NEGATIVE}} {{SEED}} {{WIDTH}} {{HEIGHT}} {{LENGTH}} {{FPS}} {{FILENAME_PREFIX}} {{CONDITION_IMAGE}}`,
plus the sampler values `{{STEPS}} {{CFG}} {{LORA}} {{LORA_STRENGTH}}`. `wan21_t2v_api.json` is the **quality** preset (30 steps, cfg 6).
The `video_steps` / `video_cfg` / `video_resolution` settings override the preset; custom workflows can use the same placeholders.
Thumbnails come from the rendered video by default (`thumbnail_source: "frame"`). Flux runs only with `"flux"`, or when nothing has been rendered yet.
ComfyUI speed-ups (PyTorch cu130, SageAttention) are described in `docs/SETUP_CHECKLIST.md` § 5.

To use LTX-Video, a larger Wan model, or depth-conditioned generation from the Blender passes, build the
graph in ComfyUI and export it with **Save (API Format)**, then put the placeholders into the matching
inputs and set `comfy_video_workflow` / `comfy_image_workflow` in Settings. When a clip has
`requires_3d`/`requires_sim`, the middle depth frame from Blender is uploaded and substituted for
`{{CONDITION_IMAGE}}` (for example in a `LoadImage` node feeding a depth ControlNet or an image-to-video node).

Models the user adds from Hugging Face run on their base model's graph: the main file name is swapped and a `.gguf`
switches `UNETLoader` to `UnetLoaderGGUF` (`core.model_catalog.apply_replacements`).
