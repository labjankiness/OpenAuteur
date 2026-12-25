import { useEffect, useRef, useState, type DragEvent, type PointerEvent as ReactPointerEvent } from 'react';
import { friendlyExportMessage } from '../../lib/jobMessages';
import { lengthWarning } from '../../lib/presets';
import { TRACK_ACCEPTS, TRACK_LABELS, clipsInBox, contentEnd, followScroll, formatTimecode, timelineDuration } from '../../lib/timelineOps';
import { useShowrunnerStore } from '../../store/showrunnerStore';
import { MAX_ZOOM, MIN_ZOOM, useTimelineStore } from '../../store/timelineStore';
import { useIsPro } from '../../store/uiStore';
import type { MediaItem } from '../../types/api';
import { TRACK_NAMES, type TrackName } from '../../types/timeline';
import { mediaUrl } from '../../lib/api';
import { MEDIA_DRAG_TYPE } from '../left/MediaBin';
import { Button, ProgressBar, ToggleButton } from '../ui';
import { ClipContextMenu } from './ClipContextMenu';
import { MarkerLines, MarkerListButton, RulerMarkers } from './MarkerLayer';
import { TimelineClip } from './TimelineClip';

const HEADER_W = 176;
const RULER_H = 24;
const TRACK_H = 40;
const TAIL_SEC = 10; // empty space after the last clip
const MARQUEE_MIN_PX = 4; // a smaller drag on empty lane space is a click (deselect + move playhead)

/** Box selection in lane-area pixels (x from the timeline start, y from the top of the ruler). */
interface Marquee {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
  additive: boolean;
  active: boolean;
}

/** Tracks whose lanes a vertical pixel span [y0, y1] touches (lanes start below the ruler). */
function tracksInSpan(y0: number, y1: number): TrackName[] {
  const lo = Math.min(y0, y1) - RULER_H;
  const hi = Math.max(y0, y1) - RULER_H;
  return TRACK_NAMES.filter((_, i) => hi >= i * TRACK_H && lo < (i + 1) * TRACK_H);
}

function rulerStep(zoom: number): number {
  const steps = [0.5, 1, 2, 5, 10, 15, 30, 60];
  return steps.find((s) => s * zoom >= 60) ?? 120;
}

