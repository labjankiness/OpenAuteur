import { useEffect, useLayoutEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import { snapCandidates, snapTime } from '../../lib/timelineOps';
import { useTimelineStore } from '../../store/timelineStore';
import { MARKER_COLORS, type Marker } from '../../types/timeline';

const SNAP_PX = 8;
const NO_MARKERS: Marker[] = [];
const MAX_LABEL_PX = 96;
const MIN_LABEL_PX = 28; // narrower than this the label is hidden (zoomed out); the flag, tooltip and list remain
const FLAG_PX = 14;

/**
 * One marker flag on the ruler (contract v1.3.0). Click jumps the playhead to it, drag moves it
 * (snapping to clip edges, other markers and the playhead; one undo step), double-click or
 * right-click opens the edit popover.
 */
function MarkerFlag({ marker, zoom, labelPx }: { marker: Marker; zoom: number; labelPx: number }) {
  const selected = useTimelineStore((s) => s.selectedMarkerId === marker.id);
  const drag = useRef<{ originX: number; start: number; candidates: number[]; moved: boolean } | null>(null);

  const onPointerDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    e.stopPropagation(); // not a ruler scrub
    if (e.button !== 0) return;
    const store = useTimelineStore.getState();
    store.selectMarker(marker.id);
    drag.current = {
      originX: e.clientX,
      start: marker.time_sec,
      candidates: snapCandidates(store.timeline, [marker.id], store.playhead),
      moved: false,
    };
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onPointerMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (!d) return;
    const store = useTimelineStore.getState();
    if (!d.moved) {
      if (Math.abs(e.clientX - d.originX) < 3) return;
      store.checkpoint();
      d.moved = true;
    }
    const t = d.start + (e.clientX - d.originX) / store.zoom;
    const snapped = store.snap ? snapTime(t, d.candidates, SNAP_PX / store.zoom) : t;
    store.updateMarker(marker.id, { time_sec: snapped }, false);
  };
  const onPointerUp = (e: ReactPointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    drag.current = null;
    if (e.currentTarget.hasPointerCapture(e.pointerId)) e.currentTarget.releasePointerCapture(e.pointerId);
    if (d && !d.moved) {
      const store = useTimelineStore.getState();
      store.setPlaying(false);
      store.setPlayhead(marker.time_sec);
    }
  };

  return (
    <div
      data-marker={marker.id}
      title={`${marker.label} · ${Math.round(marker.time_sec * 100) / 100}s\nDrag to move · double-click to edit · Delete removes it`}
      className={`absolute top-0 flex h-full cursor-ew-resize items-end ${selected ? 'z-20' : 'z-10'}`}
      style={{ left: marker.time_sec * zoom - 5 }}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      onDoubleClick={(e) => {
        e.stopPropagation();
        useTimelineStore.getState().editMarker(marker.id);
      }}
      onContextMenu={(e) => {
        e.preventDefault();
        e.stopPropagation();
        useTimelineStore.getState().editMarker(marker.id);
      }}
    >
      {/* Flag and label sit on the lower half of the ruler so they never cover the tick labels above. */}
      <div
        className={`h-3 w-2.5 [clip-path:polygon(0_0,100%_0,100%_70%,50%_100%,0_70%)] ${selected ? 'brightness-125' : ''}`}
        style={{ background: marker.color }}
      />
      {(labelPx >= MIN_LABEL_PX || selected) && (
        <span
          className={`pointer-events-none ml-0.5 truncate rounded px-0.5 text-[9px] leading-3 text-black ${selected ? 'ring-1 ring-white' : ''}`}
          style={{ background: marker.color, maxWidth: selected ? MAX_LABEL_PX : Math.min(MAX_LABEL_PX, labelPx) }}
        >
          {marker.label}
        </span>
      )}
    </div>
  );
}

/** Edit popover: rename (Enter / blur commits), recolour, delete. */
function MarkerEditor({ marker, zoom, top }: { marker: Marker; zoom: number; top: number }) {
  const [label, setLabel] = useState(marker.label);
  const [shift, setShift] = useState(0);
  const ref = useRef<HTMLDivElement>(null);

  // Keep the popover inside the visible timeline area (markers near the right edge open leftwards).
  useLayoutEffect(() => {
    const el = ref.current;
    const view = el?.closest('[data-timeline-scroller]');
    if (!el || !view) return;
    const overflow = el.getBoundingClientRect().right + shift - (view.getBoundingClientRect().right - 16);
    setShift(Math.max(0, overflow));
  }, [marker.time_sec, zoom]);
  const store = useTimelineStore.getState();

  useEffect(() => setLabel(marker.label), [marker.id, marker.label]);
  useEffect(() => {
    const close = (e: PointerEvent) => {
      if (!ref.current?.contains(e.target as Node)) useTimelineStore.getState().editMarker(null);
    };
    window.addEventListener('pointerdown', close, true);
    return () => window.removeEventListener('pointerdown', close, true);
  }, []);

  const commitLabel = () => {
    const next = label.trim() || marker.label;
    if (next !== marker.label) store.updateMarker(marker.id, { label: next });
  };

  return (
    <div
      ref={ref}
      role="dialog"
      aria-label="Edit marker"
      className="absolute z-40 w-52 rounded border border-zinc-700 bg-zinc-900 p-2 shadow-xl"
      style={{ left: marker.time_sec * zoom - shift, top }}
      onPointerDown={(e) => e.stopPropagation()}
    >
      <input
        autoFocus
        aria-label="Marker label"
        value={label}
        onChange={(e) => setLabel(e.target.value)}
        onBlur={commitLabel}
        onKeyDown={(e) => {
          if (e.key === 'Enter') {
            commitLabel();
            store.editMarker(null);
          } else if (e.key === 'Escape') {
            store.editMarker(null);
          }
        }}
        className="mb-2 w-full rounded bg-zinc-800 px-1.5 py-1 text-xs text-zinc-100 outline-none focus:ring-1 focus:ring-indigo-500"
      />
      <div className="mb-2 flex gap-1">
        {MARKER_COLORS.map((c) => (
          <button
            key={c}
            type="button"
            aria-label={`Colour ${c}`}
            aria-pressed={c === marker.color}
            onClick={() => store.updateMarker(marker.id, { color: c })}
            className={`h-4 w-4 rounded-sm ${c === marker.color ? 'ring-2 ring-white' : ''}`}
            style={{ background: c }}
          />
        ))}
      </div>
      <div className="flex justify-between text-[11px]">
        <button type="button" className="rounded bg-rose-700 px-2 py-0.5 text-white hover:bg-rose-600" onClick={() => store.deleteMarker(marker.id)}>
          Delete
        </button>
        <button type="button" className="rounded bg-zinc-800 px-2 py-0.5 text-zinc-200 hover:bg-zinc-700" onClick={() => store.editMarker(null)}>
          Done
        </button>
      </div>
    </div>
  );
}

