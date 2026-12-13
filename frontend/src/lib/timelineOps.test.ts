import { describe, expect, it } from 'vitest';
import sharedExample from '../../../shared/timeline_schema.json';
import type { Timeline } from '../types/timeline';
import {
  addMarker,
  adjacentMarker,
  closeMarkerGaps,
  shiftMarkersRight,
  contentEnd,
  deleteMarker,
  fitZoom,
  followScroll,
  insertClips,
  updateMarker,
  clipsInBox,
  clipsSpan,
  duplicateClips,
  setTransitionDuration,
  transitionLength,
  copyClips,
  deleteClip,
  createEmptyTimeline,
  crossfadeHeldClips,
  pasteClips,
  rippleDelete,
  transitionProgress,
  extendClip,
  findClip,
  isTrackActive,
  makeClip,
  mergeServerTimeline,
  moveClips,
  snapCandidates,
  snapTime,
  splitAtTime,
  splitClip,
  timelineDuration,
  transformAt,
  trimClip,
  updateClip,
} from './timelineOps';

function withClip(): Timeline {
  const tl = createEmptyTimeline();
  tl.tracks.video_main = [makeClip({ id: 'a', type: 'media_video', start_sec: 2, duration_sec: 4, source_in_sec: 1, status: 'ready' })];
  return tl;
}

describe('contract', () => {
  it('shared example has every key the TS Timeline declares', () => {
    const empty = createEmptyTimeline();
    expect(Object.keys(sharedExample).sort()).toEqual(Object.keys(empty).sort());
    const clipKeys = Object.keys(sharedExample.tracks.video_main[0]).sort();
    expect(clipKeys).toEqual(Object.keys(makeClip({ type: 'ai_video' })).sort());
  });
});

