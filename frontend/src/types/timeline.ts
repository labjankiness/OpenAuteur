/**
 * TypeScript mirror of `shared/timeline_schema.json` (v1.4.0).
 * Keep in lock-step with `backend/models/timeline.py` (CLAUDE.md rule 1).
 */

export const SCHEMA_VERSION = '1.4.0';

export type AspectRatio = '16:9' | '9:16' | '1:1';
export type GpuMode = 'auto' | 'single' | 'multi';
export type ClipType =
  | 'ai_video'
  | 'ai_image'
  | 'media_video'
  | 'media_image'
  | 'media_audio'
  | 'tts'
  | 'music'
  | 'sfx'
  | 'caption'
  | 'text';
export type ClipStatus = 'planned' | 'queued' | 'generating' | 'ready' | 'failed';
export type Transition = 'none' | 'crossfade' | 'fade_black' | 'dip_white' | 'wipe_left';
export type Easing = 'linear' | 'ease_in' | 'ease_out' | 'ease_in_out';
/** v1.4.0 */
export type PlatformPreset = 'custom' | 'youtube' | 'youtube_shorts' | 'tiktok' | 'instagram_reels';
export type CaptionStyle = 'standard' | 'bold_centered';
export type ExportResolution = '720p' | '1080p' | '1440p' | '2160p';
export type H264Profile = 'baseline' | 'main' | 'high';
export type TrackName = 'overlay_text' | 'b_roll' | 'video_main' | 'voiceover' | 'sfx' | 'music';

/** Top-to-bottom display order in the NLE. */
export const TRACK_NAMES: readonly TrackName[] = [
  'overlay_text',
  'b_roll',
  'video_main',
  'voiceover',
  'sfx',
  'music',
] as const;

export const VISUAL_TRACKS: readonly TrackName[] = ['overlay_text', 'b_roll', 'video_main'];
export const AUDIO_TRACKS: readonly TrackName[] = ['voiceover', 'sfx', 'music'];

export const ASPECT_RATIOS: readonly AspectRatio[] = ['16:9', '9:16', '1:1'];
export const TRANSITIONS: readonly Transition[] = ['none', 'crossfade', 'fade_black', 'dip_white', 'wipe_left'];
export const EASINGS: readonly Easing[] = ['linear', 'ease_in', 'ease_out', 'ease_in_out'];

export interface Transform {
  /** Output pixels from frame centre. */
  x: number;
  y: number;
  /** Multiplier, 1.0 = fit. */
  scale: number;
  /** Degrees. */
  rotation: number;
}

export interface Keyframe extends Transform {
  /** Seconds relative to the clip's start. */
  time_sec: number;
  easing: Easing;
}

/** v1.4.0: Pro-mode generation overrides for AI clips; `null` fields use the workflow's own values. */
export interface GenOverrides {
  model: string | null;
  seed: number | null;
  steps: number | null;
  cfg: number | null;
}

export interface Clip {
  id: string;
  type: ClipType;
  start_sec: number;
  duration_sec: number;
  /** Forward-slash path relative to the backend media root (served at `/media/<source_path>`). */
  source_path: string | null;
  /** AI clips upscaled to the export size: the generated file `source_path` was made from (re-upscaling); null/absent = not upscaled. */
  source_original_path?: string | null;
  source_in_sec: number;
  prompt: string;
  text: string | null;
  requires_3d: boolean;
  requires_sim: boolean;
  status: ClipStatus;
  volume_db: number;
  transform: Transform;
  transition_in: Transition;
  /** v1.2.0: length of `transition_in` in seconds (0.1-3.0, default 0.5; clamped to the clip length). */
  transition_duration_sec: number;
  keyframes: Keyframe[];
  /** v1.4.0: optional (older projects and clips created before v1.4.0 have none). */
  gen_overrides?: GenOverrides | null;
}

export interface TrackState {
  muted: boolean;
  solo: boolean;
  locked: boolean;
}

export interface GpuConfig {
  mode: GpuMode;
  primary_visual_device: string;
  secondary_audio_llm_device: string;
}

export type Tracks = Record<TrackName, Clip[]>;

export interface Thumbnail {
  prompt: string;
  source_path: string | null;
  status: ClipStatus;
}

/** v1.3.0: a named point on the timeline (navigation and snapping only; the export ignores it). */
export interface Marker {
  id: string;
  time_sec: number;
  label: string;
  /** CSS hex colour, e.g. `#f59e0b`. */
  color: string;
}

export const MARKER_COLORS: readonly string[] = ['#f59e0b', '#ef4444', '#22c55e', '#3b82f6', '#a855f7', '#ec4899'];

/** v1.4.0: how the export is encoded; platform presets fill these, Pro mode edits them. */
export interface ExportSettings {
  resolution: ExportResolution;
  video_codec: 'h264';
  h264_profile: H264Profile;
  /** null = constant quality. */
  video_bitrate_kbps: number | null;
  audio_codec: 'aac';
  audio_bitrate_kbps: number;
  audio_sample_rate: 44100 | 48000;
  /** Integrated loudness target in LUFS; null = no normalisation. */
  loudness_lufs: number | null;
  true_peak_db: number;
  /** Platform length limit; longer exports still render but warn. */
  max_duration_sec: number | null;
  thumbnail_width: number;
  thumbnail_height: number;
}

export const DEFAULT_EXPORT_SETTINGS: ExportSettings = {
  resolution: '1080p',
  video_codec: 'h264',
  h264_profile: 'high',
  video_bitrate_kbps: null,
  audio_codec: 'aac',
  audio_bitrate_kbps: 192,
  audio_sample_rate: 48000,
  loudness_lufs: -14,
  true_peak_db: -1,
  max_duration_sec: null,
  thumbnail_width: 1280,
  thumbnail_height: 720,
};

export const EXPORT_RESOLUTIONS: readonly ExportResolution[] = ['720p', '1080p', '1440p', '2160p'];

export interface Timeline {
  schema_version: string;
  project_id: string;
  title: string;
  aspect_ratio: AspectRatio;
  fps: number;
  gpu_config: GpuConfig;
  track_state: Record<TrackName, TrackState>;
  tracks: Tracks;
  /** v1.3.0: sorted by `time_sec`; older projects load with `[]`. */
  markers: Marker[];
  thumbnail: Thumbnail;
  /** v1.4.0: older projects load as `custom` with the default export settings. */
  platform_preset: PlatformPreset;
  target_duration_sec: number | null;
  caption_style: CaptionStyle;
  export_settings: ExportSettings;
}

export const DEFAULT_TRANSFORM: Transform = { x: 0, y: 0, scale: 1, rotation: 0 };

export const OUTPUT_RESOLUTION: Record<AspectRatio, { width: number; height: number }> = {
  '16:9': { width: 1920, height: 1080 },
  '9:16': { width: 1080, height: 1920 },
  '1:1': { width: 1080, height: 1080 },
};

export const AI_CLIP_TYPES: readonly ClipType[] = ['ai_video', 'ai_image', 'tts', 'music', 'sfx'];
