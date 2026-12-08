import { describe, expect, it } from 'vitest';
import { fitWarning, isGgufFile, isHfRepo, isInstalled, ollamaHfTag, optionLabel, pullLabel, sizeLabel, splitNdjson } from './chatModels';

describe('splitNdjson', () => {
  it('returns complete lines and keeps the unfinished tail', () => {
    const { lines, rest } = splitNdjson('{"status":"a","done":false}\n\n{"status":"b","percent":50,"done":false}\n{"stat');
    expect(lines.map((l) => l.status)).toEqual(['a', 'b']);
    expect(rest).toBe('{"stat');
    const next = splitNdjson(rest + 'us":"success","done":true}\n');
    expect(next.lines).toEqual([{ status: 'success', done: true }]);
    expect(next.rest).toBe('');
  });

  it('skips lines that are not JSON', () => {
    expect(splitNdjson('oops\n{"done":true}\n').lines).toEqual([{ done: true }]);
  });
});

describe('pullLabel', () => {
  it('describes each state', () => {
    expect(pullLabel(null)).toBe('');
    expect(pullLabel({ status: 'pulling manifest', done: false })).toBe('pulling manifest');
    expect(pullLabel({ status: 'pulling 1a2b', percent: 41.6, done: false })).toBe('pulling 1a2b · 42%');
    expect(pullLabel({ status: 'success', done: true })).toBe('Pulled ✓');
    expect(pullLabel({ error: 'no such model', done: true })).toBe('Failed: no such model');
  });
});

describe('model helpers', () => {
  it('formats size and checks installed tags', () => {
    expect(sizeLabel({ vram_gb: 6, params_b: 7 })).toBe('~6 GB · 7B');
    expect(isInstalled('phi4-mini', ['phi4-mini:latest'])).toBe(true);
    expect(isInstalled('qwen2.5:7b', ['qwen2.5:14b'])).toBe(false);
  });

  it('warns when a model will spill to the CPU', () => {
    expect(fitWarning({ vram_gb: 6 }, 8)).toBeNull();
    expect(fitWarning({ vram_gb: 22 }, 16)).toMatch(/spill to the CPU/);
    expect(fitWarning({ vram_gb: 2 }, null)).toMatch(/No GPU/);
  });
});

describe('optionLabel', () => {
  const m = { id: 'qwen3:32b', label: 'Qwen 3 32B', vram_gb: 22, fits: false, installed: false };
  it('marks but never hides a model that is too big', () => {
    expect(optionLabel(m, 'qwen2.5:7b', 16)).toBe('Qwen 3 32B · ~22 GB · ⚠ bigger than your GPU');
    expect(optionLabel({ ...m, fits: true, installed: true }, 'qwen3:32b', 24)).toBe('Qwen 3 32B · ~22 GB · ★ recommended · pulled');
    expect(optionLabel(m, 'x', null)).toBe('Qwen 3 32B · ~22 GB');
  });
});

describe('GGUF names', () => {
  it('validates repo and file names like the backend', () => {
    expect(isHfRepo('Qwen/Qwen3-8B-GGUF')).toBe(true);
    expect(isHfRepo('../etc')).toBe(false);
    expect(isHfRepo('noslash')).toBe(false);
    expect(isGgufFile('Qwen3-8B-Q4_K_M.gguf')).toBe(true);
    expect(isGgufFile('a/b.gguf')).toBe(false);
    expect(isGgufFile('model.bin')).toBe(false);
  });
  it('builds the Ollama hf.co tag from the quant in the file name', () => {
    expect(ollamaHfTag('Qwen/Qwen3-8B-GGUF', 'Qwen3-8B-Q4_K_M.gguf')).toBe('hf.co/Qwen/Qwen3-8B-GGUF:Q4_K_M');
    expect(ollamaHfTag('a/b', 'qwen2.5-3b-instruct-q4_k_m.gguf')).toBe('hf.co/a/b:Q4_K_M');
    expect(ollamaHfTag('a/b', 'model-IQ4_XS.gguf')).toBe('hf.co/a/b:IQ4_XS');
    expect(ollamaHfTag('a/b', 'model.gguf')).toBeNull();
  });
});
