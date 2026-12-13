import { create } from 'zustand';
import { api } from '../lib/api';
import { applyPreset } from '../lib/presets';
import * as ops from '../lib/timelineOps';
import type { MediaItem } from '../types/api';
import type {
  AspectRatio,
  CaptionStyle,
  Clip,
  ExportResolution,
  ExportSettings,
  Marker,
  PlatformPreset,
  Timeline,
  TrackName,
  TrackState,
  Transition,
} from '../types/timeline';

/** Right-click menu on a clip: screen position, the clip, and the timeline time under the cursor. */
export interface ClipMenuState {
  x: number;
  y: number;
  clipId: string;
  time: number;
}

const HISTORY_LIMIT = 100;
export const LAST_PROJECT_KEY = 'openauteur.lastProject';

/** True when there are edits worth warning about (an untouched empty project never counts). */
export function hasUnsavedChanges(s: { timeline: Timeline; savedTimeline: Timeline | null }): boolean {
  if (s.timeline === s.savedTimeline) return false;
  return s.savedTimeline !== null || ops.timelineDuration(s.timeline) > 0;
}
export const MIN_ZOOM = 10; // px per second
export const MAX_ZOOM = 400;

interface TimelineStore {
  timeline: Timeline;
  /** Primary selection (last clicked): drives the Inspector and transform controls. */
  selectedClipId: string | null;
  /** Every selected clip (Shift-click adds/removes); always contains selectedClipId when set. */
  selectedClipIds: string[];
  clipboard: ops.ClipboardItem[];
  clipMenu: ClipMenuState | null;
  playhead: number;
  isPlaying: boolean;
  /** Pixels per second. */
  zoom: number;
  snap: boolean;
  safeZones: boolean;
  /** Ripple delete / insert on the voiceover also removes/shifts its captions. */
  linkedRipple: boolean;
  /** During playback, page the timeline view so the playhead stays visible. */
  followPlayhead: boolean;
  /** Width in px of the visible lane area (kept up to date by the Timeline), for zoom-to-fit. */
  viewportWidth: number;
  /** One-shot request for the Timeline to scroll its lanes to `left` px (`n` makes repeats distinct). */
  scrollRequest: { left: number; n: number } | null;
  /** Marker whose edit popover is open. */
  editingMarkerId: string | null;
  /** Selected marker (click on its flag): the Delete key removes it. Cleared when clips are selected. */
  selectedMarkerId: string | null;
  /** Keyboard-shortcut sheet ("?"). */
  shortcutsOpen: boolean;
  past: Timeline[];
  future: Timeline[];
  /** Timeline object as last saved/loaded; `timeline !== savedTimeline` means unsaved changes. */
  savedTimeline: Timeline | null;
  isSaving: boolean;
  projectError: string | null;

  // projects
  /** Start an empty project, optionally set up for a platform (v1.4.0 presets). */
  newProject: (preset?: PlatformPreset, resolution?: ExportResolution) => void;
  /** Switch platform: sets aspect ratio, target length, caption style and export settings. */
  setPlatformPreset: (preset: PlatformPreset, resolution?: ExportResolution) => void;
  updateExportSettings: (patch: Partial<ExportSettings>) => void;
  setCaptionStyle: (style: CaptionStyle) => void;
  saveProject: () => Promise<boolean>;
  loadProject: (projectId: string) => Promise<boolean>;

  // view / transport
  setPlayhead: (t: number) => void;
  setPlaying: (playing: boolean) => void;
  togglePlay: () => void;
  setZoom: (z: number) => void;
  toggleSnap: () => void;
  toggleLinkedRipple: () => void;
  toggleSafeZones: () => void;
  toggleFollowPlayhead: () => void;
  setViewportWidth: (px: number) => void;
  requestScroll: (left: number) => void;
  /** Shift+Z: zoom so the whole timeline (clips and markers) fits the view, scrolled to the start. */
  zoomToFit: () => void;
  setShortcutsOpen: (open: boolean) => void;
  /** Select one clip, or with `additive` toggle it in the multi-selection. */
  selectClip: (id: string | null, additive?: boolean) => void;
  /** Replace the selection with `ids`, or with `additive` add them to it (box selection). */
  selectClips: (ids: string[], additive?: boolean) => void;

