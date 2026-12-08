import { describe, expect, it } from 'vitest';
import { appendTranscript, micErrorMessage, pickVoiceMimeType } from './voice';

describe('voice input helpers', () => {
  it('picks the first recording format the browser supports', () => {
    expect(pickVoiceMimeType((t) => t === 'audio/mp4')).toBe('audio/mp4');
    expect(pickVoiceMimeType(() => true)).toBe('audio/webm;codecs=opus');
    expect(pickVoiceMimeType(() => false)).toBe('');
  });

  it('appends speech to the typed concept with one space', () => {
    expect(appendTranscript('', '  A fox at dawn. ')).toBe('A fox at dawn.');
    expect(appendTranscript('Cozy cafe  ', 'rain outside')).toBe('Cozy cafe rain outside');
    expect(appendTranscript('Keep me', '   ')).toBe('Keep me');
  });

  it('explains microphone errors plainly', () => {
    expect(micErrorMessage(new DOMException('x', 'NotAllowedError'))).toMatch(/blocked/);
    expect(micErrorMessage(new DOMException('x', 'NotFoundError'))).toMatch(/No microphone/);
    expect(micErrorMessage(new Error('Speech recognition is unavailable'))).toMatch(/unavailable/);
  });
});
