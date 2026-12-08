import { useCallback, useEffect, useState } from 'react';
import { api } from '../lib/api';
import { useTimelineStore } from '../store/timelineStore';
import type { EngineStatus, PrewarmStatus } from '../types/api';
import { Button, Section } from './ui';

const POLL_MS = 3000;

function prewarmLine(p: PrewarmStatus): string {
  switch (p.state) {
    case 'idle':
      return 'not run yet (starts when a plan is drafted with real models)';
    case 'running':
      return `loading ${(p.requested ?? []).join(', ')} on ${p.device}…`;
    case 'cancelled':
      return 'cancelled';
    default:
      return `${p.state} in ${p.seconds ?? '?'} s on ${p.device}: ${(p.loaded ?? []).join(', ') || 'nothing loaded'}`;
  }
}

/** Read-only engine / worker health from `GET /api/status`, polled while the Settings modal is open. */
export function WorkerHealth() {
  const projectId = useTimelineStore((s) => s.timeline.project_id);
  const [status, setStatus] = useState<EngineStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setStatus(await api.status(projectId));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [projectId]);

  useEffect(() => {
    void refresh();
    const id = setInterval(() => void refresh(), POLL_MS);
    return () => clearInterval(id);
  }, [refresh]);

  return (
    <Section title="Worker Health" actions={<Button variant="ghost" onClick={() => void refresh()}>Refresh</Button>}>
      {error && <div className="text-[11px] text-rose-400">Status unavailable: {error}</div>}
      {status && (
        <div className="space-y-1 text-[11px] text-zinc-300" data-testid="worker-health">
          <div>
            Engine: {status.scheduler_available ? 'scheduler' : 'mock pipeline'}
            {status.mock_mode && ' · mock mode'} · compiler {status.compiler_available ? 'ready' : 'missing'}
          </div>
          <div>
            ComfyUI {status.comfyui.url}:{' '}
            {status.comfyui.reachable ? (
              <span className="text-emerald-400">
                reachable{status.comfyui.version ? ` (v${status.comfyui.version})` : ''}
              </span>
            ) : (
              <span className="text-amber-400">unreachable{status.comfyui.error ? ` (${status.comfyui.error})` : ''}</span>
            )}
          </div>
          <div>
            Audio workers (idle shutdown after {Math.round(status.audio.idle_timeout_sec)} s):
            {status.audio.workers.filter((w) => w.running).length === 0 && <span className="text-zinc-500"> none running</span>}
          </div>
          <ul className="ml-4 list-disc text-zinc-400">
            {status.audio.workers
              .filter((w) => w.running)
              .map((w) => (
                <li key={w.python} title={w.python}>
                  <b className="text-zinc-300">{w.label}</b> · pid {w.worker_pid ?? w.pid} ·{' '}
                  {w.busy ? <span className="text-sky-400">busy: {w.busy}</span> : `idle, exits in ${Math.round(w.idle_shutdown_in_sec ?? 0)} s`}
                  <div className="truncate text-zinc-500">{w.python}</div>
                  <div>models: {w.loaded_models.length ? w.loaded_models.join(', ') : 'none loaded'}</div>
                </li>
              ))}
          </ul>
          <div>Pre-warm: {prewarmLine(status.audio.prewarm)}</div>
          {Object.entries(status.audio.prewarm.errors ?? {}).map(([kind, msg]) => (
            <div key={kind} className="text-amber-400">
              ⚠ pre-warm {kind}: {msg}
            </div>
          ))}
          {status.warnings.map((w) => (
            <div key={w} className="text-amber-400">
              ⚠ {w}
            </div>
          ))}
        </div>
      )}
    </Section>
  );
}
