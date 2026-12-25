/** Pure helpers for the Setup check's "Set up everything" button: which steps are still needed and the one confirm text. */
import type { ComfyUiStatus, FfmpegStatus, PackagesStatus, StarterPack } from '../types/api';

export type StepId = 'ffmpeg' | 'packages' | 'comfyui' | 'models' | 'chat' | 'audio';

export interface SetupStep {
  id: StepId;
  label: string;
  /** Rough download size in GB (0 = small or unknown). */
  gb: number;
}

export interface SetupFacts {
  packages: PackagesStatus | null;
  comfy: ComfyUiStatus | null;
  pack: StarterPack | null;
  audioModelsDone: boolean;
  /** Optional: missing for callers that don't check FFmpeg. */
  ffmpeg?: FfmpegStatus | null;
}

/** FFmpeg is missing or can't burn in captions, and this OS can install it from the app. */
export function ffmpegNeeded(f: FfmpegStatus | null | undefined): boolean {
  return !!f && !!f.plan.argv && (!f.found.path || f.found.captions === false);
}

export function audioPackagesMissing(p: PackagesStatus | null): boolean {
  return !!p && Object.values(p.packages).some((v) => !v);
}

/** The steps still needed, in the order they must run (packages -> ComfyUI -> its models -> chat model -> voice weights). */
export function neededSteps(f: SetupFacts): SetupStep[] {
  const steps: SetupStep[] = [];
  if (ffmpegNeeded(f.ffmpeg)) steps.push({ id: 'ffmpeg', label: `FFmpeg for export with captions (${f.ffmpeg!.plan.command})`, gb: 0.3 });
  const audioMissing = audioPackagesMissing(f.packages);
  if (audioMissing) steps.push({ id: 'packages', label: 'Voice and caption packages (PyTorch, Kokoro, Whisper)', gb: f.packages?.torch_version ? 0.5 : 3 });
  if (f.comfy && !f.comfy.installed_folder && !f.comfy.running) steps.push({ id: 'comfyui', label: 'ComfyUI (video and image engine, with its own PyTorch)', gb: 3 });
  const videoFiles = f.pack?.items.filter((i) => i.kind === 'comfyui' && i.installed === false) ?? [];
  if (videoFiles.length || (f.comfy && !f.comfy.installed_folder && !f.comfy.running && f.pack)) {
    const gb = videoFiles.reduce((n, i) => n + (i.missing_gb || i.size_gb || 0), 0);
    steps.push({ id: 'models', label: 'Video model files (Wan 2.1 1.3B, text encoder, VAE)', gb });
  }
  const chat = f.pack?.items.find((i) => i.kind === 'ollama' && i.installed === false);
  if (chat) steps.push({ id: 'chat', label: `Chat model for plans (${chat.name})`, gb: chat.missing_gb || chat.size_gb || 0 });
  if (audioMissing || !f.audioModelsDone) steps.push({ id: 'audio', label: 'Voice and caption model weights (Kokoro, Whisper)', gb: 0.8 });
  return steps;
}

export function totalGb(steps: SetupStep[]): number {
  return Math.round(steps.reduce((n, s) => n + s.gb, 0) * 10) / 10;
}

export function setupConfirmText(steps: SetupStep[], folder: string | null): string {
  const lines = steps.map((s, i) => `${i + 1}. ${s.label}${s.gb ? ` (about ${s.gb} GB)` : ''}`);
  return [
    'Set up everything OpenAuteur needs for real renders?',
    '',
    ...lines,
    '',
    `About ${totalGb(steps)} GB in total, so it can take a while. Only licensed-for-commercial-use models are included; the non-commercial CausVid LoRA is not.`,
    folder ? `ComfyUI goes into: ${folder}` : '',
    'You can close this window; the downloads keep running.',
  ]
    .filter((l, i, a) => l !== '' || a[i - 1] !== '')
    .join('\n');
}
