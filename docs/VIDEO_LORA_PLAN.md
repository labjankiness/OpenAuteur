# Plan — OpenAuteur stock video LoRA (Wan 2.2 TI2V 5B)

Status: **draft, 2026-12-13.** Nothing here is built or downloaded yet. Lane B owns the work; the catalog entry touches Lane A (`shared/model_catalog.json`).

## Decision
Do **not** train a base video model from scratch (hundreds of GPU-days, millions of licensed clips; it would be worse than the Wan/LTX models already in the catalog). Instead ship a **style/domain LoRA** (later a step-distilled variant) on top of an Apache-2.0 base, delivered as a normal catalog entry plus a ComfyUI graph.

- **Base:** Wan 2.2 TI2V 5B (Apache-2.0, `commercial: yes`, already in the catalog as `wan22_5b` / `wan22_5b_gguf`, runs on ≤ 16 GB with the existing GGUF/tiled-VAE work from B12).
- **Not** LTX-Video (licence is "limited" above US$10M revenue) and **not** CausVid-derived anything (CC BY-NC-SA).
- **Goal (measurable):** fewer garbled-text shots, fewer document-centred shots, steadier faces/hands, and a consistent look for explainer content (the StudyTok-style cases logged 2026-12-09), at the same speed and VRAM as the base.

## Phases
1. **Baseline (no training, no downloads beyond what is installed).** Fix ~30 evaluation prompts (the failing StudyTok shots plus generic people/action/product shots). Render each with `wan22_5b` at seed 0 and 1. Save under `output/eval/baseline/`. This is the bar the LoRA must beat.
2. **Dataset (≈ 300–1,000 clips, 3–5 s, 480p–720p).** Only sources we may redistribute or train on: (a) Blender `bpy` renders from our own pipeline (camera moves, lit scenes, people-free product/abstract shots; depth/normal passes give free structure), (b) clips the user shot or owns, (c) public-domain / CC0 footage with the licence recorded per clip. Keep `dataset/manifest.csv` (path, source, licence, author) and ship it with the LoRA. No scraped or unlicensed footage; no outputs of non-commercial models.
3. **Captions.** Caption with a local VLM (check its licence first), then a rule pass that strips quoted text and "heading/section/label" words so the LoRA learns "no readable writing" instead of memorising captions. Reuse `strip_drawn_text()` logic from `backend/api/showrunner.py`.
4. **Training.** Rank 32–64 LoRA, bf16 with fp8 base weights and block swap, 480p buckets, 49–81 frames, ~2–5k steps. Candidate trainers (pick one in the first session after reading its current README; versions move fast): musubi-tuner, DiffSynth-Studio, diffusion-pipe. Test box is the RTX 5060 Ti 16 GB (Blackwell: needs the cu128 torch already in `backend/.venv`). **No paid GPU (user decision, 2026-12-13): everything must fit the local card.** To fit 16 GB: fp8 base weights, block swap to system RAM, gradient checkpointing, cached latents and text embeddings, batch 1, rank 16–32, 49 frames at 480p-class buckets, image + short-clip mix. If it still does not fit, shrink the job (fewer frames, lower rank, smaller buckets) or go slower, never to a rental. Expect hours per run, so keep v1 small (≈ 300 clips, ~2k steps) and checkpoint often. The 24 GB card of another user could be an option only if the user offers it. Training runs in its own venv outside the app, never inside the backend process.
5. **Evaluation.** Re-render the 30 prompts with the LoRA at strengths 0.6/0.8/1.0. Score with a blind side-by-side (user) plus automatic checks: OCR text found in frames (lower is better), frame-to-frame flicker, render time and peak VRAM vs baseline. Ship only if it wins on text rate and is not worse on the rest.
6. **Packaging.** Publish `openauteur-wan22-5b-style-v1.safetensors` + model card (base, data sources, licence = Apache-2.0, intended use, limits) to Hugging Face under the owner's account. Add to `shared/model_catalog.json` (+ `shared/MODEL_CATALOG.md`) with `commercial: yes`, per-tier VRAM notes and an "untested on Mac" note. Add a LoRA-loading variant of `wan22_ti2v_5b_api.json` (and the GGUF one) in `backend/workers/comfy_workflows/`, with strength in the model's defaults. Starter pack (B13) includes it only after the download-size/consent flow lists it.
7. **Later (v2).** Step-distil the LoRA'd model to 4–8 steps with a permissively licensed method, to replace the non-commercial CausVid fast preset. Then consider a temporal upscaler trained on the same clips.

## Risks
- Overfitting/style lock: keep strength adjustable and the base model always selectable (model choice is never locked).
- Data licence mistakes: the manifest is the guard; no clip without a recorded licence.
- 16 GB training may fail or be slow: shrink rank/frames/resolution or run longer; no paid GPU. If no setting fits, stop and report rather than rent.
- Windows-only trainer quirks: train on Linux/WSL if needed; inference stays cross-platform.

## Needs the user's OK before starting
Downloads (trainer repo, base weights for training, VLM captioner), and publishing the weights. No paid GPU will be used.
