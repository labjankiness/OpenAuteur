/** Pure, immutable timeline operations used by the Zustand store (unit-tested in timelineOps.test.ts). */
import {
  AI_CLIP_TYPES,
  DEFAULT_EXPORT_SETTINGS,
  DEFAULT_TRANSFORM,
  MARKER_COLORS,
  SCHEMA_VERSION,
  TRACK_NAMES,
  type Clip,
  type ClipType,
  type Easing,
  type Keyframe,
  type Marker,
  type Timeline,
  type TrackName,
  type Transform,
} from '../types/timeline';

export const MIN_CLIP_SEC = 0.1;

export const TRACK_LABELS: Record<TrackName, string> = {
  overlay_text: 'Overlay / Captions',
  b_roll: 'B-Roll',
  video_main: 'Video',
  voiceover: 'Voiceover',
  sfx: 'SFX',
  music: 'Music',
};

export const TRACK_ACCEPTS: Record<TrackName, 'text' | 'visual' | 'audio'> = {
  overlay_text: 'text',
  b_roll: 'visual',
  video_main: 'visual',
  voiceover: 'audio',
  sfx: 'audio',
  music: 'audio',
};

const round = (n: number) => Math.round(n * 1000) / 1000;

export function newId(prefix: string): string {
  return `${prefix}_${Math.random().toString(36).slice(2, 8)}`;
}

export function makeClip(partial: Partial<Clip> & Pick<Clip, 'type'>): Clip {
  return {
    id: newId('clip'),
    start_sec: 0,
    duration_sec: 4,
    source_path: null,
    source_original_path: null,
    source_in_sec: 0,
    prompt: '',
    text: null,
    requires_3d: false,
    requires_sim: false,
    status: 'planned',
    volume_db: 0,
    transform: { ...DEFAULT_TRANSFORM },
    transition_in: 'none',
    transition_duration_sec: TRANSITION_SEC,
    keyframes: [],
    gen_overrides: null,
    ...partial,
  };
}

export function createEmptyTimeline(projectId: string = newId('proj')): Timeline {
  const emptyState = () => ({ muted: false, solo: false, locked: false });
  return {
    schema_version: SCHEMA_VERSION,
    project_id: projectId,
    title: 'Untitled OpenAuteur Production',
    aspect_ratio: '16:9',
    fps: 24,
    gpu_config: { mode: 'auto', primary_visual_device: 'cuda:0', secondary_audio_llm_device: 'cuda:1' },
    track_state: {
      overlay_text: emptyState(),
      b_roll: emptyState(),
      video_main: emptyState(),
      voiceover: emptyState(),
      sfx: emptyState(),
      music: emptyState(),
    },
    tracks: { overlay_text: [], b_roll: [], video_main: [], voiceover: [], sfx: [], music: [] },
    markers: [],
    thumbnail: { prompt: '', source_path: null, status: 'planned' },
    platform_preset: 'custom',
    target_duration_sec: null,
    caption_style: 'standard',
    export_settings: { ...DEFAULT_EXPORT_SETTINGS },
  };
}

/** Fill contract fields a timeline from an older build may lack (the backend does the same on load). */
export function withContractDefaults(tl: Timeline): Timeline {
  if (tl.export_settings && tl.platform_preset && tl.caption_style && tl.target_duration_sec !== undefined) return tl;
  return {
    ...tl,
    platform_preset: tl.platform_preset ?? 'custom',
    target_duration_sec: tl.target_duration_sec ?? null,
    caption_style: tl.caption_style ?? 'standard',
    export_settings: { ...DEFAULT_EXPORT_SETTINGS, ...tl.export_settings },
  };
}

export function clipEnd(clip: Clip): number {
  return clip.start_sec + clip.duration_sec;
}

export function timelineDuration(tl: Timeline): number {
  let end = 0;
  for (const track of TRACK_NAMES) for (const clip of tl.tracks[track]) end = Math.max(end, clipEnd(clip));
  return end;
}

export function findClip(tl: Timeline, id: string): { track: TrackName; clip: Clip; index: number } | null {
  for (const track of TRACK_NAMES) {
    const index = tl.tracks[track].findIndex((c) => c.id === id);
    if (index >= 0) return { track, clip: tl.tracks[track][index], index };
  }
  return null;
}

