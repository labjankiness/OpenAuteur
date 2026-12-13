/** Pure helpers for the Setup check's starter pack (B13): sizes, licence labels and the confirm text. */
import type { StarterItem, StarterLicense, StarterOptional, StarterPack } from '../types/api';

export function gbLabel(gb: number | null | undefined): string {
  if (gb == null) return 'size unknown';
  return `${gb >= 10 ? gb.toFixed(0) : gb.toFixed(gb >= 1 ? 1 : 2)} GB`;
}

export function licenseLabel(l: StarterLicense): string {
  const use = { yes: 'commercial use OK', limited: 'commercial use with limits', no: 'NON-COMMERCIAL', unknown: 'check the licence' }[l.commercial];
  return `${l.name} (${use})`;
}

/** What the pack will download for the chosen options, in GB (ComfyUI files still missing + the chat model; first-use models excluded). */
export function downloadTotalGb(pack: StarterPack, includeCausvid: boolean): number {
  const extra = includeCausvid ? pack.optional.filter((o) => !o.present).reduce((n, o) => n + (o.size_gb ?? 0), 0) : 0;
  return Math.round((pack.total_missing_gb + extra) * 100) / 100;
}

export function itemState(item: StarterItem): 'installed' | 'missing' | 'first_use' | 'unknown' {
  if (item.kind === 'first_use') return 'first_use';
  if (item.installed == null) return 'unknown';
  return item.installed ? 'installed' : 'missing';
}

/** True when there is something to click Download for (a missing ComfyUI file or a missing chat model). */
export function hasWork(pack: StarterPack, includeCausvid: boolean): boolean {
  return downloadTotalGb(pack, includeCausvid) > 0 || pack.items.some((i) => i.kind !== 'first_use' && i.installed === false);
}

/** The confirmation shown before anything downloads: every item with size and licence, the opt-in LoRA only when ticked. */
export function confirmText(pack: StarterPack, includeCausvid: boolean): string {
  const lines = ['Download these now? Nothing else is fetched.', ''];
  for (const i of pack.items) {
    if (i.kind === 'first_use' || i.installed) continue;
    lines.push(`- ${i.name}: ${gbLabel(i.missing_gb || i.size_gb)}, ${licenseLabel(i.license)}`);
  }
  const lora: StarterOptional[] = includeCausvid ? pack.optional.filter((o) => !o.present) : [];
  for (const o of lora) lines.push(`- ${o.name}: ${gbLabel(o.size_gb)}, ${licenseLabel(o.license)}`);
  lines.push('', `Total about ${gbLabel(downloadTotalGb(pack, includeCausvid))}. Partial downloads resume where they stopped.`);
  return lines.join('\n');
}
