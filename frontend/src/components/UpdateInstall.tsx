import { useEffect, useRef, useState } from 'react';
import { api } from '../lib/api';
import { formatMb } from '../lib/updates';
import type { UpdateDownloadState, UpdateInfo } from '../types/api';
import { Button } from './ui';
import { UpdateLinks } from './UpdateNotice';

interface DesktopBridge {
  installUpdate?: (version: string) => Promise<{ ok: boolean; error?: string }>;
}
const bridge = (): DesktopBridge | undefined => (window as unknown as { openauteurDesktop?: DesktopBridge }).openauteurDesktop;

/** "Update now": download (after one confirm), then restart into the installer. Falls back to links outside the desktop app. */
export function UpdateInstall({ info, onLater }: { info: UpdateInfo; onLater?: () => void }) {
  const [dl, setDl] = useState<UpdateDownloadState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [restarting, setRestarting] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  const canInstall = !!bridge()?.installUpdate && !!info.installer;

  useEffect(() => {
    api.updateDownloadStatus().then(setDl).catch(() => undefined);
    return () => window.clearTimeout(timer.current);
  }, []);

  const poll = () => {
    timer.current = window.setTimeout(async () => {
      try {
        const s = await api.updateDownloadStatus();
        setDl(s);
        if (s.state === 'running') poll();
      } catch {
        setError('Lost contact with the app while downloading.');
      }
    }, 1000);
  };

  const download = async () => {
    if (!window.confirm(`Download OpenAuteur ${info.latest} (about 120 MB) and check it? The app only restarts when you choose, and your projects and settings are kept.`)) return;
    setError(null);
    try {
      setDl(await api.startUpdateDownload());
      poll();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const restart = async () => {
    if (!info.latest) return;
    setRestarting(true);
    const res = await bridge()?.installUpdate?.(info.latest);
    if (res && !res.ok) {
      setRestarting(false);
      setError(res.error ?? 'Could not start the installer.');
    }
  };

  if (!canInstall) return <UpdateLinks info={info} />;
  if (restarting) return <div role="status">Closing OpenAuteur to install the update. It reopens by itself.</div>;
  const running = dl?.state === 'running';
  const ready = dl?.state === 'ready' && dl.version === info.latest;
  return (
    <div className="space-y-1">
      {running && (
        <div role="status" className="text-zinc-300">
          Downloading… {dl.bytes_total ? `${formatMb(dl.bytes_done)} of ${formatMb(dl.bytes_total)}` : formatMb(dl.bytes_done)}
        </div>
      )}
      {(error || dl?.state === 'failed') && (
        <div className="rounded bg-rose-950 p-1.5 text-rose-200">{error ?? dl?.error} You can also use the <UpdateLinks info={info} /></div>
      )}
      <div className="flex flex-wrap gap-1.5">
        {ready ? (
          <Button variant="primary" onClick={() => void restart()}>Restart and update</Button>
        ) : (
          <Button variant="primary" disabled={running} onClick={() => void download()}>{running ? 'Downloading…' : 'Update now'}</Button>
        )}
        {onLater && !running && <Button variant="subtle" onClick={onLater}>Later</Button>}
      </div>
      {ready && <div className="text-zinc-400">Downloaded and verified. Restart when you are ready.</div>}
    </div>
  );
}
