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
    /** Export only: the file's full path on this computer (OS-native separators), for "Saved to …". */
    saved_to?: string | null;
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
  /** Render: the same video error twice in a row stopped the remaining video clips (message says why). */
  stopped?: boolean;
  /** Render: a music/SFX clip skipped because no sound model is installed (not a failure). */
  skipped?: boolean;
  /** Render: something the user should know (shown once), e.g. the fast preset fell back to Quality. */
  notice?: string;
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
  /** "quality" (default, safe to monetise) = 30 steps, cfg 6; "fast" = CausVid step-distillation LoRA (~8 steps, cfg 1; non-commercial, not for monetised videos). */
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
  /** Showrunner LLM provider for plan drafting (see AiProviderInfo.id). */
  llm_provider: string;
  /** Provider for prompt polishing; null = same as llm_provider. */
  llm_polish_provider: string | null;
  /** Tried in order when the chosen provider fails; the template plan comes last. */
  llm_fallbacks: string[];
  /** Model per provider id (Ollama uses ollama_model); missing = provider default. */
  llm_models: Record<string, string>;
  /** Base URL of a local OpenAI-compatible server (LM Studio, llama-server, vLLM). */
  openai_compat_url: string;
  llm_timeout_sec: number;
  /** A11: folder for GGUF files from Hugging Face; null = backend/gguf_models. */
  gguf_dir?: string | null;
  /** A11: llama.cpp llama-server executable; null = auto-resolve. */
  llama_server_path?: string | null;
  /** A11: port OpenAuteur starts llama-server on (127.0.0.1). */
  llama_server_port?: number;
  /** Catalog model id per task (video, image, tts, captions, …); missing = the tier's default. */
  model_choices?: Record<string, string>;
  /** ComfyUI install folder (its models/ subfolder receives downloads); null = OPENAUTEUR_COMFYUI_DIR. */
  comfyui_dir?: string | null;
  /** Models added from Hugging Face, each run on a bundled base model's workflow (B10). */
  custom_models?: CustomModel[];
  /** B13: ask GitHub Releases for a newer OpenAuteur (GET /api/updates). false = opt out, no request. */
  check_updates?: boolean;
}

/** GET /api/updates. Nothing is ever downloaded or installed automatically. */
export interface UpdateInfo {
  current: string;
  latest: string | null;
  update_available: boolean;
  /** false when GitHub couldn't be reached (see error) or check_updates is off. */
  checked: boolean;
  enabled: boolean;
  /** Release page on GitHub (always set; falls back to the releases list). */
  release_url: string;
  /** Click-only download link of the Windows installer, when the release has one. */
  installer_asset_url: string | null;
  /** The installer asset (name, link, checksum link) the in-app update downloads. */
  installer?: { name: string; url: string; sha256_url: string } | null;
  notes: string | null;
  error: string | null;
}

export interface UpdateDownloadState {
  state: 'idle' | 'running' | 'ready' | 'failed';
  version: string | null;
  name: string | null;
  bytes_done: number;
  bytes_total: number;
  error: string | null;
}

export interface CustomModel {
  id: string;
  task: 'video' | 'image';
  base: string;
  repo: string;
  file: string;
  name: string;
  size_gb: number;
}

/** 'cloud' is no longer sent: the cloud API-key providers were removed. */
export type AiProviderKind = 'local' | 'cloud' | 'cli';
export type AiProviderState =
  | 'configured'
  | 'ready'
  | 'needs_key'
  | 'needs_setup'
  | 'not_installed'
  | 'not_signed_in'
  | 'not_offered'
  | 'error';

export interface AiProviderInfo {
  id: string;
  label: string;
  kind: AiProviderKind;
  needs_key: boolean;
  key_url: string | null;
  default_model: string;
  models: { id: string; label: string; note: string }[];
  description: string;
  model: string;
  status: { state: AiProviderState; detail: string; path?: string };
  /** Never the key itself: only whether one is saved and its last 4 characters. */
  key: { set: boolean; last4: string | null } | null;
  cli?: {
    binary: string;
    app_name: string;
    install_url: string;
    install_command: string;
    sign_in_command: string;
    subscription_allowed: boolean;
    terms_note: string;
    terms_url: string;
  };
}

export interface AiProvidersResponse {
  providers: AiProviderInfo[];
  keychain: { available: boolean; detail: string | null };
  large_open_models: { name: string; params: string; via: string }[];
  plan_provider: string;
  polish_provider: string | null;
  fallbacks: string[];
}

export interface AiTestResult {
  ok: boolean;
  message: string;
  latency_ms: number;
  models: string[];
}

export interface OllamaModelsResponse {
  reachable: boolean;
  detail: string;
  models: { name: string; size_gb: number | null; parameter_size: string | null; family: string | null }[];
  suggested: { id: string; label: string; note: string }[];
}

