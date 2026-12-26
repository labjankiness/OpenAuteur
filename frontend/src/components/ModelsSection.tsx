import { useCallback, useEffect, useState } from 'react';
import { api } from '../lib/api';
import { useShowrunnerStore } from '../store/showrunnerStore';
import type { AppSettings, CatalogModel, ModelDownload, ModelTask, ModelsResponse } from '../types/api';
import { Button, Field, ProgressBar, Section, inputClass } from './ui';

/** Display order of the task rows. */
export const TASK_ORDER: ModelTask[] = ['video', 'image', 'tts', 'captions', 'music', 'sfx', 'upscale']; // chat (plan_llm) is picked in ChatModelPicker (A11)

type Draft = Pick<AppSettings, 'model_choices'>;
type Data = Pick<ModelsResponse, 'tiers' | 'profile' | 'models'>;

/** VRAM group recommended for this GPU (supplies the defaults; any model can still be picked). */
export function recommendedTier(data: Pick<ModelsResponse, 'tiers' | 'profile'>) {
  const tier = data.tiers.find((t) => t.id === data.profile.tier) ?? data.tiers[0];
  // Apple Silicon: the backend applied the tier's Mac overrides (core/model_catalog.mac_tier); show the same.
  if (data.profile.platform !== 'mac' || !tier.mac) return tier;
  return {
    ...tier,
    defaults: { ...tier.defaults, ...tier.mac.defaults },
    video_resolution: tier.mac.video_resolution ?? tier.video_resolution,
    comfyui_flags: tier.mac.comfyui_flags ?? tier.comfyui_flags,
    notes: tier.mac.notes ?? tier.notes,
  };
}

/** Same rule as the backend (core/model_catalog.choose_model): a wired model of that task, else the recommendation. */
export function effectiveModelId(task: ModelTask, draft: Draft, data: Data): string {
  const chosen = data.models.find((m) => m.id === draft.model_choices?.[task]);
  if (chosen && chosen.task === task && chosen.supported) return chosen.id;
  return recommendedTier(data).defaults[task];
}

/** A task's models under their VRAM headings (≤ 6 GB … 48 GB +), in catalog order; empty groups dropped. */
export function groupByVram(task: ModelTask, data: Pick<ModelsResponse, 'tiers' | 'models'>) {
  return data.tiers
    .map((tier) => ({ tier, models: data.models.filter((m) => m.task === task && m.vram_group === tier.id) }))
    .filter((g) => g.models.length > 0);
}

/** Short tags shown next to a model: VRAM it needs beyond this GPU, licence limits, wiring state, Mac. */
export function modelTags(model: CatalogModel, vramGb: number | null, isMac = false): string[] {
  const tags: string[] = [];
  if (!model.supported) tags.push('not wired yet');
  if (vramGb && model.min_vram_gb > vramGb + 0.5) tags.push(`needs ${model.min_vram_gb} GB`);
  if (model.license.commercial === 'no') tags.push('non-commercial');
  else if (model.license.commercial === 'limited') tags.push('licence limits');
  else if (model.license.commercial === 'unknown') tags.push('check licence');
  if (model.requires_nodes?.length) tags.push(`needs ${model.requires_nodes.map((n) => n.package).join(', ')}`);
  if (model.custom) tags.push('added by you');
  if (isMac) tags.push('untested on Mac');
  return tags;
}

export function formatGb(bytes: number): string {
  return `${(bytes / 1e9).toFixed(bytes >= 1e10 ? 0 : 1)} GB`;
}

const WARN_TAGS = new Set(['non-commercial', 'check licence']);

function missingGb(model: CatalogModel): number {
  return model.missing_files.reduce((sum, f) => sum + (f.size_gb ?? 0), 0);
}