  // edits (record=false lets drag gestures push one history entry via checkpoint())
  checkpoint: () => void;
  setTimeline: (tl: Timeline, record?: boolean) => void;
  mergeServerTimeline: (server: Timeline) => void;
  setClipStatus: (id: string, status: Clip['status']) => void;
  updateClip: (id: string, patch: Partial<Clip>, record?: boolean) => void;
  moveClip: (id: string, start: number, record?: boolean) => void;
  trimClip: (id: string, edge: 'start' | 'end', time: number, record?: boolean) => void;
  splitAtPlayhead: () => void;
  extendClip: (id: string, seconds: number) => void;
  deleteClip: (id: string) => void;
  deleteSelected: (ripple?: boolean) => void;
  /** Copy the selection to just after itself (same tracks) and select the copies. */
  duplicateSelected: () => void;
  /** Like duplicateSelected, but later clips on those tracks ripple right to make room (insert edit). */
  duplicateSelectedInsert: () => void;
  /** Move the selection by `seconds` (Alt+arrow nudge); one undo step per call. */
  nudgeSelected: (seconds: number) => void;
  setTransitionDuration: (id: string, seconds: number, record?: boolean) => void;
  /** Set `transition_in` on every selected clip (one undo step). */
  setSelectionTransition: (transition: Transition) => void;
  /** Razor one clip at `time`. */
  splitClipAt: (id: string, time: number) => void;
  openClipMenu: (menu: ClipMenuState | null) => void;
  copySelected: () => void;
  cutSelected: () => void;
  pasteAtPlayhead: () => void;
  /** Ctrl+Shift+V: paste at the playhead, rippling later clips on the affected tracks right. */
  insertPasteAtPlayhead: () => void;
  // markers (contract v1.3.0)
  addMarkerAtPlayhead: () => void;
  updateMarker: (id: string, patch: Partial<Omit<Marker, 'id'>>, record?: boolean) => void;
  deleteMarker: (id: string) => void;
  /** [ / ]: move the playhead to the previous / next marker. */
  jumpToMarker: (dir: 1 | -1) => void;
  editMarker: (id: string | null) => void;
  selectMarker: (id: string | null) => void;
  /** Marker list: move the playhead to a marker and scroll it into view. */
  goToMarker: (id: string) => void;
  addClip: (track: TrackName, clip: Clip) => void;
  addMediaClip: (track: TrackName, item: MediaItem, start: number) => void;
  addTextClip: () => void;
  setTrackState: (track: TrackName, patch: Partial<TrackState>) => void;
  setAspect: (ar: AspectRatio) => void;
  setTitle: (title: string) => void;
  undo: () => void;
  redo: () => void;
}

