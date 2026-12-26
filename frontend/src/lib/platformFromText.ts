import type { PlatformPreset } from '../types/timeline';

/** The platform a message names ("a YouTube Short", "for TikTok", "IG reel"), or null when it names none or
 * several. The chat uses it so "make a YouTube Short" gets a 9:16 Shorts frame without picking the pill too.
 * "YouTube" alone is the wide 16:9 preset; "short" alone (no YouTube) is not a platform. */
const RULES: [PlatformPreset, RegExp][] = [
  ['youtube_shorts', /\b(?:youtube|yt)[\s-]*shorts?\b/i],
  ['tiktok', /\btik[\s-]*toks?\b/i],
  ['instagram_reels', /\b(?:(?:instagram|insta|ig)[\s-]*reels?|reels?\s+(?:for|on)\s+(?:instagram|insta|ig)|instagram)\b/i],
  ['youtube', /\b(?:youtube|yt)\b(?![\s-]*shorts?\b)/i],
];

export function platformFromText(text: string): PlatformPreset | null {
  const found = RULES.filter(([, re]) => re.test(text)).map(([id]) => id);
  // "a YouTube Short ... like my YouTube channel" names both forms of YouTube: Shorts is the specific one.
  const unique = found.includes('youtube_shorts') ? found.filter((id) => id !== 'youtube') : found;
  return unique.length === 1 ? unique[0] : null;
}
