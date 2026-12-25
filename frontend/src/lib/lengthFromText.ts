/** The video length a message asks for ("a 5-second Short", "30 s", "1 minute 30 seconds", "1:30 long"), in
 * seconds, or null when it names none (or only a per-scene length). The chat uses it to fill the length box, so
 * the user says the length once. */
const WORDS: Record<string, number> = {
  a: 1, an: 1, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10,
  eleven: 11, twelve: 12, fifteen: 15, twenty: 20, thirty: 30, forty: 40, 'forty-five': 45, fortyfive: 45,
  fifty: 50, sixty: 60, ninety: 90,
};
const NUM = String.raw`(\d+(?:\.\d+)?|a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty-five|forty|fifty|sixty|ninety)`;
const MIN_RE = new RegExp(String.raw`\b(half(?:\s+a)?|${NUM})[\s-]*(?:minutes?|mins?)\b`, 'i');
const SEC_RE = new RegExp(String.raw`\b${NUM}[\s-]*(?:seconds?|secs?|s)\b(?!\s*(?:each|per|a\s+scene|apiece))`, 'i');
const CLOCK_RE = /\b(\d{1,2}):([0-5]\d)\b(?!\s*(?:a\.?m|p\.?m|o'?clock))/i;
const PER_SCENE_RE = /(?:seconds?|secs?|\bs)\s*(?:each|per\s+(?:scene|clip|shot)|a\s+scene|apiece)/i;

function num(word: string): number | null {
  const w = word.toLowerCase();
  if (/^\d/.test(w)) return Number(w);
  return WORDS[w] ?? null;
}

export function lengthFromText(text: string, min = 2, max = 600): number | null {
  let total = 0;
  const m = MIN_RE.exec(text);
  if (m) {
    const n = /^half/i.test(m[1]) ? 0.5 : num(m[1]);
    if (n != null) total += n * 60;
  }
  const s = SEC_RE.exec(text);
  if (s) {
    const n = num(s[1]);
    // "a second" is a phrase ("wait a second"), not a length.
    if (n != null && !/^an?$/i.test(s[1])) total += n;
  }
  if (!total) {
    if (PER_SCENE_RE.test(text) && !m) return null;
    const c = CLOCK_RE.exec(text);
    if (c && /long|video|short|clip|reel|length|duration/i.test(text)) total = Number(c[1]) * 60 + Number(c[2]);
  }
  if (!total) return null;
  const rounded = Math.round(total);
  return rounded >= min && rounded <= max ? rounded : null;
}
