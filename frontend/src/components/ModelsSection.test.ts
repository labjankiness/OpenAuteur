import { describe, expect, it } from 'vitest';
import catalog from '../../../shared/model_catalog.json';
import type { CatalogModel, HardwareProfile, HardwareTier, ModelTask } from '../types/api';
import { TASK_ORDER, effectiveModelId, formatGb, groupByVram, modelTags } from './ModelsSection';

const tierRanges = catalog.tiers as unknown as HardwareTier[];
const groupOf = (vram: number) =>
  tierRanges.find((t) => Math.max(vram, 0.1) >= t.min_vram_gb && (t.max_vram_gb === null || Math.max(vram, 0.1) < t.max_vram_gb))!.id;
const models = (catalog.models as unknown as CatalogModel[]).map((m) => ({
  ...m,
  vram_group: groupOf(m.min_vram_gb),
  installed: null,
  missing_files: [],
  missing_nodes: [],
}));
const tiers = catalog.tiers as unknown as HardwareTier[];
const profile = (tier: string) => ({ tier }) as HardwareProfile;
const data = (detected = '6gb') => ({ tiers, models, profile: profile(detected) });

describe('effectiveModelId (mirrors core/model_catalog.choose_model)', () => {
  it('uses the recommendation for the detected GPU', () => {
    expect(effectiveModelId('captions', { model_choices: {} }, data('6gb'))).toBe('whisper_base');
    expect(effectiveModelId('video', { model_choices: {} }, data('24gb'))).toBe('wan21_14b_fp8');
  });

  it('lets a 6 GB card pick a 48 GB model (warned, not blocked)', () => {
    expect(effectiveModelId('video', { model_choices: { video: 'wan22_14b_fp8' } }, data('6gb'))).toBe('wan22_14b_fp8');
    expect(modelTags(models.find((m) => m.id === 'wan22_14b_fp8')!, 6)).toContain('needs 24 GB');
  });

  it('takes a supported choice of the same task and ignores anything else', () => {
    const d = data('16gb');
    expect(effectiveModelId('video', { model_choices: { video: 'ltxv_2b_distilled' } }, d)).toBe('ltxv_2b_distilled');
    expect(effectiveModelId('tts', { model_choices: { tts: 'f5_tts' } }, d)).toBe('kokoro');
    expect(effectiveModelId('image', { model_choices: { image: 'kokoro' } }, d)).toBe('flux_schnell_fp8');
  });

  it('covers every catalog task', () => {
    expect([...TASK_ORDER].sort()).toEqual(Object.keys(catalog.tasks).filter((t) => t !== 'plan_llm').sort() as ModelTask[]);
  });
});

describe('groupByVram', () => {
  it('lists every model of a task under VRAM headings', () => {
    const groups = groupByVram('video', { tiers, models });
    expect(groups.map((g) => g.tier.heading)).toEqual(['≤ 6 GB', '8–12 GB', '16 GB', '24 GB']);
    expect(groups.flatMap((g) => g.models).length).toBe(models.filter((m) => m.task === 'video').length);
    expect(groups[0].models.map((m) => m.id)).toContain('wan22_5b_gguf');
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
    expect(modelTags(byId('kokoro'), 16, true)).toContain('untested on Mac');
  });

  it('formats sizes', () => {
    expect(formatGb(4.46e9)).toBe('4.5 GB');
    expect(formatGb(17.24e9)).toBe('17 GB');
  });
});

describe('Mac profile (mirrors core/model_catalog.mac_tier)', () => {
  it('uses the tier Mac overrides when the backend applied them', () => {
    const mac = { tiers, models, profile: { tier: '24gb', platform: 'mac' } as HardwareProfile };
    expect(effectiveModelId('video', {}, mac)).toBe('wan21_1_3b');
    expect(effectiveModelId('video', {}, data('24gb'))).toBe('wan21_14b_fp8');
  });
});