export interface ComputeDevice {
  id: string;
  name: string;
  /** GPU memory; on Apple Silicon the GPU's share of unified memory (about 2/3 of RAM). */
  memory_gb: number | null;
  /** Apple Silicon only: total unified memory (RAM). */
  unified_memory_gb?: number | null;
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
  /** note: why exports don't use NVENC (e.g. the NVIDIA driver is too old for this FFmpeg). */
  encoders: { available: string[]; preferred: string; note?: string | null };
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
  /** B10: the catalog model this file belongs to (Settings → Models can download it). */
  model_id?: string;
  url?: string;
  size_gb?: number;
}

// ---------------------------------------------------------------------------- B10: model catalog & tiers
export type ModelTask = 'plan_llm' | 'video' | 'image' | 'tts' | 'captions' | 'music' | 'sfx' | 'upscale';

export interface CatalogFile {
  folder: string;
  file: string;
  size_gb: number;
  url?: string;
  /** Only needed for this video preset (e.g. the fast LoRA). */
  preset?: string;
}

export interface CatalogModel {
  id: string;
  task: ModelTask;
  name: string;
  engine: string;
  engine_model?: string;
  /** false = listed for reference, not wired into a worker yet. */
  supported: boolean;
  verified?: boolean;
  min_vram_gb: number;
  quality: number;
  speed: number;
  size_gb: number;
  license: { name: string; commercial: 'yes' | 'limited' | 'no' | 'unknown'; note?: string; url?: string };
  /** Licence of a part a preset adds (the fast preset's LoRA), judged on its own. */
  preset_licenses?: Record<string, { part?: string; name: string; commercial: 'yes' | 'limited' | 'no' | 'unknown'; note?: string; url?: string }>;
  /** VRAM group (tier id) the model is listed under, from its min_vram_gb. */
  vram_group: string;
  /** macOS note (nothing is tested on Mac yet). */
  mac?: string;
  /** User-added Hugging Face model and the bundled model whose workflow runs it. */
  custom?: boolean;
  base?: string;
  source: string;
  download?: 'ollama' | 'on_first_use' | 'none';
  files?: CatalogFile[];
  requires_nodes?: { class_type: string; package: string; url: string }[];
  notes?: string;
  /** Status from the running ComfyUI / Ollama; null = can't tell (not running, or downloads on first use). */
  installed: boolean | null;
  missing_files: (CatalogFile & { optional: boolean })[];
  missing_nodes: { class_type: string; package: string; url: string }[];
}

export interface HardwareTier {
  id: string;
  label: string;
  /** Short group heading, e.g. "≤ 6 GB". */
  heading: string;
  min_vram_gb: number;
  max_vram_gb: number | null;
  defaults: Record<ModelTask, string>;
  video_resolution: string;
  comfyui_flags: string[];
  notes: string;
  /** Apple Silicon overrides applied on top of this tier on a Mac. */
  mac?: { defaults: Partial<Record<ModelTask, string>>; video_resolution?: string; comfyui_flags?: string[]; notes?: string };
}

export interface HardwareProfile {
  visual_device: string;
  vram_gb: number | null;
  /** VRAM group recommended for this GPU (supplies the defaults; nothing is restricted). */
  tier: string;
  /** "mac" when the tier's Apple Silicon overrides were applied. */
  platform?: 'mac' | null;
  models: Record<ModelTask, { id: string | null; source: 'choice' | 'tier' }>;
  video_resolution: string | null;
  comfyui_flags: string[];
  warnings: string[];
}

export interface ModelDownload {
  id: string;
  model_id: string;
  name: string;
  status: 'queued' | 'running' | 'done' | 'failed' | 'cancelled';
  error: string | null;
  bytes_total: number;
  bytes_done: number;
  files: { folder: string; file: string; status: string; bytes_total: number; bytes_done: number; resumed_from?: number; sha256?: string | null }[];
}

export interface ModelsResponse {
  catalog_version: string;
  checked: string;
  tasks: Record<ModelTask, { label: string; engine_hint: string }>;
  tiers: HardwareTier[];
  models: CatalogModel[];
  profile: HardwareProfile;
  comfyui: {
    reachable: boolean;
    argv: string[] | null;
    recommended_flags: string[];
    missing_flags: string[] | null;
    models_dir: string | null;
  };
  downloads: ModelDownload[];
  /** Bundled models a Hugging Face file can be added on top of. */
  custom_bases: { id: string; task: 'video' | 'image'; name: string; main_file: string; accepts: string[] }[];
}

