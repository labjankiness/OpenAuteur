import { describe, expect, it } from 'vitest';
import sharedExample from '../../../shared/timeline_schema.json';
import type { Timeline } from '../types/timeline';
import {
  createEmptyTimeline,
  extendClip,
  findClip,
  isTrackActive,
  makeClip,
  mergeServerTimeline,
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
