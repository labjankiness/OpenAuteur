import { useEffect, useState } from 'react';
import { api } from '../lib/api';
import { updateSummary } from '../lib/updates';
import type { AppSettings, UpdateInfo } from '../types/api';
import { Button, Section } from './ui';
import { UpdateInstall } from './UpdateInstall';

/** Settings → Updates: opt-out toggle, "Check now", and links to the release (never downloads by itself). */
export function UpdatesSection({ draft, set }: { draft: AppSettings; set: (patch: Partial<AppSettings>) => void }) {
  const enabled = draft.check_updates !== false;
  const [info, setInfo] = useState<UpdateInfo | null>(null);
  const [busy, setBusy] = useState(false);

  const check = async (force: boolean) => {
    setBusy(true);
    try {
      setInfo(await api.updates(force));
    } catch {
      setInfo(null);
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    if (enabled) void check(false);
  }, [enabled]);

  return (
    <Section title="Updates" actions={<Button variant="ghost" disabled={busy || !enabled} onClick={() => void check(true)}>{busy ? 'Checking…' : 'Check now'}</Button>}>
      <label className="mb-2 flex items-center gap-2 text-xs text-zinc-300">
        <input type="checkbox" checked={enabled} onChange={(e) => set({ check_updates: e.target.checked })} />
        Check GitHub for new versions (save to apply)
      </label>
      {enabled && info && (
        <div className="space-y-1 text-[11px]">
          <div role="status" className={info.update_available ? 'text-amber-300' : 'text-zinc-400'}>
            {updateSummary(info)}
          </div>
          {info.update_available && (
            <>
              {info.notes && <pre className="max-h-32 overflow-auto whitespace-pre-wrap rounded border border-zinc-800 bg-zinc-950 p-1.5 text-zinc-400">{info.notes}</pre>}
              <UpdateInstall info={info} />
              <div className="text-zinc-500">Nothing downloads or installs until you click, and the app only restarts when you choose.</div>
            </>
          )}
        </div>
      )}
    </Section>
  );
}
