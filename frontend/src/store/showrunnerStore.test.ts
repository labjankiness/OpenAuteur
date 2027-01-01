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
    expect(renderSummary(failures).content).toBe('Rendered · 1 clip failed');
    expect(renderSummary([])).toEqual({ content: 'Rendered · clips are on the timeline' });
    expect(renderSummary([], 3).note).toMatch(/^3 music\/sound-effect clips were skipped: no sound model/);
  });

  it('reports failed caption tasks, which carry no clip id', async () => {
    const { failedClips } = await import('./showrunnerStore');
    const failures = failedClips([
      { clip_id: null, stage: 'captions', task_id: 'captions_vo1', status: 'failed', message: 'cublas missing' } as never,
    ]);
    expect(failures).toEqual([{ clipId: 'captions (captions_vo1)', reason: 'cublas missing' }]);
  });
});

describe('short chat messages', () => {
  it('turns provider errors into a few plain words', async () => {
    const { friendlyReason } = await import('./showrunnerStore');
    expect(friendlyReason('No AI provider answered (ollama: Ollama: ReadTimeout: ); using a template plan.')).toBe('Ollama timed out');
    expect(friendlyReason('ollama: ConnectError: refused; openai_compat: HTTP 401: Incorrect API key provided')).toBe(
      'Ollama is not running, Openai_compat needs its API key',
    );
  });

  it('summarises a drafted plan in one line', async () => {
    const { planReadyText } = await import('./showrunnerStore');
    const plan = { scenes: [{ duration_sec: 4 }, { duration_sec: 3.6 }] } as never;
    expect(planReadyText(plan)).toBe('Plan ready · 2 scenes · 8 s');
  });
});

describe('modes', () => {
  const plan = (id: string) =>
    ({ plan_id: id, project_id: useTimelineStore.getState().timeline.project_id, title: 't', scenes: [{ id: 's1', duration_sec: 4 }] }) as never;

  it('Auto approves after the countdown, and editing the plan stops it', async () => {
    vi.useFakeTimers();
    const { api } = await import('../lib/api');
    const generate = vi.spyOn(api, 'generatePlan').mockResolvedValue({ plan: plan('p1'), source: 'ollama', attempts: [] } as never);
    const store = useShowrunnerStore;
    const approvePlan = vi.fn(async () => undefined);
    store.setState({ mode: 'auto', approvePlan, draftPlan: null, isGenerating: false });
    await store.getState().sendConcept('x', { targetDuration: 8, sceneCount: null });
    expect(store.getState().autoApproveAt).not.toBeNull();
    vi.advanceTimersByTime(10_000);
    expect(approvePlan).toHaveBeenCalledTimes(1);

    approvePlan.mockClear();
    generate.mockResolvedValue({ plan: plan('p2'), source: 'ollama', attempts: [] } as never);
    await store.getState().sendConcept('y', { targetDuration: 8, sceneCount: null });
    store.getState().updatePlan({ title: 'edited' } as never);
    expect(store.getState().autoApproveAt).toBeNull();
    vi.advanceTimersByTime(20_000);
    expect(approvePlan).not.toHaveBeenCalled();
    vi.useRealTimers();
  });

  it('Bypass approves at once; Plan waits for the user', async () => {
    const { api } = await import('../lib/api');
    vi.spyOn(api, 'generatePlan').mockResolvedValue({ plan: plan('p3'), source: 'ollama', attempts: [] } as never);
    const approvePlan = vi.fn(async () => undefined);
    useShowrunnerStore.setState({ mode: 'bypass', approvePlan, isGenerating: false });
    await useShowrunnerStore.getState().sendConcept('x', { targetDuration: 8, sceneCount: null });
    expect(approvePlan).toHaveBeenCalledTimes(1);
    useShowrunnerStore.setState({ mode: 'plan', isGenerating: false });
    await useShowrunnerStore.getState().sendConcept('y', { targetDuration: 8, sceneCount: null });
    expect(approvePlan).toHaveBeenCalledTimes(1);
    expect(useShowrunnerStore.getState().autoApproveAt).toBeNull();
  });
});

describe('clip failure reasons', () => {
  it('says what went wrong in a few words', async () => {
    const { friendlyClipReason, renderSummary } = await import('./showrunnerStore');
    const music = "WorkerUnavailable: Music/SFX generation needs AudioCraft: `pip install audiocraft soundfile`.";
    expect(friendlyClipReason(music)).toBe('AudioCraft not set up');
    expect(friendlyClipReason('RuntimeError: CUDA out of memory. Tried to allocate 2 GiB')).toBe('ran out of GPU memory');
    expect(friendlyClipReason('ValueError: bad seed value for this node')).toBe('bad seed value for this node');
    expect(renderSummary([{ clipId: 'music_bed', reason: music }]).note).toBe(
      'music_bed: AudioCraft not set up. Select the red clip and click ↻ Regenerate.',
    );
  });
});
