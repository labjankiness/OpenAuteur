import type { ComfyUiStatus } from '../types/api';

export type ManagedAction = 'update' | 'repair' | null;

/** Which managed-ComfyUI button the Setup card shows. A broken install (Repair) wins over a newer pinned release. */
export function managedAction(s: ComfyUiStatus): ManagedAction {
  if (s.health && !s.health.ok) return 'repair';
  if (s.installed_folder && s.update_available) return 'update';
  return null;
}

/** The text of the confirm dialog (nothing downloads or changes before the user accepts it). */
export function managedConfirmText(action: 'update' | 'repair', s: ComfyUiStatus): string {
  const folder = s.installed_folder ?? s.broken_folder ?? s.configured_folder ?? '';
  const keep = 'Your models, custom nodes, user data and outputs are not touched.';
  if (action === 'update') {
    return `Update ComfyUI in:\n${folder}\n\n${s.installed_version ?? 'unknown'} -> ${s.pinned_version ?? 'latest'}\n1. Download that release from github.com (about 10 MB)\n2. Replace ComfyUI's own files in place\n3. Re-run its requirements (PyTorch stays as installed)\n\n${keep} A ComfyUI started by OpenAuteur is restarted. Continue?`;
  }
  const problems = s.health?.problems.length ? `Problems found: ${s.health.problems.join('; ')}.\n\n` : '';
  return `Repair ComfyUI in:\n${folder}\n\n${problems}1. Recreate the Python environment if it is broken\n2. Reinstall PyTorch if it cannot be imported (large download)\n3. Reinstall ComfyUI's requirements\n\n${keep} Continue?`;
}

/** Short status line: "ComfyUI v0.46.0 (pinned v0.47.0)". */
export function versionLine(s: ComfyUiStatus): string {
  const have = s.installed_version ?? 'unknown version';
  return s.pinned_version ? `ComfyUI ${have} (app uses ${s.pinned_version})` : `ComfyUI ${have}`;
}
