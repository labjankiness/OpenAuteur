import { describe, expect, it } from 'vitest';
import type { AppSettings, LicenceCheck } from '../types/api';
import type { ProductionPlan } from '../types/plan';
import { licenceKey, licenceWarning, planForAction, settingsForAction } from './licence';

const check = (over: Partial<LicenceCheck> = {}): LicenceCheck => ({
  platform_preset: 'youtube',
  monetisable: true,
  video_preset: 'fast',
  warn: true,
  offending: [
    {
      task: 'video',
      model_id: 'wan21_1_3b',
      name: 'Wan 2.1 T2V 1.3B',
      part: 'CausVid LoRA',
      licence: 'CC BY-NC-SA 4.0 (CausVid LoRA)',
      note: null,
      url: null,
      via_preset: 'fast',
      alternatives: [
        { model_id: 'ltxv_2b_distilled', name: 'LTX-Video 2B distilled', commercial: 'limited', licence: 'LTXV', note: 'Free below US$10M revenue.', verified: false },
        { model_id: 'wan22_5b', name: 'Wan 2.2 TI2V 5B', commercial: 'yes', licence: 'Apache-2.0', verified: false },
      ],
    },
    { task: 'music', model_id: 'musicgen_small', name: 'MusicGen small', part: null, licence: 'CC BY-NC 4.0', note: null, url: null, via_preset: null, alternatives: [] },
  ],
  actions: [
    { kind: 'video_preset', value: 'quality', task: 'video', model_id: 'wan21_1_3b', label: 'Switch to the quality preset' },
    { kind: 'model_choice', value: 'ltxv_2b_distilled', task: 'video', model_id: 'ltxv_2b_distilled', commercial: 'limited', label: 'Use LTX' },
    { kind: 'clear_music', value: '', task: 'music', model_id: 'musicgen_small', label: 'Render without music' },
  ],
  ...over,
});

const plan = (over: Partial<ProductionPlan> = {}) =>
  ({
    plan_id: 'p',
    platform_preset: 'youtube',
    audio: { voice: 'af_heart', music_prompt: 'calm piano', generate_captions: true },
    scenes: [{ id: 's1', order: 1, duration_sec: 4, visual_prompt: 'x', camera: '', narration: 'Hi', requires_3d: false, requires_sim: false, sfx: [] }],
    ...over,
  }) as unknown as ProductionPlan;

describe('licenceWarning', () => {
  it('names every offending model and suggests the quality preset and a fast commercial model', () => {
    const w = licenceWarning(check())!;
    expect(w.models).toHaveLength(2);
    expect(w.models[0]).toContain('Wan 2.1 T2V 1.3B');
    expect(w.models[0]).toContain('CausVid LoRA');
    expect(w.models[1]).toContain('MusicGen small');
    expect(w.suggestion).toContain('quality preset');
    expect(w.suggestion).toContain('LTX-Video 2B distilled');
    expect(w.suggestion).toContain('Free below US$10M revenue.');
  });

  it('says nothing when the check did not warn (non-monetised platform or all commercial)', () => {
    expect(licenceWarning(null)).toBeNull();
    expect(licenceWarning(check({ warn: false }))).toBeNull();
    expect(licenceWarning(check({ offending: [] }))).toBeNull();
  });
});

describe('licence actions', () => {
  const settings = { video_preset: 'fast', model_choices: { tts: 'kokoro' } } as unknown as AppSettings;
  const [preset, model, music] = check().actions;

  it('switches the preset or the model choice without touching anything else', () => {
    expect(settingsForAction(preset, settings)).toMatchObject({ video_preset: 'quality', model_choices: { tts: 'kokoro' } });
    expect(settingsForAction(model, settings)).toMatchObject({ video_preset: 'fast', model_choices: { tts: 'kokoro', video: 'ltxv_2b_distilled' } });
    expect(settingsForAction(music, settings)).toBeNull();
    expect(settings.video_preset).toBe('fast'); // input is not mutated
  });

  it('clears the music prompt only for the clear_music action', () => {
    expect(planForAction(music, plan())!.audio.music_prompt).toBe('');
    expect(planForAction(preset, plan())).toBeNull();
  });
});

describe('licenceKey', () => {
  it('changes with what the licence depends on, not with edited prompts', () => {
    const base = licenceKey(plan());
    expect(licenceKey(plan({ platform_preset: 'tiktok' }))).not.toBe(base);
    expect(licenceKey(plan({ audio: { voice: 'x', music_prompt: '', generate_captions: true } }))).not.toBe(base);
    expect(licenceKey(plan({ audio: { voice: 'x', music_prompt: 'other tune', generate_captions: false } }))).toBe(base);
  });
});
