# Plan — OpenAuteur stock video LoRA (Wan 2.2 TI2V 5B)

Status: **draft, updated 2026-12-13.** Phase 1 (baseline render) is running on the user's RTX 5060 Ti. Phases 2–7 below are designed but not built. Lane B owns it; the catalog entry touches Lane A (`shared/`).

## Decision
No from-scratch base model (hundreds of GPU-days, millions of licensed clips, worse than Wan/LTX already in the catalog). Ship a **style/domain LoRA** on an Apache-2.0 base as a normal catalog entry plus a ComfyUI graph. **Local GPU only, no paid rental** (user decision). Prompts to paste into the local CLI are `docs/PROMPTS.md` B15–B21, one per phase.

- **Base:** Wan 2.2 TI2V 5B (Apache-2.0, `commercial: yes`, catalog `wan22_5b` / `wan22_5b_gguf`). Facts that shape everything: **24 fps**, 720p native, `frame_step` 4 (frame counts 4n+1), `size_multiple` 32, own VAE (`wan2.2_vae`). Do not reuse Wan 2.1's 16 fps assumptions.
- **Not** LTX-Video (licence "limited"), **not** anything derived from CausVid (CC BY-NC-SA).
- **Goal (measurable):** on the eval set, fewer garbled-text shots (especially the `trap_*` group), no more flicker, same speed/VRAM as the base, at the same or better look.
- **Honest caveat:** a LoRA trained on text-free footage only *biases* the model away from drawn text. The prompt-side fixes (`strip_drawn_text`, negative prompt) already do much of it, which is why the eval has a `trap_*` group that reproduces the failure. If the LoRA does not beat the baseline there, stop and say so.

## Kill / ship criteria (decided up front)
Ship v1 only if, on the same prompts and seeds, versus baseline: (1) `trap_*` shots judged to have garbled text drop by ≥ 30% (blind, by the user); (2) mean flicker not higher by more than 10%; (3) render time within +10% and peak VRAM not higher; (4) the user prefers it on ≥ 60% of blind pairs. Otherwise keep the base model and record why.

## Phase 1 — Baseline (running; see Prompt B14, B15)
`eval/video_prompts.json` v2: 36 prompts (30 general + 6 `trap_*` that centre on documents/headings) × 2 seeds, 4 s, 480p, quality preset → `output/eval/baseline/`. `trap_01` paraphrases the real failing shot from the 2026-12-09 log; `trap_02–06` are constructed — replace them with the real failing `visual_prompt`s from the StudyTok project when available. The runner skips finished clips, so rerunning `--label baseline` renders only new ids. Score with `eval/analyze_video_eval.py baseline`.
**Done when:** 72 clips + `report.csv` + `contact_baseline.png` exist and the user has listed which clips show garbled text, bad hands/faces or flicker.

## Phase 2 — Dataset (Prompt B16)
**Inputs:** the user's target look (default: explainer/StudyTok-style shots), free disk, the licences below. **Format for every clip:** 24 fps, 49 frames (4n+1, ≈2 s), H.264, buckets 832×480 and 480×832 (both multiples of 32). Sources, in this order:
- **A. Filtered self-generated clips (main source, licence-clean).** Generate best-of-N with the installed Wan 2.2 5B (and a smaller set with the 14B GGUF from the catalog, slow) from ~300 varied people/object/environment/explainer prompts; keep only clips that pass OCR (no words), low flicker and a manual look. This is rejection-sampling fine-tuning: it moves the model toward its own best, text-free, steady outputs. Outputs of Apache-2.0 models are fine; never include anything made with a non-commercial model.
- **B. Blender beauty renders** (new `backend/workers/blender_scripts/render_beauty.py`; the existing `render_passes.py` only writes depth/normal). Scenes from CC0 assets only, source and licence per asset in the manifest. Gives clean camera moves and lighting; risk: a CG look, so keep ≤ 30% of the set.
- **C. Real footage with a verified licence** (CC0/public-domain: e.g. Wikimedia Commons, NASA, Internet Archive public-domain; Blender open movies are CC-BY and need attribution). **Check each site's terms for ML-training use before taking anything**; stock sites with their own licences are excluded unless the terms clearly allow training. The user's own footage is welcome.
- **Files:** `dataset/manifest.csv` (clip, source, licence, author, url, prompt id), `dataset/README.md`, `eval/make_dataset.py`. `dataset/` and clips are git-ignored; only the manifest is committed.
**Done when:** ≥ 300 clips (A ≥ 60%, B ≤ 30%), every row has a licence, ffprobe confirms fps/frames/size, and none of the eval prompts or their near-duplicates are in the set (no leakage).
**User gates:** each download of footage or models; disk use; any Blender asset pack.

## Phase 3 — Captions (Prompt B17)
Local-first: a vision model through the already-installed Ollama. **Check the chosen model's licence and `commercial` field first and ask the user which model before pulling it.** The caption pass imports `strip_drawn_text` from `backend/api/showrunner.py` (no copy), then adds the no-readable-writing hint where the caption mentions pages, screens or boards. Style: one sentence, subject + action + camera + light; no quoted text. Files: `eval/caption_dataset.py`, `dataset/captions/<clip>.txt`. **Done when:** every clip has a caption, no caption has quoted text or the words heading/title/label, and 20 random captions were checked by the user.

