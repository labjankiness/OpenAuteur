import { describe, expect, it, vi } from 'vitest';

vi.stubGlobal('localStorage', { getItem: () => null, setItem: () => undefined, removeItem: () => undefined });
const { useShowrunnerStore } = await import('./showrunnerStore');
const { useTimelineStore } = await import('./timelineStore');

describe('switching projects', () => {
  it('clears the chat and hides the other project’s export link, and brings it back', () => {
    const first = useTimelineStore.getState().timeline;
    useShowrunnerStore.setState({
      messages: [{ id: 'x', role: 'user', content: 'old concept' }],
      jobs: {
        e1: { job_id: 'e1', kind: 'export', status: 'completed', progress: 1, lastMessage: '', events: [], outputUrl: 'a.mp4', projectId: first.project_id },
      },
      activeExportJobId: 'e1',
    });
    useTimelineStore.getState().newProject();
    expect(useShowrunnerStore.getState().activeExportJobId).toBeNull();
    expect(useShowrunnerStore.getState().messages.map((m) => m.role)).toEqual(['assistant']);
    useTimelineStore.getState().setTimeline(first, false);
    expect(useShowrunnerStore.getState().activeExportJobId).toBe('e1');
  });
});

describe('render summary', () => {
  it('names clips that failed and stayed failed', async () => {
    const { failedClips, renderSummary } = await import('./showrunnerStore');
    const ev = (clip_id: string, status: string, message = '') => ({ clip_id, status, message }) as never;
    const failures = failedClips([ev('vo1', 'failed', 'AssertionError: n'), ev('sfx1', 'failed'), ev('sfx1', 'completed')]);
    expect(failures).toEqual([{ clipId: 'vo1', reason: 'AssertionError: n' }]);
    expect(renderSummary(failures)).toContain('1 clip failed');
    expect(renderSummary([])).toBe('Render finished — clips are on the timeline.');
  });

  it('reports failed caption tasks, which carry no clip id', async () => {
    const { failedClips } = await import('./showrunnerStore');
    const failures = failedClips([
      { clip_id: null, stage: 'captions', task_id: 'captions_vo1', status: 'failed', message: 'cublas missing' } as never,
    ]);
    expect(failures).toEqual([{ clipId: 'captions (captions_vo1)', reason: 'cublas missing' }]);
  });
});
