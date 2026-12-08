import { create } from 'zustand';
import { api } from '../lib/api';
import * as ops from '../lib/timelineOps';
import type { MediaItem } from '../types/api';
import type { AspectRatio, Clip, Timeline, TrackName, TrackState } from '../types/timeline';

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
  playhead: number;
  isPlaying: boolean;
  /** Pixels per second. */
  zoom: number;
  snap: boolean;
  safeZones: boolean;
  /** Ripple delete on the voiceover also removes/shifts its captions. */
  linkedRipple: boolean;
  past: Timeline[];
  future: Timeline[];
  /** Timeline object as last saved/loaded; `timeline !== savedTimeline` means unsaved changes. */
  savedTimeline: Timeline | null;
  isSaving: boolean;
  projectError: string | null;

  // projects
  newProject: () => void;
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
  copySelected: () => void;
  cutSelected: () => void;
  pasteAtPlayhead: () => void;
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
    const { timeline, selectedClipIds, selectedClipId } = get();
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
    playhead: 0,
    isPlaying: false,
    zoom: 60,
    snap: true,
    safeZones: true,
    linkedRipple: true,
    past: [],
    future: [],
    savedTimeline: null,
    isSaving: false,
    projectError: null,

    newProject: () => {
      set({
        timeline: ops.createEmptyTimeline(),
        savedTimeline: null,
        past: [],
        future: [],
        selectedClipId: null,
        selectedClipIds: [],
        playhead: 0,
        isPlaying: false,
        projectError: null,
      });
    },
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
        const timeline = await api.loadProject(projectId);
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
    selectClip: (id, additive = false) => {
      if (!id) return set({ selectedClipId: null, selectedClipIds: [] });
      if (!additive) return set({ selectedClipId: id, selectedClipIds: [id] });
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
      set({ selectedClipIds: merged, selectedClipId: merged[merged.length - 1] ?? null });
    },

    checkpoint: () => {
      const { timeline, past } = get();
      set({ past: [...past, timeline].slice(-HISTORY_LIMIT), future: [] });
    },
    setTimeline: (tl, record = true) => {
      commit(tl, record);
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