## Phase 4 — Training (Prompt B18)
**Step 0 (gating unknown):** read each candidate trainer's *current* README and open issues for **Wan 2.2 TI2V-5B support, including the 48-channel `wan2.2_vae`**; Wan 2.1 support does not imply it. Candidates: musubi-tuner, DiffSynth-Studio, diffusion-pipe. Pick one, tell the user the repo, licence and size, and ask before cloning/installing. Also check system RAM (block swap and caches use it) and free disk; report both.
**Memory:** idle ComfyUI holds ~8 GB of the 16 GB. **Ask the user to close ComfyUI and the OpenAuteur app before training** (the CLI must not stop them). Then: fp8 base weights, block swap, gradient checkpointing, cached latents and text embeddings, batch 1, rank 16–32, 49 frames, 480p-class buckets, ~2k steps, checkpoint every 250 steps. Run in its own venv outside `backend/.venv`. If nothing fits, shrink (rank, frames, buckets) or train longer; never rent.
**Files:** `training/` (git-ignored except `training/README.md` and the config), `training/config_v1.toml`. **Done when:** a v1 `.safetensors` LoRA exists, a loss curve was saved, and a 5-prompt smoke render with it works in ComfyUI.

## Phase 5 — Evaluation (Prompt B19)
Draft graph (ComfyUI API format; a **new** file, the base graph stays unchanged). Insert a loader between `UNETLoader` (37) and `ModelSamplingSD3` (48):
```json
"61": {"class_type": "LoraLoaderModelOnly",
       "inputs": {"model": ["37", 0], "lora_name": "openauteur-wan22-5b-style-v1.safetensors", "strength_model": 0.8}}
```
…and point node 48's `model` input at `["61", 0]`. `lora_name` is not in `MODEL_LOADER_FOLDERS` (`unet_name`, `ckpt_name`), so `apply_model_override` still sees one model loader. Render all 36 × 2 at strengths 0.6 / 0.8 / 1.0 as labels `lora_v1_s06` etc. (add `--workflow` / `--lora-strength` to `run_video_eval.py`), run `analyze_video_eval.py baseline lora_v1_s08`, then a blind A/B by the user. Apply the **kill / ship criteria** above. **Done when:** a written verdict with numbers and the user's pick of strength, or "do not ship".

## Phase 6 — Packaging (Prompt B20), only if phase 5 says ship
Do not add to the live catalog before the weights exist (the UI would offer a missing file). Draft entry, as a **separate model** (so a missing LoRA cannot break the base graph; the Models UI already checks `files[]`):
```json
{"id": "openauteur_wan22_5b_style_v1", "task": "video", "name": "OpenAuteur Style v1 (Wan 2.2 5B + LoRA)",
 "engine": "comfyui", "supported": true, "verified": false, "min_vram_gb": 8,
 "workflows": {"quality": "openauteur_wan22_ti2v_5b_style_api.json"},
 "sampler": {"quality": {"steps": 20, "cfg": 5.0}}, "fps": 24, "frame_step": 4, "size_multiple": 32, "native_resolution": "720p",
 "files": [ <the three wan22_5b files>, {"folder": "loras", "file": "openauteur-wan22-5b-style-v1.safetensors", "size_gb": "<measured>", "url": "<HF url after the user publishes>", "sha256": "<hash>"} ],
 "license": {"name": "Apache-2.0", "commercial": "yes", "url": "<model card>"}, "mac": "Untested on Mac."}
```
Also: a GGUF variant graph, `shared/MODEL_CATALOG.md` row, a test that the graph loads and the file list matches, a model card (base, data sources from the manifest, licence, limits). CLAUDE.md contract rule: entries use existing fields, but update the doc and check the TS types. **Gates:** publishing to Hugging Face and the final licence statement are the owner's call.

## Phase 7 — Step distillation (research, after v1; Prompt B21)
The catalog notes the 5B model has no step-distillation LoRA (so 20 steps; ≈159 s/clip at 480p measured). A faster permissively licensed variant would help the 6–16 GB tiers. Task is to **research** which distillation methods have a permissive licence and a Wan 2.2 5B recipe, report options with licence and effort, and stop for the user's choice. No method is named here on purpose.

## Risks
- Style lock/overfit: strength stays adjustable; the base model remains selectable.
- Data licence mistakes: the manifest is the guard; no clip without a recorded licence.
- 16 GB training may not fit: shrink or run longer; no paid GPU.
- Metrics mislead: they are a screen; the blind A/B decides.
- Windows trainer quirks: WSL/Linux is fine for training; inference stays cross-platform.

## Open decisions (ask the user)
1. Target look for v1 (default: explainer/StudyTok shots).
2. System RAM and free disk on the training machine.
3. OK to install `tesseract` (optional, for the OCR text count; also used to filter dataset clips).
4. Which captioner model (after its licence is shown).