/** Marker flags for the ruler. */
export function RulerMarkers({ zoom }: { zoom: number }) {
  const markers = useTimelineStore((s) => s.timeline.markers ?? NO_MARKERS);
  return (
    <>
      {markers.map((m, i) => {
        // Room for the label: the gap to the next marker's flag, so labels never stack on each other.
        const next = markers[i + 1];
        const labelPx = next ? (next.time_sec - m.time_sec) * zoom - FLAG_PX : MAX_LABEL_PX;
        return <MarkerFlag key={m.id} marker={m} zoom={zoom} labelPx={labelPx} />;
      })}
    </>
  );
}

const fmtTime = (sec: number) => `${Math.floor(sec / 60)}:${(sec % 60).toFixed(1).padStart(4, '0')}`;

/** Toolbar control: a dropdown listing every marker (click to jump, x to delete). */
export function MarkerListButton() {
  const markers = useTimelineStore((s) => s.timeline.markers ?? NO_MARKERS);
  const selectedId = useTimelineStore((s) => s.selectedMarkerId);
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (e: PointerEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false);
    window.addEventListener('pointerdown', close, true);
    window.addEventListener('keydown', esc);
    return () => {
      window.removeEventListener('pointerdown', close, true);
      window.removeEventListener('keydown', esc);
    };
  }, [open]);

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        title="List markers and jump to one"
        onClick={() => setOpen((o) => !o)}
        className="inline-flex items-center gap-1 rounded bg-zinc-800 px-2 py-1 text-xs font-medium text-zinc-200 hover:bg-zinc-700"
      >
        ◆ {markers.length} ▾
      </button>
      {open && (
        <div role="listbox" aria-label="Markers" className="absolute left-0 top-full z-50 mt-1 max-h-60 w-56 overflow-auto rounded border border-zinc-700 bg-zinc-900 py-1 shadow-xl">
          {markers.length === 0 && <div className="px-2 py-1 text-[11px] text-zinc-500">No markers yet. Press M to add one.</div>}
          {markers.map((m) => (
            <div key={m.id} className={`flex items-center gap-1.5 px-2 py-0.5 text-[11px] hover:bg-zinc-800 ${m.id === selectedId ? 'bg-zinc-800' : ''}`}>
              <button
                type="button"
                role="option"
                aria-selected={m.id === selectedId}
                className="flex min-w-0 flex-1 items-center gap-1.5 text-left text-zinc-200"
                onClick={() => useTimelineStore.getState().goToMarker(m.id)}
              >
                <span className="h-2.5 w-2.5 shrink-0 rounded-sm" style={{ background: m.color }} />
                <span className="truncate">{m.label}</span>
                <span className="ml-auto shrink-0 tabular-nums text-zinc-500">{fmtTime(m.time_sec)}</span>
              </button>
              <button
                type="button"
                aria-label={`Delete ${m.label}`}
                title="Delete marker"
                className="shrink-0 rounded px-1 text-zinc-500 hover:bg-rose-700 hover:text-white"
                onClick={() => useTimelineStore.getState().deleteMarker(m.id)}
              >
                ×
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** Faint marker lines through the lanes, plus the edit popover (rendered below the ruler). */
export function MarkerLines({ zoom, rulerHeight }: { zoom: number; rulerHeight: number }) {
  const markers = useTimelineStore((s) => s.timeline.markers ?? NO_MARKERS);
  const editingId = useTimelineStore((s) => s.editingMarkerId);
  const editing = markers.find((m) => m.id === editingId);
  return (
    <>
      {markers.map((m) => (
        <div
          key={m.id}
          className="pointer-events-none absolute bottom-0 z-[5] w-px opacity-50"
          style={{ left: m.time_sec * zoom, top: rulerHeight, background: m.color }}
        />
      ))}
      {editing && <MarkerEditor key={editing.id} marker={editing} zoom={zoom} top={rulerHeight + 2} />}
    </>
  );
}