describe('timelineOps', () => {
  it('splits a clip and offsets source_in_sec', () => {
    const { timeline, newId } = splitClip(withClip(), 'a', 3.5);
    const [left, right] = timeline.tracks.video_main;
    expect(left.duration_sec).toBe(1.5);
    expect(right.id).toBe(newId);
    expect(right.start_sec).toBe(3.5);
    expect(right.duration_sec).toBe(2.5);
    expect(right.source_in_sec).toBe(2.5);
  });

  it('razor at playhead without selection splits all clips under it', () => {
    const tl = withClip();
    tl.tracks.music = [makeClip({ id: 'm', type: 'music', start_sec: 0, duration_sec: 10 })];
    const next = splitAtTime(tl, 4, null);
    expect(next.tracks.video_main).toHaveLength(2);
    expect(next.tracks.music).toHaveLength(2);
  });

  it('trims the head and advances source_in_sec, clamped to source start', () => {
    const t1 = trimClip(withClip(), 'a', 'start', 3);
    expect(findClip(t1, 'a')?.clip).toMatchObject({ start_sec: 3, duration_sec: 3, source_in_sec: 2 });
    const t2 = trimClip(withClip(), 'a', 'start', 0);
    expect(findClip(t2, 'a')?.clip).toMatchObject({ start_sec: 1, source_in_sec: 0, duration_sec: 5 });
  });

  it('trims the tail with a minimum length', () => {
    const t = trimClip(withClip(), 'a', 'end', 1);
    expect(findClip(t, 'a')?.clip.duration_sec).toBeCloseTo(0.1);
  });

  it('respects locked tracks', () => {
    const tl = withClip();
    tl.track_state.video_main.locked = true;
    expect(updateClip(tl, 'a', { start_sec: 9 })).toBe(tl);
    expect(splitClip(tl, 'a', 3).timeline).toBe(tl);
  });

  it('extending an AI clip marks it for regeneration', () => {
    const tl = createEmptyTimeline();
    tl.tracks.video_main = [makeClip({ id: 'g', type: 'ai_video', status: 'ready' })];
    const c = findClip(extendClip(tl, 'g', 3), 'g')!.clip;
    expect(c.duration_sec).toBe(7);
    expect(c.status).toBe('planned');
  });

  it('snaps within threshold only', () => {
    expect(snapTime(2.04, [0, 2, 5], 0.1)).toBe(2);
    expect(snapTime(2.3, [0, 2, 5], 0.1)).toBe(2.3);
  });

  it('mute/solo logic', () => {
    const tl = withClip();
    expect(isTrackActive(tl, 'music')).toBe(true);
    tl.track_state.voiceover.solo = true;
    expect(isTrackActive(tl, 'music')).toBe(false);
    expect(isTrackActive(tl, 'voiceover')).toBe(true);
    tl.track_state.voiceover.muted = true;
    expect(isTrackActive(tl, 'voiceover')).toBe(false);
  });

  it('interpolates keyframes', () => {
    const clip = makeClip({
      type: 'ai_video',
      keyframes: [
        { time_sec: 0, x: 0, y: 0, scale: 1, rotation: 0, easing: 'linear' },
        { time_sec: 2, x: 100, y: 0, scale: 2, rotation: 0, easing: 'linear' },
      ],
    });
    expect(transformAt(clip, 1)).toMatchObject({ x: 50, scale: 1.5 });
    expect(transformAt(clip, 5).x).toBe(100);
  });

  it('merges server statuses without clobbering local edits', () => {
    const local = updateClip(withClip(), 'a', { prompt: 'local edit' });
    const server = structuredClone(withClip());
    server.tracks.video_main[0].status = 'failed';
    server.tracks.video_main[0].source_path = 'proj_001/gen/a.mp4';
    const merged = findClip(mergeServerTimeline(local, server), 'a')!.clip;
    expect(merged).toMatchObject({ prompt: 'local edit', status: 'failed', source_path: 'proj_001/gen/a.mp4' });
  });

  it('keeps the upscale original and the seed a Pro clip was generated with', () => {
    const local = updateClip(withClip(), 'a', { gen_overrides: { model: null, seed: null, steps: 12, cfg: null } });
    const server = structuredClone(withClip());
    server.tracks.video_main[0].source_path = 'p/gen/a_up.mp4';
    server.tracks.video_main[0].source_original_path = 'p/gen/a.mp4';
    server.tracks.video_main[0].gen_overrides = { model: null, seed: 99, steps: 8, cfg: null };
    const merged = findClip(mergeServerTimeline(local, server), 'a')!.clip;
    expect(merged).toMatchObject({ source_original_path: 'p/gen/a.mp4', gen_overrides: { seed: 99, steps: 12 } });
    const plain = findClip(mergeServerTimeline(withClip(), server), 'a')!.clip;
    expect(plain.gen_overrides ?? null).toBeNull(); // no overrides set: stays random on regenerate
  });

  it('new projects get distinct, API-safe ids', () => {
    const a = createEmptyTimeline().project_id;
    const b = createEmptyTimeline().project_id;
    expect(a).not.toBe(b);
    expect(a).toMatch(/^[A-Za-z0-9_-]{1,64}$/);
  });

  it('adopts scheduler-retimed captions and narration length', () => {
    const local = withClip();
    local.tracks.voiceover = [makeClip({ id: 'vo', type: 'tts', start_sec: 0, duration_sec: 4, text: 'hi there' })];
    local.tracks.overlay_text = [makeClip({ id: 'cap_old', type: 'caption', start_sec: 0, duration_sec: 4, text: 'hi there' })];
    const server = structuredClone(local);
    server.tracks.voiceover[0] = { ...server.tracks.voiceover[0], duration_sec: 2.5, status: 'ready', source_path: 'p/vo.wav' };
    server.tracks.overlay_text = [makeClip({ id: 'cap_vo_00', type: 'caption', start_sec: 0.1, duration_sec: 2, text: 'hi there', status: 'ready' })];
    const merged = mergeServerTimeline(local, server);
    expect(merged.tracks.voiceover[0]).toMatchObject({ duration_sec: 2.5, source_path: 'p/vo.wav' });
    expect(merged.tracks.overlay_text.map((c) => c.id)).toEqual(['cap_vo_00']);
  });

  it('computes duration', () => {
    expect(timelineDuration(withClip())).toBe(6);
  });
});

function threeClips(): Timeline {
  const tl = createEmptyTimeline();
  tl.tracks.video_main = [
    makeClip({ id: 'a', type: 'media_video', start_sec: 0, duration_sec: 2 }),
    makeClip({ id: 'b', type: 'media_video', start_sec: 2, duration_sec: 3 }),
    makeClip({ id: 'c', type: 'media_video', start_sec: 5, duration_sec: 1 }),
  ];
  tl.tracks.music = [makeClip({ id: 'm', type: 'media_audio', start_sec: 4, duration_sec: 4 })];
  return tl;
}

