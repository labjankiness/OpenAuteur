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
