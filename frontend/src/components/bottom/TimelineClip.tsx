import { useEffect, useRef, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent } from 'react';
import { mediaUrl } from '../../lib/api';
import { duplicateClips, moveClips, snapCandidates, snapTime, transitionLength } from '../../lib/timelineOps';
import { PEAKS_PER_SEC, usePeaks } from '../../lib/waveform';
import { useTimelineStore } from '../../store/timelineStore';
import { AUDIO_TRACKS, type Clip, type Timeline, type TrackName, type Transition } from '../../types/timeline';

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

/** Canvases wider than this are drawn at reduced resolution (browser canvas size limits). */
const MAX_CANVAS_PX = 8192;

/**
 * Waveform of the clip's source audio from `source_in_sec`. Music beds loop in the export,
 * so their waveform repeats past the end of the file; other clips go flat after it.
 */
function Waveform({ clip, track, widthPx }: { clip: Clip; track: TrackName; widthPx: number }) {
  const peaks = usePeaks(mediaUrl(clip.source_path));
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas || !peaks || peaks.data.length === 0) return;
    const dpr = window.devicePixelRatio || 1;
    const w = Math.max(1, Math.min(MAX_CANVAS_PX, Math.round(widthPx * dpr)));
    const h = Math.max(1, Math.round(canvas.clientHeight * dpr));
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = 'rgba(255,255,255,0.7)';
    const loop = track === 'music';
    const n = peaks.data.length;
    const secPerPx = clip.duration_sec / w;
    const mid = h / 2;
    const norm = peaks.max > 0 ? 0.9 / peaks.max : 1;
    for (let x = 0; x < w; x++) {
      // Max over every bucket this pixel column covers, so zoomed-out views keep their transients.
      let a = Math.floor((clip.source_in_sec + x * secPerPx) * PEAKS_PER_SEC);
      const b = Math.max(a + 1, Math.floor((clip.source_in_sec + (x + 1) * secPerPx) * PEAKS_PER_SEC));
      let peak = 0;
      for (; a < b; a++) {
        const i = loop ? a % n : a;
        if (i >= n) break;
        if (peaks.data[i] > peak) peak = peaks.data[i];
      }
      const bar = Math.max(dpr * 0.5, peak * norm * mid);
      ctx.fillRect(x, mid - bar, 1, bar * 2);
    }
  }, [peaks, widthPx, clip.source_in_sec, clip.duration_sec, track]);
  if (!peaks) return null;
  return <canvas ref={ref} className="pointer-events-none absolute inset-x-0 bottom-0 top-1 h-[calc(100%-0.25rem)] w-full" />;
}

const TRANSITION_STYLE: Record<Exclude<Transition, 'none'>, { label: string; wedge: string }> = {
  crossfade: { label: 'Crossfade', wedge: 'bg-gradient-to-r from-white/60 to-white/10' },
  fade_black: { label: 'Fade from black', wedge: 'bg-gradient-to-r from-black/90 to-black/20' },
  dip_white: { label: 'Dip to white', wedge: 'bg-gradient-to-r from-white/90 to-white/30' },
  wipe_left: { label: 'Wipe left', wedge: 'bg-[linear-gradient(to_right,rgba(255,255,255,0.15)_50%,rgba(255,255,255,0.6)_50%)]' },
};

const fmtSec = (sec: number) => `${Math.round(sec * 100) / 100}s`;

/**
 * The clip's transition_in drawn to scale: a wedge as long as the transition (its
 * `transition_duration_sec`, capped at the clip length), tapering like a fade-in ramp, with the
 * transition's name on hover. Dragging its right edge changes the length (one undo step).
 */
function TransitionWedge({ clip, transition, zoom, locked }: { clip: Clip; transition: Exclude<Transition, 'none'>; zoom: number; locked: boolean }) {
  const { label, wedge } = TRANSITION_STYLE[transition];
  const len = transitionLength(clip);
  const resize = useRef<{ originX: number; start: number; moved: boolean } | null>(null);

  const onHandleDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || locked) return;
    e.stopPropagation(); // not a clip move/trim
    resize.current = { originX: e.clientX, start: clip.transition_duration_sec, moved: false };
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onHandleMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    const r = resize.current;
    if (!r) return;
    e.stopPropagation();
    const store = useTimelineStore.getState();
    if (!r.moved) {
      if (Math.abs(e.clientX - r.originX) < 2) return;
      store.checkpoint();
      r.moved = true;
    }
    store.setTransitionDuration(clip.id, r.start + (e.clientX - r.originX) / store.zoom, false);
  };
  const onHandleUp = (e: ReactPointerEvent<HTMLDivElement>) => {
    e.stopPropagation();
    resize.current = null;
    if (e.currentTarget.hasPointerCapture(e.pointerId)) e.currentTarget.releasePointerCapture(e.pointerId);
  };

  return (
    <div
      className="group/tr absolute left-0 top-1 bottom-0"
      style={{ width: Math.max(6, len * zoom) }}
      title={`${label} in · ${fmtSec(len)}`}
      data-transition={transition}
    >
      <div className={`absolute inset-0 ${wedge} [clip-path:polygon(0_0,100%_0,0_100%)]`} />
      <span className="pointer-events-none absolute left-1 bottom-0.5 hidden whitespace-nowrap rounded bg-black/80 px-1 text-[9px] text-white group-hover/tr:block">
        {label} · {fmtSec(len)}
      </span>
      {!locked && (
        <div
          data-transition-handle
          title="Drag to change the transition length"
          className="absolute inset-y-0 -right-1 w-2 cursor-col-resize bg-white/0 hover:bg-yellow-300/70"
          onPointerDown={onHandleDown}
          onPointerMove={onHandleMove}
          onPointerUp={onHandleUp}
          onPointerCancel={onHandleUp}
        />
      )}
    </div>
  );
}