describe('ripple delete', () => {
  it('closes the gap on the same track only', () => {
    const out = rippleDelete(threeClips(), ['b']);
    expect(out.tracks.video_main.map((c) => [c.id, c.start_sec])).toEqual([
      ['a', 0],
      ['c', 2],
    ]);
    expect(out.tracks.music[0].start_sec).toBe(4);
  });

  it('sums every removed clip before a survivor', () => {
    const out = rippleDelete(threeClips(), ['a', 'b']);
    expect(out.tracks.video_main.map((c) => [c.id, c.start_sec])).toEqual([['c', 0]]);
  });

  it('leaves locked tracks alone', () => {
    const tl = threeClips();
    tl.track_state.video_main.locked = true;
    expect(rippleDelete(tl, ['b'])).toBe(tl);
  });
});

describe('copy / paste', () => {
  it('pastes at the target time keeping offsets, tracks and fresh ids', () => {
    const tl = threeClips();
    const items = copyClips(tl, ['c', 'm', 'b']);
    expect(items.map((i) => i.clip.id)).toEqual(['b', 'm', 'c']);
    const { timeline, ids } = pasteClips(tl, items, 10);
    expect(ids).toHaveLength(3);
    expect(ids).not.toContain('b');
    const starts = ids.map((id) => {
      const hit = findClip(timeline, id)!;
      return [hit.track, hit.clip.start_sec];
    });
    expect(starts).toEqual([
      ['video_main', 10],
      ['music', 12],
      ['video_main', 13],
    ]);
    expect(tl.tracks.video_main).toHaveLength(3); // input not mutated
  });

  it('skips clips aimed at locked tracks', () => {
    const tl = threeClips();
    tl.track_state.music.locked = true;
    const { ids } = pasteClips(tl, copyClips(tl, ['a', 'm']), 0);
    expect(ids).toHaveLength(1);
  });
});

describe('transitions', () => {
  it('reports progress over the first half second', () => {
    const clip = makeClip({ type: 'ai_video', transition_in: 'fade_black' });
    expect(transitionProgress(clip, 0)).toBe(0);
    expect(transitionProgress(clip, 0.25)).toBeCloseTo(0.5);
    expect(transitionProgress(clip, 0.5)).toBeNull();
    expect(transitionProgress({ ...clip, transition_in: 'none' }, 0.1)).toBeNull();
  });

  it('holds the outgoing clip during a crossfade', () => {
    const tl = threeClips();
    tl.tracks.video_main[1] = { ...tl.tracks.video_main[1], transition_in: 'crossfade' };
    expect(crossfadeHeldClips(tl, 'video_main', 2.2).map((c) => c.id)).toEqual(['a']);
    expect(crossfadeHeldClips(tl, 'video_main', 2.6)).toEqual([]);
    // c has no crossfade, so b is not held after it ends
    expect(crossfadeHeldClips(tl, 'video_main', 5.2)).toEqual([]);
  });
});

function narrated(): Timeline {
  const tl = createEmptyTimeline();
  tl.tracks.voiceover = [
    makeClip({ id: 'vo1', type: 'tts', start_sec: 0, duration_sec: 4 }),
    makeClip({ id: 'vo2', type: 'tts', start_sec: 4, duration_sec: 3 }),
    makeClip({ id: 'vo3', type: 'tts', start_sec: 7, duration_sec: 2 }),
  ];
  tl.tracks.overlay_text = [
    makeClip({ id: 'cap1', type: 'caption', start_sec: 0, duration_sec: 2 }),
    makeClip({ id: 'cap2', type: 'caption', start_sec: 4.5, duration_sec: 2 }),
    makeClip({ id: 'cap3', type: 'caption', start_sec: 7, duration_sec: 2 }),
    makeClip({ id: 'title', type: 'text', start_sec: 8, duration_sec: 1 }),
  ];
  return tl;
}

