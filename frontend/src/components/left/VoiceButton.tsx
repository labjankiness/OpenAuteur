import { useEffect, useRef, useState } from 'react';
import { api } from '../../lib/api';
import { canRecordVoice, micErrorMessage, pickVoiceMimeType } from '../../lib/voice';

const MAX_RECORD_SEC = 120;

type VoiceState = 'idle' | 'recording' | 'transcribing';

/**
 * Click to talk, click again to stop: the clip is transcribed by the local Whisper on the
 * backend and handed to ``onText``. Hidden when the page can't record (no https / old browser).
 */
export function VoiceButton({
  onText,
  onError,
  disabled = false,
}: {
  onText: (text: string) => void;
  onError: (message: string | null) => void;
  disabled?: boolean;
}) {
  const [state, setState] = useState<VoiceState>('idle');
  const [seconds, setSeconds] = useState(0);
  const recorder = useRef<MediaRecorder | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const chunks = useRef<Blob[]>([]);
  const timer = useRef<number | null>(null);

  const release = () => {
    if (timer.current !== null) window.clearInterval(timer.current);
    timer.current = null;
    stream.current?.getTracks().forEach((t) => t.stop());
    stream.current = null;
  };

  // Let go of the microphone if the chat unmounts mid-recording.
  useEffect(
    () => () => {
      if (recorder.current?.state === 'recording') {
        recorder.current.onstop = null;
        recorder.current.stop();
      }
      release();
    },
    [],
  );

  const stop = () => {
    if (recorder.current?.state === 'recording') recorder.current.stop();
  };

  const start = async () => {
    onError(null);
    try {
      const media = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      stream.current = media;
      const mimeType = pickVoiceMimeType((t) => MediaRecorder.isTypeSupported(t));
      const rec = new MediaRecorder(media, mimeType ? { mimeType } : undefined);
      chunks.current = [];
      rec.ondataavailable = (e) => {
        if (e.data.size > 0) chunks.current.push(e.data);
      };
      rec.onstop = async () => {
        release();
        const blob = new Blob(chunks.current, { type: rec.mimeType || mimeType || 'audio/webm' });
        if (blob.size === 0) {
          setState('idle');
          return;
        }
        setState('transcribing');
        try {
          const { text } = await api.transcribeVoice(blob);
          if (text.trim()) onText(text);
          else onError("Didn't catch that. Try again a little closer to the mic.");
        } catch (err) {
          onError(micErrorMessage(err));
        } finally {
          setState('idle');
        }
      };
      recorder.current = rec;
      rec.start();
      setSeconds(0);
      setState('recording');
      timer.current = window.setInterval(() => {
        setSeconds((s) => {
          if (s + 1 >= MAX_RECORD_SEC) stop();
          return s + 1;
        });
      }, 1000);
    } catch (err) {
      release();
      setState('idle');
      onError(micErrorMessage(err));
    }
  };

  if (!canRecordVoice()) return null;

  const recording = state === 'recording';
  const busy = state === 'transcribing';
  const label = recording ? `Stop and transcribe (${seconds}s)` : busy ? 'Transcribing…' : 'Speak your concept';
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={recording}
      title={recording ? 'Click to stop. Your words are transcribed on this PC.' : 'Click and speak, then click again to stop'}
      disabled={busy || (disabled && !recording)}
      onClick={() => (recording ? stop() : void start())}
      className={`inline-flex h-6 shrink-0 items-center gap-1 rounded px-1.5 text-xs transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${
        recording ? 'animate-pulse bg-red-600 text-white' : 'bg-zinc-800 text-zinc-300 hover:bg-zinc-700'
      }`}
    >
      <svg viewBox="0 0 24 24" className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth={2} aria-hidden="true">
        <rect x="9" y="3" width="6" height="11" rx="3" />
        <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
      </svg>
      {recording ? `${seconds}s` : busy ? '…' : null}
    </button>
  );
}
