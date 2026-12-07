import { useRef, type DragEvent, type PointerEvent as ReactPointerEvent } from 'react';
import { TRACK_ACCEPTS, TRACK_LABELS, formatTimecode, timelineDuration } from '../../lib/timelineOps';
import { useShowrunnerStore } from '../../store/showrunnerStore';
import { MAX_ZOOM, MIN_ZOOM, useTimelineStore } from '../../store/timelineStore';
import type { MediaItem } from '../../types/api';
import { TRACK_NAMES, type TrackName } from '../../types/timeline';
import { mediaUrl } from '../../lib/api';
import { MEDIA_DRAG_TYPE } from '../left/MediaBin';
import { Button, ProgressBar, ToggleButton } from '../ui';
import { TimelineClip } from './TimelineClip';

const HEADER_W = 176;
const RULER_H = 24;
const TRACK_H = 40;
const TAIL_SEC = 10; // empty space after the last clip

function rulerStep(zoom: number): number {
  const steps = [0.5, 1, 2, 5, 10, 15, 30, 60];
  return steps.find((s) => s * zoom >= 60) ?? 120;
}

function Toolbar() {
  const zoom = useTimelineStore((s) => s.zoom);
  const snap = useTimelineStore((s) => s.snap);
  const canUndo = useTimelineStore((s) => s.past.length > 0);
  const canRedo = useTimelineStore((s) => s.future.length > 0);
  const { setZoom, toggleSnap, splitAtPlayhead, undo, redo, addTextClip } = useTimelineStore.getState();
  const exportJob = useShowrunnerStore((s) => (s.activeExportJobId ? s.jobs[s.activeExportJobId] : undefined));
  const exportTimeline = useShowrunnerStore((s) => s.exportTimeline);
  const exporting = exportJob?.status === 'running';
  const outputUrl = exportJob?.outputUrl ? mediaUrl(exportJob.outputUrl) : null;

  return (
    <div className="flex items-center gap-2 border-b border-zinc-800 px-2 py-1">
      <Button variant="ghost" onClick={undo} disabled={!canUndo} title="Undo (Ctrl+Z)">
        ↶
      </Button>
      <Button variant="ghost" onClick={redo} disabled={!canRedo} title="Redo (Ctrl+Shift+Z)">
        ↷
      </Button>
      <div className="mx-1 h-4 w-px bg-zinc-700" />
      <Button onClick={splitAtPlayhead} title="Razor / split at playhead (C)">
        ✂ Split
      </Button>
      <Button onClick={addTextClip} title="Add a text clip at the playhead">
        + Text
      </Button>
      <ToggleButton active={snap} onClick={toggleSnap} title="Snap to clip edges & playhead (S)">
        SNAP
      </ToggleButton>
      <div className="flex items-center gap-1 text-[11px] text-zinc-400">
        <Button variant="ghost" onClick={() => setZoom(zoom / 1.25)} title="Zoom out (-)">
          −
        </Button>
        <input
          type="range"
          min={MIN_ZOOM}
          max={MAX_ZOOM}
          value={zoom}
          onChange={(e) => setZoom(Number(e.target.value))}
          className="w-28 accent-indigo-500"
          aria-label="Timeline zoom"
        />
        <Button variant="ghost" onClick={() => setZoom(zoom * 1.25)} title="Zoom in (+)">
          +
        </Button>
      </div>

      <div className="ml-auto flex items-center gap-2">
        {exportJob && (
          <div className="flex w-56 flex-col gap-0.5 text-[10px] text-zinc-400">
            <ProgressBar value={exportJob.progress} failed={exportJob.status === 'failed'} />
            <span className={`truncate ${exportJob.status === 'failed' ? 'text-rose-400' : ''}`} title={exportJob.lastMessage}>
              {exportJob.status === 'completed' && outputUrl ? (
                <a href={outputUrl} target="_blank" rel="noreferrer" className="text-emerald-400 underline">
                  Download MP4
                </a>
              ) : (
                exportJob.lastMessage
              )}
            </span>
          </div>
        )}
        <Button variant="primary" disabled={exporting} onClick={() => void exportTimeline()}>
          {exporting ? 'Exporting…' : '⬇ Export MP4'}
        </Button>
      </div>
    </div>
  );
}

function TrackHeader({ track }: { track: TrackName }) {
  const state = useTimelineStore((s) => s.timeline.track_state[track]);
  const setTrackState = useTimelineStore((s) => s.setTrackState);
  return (
    <div className="flex items-center justify-between border-b border-zinc-800 px-2" style={{ height: TRACK_H }}>
      <span className="truncate text-[11px] text-zinc-300">{TRACK_LABELS[track]}</span>
      <div className="flex gap-0.5">
        <ToggleButton active={state.muted} activeClass="bg-rose-700 text-white" title="Mute" onClick={() => setTrackState(track, { muted: !state.muted })}>
          M
        </ToggleButton>
        <ToggleButton active={state.solo} activeClass="bg-amber-500 text-black" title="Solo" onClick={() => setTrackState(track, { solo: !state.solo })}>
          S
        </ToggleButton>
        <ToggleButton active={state.locked} activeClass="bg-sky-700 text-white" title="Lock" onClick={() => setTrackState(track, { locked: !state.locked })}>
          L
        </ToggleButton>
      </div>
    </div>
  );
}