/** First-run checks (`GET /api/status?setup=true` → `setup`). */
export interface SetupCheck {
  ollama: { url: string; reachable: boolean; model: string; model_installed: boolean; models: string[]; error?: string };
  /** `checked` is false when ComfyUI is unreachable or too old to list its model folders. */
  comfyui_models: { checked: boolean; missing: MissingModel[]; error?: string };
  ffmpeg: {
    found: boolean;
    path: string | null;
    /** false = this build can't burn in captions (e.g. Homebrew's plain ffmpeg); null = not checked. */
    captions?: boolean | null;
    /** How the Setup check can install it here (argv null = by hand, see note). */
    install?: FfmpegInstallPlan;
  };
  /** Python packages of the local audio workers in the backend's environment. */
  packages: Record<string, boolean>;
  /** Exact command(s) that install the missing packages into the backend's own Python environment. */
  packages_install?: string;
}

// ---------------------------------------------------------------------------- B13: starter pack + package install
export interface StarterLicense {
  name: string;
  commercial: 'yes' | 'limited' | 'no' | 'unknown';
  note?: string | null;
  url?: string | null;
}
export interface StarterFile {
  folder: string;
  file: string;
  size_gb: number | null;
  present: boolean;
  /** Bytes of an earlier partial download that the next attempt resumes. */
  partial_bytes: number;
  /** The catalog gives a sha256 for this file, so it is verified. */
  verified: boolean;
}
export interface StarterItem {
  id: string;
  /** ollama: pulled through Ollama; comfyui: files into ComfyUI/models; first_use: Hugging Face on first run. */
  kind: 'ollama' | 'comfyui' | 'first_use';
  task: ModelTask;
  name: string;
  model_id: string;
  ollama_tag?: string;
  size_gb: number | null;
  license: StarterLicense;
  files: StarterFile[];
  /** null = unknown (Ollama / ComfyUI folder unreachable, or downloads itself on first use). */
  installed: boolean | null;
  missing_gb: number;
  note: string;
}
export interface StarterOptional extends StarterFile {
  id: string;
  name: string;
  model_id: string;
  license: StarterLicense;
}
export interface StarterPack {
  tier: { id: string; heading?: string; label?: string };
  vram_gb: number | null;
  comfyui_models_dir: string | null;
  items: StarterItem[];
  optional: StarterOptional[];
  video_preset: 'fast' | 'quality';
  /** The video model has no CausVid LoRA, so the fast preset would fail: use Quality. */
  quality_preset_needed: boolean;
  total_missing_gb: number;
  first_use_gb: number;
  notes: string[];
}
export interface StarterDownloadResult {
  download: ModelDownload;
  video_preset: 'fast' | 'quality';
  preset_changed: boolean;
}
export interface PackageInstallJob {
  id: string | null;
  status: 'idle' | 'running' | 'done' | 'failed' | 'cancelled';
  step: number;
  steps_total: number;
  step_label: string;
  torch_index: string;
  error: string | null;
  lines: { seq: number; text: string }[];
  last_seq: number;
  /** ComfyUI jobs only: install, update to the pinned release, or repair (same job type, same log polling). */
  kind?: 'install' | 'update' | 'repair';
  version?: string | null;
}
export interface ComfyUiHealth {
  /** False when something needs a Repair (main.py / venv missing, PyTorch not importable). */
  ok: boolean;
  main_py: boolean;
  venv: boolean;
  /** null = not checked (running, or the check timed out). */
  torch_importable: boolean | null;
  torch_version: string | null;
  running: boolean;
  problems: string[];
}
export interface AudioModelsState {
  state: 'idle' | 'running' | 'done' | 'failed';
  loaded: string[];
  errors: Record<string, string>;
  packages_present: boolean;
}
export interface ComfyUiStatus {
  /** A ComfyUI folder with its own venv found on this machine (settings, env, default or common folders). */
  installed_folder: string | null;
  /** A ComfyUI folder whose venv is gone (Repair can rebuild it). */
  broken_folder?: string | null;
  installed_version?: string | null;
  installed_at?: string | null;
  installed_torch_index?: string | null;
  /** The release the app installs/updates to (`COMFYUI_PINNED_VERSION`, or `latest` via OPENAUTEUR_COMFYUI_VERSION). */
  pinned_version?: string;
  update_available?: boolean;
  health?: ComfyUiHealth | null;
  configured_folder: string | null;
  default_folder: string;
  running: boolean;
  url: string;
  torch_index: string;
  torch_indexes: string[];
  source: string;
  steps: string[];
  job: PackageInstallJob & { folder?: string | null };
}
export interface PackagesStatus {
  packages: Record<string, boolean>;
  torch_version: string | null;
  /** PyTorch wheel index matching the GPU (cu128, cu130, cpu, default = PyPI). */
  torch_index: string;
  torch_indexes: string[];
  requirements_found: boolean;
  /** The exact pip commands that would run. */
  commands: string[];
  job: PackageInstallJob;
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
  /** Providers tried before the one that answered, with why each failed. */
  attempts?: { provider: string; error: string }[];
  /** Music and SFX were left out because no sound model is installed. */
  sound_note?: string | null;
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

/** POST /api/plan/licence-check (read-only): non-commercial models a plan would use, for monetised platforms. */
export interface LicenceAlternative {
  model_id: string;
  name: string;
  commercial: 'yes' | 'limited';
  licence: string;
  note?: string | null;
  speed?: number | null;
  verified: boolean;
}

export interface LicenceOffence {
  task: ModelTask;
  model_id: string;
  name: string;
  /** The non-commercial part when it is not the whole model (the fast preset's CausVid LoRA). */
  part: string | null;
  licence: string;
  note: string | null;
  url: string | null;
  /** 'fast' when only the fast preset makes the model non-commercial. */
  via_preset: string | null;
  alternatives: LicenceAlternative[];
}

export interface LicenceAction {
  kind: 'video_preset' | 'model_choice' | 'clear_music';
  value: string;
  task: ModelTask;
  model_id: string;
  commercial?: 'yes' | 'limited';
  label: string;
}

export interface LicenceCheck {
  platform_preset: string;
  monetisable: boolean;
  video_preset: 'fast' | 'quality';
  offending: LicenceOffence[];
  /** offending is not empty and the platform is monetised (YouTube, Shorts, TikTok, Reels). */
  warn: boolean;
  actions: LicenceAction[];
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

// --------------------------------------------------------------------------- A11: chat models & MCP
export interface ChatModelEntry {
  /** Ollama tag */
  id: string;
  label: string;
  family: string;
  params_b: number;
  /** Rough GPU memory need at Q4 with an 8k context */
  vram_gb: number;
  /** What to search for in LM Studio's model catalog */
  lmstudio_search: string;
  note: string;
  fits: boolean;
  installed: boolean;
}

export interface ChatModelGroup {
  label: string;
  max_vram_gb: number | null;
  models: ChatModelEntry[];
}

export interface ChatModelsResponse {
  gpu_vram_gb: number | null;
  tier: { id: string; label: string; vram_gb: number | null; recommended: string; source: string };
  recommended: string;
  groups: ChatModelGroup[];
  ollama: { reachable: boolean; detail: string; installed: string[] };
  lmstudio: { reachable: boolean; url: string; detail: string; models: string[] };
  current: { ollama: string; openai_compat: string };
}

/** One NDJSON line from POST /api/ai/ollama/pull. */
export interface PullProgress {
  status?: string;
  total?: number;
  completed?: number;
  percent?: number | null;
  done: boolean;
  error?: string;
}

export interface McpConfig {
  server_key: string;
  api_url: string;
  entry: { command: string; args: string[]; env: Record<string, string> };
  mcp_json: string;
  server_exists: boolean;
  steps: string[];
  platform?: string;
  /** Set on macOS: this path hasn't been tried there */
  untested?: string | null;
}

export interface McpTestResult {
  ok: boolean;
  message: string;
  tools: string[];
  latency_ms?: number;
}

export interface GgufSuggestion {
  repo: string;
  file: string;
  label: string;
  vram_gb: number;
  license: string;
  /** hf.co/<repo>:<quant>, for pulling the same file with Ollama */
  ollama_tag: string | null;
}

export interface GgufStatus {
  llama_server: { path: string | null; source: string; found: boolean };
  install_help: { os: string; command: string; url: string; note: string; untested: boolean };
  gguf_dir: string;
  downloaded: { repo: string; file: string; size_gb: number; path: string }[];
  suggested: GgufSuggestion[];
  server: { running: boolean; model: string | null; port: number | null; exit_code: number | null; log: string };
  port: number;
}

export interface GgufFiles {
  repo: string;
  files: { file: string; size_gb: number | null; quant: string | null }[];
  ollama_tags: Record<string, string | null>;
}

export interface GgufStartResult {
  server: GgufStatus['server'];
  command: string[];
  openai_compat_url: string;
  model: string;
  note: string;
}

/** ``/api/setup/ffmpeg``: one-click FFmpeg install (brew ffmpeg-full on macOS, winget Gyan.FFmpeg on Windows). */
export interface FfmpegInstallPlan {
  argv: string[] | null;
  command: string;
  note: string;
}

export interface OllamaStatus {
  plan: { steps: { label: string; argv: string[] }[] | null; command: string; note: string };
  running: boolean;
  job: PackageInstallJob;
}

export interface FfmpegStatus {
  plan: FfmpegInstallPlan;
  found: { path: string | null; captions: boolean | null };
  job: PackageInstallJob;
}
