import { useEffect } from 'react';
import { timelineDuration } from '../lib/timelineOps';
import { useTimelineStore } from '../store/timelineStore';

/** Advances the playhead with requestAnimationFrame while playing; stops at the end. */
export function usePlayback() {
  const isPlaying = useTimelineStore((s) => s.isPlaying);
  useEffect(() => {
    if (!isPlaying) return;
    let frame = 0;
    let last = performance.now();
    const tick = (now: number) => {
      const dt = (now - last) / 1000;
      last = now;
      const { playhead, timeline, setPlayhead, setPlaying } = useTimelineStore.getState();
      const end = timelineDuration(timeline);
      const next = playhead + dt;
      if (end <= 0 || next >= end) {
        setPlayhead(Math.max(0, end));
        setPlaying(false);
        return;
      }
      setPlayhead(next);
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [isPlaying]);
}
