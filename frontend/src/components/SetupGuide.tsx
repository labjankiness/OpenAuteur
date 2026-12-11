import { useCallback, useEffect, useState } from 'react';
import { api } from '../lib/api';
import { readyForRealRenders, setupItems, type CheckState } from '../lib/setupCheck';
import { useShowrunnerStore } from '../store/showrunnerStore';
import { useUiStore } from '../store/uiStore';
import type { EngineStatus } from '../types/api';
import { ComfyUiInstall } from './ComfyUiInstall';
import { SetupAll } from './SetupAll';
import { PackagesInstall } from './PackagesInstall';
import { StarterPackCard } from './StarterPackCard';
import { Button } from './ui';

const ICON: Record<CheckState, string> = { ok: '✓', missing: '✕', warn: '!' };
const COLOUR: Record<CheckState, string> = {
  ok: 'bg-emerald-700 text-emerald-50',
  missing: 'bg-rose-700 text-rose-50',
  warn: 'bg-amber-600 text-amber-50',
};

/** First-run guide: checks Ollama, ComfyUI + its model files, FFmpeg and the audio packages, and says what's missing. */
export function SetupGuide() {
  const open = useUiStore((s) => s.setupOpen);
  const close = useUiStore((s) => s.closeSetup);
  const hardware = useShowrunnerStore((s) => s.hardware);
  const loadHardware = useShowrunnerStore((s) => s.loadHardware);
  const [status, setStatus] = useState<EngineStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const check = useCallback(async () => {
    setBusy(true);
    try {
      setStatus(await api.status(undefined, true));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    if (open) void check();
  }, [open, check]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') close();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, close]);

  if (!open) return null;
  const items = status ? setupItems(status, hardware?.platform.system) : [];
  const ready = status ? readyForRealRenders(items) : false;

  const setMock = async (mock_mode: boolean) => {
    const settings = hardware?.settings ?? (await api.getSettings());
    await api.saveSettings({ ...settings, mock_mode });
    await loadHardware(true);
    await check();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={close}>
      <div
        role="dialog"
        aria-label="Setup check"
        className="max-h-[88vh] w-[600px] max-w-[95vw] overflow-auto rounded-lg border border-zinc-700 bg-zinc-900 p-4 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-1 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-zinc-100">Setup check</h2>
          <button type="button" onClick={close} className="rounded px-2 py-0.5 text-xs text-zinc-400 hover:bg-zinc-800" aria-label="Close">
            Esc ✕
          </button>
        </div>
        <p className="mb-3 text-[11px] text-zinc-400">
          OpenAuteur runs on your own computer. This checks the programs and models it needs, and tells you exactly what
          is missing.
        </p>

        {error && <div className="mb-2 rounded bg-rose-950 p-2 text-[11px] text-rose-200">Backend not reachable: {error}. Start it with OpenAuteur.bat (or launch.py).</div>}
        {!status && !error && <div className="text-[11px] text-zinc-500">Checking…</div>}

        {status && <SetupAll onChanged={() => void check()} />}

        <ul className="space-y-2" data-testid="setup-items">
          {items.map((item) => (
            <li key={item.id} className="flex gap-2 rounded border border-zinc-800 bg-zinc-950/60 p-2" data-state={item.state}>
              <span className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-[10px] font-bold ${COLOUR[item.state]}`}>
                {ICON[item.state]}
              </span>
              <div className="min-w-0 text-[11px]">
                <div className="font-semibold text-zinc-100">{item.label}</div>
                <div className="text-zinc-300 [overflow-wrap:anywhere]">{item.detail}</div>
                {item.fix && (
                  <pre className="mt-1 whitespace-pre-wrap break-all rounded bg-zinc-800 px-1.5 py-1 font-mono text-[10px] text-zinc-200">{item.fix}</pre>
                )}
                {item.id === 'comfyui' && <ComfyUiInstall onDone={() => void check()} />}
                {item.id === 'audio' && item.state === 'missing' && <PackagesInstall onDone={() => void check()} />}
                {item.id === 'mock' && status && (
                  <Button
                    className="mt-1"
                    variant={status.mock_mode ? 'primary' : 'subtle'}
                    disabled={status.mock_mode && !ready}
                    title={status.mock_mode && !ready ? 'Fix the red items first' : undefined}
                    onClick={() => void setMock(!status.mock_mode)}
                  >
                    {status.mock_mode ? 'Turn mock mode off' : 'Turn mock mode back on'}
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ul>

        {status && <StarterPackCard onChanged={() => void check()} />}

        <div className="mt-3 flex items-center gap-2">
          <Button variant="ghost" disabled={busy} onClick={() => void check()}>
            {busy ? 'Checking…' : '↻ Check again'}
          </Button>
          <span className="text-[11px] text-zinc-500">
            {status && (ready ? 'Everything needed for real renders is in place.' : 'Red items must be fixed for real renders.')}
          </span>
          <Button variant="primary" className="ml-auto" onClick={close}>
            Done
          </Button>
        </div>
      </div>
    </div>
  );
}
