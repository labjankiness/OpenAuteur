import { useEffect, useRef, useState } from 'react';
import { api } from '../lib/api';
import type { FfmpegStatus, PackageInstallJob } from '../types/api';
import { Button } from './ui';

/** Setup check: install an FFmpeg that can export with captions (brew ffmpeg-full / winget Gyan.FFmpeg), then verify it. */
export function FfmpegInstall({ onDone }: { onDone: () => void }) {
  const [status, setStatus] = useState<FfmpegStatus | null>(null);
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
    void api.ffmpegStatus().then(setStatus).catch((e) => setError(String(e)));
    return stop;
  }, []);

  const start = async () => {
    if (!status?.plan.argv) return;
    if (!window.confirm(`Install FFmpeg for exporting with captions?\n\n${status.plan.command}\n\nAbout 300 MB. OpenAuteur checks it and saves its path when done.`)) return;
    setError(null);
    setLines([]);
    cursor.current = 0;
    try {
      setJob(await api.installFfmpeg());
      timer.current = window.setInterval(() => {
        void api.ffmpegInstallProgress(cursor.current).then((j) => {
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
  if (!status.plan.argv) return status.plan.note ? <div className="mt-1 text-[10px] text-zinc-400">{status.plan.note}</div> : null;
  const running = job?.status === 'running';
  return (
    <div className="mt-1.5" data-testid="ffmpeg-install">
      <Button variant="primary" disabled={running} onClick={() => void start()}>
        {running ? 'Installing FFmpeg…' : 'Install FFmpeg'}
      </Button>
      {job && job.status !== 'idle' && job.status !== 'running' && (
        <span className={`ml-2 text-[10px] ${job.status === 'done' ? 'text-emerald-400' : 'text-rose-300'}`}>
          {job.status === 'done' ? 'Installed and verified' : job.error ?? job.status}
        </span>
      )}
      {lines.length > 0 && (
        <pre className="mt-1 max-h-28 overflow-auto whitespace-pre-wrap break-all rounded bg-zinc-800 p-1.5 font-mono text-[10px] text-zinc-300" aria-label="FFmpeg install log">
          {lines.join('\n')}
        </pre>
      )}
      {error && <div className="mt-1 text-[11px] text-rose-300">{error}</div>}
    </div>
  );
}
