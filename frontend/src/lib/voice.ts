/** Helpers for voice input in the Showrunner chat (see components/left/VoiceButton.tsx). */

/** Recording formats in order of preference; FFmpeg on the backend reads all of them. */
export const VOICE_MIME_TYPES = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'];

/** The first format this browser can record, or '' to let the browser choose. */
export function pickVoiceMimeType(isSupported: (type: string) => boolean): string {
  return VOICE_MIME_TYPES.find((t) => isSupported(t)) ?? '';
}

/** Whether this page can record the microphone at all (needs https or localhost). */
export function canRecordVoice(): boolean {
  return (
    typeof window !== 'undefined' &&
    typeof window.MediaRecorder !== 'undefined' &&
    typeof navigator !== 'undefined' &&
    !!navigator.mediaDevices?.getUserMedia
  );
}

/** Add spoken text to what is already typed, with one space between them. */
export function appendTranscript(current: string, spoken: string): string {
  const said = spoken.trim();
  if (!said) return current;
  const typed = current.replace(/\s+$/, '');
  return typed ? `${typed} ${said}` : said;
}

/** A short, plain reason for a microphone error. */
export function micErrorMessage(err: unknown): string {
  const name = err instanceof DOMException || err instanceof Error ? err.name : '';
  if (name === 'NotAllowedError' || name === 'SecurityError') return 'Microphone access was blocked. Allow it in the browser to talk to the Showrunner.';
  if (name === 'NotFoundError' || name === 'OverconstrainedError') return 'No microphone was found.';
  if (name === 'NotReadableError') return 'The microphone is in use by another app.';
  return err instanceof Error && err.message ? err.message : 'Voice input failed.';
}