const sortClips = (clips: Clip[]) => [...clips].sort((a, b) => a.start_sec - b.start_sec);

function withTrack(tl: Timeline, track: TrackName, clips: Clip[]): Timeline {
  return { ...tl, tracks: { ...tl.tracks, [track]: sortClips(clips) } };
}

function isLocked(tl: Timeline, track: TrackName): boolean {
  return tl.track_state[track]?.locked ?? false;
}

/** Apply `fn` to a single clip; no-op when the clip is missing or its track is locked. */
export function mapClip(tl: Timeline, id: string, fn: (clip: Clip) => Clip): Timeline {
  const hit = findClip(tl, id);
  if (!hit || isLocked(tl, hit.track)) return tl;
  const clips = tl.tracks[hit.track].map((c) => (c.id === id ? fn(c) : c));
  return withTrack(tl, hit.track, clips);
}

export function updateClip(tl: Timeline, id: string, patch: Partial<Clip>): Timeline {
  return mapClip(tl, id, (c) => ({ ...c, ...patch, id: c.id }));
}

export function addClip(tl: Timeline, track: TrackName, clip: Clip): Timeline {
  if (isLocked(tl, track)) return tl;
  return withTrack(tl, track, [...tl.tracks[track], clip]);
}

export function deleteClip(tl: Timeline, id: string): Timeline {
  const hit = findClip(tl, id);
  if (!hit || isLocked(tl, hit.track)) return tl;
  return withTrack(
    tl,
    hit.track,
    tl.tracks[hit.track].filter((c) => c.id !== id),
  );
}

export function moveClip(tl: Timeline, id: string, newStart: number): Timeline {
  return mapClip(tl, id, (c) => ({ ...c, start_sec: round(Math.max(0, newStart)) }));
}

/**
 * Trim a clip edge to `time` (timeline seconds). Trimming the head also advances
 * `source_in_sec` so media stays in sync.
 */
export function trimClip(tl: Timeline, id: string, edge: 'start' | 'end', time: number): Timeline {
  return mapClip(tl, id, (c) => {
    const end = clipEnd(c);
    if (edge === 'end') {
      const newEnd = Math.max(c.start_sec + MIN_CLIP_SEC, time);
      return { ...c, duration_sec: round(newEnd - c.start_sec) };
    }
    const minStart = Math.max(0, c.start_sec - c.source_in_sec); // cannot reveal before source start
    const newStart = Math.min(Math.max(minStart, time), end - MIN_CLIP_SEC);
    const delta = newStart - c.start_sec;
    return {
      ...c,
      start_sec: round(newStart),
      duration_sec: round(end - newStart),
      source_in_sec: round(Math.max(0, c.source_in_sec + delta)),
      keyframes: shiftKeyframes(c.keyframes, -delta, end - newStart),
    };
  });
}

function shiftKeyframes(keyframes: Keyframe[], delta: number, maxTime: number): Keyframe[] {
  return keyframes
    .map((k) => ({ ...k, time_sec: round(k.time_sec + delta) }))
    .filter((k) => k.time_sec >= 0 && k.time_sec <= maxTime);
}

/** Razor-split one clip at `time`. Returns the new timeline and the id of the right-hand piece. */
export function splitClip(tl: Timeline, id: string, time: number): { timeline: Timeline; newId: string | null } {
  const hit = findClip(tl, id);
  if (!hit || isLocked(tl, hit.track)) return { timeline: tl, newId: null };
  const c = hit.clip;
  if (time <= c.start_sec + MIN_CLIP_SEC || time >= clipEnd(c) - MIN_CLIP_SEC) return { timeline: tl, newId: null };
  const leftDur = round(time - c.start_sec);
  const left: Clip = {
    ...c,
    duration_sec: leftDur,
    keyframes: c.keyframes.filter((k) => k.time_sec <= leftDur),
  };
  const right: Clip = {
    ...c,
    id: newId(c.id.split('_')[0] || 'clip'),
    start_sec: round(time),
    duration_sec: round(clipEnd(c) - time),
    source_in_sec: round(c.source_in_sec + leftDur),
    transition_in: 'none',
    keyframes: shiftKeyframes(c.keyframes, -leftDur, clipEnd(c) - time),
  };
  const clips = tl.tracks[hit.track].flatMap((x) => (x.id === id ? [left, right] : [x]));
  return { timeline: withTrack(tl, hit.track, clips), newId: right.id };
}

