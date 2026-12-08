import { create } from 'zustand';
import { api, subscribeProgress } from '../lib/api';
import { timelineDuration } from '../lib/timelineOps';
import type { HardwareInfo, JobKind, ProgressEvent } from '../types/api';
import type { ProductionPlan, Scene } from '../types/plan';
import { useTimelineStore } from './timelineStore';

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
}

export interface JobState {
  job_id: string;
  kind: JobKind;
  status: 'running' | 'completed' | 'failed';
  progress: number;
  lastMessage: string;
  events: ProgressEvent[];
  outputUrl: string | null;
  /** Project the job was started from (undefined for jobs stored by an older version). */
  projectId?: string;
}

interface ShowrunnerStore {
  messages: ChatMessage[];
  draftPlan: ProductionPlan | null;
  isGenerating: boolean;
  isApproving: boolean;
  jobs: Record<string, JobState>;
  activeRenderJobId: string | null;
  activeExportJobId: string | null;
  hardware: HardwareInfo | null;
  hardwareError: string | null;

  loadHardware: (refresh?: boolean) => Promise<void>;
  sendConcept: (concept: string, opts: { targetDuration: number; sceneCount: number | null }) => Promise<void>;
  updatePlan: (patch: Partial<ProductionPlan>) => void;
  updateScene: (sceneId: string, patch: Partial<Scene>) => void;
  removeScene: (sceneId: string) => void;
  discardPlan: () => void;
  approvePlan: () => Promise<void>;
  regenerateClip: (clipId: string) => Promise<void>;
  exportTimeline: () => Promise<void>;
  /** Re-attach to jobs that were running before a page reload. */
  resumeJobs: () => Promise<void>;
}

const ACTIVE_JOBS_KEY = 'openauteur.activeJobs';
type StoredJob = { job_id: string; kind: JobKind; projectId?: string };

function readStoredJobs(): StoredJob[] {
  try {
    const raw = JSON.parse(localStorage.getItem(ACTIVE_JOBS_KEY) ?? '[]') as unknown;
    return Array.isArray(raw) ? (raw as StoredJob[]).filter((j) => typeof j?.job_id === 'string') : [];
  } catch {
    return [];
  }
}
function rememberJob(job: StoredJob) {
  const jobs = readStoredJobs().filter((j) => j.job_id !== job.job_id);
  localStorage.setItem(ACTIVE_JOBS_KEY, JSON.stringify([...jobs, job].slice(-10)));
}
function forgetJob(jobId: string) {
  localStorage.setItem(ACTIVE_JOBS_KEY, JSON.stringify(readStoredJobs().filter((j) => j.job_id !== jobId)));
}

let msgCounter = 0;
const msg = (role: ChatMessage['role'], content: string): ChatMessage => ({ id: `m${++msgCounter}`, role, content });
const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const MAX_EVENTS = 300;
const GREETING = 'Describe your video. I will draft a Production Plan you can edit before anything renders.';
const currentProject = () => useTimelineStore.getState().timeline.project_id;

/** Clips whose task failed in this job (last failure per clip), with the worker's reason. */
export function failedClips(events: ProgressEvent[]): { clipId: string; reason: string }[] {
  const byClip = new Map<string, string>();
  for (const e of events) {
    // Caption tasks carry no clip_id (one task times several caption clips): report them by task.
    const id = e.clip_id ?? (e.stage === 'captions' ? `captions (${e.task_id})` : null);
    if (!id) continue;
    if (e.status === 'failed') byClip.set(id, e.message);
    else if (e.status === 'completed') byClip.delete(id);
  }
  return [...byClip].map(([clipId, reason]) => ({ clipId, reason }));
}

export function renderSummary(failures: { clipId: string; reason: string }[]): string {
  if (failures.length === 0) return 'Render finished — clips are on the timeline.';
  const list = failures.map((f) => `• ${f.clipId}: ${f.reason.slice(0, 140)}`).join('\n');
  const n = failures.length;
  return `Render finished, but ${n} clip${n === 1 ? '' : 's'} failed (red on the timeline):\n${list}\nSelect a red clip and click ↻ Regenerate Clip in the Inspector to retry it.`;
}

/** The newest job of `kind` started from `projectId`, so its progress and download link follow the project. */
function latestJob(jobs: Record<string, JobState>, kind: JobKind, projectId: string): string | null {
  const mine = Object.values(jobs).filter((j) => j.kind === kind && j.projectId === projectId);
  return mine.length ? mine[mine.length - 1].job_id : null;
}

