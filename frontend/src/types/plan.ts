/** TypeScript mirror of `shared/production_plan_schema.json` / `backend/models/plan.py`. */
import type { AspectRatio, PlatformPreset } from './timeline';

export type PlanStatus = 'draft' | 'approved' | 'rendering' | 'complete' | 'failed';
/** Which Showrunner provider drafted the plan; `mock` = template plan. */
export type PlanSource =
  | 'ollama'
  | 'openai_compat'
  | 'anthropic'
  | 'openai'
  | 'gemini'
  | 'openrouter'
  | 'codex_cli'
  | 'mock';

export interface Scene {
  id: string;
  order: number;
  duration_sec: number;
  visual_prompt: string;
  camera: string;
  narration: string;
  on_screen_text: string | null;
  requires_3d: boolean;
  requires_sim: boolean;
  sim_notes: string | null;
  sfx: string[];
}

export interface PlanAudio {
  voice: string;
  music_prompt: string;
  generate_captions: boolean;
}

export interface ProductionPlan {
  schema_version: string;
  plan_id: string;
  project_id: string;
  status: PlanStatus;
  source: PlanSource;
  concept: string;
  title: string;
  aspect_ratio: AspectRatio;
  /** v1.4.0 (backend default `custom`). */
  platform_preset?: PlatformPreset;
  scenes: Scene[];
  audio: PlanAudio;
  thumbnail: { prompt: string };
}