export const useTimelineStore = create<TimelineStore>((set, get) => {
  /** Commit a new timeline, optionally recording the previous one for undo. */
  const commit = (next: Timeline, record = true) => {
    const { timeline, past } = get();
    if (next === timeline) return;
    set(
      record
        ? { timeline: next, past: [...past, timeline].slice(-HISTORY_LIMIT), future: [] }
        : { timeline: next },
    );
  };

  /** Drop selected ids whose clips no longer exist (after undo, delete, load...). */
  const pruneSelection = () => {
    const { timeline, selectedClipIds, selectedClipId, selectedMarkerId } = get();
    if (selectedMarkerId && !timeline.markers?.some((m) => m.id === selectedMarkerId)) set({ selectedMarkerId: null });
    const ids = selectedClipIds.filter((id) => ops.findClip(timeline, id));
    if (ids.length === selectedClipIds.length) return;
    set({
      selectedClipIds: ids,
      selectedClipId: selectedClipId && ids.includes(selectedClipId) ? selectedClipId : (ids[ids.length - 1] ?? null),
    });
  };

  return {
    timeline: ops.createEmptyTimeline(),
    selectedClipId: null,
    selectedClipIds: [],
    clipboard: [],
    clipMenu: null,
    playhead: 0,
    isPlaying: false,
    zoom: 60,
    snap: true,
    safeZones: true,
    linkedRipple: true,
    followPlayhead: true,
    viewportWidth: 0,
    scrollRequest: null,
    editingMarkerId: null,
    selectedMarkerId: null,
    shortcutsOpen: false,
    past: [],
    future: [],
    savedTimeline: null,
    isSaving: false,
    projectError: null,

    newProject: (preset, resolution) => {
      const empty = ops.createEmptyTimeline();
      set({
        timeline: preset ? applyPreset(empty, preset, resolution) : empty,
        savedTimeline: null,
        past: [],
        future: [],
        selectedClipId: null,
        selectedClipIds: [],
        playhead: 0,
        isPlaying: false,
        projectError: null,
        editingMarkerId: null,
        selectedMarkerId: null,
      });
    },
    setPlatformPreset: (preset, resolution) => commit(applyPreset(get().timeline, preset, resolution)),
    updateExportSettings: (patch) => {
      const tl = get().timeline;
      commit({ ...tl, export_settings: { ...tl.export_settings, ...patch } });
    },
    setCaptionStyle: (style) => commit({ ...get().timeline, caption_style: style }),
    saveProject: async () => {
      const snapshot = get().timeline;
      set({ isSaving: true, projectError: null });
      try {
        await api.saveProject(snapshot);
        localStorage.setItem(LAST_PROJECT_KEY, snapshot.project_id);
        set({ savedTimeline: snapshot });
        return true;
      } catch (e) {
        set({ projectError: `Save failed: ${e instanceof Error ? e.message : String(e)}` });
        return false;
      } finally {
        set({ isSaving: false });
      }
    },
    loadProject: async (projectId) => {
      try {
        const timeline = ops.withContractDefaults(await api.loadProject(projectId));
        localStorage.setItem(LAST_PROJECT_KEY, projectId);
        set({
          timeline,
          savedTimeline: timeline,
          past: [],
          future: [],
          selectedClipId: null,
          selectedClipIds: [],
          playhead: 0,
          isPlaying: false,
          projectError: null,
          editingMarkerId: null,
          selectedMarkerId: null,
        });
        return true;
      } catch (e) {
        set({ projectError: `Open failed: ${e instanceof Error ? e.message : String(e)}` });
        return false;
      }
    },

    setPlayhead: (t) => set({ playhead: Math.max(0, t) }),
    setPlaying: (isPlaying) => set({ isPlaying }),
    togglePlay: () => {
      const { isPlaying, playhead, timeline } = get();
      const duration = ops.timelineDuration(timeline);
      // Restart from 0 when pressing play at the end.
      if (!isPlaying && duration > 0 && playhead >= duration) set({ playhead: 0 });
      set({ isPlaying: !isPlaying });
    },
    setZoom: (z) => set({ zoom: Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, z)) }),
    toggleSnap: () => set((s) => ({ snap: !s.snap })),
    toggleLinkedRipple: () => set((s) => ({ linkedRipple: !s.linkedRipple })),
    toggleSafeZones: () => set((s) => ({ safeZones: !s.safeZones })),
    toggleFollowPlayhead: () => set((s) => ({ followPlayhead: !s.followPlayhead })),
    setViewportWidth: (viewportWidth) => set({ viewportWidth }),
    requestScroll: (left) => set((s) => ({ scrollRequest: { left: Math.max(0, left), n: (s.scrollRequest?.n ?? 0) + 1 } })),
    zoomToFit: () => {
      const { timeline, viewportWidth, setZoom, requestScroll } = get();
      setZoom(ops.fitZoom(ops.contentEnd(timeline), viewportWidth, MIN_ZOOM, MAX_ZOOM));
      requestScroll(0);
    },
    setShortcutsOpen: (shortcutsOpen) => set({ shortcutsOpen }),
    selectClip: (id, additive = false) => {
      if (!id) return set({ selectedClipId: null, selectedClipIds: [], selectedMarkerId: null });
      if (!additive) return set({ selectedClipId: id, selectedClipIds: [id], selectedMarkerId: null });
      const ids = get().selectedClipIds;
      if (ids.includes(id)) {
        const rest = ids.filter((x) => x !== id);
        set({ selectedClipIds: rest, selectedClipId: rest[rest.length - 1] ?? null });
      } else {
        set({ selectedClipIds: [...ids, id], selectedClipId: id });
      }
    },

    selectClips: (ids, additive = false) => {
      const merged = additive ? [...new Set([...get().selectedClipIds, ...ids])] : ids;
      set({
        selectedClipIds: merged,
        selectedClipId: merged[merged.length - 1] ?? null,
        ...(merged.length ? { selectedMarkerId: null } : {}),
      });
    },

    checkpoint: () => {
      const { timeline, past } = get();
      set({ past: [...past, timeline].slice(-HISTORY_LIMIT), future: [] });
    },
    setTimeline: (tl, record = true) => {
      commit(ops.withContractDefaults(tl), record);
      pruneSelection();
    },
    mergeServerTimeline: (server) => commit(ops.mergeServerTimeline(get().timeline, server), false),
    setClipStatus: (id, status) => {
      // Server-driven status changes bypass track locks and history.
      const tl = get().timeline;
      const hit = ops.findClip(tl, id);
      if (!hit) return;
      const clips = tl.tracks[hit.track].map((c) => (c.id === id ? { ...c, status } : c));
      set({ timeline: { ...tl, tracks: { ...tl.tracks, [hit.track]: clips } } });
    },
    updateClip: (id, patch, record = true) => commit(ops.updateClip(get().timeline, id, patch), record),
    moveClip: (id, start, record = true) => commit(ops.moveClip(get().timeline, id, start), record),
    trimClip: (id, edge, time, record = true) => commit(ops.trimClip(get().timeline, id, edge, time), record),
    splitAtPlayhead: () => {
      const { timeline, playhead, selectedClipId } = get();
      commit(ops.splitAtTime(timeline, playhead, selectedClipId));
    },
    extendClip: (id, seconds) => commit(ops.extendClip(get().timeline, id, seconds)),
    deleteClip: (id) => {
      commit(ops.deleteClip(get().timeline, id));
      pruneSelection();
    },
    deleteSelected: (ripple = false) => {
      const { timeline, selectedClipIds, linkedRipple } = get();
      if (selectedClipIds.length === 0) return;
      commit(ripple ? ops.rippleDelete(timeline, selectedClipIds, linkedRipple) : ops.deleteClips(timeline, selectedClipIds));
      pruneSelection();
    },
    duplicateSelected: () => {
      const { timeline, selectedClipIds } = get();
      const span = ops.clipsSpan(timeline, selectedClipIds);
      if (!span) return;
      const { timeline: next, ids } = ops.duplicateClips(timeline, selectedClipIds, span.end - span.start);
      if (ids.length === 0) return;
      commit(next);
      set({ selectedClipIds: ids, selectedClipId: ids[ids.length - 1] });
    },
    duplicateSelectedInsert: () => {
      const { timeline, selectedClipIds, linkedRipple } = get();
      const span = ops.clipsSpan(timeline, selectedClipIds);
      if (!span) return;
      const { timeline: next, ids } = ops.insertClips(timeline, ops.copyClips(timeline, selectedClipIds), span.end, linkedRipple);
      if (ids.length === 0) return;
      commit(next);
      set({ selectedClipIds: ids, selectedClipId: ids[ids.length - 1] });
    },
    nudgeSelected: (seconds) => {
      const { timeline, selectedClipIds, selectedClipId } = get();
      if (!selectedClipIds.length) return;
      // Land the primary clip exactly on the frame grid, so repeated frame nudges don't drift
      // (positions are stored rounded to milliseconds, and a frame at 24 fps isn't a whole number of them).
      const primary = selectedClipId ? ops.findClip(timeline, selectedClipId) : null;
      const fps = timeline.fps || 24;
      const delta = primary
        ? Math.round((primary.clip.start_sec + seconds) * fps) / fps - primary.clip.start_sec
        : seconds;
      commit(ops.moveClips(timeline, selectedClipIds, delta));
    },
    setTransitionDuration: (id, seconds, record = true) =>
      commit(ops.setTransitionDuration(get().timeline, id, seconds), record),
    setSelectionTransition: (transition) => {
      const { timeline, selectedClipIds } = get();
      commit(selectedClipIds.reduce((tl, id) => ops.updateClip(tl, id, { transition_in: transition }), timeline));
    },
    splitClipAt: (id, time) => commit(ops.splitClip(get().timeline, id, time).timeline),
    openClipMenu: (clipMenu) => set({ clipMenu }),
    copySelected: () => {
      const { timeline, selectedClipIds } = get();
      const items = ops.copyClips(timeline, selectedClipIds);
      if (items.length) set({ clipboard: items });
    },
    cutSelected: () => {
      get().copySelected();
      get().deleteSelected(false);
    },
    pasteAtPlayhead: () => {
      const { timeline, clipboard, playhead } = get();
      const { timeline: next, ids } = ops.pasteClips(timeline, clipboard, playhead);
      if (ids.length === 0) return;
      commit(next);
      // Select the pasted clips and park the playhead after them, so repeated pastes line up.
      const end = Math.max(...ids.map((id) => ops.clipEnd(ops.findClip(next, id)!.clip)));
      set({ selectedClipIds: ids, selectedClipId: ids[ids.length - 1], playhead: end });
    },
    insertPasteAtPlayhead: () => {
      const { timeline, clipboard, playhead, linkedRipple } = get();
      const { timeline: next, ids } = ops.insertClips(timeline, clipboard, playhead, linkedRipple);
      if (ids.length === 0) return;
      commit(next);
      const end = Math.max(...ids.map((id) => ops.clipEnd(ops.findClip(next, id)!.clip)));
      set({ selectedClipIds: ids, selectedClipId: ids[ids.length - 1], playhead: end });
    },
    addMarkerAtPlayhead: () => {
      const { timeline, playhead } = get();
      const fps = timeline.fps || 24;
      // Markers sit on the frame grid, like the playhead after arrow-key stepping.
      commit(ops.addMarker(timeline, Math.round(playhead * fps) / fps).timeline);
    },
    updateMarker: (id, patch, record = true) => commit(ops.updateMarker(get().timeline, id, patch), record),
    deleteMarker: (id) => {
      commit(ops.deleteMarker(get().timeline, id));
      if (get().editingMarkerId === id) set({ editingMarkerId: null });
      if (get().selectedMarkerId === id) set({ selectedMarkerId: null });
    },
    jumpToMarker: (dir) => {
      const { timeline, playhead } = get();
      const marker = ops.adjacentMarker(timeline, playhead, dir);
      if (marker) set({ playhead: marker.time_sec });
    },
    editMarker: (editingMarkerId) => set({ editingMarkerId }),
    selectMarker: (id) => set(id ? { selectedMarkerId: id, selectedClipId: null, selectedClipIds: [] } : { selectedMarkerId: null }),
    goToMarker: (id) => {
      const marker = get().timeline.markers?.find((m) => m.id === id);
      if (!marker) return;
      set({ isPlaying: false, playhead: marker.time_sec, selectedMarkerId: id, selectedClipId: null, selectedClipIds: [] });
      get().requestScroll(marker.time_sec * get().zoom - 120);
    },
    addClip: (track, clip) => {
      commit(ops.addClip(get().timeline, track, clip));
      set({ selectedClipId: clip.id, selectedClipIds: [clip.id] });
    },
    addMediaClip: (track, item, start) => {
      const clip = ops.makeClip({
        id: ops.newId(item.kind),
        type: ops.mediaClipType(item.kind),
        start_sec: Math.max(0, start),
        duration_sec: item.kind === 'image' ? 4 : 5,
        source_path: item.source_path,
        prompt: item.name,
        status: 'ready',
      });
      get().addClip(track, clip);
    },
    addTextClip: () => {
      const clip = ops.makeClip({
        id: ops.newId('txt'),
        type: 'text',
        start_sec: get().playhead,
        duration_sec: 3,
        text: 'New title',
        status: 'ready',
      });
      get().addClip('overlay_text', clip);
    },
    setTrackState: (track, patch) => {
      const tl = get().timeline;
      commit({ ...tl, track_state: { ...tl.track_state, [track]: { ...tl.track_state[track], ...patch } } });
    },
    setAspect: (aspect_ratio) => commit({ ...get().timeline, aspect_ratio }),
    setTitle: (title) => commit({ ...get().timeline, title }),
    undo: () => {
      const { past, future, timeline } = get();
      const prev = past[past.length - 1];
      if (!prev) return;
      set({ timeline: prev, past: past.slice(0, -1), future: [timeline, ...future] });
      pruneSelection();
    },
    redo: () => {
      const { past, future, timeline } = get();
      const next = future[0];
      if (!next) return;
      set({ timeline: next, past: [...past, timeline], future: future.slice(1) });
      pruneSelection();
    },
  };
});