/**
 * Razor at playhead: splits the selected clip if it is under the playhead,
 * otherwise every clip under the playhead on unlocked tracks.
 */
export function splitAtTime(tl: Timeline, time: number, selectedId: string | null): Timeline {
  if (selectedId) {
    const hit = findClip(tl, selectedId);
    if (hit && time > hit.clip.start_sec && time < clipEnd(hit.clip)) return splitClip(tl, selectedId, time).timeline;
  }
  let next = tl;
  for (const track of TRACK_NAMES) {
    for (const clip of tl.tracks[track]) {
      if (time > clip.start_sec && time < clipEnd(clip)) next = splitClip(next, clip.id, time).timeline;
    }
  }
  return next;
}

/** Extend a clip's tail; AI clips are flagged for regeneration since new frames must be generated. */
export function extendClip(tl: Timeline, id: string, seconds: number): Timeline {
  return mapClip(tl, id, (c) => ({
    ...c,
    duration_sec: round(c.duration_sec + seconds),
    status: AI_CLIP_TYPES.includes(c.type) ? 'planned' : c.status,
  }));
}

// ---------------------------------------------------------------------------- multi-clip edits
/** Delete several clips (clips on locked tracks are kept). */
export function deleteClips(tl: Timeline, ids: readonly string[]): Timeline {
  return ids.reduce((acc, id) => deleteClip(acc, id), tl);
}

const EPS = 1e-6;

/** Total duration of the `removed` clips that end at or before `time` (how far a later clip shifts left). */
function rippleShift(removed: readonly Clip[], time: number): number {
  return removed.filter((r) => clipEnd(r) <= time + EPS).reduce((sum, r) => sum + r.duration_sec, 0);
}

/**
 * Ripple delete: remove the clips and close each gap on its own track, so every later clip on
 * that track moves left by the removed time. Locked tracks are left alone.
 *
 * With `linkCaptions`, captions follow their narration: deleting voiceover clips also deletes the
 * caption clips inside them and shifts later captions on `overlay_text` by the same amount (titles
 * and other text clips on that track only move for deletions on their own track).
 */
export function rippleDelete(tl: Timeline, ids: readonly string[], linkCaptions = false): Timeline {
  const wanted = new Set(ids);
  const removedVoice =
    linkCaptions && !isLocked(tl, 'voiceover') && !isLocked(tl, 'overlay_text')
      ? tl.tracks.voiceover.filter((c) => wanted.has(c.id))
      : [];
  // Captions inside deleted narration go with it; their time is already covered by the voiceover gap.
  const linkedCaptions = new Set<string>();
  for (const c of tl.tracks.overlay_text) {
    const inside = removedVoice.some((v) => c.start_sec >= v.start_sec - EPS && clipEnd(c) <= clipEnd(v) + EPS);
    if (c.type === 'caption' && inside) {
      wanted.add(c.id);
      linkedCaptions.add(c.id);
    }
  }
  let next = tl;
  for (const track of TRACK_NAMES) {
    if (isLocked(tl, track)) continue;
    const removed = tl.tracks[track].filter((c) => wanted.has(c.id) && !linkedCaptions.has(c.id));
    const linked = track === 'overlay_text' ? removedVoice : [];
    if (removed.length === 0 && linked.length === 0 && !tl.tracks[track].some((c) => linkedCaptions.has(c.id))) continue;
    const kept = tl.tracks[track]
      .filter((c) => !wanted.has(c.id))
      .map((c) => {
        const shift = rippleShift(removed, c.start_sec) + (c.type === 'caption' ? rippleShift(linked, c.start_sec) : 0);
        return shift > 0 ? { ...c, start_sec: round(Math.max(0, c.start_sec - shift)) } : c;
      });
    next = withTrack(next, track, kept);
  }
  // Markers follow the edit: the time removed on any unlocked track (overlapping cuts counted once) closes up.
  const spans = TRACK_NAMES.filter((t) => !isLocked(tl, t)).flatMap((t) =>
    tl.tracks[t].filter((c) => wanted.has(c.id)).map((c): [number, number] => [c.start_sec, clipEnd(c)]),
  );
  return withMarkers(next, closeMarkerGaps(markersOf(next), spans));
}