function Toolbar() {
  const zoom = useTimelineStore((s) => s.zoom);
  const snap = useTimelineStore((s) => s.snap);
  const linkedRipple = useTimelineStore((s) => s.linkedRipple);
  const followPlayhead = useTimelineStore((s) => s.followPlayhead);
  const canUndo = useTimelineStore((s) => s.past.length > 0);
  const canRedo = useTimelineStore((s) => s.future.length > 0);
  const { setZoom, toggleSnap, toggleLinkedRipple, toggleFollowPlayhead, zoomToFit, addMarkerAtPlayhead, splitAtPlayhead, undo, redo, addTextClip } =
    useTimelineStore.getState();
  const exportJob = useShowrunnerStore((s) => (s.activeExportJobId ? s.jobs[s.activeExportJobId] : undefined));
  const exportTimeline = useShowrunnerStore((s) => s.exportTimeline);
  const pro = useIsPro();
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
      <Button onClick={addMarkerAtPlayhead} title="Add a marker at the playhead (M)">
        ◆ Marker
      </Button>
      <MarkerListButton />
      <ToggleButton active={snap} onClick={toggleSnap} title="Snap to clip edges & playhead (S)">
        SNAP
      </ToggleButton>
      <ToggleButton
        active={linkedRipple}
        onClick={toggleLinkedRipple}
        title="Linked ripple: Shift+Delete on voiceover clips also removes their captions and shifts later captions"
      >
        LINK CC
      </ToggleButton>
      <ToggleButton active={followPlayhead} onClick={toggleFollowPlayhead} title="Scroll the timeline to follow the playhead during playback">
        FOLLOW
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
        <Button variant="ghost" onClick={zoomToFit} title="Zoom to fit the whole timeline (Shift+Z)">
          ⇔ Fit
        </Button>
      </div>

      <div className="ml-auto flex items-center gap-2">
        {exportJob && (
          <div className="flex w-56 flex-col gap-0.5 text-[10px] text-zinc-400">
            <ProgressBar value={exportJob.progress} failed={exportJob.status === 'failed'} />
            <span className={`truncate ${exportJob.status === 'failed' ? 'text-rose-400' : ''}`} title={exportJob.lastMessage}>
              {exportJob.status === 'completed' && outputUrl ? (
                <ExportDone url={outputUrl} relativePath={exportJob.outputPath} savedTo={exportJob.savedTo} />
              ) : pro ? (
                exportJob.lastMessage
              ) : (
                friendlyExportMessage(exportJob.lastMessage)
              )}
            </span>
          </div>
        )}
        <LengthWarning />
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
      data-lane={track}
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

interface ExportBridge {
  showExport?: (relativePath: string) => Promise<{ ok: boolean; error?: string }>;
}
const exportBridge = (): ExportBridge | undefined => (window as unknown as { openauteurDesktop?: ExportBridge }).openauteurDesktop;
const folderName = () => (/Mac/i.test(navigator.userAgent) ? 'Finder' : /Win/i.test(navigator.userAgent) ? 'Explorer' : 'folder');

/** After an export: where the file is, "Show in Finder / Explorer" (desktop app) and "Save a copy". */
function ExportDone({ url, relativePath, savedTo }: { url: string; relativePath?: string | null; savedTo?: string | null }) {
  const bridge = exportBridge();
  const [error, setError] = useState<string | null>(null);
  return (
    <span className="flex items-center gap-2" title={savedTo ? `Saved to ${savedTo}` : undefined}>
      <span className="text-emerald-400">✓ Saved</span>
      {bridge?.showExport && relativePath && (
        <button
          type="button"
          className="text-emerald-400 underline"
          onClick={() => void bridge.showExport!(relativePath).then((r) => setError(r.ok ? null : r.error ?? 'Not found'))}
        >
          Show in {folderName()}
        </button>
      )}
      <a href={url} target="_blank" rel="noreferrer" download className="text-emerald-400 underline">
        Save a copy
      </a>
      {error && <span className="text-rose-400">{error}</span>}
    </span>
  );
}

export function Timeline() {
  const timeline = useTimelineStore((s) => s.timeline);
  const zoom = useTimelineStore((s) => s.zoom);
  const playhead = useTimelineStore((s) => s.playhead);
  const isPlaying = useTimelineStore((s) => s.isPlaying);
  const followPlayhead = useTimelineStore((s) => s.followPlayhead);
  const scrollRequest = useTimelineStore((s) => s.scrollRequest);
  const scrubbing = useRef(false);
  const scroller = useRef<HTMLDivElement>(null);
  const [marquee, setMarquee] = useState<Marquee | null>(null);

  // Report the visible lane width (for Shift+Z zoom-to-fit).
  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const report = () => useTimelineStore.getState().setViewportWidth(Math.max(0, el.clientWidth - HEADER_W));
    report();
    const ro = new ResizeObserver(report);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  // One-shot scroll requests from the store (zoom-to-fit scrolls to the start).
  useEffect(() => {
    if (scrollRequest && scroller.current) scroller.current.scrollLeft = scrollRequest.left;
  }, [scrollRequest]);
  // Page the view to keep the playhead visible while playing.
  useEffect(() => {
    const el = scroller.current;
    if (!el || !isPlaying || !followPlayhead) return;
    const next = followScroll(el.scrollLeft, el.clientWidth - HEADER_W, playhead * zoom);
    if (next !== el.scrollLeft) el.scrollLeft = next;
  }, [playhead, zoom, isPlaying, followPlayhead]);

  const duration = contentEnd(timeline);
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

  // ---- box selection: drag on empty lane space; a click there deselects and moves the playhead
  const lanePoint = (e: ReactPointerEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    return { x: Math.max(0, e.clientX - rect.left), y: e.clientY - rect.top };
  };
  const onLanesPointerDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || !(e.target as HTMLElement).dataset.lane) return; // clips handle their own presses
    const { x, y } = lanePoint(e);
    e.currentTarget.setPointerCapture(e.pointerId);
    setMarquee({ x0: x, y0: y, x1: x, y1: y, additive: e.shiftKey, active: false });
  };
  const onLanesPointerMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (!marquee) return;
    const { x, y } = lanePoint(e);
    const active = marquee.active || Math.hypot(x - marquee.x0, y - marquee.y0) >= MARQUEE_MIN_PX;
    setMarquee({ ...marquee, x1: x, y1: y, active });
  };
  const onLanesPointerUp = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (!marquee) return;
    const store = useTimelineStore.getState();
    if (marquee.active) {
      const ids = clipsInBox(store.timeline, tracksInSpan(marquee.y0, marquee.y1), marquee.x0 / zoom, marquee.x1 / zoom);
      store.selectClips(ids, marquee.additive);
    } else {
      if (!marquee.additive) store.selectClip(null);
      store.setPlaying(false);
      store.setPlayhead(marquee.x0 / zoom);
    }
    if (e.currentTarget.hasPointerCapture(e.pointerId)) e.currentTarget.releasePointerCapture(e.pointerId);
    setMarquee(null);
  };

  return (
    <div className="flex h-full flex-col">
      <Toolbar />
      <ClipContextMenu />
      <div ref={scroller} data-timeline-scroller className="flex min-h-0 flex-1 overflow-auto">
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
        <div
          className="relative"
          style={{ width }}
          onPointerDown={onLanesPointerDown}
          onPointerMove={onLanesPointerMove}
          onPointerUp={onLanesPointerUp}
          onPointerCancel={() => setMarquee(null)}
        >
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
            <RulerMarkers zoom={zoom} />
          </div>
          {TRACK_NAMES.map((t) => (
            <TrackLane key={t} track={t} width={width} />
          ))}
          <MarkerLines zoom={zoom} rulerHeight={RULER_H} />
          {marquee?.active && (
            <div
              className="pointer-events-none absolute z-20 border border-sky-300 bg-sky-400/15"
              style={{
                left: Math.min(marquee.x0, marquee.x1),
                top: Math.min(marquee.y0, marquee.y1),
                width: Math.abs(marquee.x1 - marquee.x0),
                height: Math.abs(marquee.y1 - marquee.y0),
              }}
            />
          )}
          {/* Playhead */}
          <div className="pointer-events-none absolute top-0 bottom-0 z-10 w-px bg-rose-500" style={{ left: playhead * zoom }}>
            <div className="absolute -left-1.5 top-0 h-3 w-3 rotate-45 bg-rose-500" />
          </div>
        </div>
      </div>
    </div>
  );
}

/** Next to Export: the video is longer than its platform preset allows (it still exports). */
function LengthWarning() {
  const warning = useTimelineStore((s) => lengthWarning(s.timeline, timelineDuration(s.timeline)));
  if (!warning) return null;
  return (
    <span className="max-w-56 truncate text-[11px] text-amber-400" title={warning} data-testid="length-warning">
      ⚠ {warning}
    </span>
  );
}