function AddFromHuggingFace({
  data,
  onAdded,
}: {
  data: ModelsResponse;
  onAdded: (custom: NonNullable<AppSettings['custom_models']>) => void;
}) {
  const [task, setTask] = useState<'video' | 'image'>('video');
  const bases = data.custom_bases.filter((b) => b.task === task);
  const [base, setBase] = useState('');
  const [repo, setRepo] = useState('');
  const [file, setFile] = useState('');
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const chosenBase = bases.find((b) => b.id === base) ?? bases[0];

  const add = async () => {
    if (!chosenBase) return;
    setBusy(true);
    try {
      const res = await api.addCustomModel({ task, base: chosenBase.id, repo: repo.trim(), file: file.trim(), name: name.trim() || undefined });
      onAdded(res.custom_models);
      setRepo('');
      setFile('');
      setName('');
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <details className="mt-2 rounded border border-zinc-800 p-1.5 text-[11px]">
      <summary className="cursor-pointer text-zinc-300">Add a model from Hugging Face (e.g. a GGUF)</summary>
      <div className="mt-1.5 grid grid-cols-2 gap-2">
        <Field label="Task">
          <select className={inputClass} value={task} onChange={(e) => { setTask(e.target.value as 'video' | 'image'); setBase(''); }}>
            <option value="video">Video</option>
            <option value="image">Image & thumbnail</option>
          </select>
        </Field>
        <Field label="Runs on the workflow of">
          <select className={inputClass} value={chosenBase?.id ?? ''} onChange={(e) => setBase(e.target.value)}>
            {bases.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name} ({b.accepts.join(' / ')})
              </option>
            ))}
          </select>
        </Field>
        <Field label="Hugging Face repo">
          <input className={inputClass} placeholder="city96/Wan2.1-T2V-14B-gguf" value={repo} onChange={(e) => setRepo(e.target.value)} />
        </Field>
        <Field label="File in the repo">
          <input className={inputClass} placeholder="wan2.1-t2v-14b-Q3_K_S.gguf" value={file} onChange={(e) => setFile(e.target.value)} />
        </Field>
        <Field label="Name (optional)">
          <input className={inputClass} value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <div className="flex items-end pb-2">
          <Button variant="subtle" disabled={busy || !repo.trim() || !file.trim() || !chosenBase} onClick={() => void add()}>
            {busy ? 'Checking…' : 'Add to the list'}
          </Button>
        </div>
      </div>
      <div className="text-zinc-500">
        Only the file size is read now. The file replaces {chosenBase ? <code>{chosenBase.main_file}</code> : 'the main model'} in that workflow
        and downloads when you click Download. GGUF files need the ComfyUI-GGUF custom node.
      </div>
      {error && <div className="text-rose-400">{error}</div>}
    </details>
  );
}

