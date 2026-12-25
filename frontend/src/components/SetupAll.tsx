import { useCallback, useEffect, useState } from 'react';
import { api } from '../lib/api';
import { neededSteps, setupConfirmText, totalGb, type SetupStep, type StepId } from '../lib/setupAll';
import { Button } from './ui';

type StepState = 'todo' | 'running' | 'done' | 'failed';
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const MARK: Record<StepState, string> = { todo: '·', running: '…', done: '✓', failed: '✕' };

/** One confirmed click that installs everything for real renders, step by step (packages, ComfyUI, models, chat model, voice weights). */
export function SetupAll({ onChanged }: { onChanged: () => void }) {
  const [steps, setSteps] = useState<SetupStep[] | null>(null);
  const [folder, setFolder] = useState<string | null>(null);
  const [state, setState] = useState<Record<string, StepState>>({});
  const [detail, setDetail] = useState<string>('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const [packages, comfy, pack, audio, ffmpeg] = await Promise.all([
      api.packagesStatus().catch(() => null),
      api.comfyuiStatus().catch(() => null),
      api.starterPack().catch(() => null),
      api.audioModelsStatus().catch(() => null),
      api.ffmpegStatus().catch(() => null),
    ]);
    setFolder(comfy?.configured_folder ?? comfy?.default_folder ?? null);
    setSteps(neededSteps({ packages, comfy, pack, audioModelsDone: audio?.state === 'done', ffmpeg }));
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  const mark = (id: StepId, s: StepState) => setState((old) => ({ ...old, [id]: s }));

  const waitJob = async (poll: () => Promise<{ status: string; error: string | null; step_label?: string; step?: number; steps_total?: number }>) => {
    for (;;) {
      await sleep(2000);
      const j = await poll();
      if (j.status === 'running') {
        setDetail(`${j.step_label ?? ''}${j.steps_total ? ` (${j.step}/${j.steps_total})` : ''}`);
        continue;
      }
      if (j.status !== 'done') throw new Error(j.error ?? `stopped (${j.status})`);
      return;
    }
  };

  const run = async (id: StepId) => {
    if (id === 'ffmpeg') {
      await api.installFfmpeg();
      await waitJob(() => api.ffmpegInstallProgress(Number.MAX_SAFE_INTEGER));
    } else if (id === 'packages') {
      const s = await api.packagesStatus();
      await api.installPackages(s.torch_index);
      await waitJob(() => api.packagesInstallProgress(Number.MAX_SAFE_INTEGER));
    } else if (id === 'comfyui') {
      const s = await api.comfyuiStatus();
      await api.installComfyui({ folder: s.configured_folder ?? s.default_folder, torch_index: s.torch_index });
      await waitJob(() => api.comfyuiInstallProgress(Number.MAX_SAFE_INTEGER));
    } else if (id === 'models') {
      const res = await api.downloadStarterPack({ include_causvid: false, set_quality_preset: true });
      for (;;) {
        await sleep(2000);
        const d = (await api.modelDownloads()).find((x) => x.id === res.download.id);
        if (!d) continue;
        const pct = d.bytes_total ? Math.round((100 * d.bytes_done) / d.bytes_total) : 0;
        setDetail(`${d.name}: ${pct}%`);
        if (d.status === 'done') return;
        if (d.status === 'failed' || d.status === 'cancelled') throw new Error(d.error ?? d.status);
      }
    } else if (id === 'chat') {
      const pack = await api.starterPack();
      const chat = pack.items.find((i) => i.kind === 'ollama' && i.installed === false);
      if (!chat?.ollama_tag) return;
      const last = await api.pullOllamaModel(chat.ollama_tag, (p) => setDetail(`${chat.name}: ${p.status ?? ''}${p.percent != null ? ` ${p.percent}%` : ''}`));
      if (last.error) throw new Error(`${last.error} (is Ollama installed and running? https://ollama.com)`);
    } else {
      await api.prefetchAudioModels();
      for (;;) {
        await sleep(2000);
        const a = await api.audioModelsStatus();
        if (a.state === 'running') continue;
        if (a.state === 'failed') throw new Error(Object.values(a.errors).join('; ') || 'failed');
        return;
      }
    }
  };

  const start = async () => {
    if (!steps?.length || !window.confirm(setupConfirmText(steps, folder))) return;
    setBusy(true);
    setError(null);
    setState({});
    for (const step of steps) {
      mark(step.id, 'running');
      try {
        await run(step.id);
        mark(step.id, 'done');
        onChanged();
      } catch (e) {
        mark(step.id, 'failed');
        setError(`${step.label}: ${e instanceof Error ? e.message : String(e)}. Press the button again to continue; finished steps are skipped.`);
        setBusy(false);
        return;
      }
    }
    setDetail('');
    setBusy(false);
    await load();
    onChanged();
  };

  if (!steps) return null;
  if (!steps.length && !busy) return null;
  return (
    <section className="mb-3 rounded border border-indigo-500/60 bg-indigo-950/30 p-2" aria-label="Set up everything" data-testid="setup-all">
      <h3 className="text-xs font-semibold text-zinc-100">Set up everything</h3>
      <p className="mb-1 text-[11px] text-zinc-300">
        One click installs what is missing for real renders, about {totalGb(steps)} GB. You confirm once; nothing downloads before that.
      </p>
      <ul className="mb-1.5 space-y-0.5 text-[11px] text-zinc-300">
        {steps.map((s) => (
          <li key={s.id} data-state={state[s.id] ?? 'todo'}>
            <span className="inline-block w-4 text-center">{MARK[state[s.id] ?? 'todo']}</span> {s.label}
          </li>
        ))}
      </ul>
      {detail && busy && <div className="mb-1 text-[11px] text-zinc-400" role="status">{detail}</div>}
      {error && <div className="mb-1 rounded bg-rose-950 p-1.5 text-[11px] text-rose-200">{error}</div>}
      <Button variant="primary" disabled={busy} onClick={() => void start()}>
        {busy ? 'Setting up…' : 'Set up everything'}
      </Button>
    </section>
  );
}
