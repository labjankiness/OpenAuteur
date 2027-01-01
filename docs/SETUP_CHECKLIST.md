# OpenAuteur — Pre-Kickoff Setup Checklist (Target: Dec 7/8, 2026)

## 1. Core Developer Tools
- [ ] **Git:** Installed and initialized in `OpenAuteur/` (`git init`, first commit made)
- [ ] **Python 3.11 or 3.12:** Installed (`python --version`) — recommended over 3.13+ for AI/audio package compatibility
- [ ] **Node.js (v20+ LTS):** Installed (`node -v`) for React + TypeScript + Vite frontend
- [ ] **FFmpeg:** Installed and added to system PATH (`ffmpeg -version`) for video rendering/export

## 2. Local AI & 3D Engines (Local-First Default)
- [ ] **Ollama:** Installed (`ollama --version`) and a fast JSON-capable LLM pulled (e.g., `ollama pull qwen2.5:7b` or `llama3.1:8b`)
- [ ] **ComfyUI:** Installed and tested locally (`http://127.0.0.1:8188`). The Setup check can install it for you (`docs/COMFYUI.md`)
  - [ ] Image/keyframe model downloaded (e.g., Flux.1 Schnell / Dev)
  - [ ] Video model downloaded (e.g., Wan 2.1 or LTX-Video quantized to fit GPU VRAM)
- [ ] **Audio / Caption Packages (for backend venv):**
  - [ ] Kokoro TTS / F5-TTS (voiceover generation)
  - [ ] Faster-Whisper (word-level captions/subtitles)
  - [ ] Optional music/SFX model (e.g., AudioCraft / MusicGen)
- [ ] **Blender (Optional / Phase 3):** Blender **3.2 or newer** installed (`blender --version`; verified on 5.3) and executable path noted for headless `bpy` 3D/simulation passes

## 3. No Cloud API Keys
- [x] Plans are drafted by a local model (Ollama, LM Studio, GGUF) or your own Codex CLI; the cloud API-key providers were removed

## 4. Kickoff Sequence (Dec 7/8)
1. Run `git init && git add . && git commit -m "chore: initial OpenAuteur contract and docs"`
2. Run **Claude** first with Prompt A to scaffold `frontend/` and `backend/models/timeline.py`, then commit
3. Run **Claude** with Prompt B (and continue frontend polish with Claude in parallel)
4. Verify `docs/PROGRESS.md` is updated after tasks
## 5. Faster Renders (Prompt B7)
OpenAuteur's defaults already avoid the slowest steps: video uses the **fast** preset, the thumbnail is a frame of the rendered video, and audio shares the CUDA GPU after the video when the second GPU can't run models. The steps below need downloads, installs or a ComfyUI restart, so they are **manual and opt-in**. Stop ComfyUI before changing its venv.

- [ ] **Step-distillation LoRA (fast preset, the biggest win):** put `Wan21_CausVid_bidirect2_T2V_1_3B_lora_rank32.safetensors` from the Hugging Face repo `Kijai/WanVideo_comfy` into `ComfyUI/models/loras/`. Without it, the fast preset falls back to the 30-step quality workflow and logs a warning. For a different LoRA, set its file name in `video_fast_lora`.
- [ ] **PyTorch cu130 in ComfyUI's venv:** ComfyUI 0.47 logs *"You need pytorch with cu130 or higher to use optimized CUDA operations"* on Blackwell (RTX 50xx, sm_120) and disables its `comfy_kitchen` CUDA kernels. The driver must support CUDA 13 (`nvidia-smi` shows `CUDA ... Version: 13.x`). Then run:
  ```powershell
  R:\AI\ComfyUI\venv\Scripts\python.exe -m pip install --upgrade torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu130
  ```
  Check: after a restart, `comfyui.log` shows `pytorch version: 2.x+cu130` and no cu130 warning.
- [ ] **SageAttention + triton-windows:** faster attention kernels, used by ComfyUI with `--use-sage-attention`. Install the `triton-windows` release that matches the installed torch (its README has a torch → triton table). Then install SageAttention: `sageattention` 1.x from PyPI (pure Triton), or a prebuilt SageAttention 2 wheel matching torch, CUDA and Python 3.12 (Windows wheels: the `woct0rdho/SageAttention` releases). Commands:
  ```powershell
  R:\AI\ComfyUI\venv\Scripts\python.exe -m pip install -U "triton-windows"
  ```
  ```powershell
  R:\AI\ComfyUI\venv\Scripts\python.exe -m pip install -U sageattention
  ```
  Start ComfyUI with `--use-sage-attention`. The log should say `Using sage attention`. If it fails to start, remove the flag: nothing else changes.
- [ ] **Optional:** `--fast` (fp16 accumulation and other experimental speed-ups) is also worth trying on RTX 40/50 cards.
- [ ] **Keep the GPU free while rendering:** Blender, games and other CUDA apps share the card, and every Wan step slows down while they run.
