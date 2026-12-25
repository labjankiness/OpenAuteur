import { describe, expect, it } from 'vitest';
import { etaText, friendlyExportMessage } from './jobMessages';

describe('friendlyExportMessage', () => {
  it('hides the FFmpeg path and encoder name', () => {
    expect(friendlyExportMessage('Encoding with C:/Users/x/ffmpeg-9.1/bin/ffmpeg.EXE')).toBe('Encoding video…');
    expect(friendlyExportMessage('Encoding 30.0s with h264_nvenc')).toBe('Encoding video…');
    expect(friendlyExportMessage('Encoding 42%')).toBe('Encoding video… 42%');
  });
  it('keeps warnings and errors as they are', () => {
    const warning = 'This video is 200 s long; the tiktok preset allows at most 180 s.';
    expect(friendlyExportMessage(warning)).toBe(warning);
  });
});


describe('etaText', () => {
  it('formats the time left', () => {
    expect(etaText(null)).toBeNull();
    expect(etaText(30)).toBe('under a minute left');
    expect(etaText(8 * 60)).toBe('about 8 min left');
    expect(etaText(85 * 60, true)).toBe('about 1 h 25 min left (rough guess)');
  });
});
