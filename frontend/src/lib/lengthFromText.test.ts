import { describe, expect, it } from 'vitest';
import { formatLength, lengthFromText } from './lengthFromText';

describe('lengthFromText', () => {
  it.each([
    ['A 5-second YouTube Short of a cat slowly blinking', 5],
    ['make a 30 s reel', 30],
    ['a 15s TikTok', 15],
    ['a 5S clip', 5],
    ['20 SECS of rain', 20],
    ['ten second clip of rain', 10],
    ['a one minute explainer', 60],
    ['1 MIN about coffee', 60],
    ['2 mins of waves', 120],
    ['a 1.5 minute video', 90],
    ['1 minute 30 seconds about coffee', 90],
    ['1m30s timelapse', 90],
    ['half a minute of waves', 30],
    ['a video 1:30 long', 90],
    ['a forty-five second ad', 45],
    ['10 HR stream of a fireplace', 36000],
    ['a 2 hrs documentary', 7200],
    ['1h 30m', 5400],
    ['an hour of rain sounds', 3600],
  ])('%s -> %i', (text, sec) => expect(lengthFromText(text)).toBe(sec));

  it.each([
    'cats playing in boxes',
    '3 scenes of 5 seconds each',
    '4 shots, 3 s per scene',
    'wait a second, cats in boxes',
    'post it at 3:16 a.m.',
    'show 3 scenes',
    'a 1 second video', // below the 2 s minimum
    'my 3 kids and 2 dogs',
    'shot on a 50mm lens', // "mm" is not minutes
  ])('%s -> null', (text) => expect(lengthFromText(text)).toBeNull());
});

describe('formatLength', () => {
  it('reads naturally', () => {
    expect(formatLength(5)).toBe('5 s');
    expect(formatLength(90)).toBe('1 min 30 s');
    expect(formatLength(36000)).toBe('10 h');
  });
});