describe('linked ripple', () => {
  it('removes captions inside deleted narration and shifts later captions only', () => {
    const out = rippleDelete(narrated(), ['vo2'], true);
    expect(out.tracks.voiceover.map((c) => [c.id, c.start_sec])).toEqual([
      ['vo1', 0],
      ['vo3', 4],
    ]);
    expect(out.tracks.overlay_text.map((c) => [c.id, c.start_sec])).toEqual([
      ['cap1', 0],
      ['cap3', 4],
      ['title', 8], // titles are not tied to narration
    ]);
  });

  it('gives the same result when the caption is selected along with its narration', () => {
    const a = rippleDelete(narrated(), ['vo2'], true);
    const b = rippleDelete(narrated(), ['vo2', 'cap2'], true);
    expect(b.tracks.overlay_text).toEqual(a.tracks.overlay_text);
  });

  it('leaves captions alone when unlinked or when either track is locked', () => {
    expect(rippleDelete(narrated(), ['vo2'], false).tracks.overlay_text).toHaveLength(4);
    const locked = narrated();
    locked.track_state.overlay_text.locked = true;
    expect(rippleDelete(locked, ['vo2'], true).tracks.overlay_text).toBe(locked.tracks.overlay_text);
  });
});

describe('group move', () => {
  it('moves every clip by the same delta across tracks', () => {
    const out = moveClips(threeClips(), ['b', 'm'], 1.5);
    expect(findClip(out, 'b')!.clip.start_sec).toBe(3.5);
    expect(findClip(out, 'm')!.clip.start_sec).toBe(5.5);
    expect(findClip(out, 'a')!.clip.start_sec).toBe(0);
  });

  it('clamps so the earliest clip stops at 0 and skips locked tracks', () => {
    const tl = threeClips();
    tl.track_state.music.locked = true;
    const out = moveClips(tl, ['b', 'c', 'm'], -10);
    expect(findClip(out, 'b')!.clip.start_sec).toBe(0);
    expect(findClip(out, 'c')!.clip.start_sec).toBe(3);
    expect(findClip(out, 'm')!.clip.start_sec).toBe(4);
  });

  it('excludes the whole group from snap points', () => {
    const points = snapCandidates(threeClips(), ['b', 'c'], 0);
    expect(points).not.toContain(6); // c's end
    expect(points).toContain(2); // a's end (also b's start, still a real edge)
  });
});

describe('box selection', () => {
  it('returns clips overlapping the time span on the given tracks', () => {
    const tl = threeClips();
    expect(clipsInBox(tl, ['video_main'], 1.5, 2.5)).toEqual(['a', 'b']);
    expect(clipsInBox(tl, ['video_main', 'music'], 5.5, 4.5)).toEqual(['b', 'c', 'm']);
    expect(clipsInBox(tl, ['video_main'], 4.2, 4.8)).toEqual(['b']);
    expect(clipsInBox(tl, ['sfx'], 0, 100)).toEqual([]);
  });
});

describe('transition length (contract v1.2.0)', () => {
  it('defaults to 0.5 s, clamps edits to 0.1-3.0 and renders at most the clip length', () => {
    const tl = threeClips(); // c is 1 s long
    expect(findClip(tl, 'b')!.clip.transition_duration_sec).toBe(0.5);
    let out = setTransitionDuration(tl, 'b', 9);
    expect(findClip(out, 'b')!.clip.transition_duration_sec).toBe(3);
    out = setTransitionDuration(out, 'b', 0);
    expect(findClip(out, 'b')!.clip.transition_duration_sec).toBe(0.1);
    out = setTransitionDuration(tl, 'c', 2.5);
    expect(transitionLength(findClip(out, 'c')!.clip)).toBe(1);
  });

  it('drives preview progress and the crossfade hold', () => {
    const tl = setTransitionDuration(threeClips(), 'b', 2);
    tl.tracks.video_main[1] = { ...findClip(tl, 'b')!.clip, transition_in: 'crossfade' };
    const b = findClip(tl, 'b')!.clip;
    expect(transitionProgress(b, 1)).toBeCloseTo(0.5);
    expect(transitionProgress(b, 2)).toBeNull();
    expect(crossfadeHeldClips(tl, 'video_main', 3.9).map((c) => c.id)).toEqual(['a']); // held for 2 s, not 0.5
    expect(crossfadeHeldClips(tl, 'video_main', 4.1)).toEqual([]);
  });
});

