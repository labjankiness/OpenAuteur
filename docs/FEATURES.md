# OpenAuteur features

The short version is in the [README](../README.md).

* **AI Showrunner with a human-in-the-loop gate:** Plans come first. Generation starts only after `POST /api/plan/approve`. Each scene can be edited, or "polished" by the LLM, before approval.
* **Showrunner modes:** **Chat** to brainstorm hooks and scripts (nothing renders), **Plan** to review every plan (default), **Auto** to start after a 10-second countdown you can stop, and **Bypass** to start rendering as soon as the plan is drafted. Bypass resets to Plan on restart, and MCP clients always need approval.
* **Voice input:** Click the mic in the chat and speak; your local Whisper transcribes it into the concept box. Needs `localhost` or https.
* **Beginner and Pro modes:** Beginner shows one simple path: describe, pick a platform, make the video. Pro exposes every plan field, per-clip model/seed/steps/CFG, captions and encoder settings.
* **Platform presets:** YouTube 16:9 (1080p/4K), YouTube Shorts, TikTok and Instagram Reels (9:16). Each sets the frame, the target length, bold safe-zone captions, H.264 settings, −14 LUFS loudness and the thumbnail size.
* **Professional NLE:** Six tracks (`Overlay/Captions`, `B-Roll`, `Video`, `Voiceover`, `SFX`, `Music`), plus:
  * editing: snapping, razor, ripple/insert edits, marquee and group moves, markers, keyframe transforms
  * transitions: fade, crossfade, wipe, with adjustable length
  * playback: waveforms, safe zones, undo/redo
* **Any model, grouped by GPU memory:** Every model picker (chat, video, image, voice, captions, music, SFX, upscale) lists all models under VRAM headings (≤ 6 GB, 8–12, 16, 24, 48 GB+). Your detected GPU only marks the recommended ones, and nothing is locked. Models can be added from Hugging Face. Licences are listed in `shared/MODEL_CATALOG.md`; some weights are non-commercial.
* **Chat models, local or cloud:**
  * Local: Ollama, any OpenAI-compatible server (LM Studio, llama-server, vLLM), and GGUF files from Hugging Face run with llama.cpp `llama-server`.
  * Cloud, by API key: Anthropic Claude, OpenAI, Google Gemini, OpenRouter. Keys are stored only in the OS keychain.
  * Through the OpenAI Codex CLI, using your own ChatGPT plan.
* **Drive OpenAuteur from LM Studio (MCP):** `backend/mcp_server.py` is an MCP server, so LM Studio, Claude Desktop or any MCP client can draft plans and start approved renders.
* **Local-first pipeline:**
  * Visuals: ComfyUI (Wan 2.1 1.3B + optional CausVid fast preset by default; larger models for 16–48 GB cards).
  * Narration and captions: Kokoro TTS and faster-whisper word timings.
  * Music and SFX: AudioCraft (MusicGen / AudioGen).
  * 3D: headless Blender `bpy`.
  * Export: FFmpeg with automatic hardware encoders (`h264_nvenc`, `h264_amf`, `h264_vaapi`, `h264_videotoolbox`, falling back to `libx264`).
* **Hardware-aware scheduler:**
  * Single GPU / Apple Silicon: stages run one at a time with memory cleared between them. By default the visuals go first, then the thumbnail, audio and captions; `single_lane_audio` in the settings switches audio to first.
  * Multi-GPU: audio, captions and the LLM run on a second device while the main GPU renders.
  * A developer-only mock mode (`OPENAUTEUR_MOCK=1`) renders placeholders for tests and demos. It is off for users and has no setting.