/**
 * Move several clips by the same `delta` seconds (a group drag). Clips on locked tracks stay put,
 * and the delta is clamped so no moved clip goes before 0.
 */
export function moveClips(tl: Timeline, ids: readonly string[], delta: number): Timeline {
  const movable = ids
    .map((id) => findClip(tl, id))
    .filter((hit): hit is NonNullable<typeof hit> => hit !== null && !isLocked(tl, hit.track));
  if (movable.length === 0) return tl;
  const d = Math.max(delta, -Math.min(...movable.map((h) => h.clip.start_sec)));
  if (d === 0) return tl;
  const byId = new Set(movable.map((h) => h.clip.id));
  let next = tl;
  for (const track of new Set(movable.map((h) => h.track))) {
    next = withTrack(
      next,
      track,
      next.tracks[track].map((c) => (byId.has(c.id) ? { ...c, start_sec: round(c.start_sec + d) } : c)),
    );
  }
  return next;
}

/**
 * Copy clips onto their own tracks, `delta` seconds later (Alt-drag, Duplicate). Copies get new ids;
 * clips on locked tracks are skipped. Returns the new timeline and the copies' ids in input order.
 */
export function duplicateClips(tl: Timeline, ids: readonly string[], delta: number): { timeline: Timeline; ids: string[] } {
  let next = tl;
  const created: string[] = [];
  for (const id of ids) {
    const hit = findClip(tl, id);
    if (!hit || isLocked(tl, hit.track)) continue;
    const copy: Clip = {
      ...hit.clip,
      id: newId(hit.clip.id.split('_')[0] || 'clip'),
      start_sec: round(Math.max(0, hit.clip.start_sec + delta)),
      keyframes: [...hit.clip.keyframes],
    };
    next = addClip(next, hit.track, copy);
    created.push(copy.id);
  }
  return { timeline: next, ids: created };
}

/** Time span covered by the clips (for "duplicate after the selection"); null when none exist. */
export function clipsSpan(tl: Timeline, ids: readonly string[]): { start: number; end: number } | null {
  const hits = ids.map((id) => findClip(tl, id)).filter((h): h is NonNullable<typeof h> => h !== null);
  if (hits.length === 0) return null;
  return { start: Math.min(...hits.map((h) => h.clip.start_sec)), end: Math.max(...hits.map((h) => clipEnd(h.clip))) };
}

/** Ids of clips on `tracks` that overlap the time span [t0, t1] (box / marquee selection). */
export function clipsInBox(tl: Timeline, tracks: readonly TrackName[], t0: number, t1: number): string[] {
  const lo = Math.min(t0, t1);
  const hi = Math.max(t0, t1);
  return tracks.flatMap((track) => tl.tracks[track].filter((c) => c.start_sec < hi && clipEnd(c) > lo).map((c) => c.id));
}

export interface ClipboardItem {
  track: TrackName;
  clip: Clip;
}

/** Snapshot clips for the clipboard, in timeline order. */
export function copyClips(tl: Timeline, ids: readonly string[]): ClipboardItem[] {
  return ids
    .map((id) => findClip(tl, id))
    .filter((hit): hit is NonNullable<typeof hit> => hit !== null)
    .map(({ track, clip }) => ({ track, clip: { ...clip, keyframes: [...clip.keyframes] } }))
    .sort((a, b) => a.clip.start_sec - b.clip.start_sec);
}

/**
 * Paste clipboard clips so the earliest one starts at `at`, keeping their relative offsets and
 * tracks. Pasted clips get new ids; clips aimed at locked tracks are skipped.
 */
