/** The video length a message asks for, in seconds, or null when it names none (or only a per-scene length).
 *
 * Reads numbers or number words with any common unit spelling, in any letter case:
 * "5s", "5 S", "5-second", "5 secs", "1 MIN", "2 mins", "1.5 minutes", "half a minute", "10 HR", "2 hrs",
 * "1 hour", combinations ("1 min 30 s", "1m30s", "1h 30m") and "1:30 long". The chat uses it to fill the length
 * box, so the user says the length once. Longer than the app's limit is returned as-is: the caller caps it and
 * says so. */
const WORDS: Record<string, number> = {
  a: 1, an: 1, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10,
  eleven: 11, twelve: 12, fifteen: 15, twenty: 20, thirty: 30, forty: 40, 'forty-five': 45, fifty: 50,
  sixty: 60, ninety: 90,
};
const NUM = String.raw`(\d+(?:[.,]\d+)?|half(?:\s+an?)?|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty-five|forty|fifty|sixty|ninety)`;
const UNIT = String.raw`(hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)`;
// A number and a unit, e.g. "10 HR", "5-second", "1m". Single letters (h/m/s) only right after digits.
const PART = new RegExp(String.raw`(?<![\d.]|[a-gi-ln-rt-z_])${NUM}[\s-]*${UNIT}(?![a-z])`, 'gi');
const PER_SCENE = /^\s*(?:each|per\s+(?:scene|clip|shot)|a\s+(?:scene|clip|shot)|apiece)\b/i;
const CLOCK_RE = /\b(\d{1,2}):([0-5]\d)\b(?!\s*(?:a\.?\s?m|p\.?\s?m|o'?clock))/i;
const LENGTH_WORDS = /long|video|short|clip|reel|length|duration|tiktok|ad\b/i;

const UNIT_SEC: Record<string, number> = { h: 3600, m: 60, s: 1 };

function num(word: string): number | null {
  const w = word.toLowerCase().replace(',', '.');
  if (/^\d/.test(w)) return Number(w);
  if (w.startsWith('half')) return 0.5;
  return WORDS[w] ?? null;
}

export function lengthFromText(text: string, min = 2): number | null {
  let total = 0;
  let found = false;
  for (const match of text.matchAll(PART)) {
    const [whole, rawNum, rawUnit] = match;
    const unit = rawUnit.toLowerCase();
    const n = num(rawNum);
    if (n == null) continue;
    const isWord = !/^\d/.test(rawNum);
    // Bare letters only count after digits ("5s", "1m", "10h"), and "a second" / "a minute ago" are phrases.
    if (unit.length === 1 && isWord) continue;
    if (/^an?$/i.test(rawNum) && unit.startsWith('s')) continue;
    if (PER_SCENE.test(text.slice((match.index ?? 0) + whole.length))) continue;
    total += n * UNIT_SEC[unit[0]];
    found = true;
  }
  if (!found) {
    const c = CLOCK_RE.exec(text);
    if (c && LENGTH_WORDS.test(text)) total = Number(c[1]) * 60 + Number(c[2]);
  }
  if (!total) return null;
  const rounded = Math.round(total);
  return rounded >= min ? rounded : null;
}

/** "5 s", "1 min 30 s", "10 h". */
export function formatLength(sec: number): string {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = Math.round(sec % 60);
  return [h ? `${h} h` : '', m ? `${m} min` : '', s || (!h && !m) ? `${s} s` : ''].filter(Boolean).join(' ');
}
