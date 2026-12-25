import { describe, expect, it } from 'vitest';
import type { ComfyUiStatus, PackagesStatus, StarterPack } from '../types/api';
import { neededSteps, setupConfirmText, totalGb } from './setupAll';

const pkgs = (missing: boolean, torch: string | null = null) =>
  ({ packages: { kokoro: !missing, faster_whisper: !missing }, torch_version: torch }) as unknown as PackagesStatus;
const comfy = (installed: string | null, running = false) => ({ installed_folder: installed, running }) as unknown as ComfyUiStatus;
const pack = (videoMissing: boolean, chatMissing: boolean) =>
  ({
    items: [
      { kind: 'comfyui', installed: !videoMissing, missing_gb: 9.8, size_gb: 9.8, name: 'Wan' },
      { kind: 'ollama', installed: !chatMissing, missing_gb: 4.7, size_gb: 4.7, name: 'Qwen 2.5 7B' },
    ],
  }) as unknown as StarterPack;

describe('neededSteps', () => {
  it('lists every step on a fresh machine, in order', () => {
    const s = neededSteps({ packages: pkgs(true), comfy: comfy(null), pack: pack(true, true), audioModelsDone: false });
    expect(s.map((x) => x.id)).toEqual(['packages', 'comfyui', 'models', 'chat', 'audio']);
    expect(totalGb(s)).toBeGreaterThan(15);
  });
  it('is empty when everything is in place', () => {
    expect(neededSteps({ packages: pkgs(false), comfy: comfy('C:/x'), pack: pack(false, false), audioModelsDone: true })).toEqual([]);
  });
  it('skips what exists', () => {
    const s = neededSteps({ packages: pkgs(false), comfy: comfy('C:/x'), pack: pack(true, false), audioModelsDone: true });
    expect(s.map((x) => x.id)).toEqual(['models']);
  });
  it('confirm text lists steps, total and folder', () => {
    const s = neededSteps({ packages: pkgs(true), comfy: comfy(null), pack: pack(true, false), audioModelsDone: false });
    const t = setupConfirmText(s, 'C:/App/ComfyUI');
    expect(t).toContain('1. Voice and caption packages');
    expect(t).toContain('C:/App/ComfyUI');
    expect(t).toContain('non-commercial CausVid LoRA is not');
  });
});

describe('FFmpeg step', () => {
  const plan = { argv: ['brew', 'install', 'ffmpeg-full'], command: 'brew install ffmpeg-full', note: '' };
  const job = { status: 'idle' } as never;
  it('comes first when FFmpeg is missing or cannot draw captions, and only where the app can install it', () => {
    const base = { packages: null, comfy: null, pack: null, audioModelsDone: true };
    const noCaptions = { plan, found: { path: '/opt/homebrew/bin/ffmpeg', captions: false }, job };
    expect(neededSteps({ ...base, ffmpeg: noCaptions })[0].id).toBe('ffmpeg');
    expect(neededSteps({ ...base, ffmpeg: { ...noCaptions, found: { path: '/x', captions: true } } })).toEqual([]);
    expect(neededSteps({ ...base, ffmpeg: { ...noCaptions, plan: { ...plan, argv: null } } })).toEqual([]);
    expect(neededSteps(base)).toEqual([]);
  });
});
