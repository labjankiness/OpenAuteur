import { useEffect, useRef, useState } from 'react';
import { MIN_CLIP_SEC, clipEnd, findClip } from '../../lib/timelineOps';
import { useTimelineStore } from '../../store/timelineStore';
import { TRANSITIONS, VISUAL_TRACKS, type Transition } from '../../types/timeline';

const TRANSITION_LABELS: Record<Transition, string> = {
  none: 'None',
  crossfade: 'Crossfade',
  fade_black: 'Fade from black',
  dip_white: 'Dip to white',
  wipe_left: 'Wipe left',
};

const MENU_W = 184;

function Item({ label, hint, disabled, onClick }: { label: string; hint?: string; disabled?: boolean; onClick?: () => void }) {
  return (
    <button
      type="button"
      role="menuitem"
      disabled={disabled}
      onClick={onClick}
      className="flex w-full items-center justify-between px-3 py-1 text-left text-[11px] text-zinc-200 hover:bg-indigo-600 disabled:cursor-default disabled:text-zinc-600 disabled:hover:bg-transparent"
    >
      <span>{label}</span>
      {hint && <span className="text-[10px] text-zinc-500">{hint}</span>}
    </button>
  );
}

/** Right-click menu for timeline clips (acts on the selection, which always contains the clicked clip). */
export function ClipContextMenu() {
  const menu = useTimelineStore((s) => s.clipMenu);
  const timeline = useTimelineStore((s) => s.timeline);
  const selectedIds = useTimelineStore((s) => s.selectedClipIds);
  const ref = useRef<HTMLDivElement>(null);
  const [transitionsOpen, setTransitionsOpen] = useState(false);

  useEffect(() => {
    if (!menu) return;
    setTransitionsOpen(false);
    const close = (e: Event) => {
      if (e instanceof PointerEvent && ref.current?.contains(e.target as Node)) return;
      useTimelineStore.getState().openClipMenu(null);
    };
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && useTimelineStore.getState().openClipMenu(null);
    window.addEventListener('pointerdown', close, true);
    window.addEventListener('wheel', close, true);
    window.addEventListener('blur', close);
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('pointerdown', close, true);
      window.removeEventListener('wheel', close, true);
      window.removeEventListener('blur', close);
      window.removeEventListener('keydown', onKey);
    };
  }, [menu]);

  if (!menu) return null;
  const hit = findClip(timeline, menu.clipId);
  if (!hit) return null;

  const store = useTimelineStore.getState();
  const run = (fn: () => void) => () => {
    fn();
    store.openClipMenu(null);
  };
  const locked = timeline.track_state[hit.track]?.locked ?? false;
  const canSplit = !locked && menu.time > hit.clip.start_sec + MIN_CLIP_SEC && menu.time < clipEnd(hit.clip) - MIN_CLIP_SEC;
  const count = selectedIds.length;
  const plural = count > 1 ? ` (${count})` : '';
  // Transitions apply to picture and titles, not to audio clips.
  const hasVisual = selectedIds.some((id) => {
    const h = findClip(timeline, id);
    return h !== null && VISUAL_TRACKS.includes(h.track);
  });
  const current = hit.clip.transition_in;

  // Keep the menu on screen.
  const left = Math.min(menu.x, window.innerWidth - MENU_W - 8);
  const top = Math.min(menu.y, window.innerHeight - 230);

  return (
    <div
      ref={ref}
      role="menu"
      aria-label="Clip actions"
      className="fixed z-50 rounded border border-zinc-700 bg-zinc-900 py-1 shadow-xl"
      style={{ left, top, width: MENU_W }}
      onContextMenu={(e) => e.preventDefault()}
    >
      <Item label="Split here" hint="C" disabled={!canSplit} onClick={run(() => store.splitClipAt(hit.clip.id, menu.time))} />
      <Item label={`Duplicate${plural}`} hint="Alt+drag" onClick={run(store.duplicateSelected)} />
      <Item label={`Duplicate (insert)${plural}`} hint="ripple" onClick={run(store.duplicateSelectedInsert)} />
      <Item label={`Copy${plural}`} hint="Ctrl+C" onClick={run(store.copySelected)} />
      <div className="my-1 h-px bg-zinc-800" />
      <Item label={`Delete${plural}`} hint="Del" onClick={run(() => store.deleteSelected(false))} />
      <Item label={`Ripple delete${plural}`} hint="Shift+Del" onClick={run(() => store.deleteSelected(true))} />
      {hasVisual && (
        <>
          <div className="my-1 h-px bg-zinc-800" />
          <div className="relative" onMouseEnter={() => setTransitionsOpen(true)} onMouseLeave={() => setTransitionsOpen(false)}>
            <Item label="Transition" hint="▸" onClick={() => setTransitionsOpen((o) => !o)} />
            {transitionsOpen && (
              <div
                role="menu"
                aria-label="Transition"
                className={`absolute rounded border border-zinc-700 bg-zinc-900 py-1 shadow-xl ${
                  left + MENU_W * 2 > window.innerWidth ? 'right-full' : 'left-full'
                } ${top > window.innerHeight / 2 ? 'bottom-0' : 'top-0'}`}
                style={{ width: 160 }}
              >
                {TRANSITIONS.map((t) => (
                  <Item
                    key={t}
                    label={`${t === current ? '✓ ' : ''}${TRANSITION_LABELS[t]}`}
                    onClick={run(() => store.setSelectionTransition(t))}
                  />
                ))}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
