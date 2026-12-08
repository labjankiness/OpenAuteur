/**
 * TypeScript mirror of `shared/timeline_schema.json` (v1.3.0).
 * Keep in lock-step with `backend/models/timeline.py` (CLAUDE.md rule 1).
 */

export const SCHEMA_VERSION = '1.3.0';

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

export interface Clip {
  id: string;
  type: ClipType;
  start_sec: number;
  duration_sec: number;
  /** Forward-slash path relative to the backend media root (served at `/media/<source_path>`). */
  source_path: string | null;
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
}

export const DEFAULT_TRANSFORM: Transform = { x: 0, y: 0, scale: 1, rotation: 0 };

export const OUTPUT_RESOLUTION: Record<AspectRatio, { width: number; height: number }> = {
  '16:9': { width: 1920, height: 1080 },
  '9:16': { width: 1080, height: 1920 },
  '1:1': { width: 1080, height: 1080 },
};

export const AI_CLIP_TYPES: readonly ClipType[] = ['ai_video', 'ai_image', 'tts', 'music', 'sfx'];
