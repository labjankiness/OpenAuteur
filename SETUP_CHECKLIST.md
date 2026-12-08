# OpenAuteur — Pre-Kickoff Setup Checklist (Target: Dec 7/8, 2026)

## 1. Core Developer Tools
- [ ] **Git:** Installed and initialized in `OpenAuteur/` (`git init`, first commit made)
- [ ] **Python 3.11 or 3.12:** Installed (`python --version`) — recommended over 3.13+ for AI/audio package compatibility
- [ ] **Node.js (v20+ LTS):** Installed (`node -v`) for React + TypeScript + Vite frontend
- [ ] **FFmpeg:** Installed and added to system PATH (`ffmpeg -version`) for video rendering/export

## 2. Local AI & 3D Engines (Local-First Default)
- [ ] **Ollama:** Installed (`ollama --version`) and a fast JSON-capable LLM pulled (e.g., `ollama pull qwen2.5:7b` or `llama3.1:8b`)
- [ ] **ComfyUI:** Installed and tested locally (`http://127.0.0.1:8188`)
  - [ ] Image/keyframe model downloaded (e.g., Flux.1 Schnell / Dev)
  - [ ] Video model downloaded (e.g., Wan 2.1 or LTX-Video quantized to fit GPU VRAM)
- [ ] **Audio / Caption Packages (for backend venv):**
  - [ ] Kokoro TTS / F5-TTS (voiceover generation)
  - [ ] Faster-Whisper (word-level captions/subtitles)
  - [ ] Optional music/SFX model (e.g., AudioCraft / MusicGen)
- [ ] **Blender (Optional / Phase 3):** Blender **3.2 or newer** installed (`blender --version`; verified on 5.3) and executable path noted for headless `bpy` 3D/simulation passes

## 3. Optional Cloud API Keys (Fallback Only)
- [ ] Add optional API keys only if/when you want cloud fallback alongside local GPU execution

## 4. Kickoff Sequence (Dec 7/8)
1. Run `git init && git add . && git commit -m "chore: initial OpenAuteur contract and docs"`
2. Run **Claude** first with Prompt A to scaffold `frontend/` and `backend/models/timeline.py`, then commit
3. Run **Claude** with Prompt B (and continue frontend polish with Claude in parallel)
4. Verify `PROGRESS.md` is updated after tasks