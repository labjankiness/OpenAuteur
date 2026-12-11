import { describe, expect, it, vi } from 'vitest';
import { splitBold, bypassAcknowledged, acknowledgeBypass, loadMode, saveMode, secondsLeft, sendLabel } from './showrunnerMode';

const memory = () => {
  const data = new Map<string, string>();
  return { getItem: (k: string) => data.get(k) ?? null, setItem: (k: string, v: string) => void data.set(k, v) };
};

describe('showrunner modes', () => {
  it('remembers the mode, but never Bypass (restart goes back to Plan)', () => {
    const s = memory();
    expect(loadMode(s)).toBe('plan');
    saveMode('auto', s);
    expect(loadMode(s)).toBe('auto');
    saveMode('bypass', s);
    expect(loadMode(s)).toBe('plan');
    s.setItem('openauteur.showrunnerMode', 'bogus');
    expect(loadMode(s)).toBe('plan');
  });

  it('asks about Bypass once', () => {
    const s = memory();
    expect(bypassAcknowledged(s)).toBe(false);
    acknowledgeBypass(s);
    expect(bypassAcknowledged(s)).toBe(true);
  });

  it('counts down in whole seconds and labels the button per mode', () => {
    expect(secondsLeft(10_000, 1_000)).toBe(9);
    expect(secondsLeft(10_000, 9_100)).toBe(1);
    expect(secondsLeft(10_000, 12_000)).toBe(0);
    expect(sendLabel('chat', false)).toBe('Send');
    expect(sendLabel('plan', true)).toBe('Plan');
    expect(sendLabel('bypass', false)).toContain('now');
  });
});

describe('chat formatting', () => {
  it('turns **bold** into bold parts and leaves stray asterisks alone', () => {
    expect(splitBold('1. **Hook:** stop scrolling')).toEqual([
      { text: '1. ', bold: false },
      { text: 'Hook:', bold: true },
      { text: ' stop scrolling', bold: false },
    ]);
    expect(splitBold('a * b')).toEqual([{ text: 'a * b', bold: false }]);
  });
});

describe('without a localStorage (Node, private contexts)', () => {
  it('falls back to Plan and does not throw', () => {
    vi.stubGlobal('localStorage', undefined);
    try {
      expect(loadMode()).toBe('plan');
      expect(bypassAcknowledged()).toBe(false);
      expect(() => saveMode('auto')).not.toThrow();
      expect(() => acknowledgeBypass()).not.toThrow();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