type DragMode = 'move' | 'trim-start' | 'trim-end';
const EDGE_PX = 6;
const SNAP_PX = 8;

export function TimelineClip({ clip, track, locked }: { clip: Clip; track: TrackName; locked: boolean }) {
  const zoom = useTimelineStore((s) => s.zoom);
  const selected = useTimelineStore((s) => s.selectedClipIds.includes(clip.id));
  const primary = useTimelineStore((s) => s.selectedClipId === clip.id);
  const drag = useRef<{
    mode: DragMode;
    originX: number;
    start: number;
    end: number;
    candidates: number[];
    moved: boolean;
    /** Group drag: every selected clip moves with this one, from the timeline as it was at pointer-down. */
    group: { ids: string[]; base: Timeline } | null;
    /** Alt-drag: these clips are copied on the first movement and the copies are dragged instead. */
    duplicate: string[] | null;
  } | null>(null);

  const onPointerDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.stopPropagation();
    const store = useTimelineStore.getState();
    if (e.shiftKey) {
      // Shift-click toggles the clip in the multi-selection (no drag).
      store.selectClip(clip.id, true);
      return;
    }
    const rect = e.currentTarget.getBoundingClientRect();
    const offset = e.clientX - rect.left;
    const mode: DragMode = offset < EDGE_PX ? 'trim-start' : rect.right - e.clientX < EDGE_PX ? 'trim-end' : 'move';
    // Pressing on a clip that is part of a multi-selection drags the whole selection.
    const group = mode === 'move' && store.selectedClipIds.length > 1 && store.selectedClipIds.includes(clip.id);
    if (!group) store.selectClip(clip.id);
    if (locked) return;
    const ids = group ? [...store.selectedClipIds] : [clip.id];
    drag.current = {
      mode,
      originX: e.clientX,
      start: clip.start_sec,
      end: clip.start_sec + clip.duration_sec,
      // Alt-drag snaps the copies to everything, including the originals they were copied from.
      candidates: snapCandidates(store.timeline, e.altKey && mode === 'move' ? null : group ? ids : clip.id, store.playhead),
      moved: false,
      group: group ? { ids, base: store.timeline } : null,
      duplicate: e.altKey && mode === 'move' ? ids : null,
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
      if (d.duplicate) {
        // Alt-drag: leave the originals in place and drag fresh copies of them.
        const { timeline, ids } = duplicateClips(store.timeline, d.duplicate, 0);
        store.setTimeline(timeline, false);
        store.selectClips(ids);
        d.group = { ids, base: timeline };
      }
    }
    const threshold = store.snap ? SNAP_PX / store.zoom : 0;
    const snap = (t: number) => (store.snap ? snapTime(t, d.candidates, threshold) : t);
    if (d.mode === 'move') {
      const len = d.end - d.start;
      let start = snap(d.start + dt);
      const snappedEnd = snap(d.start + dt + len);
      if (start === d.start + dt && snappedEnd !== d.start + dt + len) start = snappedEnd - len;
      if (d.group) store.setTimeline(moveClips(d.group.base, d.group.ids, start - d.start), false);
      else store.moveClip(clip.id, start, false);
    } else if (d.mode === 'trim-start') {
      store.trimClip(clip.id, 'start', snap(d.start + dt), false);
    } else {
      store.trimClip(clip.id, 'end', snap(d.end + dt), false);
    }
  };

  const onPointerUp = (e: ReactPointerEvent<HTMLDivElement>) => {
    // A plain click (no drag) on a clip inside a multi-selection selects just that clip.
    if (drag.current?.group && !drag.current.moved) useTimelineStore.getState().selectClip(clip.id);
    drag.current = null;
    if (e.currentTarget.hasPointerCapture(e.pointerId)) e.currentTarget.releasePointerCapture(e.pointerId);
  };

  const onContextMenu = (e: ReactMouseEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    const store = useTimelineStore.getState();
    // Right-clicking outside the current selection selects just this clip (like a click).
    if (!store.selectedClipIds.includes(clip.id)) store.selectClip(clip.id);
    const rect = e.currentTarget.getBoundingClientRect();
    store.openClipMenu({ x: e.clientX, y: e.clientY, clipId: clip.id, time: clip.start_sec + (e.clientX - rect.left) / store.zoom });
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
      onContextMenu={onContextMenu}
      className={`group absolute top-1 bottom-1 select-none overflow-hidden rounded border text-[10px] text-white ${
        TRACK_COLORS[track]
      } ${selected ? (primary ? 'ring-2 ring-white' : 'ring-2 ring-sky-300/80') : ''} ${locked ? 'cursor-not-allowed opacity-60' : 'cursor-grab active:cursor-grabbing'}`}
      style={{ left: clip.start_sec * zoom, width }}
    >
      <div className={`h-1 w-full ${STATUS_STRIPE[clip.status]}`} />
      {AUDIO_TRACKS.includes(track) && clip.source_path && <Waveform clip={clip} track={track} widthPx={width} />}
      <div className="relative truncate px-1.5 pt-0.5 font-medium">{label}</div>
      {clip.transition_in !== 'none' && <TransitionWedge clip={clip} transition={clip.transition_in} zoom={zoom} locked={locked} />}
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
