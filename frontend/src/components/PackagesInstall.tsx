import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../lib/api';
import type { PackageInstallJob, PackagesStatus } from '../types/api';
import { Button } from './ui';

/** B13: installs requirements-ai.txt (Kokoro, Whisper, PyTorch matched to the GPU) into the backend's own Python. */
export function PackagesInstall({ onDone }: { onDone: () => void }) {
  const [status, setStatus] = useState<PackagesStatus | null>(null);
  const [job, setJob] = useState<PackageInstallJob | null>(null);
  const [index, setIndex] = useState<string>('');
  const [lines, setLines] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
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
      .packagesInstallProgress(cursor.current)
      .then((j) => {
        setJob(j);
        if (j.lines.length) setLines((old) => [...old, ...j.lines.map((l) => l.text)].slice(-400));
        cursor.current = j.last_seq;
        if (j.status !== 'running') {
          stop();
          if (j.status === 'done') onDone();
        }
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [onDone]);

  const watch = useCallback(() => {
    stop();
    timer.current = window.setInterval(poll, 1200);
  }, [poll]);

  useEffect(() => {
    void api
      .packagesStatus()
      .then((s) => {
        setStatus(s);
        setIndex(s.torch_index);
        if (s.job.status === 'running') {
          setJob(s.job);
          watch();
        }
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [watch]);

  const running = job?.status === 'running';
  const start = async () => {
    if (!status) return;
    const ok = window.confirm(
      `Install the voice and caption packages into OpenAuteur's own Python?\n\n${status.commands.join('\n')}\n\nThis downloads several GB (PyTorch build: ${index}) and can take a while.`,
    );
    if (!ok) return;
    setError(null);
    setLines([]);
    cursor.current = 0;
    try {
      setJob(await api.installPackages(index));
      watch();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  if (!status) return error ? <div className="mt-1 text-[11px] text-rose-300">{error}</div> : null;
  return (
    <div className="mt-1.5" data-testid="packages-install">
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="primary" disabled={running || !status.requirements_found} onClick={() => void start()}>
          {running ? 'Installing…' : 'Install voice/AI audio packages'}
        </Button>
        <label className="flex items-center gap-1 text-[10px] text-zinc-400">
          PyTorch build
          <select
            value={index}
            disabled={running || !!status.torch_version}
            onChange={(e) => setIndex(e.target.value)}
            className="rounded bg-zinc-800 px-1 py-0.5 text-[10px] text-zinc-200"
            title={status.torch_version ? `PyTorch ${status.torch_version} is already installed and is kept.` : 'cu128 suits every NVIDIA card; cu130 suits RTX 50-series if your driver supports CUDA 13.'}
          >
            {status.torch_indexes.map((i) => (
              <option key={i} value={i}>
                {i}
                {i === status.torch_index ? ' (detected)' : ''}
              </option>
            ))}
          </select>
        </label>
        {running && (
          <Button variant="ghost" onClick={() => void api.cancelPackagesInstall().then(setJob)}>
            Cancel
          </Button>
        )}
      </div>
      {job && job.status !== 'idle' && (
        <div className="mt-1 text-[10px] text-zinc-400" role="status">
          {job.status === 'running' ? `Step ${job.step} of ${job.steps_total}: ${job.step_label}` : job.status}
          {job.error && <span className="text-rose-300"> · {job.error}</span>}
        </div>
      )}
      {lines.length > 0 && (
        <pre ref={logEnd} className="mt-1 max-h-36 overflow-auto whitespace-pre-wrap break-all rounded bg-zinc-800 p-1.5 font-mono text-[10px] text-zinc-300" aria-label="Install log">
          {lines.join('\n')}
        </pre>
      )}
      {error && <div className="mt-1 text-[11px] text-rose-300">{error}</div>}
    </div>
  );
}
