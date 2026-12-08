import { describe, expect, it } from 'vitest';
import catalog from '../../../shared/model_catalog.json';
import type { CatalogModel, HardwareProfile, HardwareTier, ModelTask } from '../types/api';
import { TASK_ORDER, effectiveModelId, effectiveTier, formatGb, modelTags } from './ModelsSection';

const models = (catalog.models as unknown as CatalogModel[]).map((m) => ({ ...m, installed: null, missing_files: [], missing_nodes: [] }));
const tiers = catalog.tiers as unknown as HardwareTier[];
const profile = (detected: string) => ({ detected_tier: detected }) as HardwareProfile;
const data = (detected = '6gb') => ({ tiers, models, profile: profile(detected) });

describe('effectiveModelId (mirrors core/model_catalog.choose_model)', () => {
  it('uses the detected tier default', () => {
    expect(effectiveModelId('captions', { hardware_tier: null, model_choices: {} }, data('6gb'))).toBe('whisper_base');
    expect(effectiveModelId('video', { hardware_tier: null, model_choices: {} }, data('24gb'))).toBe('wan21_14b_fp8');
  });

  it('a forced tier wins over the detected one', () => {
    expect(effectiveTier({ hardware_tier: '48gb', model_choices: {} }, data('6gb')).id).toBe('48gb');
  });

  it('takes a supported choice of the same task and ignores anything else', () => {
    const d = data('16gb');
    expect(effectiveModelId('video', { model_choices: { video: 'ltxv_2b_distilled' } }, d)).toBe('ltxv_2b_distilled');
    expect(effectiveModelId('tts', { model_choices: { tts: 'f5_tts' } }, d)).toBe('kokoro');
    expect(effectiveModelId('image', { model_choices: { image: 'kokoro' } }, d)).toBe('flux_schnell_fp8');
  });

  it('covers every catalog task', () => {
    expect([...TASK_ORDER].sort()).toEqual(Object.keys(catalog.tasks).sort() as ModelTask[]);
  });
});

describe('modelTags', () => {
  it('flags VRAM, licence limits and unwired models', () => {
    const byId = (id: string) => models.find((m) => m.id === id)!;
    expect(modelTags(byId('wan22_14b_fp8'), 6)).toContain('needs 24 GB');
    expect(modelTags(byId('wan22_14b_fp8'), 48)).not.toContain('needs 24 GB');
    expect(modelTags(byId('flux_dev_fp8'), 16)).toContain('non-commercial');
    expect(modelTags(byId('ltxv_2b_distilled'), 16)).toContain('licence limits');
    expect(modelTags(byId('f5_tts'), 16)).toContain('not wired yet');
    expect(modelTags(byId('wan21_14b_gguf'), 16)).toContain('needs ComfyUI-GGUF');
  });

  it('formats sizes', () => {
    expect(formatGb(4.46e9)).toBe('4.5 GB');
    expect(formatGb(17.24e9)).toBe('17 GB');
  });
});