describe('duplicate', () => {
  it('copies clips onto their tracks with new ids, offset by delta', () => {
    const tl = threeClips();
    const span = clipsSpan(tl, ['a', 'b'])!;
    expect(span).toEqual({ start: 0, end: 5 });
    const { timeline, ids } = duplicateClips(tl, ['a', 'b'], span.end - span.start);
    expect(ids).toHaveLength(2);
    expect(ids.map((id) => findClip(timeline, id)!.clip.start_sec)).toEqual([5, 7]);
    expect(timeline.tracks.video_main).toHaveLength(5);
    expect(findClip(timeline, 'a')!.clip.start_sec).toBe(0); // originals untouched
  });

  it('skips locked tracks', () => {
    const tl = threeClips();
    tl.track_state.music.locked = true;
    expect(duplicateClips(tl, ['m', 'a'], 0).ids).toHaveLength(1);
    expect(clipsSpan(tl, ['nope'])).toBeNull();
  });
});

describe('insert edits', () => {
  function track(): Timeline {
    const tl = createEmptyTimeline();
    tl.tracks.video_main = [
      makeClip({ id: 'v1', type: 'media_video', start_sec: 0, duration_sec: 2 }),
      makeClip({ id: 'v2', type: 'media_video', start_sec: 2, duration_sec: 2 }),
      makeClip({ id: 'v3', type: 'media_video', start_sec: 4, duration_sec: 2 }),
    ];
    tl.tracks.music = [makeClip({ id: 'm', type: 'music', start_sec: 0, duration_sec: 10 })];
    return tl;
  }

  it('ripples later clips on the affected track right by the inserted length', () => {
    const tl = track();
    const { timeline, ids } = insertClips(tl, copyClips(tl, ['v1']), 2);
    expect(ids).toHaveLength(1);
    expect(timeline.tracks.video_main.map((c) => [c.id, c.start_sec])).toEqual([
      ['v1', 0],
      [ids[0], 2],
      ['v2', 4],
      ['v3', 6],
    ]);
    expect(timeline.tracks.music).toBe(tl.tracks.music); // other tracks untouched
  });

  it('razors a clip that straddles the insert point and moves its tail', () => {
    const { timeline, ids } = insertClips(track(), copyClips(track(), ['v1']), 3);
    const spans = timeline.tracks.video_main.map((c) => [c.start_sec, c.duration_sec]);
    expect(spans).toEqual([
      [0, 2],
      [2, 1], // head of v2
      [3, 2], // inserted copy
      [5, 1], // tail of v2
      [6, 2], // v3
    ]);
    expect(timeline.tracks.video_main[2].id).toBe(ids[0]);
    expect(timeline.tracks.video_main[3].source_in_sec).toBe(1);
  });

  it('uses the whole clipboard span on every affected track', () => {
    const tl = track();
    tl.tracks.voiceover = [makeClip({ id: 'vo', type: 'tts', start_sec: 5, duration_sec: 1 })];
    const items = copyClips(tl, ['v1', 'v2']); // 4 s
    items.push({ track: 'voiceover', clip: makeClip({ id: 'x', type: 'tts', start_sec: 1, duration_sec: 1 }) });
    const { timeline } = insertClips(tl, items, 4);
    expect(timeline.tracks.voiceover.find((c) => c.id === 'vo')!.start_sec).toBe(9);
    expect(timeline.tracks.video_main.find((c) => c.id === 'v3')!.start_sec).toBe(8);
  });

  it('skips locked tracks entirely', () => {
    const tl = track();
    tl.track_state.video_main.locked = true;
    const out = insertClips(tl, copyClips(tl, ['v1']), 2);
    expect(out.ids).toEqual([]);
    expect(out.timeline).toBe(tl);
  });

  it('shifts later captions with the voiceover when linked, but never titles', () => {
    const tl = createEmptyTimeline();
    tl.tracks.voiceover = [
      makeClip({ id: 'vo1', type: 'tts', start_sec: 0, duration_sec: 2 }),
      makeClip({ id: 'vo2', type: 'tts', start_sec: 2, duration_sec: 2 }),
    ];
    tl.tracks.overlay_text = [
      makeClip({ id: 'cap1', type: 'caption', start_sec: 0, duration_sec: 2 }),
      makeClip({ id: 'cap2', type: 'caption', start_sec: 2, duration_sec: 2 }),
      makeClip({ id: 'title', type: 'text', start_sec: 3, duration_sec: 2 }),
    ];
    const linked = insertClips(tl, copyClips(tl, ['vo1']), 2, true).timeline;
    expect(linked.tracks.overlay_text.map((c) => [c.id, c.start_sec])).toEqual([
      ['cap1', 0],
      ['title', 3],
      ['cap2', 4],
    ]);
    expect(insertClips(tl, copyClips(tl, ['vo1']), 2, false).timeline.tracks.overlay_text).toBe(tl.tracks.overlay_text);
    const locked = structuredClone(tl);
    locked.track_state.overlay_text.locked = true;
    expect(insertClips(locked, copyClips(locked, ['vo1']), 2, true).timeline.tracks.overlay_text).toBe(locked.tracks.overlay_text);
  });
});

