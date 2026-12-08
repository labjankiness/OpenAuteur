import { describe, expect, it } from 'vitest';
import { computePeaks } from './waveform';

describe('computePeaks', () => {
  it('takes the max absolute sample per bucket across channels', () => {
    const left = new Float32Array([0.1, -0.5, 0.2, 0.0, 0.3, 0.1]);
    const right = new Float32Array([0.0, 0.2, -0.9, 0.0, 0.0, 0.0]);
    // 6 samples/s at 2 buckets/s -> 3 samples per bucket
    const peaks = computePeaks([left, right], 6, 2);
    expect(Array.from(peaks)).toEqual([expect.closeTo(0.9), expect.closeTo(0.3)]);
  });

  it('handles empty input', () => {
    expect(computePeaks([], 44_100).length).toBe(0);
  });
});
