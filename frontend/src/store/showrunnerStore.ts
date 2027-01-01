import { create } from 'zustand';
import { api, subscribeProgress } from '../lib/api';
import { timelineDuration } from '../lib/timelineOps';
import type { HardwareInfo, JobKind, ProgressEvent } from '../types/api';
import type { ProductionPlan, Scene } from '../types/plan';
import { AUTO_APPROVE_SECONDS, loadMode, saveMode, type ShowrunnerMode } from '../lib/showrunnerMode';
import { useTimelineStore } from './timelineStore';

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  /** A short side note shown under the message (e.g. "Template plan: Ollama timed out"). */
  note?: string;
}

export interface JobState {
  job_id: string;
  kind: JobKind;
  status: 'running' | 'completed' | 'failed';
  progress: number;
  lastMessage: string;
  /** Seconds left for the whole job (scheduler estimate), and whether it is only a default guess. */
  etaSec?: number | null;
  etaGuess?: boolean;
  /** Render: clips that failed so far (the bar never counts them), and why the render stopped early, if it did. */
  failedCount?: number;
  stoppedMessage?: string | null;
  notices?: string[];
  events: ProgressEvent[];
  outputUrl: string | null;
  /** Export: path relative to the media folder (for "Show in folder") and the full path on disk (to display). */
  outputPath?: string | null;
  savedTo?: string | null;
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
  /** How far a request goes before the user steps in (lib/showrunnerMode.ts). */
  mode: ShowrunnerMode;
  /** Auto mode: when the drafted plan starts by itself (ms timestamp), or null when no countdown runs. */
  autoApproveAt: number | null;
  isChatting: boolean;

