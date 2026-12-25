import { describe, expect, it } from 'vitest';
import { lengthFromText } from './lengthFromText';

describe('lengthFromText', () => {
  it.each([
    ['A 5-second YouTube Short of a cat slowly blinking', 5],
    ['make a 30 s reel', 30],
    ['a 15s TikTok', 15],
    ['ten second clip of rain', 10],
    ['a one minute explainer', 60],
    ['1 minute 30 seconds about coffee', 90],
    ['half a minute of waves', 30],
    ['a 2 min video', 120],
    ['a video 1:30 long', 90],
    ['a forty-five second ad', 45],
  ])('%s -> %i', (text, sec) => expect(lengthFromText(text)).toBe(sec));

  it.each([
    'cats playing in boxes',
    '3 scenes of 5 seconds each',
    'wait a second, cats in boxes',
    'post it at 3:16 a.m.',
    'a 2 hour documentary', // no unit we read
    'show 3 scenes',
    'a 1 second video', // below the 2 s minimum
  ])('%s -> null', (text) => expect(lengthFromText(text)).toBeNull());
});