export function pasteClips(tl: Timeline, items: readonly ClipboardItem[], at: number): { timeline: Timeline; ids: string[] } {
  if (items.length === 0) return { timeline: tl, ids: [] };
  const origin = Math.min(...items.map((i) => i.clip.start_sec));
  let next = tl;
  const ids: string[] = [];
  for (const { track, clip } of items) {
    if (isLocked(next, track)) continue;
    const copy: Clip = {
      ...clip,
      id: newId(clip.id.split('_')[0] || 'clip'),
      start_sec: round(Math.max(0, at + clip.start_sec - origin)),
    };
    next = addClip(next, track, copy);
    ids.push(copy.id);
  }
  return { timeline: next, ids };
}

/**
 * Shift every clip on `track` that starts at or after `at` right by `length`. A clip that straddles
 * `at` is razored there first so its tail moves with the rest (an insert edit). Locked tracks are kept.
 */
function rippleTrackRight(tl: Timeline, track: TrackName, at: number, length: number, only?: (c: Clip) => boolean): Timeline {
  if (isLocked(tl, track) || length <= 0) return tl;
  let next = tl;
  for (const c of tl.tracks[track]) {
    if ((!only || only(c)) && c.start_sec < at - EPS && clipEnd(c) > at + EPS) next = splitClip(next, c.id, at).timeline;
  }
  const shifted = next.tracks[track].map((c) =>
    c.start_sec >= at - EPS && (!only || only(c)) ? { ...c, start_sec: round(c.start_sec + length) } : c,
  );
  return withTrack(next, track, shifted);
}

/**
 * Insert edit (Ctrl+Shift+V, "Duplicate (insert)"): paste the clipboard at `at`, first rippling the
 * later clips on each affected track right by the inserted length (the clipboard's span), so nothing
 * is overwritten. Clips aimed at locked tracks are skipped and locked tracks never move.
 *
 * With `linkCaptions`, inserting on the voiceover also shifts later captions on `overlay_text`
 * (titles stay), like the linked ripple delete.
 */
export function insertClips(
  tl: Timeline,
  items: readonly ClipboardItem[],
  at: number,
  linkCaptions = false,
): { timeline: Timeline; ids: string[] } {
  const usable = items.filter((i) => !isLocked(tl, i.track));
  if (usable.length === 0) return { timeline: tl, ids: [] };
  const origin = Math.min(...usable.map((i) => i.clip.start_sec));
  const length = round(Math.max(...usable.map((i) => clipEnd(i.clip))) - origin);
  const t = round(Math.max(0, at));
  const tracks = new Set(usable.map((i) => i.track));
  let next = tl;
  for (const track of tracks) next = rippleTrackRight(next, track, t, length);
  if (linkCaptions && tracks.has('voiceover') && !tracks.has('overlay_text')) {
    next = rippleTrackRight(next, 'overlay_text', t, length, (c) => c.type === 'caption');
  }
  next = withMarkers(next, shiftMarkersRight(markersOf(next), t, length));
  return pasteClips(next, usable, t);
}

// ---------------------------------------------------------------------------- markers (contract v1.3.0)
const markersOf = (tl: Timeline): Marker[] => tl.markers ?? [];
const sortMarkers = (markers: Marker[]) => [...markers].sort((a, b) => a.time_sec - b.time_sec);

function withMarkers(tl: Timeline, markers: Marker[]): Timeline {
  return markers === tl.markers || (tl.markers === undefined && markers.length === 0) ? tl : { ...tl, markers };
}

/** Insert edit: markers at or after `at` move right by `length` (same rule as the clips). Returns the input array when nothing moves. */
export function shiftMarkersRight(markers: Marker[], at: number, length: number): Marker[] {
  if (length <= 0 || !markers.some((m) => m.time_sec >= at - EPS)) return markers;
  return sortMarkers(markers.map((m) => (m.time_sec >= at - EPS ? { ...m, time_sec: round(m.time_sec + length) } : m)));
}

/**
 * Ripple delete: close up the removed `spans` ([start, end] seconds). A marker moves left by the
 * removed time before it (overlapping spans counted once); one inside a removed span lands at its start.
 * Returns the input array when nothing moves.
 */
