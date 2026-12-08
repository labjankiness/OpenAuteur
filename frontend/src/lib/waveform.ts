/** Audio peak extraction for timeline waveform thumbnails (decoded once per URL, cached). */
import { useEffect, useState } from 'react';

/** Peak buckets per second of audio. */
export const PEAKS_PER_SEC = 100;

export interface Peaks {
  /** Max absolute sample per bucket, 0..1, across all channels. */
  data: Float32Array;
  durationSec: number;
  /** Loudest bucket, used to normalise the drawing so quiet files are still readable. */
  max: number;
}

/** Reduce channel data to max-abs peaks, `perSec` buckets per second. Pure; unit-tested. */
export function computePeaks(channels: readonly Float32Array[], sampleRate: number, perSec = PEAKS_PER_SEC): Float32Array {
  const length = channels[0]?.length ?? 0;
  const bucket = Math.max(1, Math.floor(sampleRate / perSec));
  const out = new Float32Array(Math.ceil(length / bucket));
  for (const ch of channels) {
    for (let i = 0; i < length; i++) {
      const v = Math.abs(ch[i]);
      const b = (i / bucket) | 0;
      if (v > out[b]) out[b] = v;
    }
  }
  return out;
}

const cache = new Map<string, Promise<Peaks | null>>();

async function loadPeaks(url: string): Promise<Peaks | null> {
  try {
    const res = await fetch(url);
    if (!res.ok) return null;
    const buf = await res.arrayBuffer();
    // An OfflineAudioContext decodes without needing a user gesture or an audio device.
    const ctx = new OfflineAudioContext(1, 1, 44_100);
    const audio = await ctx.decodeAudioData(buf);
    const channels = Array.from({ length: audio.numberOfChannels }, (_, i) => audio.getChannelData(i));
    const data = computePeaks(channels, audio.sampleRate);
    return { data, durationSec: audio.duration, max: data.reduce((m, v) => (v > m ? v : m), 0) };
  } catch {
    return null; // undecodable or unreachable: the clip just shows no waveform
  }
}

export function getPeaks(url: string): Promise<Peaks | null> {
  let p = cache.get(url);
  if (!p) {
    p = loadPeaks(url);
    cache.set(url, p);
  }
  return p;
}

/** Peaks for a media URL (null while loading, when missing, or when the file can't be decoded). */
export function usePeaks(url: string | null): Peaks | null {
  const [peaks, setPeaks] = useState<{ url: string; peaks: Peaks | null } | null>(null);
  useEffect(() => {
    if (!url) return;
    let alive = true;
    void getPeaks(url).then((p) => alive && setPeaks({ url, peaks: p }));
    return () => {
      alive = false;
    };
  }, [url]);
  return peaks && peaks.url === url ? peaks.peaks : null;
}
