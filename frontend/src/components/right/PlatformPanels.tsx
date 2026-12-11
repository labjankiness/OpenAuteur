import { useEffect, useState } from 'react';
import { PLATFORM_PRESETS, PRESET_LABELS, RESOLUTION_LABELS, lengthWarning, presetById } from '../../lib/presets';
import { timelineDuration } from '../../lib/timelineOps';
import { useTimelineStore } from '../../store/timelineStore';
import { useIsPro } from '../../store/uiStore';
import {
  EXPORT_RESOLUTIONS,
  type CaptionStyle,
  type Clip,
  type ExportResolution,
  type GenOverrides,
  type H264Profile,
  type PlatformPreset,
} from '../../types/timeline';
import { Field, Section, inputClass } from '../ui';

/** Number field where empty means `null` ("use the default"); commits on blur or Enter. */
function OptionalNumber({
  value,
  onChange,
  placeholder = 'default',
  min,
  max,
  step = 1,
  integer = false,
  label,
}: {
  value: number | null;
  onChange: (n: number | null) => void;
  placeholder?: string;
  min?: number;
  max?: number;
  step?: number;
  integer?: boolean;
  label: string;
}) {
  const [text, setText] = useState(value === null ? '' : String(value));
  useEffect(() => setText(value === null ? '' : String(value)), [value]);
  const commit = () => {
    if (text.trim() === '') return onChange(null);
    let n = Number(text);
    if (!Number.isFinite(n)) return setText(value === null ? '' : String(value));
    if (integer) n = Math.round(n);
    if (min !== undefined) n = Math.max(min, n);
    if (max !== undefined) n = Math.min(max, n);
    onChange(n);
    setText(String(n));
  };
  return (
    <input
      type="number"
      aria-label={label}
      className={inputClass}
      value={text}
      placeholder={placeholder}
      min={min}
      max={max}
      step={step}
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === 'Enter') commit();
      }}
    />
  );
}

