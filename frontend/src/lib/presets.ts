/**
 * Platform presets (contract v1.4.0). Mirror of `shared/platform_presets.json` and
 * `backend/models/presets.py`; `presets.test.ts` fails if this table drifts from the shared file.
 */
import {
  DEFAULT_EXPORT_SETTINGS,
  type AspectRatio,
  type CaptionStyle,
  type ExportResolution,
  type ExportSettings,
  type PlatformPreset,
  type Timeline,
} from '../types/timeline';

export interface PresetDef {
  id: Exclude<PlatformPreset, 'custom'>;
  label: string;
  description: string;
  aspect_ratio: AspectRatio;
  target_duration_sec: number;
  caption_style: CaptionStyle;
  /** Resolutions offered for this platform (first = default). */
  resolutions: ExportResolution[];
  export_settings: ExportSettings;
}

const VERTICAL_NOTE =
  "Vertical 9:16, best under 60 s (up to 3 min), bold centred captions kept clear of the app's buttons.";

const vertical = (id: PresetDef['id'], label: string): PresetDef => ({
  id,
  label,
  description: VERTICAL_NOTE,
  aspect_ratio: '9:16',
  target_duration_sec: 30,
  caption_style: 'bold_centered',
  resolutions: ['1080p'],
  export_settings: { ...DEFAULT_EXPORT_SETTINGS, max_duration_sec: 180, thumbnail_width: 1080, thumbnail_height: 1920 },
});

export const PLATFORM_PRESETS: readonly PresetDef[] = [
  {
    id: 'youtube',
    label: 'YouTube',
    description: 'Landscape 16:9 video of any length, 1080p or 4K, with a 1280×720 thumbnail.',
    aspect_ratio: '16:9',
    target_duration_sec: 60,
    caption_style: 'standard',
    resolutions: ['1080p', '2160p'],
    export_settings: { ...DEFAULT_EXPORT_SETTINGS },
  },
  vertical('youtube_shorts', 'YouTube Shorts'),
  vertical('tiktok', 'TikTok'),
  vertical('instagram_reels', 'Instagram Reels'),
];

export const PRESET_LABELS: Record<PlatformPreset, string> = {
  custom: 'Custom',
  youtube: 'YouTube',
  youtube_shorts: 'YouTube Shorts',
  tiktok: 'TikTok',
  instagram_reels: 'Instagram Reels',
};

export const RESOLUTION_LABELS: Record<ExportResolution, string> = {
  '720p': '720p',
  '1080p': '1080p (Full HD)',
  '1440p': '1440p (2K)',
  '2160p': '2160p (4K)',
};

export function presetById(id: PlatformPreset): PresetDef | undefined {
  return PLATFORM_PRESETS.find((p) => p.id === id);
}

/** Set the preset's frame, target length, caption style and export settings. `custom` keeps the current ones. */
export function applyPreset(tl: Timeline, id: PlatformPreset, resolution?: ExportResolution): Timeline {
  const preset = presetById(id);
  if (!preset) return { ...tl, platform_preset: 'custom' };
  const res = resolution && preset.resolutions.includes(resolution) ? resolution : preset.export_settings.resolution;
  return {
    ...tl,
    platform_preset: id,
    aspect_ratio: preset.aspect_ratio,
    target_duration_sec: preset.target_duration_sec,
    caption_style: preset.caption_style,
    export_settings: { ...preset.export_settings, resolution: res },
  };
}

/** "Too long" message when the timeline is longer than the platform allows, else null. */
export function lengthWarning(tl: Timeline, duration: number): string | null {
  const max = tl.export_settings?.max_duration_sec;
  if (!max || duration <= max + 0.05) return null;
  return `${Math.round(duration)} s is longer than ${PRESET_LABELS[tl.platform_preset]} allows (${Math.round(max)} s)`;
}
