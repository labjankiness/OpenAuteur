import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../lib/api';
import { managedAction, managedConfirmText, versionLine } from '../lib/comfyuiManaged';
import { useIsPro } from '../store/uiStore';
import type { ComfyUiStatus, PackageInstallJob } from '../types/api';
import { Button } from './ui';

/** B13: installs ComfyUI (the pinned official source release + its own venv + PyTorch for the GPU), or starts an installed one.
 *  Managed ComfyUI: shows the version, **Update to <pinned>** when the app's pinned release is newer and **Repair** when
 *  the install is broken (same confirm dialog + log polling). Nothing downloads or changes until the user confirms. */
export function ComfyUiInstall({ onDone }: { onDone: () => void }) {
  const [status, setStatus] = useState<ComfyUiStatus | null>(null);
  const [job, setJob] = useState<PackageInstallJob | null>(null);
  const [folder, setFolder] = useState('');
  const [index, setIndex] = useState('');
  const [lines, setLines] = useState<string[]>([]);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const pro = useIsPro();
  const timer = useRef<number | null>(null);
  const cursor = useRef(0);
  const logEnd = useRef<HTMLPreElement | null>(null);

  const stop = () => {
    if (timer.current != null) window.clearInterval(timer.current);
    timer.current = null;
  };
  useEffect(() => stop, []);
  useEffect(() => {
    if (logEnd.current) logEnd.current.scrollTop = logEnd.current.scrollHeight;
  }, [lines]);

  const poll = useCallback(() => {
    void api
      .comfyuiInstallProgress(cursor.current)
      .then((j) => {
        setJob(j);
        if (j.lines.length) setLines((old) => [...old, ...j.lines.map((l) => l.text)].slice(-400));
        cursor.current = j.last_seq;
        if (j.status !== 'running') {
          stop();
          if (j.status === 'done') onDone();
          void api.comfyuiStatus().then(setStatus).catch(() => undefined);
        }
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [onDone]);

  const watch = useCallback(() => {
    stop();
    timer.current = window.setInterval(poll, 1500);
  }, [poll]);

  useEffect(() => {
    void api
      .comfyuiStatus()
      .then((s) => {
        setStatus(s);
        setFolder(s.configured_folder ?? s.default_folder);
        setIndex(s.torch_index);
        if (s.job.status === 'running') {
          setJob(s.job);
          watch();
        }
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [watch]);

  const running = job?.status === 'running';
  const install = async () => {
    if (!status) return;
    const ok = window.confirm(
      `Install ComfyUI (video and image generation) into:\n${folder}\n\n${status.steps.map((s, i) => `${i + 1}. ${s}`).join('\n')}\n\nSource: ${status.source}\nPyTorch build: ${index}. This downloads several GB and can take a while. Continue?`,
    );
    if (!ok) return;
    setError(null);
    setMessage(null);
    setLines([]);
    cursor.current = 0;
    try {
      setJob(await api.installComfyui({ folder, torch_index: index }));
      watch();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };
  const manage = async (action: 'update' | 'repair') => {
    if (!status || !window.confirm(managedConfirmText(action, status))) return;
    setError(null);
    setMessage(null);
    setLines([]);
    cursor.current = 0;
    try {
      setJob(await (action === 'update' ? api.updateComfyui() : api.repairComfyui()));
      watch();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };
  const start = async () => {
    setError(null);
    try {
      const r = await api.startComfyui();
      setMessage(`${r.message} It can take a minute to load; then press "Check again".`);
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  if (!status) return error ? <div className="mt-1 text-[11px] text-rose-300">{error}</div> : null;
  const action = managedAction(status);
  const managed = !!(status.installed_folder ?? status.broken_folder);
  const jobShown = !!job && job.status !== 'idle';
  // A ComfyUI running elsewhere (not a folder this app manages) needs no controls here.
  if (!managed && status.running && !jobShown) return null;
  return (
    <div className="mt-1.5" data-testid="comfyui-install">
      {managed && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[10px] text-zinc-400">
            {status.installed_folder ? `${versionLine(status)} at ${status.installed_folder}.` : `Found at ${status.broken_folder}, but its Python environment is missing.`}
          </span>
          {status.installed_folder && !status.running && (
            <Button variant="primary" disabled={running} onClick={() => void start()}>
              Start ComfyUI
            </Button>
          )}
          {action === 'update' && (
            <Button variant={status.running ? 'subtle' : 'primary'} disabled={running} onClick={() => void manage('update')}>
              Update to {status.pinned_version}
            </Button>
          )}
          {action === 'repair' && (
            <Button variant="primary" disabled={running} onClick={() => void manage('repair')} title={status.health?.problems.join('; ')}>
              Repair
            </Button>
          )}
          {pro && status.running && (
            <a href={status.url} target="_blank" rel="noreferrer" className="text-[10px] text-sky-400 underline">
              Open ComfyUI (advanced)
            </a>
          )}
        </div>
      )}
      {managed ? null : (
        <>
          <label className="flex items-center gap-1 text-[10px] text-zinc-400">
            Install into
            <input
              value={folder}
              disabled={running}
              onChange={(e) => setFolder(e.target.value)}
              className="min-w-0 flex-1 rounded bg-zinc-800 px-1 py-0.5 font-mono text-[10px] text-zinc-200"
              aria-label="ComfyUI folder"
            />
          </label>
          <div className="mt-0.5 text-[10px] text-amber-300" data-testid="comfyui-ssd-note">
            * Models go here too (15 GB or more). Pick a folder on an SSD if you can: on a hard drive (HDD) models load
            much more slowly and renders take longer.
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-2">
            <Button variant="primary" disabled={running || !folder.trim()} onClick={() => void install()}>
              {running ? 'Installing…' : 'Install ComfyUI'}
            </Button>
            <label className="flex items-center gap-1 text-[10px] text-zinc-400">
              PyTorch build
              <select value={index} disabled={running} onChange={(e) => setIndex(e.target.value)} className="rounded bg-zinc-800 px-1 py-0.5 text-[10px] text-zinc-200">
                {status.torch_indexes.map((i) => (
                  <option key={i} value={i}>
                    {i}
                    {i === status.torch_index ? ' (detected)' : ''}
                  </option>
                ))}
              </select>
            </label>
            {running && (
              <Button variant="ghost" onClick={() => void api.cancelComfyuiInstall().then(setJob)}>
                Cancel
              </Button>
            )}
          </div>
        </>
      )}
      {job && job.status !== 'idle' && (
        <div className="mt-1 text-[10px] text-zinc-400" role="status">
          {job.status === 'running' ? `Step ${job.step} of ${job.steps_total}: ${job.step_label}` : job.status}
          {job.error && <span className="text-rose-300"> · {job.error}</span>}
        </div>
      )}
      {lines.length > 0 && (
        <pre ref={logEnd} className="mt-1 max-h-36 overflow-auto whitespace-pre-wrap break-all rounded bg-zinc-800 p-1.5 font-mono text-[10px] text-zinc-300" aria-label="ComfyUI install log">
          {lines.join('\n')}
        </pre>
      )}
      {message && <div className="mt-1 text-[11px] text-emerald-300">{message}</div>}
      {error && <div className="mt-1 text-[11px] text-rose-300">{error}</div>}
    </div>
  );
}
