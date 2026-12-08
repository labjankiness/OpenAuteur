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

/** Text of one option in the chat-model dropdown. Every model is offered; the GPU only marks and warns. */
export function optionLabel(
  m: Pick<ChatModelEntry, 'id' | 'label' | 'vram_gb' | 'fits' | 'installed'>,
  recommended: string,
  gpuVramGb: number | null,
): string {
  const bits = [`${m.label} · ~${m.vram_gb} GB`];
  if (m.id === recommended) bits.push('★ recommended');
  if (m.installed) bits.push('pulled');
  if (gpuVramGb != null && !m.fits) bits.push('⚠ bigger than your GPU');
  return bits.join(' · ');
}

/** "owner/repo" check matching the backend (providers/gguf.py REPO_RE). */
export function isHfRepo(repo: string): boolean {
  return /^[A-Za-z0-9][A-Za-z0-9._-]{0,95}\/[A-Za-z0-9][A-Za-z0-9._-]{0,95}$/.test(repo) && !repo.includes('..');
}

/** Single .gguf file name (no folders), matching providers/gguf.py FILE_RE. */
export function isGgufFile(file: string): boolean {
  return /^[A-Za-z0-9][A-Za-z0-9._+-]{0,200}\.gguf$/i.test(file) && !file.includes('..');
}

/** hf.co/<repo>:<QUANT> for Ollama's direct Hugging Face pull, or null when the quant isn't in the name. */
export function ollamaHfTag(repo: string, file: string): string | null {
  const m = /(IQ\d_[A-Z0-9_]+?|Q\d_K_[A-Z]+|Q\d_K|Q\d_\d|BF16|F16|F32)(?=\.gguf$|[-.])/i.exec(file);
  return m ? `hf.co/${repo}:${m[1].toUpperCase()}` : null;
}
