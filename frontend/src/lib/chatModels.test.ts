import { describe, expect, it } from 'vitest';
import { fitWarning, isInstalled, pullLabel, sizeLabel, splitNdjson } from './chatModels';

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
