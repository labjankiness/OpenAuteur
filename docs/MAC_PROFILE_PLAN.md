# Plan: a Mac profile inside OpenAuteur (draft, 2026-12-25)

**Decision:** one repository. The Mac gets its own *profile* (which models, settings and engines are used), chosen automatically on Apple Silicon. Planning, timeline, editing, captions and export stay shared.

## What the code does on a Mac today (from the owner's M1 Max 32 GB test)

| Area | Today | Problem |
|---|---|---|
| Hardware detection (`core/gpu_scheduler.detect_compute_backend`) | Finds `mps`, but `memory_gb` is `None` | Unified memory is never measured |
| Model tier (`core/model_catalog.build_profile`) | No memory figure → `FALLBACK_TIER = "6gb"` | A 32 GB Mac is treated like a 6 GB laptop GPU |
| Video (ComfyUI, Wan 2.1 1.3B) | Runs on MPS, GPU at 99 % | Very slow; the fp8 weights are upcast on MPS (MPS has no fp8), costing memory and time |
| Progress | Moves only when a whole task ends | Looks stuck at 0 % for 15+ minutes |
| Clip time limit | 1 h (fixed to 6 h in PR #28) | Slow clips failed |
| Captions (faster-whisper) | CPU (CTranslate2 has no MPS) | Fine, a bit slow |
| Voice (Kokoro) | MPS, warm-up 9 s | Fine |
| Music/SFX (AudioCraft) | Not installed; unreliable on MPS | Replace with ACE-Step via ComfyUI + CC0 SFX (on the to-do list) |
| Chat (Ollama, GGUF on Metal) | Works | Fine |

## The plan, in three layers

### 1. Know the Mac (detection)
- Measure unified memory (`sysctl hw.memsize`, no shell) and the chip (`machdep.cpu.brand_string`: M1/M2/M3/M4, Pro/Max/Ultra).
- Report a usable "GPU budget" of about 65-70 % of RAM (macOS keeps the rest), e.g. 32 GB → ~21 GB.
- Show it in the Setup check: "Apple M1 Max, 32 GB unified memory (≈21 GB for AI)".

### 2. A Mac tier in the model catalog (`shared/model_catalog.json`)
New tiers `mac_16`, `mac_32`, `mac_64` (picked by memory) with Mac-tested defaults:
- **Video:** the fastest models first, not the biggest: Wan 2.1 1.3B at 480p with *fp16* (not fp8) weights; LTX-Video 2B distilled as the "fast" choice (few steps; licence: free under US$10M revenue); Wan 2.2 5B GGUF as the "quality" choice on 32 GB+. Shorter default clips (fewer frames), lower default resolution, with an honest time estimate.
- **Chat:** Ollama as today; later an MLX option (Apple's own framework, usually fastest on Apple Silicon).
- **Voice/captions:** as today (Kokoro on MPS, Whisper on CPU).
- **Music/SFX:** ACE-Step 1.5 (MIT) in ComfyUI + the CC0 sound library, no AudioCraft.
- Every model still selectable (CLAUDE.md: never locked); the tier only picks defaults.

### 3. Mac-aware running (scheduler, workers)
- Single lane, unload between stages with `torch.mps.empty_cache()` (already in place).
- ComfyUI started with Mac-suited flags (e.g. `--force-fp16`; never `--lowvram`, which only shuffles memory on unified RAM).
- Real progress from ComfyUI's websocket (step 12/30, clip 1/3, ETA from this Mac's own past renders, which the app already records in `render_timings.json`).
- A "Draft preview" button: one very short low-resolution clip first, so the user sees results in minutes and approves the full render.

## Order of work
1. ✅ Detection + Mac tiers (done 2026-12-25: `gpu_detect.apple_silicon_info`, per-tier `mac` overrides in the catalog, `model_catalog.mac_tier`).
2. ✅ Real progress display (done 2026-12-25: ComfyUI websocket steps, measured ETA, "clip 1/3 · step 12/30 · about 8 min left").
3. fp16 Wan files + ComfyUI flags for Mac, measured on the M1 Max (owner runs a timing test).
4. Draft preview.
5. ACE-Step music + CC0 SFX (shared with Windows).
6. MLX chat option (optional).

## Needs the owner
Each step ends with a timing test on the M1 Max (Claude cannot run a Mac). Numbers go into the catalog notes, replacing "untested on Mac".
