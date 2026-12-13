import type { UpdateInfo } from '../types/api';

/** localStorage key of the version whose "Update available" notice the user dismissed. */
export const DISMISSED_UPDATE_KEY = 'openauteur.dismissedUpdate';

/** Show the small notice only for an update that is available, enabled and not dismissed (a newer one shows again). */
export function shouldShowUpdateNotice(info: UpdateInfo | null, dismissedVersion: string | null, snoozed = false): boolean {
  return !!info && info.enabled && info.update_available && !!info.latest && info.latest !== dismissedVersion && !snoozed;
}

/** "Later": hide the notice for a day (it comes back after that, or for a newer version). */
export const SNOOZE_KEY = 'openauteur.updateSnooze';
export const SNOOZE_MS = 24 * 3600 * 1000;

export function isSnoozed(version: string | null, now = Date.now()): boolean {
  try {
    const raw = JSON.parse(localStorage.getItem(SNOOZE_KEY) ?? 'null') as { version?: string; until?: number } | null;
    return !!raw && raw.version === version && typeof raw.until === 'number' && raw.until > now;
  } catch {
    return false;
  }
}

export function snoozeUpdate(version: string, now = Date.now()): void {
  try {
    localStorage.setItem(SNOOZE_KEY, JSON.stringify({ version, until: now + SNOOZE_MS }));
  } catch {
    /* private mode: the notice just comes back next start */
  }
}

export function formatMb(bytes: number): string {
  return `${(bytes / 1048576).toFixed(0)} MB`;
}

export function readDismissedUpdate(): string | null {
  try {
    return localStorage.getItem(DISMISSED_UPDATE_KEY);
  } catch {
    return null;
  }
}

export function dismissUpdate(version: string): void {
  try {
    localStorage.setItem(DISMISSED_UPDATE_KEY, version);
  } catch {
    /* private mode: the notice just comes back next start */
  }
}

/** One status line for Settings → Updates. */
export function updateSummary(info: UpdateInfo): string {
  if (!info.enabled) return 'Update checks are off.';
  if (info.update_available && info.latest) return `OpenAuteur ${info.latest} is available (you have ${info.current}).`;
  if (!info.checked) return info.error ? `Couldn't check for updates (offline?). You have ${info.current}.` : `You have ${info.current}; no release published yet.`;
  return `You're up to date (${info.current}).`;
}
