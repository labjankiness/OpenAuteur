import { describe, expect, it, vi } from 'vitest';
import { makeClip } from '../lib/timelineOps';

vi.stubGlobal('localStorage', { getItem: () => null, setItem: () => undefined, removeItem: () => undefined });
const { useTimelineStore } = await import('./timelineStore');

function setup() {
  const s = useTimelineStore.getState();
  s.newProject();
  s.setTimeline(
    {
      ...useTimelineStore.getState().timeline,
      tracks: {
        ...useTimelineStore.getState().timeline.tracks,
        video_main: [
          makeClip({ id: 'v1', type: 'media_video', start_sec: 0, duration_sec: 2 }),
          makeClip({ id: 'v2', type: 'media_video', start_sec: 2, duration_sec: 2 }),
          makeClip({ id: 'v3', type: 'media_video', start_sec: 4, duration_sec: 2 }),
        ],
      },
    },
    false,
  );
  for (const t of [1, 3, 5]) {
    useTimelineStore.setState({ playhead: t });
    useTimelineStore.getState().addMarkerAtPlayhead();
  }
}
const times = () => useTimelineStore.getState().timeline.markers.map((m) => m.time_sec);

describe('markers follow edits in the store', () => {
  it('ripple delete moves markers and undo / redo restore them', () => {
    setup();
    expect(times()).toEqual([1, 3, 5]);
    const s = useTimelineStore.getState();
    s.selectClips(['v2']);
    s.deleteSelected(true);
    expect(times()).toEqual([1, 2, 3]);
    useTimelineStore.getState().undo();
    expect(times()).toEqual([1, 3, 5]);
    useTimelineStore.getState().redo();
    expect(times()).toEqual([1, 2, 3]);
  });

  it('insert paste moves markers and undo restores them', () => {
    setup();
    const s = useTimelineStore.getState();
    s.selectClips(['v1']);
    s.copySelected();
    useTimelineStore.setState({ playhead: 3 });
    useTimelineStore.getState().insertPasteAtPlayhead();
    expect(times()).toEqual([1, 5, 7]);
    useTimelineStore.getState().undo();
    expect(times()).toEqual([1, 3, 5]);
  });
});

describe('marker selection', () => {
  it('selecting a marker clears the clip selection and vice versa; delete clears it; undo prunes it', () => {
    setup();
    const [m1, m2] = useTimelineStore.getState().timeline.markers;
    useTimelineStore.getState().selectClips(['v1']);
    useTimelineStore.getState().selectMarker(m1.id);
    expect(useTimelineStore.getState().selectedClipIds).toEqual([]);
    useTimelineStore.getState().selectClip('v1');
    expect(useTimelineStore.getState().selectedMarkerId).toBeNull();
    useTimelineStore.getState().selectMarker(m2.id);
    useTimelineStore.getState().deleteMarker(m2.id);
    expect(useTimelineStore.getState().selectedMarkerId).toBeNull();
    expect(times()).toEqual([1, 5]);
    useTimelineStore.getState().undo();
    expect(times()).toEqual([1, 3, 5]);
    // undoing the creation of a selected marker drops the stale selection
    useTimelineStore.getState().selectMarker(useTimelineStore.getState().timeline.markers[2].id);
    useTimelineStore.getState().undo();
    expect(useTimelineStore.getState().selectedMarkerId).toBeNull();
  });

  it('goToMarker moves the playhead, selects it and requests a scroll', () => {
    setup();
    const target = useTimelineStore.getState().timeline.markers[2];
    useTimelineStore.getState().goToMarker(target.id);
    const s = useTimelineStore.getState();
    expect(s.playhead).toBe(5);
    expect(s.selectedMarkerId).toBe(target.id);
    expect(s.scrollRequest).not.toBeNull();
  });
});
