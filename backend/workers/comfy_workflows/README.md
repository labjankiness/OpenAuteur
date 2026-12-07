# Bundled ComfyUI workflows (API format)

| File | Model files ComfyUI must have | Used for |
|---|---|---|
| `wan21_t2v_api.json` | `diffusion_models/wan2.1_t2v_1.3B_fp16.safetensors`, `text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors`, `vae/wan_2.1_vae.safetensors` | AI video clips (needs a ComfyUI recent enough to have core `CreateVideo` / `SaveVideo` nodes) |
| `flux_schnell_t2i_api.json` | `checkpoints/flux1-schnell-fp8.safetensors` | Thumbnails and `ai_image` clips |

Placeholders filled by `visual_worker.py`: `{{PROMPT}} {{NEGATIVE}} {{SEED}} {{WIDTH}} {{HEIGHT}} {{LENGTH}} {{FPS}} {{FILENAME_PREFIX}} {{CONDITION_IMAGE}}`.

To use LTX-Video, a larger Wan model, or depth-conditioned generation from the Blender passes, build the
graph in ComfyUI and export it with **Save (API Format)**, then put the placeholders into the matching
inputs and set `comfy_video_workflow` / `comfy_image_workflow` in Settings. When a clip has
`requires_3d`/`requires_sim`, the middle depth frame from Blender is uploaded and substituted for
`{{CONDITION_IMAGE}}` (for example in a `LoadImage` node feeding a depth ControlNet or an image-to-video node).
