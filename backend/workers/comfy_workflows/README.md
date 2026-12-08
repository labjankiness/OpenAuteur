# Bundled ComfyUI workflows (API format)

| File | Model files ComfyUI must have | Used for |
|---|---|---|
| `wan21_t2v_fast_api.json` | same as below + `loras/Wan21_CausVid_bidirect2_T2V_1_3B_lora_rank32.safetensors` (Hugging Face `Kijai/WanVideo_comfy`) | AI video, **fast** preset (default): step-distillation LoRA, ~8 steps at cfg 1. Falls back to the quality graph when the LoRA isn't in ComfyUI. |
| `wan21_t2v_api.json` | `diffusion_models/wan2.1_t2v_1.3B_fp16.safetensors`, `text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors`, `vae/wan_2.1_vae.safetensors` | AI video clips (needs a ComfyUI recent enough to have core `CreateVideo` / `SaveVideo` nodes) |
| `flux_schnell_t2i_api.json` | `checkpoints/flux1-schnell-fp8.safetensors` | Thumbnails and `ai_image` clips |

Placeholders filled by `visual_worker.py`: `{{PROMPT}} {{NEGATIVE}} {{SEED}} {{WIDTH}} {{HEIGHT}} {{LENGTH}} {{FPS}} {{FILENAME_PREFIX}} {{CONDITION_IMAGE}}`,
plus the sampler values `{{STEPS}} {{CFG}} {{LORA}} {{LORA_STRENGTH}}`. `wan21_t2v_api.json` is the **quality** preset (30 steps, cfg 6).
The `video_steps` / `video_cfg` / `video_resolution` settings override the preset; custom workflows can use the same placeholders.
Thumbnails come from the rendered video by default (`thumbnail_source: "frame"`). Flux runs only with `"flux"`, or when nothing has been rendered yet.
ComfyUI speed-ups (PyTorch cu130, SageAttention) are described in `SETUP_CHECKLIST.md` § 5.

To use LTX-Video, a larger Wan model, or depth-conditioned generation from the Blender passes, build the
graph in ComfyUI and export it with **Save (API Format)**, then put the placeholders into the matching
inputs and set `comfy_video_workflow` / `comfy_image_workflow` in Settings. When a clip has
`requires_3d`/`requires_sim`, the middle depth frame from Blender is uploaded and substituted for
`{{CONDITION_IMAGE}}` (for example in a `LoadImage` node feeding a depth ControlNet or an image-to-video node).