  setMode: (mode: ShowrunnerMode) => void;
  cancelAutoApprove: () => void;
  /** Chat mode: one brainstorming turn with the plan LLM (never drafts or renders). */
  sendChat: (message: string) => Promise<void>;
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
const msg = (role: ChatMessage['role'], content: string, note?: string): ChatMessage => ({
  id: `m${++msgCounter}`,
  role,
  content,
  ...(note ? { note } : {}),
});
const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const MAX_EVENTS = 300;
const GREETING = 'Describe your video. I will draft a Production Plan you can edit before anything renders.';
const currentProject = () => useTimelineStore.getState().timeline.project_id;
let autoTimer: ReturnType<typeof setTimeout> | null = null;
const clearAutoTimer = () => {
  if (autoTimer) clearTimeout(autoTimer);
  autoTimer = null;
};

/** "ollama: Ollama: ReadTimeout: " -> "Ollama timed out": one short reason per provider, no exception names. */
export function friendlyReason(raw: string): string {
  const parts = raw.replace(/^No AI provider answered \(|\); using a template plan\.?$/g, '').split(/;\s*/);
  const nice = parts.map((part) => {
    const m = /^\s*([\w-]+)\s*:\s*(.*)$/.exec(part);
    const who = m ? m[1].charAt(0).toUpperCase() + m[1].slice(1) : '';
    const why = (m ? m[2] : part).toLowerCase();
    const what = /timeout|timed out/.test(why)
      ? 'timed out'
      : /connect|refused|unreachable|not running/.test(why)
        ? 'is not running'
        : /key/.test(why)
          ? 'needs its API key'
          : /not found|pull/.test(why)
            ? 'is missing the model'
            : 'did not answer';
    return who ? `${who} ${what}` : what;
  });
  return [...new Set(nice)].join(', ');
}

/** "Plan ready · 8 scenes · 30 s" */
export function planReadyText(plan: ProductionPlan): string {
  const n = plan.scenes.length;
  const secs = Math.round(plan.scenes.reduce((t, sc) => t + sc.duration_sec, 0));
  return `Plan ready · ${n} ${n === 1 ? 'scene' : 'scenes'} · ${secs} s`;
}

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

/** A worker error in a few plain words: "WorkerUnavailable: Music/SFX generation needs AudioCraft: `pip ...`" -> "AudioCraft not set up". */
export function friendlyClipReason(reason: string): string {
  const r = reason.toLowerCase();
  if (r.includes('audiocraft')) return 'AudioCraft not set up';
  if (r.includes('out of memory') || r.includes('oom')) return 'ran out of GPU memory';
  if (r.includes('comfyui') && /connect|refused|unreachable|not running/.test(r)) return 'ComfyUI not running';
  if (r.includes('kokoro')) return 'Kokoro (voice) not installed';
  if (r.includes('whisper') || r.includes('cublas')) return 'Whisper (captions) not working';
  if (/timeout|timed out/.test(r)) return 'timed out';
  if (r.includes('ffmpeg')) return 'FFmpeg problem';
  const plain = reason.replace(/^[\w.]*(Error|Exception|Unavailable)\s*:\s*/, '').split(/[.\n`]/)[0].trim();
  return plain.length > 60 ? `${plain.slice(0, 57)}…` : plain || 'unknown error';
}

/** "Rendered · 1 clip failed" with a short note per clip (the full reason stays in the clip's Inspector). */
const SKIPPED_NOTE = (n: number) =>
  `${n} music/sound-effect clip${n === 1 ? ' was' : 's were'} skipped: no sound model is installed. Add one in Settings → Models, then regenerate them.`;

export function renderSummary(failures: { clipId: string; reason: string }[], skipped = 0): { content: string; note?: string } {
  if (failures.length === 0)
    return skipped ? { content: 'Rendered · clips are on the timeline', note: SKIPPED_NOTE(skipped) } : { content: 'Rendered · clips are on the timeline' };
  const n = failures.length;
  const why = failures.map((f) => `${f.clipId}: ${friendlyClipReason(f.reason)}`).join(' · ');
  const skippedNote = skipped ? ` ${SKIPPED_NOTE(skipped)}` : '';
  return { content: `Rendered · ${n} clip${n === 1 ? '' : 's'} failed`, note: `${why}. Select the red clip and click ↻ Regenerate.${skippedNote}` };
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
        const failedCount = kind === 'render' ? failedClips([...prev.events, event]).length : 0;
        // With failures the bar stays where the work stopped instead of jumping to 100 % on "done".
        const progress = done && failedCount > 0 ? prev.progress : event.progress;
        return {
          jobs: {
            ...s.jobs,
            [job_id]: {
              ...prev,
              progress,
              failedCount,
              stoppedMessage: event.stopped ? event.message : prev.stoppedMessage,
              notices: event.notice && !(prev.notices ?? []).includes(event.notice) ? [...(prev.notices ?? []), event.notice] : prev.notices,
              lastMessage: event.message || prev.lastMessage,
              etaSec: event.eta_sec !== undefined ? event.eta_sec : prev.etaSec,
              etaGuess: event.eta_source ? event.eta_source === 'default' : prev.etaGuess,
              events: [...prev.events, event].slice(-MAX_EVENTS),
              status: done ? (event.status === 'completed' ? 'completed' : 'failed') : 'running',
              outputUrl: event.result?.output_url ?? prev.outputUrl,
              outputPath: event.result?.output_path ?? prev.outputPath,
              savedTo: event.result?.saved_to ?? prev.savedTo,
            },
          },
        };
      });
      if (done) {
        sub.close();
        forgetJob(job_id);
        if (kind === 'export' && event.status === 'completed' && event.result?.saved_to) {
          pushMessage(msg('assistant', 'Your video is exported.', `Saved to: ${event.result.saved_to}`));
        }
        if (kind === 'render' && !elsewhere) {
          const all = [...(get().jobs[job_id]?.events ?? []), event];
          const failures = failedClips(all);
          if (event.status === 'completed') {
            const skipped = new Set(all.filter((e) => e.skipped && e.clip_id).map((e) => e.clip_id)).size;
            const summary = renderSummary(failures, skipped);
            const { content } = summary;
            const notices = get().jobs[job_id]?.notices ?? [];
            const note = [summary.note, ...notices].filter(Boolean).join(' ') || undefined;
            const stopped = get().jobs[job_id]?.stoppedMessage;
            if (stopped) pushMessage(msg('system', 'Render stopped early', stopped));
            else pushMessage(msg('assistant', content, note)); // partial failures: amber note, not a red alarm
          } else {
            pushMessage(msg('system', 'Render failed', friendlyClipReason(event.message)));
          }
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
    mode: loadMode(),
    autoApproveAt: null,
    isChatting: false,

    setMode: (mode) => {
      saveMode(mode);
      if (mode !== 'auto') get().cancelAutoApprove();
      set({ mode });
    },

    cancelAutoApprove: () => {
      clearAutoTimer();
      set({ autoApproveAt: null });
    },

    sendChat: async (message) => {
      const text = message.trim();
      if (!text || get().isChatting || get().isGenerating) return;
      const history = get()
        .messages.filter((m) => m.role !== 'system')
        .slice(-12)
        .map((m) => ({ role: m.role as 'user' | 'assistant', content: m.content }));
      pushMessage(msg('user', text));
      set({ isChatting: true });
      try {
        const res = await api.showrunnerChat({ message: text, history, platform_preset: useTimelineStore.getState().timeline.platform_preset });
        pushMessage(msg('assistant', res.reply));
      } catch (e) {
        pushMessage(msg('system', `No AI provider answered: ${friendlyReason(errorText(e))}`));
      } finally {
        set({ isChatting: false });
      }
    },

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
        const note =
          res.source === 'mock'
            ? `Template plan: ${res.warning ? friendlyReason(res.warning) : 'no AI provider answered'}`
            : res.warning
              ? `Fallback: ${friendlyReason(res.warning.replace(/^Used .*? because /, ''))}`
              : undefined;
        const notes = [note, res.sound_note ? `${res.sound_note} Add a sound model later in Settings → Models.` : undefined]
          .filter((n): n is string => !!n)
          .map((n) => (/[.!?]$/.test(n.trim()) ? n.trim() : `${n.trim()}.`));
        pushMessage(msg('assistant', planReadyText(res.plan), notes.length ? notes.join(' ') : undefined));
        const { mode } = get();
        if (mode === 'bypass') {
          void get().approvePlan();
        } else if (mode === 'auto') {
          const planId = res.plan.plan_id;
          clearAutoTimer();
          set({ autoApproveAt: Date.now() + AUTO_APPROVE_SECONDS * 1000 });
          autoTimer = setTimeout(() => {
            autoTimer = null;
            const s = get();
            if (s.autoApproveAt !== null && s.draftPlan?.plan_id === planId) void s.approvePlan();
            set({ autoApproveAt: null });
          }, AUTO_APPROVE_SECONDS * 1000);
        }
      } catch (e) {
        pushMessage(msg('system', `Plan generation failed: ${errorText(e)}`));
      } finally {
        set({ isGenerating: false });
      }
    },

    updatePlan: (patch) => {
      get().cancelAutoApprove(); // editing means reviewing: the user approves this plan themselves
      set((s) => (s.draftPlan ? { draftPlan: { ...s.draftPlan, ...patch } } : s));
    },
    updateScene: (sceneId, patch) => {
      get().cancelAutoApprove();
      set((s) =>
        s.draftPlan
          ? { draftPlan: { ...s.draftPlan, scenes: s.draftPlan.scenes.map((sc) => (sc.id === sceneId ? { ...sc, ...patch } : sc)) } }
          : s,
      );
    },
    removeScene: (sceneId) => {
      get().cancelAutoApprove();
      set((s) => {
        if (!s.draftPlan || s.draftPlan.scenes.length <= 1) return s;
        const scenes = s.draftPlan.scenes.filter((sc) => sc.id !== sceneId).map((sc, i) => ({ ...sc, order: i + 1 }));
        return { draftPlan: { ...s.draftPlan, scenes } };
      });
    },
    discardPlan: () => {
      get().cancelAutoApprove();
      set({ draftPlan: null });
    },

    approvePlan: async () => {
      const plan = get().draftPlan;
      if (!plan || get().isApproving) return;
      get().cancelAutoApprove();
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
        pushMessage(msg('assistant', 'Rendering started'));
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
        pushMessage(msg('system', 'Regenerate failed', friendlyClipReason(errorText(e))));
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
        pushMessage(msg('system', 'Export failed', friendlyClipReason(errorText(e))));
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
    autoApproveAt: s.draftPlan?.project_id === projectId ? s.autoApproveAt : null,
    activeRenderJobId: latestJob(s.jobs, 'render', projectId),
    activeExportJobId: latestJob(s.jobs, 'export', projectId),
  }));
});