export const useShowrunnerStore = create<ShowrunnerStore>((set, get) => {
  const pushMessage = (m: ChatMessage) => set((s) => ({ messages: [...s.messages, m] }));

  /** Track a backend job over WebSocket and reflect clip statuses into the timeline store. */
  const trackJob = (job_id: string, kind: JobKind, wsUrl: string, projectId: string | undefined) => {
    rememberJob({ job_id, kind, projectId });
    set((s) => ({
      jobs: {
        ...s.jobs,
        [job_id]: { job_id, kind, status: 'running', progress: 0, lastMessage: 'Queued', events: [], outputUrl: null, projectId },
      },
    }));
    const seen = new Set<string>();
    const sub = subscribeProgress(
      wsUrl,
      (event) => {
      const key = `${event.timestamp}|${event.task_id}|${event.status}|${event.stage}`;
      if (seen.has(key)) return; // replay + live overlap
      seen.add(key);

      const tl = useTimelineStore.getState();
      // Clip ids repeat between projects, so a job only touches the project it was started from.
      const elsewhere = projectId !== undefined && tl.timeline.project_id !== projectId;
      if (event.clip_id && !elsewhere) {
        if (event.status === 'running') tl.setClipStatus(event.clip_id, 'generating');
        else if (event.status === 'completed') {
          const done = event.result?.clip;
          if (done) {
            // Play it now instead of after the whole job (which can wait on slow CPU audio).
            const { id, ...media } = done;
            tl.updateClip(id, { ...media, status: 'ready' }, false);
          } else tl.setClipStatus(event.clip_id, 'ready');
        }
        else if (event.status === 'failed') tl.setClipStatus(event.clip_id, 'failed');
      }
      const done = event.stage === 'done';
      const serverTimeline = done && event.status === 'completed' ? event.result?.timeline : undefined;
      if (serverTimeline && elsewhere) {
        void api.saveProject(serverTimeline).catch(() => undefined); // keep the result with its own project
      } else if (serverTimeline) {
        // After a reload the local timeline may be empty or another project: adopt the server's.
        if (tl.timeline.project_id !== serverTimeline.project_id || timelineDuration(tl.timeline) === 0) {
          tl.setTimeline(serverTimeline, false);
        } else {
          tl.mergeServerTimeline(serverTimeline);
        }
        // The backend already saved the result; save the merged view too so the project isn't left
        // "unsaved" (which made New/Open ask to discard changes after every render).
        void useTimelineStore.getState().saveProject();
      }
      set((s) => {
        const prev = s.jobs[job_id];
        if (!prev) return s;
        return {
          jobs: {
            ...s.jobs,
            [job_id]: {
              ...prev,
              progress: event.progress,
              lastMessage: event.message || prev.lastMessage,
              events: [...prev.events, event].slice(-MAX_EVENTS),
              status: done ? (event.status === 'completed' ? 'completed' : 'failed') : 'running',
              outputUrl: event.result?.output_url ?? prev.outputUrl,
            },
          },
        };
      });
      if (done) {
        sub.close();
        forgetJob(job_id);
        if (kind === 'render' && !elsewhere) {
          const failures = failedClips([...(get().jobs[job_id]?.events ?? []), event]);
          pushMessage(
            msg(
              event.status === 'completed' && failures.length === 0 ? 'assistant' : 'system',
              event.status === 'completed' ? renderSummary(failures) : `Render failed: ${event.message}`,
            ),
          );
        }
      }
      },
      () => {
        forgetJob(job_id);
        set((s) => {
          const prev = s.jobs[job_id];
          if (!prev || prev.status !== 'running') return s;
          return { jobs: { ...s.jobs, [job_id]: { ...prev, status: 'failed', lastMessage: 'Lost connection to backend' } } };
        });
      },
    );
  };

  return {
    messages: [msg('assistant', GREETING)],
    draftPlan: null,
    isGenerating: false,
    isApproving: false,
    jobs: {},
    activeRenderJobId: null,
    activeExportJobId: null,
    hardware: null,
    hardwareError: null,

    loadHardware: async (refresh = false) => {
      try {
        set({ hardware: await api.hardware(refresh), hardwareError: null });
      } catch (e) {
        set({ hardwareError: errorText(e) });
      }
    },

    sendConcept: async (concept, { targetDuration, sceneCount }) => {
      const text = concept.trim();
      if (!text || get().isGenerating) return;
      const history = get()
        .messages.filter((m) => m.role !== 'system')
        .slice(-8)
        .map((m) => ({ role: m.role as 'user' | 'assistant', content: m.content }));
      pushMessage(msg('user', text));
      set({ isGenerating: true });
      try {
        const { timeline } = useTimelineStore.getState();
        const res = await api.generatePlan({
          concept: text,
          project_id: timeline.project_id,
          aspect_ratio: timeline.aspect_ratio,
          target_duration_sec: targetDuration,
          scene_count: sceneCount,
          platform_preset: timeline.platform_preset,
          history,
        });
        if (currentProject() !== timeline.project_id) return; // switched projects while drafting
        set({ draftPlan: res.plan });
        const summary = `Drafted “${res.plan.title}” — ${res.plan.scenes.length} ${res.plan.scenes.length === 1 ? 'scene' : 'scenes'}. Review and edit the plan below, then approve to render.`;
        const note = res.source === 'mock' ? `Template plan: ${res.warning ?? 'no AI provider answered'}` : res.warning;
        pushMessage(msg('assistant', note ? `${summary}\n(${note})` : summary));
      } catch (e) {
        pushMessage(msg('system', `Plan generation failed: ${errorText(e)}`));
      } finally {
        set({ isGenerating: false });
      }
    },

    updatePlan: (patch) => set((s) => (s.draftPlan ? { draftPlan: { ...s.draftPlan, ...patch } } : s)),
    updateScene: (sceneId, patch) =>
      set((s) =>
        s.draftPlan
          ? { draftPlan: { ...s.draftPlan, scenes: s.draftPlan.scenes.map((sc) => (sc.id === sceneId ? { ...sc, ...patch } : sc)) } }
          : s,
      ),
    removeScene: (sceneId) =>
      set((s) => {
        if (!s.draftPlan || s.draftPlan.scenes.length <= 1) return s;
        const scenes = s.draftPlan.scenes.filter((sc) => sc.id !== sceneId).map((sc, i) => ({ ...sc, order: i + 1 }));
        return { draftPlan: { ...s.draftPlan, scenes } };
      }),
    discardPlan: () => set({ draftPlan: null }),

    approvePlan: async () => {
      const plan = get().draftPlan;
      if (!plan || get().isApproving) return;
      set({ isApproving: true });
      try {
        // The open project's export settings survive approval (the plan's preset fills them otherwise).
        const { timeline } = useTimelineStore.getState();
        const sameProject = timeline.project_id === plan.project_id;
        const res = await api.approvePlan(
          plan,
          sameProject ? { export_settings: timeline.export_settings, caption_style: timeline.caption_style } : undefined,
        );
        useTimelineStore.getState().setTimeline(res.timeline);
        useTimelineStore.getState().setPlayhead(0);
        void useTimelineStore.getState().saveProject(); // persist the approved timeline right away
        set({ draftPlan: null, activeRenderJobId: res.job_id });
        pushMessage(msg('assistant', `Plan approved. Rendering started (job ${res.job_id}).`));
        trackJob(res.job_id, 'render', res.ws_url, res.timeline.project_id);
      } catch (e) {
        pushMessage(msg('system', `Approval failed: ${errorText(e)}`));
      } finally {
        set({ isApproving: false });
      }
    },

    regenerateClip: async (clipId) => {
      const { timeline } = useTimelineStore.getState();
      try {
        useTimelineStore.getState().setClipStatus(clipId, 'queued');
        const res = await api.regenerateClip(timeline, clipId);
        trackJob(res.job_id, 'regenerate', res.ws_url, timeline.project_id);
      } catch (e) {
        useTimelineStore.getState().setClipStatus(clipId, 'failed');
        pushMessage(msg('system', `Regenerate failed: ${errorText(e)}`));
      }
    },

    resumeJobs: async () => {
      for (const stored of readStoredJobs()) {
        if (get().jobs[stored.job_id]) continue;
        try {
          const job = await api.getJob(stored.job_id);
          if (job.status !== 'running' && job.status !== 'pending') {
            forgetJob(stored.job_id);
            continue;
          }
          if (!stored.projectId || stored.projectId === currentProject()) {
            if (stored.kind === 'render') set({ activeRenderJobId: stored.job_id });
            if (stored.kind === 'export') set({ activeExportJobId: stored.job_id });
          }
          trackJob(stored.job_id, stored.kind, `/ws/progress?job_id=${encodeURIComponent(stored.job_id)}`, stored.projectId);
        } catch {
          forgetJob(stored.job_id); // backend restarted: the in-memory job is gone
        }
      }
    },

    exportTimeline: async () => {
      const { timeline } = useTimelineStore.getState();
      try {
        const res = await api.exportTimeline(timeline);
        set({ activeExportJobId: res.job_id });
        trackJob(res.job_id, 'export', res.ws_url, timeline.project_id);
      } catch (e) {
        pushMessage(msg('system', `Export failed: ${errorText(e)}`));
      }
    },
  };
});

// New / Open project: drop the previous project's chat, draft plan, progress card and download link.
useTimelineStore.subscribe((state, prev) => {
  const projectId = state.timeline.project_id;
  if (projectId === prev.timeline.project_id) return;
  useShowrunnerStore.setState((s) => ({
    messages: [msg('assistant', GREETING)],
    draftPlan: s.draftPlan?.project_id === projectId ? s.draftPlan : null,
    activeRenderJobId: latestJob(s.jobs, 'render', projectId),
    activeExportJobId: latestJob(s.jobs, 'export', projectId),
  }));
});
