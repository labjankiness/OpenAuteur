/**
 * API payloads. ProgressEvent mirrors `shared/progress_event_schema.json`;
 * AppSettings mirrors `shared/settings.example.json`.
 */
import type { AspectRatio, CaptionStyle, ExportSettings, GpuMode, PlatformPreset, Timeline } from './timeline';
import type { PlanSource, ProductionPlan } from './plan';

export type JobKind = 'render' | 'regenerate' | 'export';
export type JobStage = 'queued' | 'audio' | 'captions' | '3d' | 'sim' | 'visual' | 'thumbnail' | 'export' | 'done';
export type TaskStatus = 'pending' | 'running' | 'completed' | 'failed';

export interface ProgressEvent {
  schema_version: string;
  job_id: string;
  kind: JobKind;
  stage: JobStage;
  task_id: string | null;
  clip_id: string | null;
  status: TaskStatus;
  progress: number;
  device: string | null;
  message: string;
  result: {
    timeline?: Timeline;
    output_url?: string | null;
    output_path?: string | null;
    engine?: string;
    /** A finished clip's media, sent with its task's `completed` event. */
    clip?: { id: string; source_path: string; source_in_sec: number; duration_sec: number };
  } | null;
  /** Scheduler task events: seconds this task took (completed/failed events). */
  elapsed_sec?: number | null;
  /** Estimated seconds until the whole job is done. */
  eta_sec?: number | null;
  /** "history" = from this machine's past renders, "default" = built-in guess. */
  eta_source?: 'history' | 'default' | null;
  /** Seconds spent per stage so far in this job. */
  stage_timings?: Record<string, number> | null;
  timestamp: string;
}

export interface AppSettings {
  gpu_mode: GpuMode;
  primary_visual_device: string;
  secondary_audio_llm_device: string;
  mock_mode: boolean;
  ffmpeg_path: string | null;
  blender_path: string | null;
  ollama_url: string;
  ollama_model: string;
  comfyui_url: string;
  comfy_video_workflow: string | null;
  comfy_image_workflow: string | null;
  caption_font_path: string | null;
  cloud_provider: string | null;
  /** Python executable of a separate AudioCraft venv for music/SFX; null = backend's own Python. */
  audiocraft_python: string | null;
  /** AudioCraft checkpoints (HF id or folder); null = musicgen-small / audiogen-medium. */
  musicgen_model: string | null;
  audiogen_model: string | null;
  /** "fast" = step-distillation LoRA (~8 steps, cfg 1); "quality" = 30 steps, cfg 6. */
  video_preset?: 'fast' | 'quality';
  /** Pro overrides; null = the preset's value. */
  video_steps?: number | null;
  video_cfg?: number | null;
  video_resolution?: '360p' | '480p' | '720p' | null;
  /** LoRA file in ComfyUI models/loras for the fast preset; null = bundled CausVid 1.3B name. */
  video_fast_lora?: string | null;
  /** "frame" = best frame of the rendered video; "flux" = generate with Flux (slow). */
  thumbnail_source?: 'frame' | 'flux';
  /** Without a usable second GPU: run audio after (default) or before the video. */
  single_lane_audio?: 'after_visual' | 'before_visual';
}

export interface ComputeDevice {
  id: string;
  name: string;
  memory_gb: number | null;
  vendor?: string | null;
  /** "cuda" | "mps" | "directml" | "cpu" | "none" (GPU present, no usable PyTorch runtime) */
  runtime?: string | null;
}

export interface BinaryInfo {
  path: string | null;
  source: 'settings' | 'path' | 'standard_location' | 'not_found';
}

export interface HardwareInfo {
  platform: { system: string; release: string; machine: string; python: string };
  compute: {
    backend: 'cuda' | 'mps' | 'cpu';
    devices: ComputeDevice[];
    torch_available: boolean;
    source: 'gpu_scheduler' | 'api_fallback';
  };
  effective_gpu_config: {
    mode: 'single' | 'multi';
    primary_visual_device: string;
    secondary_audio_llm_device: string;
    warnings: string[];
  };
  binaries: { ffmpeg: BinaryInfo; blender: BinaryInfo };
  encoders: { available: string[]; preferred: string };
  settings: AppSettings;
}

/** One audio model worker process (`GET /api/status` → `audio.workers[]`). */
export interface AudioWorkerStatus {
  label: string;
  python: string;
  running: boolean;
  pid: number | null;
  /** Interpreter pid (a Windows venv python.exe is a launcher with its own pid). */
  worker_pid: number | null;
  /** Op currently running (e.g. "preload", "speech"), null when idle. */
  busy: string | null;
  loaded_models: string[];
  started_at: number | null;
  last_used_at: number | null;
  /** Seconds until the idle worker exits; null while busy or stopped. */
  idle_shutdown_in_sec: number | null;
}

export interface PrewarmStatus {
  state: 'idle' | 'running' | 'done' | 'failed' | 'cancelled';
  device?: string;
  requested?: string[];
  loaded?: string[];
  errors?: Record<string, string>;
  started_at?: number;
  finished_at?: number | null;
  seconds?: number;
}

/** `GET /api/status[?project_id=]`: engine + worker health (read-only). */
export interface EngineStatus {
  scheduler_available: boolean;
  compiler_available: boolean;
  mock_mode: boolean;
  audio: { idle_timeout_sec: number; workers: AudioWorkerStatus[]; prewarm: PrewarmStatus };
  comfyui: { url: string; reachable: boolean; version?: string | null; devices?: string[]; error?: string };
  warnings: string[];
  /** Only with `?setup=true`: what the first-run guide checks. */
  setup?: SetupCheck;
}

export interface MissingModel {
  /** "video" | "image" */
  workflow: string;
  /** ComfyUI models folder, e.g. "diffusion_models", "vae", "text_encoders", "checkpoints". */
  folder: string;
  file: string;
}

/** First-run checks (`GET /api/status?setup=true` → `setup`). */
export interface SetupCheck {
  ollama: { url: string; reachable: boolean; model: string; model_installed: boolean; models: string[]; error?: string };
  /** `checked` is false when ComfyUI is unreachable or too old to list its model folders. */
  comfyui_models: { checked: boolean; missing: MissingModel[]; error?: string };
  ffmpeg: { found: boolean; path: string | null };
  /** Python packages of the local audio workers in the backend's environment. */
  packages: Record<string, boolean>;
}

export interface GeneratePlanRequest {
  concept: string;
  project_id?: string;
  aspect_ratio?: AspectRatio;
  target_duration_sec?: number;
  scene_count?: number | null;
  /** v1.4.0: the platform the video is for (the Showrunner writes for it). */
  platform_preset?: PlatformPreset;
  allow_mock?: boolean;
  history?: { role: 'user' | 'assistant'; content: string }[];
}

export interface GeneratePlanResponse {
  plan: ProductionPlan;
  source: PlanSource;
  model: string | null;
  warning: string | null;
}

export interface JobStarted {
  job_id: string;
  kind: JobKind;
  ws_url: string;
}

export interface ApproveResponse extends JobStarted {
  plan: ProductionPlan;
  timeline: Timeline;
}

export interface MediaItem {
  name: string;
  kind: 'video' | 'image' | 'audio';
  source_path: string;
  url: string;
  size_bytes: number;
}

export interface JobSummary {
  job_id: string;
  kind: JobKind;
  status: 'pending' | 'running' | 'completed' | 'failed';
  progress: number;
  error: string | null;
  result: ProgressEvent['result'];
  event_count: number;
}

export interface ProjectSummary {
  project_id: string;
  title: string;
  updated_at: string;
}