describe('linked insert razors a straddling caption', () => {
  it('splits a caption across the insert point and moves only its tail', () => {
    const tl = createEmptyTimeline();
    tl.tracks.voiceover = [makeClip({ id: 'vo1', type: 'tts', start_sec: 0, duration_sec: 2 })];
    tl.tracks.overlay_text = [
      makeClip({ id: 'cap1', type: 'caption', text: 'hello there', start_sec: 1, duration_sec: 2 }),
      makeClip({ id: 'title', type: 'text', start_sec: 0.5, duration_sec: 2 }),
    ];
    const out = insertClips(tl, copyClips(tl, ['vo1']), 2, true).timeline;
    const caps = out.tracks.overlay_text.filter((c) => c.type === 'caption').map((c) => [c.start_sec, c.duration_sec, c.text]);
    expect(caps).toEqual([[1, 1, 'hello there'], [4, 1, 'hello there']]);
    // titles are never razored or moved
    expect(out.tracks.overlay_text.find((c) => c.id === 'title')).toEqual(tl.tracks.overlay_text[1]);
    // unlinked: nothing happens to captions
    expect(insertClips(tl, copyClips(tl, ['vo1']), 2, false).timeline.tracks.overlay_text).toBe(tl.tracks.overlay_text);
  });
});

describe('markers (contract v1.3.0)', () => {
  it('adds, renames, moves (kept sorted, clamped) and deletes markers', () => {
    let tl = createEmptyTimeline();
    expect(tl.markers).toEqual([]);
    const a = addMarker(tl, 5);
    const b = addMarker(a.timeline, 2);
    tl = b.timeline;
    expect(tl.markers.map((m) => [m.label, m.time_sec])).toEqual([
      ['Marker 2', 2],
      ['Marker 1', 5],
    ]);
    expect(tl.markers[0].color).not.toBe(tl.markers[1].color);
    tl = updateMarker(tl, a.id, { label: 'Drop', time_sec: -3 });
    expect(tl.markers.map((m) => [m.label, m.time_sec])).toEqual([
      ['Drop', 0],
      ['Marker 2', 2],
    ]);
    expect(updateMarker(tl, 'missing', { label: 'x' })).toBe(tl);
    expect(updateMarker(tl, a.id, { label: 'Drop' })).toBe(tl);
    tl = deleteMarker(tl, a.id);
    expect(tl.markers.map((m) => m.id)).toEqual([b.id]);
  });

  it('copes with timelines from before v1.3.0 (no markers key)', () => {
    const old = { ...createEmptyTimeline() } as Partial<Timeline>;
    delete old.markers;
    const { timeline } = addMarker(old as Timeline, 1);
    expect(timeline.markers).toHaveLength(1);
    expect(adjacentMarker(old as Timeline, 0, 1)).toBeNull();
  });

  it('are snap targets (excluding the dragged marker) and navigable', () => {
    let tl = withClip();
    const m1 = addMarker(tl, 7.5);
    const m2 = addMarker(m1.timeline, 9);
    tl = m2.timeline;
    expect(snapCandidates(tl, null, 0)).toContain(7.5);
    expect(snapCandidates(tl, [m1.id], 0)).not.toContain(7.5);
    expect(adjacentMarker(tl, 7.5, 1)?.id).toBe(m2.id);
    expect(adjacentMarker(tl, 7.5, -1)).toBeNull();
    expect(adjacentMarker(tl, 10, -1)?.id).toBe(m2.id);
    expect(contentEnd(tl)).toBe(9);
  });
});