export function closeMarkerGaps(markers: Marker[], spans: readonly (readonly [number, number])[]): Marker[] {
  if (markers.length === 0 || spans.length === 0) return markers;
  const merged: [number, number][] = [];
  for (const [s, e] of [...spans].sort((a, b) => a[0] - b[0])) {
    const last = merged[merged.length - 1];
    if (last && s <= last[1] + EPS) last[1] = Math.max(last[1], e);
    else merged.push([s, e]);
  }
  let changed = false;
  const out = markers.map((m) => {
    const removed = merged.reduce((sum, [s, e]) => sum + Math.max(0, Math.min(m.time_sec, e) - s), 0);
    if (removed <= EPS) return m;
    changed = true;
    return { ...m, time_sec: round(Math.max(0, m.time_sec - removed)) };
  });
  return changed ? sortMarkers(out) : markers;
}

/** Add a marker at `time` (label "Marker N", colours cycling). Returns the new timeline and its id. */
export function addMarker(tl: Timeline, time: number, partial: Partial<Omit<Marker, 'id'>> = {}): { timeline: Timeline; id: string } {
  const existing = markersOf(tl);
  const marker: Marker = {
    id: newId('marker'),
    time_sec: round(Math.max(0, time)),
    label: `Marker ${existing.length + 1}`,
    color: MARKER_COLORS[existing.length % MARKER_COLORS.length],
    ...partial,
  };
  marker.time_sec = round(Math.max(0, marker.time_sec));
  return { timeline: { ...tl, markers: sortMarkers([...existing, marker]) }, id: marker.id };
}

/** Move / rename / recolour a marker (time clamped at 0, list kept sorted). No-op for unknown ids. */
export function updateMarker(tl: Timeline, id: string, patch: Partial<Omit<Marker, 'id'>>): Timeline {
  const markers = markersOf(tl);
  const current = markers.find((m) => m.id === id);
  if (!current) return tl;
  const updated: Marker = { ...current, ...patch, id };
  updated.time_sec = round(Math.max(0, updated.time_sec));
  if (updated.time_sec === current.time_sec && updated.label === current.label && updated.color === current.color) return tl;
  return { ...tl, markers: sortMarkers(markers.map((m) => (m.id === id ? updated : m))) };
}

export function deleteMarker(tl: Timeline, id: string): Timeline {
  const markers = markersOf(tl);
  if (!markers.some((m) => m.id === id)) return tl;
  return { ...tl, markers: markers.filter((m) => m.id !== id) };
}

/** The nearest marker strictly after (`dir` 1) or before (`dir` -1) `time`, for [ / ] navigation. */
export function adjacentMarker(tl: Timeline, time: number, dir: 1 | -1): Marker | null {
  const markers = sortMarkers(markersOf(tl));
  if (dir > 0) return markers.find((m) => m.time_sec > time + EPS) ?? null;
  return [...markers].reverse().find((m) => m.time_sec < time - EPS) ?? null;
}

// ---------------------------------------------------------------------------- view
/** End of the content worth showing: the last clip end or marker. */
export function contentEnd(tl: Timeline): number {
  return Math.max(timelineDuration(tl), ...markersOf(tl).map((m) => m.time_sec));
}

/** Zoom (px/s) that fits `duration` seconds into `viewportPx`, with a little room at the end (Shift+Z). */
export function fitZoom(duration: number, viewportPx: number, min: number, max: number, padding = 0.05): number {
  if (duration <= 0 || viewportPx <= 0) return Math.min(max, Math.max(min, viewportPx > 0 ? viewportPx / 30 : min));
  return Math.min(max, Math.max(min, viewportPx / (duration * (1 + padding))));
}

/**
 * Follow the playhead during playback: when the playhead (at lane pixel `x`) leaves the visible
 * window [scrollLeft, scrollLeft + viewportPx - margin], page so it sits `margin` px from the left
 * edge. Returns the new scrollLeft (unchanged while the playhead is in view).
 */
export function followScroll(scrollLeft: number, viewportPx: number, x: number, margin = 40): number {
  if (x < scrollLeft || x > scrollLeft + viewportPx - margin) return Math.max(0, x - margin);
  return scrollLeft;
}