function TrackLane({ track, width }: { track: TrackName; width: number }) {
  const clips = useTimelineStore((s) => s.timeline.tracks[track]);
  const locked = useTimelineStore((s) => s.timeline.track_state[track].locked);
  const accepts = TRACK_ACCEPTS[track];

  const parseDrop = (e: DragEvent<HTMLDivElement>): MediaItem | null => {
    try {
      return JSON.parse(e.dataTransfer.getData(MEDIA_DRAG_TYPE)) as MediaItem;
    } catch {
      return null;
    }
  };
  const compatible = (item: MediaItem) => (item.kind === 'audio' ? accepts === 'audio' : accepts === 'visual');

  return (
    <div
      className={`relative border-b border-zinc-800 ${locked ? 'bg-zinc-900/80 bg-[repeating-linear-gradient(45deg,transparent,transparent_6px,rgba(255,255,255,0.03)_6px,rgba(255,255,255,0.03)_12px)]' : 'bg-zinc-900/40'}`}
      style={{ height: TRACK_H, width }}
      onDragOver={(e) => {
        if (!locked && accepts !== 'text' && e.dataTransfer.types.includes(MEDIA_DRAG_TYPE)) {
          e.preventDefault();
          e.dataTransfer.dropEffect = 'copy';
        }
      }}
      onDrop={(e) => {
        e.preventDefault();
        const item = parseDrop(e);
        if (!item || locked || !compatible(item)) return;
        const rect = e.currentTarget.getBoundingClientRect();
        const { zoom, addMediaClip } = useTimelineStore.getState();
        addMediaClip(track, item, (e.clientX - rect.left) / zoom);
      }}
    >
      {clips.map((clip) => (
        <TimelineClip key={clip.id} clip={clip} track={track} locked={locked} />
      ))}
    </div>
  );
}

export function Timeline() {
  const timeline = useTimelineStore((s) => s.timeline);
  const zoom = useTimelineStore((s) => s.zoom);
  const playhead = useTimelineStore((s) => s.playhead);
  const scrubbing = useRef(false);

  const duration = timelineDuration(timeline);
  const contentSec = Math.max(duration + TAIL_SEC, 30);
  const width = contentSec * zoom;
  const step = rulerStep(zoom);
  const ticks = Array.from({ length: Math.floor(contentSec / step) + 1 }, (_, i) => i * step);

  const scrubTo = (e: ReactPointerEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const { setPlayhead, setPlaying } = useTimelineStore.getState();
    setPlaying(false);
    setPlayhead(Math.max(0, (e.clientX - rect.left) / zoom));
  };

  return (
    <div className="flex h-full flex-col">
      <Toolbar />
      <div className="flex min-h-0 flex-1 overflow-auto">
        {/* Track headers (sticky left) */}
        <div className="sticky left-0 z-20 shrink-0 border-r border-zinc-800 bg-zinc-950" style={{ width: HEADER_W }}>
          <div
            className="sticky top-0 z-10 flex items-center border-b border-zinc-800 bg-zinc-950 px-2 font-mono text-[10px] text-zinc-400"
            style={{ height: RULER_H }}
          >
            {formatTimecode(playhead, timeline.fps)}
          </div>
          {TRACK_NAMES.map((t) => (
            <TrackHeader key={t} track={t} />
          ))}
        </div>

        {/* Ruler + lanes */}
        <div className="relative" style={{ width }}>
          <div
            className="sticky top-0 z-10 cursor-text border-b border-zinc-800 bg-zinc-950"
            style={{ height: RULER_H, width }}
            onPointerDown={(e) => {
              scrubbing.current = true;
              e.currentTarget.setPointerCapture(e.pointerId);
              scrubTo(e);
            }}
            onPointerMove={(e) => scrubbing.current && scrubTo(e)}
            onPointerUp={() => {
              scrubbing.current = false;
            }}
          >
            {ticks.map((t) => (
              <div key={t} className="absolute top-0 h-full border-l border-zinc-700 pl-1 text-[9px] text-zinc-500" style={{ left: t * zoom }}>
                {t >= 60 ? `${Math.floor(t / 60)}:${String(Math.round(t % 60)).padStart(2, '0')}` : `${t}s`}
              </div>
            ))}
          </div>
          {TRACK_NAMES.map((t) => (
            <div
              key={t}
              onPointerDown={(e) => {
                // Clicking empty lane space (not a clip) deselects and moves the playhead.
                if (e.target !== e.currentTarget.firstChild) return;
                useTimelineStore.getState().selectClip(null);
                scrubTo(e);
              }}
            >
              <TrackLane track={t} width={width} />
            </div>
          ))}
          {/* Playhead */}
          <div className="pointer-events-none absolute top-0 bottom-0 z-10 w-px bg-rose-500" style={{ left: playhead * zoom }}>
            <div className="absolute -left-1.5 top-0 h-3 w-3 rotate-45 bg-rose-500" />
          </div>
        </div>
      </div>
    </div>
  );
}
