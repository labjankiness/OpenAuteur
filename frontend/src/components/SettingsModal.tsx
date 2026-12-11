import { useEffect, useState } from 'react';
import { api } from '../lib/api';
import { useShowrunnerStore } from '../store/showrunnerStore';
import type { AppSettings } from '../types/api';
import type { GpuMode } from '../types/timeline';
import { Button, Field, Section, inputClass } from './ui';
import { WorkerHealth } from './WorkerHealth';
import { AiProvidersSection } from './AiProvidersSection';
import { McpSection } from './McpSection';
import { ModelsSection } from './ModelsSection';
import { UpdatesSection } from './UpdatesSection';

export function SettingsModal({ onClose }: { onClose: () => void }) {
  const hardware = useShowrunnerStore((s) => s.hardware);
  const hardwareError = useShowrunnerStore((s) => s.hardwareError);
  const loadHardware = useShowrunnerStore((s) => s.loadHardware);
  const [draft, setDraft] = useState<AppSettings | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void loadHardware(true);
  }, [loadHardware]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  useEffect(() => {
    if (!hardware || draft) return;
    // Show the devices actually in use when the saved ids don't exist on this machine
    // (e.g. the default "cuda:1" on a single-NVIDIA + AMD rig).
    const ids = new Set(hardware.compute.devices.map((d) => d.id));
    const eff = hardware.effective_gpu_config;
    setDraft({
      ...hardware.settings,
      primary_visual_device: ids.has(hardware.settings.primary_visual_device)
        ? hardware.settings.primary_visual_device
        : eff.primary_visual_device,
      secondary_audio_llm_device: ids.has(hardware.settings.secondary_audio_llm_device)
        ? hardware.settings.secondary_audio_llm_device
        : eff.secondary_audio_llm_device,
    });
  }, [hardware, draft]);

  const set = (patch: Partial<AppSettings>) => setDraft((d) => (d ? { ...d, ...patch } : d));
  const devices = hardware?.compute.devices ?? [];
  const cudaDevices = devices.filter((d) => d.id.startsWith('cuda'));
  // The audio lane can use another CUDA card or a non-NVIDIA GPU (dml:N) in mixed-vendor rigs.
  const laneDevices = devices.filter((d) => d.id.startsWith('cuda') || d.id.startsWith('dml'));

  const save = async () => {
    if (!draft) return;
    setSaving(true);
    try {
      await api.saveSettings(draft);
      await loadHardware(true);
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  const deviceSelect = (
    value: string,
    onChange: (v: string) => void,
    disabled: boolean,
    options: typeof devices,
  ) => (
    <select className={inputClass} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
      {(options.some((d) => d.id === value) ? options : [{ id: value, name: value, memory_gb: null }, ...options]).map((d) => (
        <option key={d.id} value={d.id}>
          {d.id} — {d.name}
          {d.memory_gb ? ` (${d.memory_gb} GB)` : ''}
          {d.id.startsWith('dml') && d.runtime !== 'directml' ? ' · models on CPU, encoder on GPU' : ''}
        </option>
      ))}
    </select>
  );

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={onClose}>
      <div
        className="max-h-[90vh] w-[560px] overflow-y-auto rounded-lg border border-zinc-700 bg-zinc-950 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-label="Settings"
      >
        <div className="flex items-center justify-between border-b border-zinc-800 px-3 py-2">
          <h2 className="text-sm font-semibold">Settings · Hardware</h2>
          <Button variant="ghost" onClick={onClose}>
            ✕
          </Button>
        </div>

        {hardwareError && <div className="p-3 text-xs text-rose-400">Backend unreachable: {hardwareError}</div>}

        {hardware && (
          <Section title="Detected" actions={<Button variant="ghost" onClick={() => void loadHardware(true)}>Re-scan</Button>}>
            <div className="space-y-0.5 text-[11px] text-zinc-300">
              <div>
                {hardware.platform.system} {hardware.platform.release} ({hardware.platform.machine}) · Python {hardware.platform.python}
              </div>
              <div>
                Compute backend: <b>{hardware.compute.backend}</b>
                {!hardware.compute.torch_available && ' (PyTorch not installed)'} · via {hardware.compute.source}
              </div>
              <ul className="ml-4 list-disc text-zinc-400">
                {devices.map((d) => (
                  <li key={d.id}>
                    {d.id}: {d.name}
                    {d.memory_gb ? ` · ${d.memory_gb} GB` : ''}
                  </li>
                ))}
              </ul>
              <div>
                Effective: <b>{hardware.effective_gpu_config.mode}</b> · visual {hardware.effective_gpu_config.primary_visual_device} · audio/LLM{' '}
                {hardware.effective_gpu_config.secondary_audio_llm_device}
              </div>
              {hardware.effective_gpu_config.warnings.map((w) => (
                <div key={w} className="text-amber-400">
                  ⚠ {w}
                </div>
              ))}
              <div>
                Encoders: {hardware.encoders.available.join(', ') || 'none detected'} → export uses <b>{hardware.encoders.preferred}</b>
              </div>
            </div>
          </Section>
        )}

        <WorkerHealth />

        {draft && (
          <>
            <Section title="GPU Lane Assignment">
              <Field label="Mode">
                <select className={inputClass} value={draft.gpu_mode} onChange={(e) => set({ gpu_mode: e.target.value as GpuMode })}>
                  <option value="auto">Auto (multi when a second GPU is present)</option>
                  <option value="single">Single-GPU / Unified memory (sequential + cleanup)</option>
                  <option value="multi">Dual/Multi-GPU (visual ∥ audio/LLM)</option>
                </select>
              </Field>
              <div className="grid grid-cols-2 gap-2">
                <Field label="Primary visual device">
                  {deviceSelect(draft.primary_visual_device, (v) => set({ primary_visual_device: v }), cudaDevices.length === 0, cudaDevices)}
                </Field>
                <Field label="Secondary audio/LLM device">
                  {deviceSelect(
                    draft.secondary_audio_llm_device,
                    (v) => set({ secondary_audio_llm_device: v }),
                    laneDevices.length < 2 || draft.gpu_mode === 'single',
                    laneDevices.filter((d) => d.id !== draft.primary_visual_device),
                  )}
                </Field>
              </div>
              <label className="flex items-center gap-1 text-[11px]">
                <input type="checkbox" checked={draft.mock_mode} onChange={(e) => set({ mock_mode: e.target.checked })} />
                Scheduler mock mode (no real model inference)
              </label>
            </Section>

            <Section title="Binaries">
              <Field label={`FFmpeg path · resolved: ${hardware?.binaries.ffmpeg.path ?? 'not found'} (${hardware?.binaries.ffmpeg.source ?? '—'})`}>
                <input
                  className={inputClass}
                  placeholder="Auto-detect (PATH / standard locations)"
                  value={draft.ffmpeg_path ?? ''}
                  onChange={(e) => set({ ffmpeg_path: e.target.value.trim() || null })}
                />
              </Field>
              <Field label={`Blender path · resolved: ${hardware?.binaries.blender.path ?? 'not found'} (${hardware?.binaries.blender.source ?? '—'})`}>
                <input
                  className={inputClass}
                  placeholder="Auto-detect (PATH / standard locations)"
                  value={draft.blender_path ?? ''}
                  onChange={(e) => set({ blender_path: e.target.value.trim() || null })}
                />
              </Field>
            </Section>

            {/* B10: hardware tier + model per task (Pro picks, Beginner sees the defaults). */}
            <ModelsSection draft={draft} set={set} />

            {/* Ollama URL/model live in the AI Providers section with the other Showrunner LLMs. */}
            <AiProvidersSection draft={draft} set={set} />
            <McpSection />
            <UpdatesSection draft={draft} set={set} />

            <Section title="Local Services">
              <Field label="ComfyUI URL">
                <input className={inputClass} value={draft.comfyui_url} onChange={(e) => set({ comfyui_url: e.target.value })} />
              </Field>
              <div className="grid grid-cols-2 gap-2">
                <Field label="ComfyUI video workflow (API JSON)">
                  <input
                    className={inputClass}
                    placeholder="Bundled Wan 2.1 template"
                    value={draft.comfy_video_workflow ?? ''}
                    onChange={(e) => set({ comfy_video_workflow: e.target.value.trim() || null })}
                  />
                </Field>
                <Field label="ComfyUI image workflow (API JSON)">
                  <input
                    className={inputClass}
                    placeholder="Bundled Flux template"
                    value={draft.comfy_image_workflow ?? ''}
                    onChange={(e) => set({ comfy_image_workflow: e.target.value.trim() || null })}
                  />
                </Field>
              </div>
              <Field label="Caption font file (TTF/OTF)">
                <input
                  className={inputClass}
                  placeholder="OS default"
                  value={draft.caption_font_path ?? ''}
                  onChange={(e) => set({ caption_font_path: e.target.value.trim() || null })}
                />
              </Field>
              <Field label="AudioCraft Python (music / SFX venv)">
                <input
                  className={inputClass}
                  placeholder="Backend's own Python"
                  value={draft.audiocraft_python ?? ''}
                  onChange={(e) => set({ audiocraft_python: e.target.value.trim() || null })}
                />
              </Field>
              <div className="grid grid-cols-2 gap-2">
                <Field label="MusicGen model">
                  <input
                    className={inputClass}
                    placeholder="facebook/musicgen-small"
                    value={draft.musicgen_model ?? ''}
                    onChange={(e) => set({ musicgen_model: e.target.value.trim() || null })}
                  />
                </Field>
                <Field label="AudioGen (SFX) model">
                  <input
                    className={inputClass}
                    placeholder="facebook/audiogen-medium (~6 GB)"
                    value={draft.audiogen_model ?? ''}
                    onChange={(e) => set({ audiogen_model: e.target.value.trim() || null })}
                  />
                </Field>
              </div>
            </Section>
          </>
        )}

        <div className="flex items-center justify-end gap-2 p-3">
          {error && <span className="mr-auto text-[11px] text-rose-400">{error}</span>}
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" disabled={!draft || saving} onClick={() => void save()}>
            {saving ? 'Saving…' : 'Save'}
          </Button>
        </div>
      </div>
    </div>
  );
}