// ---------------------------------------------------------------------------- transitions
/** Default `transition_duration_sec` (contract v1.2.0) and its allowed range. */
export const TRANSITION_SEC = 0.5;
export const MIN_TRANSITION_SEC = 0.1;
export const MAX_TRANSITION_SEC = 3.0;

/** Effective `transition_in` length: the clip's own duration setting, at most the clip length (as the export does). */
export function transitionLength(clip: Clip): number {
  return Math.max(0, Math.min(clip.transition_duration_sec ?? TRANSITION_SEC, clip.duration_sec));
}

/** Set a clip's transition length, clamped to 0.1-3.0 s. */
export function setTransitionDuration(tl: Timeline, id: string, seconds: number): Timeline {
  const sec = round(Math.min(MAX_TRANSITION_SEC, Math.max(MIN_TRANSITION_SEC, seconds)));
  return mapClip(tl, id, (c) => (c.transition_duration_sec === sec ? c : { ...c, transition_duration_sec: sec }));
}

/** Progress 0..1 of a clip's `transition_in` at `localTime`, or null when no transition is running. */
export function transitionProgress(clip: Clip, localTime: number): number | null {
  const len = transitionLength(clip);
  if (clip.transition_in === 'none' || len <= 0 || localTime < 0 || localTime >= len) return null;
  return localTime / len;
}

/**
 * Clips held on screen past their end because the next clip on the same track crossfades in
 * from them (the compiler freezes the outgoing clip's last frame for the incoming clip's transition length).
 */
export function crossfadeHeldClips(tl: Timeline, track: TrackName, time: number): Clip[] {
  const clips = tl.tracks[track];
  return clips.filter((prev) => {
    const end = clipEnd(prev);
    if (time < end) return false;
    return clips.some(
      (n) =>
        n.id !== prev.id &&
        n.transition_in === 'crossfade' &&
        Math.abs(n.start_sec - end) < 0.05 &&
        time >= n.start_sec &&
        time < end + transitionLength(n),
    );
  });
}

// ---------------------------------------------------------------------------- snapping
export function snapCandidates(tl: Timeline, exclude: string | null | readonly string[], playhead: number): number[] {
  const skip = new Set(exclude === null ? [] : typeof exclude === 'string' ? [exclude] : exclude);
  const points = new Set<number>([0, playhead]);
  for (const track of TRACK_NAMES) {
    for (const clip of tl.tracks[track]) {
      if (skip.has(clip.id)) continue;
      points.add(clip.start_sec);
      points.add(clipEnd(clip));
    }
  }
  for (const m of markersOf(tl)) if (!skip.has(m.id)) points.add(m.time_sec);
  return [...points];
}

export function snapTime(time: number, candidates: number[], threshold: number): number {
  let best = time;
  let bestDist = threshold;
  for (const p of candidates) {
    const d = Math.abs(p - time);
    if (d <= bestDist) {
      best = p;
      bestDist = d;
    }
  }
  return best;
}

// ---------------------------------------------------------------------------- playback helpers
export function clipsAt(tl: Timeline, track: TrackName, time: number): Clip[] {
  return tl.tracks[track].filter((c) => time >= c.start_sec && time < clipEnd(c));
}

export function isTrackActive(tl: Timeline, track: TrackName): boolean {
  const anySolo = TRACK_NAMES.some((t) => tl.track_state[t]?.solo);
  const state = tl.track_state[track];
  if (!state) return true;
  if (state.muted) return false;
  return anySolo ? state.solo : true;
}

export function dbToGain(db: number): number {
  if (db <= -60) return 0;
  return Math.pow(10, db / 20);
}

const EASE: Record<Easing, (t: number) => number> = {
  linear: (t) => t,
  ease_in: (t) => t * t,
  ease_out: (t) => 1 - (1 - t) * (1 - t),
  ease_in_out: (t) => (t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2),
};