export function ModelsSection({ draft, set }: { draft: AppSettings; set: (patch: Partial<AppSettings>) => void }) {
  const isMac = useShowrunnerStore((s) => s.hardware?.platform.system === 'Darwin');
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

  const tier = recommendedTier(data);
  const vram = data.profile.vram_gb;
  const choose = (task: ModelTask, id: string) => {
    const next = { ...(draft.model_choices ?? {}) };
    if (id) next[task] = id;
    else delete next[task];
    set({ model_choices: next });
  };
  // Added models are saved by the API right away; keep the draft in step so Save doesn't drop them.
  const customAdded = (custom: NonNullable<AppSettings['custom_models']>) => {
    set({ custom_models: custom });
    void load();
  };
  const removeCustom = async (id: string) => {
    const res = await api.removeCustomModel(id);
    set({ custom_models: res.custom_models, model_choices: res.model_choices });
    void load();
  };

  const downloadFor = (id: string) => downloads.find((d) => d.model_id === id);

  return (
    <Section title="Models" actions={<Button variant="ghost" onClick={() => void load()}>Re-check</Button>}>
      <div className="mb-2 space-y-0.5 text-[11px] text-zinc-300">
        <div>
          Your GPU: <b>{data.profile.visual_device}</b>
          {vram ? ` · ${vram} GB` : ' · memory unknown'} → recommended: <b>{tier.heading}</b> models
        </div>
        <div className="text-zinc-500">
          Any model can be picked; ones above your GPU are marked and may be slow or fail. {tier.notes} Video at{' '}
          {draft.video_resolution ?? tier.video_resolution}.
        </div>
        {isMac && <div className="text-amber-400">⚠ macOS: these models have not been tested on a Mac yet.</div>}
        {data.comfyui.missing_flags && data.comfyui.missing_flags.length > 0 && (
          <div className="text-amber-400">
            ⚠ ComfyUI is running without {data.comfyui.missing_flags.join(' ')}. Restart it with{' '}
            <code>{data.comfyui.recommended_flags.join(' ')}</code> (the launcher adds these by itself).
          </div>
        )}
        {!data.comfyui.reachable && <div className="text-zinc-500">ComfyUI is not running, so installed models can't be checked.</div>}
      </div>

      <Field label="Video speed">
        <select
          className={inputClass}
          value={draft.video_preset ?? 'quality'}
          onChange={(e) => set({ video_preset: e.target.value as 'fast' | 'quality' })}
          aria-label="Video speed"
        >
          <option value="quality">Quality · about 30 steps · safe to monetise (default)</option>
          <option value="fast">Fast · about 8 steps with CausVid · not for monetised videos</option>
        </select>
        <div className={`mt-0.5 text-[10px] ${draft.video_preset === 'fast' ? 'text-amber-300' : 'text-zinc-500'}`} data-testid="video-speed-note">
          {draft.video_preset === 'fast'
            ? '* Fast uses the CausVid LoRA (CC BY-NC-SA 4.0, non-commercial): do not use videos made with it on monetised channels. Needs the LoRA from the starter pack; without it, Quality runs.'
            : 'Quality uses only commercially licensed weights. Fast (CausVid) is about 4x quicker but non-commercial: fine for tests and personal videos, not for monetised ones.'}
        </div>
      </Field>

      <Field label={`ComfyUI folder (where downloads go) · ${data.comfyui.models_dir ?? 'not set'}`}>
        <input
          className={inputClass}
          placeholder="e.g. C:/AI/ComfyUI"
          value={draft.comfyui_dir ?? ''}
          onChange={(e) => set({ comfyui_dir: e.target.value.trim() || null })}
        />
      </Field>

      <div className="space-y-1.5">
        {TASK_ORDER.map((task) => {
          const id = effectiveModelId(task, draft, data);
          const model = data.models.find((m) => m.id === id);
          const dl = model ? downloadFor(model.id) : undefined;
          const running = dl && (dl.status === 'queued' || dl.status === 'running');
          const canDownload = model?.engine === 'comfyui' && model.installed === false && !running;
          const recommended = data.models.find((m) => m.id === tier.defaults[task]);
          return (
            <div key={task} className="rounded border border-zinc-800 p-1.5 text-[11px]" data-testid={`model-row-${task}`}>
              <div className="flex items-center gap-2">
                <span className="w-28 shrink-0 text-zinc-400">{data.tasks[task].label}</span>
                <select
                  className={inputClass}
                  aria-label={`${data.tasks[task].label} model`}
                  value={draft.model_choices?.[task] ?? ''}
                  onChange={(e) => choose(task, e.target.value)}
                >
                  <option value="">★ Recommended for your GPU ({recommended?.name ?? tier.defaults[task]})</option>
                  {groupByVram(task, data).map(({ tier: group, models }) => (
                    <optgroup key={group.id} label={group.heading}>
                      {models.map((m) => {
                        const tags = modelTags(m, vram);
                        return (
                          <option key={m.id} value={m.id} disabled={!m.supported}>
                            {m.id === recommended?.id ? '★ ' : ''}
                            {m.name} · {m.size_gb ? `${m.size_gb} GB` : 'built in'}
                            {tags.length ? ` · ${tags.join(' · ')}` : ''}
                          </option>
                        );
                      })}
                    </optgroup>
                  ))}
                </select>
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
                  {modelTags(model, vram, isMac).map((t) => (
                    <span key={t} className={WARN_TAGS.has(t) || t.startsWith('needs') ? 'mr-2 text-amber-400' : 'mr-2'}>
                      {t}
                    </span>
                  ))}
                  {model.license.note && <span title={model.license.note}>· {model.license.name}</span>}
                  {model.custom && (
                    <Button variant="ghost" className="ml-2" onClick={() => void removeCustom(model.id)}>
                      Remove from list
                    </Button>
                  )}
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
      <AddFromHuggingFace data={data} onAdded={customAdded} />
      {error && <div className="mt-1 text-[11px] text-rose-400">{error}</div>}
      <div className="mt-1 text-[10px] text-zinc-500">
        Sizes and licences checked {data.checked}. Nothing downloads until you click Download. Choices apply after Save.
      </div>
    </Section>
  );
}
