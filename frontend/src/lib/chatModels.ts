import type { ChatModelEntry, PullProgress } from '../types/api';

/**
 * Split streamed NDJSON text into complete parsed lines plus the unfinished tail.
 * Lines that aren't JSON are skipped (a proxy may add blank keep-alive lines).
 */
export function splitNdjson(buffer: string): { lines: PullProgress[]; rest: string } {
  const parts = buffer.split('\n');
  const rest = parts.pop() ?? '';
  const lines: PullProgress[] = [];
  for (const part of parts) {
    const text = part.trim();
    if (!text) continue;
    try {
      lines.push(JSON.parse(text) as PullProgress);
    } catch {
      /* skip */
    }
  }
  return { lines, rest };
}

/** Short progress text for the Pull button area. */
export function pullLabel(p: PullProgress | null): string {
  if (!p) return '';
  if (p.error) return `Failed: ${p.error}`;
  if (p.done) return 'Pulled ✓';
  if (p.percent != null) return `${p.status ?? 'Downloading'} · ${p.percent.toFixed(0)}%`;
  return p.status ?? 'Starting…';
}

/** "~6 GB VRAM · 7B" */
export function sizeLabel(m: Pick<ChatModelEntry, 'vram_gb' | 'params_b'>): string {
  return `~${m.vram_gb} GB · ${m.params_b}B`;
}

/** Whether an installed Ollama tag list contains a model (Ollama adds ":latest" to bare names). */
export function isInstalled(id: string, installed: string[]): boolean {
  return installed.includes(id) || installed.includes(`${id}:latest`);
}

/** Warning for a model that doesn't fit the visual GPU (null = fits, or no GPU info). */
export function fitWarning(m: Pick<ChatModelEntry, 'vram_gb'>, gpuVramGb: number | null): string | null {
  if (gpuVramGb == null) return 'No GPU detected: runs on the CPU (slow)';
  if (m.vram_gb > gpuVramGb) return `Needs ~${m.vram_gb} GB; your GPU has ${gpuVramGb} GB, so it will spill to the CPU (slow)`;
  return null;
}