/** Transform at `localTime` (seconds from clip start). Keyframes override the static transform. */
export function transformAt(clip: Clip, localTime: number): Transform {
  const kfs = [...clip.keyframes].sort((a, b) => a.time_sec - b.time_sec);
  if (kfs.length === 0) return clip.transform;
  if (localTime <= kfs[0].time_sec) return pickTransform(kfs[0]);
  const last = kfs[kfs.length - 1];
  if (localTime >= last.time_sec) return pickTransform(last);
  for (let i = 0; i < kfs.length - 1; i++) {
    const a = kfs[i];
    const b = kfs[i + 1];
    if (localTime >= a.time_sec && localTime <= b.time_sec) {
      const span = b.time_sec - a.time_sec || 1;
      const t = EASE[b.easing]((localTime - a.time_sec) / span);
      const lerp = (x: number, y: number) => x + (y - x) * t;
      return { x: lerp(a.x, b.x), y: lerp(a.y, b.y), scale: lerp(a.scale, b.scale), rotation: lerp(a.rotation, b.rotation) };
    }
  }
  return pickTransform(last);
}

function pickTransform(k: Keyframe): Transform {
  return { x: k.x, y: k.y, scale: k.scale, rotation: k.rotation };
}

/** Insert or replace a keyframe at `localTime` with the clip's current transform at that time. */
export function upsertKeyframe(clip: Clip, localTime: number, transform?: Transform): Keyframe[] {
  const t = round(Math.min(Math.max(0, localTime), clip.duration_sec));
  const value = transform ?? transformAt(clip, t);
  const others = clip.keyframes.filter((k) => Math.abs(k.time_sec - t) > 0.01);
  return [...others, { ...value, time_sec: t, easing: 'linear' as Easing }].sort((a, b) => a.time_sec - b.time_sec);
}

/**
 * Merge generation results from a server timeline without discarding local edits:
 * - matched clips take the server's status/source_path/source_in_sec/source_original_path and the seed a Pro clip was generated with (and duration for narration,
 *   whose real length is only known after TTS);
 * - caption clips are owned by the scheduler (Whisper retiming replaces them), so the server's
 *   caption set wins; other clips the server added are appended.
 */
export function mergeServerTimeline(local: Timeline, server: Timeline): Timeline {
  const tracks = { ...local.tracks };
  for (const track of TRACK_NAMES) {
    const serverById = new Map(server.tracks[track].map((c) => [c.id, c]));
    const localIds = new Set(local.tracks[track].map((c) => c.id));
    const merged = local.tracks[track]
      .filter((c) => c.type !== 'caption' || serverById.has(c.id))
      .map((c) => {
        const s = serverById.get(c.id);
        if (!s) return c;
        return {
          ...c,
          status: s.status,
          source_path: s.source_path ?? c.source_path,
          source_in_sec: s.source_path ? s.source_in_sec : c.source_in_sec,
          source_original_path: s.source_path ? (s.source_original_path ?? null) : (c.source_original_path ?? null),
          // The seed the job used is kept for Pro clips; other override edits made meanwhile stay.
          gen_overrides:
            c.gen_overrides && s.gen_overrides && s.gen_overrides.seed !== null
              ? { ...c.gen_overrides, seed: s.gen_overrides.seed }
              : c.gen_overrides,
          duration_sec: c.type === 'tts' || c.type === 'caption' ? s.duration_sec : c.duration_sec,
          start_sec: c.type === 'caption' ? s.start_sec : c.start_sec,
          text: c.type === 'caption' ? s.text : c.text,
        };
      });
    const added = server.tracks[track].filter((c) => !localIds.has(c.id));
    tracks[track] = [...merged, ...added].sort((a, b) => a.start_sec - b.start_sec);
  }
  return { ...local, gpu_config: server.gpu_config, thumbnail: server.thumbnail, tracks };
}

export function mediaClipType(kind: 'video' | 'image' | 'audio'): ClipType {
  return kind === 'video' ? 'media_video' : kind === 'image' ? 'media_image' : 'media_audio';
}

export function formatTimecode(sec: number, fps: number): string {
  const s = Math.max(0, sec);
  const m = Math.floor(s / 60);
  const ss = Math.floor(s % 60);
  const ff = Math.floor((s - Math.floor(s)) * fps);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(m)}:${pad(ss)}:${pad(ff)}`;
}
