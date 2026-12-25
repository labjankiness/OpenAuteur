import { describe, expect, it } from 'vitest';
import type { EngineStatus } from '../types/api';
import { ffmpegInstallHint, readyForRealRenders, setupItems } from './setupCheck';

function status(patch: Partial<EngineStatus> = {}, setup: Partial<NonNullable<EngineStatus['setup']>> = {}): EngineStatus {
  return {
    scheduler_available: true,
    compiler_available: true,
    mock_mode: false,
    audio: { idle_timeout_sec: 300, workers: [], prewarm: { state: 'idle' } },
    comfyui: { url: 'http://127.0.0.1:8188', reachable: true, version: '0.3' },
    warnings: [],
    setup: {
      ollama: { url: 'http://127.0.0.1:11434', reachable: true, model: 'qwen2.5:7b', model_installed: true, models: ['qwen2.5:7b'] },
      comfyui_models: { checked: true, missing: [] },
      ffmpeg: { found: true, path: 'C:/ffmpeg/bin/ffmpeg.exe' },
      packages: { torch: true, kokoro: true, faster_whisper: true },
      ...setup,
    },
    ...patch,
  };
}

const byId = (items: ReturnType<typeof setupItems>, id: string) => items.find((i) => i.id === id);

describe('first-run setup check', () => {
  it('all green when everything is installed', () => {
    const items = setupItems(status());
    expect(items.every((i) => i.state === 'ok')).toBe(true);
    expect(readyForRealRenders(items)).toBe(true);
  });

  it('mock mode is flagged but does not block real renders', () => {
    const items = setupItems(status({ mock_mode: true }));
    expect(byId(items, 'mock')?.state).toBe('warn');
    expect(byId(items, 'mock')?.detail).toContain('placeholder');
    expect(readyForRealRenders(items)).toBe(true);
  });

  it('says exactly which model to pull when Ollama lacks it', () => {
    const items = setupItems(
      status({}, { ollama: { url: 'u', reachable: true, model: 'qwen2.5:7b', model_installed: false, models: ['llama3:latest'] } }),
    );
    expect(byId(items, 'ollama')?.state).toBe('warn'); // optional: plans fall back to a template
    expect(byId(items, 'ollama')?.fix).toContain('ollama pull qwen2.5:7b');
    expect(byId(items, 'ollama')?.detail).toContain('llama3:latest');
    expect(readyForRealRenders(items)).toBe(true);
  });

  it('lists every missing ComfyUI model file with its folder', () => {
    const items = setupItems(
      status({}, { comfyui_models: { checked: true, missing: [{ workflow: 'video', folder: 'vae', file: 'wan_2.1_vae.safetensors' }] } }),
    );
    expect(byId(items, 'models')?.state).toBe('missing');
    expect(byId(items, 'models')?.fix).toBe('ComfyUI/models/vae/wan_2.1_vae.safetensors   (video)');
    expect(readyForRealRenders(items)).toBe(false);
  });

  it('ComfyUI down: one item, no model check', () => {
    const items = setupItems(status({ comfyui: { url: 'http://x', reachable: false } }));
    expect(byId(items, 'comfyui')?.state).toBe('missing');
    expect(byId(items, 'models')).toBeUndefined();
  });

  it('FFmpeg and audio packages', () => {
    const items = setupItems(
      status({}, { ffmpeg: { found: false, path: null }, packages: { torch: true, kokoro: false, faster_whisper: false } }),
      'Darwin',
    );
    expect(byId(items, 'ffmpeg')?.fix).toBe('brew install ffmpeg-full');
    expect(byId(items, 'audio')?.detail).toContain('kokoro, faster_whisper');
    const own = setupItems(
      status({}, { packages: { torch: false, kokoro: true, faster_whisper: true }, packages_install: '"C:/env/python.exe" -m pip …' }),
    );
    expect(byId(own, 'audio')?.fix).toBe('"C:/env/python.exe" -m pip …');
    expect(ffmpegInstallHint('Windows')).toContain('winget');
    const plain = setupItems(status({}, { ffmpeg: { found: true, path: '/opt/homebrew/bin/ffmpeg', captions: false } }), 'Darwin');
    expect(byId(plain, 'ffmpeg')?.state).toBe('missing');
    expect(byId(plain, 'ffmpeg')?.detail).toContain("can't burn in captions");
  });

  it('passes on backend warnings', () => {
    const items = setupItems(status({ warnings: ['AudioCraft missing'] }));
    expect(items.at(-1)).toMatchObject({ state: 'warn', detail: 'AudioCraft missing' });
  });
});
