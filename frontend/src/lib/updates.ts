import type { UpdateInfo } from '../types/api';

/** localStorage key of the version whose "Update available" notice the user dismissed. */
export const DISMISSED_UPDATE_KEY = 'openauteur.dismissedUpdate';

/** Show the small notice only for an update that is available, enabled and not dismissed (a newer one shows again). */
export function shouldShowUpdateNotice(info: UpdateInfo | null, dismissedVersion: string | null): boolean {
  return !!info && info.enabled && info.update_available && !!info.latest && info.latest !== dismissedVersion;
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
