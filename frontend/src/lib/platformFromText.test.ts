import { describe, expect, it } from 'vitest';
import { platformFromText } from './platformFromText';

describe('platformFromText', () => {
  it.each([
    ['A 5S YouTube Short of a cat blinking', 'youtube_shorts'],
    ['a youtube shorts video about cats', 'youtube_shorts'],
    ['YT short, 30 seconds', 'youtube_shorts'],
    ['a TikTok about study tips', 'tiktok'],
    ['make a tik tok', 'tiktok'],
    ['an Instagram Reel for my bakery', 'instagram_reels'],
    ['IG reels clip', 'instagram_reels'],
    ['a reel for Instagram', 'instagram_reels'],
    ['a 10 minute YouTube video essay', 'youtube'],
    ['a YouTube Short, like the ones on my YouTube channel', 'youtube_shorts'],
  ])('%s -> %s', (text, want) => expect(platformFromText(text)).toBe(want));

  it.each(['a short video of a cat', 'a 30 second ad', 'for TikTok and YouTube Shorts', 'a reel of my holiday'])(
    'none or ambiguous: %s',
    (text) => expect(platformFromText(text)).toBeNull(),
  );
});