/** Project → platform preset, quality and (Pro) every export setting. */
export function PlatformSection() {
  const pro = useIsPro();
  const timeline = useTimelineStore((s) => s.timeline);
  const { setPlatformPreset, updateExportSettings, setCaptionStyle } = useTimelineStore.getState();
  const es = timeline.export_settings;
  const preset = presetById(timeline.platform_preset);
  const resolutions: readonly ExportResolution[] = pro ? EXPORT_RESOLUTIONS : (preset?.resolutions ?? ['1080p']);
  const warning = lengthWarning(timeline, timelineDuration(timeline));

  return (
    <Section title="Platform & export">
      <Field label="Made for">
        <select
          className={inputClass}
          value={timeline.platform_preset}
          onChange={(e) => setPlatformPreset(e.target.value as PlatformPreset, es.resolution)}
        >
          {PLATFORM_PRESETS.map((p) => (
            <option key={p.id} value={p.id}>
              {p.label}
            </option>
          ))}
          <option value="custom">{PRESET_LABELS.custom}</option>
        </select>
      </Field>
      {preset && <div className="mb-2 text-[11px] text-zinc-500">{preset.description}</div>}
      {resolutions.length > 1 && (
        <Field label="Quality">
          <select
            className={inputClass}
            value={es.resolution}
            onChange={(e) => updateExportSettings({ resolution: e.target.value as ExportResolution })}
          >
            {resolutions.map((r) => (
              <option key={r} value={r}>
                {RESOLUTION_LABELS[r]}
              </option>
            ))}
          </select>
        </Field>
      )}
      {warning && <div className="mb-2 text-[11px] text-amber-400">⚠ {warning}</div>}
      {!pro && (
        <div className="text-[11px] text-zinc-500">
          {timeline.aspect_ratio} · H.264 · loudness {es.loudness_lufs ?? 'off'} LUFS · thumbnail {es.thumbnail_width}×{es.thumbnail_height}
        </div>
      )}
      {pro && (
        <div data-testid="export-settings">
          <Field label="Captions">
            <select className={inputClass} value={timeline.caption_style} onChange={(e) => setCaptionStyle(e.target.value as CaptionStyle)}>
              <option value="standard">Standard (boxed, near the bottom)</option>
              <option value="bold_centered">Bold centred (short-form safe zone)</option>
            </select>
          </Field>
          <div className="grid grid-cols-2 gap-2">
            <Field label="H.264 profile">
              <select
                className={inputClass}
                value={es.h264_profile}
                onChange={(e) => updateExportSettings({ h264_profile: e.target.value as H264Profile })}
              >
                {(['high', 'main', 'baseline'] as const).map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Video kbps (empty = quality)">
              <OptionalNumber
                label="Video bitrate"
                value={es.video_bitrate_kbps}
                min={500}
                max={200000}
                step={500}
                integer
                placeholder="constant quality"
                onChange={(n) => updateExportSettings({ video_bitrate_kbps: n })}
              />
            </Field>
            <Field label="Audio kbps">
              <select
                className={inputClass}
                value={es.audio_bitrate_kbps}
                onChange={(e) => updateExportSettings({ audio_bitrate_kbps: Number(e.target.value) })}
              >
                {[128, 160, 192, 256, 320].map((k) => (
                  <option key={k} value={k}>
                    {k}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Sample rate">
              <select
                className={inputClass}
                value={es.audio_sample_rate}
                onChange={(e) => updateExportSettings({ audio_sample_rate: Number(e.target.value) as 44100 | 48000 })}
              >
                <option value={48000}>48 kHz</option>
                <option value={44100}>44.1 kHz</option>
              </select>
            </Field>
            <Field label="Loudness LUFS (empty = off)">
              <OptionalNumber
                label="Loudness target"
                value={es.loudness_lufs}
                min={-30}
                max={-5}
                step={0.5}
                placeholder="off"
                onChange={(n) => updateExportSettings({ loudness_lufs: n })}
              />
            </Field>
            <Field label="True peak dB">
              <OptionalNumber
                label="True peak"
                value={es.true_peak_db}
                min={-9}
                max={0}
                step={0.5}
                onChange={(n) => updateExportSettings({ true_peak_db: n ?? -1 })}
              />
            </Field>
            <Field label="Max length s (empty = any)">
              <OptionalNumber
                label="Max length"
                value={es.max_duration_sec}
                min={1}
                placeholder="any"
                onChange={(n) => updateExportSettings({ max_duration_sec: n })}
              />
            </Field>
            <Field label="Thumbnail W×H">
              <div className="flex gap-1">
                <OptionalNumber
                  label="Thumbnail width"
                  value={es.thumbnail_width}
                  min={64}
                  max={7680}
                  integer
                  onChange={(n) => updateExportSettings({ thumbnail_width: n ?? 1280 })}
                />
                <OptionalNumber
                  label="Thumbnail height"
                  value={es.thumbnail_height}
                  min={64}
                  max={7680}
                  integer
                  onChange={(n) => updateExportSettings({ thumbnail_height: n ?? 720 })}
                />
              </div>
            </Field>
          </div>
          <div className="text-[10px] text-zinc-500">
            Encoder is picked for your GPU (NVENC / AMF / QSV / VideoToolbox, else x264). Workflow paths and device lanes are in
            Settings.
          </div>
        </div>
      )}
    </Section>
  );
}

const NO_OVERRIDES: GenOverrides = { model: null, seed: null, steps: null, cfg: null };

/** Pro: per-clip model / seed / steps / CFG for AI clips (null = the workflow's own value). */
export function GenOverridesSection({ clip, locked }: { clip: Clip; locked: boolean }) {
  const o = clip.gen_overrides ?? NO_OVERRIDES;
  const set = (patch: Partial<GenOverrides>) => {
    const next = { ...o, ...patch };
    const empty = Object.values(next).every((v) => v === null);
    useTimelineStore.getState().updateClip(clip.id, { gen_overrides: empty ? null : next });
  };
  return (
    <Section title="Generation overrides">
      <fieldset disabled={locked} className="contents">
        <Field label="Model file (empty = workflow default)">
          <input
            className={inputClass}
            value={o.model ?? ''}
            placeholder="e.g. wan2.1_t2v_14B_fp8.safetensors"
            onChange={(e) => set({ model: e.target.value.trim() || null })}
          />
        </Field>
        <div className="grid grid-cols-3 gap-2">
          <Field label="Seed">
            <OptionalNumber label="Seed" value={o.seed} min={0} integer placeholder="random" onChange={(n) => set({ seed: n })} />
          </Field>
          <Field label="Steps">
            <OptionalNumber label="Steps" value={o.steps} min={1} max={200} integer onChange={(n) => set({ steps: n })} />
          </Field>
          <Field label="CFG">
            <OptionalNumber label="CFG" value={o.cfg} min={0} max={30} step={0.5} onChange={(n) => set({ cfg: n })} />
          </Field>
        </div>
        <div className="text-[10px] text-zinc-500">Saved with the project and used on the next generation. The model file must be installed in ComfyUI, otherwise the clip fails. Once any override is set, the seed a render used is kept here so you can reproduce the result; clear it for a new random one.</div>
      </fieldset>
    </Section>
  );
}
