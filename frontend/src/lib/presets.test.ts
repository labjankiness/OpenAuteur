import { describe, expect, it } from 'vitest';
import sharedPresets from '../../../shared/platform_presets.json';
import sharedExample from '../../../shared/timeline_schema.json';
import { DEFAULT_EXPORT_SETTINGS, SCHEMA_VERSION, type Timeline } from '../types/timeline';
import { PLATFORM_PRESETS, applyPreset, lengthWarning, presetById } from './presets';
import { createEmptyTimeline, withContractDefaults } from './timelineOps';

describe('platform presets (contract v1.4.0)', () => {
  it('match shared/platform_presets.json exactly', () => {
    expect(sharedPresets.schema_version).toBe(SCHEMA_VERSION);
    expect(JSON.parse(JSON.stringify(PLATFORM_PRESETS))).toEqual(sharedPresets.presets);
  });

  it('default export settings match the shared timeline example', () => {
    expect(sharedExample.export_settings).toEqual(DEFAULT_EXPORT_SETTINGS);
    expect(Object.keys(createEmptyTimeline()).sort()).toEqual(Object.keys(sharedExample).sort());
  });

  it('a preset sets frame, target length, caption style and export settings', () => {
    const tl = applyPreset(createEmptyTimeline('p'), 'tiktok');
    expect(tl.platform_preset).toBe('tiktok');
    expect(tl.aspect_ratio).toBe('9:16');
    expect(tl.caption_style).toBe('bold_centered');
    expect(tl.target_duration_sec).toBe(30);
    expect(tl.export_settings.max_duration_sec).toBe(180);
    expect([tl.export_settings.thumbnail_width, tl.export_settings.thumbnail_height]).toEqual([1080, 1920]);
  });

  it('YouTube offers 4K; vertical presets ignore resolutions they do not offer', () => {
    expect(applyPreset(createEmptyTimeline('p'), 'youtube', '2160p').export_settings.resolution).toBe('2160p');
    expect(applyPreset(createEmptyTimeline('p'), 'youtube_shorts', '2160p').export_settings.resolution).toBe('1080p');
    expect(presetById('youtube')?.export_settings.thumbnail_width).toBe(1280);
  });

  it('custom keeps hand-picked settings', () => {
    const tuned = { ...createEmptyTimeline('p'), export_settings: { ...DEFAULT_EXPORT_SETTINGS, h264_profile: 'main' as const } };
    const tl = applyPreset(applyPreset(tuned, 'youtube'), 'custom');
    expect(tl.platform_preset).toBe('custom');
    expect(tl.aspect_ratio).toBe('16:9');
    expect(applyPreset(tuned, 'custom').export_settings.h264_profile).toBe('main');
  });

  it('warns when the video is longer than the platform allows', () => {
    const tl = applyPreset(createEmptyTimeline('p'), 'youtube_shorts');
    expect(lengthWarning(tl, 60)).toBeNull();
    expect(lengthWarning(tl, 200)).toContain('YouTube Shorts allows (180 s)');
    expect(lengthWarning(applyPreset(tl, 'youtube'), 5000)).toBeNull();
  });

  it('older timelines get the v1.4.0 defaults', () => {
    const old = { ...createEmptyTimeline('p') } as Partial<Timeline>;
    delete old.export_settings;
    delete old.platform_preset;
    delete old.caption_style;
    delete old.target_duration_sec;
    const tl = withContractDefaults(old as Timeline);
    expect(tl.platform_preset).toBe('custom');
    expect(tl.caption_style).toBe('standard');
    expect(tl.target_duration_sec).toBeNull();
    expect(tl.export_settings).toEqual(DEFAULT_EXPORT_SETTINGS);
    const current = createEmptyTimeline('q');
    expect(withContractDefaults(current)).toBe(current);
  });
});