describe('markers follow edits', () => {
  function edited(): Timeline {
    let tl = createEmptyTimeline();
    tl.tracks.video_main = [
      makeClip({ id: 'v1', type: 'media_video', start_sec: 0, duration_sec: 2 }),
      makeClip({ id: 'v2', type: 'media_video', start_sec: 2, duration_sec: 2 }),
      makeClip({ id: 'v3', type: 'media_video', start_sec: 4, duration_sec: 2 }),
    ];
    for (const t of [1, 3, 5]) tl = addMarker(tl, t, { label: `m${t}` }).timeline;
    return tl;
  }
  const times = (tl: Timeline) => tl.markers.map((m) => [m.label, m.time_sec]);

  it('insert edits move markers at or after the insert point right by the inserted length', () => {
    const tl = edited();
    const { timeline } = insertClips(tl, copyClips(tl, ['v1']), 3); // 2 s inserted at 3 s
    expect(times(timeline)).toEqual([['m1', 1], ['m3', 5], ['m5', 7]]);
    expect(times(tl)).toEqual([['m1', 1], ['m3', 3], ['m5', 5]]); // input untouched
  });

  it('a no-op insert (locked track) leaves markers alone', () => {
    const tl = edited();
    tl.track_state.video_main.locked = true;
    expect(insertClips(tl, copyClips(tl, ['v1']), 3).timeline).toBe(tl);
  });

  it('ripple delete closes the gap for later markers and pulls in ones inside the cut', () => {
    const tl = edited();
    const out = rippleDelete(tl, ['v2']); // removes 2-4 s
    expect(times(out)).toEqual([['m1', 1], ['m3', 2], ['m5', 3]]);
  });

  it('ripple delete counts overlapping cuts on different tracks once and ignores locked tracks', () => {
    const tl = edited();
    tl.tracks.b_roll = [makeClip({ id: 'b', type: 'media_video', start_sec: 2, duration_sec: 2 })];
    expect(times(rippleDelete(tl, ['v2', 'b']))).toEqual([['m1', 1], ['m3', 2], ['m5', 3]]);
    tl.track_state.video_main.locked = true;
    expect(rippleDelete(tl, ['v2'])).toBe(tl);
  });

  it('plain delete and markerless timelines are untouched', () => {
    const tl = edited();
    expect(times(deleteClip(tl, 'v2'))).toEqual(times(tl));
    const bare = createEmptyTimeline();
    bare.tracks.video_main = [makeClip({ id: 'a', type: 'media_video', start_sec: 0, duration_sec: 2 })];
    expect(rippleDelete(bare, ['a']).markers).toEqual([]);
  });

  it('helpers return the same array when nothing moves', () => {
    const tl = edited();
    expect(shiftMarkersRight(tl.markers, 9, 2)).toBe(tl.markers);
    expect(closeMarkerGaps(tl.markers, [[8, 9]])).toBe(tl.markers);
    expect(closeMarkerGaps(tl.markers, [[0, 2], [1, 3]]).map((m) => m.time_sec)).toEqual([0, 0, 2]);
  });
});

describe('view helpers', () => {
  it('fits the content into the viewport, clamped to the zoom range', () => {
    expect(fitZoom(10, 1050, 10, 400)).toBeCloseTo(100);
    expect(fitZoom(1000, 500, 10, 400)).toBe(10);
    expect(fitZoom(0.1, 500, 10, 400)).toBe(400);
    expect(fitZoom(0, 600, 10, 400)).toBe(20);
  });

  it('pages the view to follow the playhead only when it leaves the window', () => {
    expect(followScroll(0, 800, 300)).toBe(0);
    expect(followScroll(0, 800, 790, 40)).toBe(750);
    expect(followScroll(1000, 800, 200, 40)).toBe(160);
    expect(followScroll(1000, 800, 20, 40)).toBe(0);
  });
});
