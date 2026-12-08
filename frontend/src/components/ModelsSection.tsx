import { useCallback, useEffect, useState } from 'react';
import { api } from '../lib/api';
import { useIsPro } from '../store/uiStore';
import type { AppSettings, CatalogModel, ModelDownload, ModelTask, ModelsResponse } from '../types/api';
import { Button, Field, ProgressBar, Section, inputClass } from './ui';

/** Display order of the task rows. */
export const TASK_ORDER: ModelTask[] = ['video', 'image', 'tts', 'captions', 'music', 'sfx', 'upscale', 'plan_llm'];

type Draft = Pick<AppSettings, 'hardware_tier' | 'model_choices'>;

/** Tier the draft settings would use: the forced one, else the detected one. */
export function effectiveTier(draft: Draft, data: Pick<ModelsResponse, 'tiers' | 'profile'>) {
  return data.tiers.find((t) => t.id === draft.hardware_tier) ?? data.tiers.find((t) => t.id === data.profile.detected_tier) ?? data.tiers[0];
}

/** Same rule as the backend (core/model_catalog.choose_model): a supported model of that task, else the tier default. */
export function effectiveModelId(task: ModelTask, draft: Draft, data: Pick<ModelsResponse, 'tiers' | 'profile' | 'models'>): string {
  const chosen = data.models.find((m) => m.id === draft.model_choices?.[task]);
  if (chosen && chosen.task === task && chosen.supported) return chosen.id;
  return effectiveTier(draft, data).defaults[task];
}

/** Short tags shown next to a model: VRAM it needs beyond this GPU, licence limits, wiring state. */
export function modelTags(model: CatalogModel, vramGb: number | null): string[] {
  const tags: string[] = [];
  if (!model.supported) tags.push('not wired yet');
  if (vramGb && model.min_vram_gb > vramGb + 0.5) tags.push(`needs ${model.min_vram_gb} GB`);
  if (model.license.commercial === 'no') tags.push('non-commercial');
  else if (model.license.commercial === 'limited') tags.push('licence limits');
  if (model.requires_nodes?.length) tags.push(`needs ${model.requires_nodes.map((n) => n.package).join(', ')}`);
  return tags;
}

export function formatGb(bytes: number): string {
  return `${(bytes / 1e9).toFixed(bytes >= 1e10 ? 0 : 1)} GB`;
}

function missingGb(model: CatalogModel): number {
  return model.missing_files.reduce((sum, f) => sum + (f.size_gb ?? 0), 0);
}

