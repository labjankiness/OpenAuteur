import { useEffect, useState } from 'react';
import { api } from '../lib/api';
import { dismissUpdate, isSnoozed, readDismissedUpdate, shouldShowUpdateNotice, snoozeUpdate } from '../lib/updates';
import type { UpdateInfo } from '../types/api';
import { Button } from './ui';
import { UpdateInstall } from './UpdateInstall';

/** Release-page and installer links: plain click-only anchors, nothing is downloaded or installed by the app itself. */
export function UpdateLinks({ info }: { info: UpdateInfo }) {
  return (
    <span className="flex flex-wrap items-center gap-2">
      <a className="text-indigo-400 underline hover:text-indigo-300" href={info.release_url} target="_blank" rel="noopener noreferrer">
        Release page
      </a>
      {info.installer_asset_url && (
        <a className="text-indigo-400 underline hover:text-indigo-300" href={info.installer_asset_url} target="_blank" rel="noopener noreferrer">
          Download installer
        </a>
      )}
    </span>
  );
}

/** Small dismissible "Update available" notice (bottom-left). Checks once per start; silent when offline or opted out. */
export function UpdateNotice() {
  const [info, setInfo] = useState<UpdateInfo | null>(null);
  const [dismissed, setDismissed] = useState<string | null>(readDismissedUpdate);
  const [later, setLater] = useState(false);

  useEffect(() => {
    let live = true;
    api
      .updates()
      .then((i) => live && setInfo(i))
      .catch(() => undefined); // backend down or offline: no notice
    return () => {
      live = false;
    };
  }, []);

  if (!shouldShowUpdateNotice(info, dismissed, later || isSnoozed(info?.latest ?? null)) || !info?.latest) return null;
  const latest = info.latest;
  return (
    <div
      role="status"
      aria-label="Update available"
      className="fixed bottom-3 left-3 z-40 max-w-xs rounded-lg border border-indigo-700 bg-zinc-900 p-2.5 text-[11px] text-zinc-200 shadow-xl"
    >
      <div className="mb-1 flex items-start justify-between gap-2">
        <b>Update available: OpenAuteur {latest}</b>
        <Button
          variant="ghost"
          aria-label="Dismiss update notice"
          className="!px-1 !py-0"
          onClick={() => {
            dismissUpdate(latest);
            setDismissed(latest);
          }}
        >
          ✕
        </Button>
      </div>
      <div className="mb-1 text-zinc-400">You have {info.current}. Nothing is downloaded until you click.</div>
      <UpdateInstall
        info={info}
        onLater={() => {
          snoozeUpdate(latest);
          setLater(true);
        }}
      />
    </div>
  );
}
