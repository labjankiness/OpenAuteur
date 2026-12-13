import { describe, expect, it } from 'vitest';
import type { StarterPack } from '../types/api';
import { confirmText, downloadTotalGb, gbLabel, hasWork, itemState, licenseLabel } from './starterPack';

const yes = { name: 'Apache-2.0', commercial: 'yes' as const };
const pack: StarterPack = {
  tier: { id: '16gb', heading: '16 GB' },
  vram_gb: 16,
  comfyui_models_dir: 'C:/ComfyUI/models',
  video_preset: 'fast',
  quality_preset_needed: true,
  total_missing_gb: 14.57,
  first_use_gb: 0.81,
  notes: [],
  items: [
    { id: 'qwen2.5:7b', kind: 'ollama', task: 'plan_llm', name: 'Qwen 2.5 7B', model_id: 'qwen2.5:7b', size_gb: 4.7, license: yes, files: [], installed: false, missing_gb: 4.7, note: '' },
    { id: 'wan21_1_3b', kind: 'comfyui', task: 'video', name: 'Wan 2.1 1.3B', model_id: 'wan21_1_3b', size_gb: 9.83, license: yes, files: [], installed: false, missing_gb: 9.83, note: '' },
    { id: 'kokoro', kind: 'first_use', task: 'tts', name: 'Kokoro 82M', model_id: 'kokoro', size_gb: 0.33, license: yes, files: [], installed: null, missing_gb: 0, note: '' },
  ],
  optional: [
    {
      id: 'causvid', name: 'CausVid fast LoRA', model_id: 'wan21_1_3b', folder: 'loras', file: 'x.safetensors', size_gb: 0.09, present: false, partial_bytes: 0, verified: false,
      license: { name: 'CC BY-NC-SA 4.0', commercial: 'no' },
    },
  ],
};

describe('starter pack helpers', () => {
  it('formats sizes and licences, flagging non-commercial weights', () => {
    expect(gbLabel(0.33)).toBe('0.33 GB');
    expect(gbLabel(4.7)).toBe('4.7 GB');
    expect(gbLabel(14.29)).toBe('14 GB');
    expect(gbLabel(null)).toBe('size unknown');
    expect(licenseLabel(yes)).toBe('Apache-2.0 (commercial use OK)');
    expect(licenseLabel(pack.optional[0].license)).toContain('NON-COMMERCIAL');
  });

  it('adds the CausVid LoRA to the total only when opted in', () => {
    expect(downloadTotalGb(pack, false)).toBe(14.57);
    expect(downloadTotalGb(pack, true)).toBe(14.66);
  });

  it('lists every download with size and licence in the confirmation, LoRA only when ticked', () => {
    const base = confirmText(pack, false);
    expect(base).toContain('Qwen 2.5 7B: 4.7 GB, Apache-2.0 (commercial use OK)');
    expect(base).toContain('Wan 2.1 1.3B');
    expect(base).not.toContain('Kokoro');
    expect(base).not.toContain('CausVid');
    const withLora = confirmText(pack, true);
    expect(withLora).toContain('CausVid fast LoRA: 0.09 GB, CC BY-NC-SA 4.0 (NON-COMMERCIAL)');
  });

  it('knows each item state and when there is nothing left to download', () => {
    expect(pack.items.map(itemState)).toEqual(['missing', 'missing', 'first_use']);
    expect(hasWork(pack, false)).toBe(true);
    const done = { ...pack, total_missing_gb: 0, items: pack.items.map((i) => ({ ...i, installed: i.kind === 'first_use' ? null : true, missing_gb: 0 })) };
    expect(hasWork(done, false)).toBe(false);
    expect(hasWork(done, true)).toBe(true);
  });
});
