/**
 * Showrunner modes: how far a request goes before you step in (like an AI coding tool's permission modes).
 *
 * - chat:   brainstorm only; no plan is drafted and nothing renders.
 * - plan:   draft a plan, you edit and approve it (the default, CLAUDE.md rule 2).
 * - auto:   draft a plan and approve it after a visible countdown you can stop.
 * - bypass: approve the drafted plan at once, no review card.
 *
 * Every mode that renders still goes through POST /api/plan/approve; the modes only change who clicks it
 * in this app. MCP clients (LM Studio, Claude Desktop) are not affected: they always need approval.
 * Bypass is never remembered: the app starts in Plan again after a restart.
 */
export type ShowrunnerMode = 'chat' | 'plan' | 'auto' | 'bypass';

export interface ModeInfo {
  id: ShowrunnerMode;
  label: string;
  /** One line for tooltips and the picker. */
  description: string;
}

export const MODES: ModeInfo[] = [
  { id: 'chat', label: 'Chat', description: 'Talk the idea through. No plan, nothing renders.' },
  { id: 'plan', label: 'Plan', description: 'Draft a plan you edit and approve before anything renders.' },
  { id: 'auto', label: 'Auto', description: 'Draft a plan, then start it after a short countdown you can stop.' },
  { id: 'bypass', label: 'Bypass', description: 'Skip the review: start rendering as soon as the plan is drafted.' },
];

export const AUTO_APPROVE_SECONDS = 10;
/** The browser's localStorage; undefined where there is none (Node 22 without --localstorage-file, tests). */
function defaultStorage(): Storage | undefined {
  try {
    return typeof localStorage === 'undefined' ? undefined : localStorage;
  } catch {
    return undefined;
  }
}

const MODE_KEY = 'openauteur.showrunnerMode';
const BYPASS_ACK_KEY = 'openauteur.bypassAcknowledged';

export function isMode(value: unknown): value is ShowrunnerMode {
  return MODES.some((m) => m.id === value);
}

/** The mode to start in: the last one used, except Bypass, which always falls back to Plan. */
export function loadMode(storage: Pick<Storage, 'getItem'> | undefined = defaultStorage()): ShowrunnerMode {
  try {
    const stored = storage?.getItem(MODE_KEY);
    return isMode(stored) && stored !== 'bypass' ? stored : 'plan';
  } catch {
    return 'plan';
  }
}

export function saveMode(mode: ShowrunnerMode, storage: Pick<Storage, 'setItem'> | undefined = defaultStorage()): void {
  try {
    storage?.setItem(MODE_KEY, mode === 'bypass' ? 'plan' : mode);
  } catch {
    /* private mode / storage full: the mode just isn't remembered */
  }
}

/** Bypass shows a one-time warning; after the user confirms it once, switching to it is direct. */
export function bypassAcknowledged(storage: Pick<Storage, 'getItem'> | undefined = defaultStorage()): boolean {
  try {
    return storage?.getItem(BYPASS_ACK_KEY) === '1';
  } catch {
    return false;
  }
}

export function acknowledgeBypass(storage: Pick<Storage, 'setItem'> | undefined = defaultStorage()): void {
  try {
    storage?.setItem(BYPASS_ACK_KEY, '1');
  } catch {
    /* ignore */
  }
}

/** Seconds left on the Auto countdown (0 when due), rounded up so it never shows "0" while still waiting. */
export function secondsLeft(dueAt: number, now: number): number {
  return Math.max(0, Math.ceil((dueAt - now) / 1000));
}

/** Label of the send button for a mode (Beginner mode says "Make video", Pro mode names the step). */
export function sendLabel(mode: ShowrunnerMode, pro: boolean): string {
  if (mode === 'chat') return 'Send';
  if (mode === 'bypass') return '▶ Make video now';
  if (mode === 'auto') return pro ? 'Plan & start' : '▶ Make video';
  return pro ? 'Plan' : '▶ Make video';
}

export function placeholder(mode: ShowrunnerMode): string {
  return mode === 'chat'
    ? 'Ask for hooks, scripts or titles. Nothing renders in Chat mode…'
    : 'Describe your video concept, or click the mic and say it…';
}

/** "**Hook:** text" -> [{bold, "Hook:"}, {plain, " text"}]. Unpaired asterisks stay as they are. */
export function splitBold(text: string): { text: string; bold: boolean }[] {
  const parts: { text: string; bold: boolean }[] = [];
  const re = /\*\*([^*\n]+?)\*\*/g;
  let last = 0;
  for (let m = re.exec(text); m; m = re.exec(text)) {
    if (m.index > last) parts.push({ text: text.slice(last, m.index), bold: false });
    parts.push({ text: m[1], bold: true });
    last = m.index + m[0].length;
  }
  if (last < text.length) parts.push({ text: text.slice(last), bold: false });
  return parts;
}
