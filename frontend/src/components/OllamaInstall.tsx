import { useEffect, useRef, useState } from 'react';
import { api } from '../lib/api';
import type { OllamaStatus, PackageInstallJob } from '../types/api';
import { Button } from './ui';

/** Setup check: install and start Ollama (brew + brew services / winget Ollama.Ollama), then wait until it answers. */
export function OllamaInstall({ onDone }: { onDone: () => void }) {
  const [status, setStatus] = useState<OllamaStatus | null>(null);
  const [job, setJob] = useState<PackageInstallJob | null>(null);
  const [lines, setLines] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<number | null>(null);
  const cursor = useRef(0);

  const stop = () => {
    if (timer.current != null) window.clearInterval(timer.current);
    timer.current = null;
  };
  useEffect(() => {
    void api.ollamaStatus().then(setStatus).catch((e) => setError(String(e)));
    return stop;
  }, []);

  const start = async () => {
    if (!status?.plan.steps) return;
    if (!window.confirm(`Install Ollama (runs the chat model that writes your plans)?\n\n${status.plan.command}\n\nAbout 1 GB. It keeps running in the background and starts at login. The chat model is downloaded next, by Set up everything.`)) return;
    setError(null);
    setLines([]);
    cursor.current = 0;
    try {
      setJob(await api.installOllama());
      timer.current = window.setInterval(() => {
        void api.ollamaInstallProgress(cursor.current).then((j) => {
          setJob(j);
          if (j.lines.length) setLines((old) => [...old, ...j.lines.map((l) => l.text)].slice(-200));
          cursor.current = j.last_seq;
          if (j.status !== 'running') {
            stop();
            if (j.status === 'done') onDone();
          }
        });
      }, 1500);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  if (!status) return null;
  if (status.running) return null;
  if (!status.plan.steps)
    return (
      <div className="mt-1 text-[10px] text-zinc-400">
        {status.plan.note}
        <pre className="mt-1 whitespace-pre-wrap break-all rounded bg-zinc-800 px-1.5 py-1 font-mono text-zinc-200">{status.plan.command}</pre>
      </div>
    );
  const running = job?.status === 'running';
  return (
    <div className="mt-1.5" data-testid="ollama-install">
      <Button variant="primary" disabled={running} onClick={() => void start()}>
        {running ? 'Installing Ollama…' : 'Install Ollama'}
      </Button>
      {job && job.status !== 'idle' && job.status !== 'running' && (
        <span className={`ml-2 text-[10px] ${job.status === 'done' ? 'text-emerald-400' : 'text-rose-300'}`}>
          {job.status === 'done' ? 'Installed and running' : job.error ?? job.status}
        </span>
      )}
      {lines.length > 0 && (
        <pre className="mt-1 max-h-28 overflow-auto whitespace-pre-wrap break-all rounded bg-zinc-800 p-1.5 font-mono text-[10px] text-zinc-300" aria-label="Ollama install log">
          {lines.join('\n')}
        </pre>
      )}
      {error && <div className="mt-1 text-[11px] text-rose-300">{error}</div>}
    </div>
  );
}
