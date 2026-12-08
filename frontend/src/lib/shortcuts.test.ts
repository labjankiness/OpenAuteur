import { describe, expect, it } from 'vitest';
import hookSource from '../hooks/useKeyboardShortcuts.ts?raw';
import { SHORTCUT_GROUPS } from './shortcuts';

/** How each `case '<key>'` in the keyboard hook is written on the "?" sheet. */
const SHEET_LABEL: Record<string, string> = {
  ' ': 'Space',
  c: 'C',
  s: 'S',
  z: 'Shift+Z',
  m: 'M',
  '[': '[',
  ']': ']',
  delete: 'Delete',
  backspace: 'Backspace',
  '=': '=',
  '+': '+',
  '-': '-',
  arrowleft: '←',
  arrowright: '→',
  home: 'Home',
  end: 'End',
  escape: 'Esc',
};

describe('shortcut sheet', () => {
  const listed = new Set(SHORTCUT_GROUPS.flatMap((g) => g.items.flatMap((i) => i.keys)));

  it('lists every plain key the keyboard hook handles', () => {
    const cases = [...hookSource.matchAll(/case '([^']+)':/g)].map((m) => m[1]);
    expect(cases.length).toBeGreaterThan(10);
    for (const key of cases) {
      expect(SHEET_LABEL[key], `no sheet label mapping for case '${key}'`).toBeDefined();
      expect(listed.has(SHEET_LABEL[key]), `"${SHEET_LABEL[key]}" missing from the sheet`).toBe(true);
    }
  });

  it('lists the modifier shortcuts and gestures', () => {
    for (const k of ['Alt+←', 'Alt+→', 'Shift+Delete', 'Ctrl+C', 'Ctrl+X', 'Ctrl+V', 'Ctrl+Shift+V', 'Ctrl+Z', 'Ctrl+Y', 'Ctrl+S', '?', 'Alt+drag']) {
      expect(listed.has(k), k).toBe(true);
    }
  });
});
