import { useRef, type PointerEvent as ReactPointerEvent } from 'react';
import { snapCandidates, snapTime } from '../../lib/timelineOps';
import { useTimelineStore } from '../../store/timelineStore';
import type { Clip, TrackName } from '../../types/timeline';

const TRACK_COLORS: Record<TrackName, string> = {
  overlay_text: 'bg-fuchsia-700/80 border-fuchsia-400',
  b_roll: 'bg-teal-700/80 border-teal-400',
  video_main: 'bg-indigo-700/80 border-indigo-400',
  voiceover: 'bg-amber-700/80 border-amber-400',
  sfx: 'bg-orange-800/80 border-orange-400',
  music: 'bg-emerald-800/80 border-emerald-400',
};

const STATUS_STRIPE: Record<Clip['status'], string> = {
  planned: 'bg-zinc-400/50',
  queued: 'bg-amber-300',
  generating: 'bg-sky-300 animate-pulse',
  ready: 'bg-emerald-300',
  failed: 'bg-rose-400',
};

type DragMode = 'move' | 'trim-start' | 'trim-end';
const EDGE_PX = 6;
const SNAP_PX = 8;

export function TimelineClip({ clip, track, locked }: { clip: Clip; track: TrackName; locked: boolean }) {
  const zoom = useTimelineStore((s) => s.zoom);
  const selected = useTimelineStore((s) => s.selectedClipId === clip.id);
  const drag = useRef<{ mode: DragMode; originX: number; start: number; end: number; candidates: number[]; moved: boolean } | null>(
    null,
  );

  const onPointerDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.stopPropagation();
    const store = useTimelineStore.getState();
    store.selectClip(clip.id);
    if (locked) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const offset = e.clientX - rect.left;
    const mode: DragMode = offset < EDGE_PX ? 'trim-start' : rect.right - e.clientX < EDGE_PX ? 'trim-end' : 'move';
    drag.current = {
      mode,
      originX: e.clientX,
      start: clip.start_sec,
      end: clip.start_sec + clip.duration_sec,
      candidates: snapCandidates(store.timeline, clip.id, store.playhead),
      moved: false,
    };
    e.currentTarget.setPointerCapture(e.pointerId);
  };

  const onPointerMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (!d) return;
    const store = useTimelineStore.getState();
    const dt = (e.clientX - d.originX) / store.zoom;
    if (!d.moved) {
      if (Math.abs(e.clientX - d.originX) < 2) return;
      store.checkpoint(); // one undo step per gesture
      d.moved = true;
    }
    const threshold = store.snap ? SNAP_PX / store.zoom : 0;
    const snap = (t: number) => (store.snap ? snapTime(t, d.candidates, threshold) : t);
    if (d.mode === 'move') {
      const len = d.end - d.start;
      let start = snap(d.start + dt);
      const snappedEnd = snap(d.start + dt + len);
      if (start === d.start + dt && snappedEnd !== d.start + dt + len) start = snappedEnd - len;
      store.moveClip(clip.id, start, false);
    } else if (d.mode === 'trim-start') {
      store.trimClip(clip.id, 'start', snap(d.start + dt), false);
    } else {
      store.trimClip(clip.id, 'end', snap(d.end + dt), false);
    }
  };

  const onPointerUp = (e: ReactPointerEvent<HTMLDivElement>) => {
    drag.current = null;
    if (e.currentTarget.hasPointerCapture(e.pointerId)) e.currentTarget.releasePointerCapture(e.pointerId);
  };

  const label = clip.text || clip.prompt || clip.id;
  const width = Math.max(4, clip.duration_sec * zoom);

  return (
    <div
      role="button"
      tabIndex={-1}
      title={`${clip.id} · ${clip.type} · ${clip.status}\n${label}`}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      className={`group absolute top-1 bottom-1 select-none overflow-hidden rounded border text-[10px] text-white ${
        TRACK_COLORS[track]
      } ${selected ? 'ring-2 ring-white' : ''} ${locked ? 'cursor-not-allowed opacity-60' : 'cursor-grab active:cursor-grabbing'}`}
      style={{ left: clip.start_sec * zoom, width }}
    >
      <div className={`h-1 w-full ${STATUS_STRIPE[clip.status]}`} />
      <div className="truncate px-1.5 pt-0.5 font-medium">{label}</div>
      {clip.transition_in !== 'none' && (
        <div className="absolute left-0 top-1 bottom-0 w-3 bg-gradient-to-r from-white/40 to-transparent" title={clip.transition_in} />
      )}
      {clip.keyframes.map((k) => (
        <div
          key={k.time_sec}
          className="absolute bottom-0.5 h-1.5 w-1.5 -translate-x-1/2 rotate-45 bg-yellow-300"
          style={{ left: k.time_sec * zoom }}
        />
      ))}
      {!locked && (
        <>
          <div className="absolute inset-y-0 left-0 w-1.5 cursor-ew-resize bg-white/0 group-hover:bg-white/30" />
          <div className="absolute inset-y-0 right-0 w-1.5 cursor-ew-resize bg-white/0 group-hover:bg-white/30" />
        </>
      )}
    </div>
  );
}
