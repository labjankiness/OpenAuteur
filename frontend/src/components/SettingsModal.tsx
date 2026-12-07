import { useEffect, useState } from 'react';
import { api } from '../lib/api';
import { useShowrunnerStore } from '../store/showrunnerStore';
import type { AppSettings } from '../types/api';
import type { GpuMode } from '../types/timeline';
import { Button, Field, Section, inputClass } from './ui';

export function SettingsModal({ onClose }: { onClose: () => void }) {
  const hardware = useShowrunnerStore((s) => s.hardware);
  const hardwareError = useShowrunnerStore((s) => s.hardwareError);
  const loadHardware = useShowrunnerStore((s) => s.loadHardware);
  const [draft, setDraft] = useState<AppSettings | null>(hardware?.settings ?? null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void loadHardware(true);
  }, [loadHardware]);
  useEffect(() => {
    if (hardware && !draft) setDraft(hardware.settings);
  }, [hardware, draft]);

  const set = (patch: Partial<AppSettings>) => setDraft((d) => (d ? { ...d, ...patch } : d));
  const devices = hardware?.compute.devices ?? [];
  const cudaDevices = devices.filter((d) => d.id.startsWith('cuda'));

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

  const deviceSelect = (value: string, onChange: (v: string) => void, disabled: boolean) => (
    <select className={inputClass} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
      {(cudaDevices.length ? cudaDevices : [{ id: value, name: value, memory_gb: null }]).map((d) => (
        <option key={d.id} value={d.id}>
          {d.id} — {d.name}
          {d.memory_gb ? ` (${d.memory_gb} GB)` : ''}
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
                Encoders: {hardware.encoders.available.join(', ') || 'none detected'} → <b>{hardware.encoders.preferred}</b>
              </div>
            </div>
          </Section>
        )}

        {draft && (
          <>
            <Section title="GPU Lane Assignment">
              <Field label="Mode">
                <select className={inputClass} value={draft.gpu_mode} onChange={(e) => set({ gpu_mode: e.target.value as GpuMode })}>
                  <option value="auto">Auto (multi if 2+ CUDA GPUs)</option>
                  <option value="single">Single-GPU / Unified memory (sequential + cleanup)</option>
                  <option value="multi">Dual/Multi-GPU (visual ∥ audio/LLM)</option>
                </select>
              </Field>
              <div className="grid grid-cols-2 gap-2">
                <Field label="Primary visual device">
                  {deviceSelect(draft.primary_visual_device, (v) => set({ primary_visual_device: v }), cudaDevices.length === 0)}
                </Field>
                <Field label="Secondary audio/LLM device">
                  {deviceSelect(
                    draft.secondary_audio_llm_device,
                    (v) => set({ secondary_audio_llm_device: v }),
                    cudaDevices.length < 2 || draft.gpu_mode === 'single',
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

            <Section title="Local Services">
              <div className="grid grid-cols-2 gap-2">
                <Field label="Ollama URL">
                  <input className={inputClass} value={draft.ollama_url} onChange={(e) => set({ ollama_url: e.target.value })} />
                </Field>
                <Field label="Ollama model">
                  <input className={inputClass} value={draft.ollama_model} onChange={(e) => set({ ollama_model: e.target.value })} />
                </Field>
              </div>
              <Field label="ComfyUI URL">
                <input className={inputClass} value={draft.comfyui_url} onChange={(e) => set({ comfyui_url: e.target.value })} />
              </Field>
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