export function ModelsSection({ draft, set }: { draft: AppSettings; set: (patch: Partial<AppSettings>) => void }) {
  const isPro = useIsPro();
  const [data, setData] = useState<ModelsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [downloads, setDownloads] = useState<ModelDownload[]>([]);

  const load = useCallback(async () => {
    try {
      const res = await api.models();
      setData(res);
      setDownloads(res.downloads);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const active = downloads.some((d) => d.status === 'queued' || d.status === 'running');
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => {
      void api.modelDownloads().then((list) => {
        setDownloads(list);
        if (!list.some((d) => d.status === 'queued' || d.status === 'running')) void load();
      });
    }, 1000);
    return () => window.clearInterval(timer);
  }, [active, load]);

  const download = async (model: CatalogModel) => {
    try {
      const started = await api.downloadModel(model.id);
      setDownloads((list) => [started, ...list.filter((d) => d.id !== started.id)]);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  if (!data) {
    return (
      <Section title="Models">
        <div className="text-[11px] text-zinc-500">{error ? `Model list unavailable: ${error}` : 'Loading models…'}</div>
      </Section>
    );
  }

  const tier = effectiveTier(draft, data);
  const vram = data.profile.vram_gb;
  const choose = (task: ModelTask, id: string) => {
    const next = { ...(draft.model_choices ?? {}) };
    if (id) next[task] = id;
    else delete next[task];
    set({ model_choices: next });
  };

  const downloadFor = (id: string) => downloads.find((d) => d.model_id === id);

  return (
    <Section title="Models" actions={<Button variant="ghost" onClick={() => void load()}>Re-check</Button>}>
      <div className="mb-2 space-y-0.5 text-[11px] text-zinc-300">
        <div>
          Your GPU: <b>{data.profile.visual_device}</b>
          {vram ? ` · ${vram} GB` : ' · memory unknown'} → <b>{tier.label}</b>
        </div>
        <div className="text-zinc-500">
          {tier.notes} Video at {draft.video_resolution ?? tier.video_resolution}.
        </div>
        {data.comfyui.missing_flags && data.comfyui.missing_flags.length > 0 && (
          <div className="text-amber-400">
            ⚠ ComfyUI is running without {data.comfyui.missing_flags.join(' ')}. Restart it with{' '}
            <code>{data.comfyui.recommended_flags.join(' ')}</code> (the launcher adds these by itself).
          </div>
        )}
        {!data.comfyui.reachable && <div className="text-zinc-500">ComfyUI is not running, so installed models can't be checked.</div>}
      </div>

      {isPro && (
        <div className="grid grid-cols-2 gap-2">
          <Field label="Hardware tier">
            <select
              className={inputClass}
              value={draft.hardware_tier ?? ''}
              onChange={(e) => set({ hardware_tier: e.target.value || null })}
            >
              <option value="">Auto (detected: {data.tiers.find((t) => t.id === data.profile.detected_tier)?.label})</option>
              {data.tiers.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label={`ComfyUI folder (for downloads) · ${data.comfyui.models_dir ?? 'not set'}`}>
            <input
              className={inputClass}
              placeholder="e.g. C:/AI/ComfyUI"
              value={draft.comfyui_dir ?? ''}
              onChange={(e) => set({ comfyui_dir: e.target.value.trim() || null })}
            />
          </Field>
        </div>
      )}

      <div className="space-y-1.5">
        {TASK_ORDER.map((task) => {
          const id = effectiveModelId(task, draft, data);
          const model = data.models.find((m) => m.id === id);
          const options = data.models.filter((m) => m.task === task);
          const dl = model ? downloadFor(model.id) : undefined;
          const running = dl && (dl.status === 'queued' || dl.status === 'running');
          const canDownload = model?.engine === 'comfyui' && model.installed === false && !running;
          return (
            <div key={task} className="rounded border border-zinc-800 p-1.5 text-[11px]" data-testid={`model-row-${task}`}>
              <div className="flex items-center gap-2">
                <span className="w-28 shrink-0 text-zinc-400">{data.tasks[task].label}</span>
                {isPro ? (
                  <select
                    className={inputClass}
                    aria-label={`${data.tasks[task].label} model`}
                    value={draft.model_choices?.[task] ?? ''}
                    onChange={(e) => choose(task, e.target.value)}
                  >
                    <option value="">Tier default ({data.models.find((m) => m.id === tier.defaults[task])?.name ?? tier.defaults[task]})</option>
                    {options.map((m) => {
                      const tags = modelTags(m, vram);
                      return (
                        <option key={m.id} value={m.id} disabled={!m.supported}>
                          {m.name} · {m.size_gb ? `${m.size_gb} GB` : 'built in'}
                          {tags.length ? ` · ${tags.join(' · ')}` : ''}
                        </option>
                      );
                    })}
                  </select>
                ) : (
                  <span className="flex-1 text-zinc-100">{model?.name ?? id}</span>
                )}
                {model && model.installed === true && <span className="shrink-0 text-emerald-400">installed</span>}
                {model && model.installed === null && model.download === 'on_first_use' && (
                  <span className="shrink-0 text-zinc-500">downloads on first use</span>
                )}
                {model && model.installed === false && model.engine === 'ollama' && (
                  <span className="shrink-0 text-amber-400">ollama pull {model.engine_model}</span>
                )}
                {canDownload && (
                  <Button variant="primary" className="shrink-0" onClick={() => void download(model)}>
                    Download ({missingGb(model).toFixed(1)} GB)
                  </Button>
                )}
              </div>
              {model && (
                <div className="mt-0.5 pl-[7.5rem] text-zinc-500">
                  {modelTags(model, vram).map((t) => (
                    <span key={t} className={t === 'non-commercial' || t.startsWith('needs') ? 'mr-2 text-amber-400' : 'mr-2'}>
                      {t}
                    </span>
                  ))}
                  {model.license.note && <span title={model.license.note}>· {model.license.name}</span>}
                  {model.missing_nodes.map((n) => (
                    <div key={n.class_type} className="text-amber-400">
                      Install the {n.package} custom node in ComfyUI ({n.url}).
                    </div>
                  ))}
                </div>
              )}
              {dl && dl.status !== 'done' && (
                <div className="mt-1 flex items-center gap-2 pl-[7.5rem]">
                  <div className="flex-1">
                    <ProgressBar value={dl.bytes_total ? dl.bytes_done / dl.bytes_total : 0} failed={dl.status === 'failed'} />
                  </div>
                  <span className="shrink-0 text-zinc-400">
                    {dl.status === 'failed' ? `failed: ${dl.error}` : dl.status === 'cancelled' ? 'cancelled' : `${formatGb(dl.bytes_done)} / ${formatGb(dl.bytes_total)}`}
                  </span>
                  {running && (
                    <Button variant="ghost" onClick={() => void api.cancelModelDownload(dl.id).then(() => api.modelDownloads().then(setDownloads))}>
                      Cancel
                    </Button>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>
      {error && <div className="mt-1 text-[11px] text-rose-400">{error}</div>}
      <div className="mt-1 text-[10px] text-zinc-500">
        Sizes and licences checked {data.checked}. Nothing downloads until you click Download. Choices apply after Save.
      </div>
    </Section>
  );
}
