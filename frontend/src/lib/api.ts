import type {
  FfmpegStatus,
  OllamaStatus,
  UpdateDownloadState,
  AiProvidersResponse,
  AiTestResult,
  AppSettings,
  ApproveResponse,
  ChatModelsResponse,
  GgufFiles,
  GgufStartResult,
  GgufStatus,
  CustomModel,
  EngineStatus,
  GeneratePlanRequest,
  GeneratePlanResponse,
  HardwareInfo,
  JobStarted,
  JobSummary,
  LicenceCheck,
  McpConfig,
  McpTestResult,
  MediaItem,
  ModelDownload,
  ModelsResponse,
  PackageInstallJob,
  PackagesStatus,
  OllamaModelsResponse,
  ProjectSummary,
  ProgressEvent,
  PullProgress,
  AudioModelsState,
  ComfyUiStatus,
  UpdateInfo,
  StarterDownloadResult,
  StarterPack,
} from '../types/api';
import { splitNdjson } from './chatModels';
import type { ProductionPlan } from '../types/plan';
import type { CaptionStyle, ExportSettings, Timeline } from '../types/timeline';

/** Same-origin by default (Vite proxies /api, /ws and /media to :8000). */
const API_BASE: string = (import.meta.env.VITE_API_BASE as string | undefined) ?? '';

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: init?.body instanceof FormData ? init.headers : { 'Content-Type': 'application/json', ...init?.headers },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = (await res.json()) as { detail?: unknown };
      detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail ?? body);
    } catch {
      /* non-JSON error */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

const post = <T>(path: string, body: unknown) => request<T>(path, { method: 'POST', body: JSON.stringify(body) });

/** POST a body and read an NDJSON progress stream; returns the last line. */
async function streamProgress(
  path: string,
  body: unknown,
  onProgress: (p: PullProgress) => void,
  signal?: AbortSignal,
): Promise<PullProgress> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  });
  if (!res.ok || !res.body) {
    let detail = res.statusText;
    try {
      detail = ((await res.json()) as { detail?: string }).detail ?? detail;
    } catch {
      /* non-JSON */
    }
    throw new ApiError(res.status, detail);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let last: PullProgress = { done: false, error: 'The download stopped without finishing.' };
  for (;;) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value, { stream: !done });
    const parsed = splitNdjson(done ? `${buffer}
` : buffer);
    buffer = parsed.rest;
    for (const line of parsed.lines) {
      last = line;
      onProgress(line);
    }
    if (done) break;
  }
  return last;
}

export const api = {
  status: (projectId?: string, setup = false) => {
    const q = new URLSearchParams();
    if (projectId) q.set('project_id', projectId);
    if (setup) q.set('setup', 'true');
    const qs = q.toString();
    return request<EngineStatus>(`/api/status${qs ? `?${qs}` : ''}`);
  },
  hardware: (refresh = false) => request<HardwareInfo>(`/api/hardware${refresh ? '?refresh=true' : ''}`),
  models: () => request<ModelsResponse>('/api/models'),
  modelDownloads: () => request<ModelDownload[]>('/api/models/downloads'),
  downloadModel: (modelId: string) => post<ModelDownload>('/api/models/download', { model_id: modelId }),
  addCustomModel: (body: { task: string; base: string; repo: string; file: string; name?: string }) =>
    post<{ model: CustomModel; custom_models: CustomModel[] }>('/api/models/custom', body),
  removeCustomModel: (id: string) =>
    request<{ custom_models: CustomModel[]; model_choices: Record<string, string> }>(`/api/models/custom/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    }),
  cancelModelDownload: (id: string) => post<ModelDownload>(`/api/models/downloads/${encodeURIComponent(id)}/cancel`, {}),
  /** B13: the click-only starter pack for this GPU; nothing downloads until `downloadStarterPack`. */
  starterPack: () => request<StarterPack>('/api/setup/starter-pack'),
  downloadStarterPack: (body: { include_causvid: boolean; set_quality_preset: boolean }) =>
    post<StarterDownloadResult>('/api/setup/starter-pack/download', { confirm: true, ...body }),
  /** B13: voice/AI audio packages installed into the backend's own Python. */
  packagesStatus: () => request<PackagesStatus>('/api/setup/packages'),
  installPackages: (torchIndex?: string) =>
    post<PackageInstallJob>('/api/setup/packages/install', { confirm: true, torch_index: torchIndex ?? null }),
  packagesInstallProgress: (after = 0) => request<PackageInstallJob>(`/api/setup/packages/install?after=${after}`),
  cancelPackagesInstall: () => post<PackageInstallJob>('/api/setup/packages/install/cancel', {}),
  /** FFmpeg that can export with captions, installed after one confirm (macOS / Windows). */
  ollamaStatus: () => request<OllamaStatus>('/api/setup/ollama'),
  installOllama: () => post<PackageInstallJob>('/api/setup/ollama/install', { confirm: true }),
  ollamaInstallProgress: (after = 0) => request<PackageInstallJob>(`/api/setup/ollama/install?after=${after}`),
  ffmpegStatus: () => request<FfmpegStatus>('/api/setup/ffmpeg'),
  installFfmpeg: () => post<PackageInstallJob>('/api/setup/ffmpeg/install', { confirm: true }),
  ffmpegInstallProgress: (after = 0) => request<PackageInstallJob>(`/api/setup/ffmpeg/install?after=${after}`),
  /** B13: find, install (click-only) and start ComfyUI. */
  comfyuiStatus: () => request<ComfyUiStatus>('/api/setup/comfyui'),
  installComfyui: (body: { folder?: string; torch_index?: string }) =>
    post<PackageInstallJob>('/api/setup/comfyui/install', { confirm: true, start_after: true, ...body }),
  comfyuiInstallProgress: (after = 0) => request<PackageInstallJob>(`/api/setup/comfyui/install?after=${after}`),
  cancelComfyuiInstall: () => post<PackageInstallJob>('/api/setup/comfyui/install/cancel', {}),
  /** Managed ComfyUI: click-only update to the pinned release / repair; progress via comfyuiInstallProgress. */
  updateComfyui: () => post<PackageInstallJob>('/api/setup/comfyui/update', { confirm: true, start_after: true }),
  repairComfyui: () => post<PackageInstallJob>('/api/setup/comfyui/repair', { confirm: true, start_after: true }),
  startComfyui: () => post<{ message: string; folder: string }>('/api/setup/comfyui/start', {}),
  /** B13: Kokoro / Whisper weights downloaded now instead of at the first render. */
  audioModelsStatus: () => request<AudioModelsState>('/api/setup/audio-models'),
  prefetchAudioModels: () => post<AudioModelsState>('/api/setup/audio-models', { confirm: true }),
  getSettings: () => request<AppSettings>('/api/settings'),
  saveSettings: (s: AppSettings) => request<AppSettings>('/api/settings', { method: 'PUT', body: JSON.stringify(s) }),
  aiProviders: () => request<AiProvidersResponse>('/api/ai/providers'),
  /** Sends the key once; the backend stores it in the OS keychain and returns only set/last4. */
  saveAiKey: (id: string, key: string) =>
    request<{ set: boolean; last4: string | null }>(`/api/ai/providers/${encodeURIComponent(id)}/key`, {
      method: 'PUT',
      body: JSON.stringify({ key }),
    }),
  deleteAiKey: (id: string) =>
    request<{ set: boolean; last4: string | null }>(`/api/ai/providers/${encodeURIComponent(id)}/key`, { method: 'DELETE' }),
  testAiProvider: (id: string, settings?: AppSettings) =>
    post<AiTestResult>(`/api/ai/providers/${encodeURIComponent(id)}/test`, { settings: settings ?? null }),
  ollamaModels: (url?: string) =>
    request<OllamaModelsResponse>(`/api/ai/ollama/models${url ? `?url=${encodeURIComponent(url)}` : ''}`),
  /** A11: chat models grouped by VRAM need, the GPU tier's recommendation, Ollama + LM Studio lists. */
  chatModels: () => request<ChatModelsResponse>('/api/ai/chat-models'),
  /** A11: pull an Ollama model (only after the user clicked Pull); calls onProgress per NDJSON line. */
  pullOllamaModel: (model: string, onProgress: (p: PullProgress) => void, signal?: AbortSignal) =>
    streamProgress('/api/ai/ollama/pull', { model }, onProgress, signal),
  ggufStatus: () => request<GgufStatus>('/api/ai/gguf'),
  ggufFiles: (repo: string) => request<GgufFiles>(`/api/ai/gguf/files?repo=${encodeURIComponent(repo)}`),
  /** A11: download a .gguf from Hugging Face (only after the user clicked Download). */
  downloadGguf: (repo: string, file: string, onProgress: (p: PullProgress) => void, signal?: AbortSignal) =>
    streamProgress('/api/ai/gguf/download', { repo, file }, onProgress, signal),
  startGguf: (repo: string, file: string) => post<GgufStartResult>('/api/ai/gguf/start', { repo, file }),
  stopGguf: () => post<{ stopped: boolean; server: GgufStatus['server'] }>('/api/ai/gguf/stop', {}),
  updateDownloadStatus: () => request<UpdateDownloadState>('/api/updates/download'),
  startUpdateDownload: () =>
    request<UpdateDownloadState>('/api/updates/download', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ confirm: true }) }),
  updates: (force = false) => request<UpdateInfo>(`/api/updates${force ? '?force=true' : ''}`),
  mcpConfig: () => request<McpConfig>('/api/mcp/config'),
  mcpTest: () => post<McpTestResult>('/api/mcp/test', {}),
  polishPrompt: (prompt: string, context?: string) =>
    post<{ prompt: string; source: string; model: string | null }>('/api/prompt/polish', { prompt, context }),
  generatePlan: (req: GeneratePlanRequest) => post<GeneratePlanResponse>('/api/plan/generate', req),
  /** Chat mode: text only, never drafts a plan or renders. */
  showrunnerChat: (req: { message: string; history: { role: 'user' | 'assistant'; content: string }[]; platform_preset: string }) =>
    post<{ reply: string; source: string; model: string | null }>('/api/showrunner/chat', req),
  /** Read-only: non-commercial models the plan would use on a monetised platform, with alternatives. */
  licenceCheck: (plan: ProductionPlan) => post<LicenceCheck>('/api/plan/licence-check', { plan }),
  approvePlan: (plan: ProductionPlan, opts?: { export_settings?: ExportSettings; caption_style?: CaptionStyle }) =>
    post<ApproveResponse>('/api/plan/approve', { plan, ...opts }),
  regenerateClip: (timeline: Timeline, clipId: string, prompt?: string) =>
    post<JobStarted>(`/api/clips/${encodeURIComponent(clipId)}/regenerate`, { timeline, prompt }),
  exportTimeline: (timeline: Timeline, filename?: string) =>
    post<JobStarted & { compiler_available: boolean }>('/api/export', { timeline, filename }),
  getJob: (jobId: string) => request<JobSummary>(`/api/jobs/${encodeURIComponent(jobId)}`),
  listProjects: () => request<ProjectSummary[]>('/api/projects'),
  loadProject: (projectId: string) => request<Timeline>(`/api/projects/${encodeURIComponent(projectId)}`),
  saveProject: (timeline: Timeline) =>
    request<{ project_id: string; saved: boolean }>(`/api/projects/${encodeURIComponent(timeline.project_id)}`, {
      method: 'PUT',
      body: JSON.stringify(timeline),
    }),
  cancelJob: (jobId: string) => post<{ cancelled: boolean }>(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {}),
  listMedia: (projectId: string) => request<MediaItem[]>(`/api/media?project_id=${encodeURIComponent(projectId)}`),
  uploadMedia: (projectId: string, file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<MediaItem>(`/api/media/upload?project_id=${encodeURIComponent(projectId)}`, {
      method: 'POST',
      body: form,
    });
  },
  /** Speech → text with the local Whisper (Showrunner voice input). */
  transcribeVoice: (audio: Blob) => {
    const form = new FormData();
    const ext = audio.type.includes('mp4') ? 'm4a' : audio.type.includes('ogg') ? 'ogg' : 'webm';
    form.append('file', audio, `speech.${ext}`);
    return request<{ text: string; device: string }>('/api/voice/transcribe', { method: 'POST', body: form });
  },
};

/** Forward-slash relative `source_path` → browser URL. */
export function mediaUrl(sourcePath: string | null | undefined): string | null {
  if (!sourcePath) return null;
  if (/^(https?:|blob:|data:)/.test(sourcePath)) return sourcePath;
  const clean = sourcePath.replace(/\\/g, '/').replace(/^\/?media\//, '').replace(/^\//, '');
  return `${API_BASE}/media/${clean.split('/').map(encodeURIComponent).join('/')}`;
}

export interface ProgressSubscription {
  /** Stop listening and stop reconnecting. */
  close: () => void;
}

const RECONNECT_BASE_MS = 500;
const RECONNECT_MAX_MS = 10_000;
const RECONNECT_MAX_ATTEMPTS = 12;

/**
 * Subscribe to `/ws/progress?job_id=…`, reconnecting with exponential backoff until the
 * caller closes it. The server replays a job's history on (re)connect, so callers must
 * de-duplicate events.
 */
export function subscribeProgress(
  wsPath: string,
  onEvent: (e: ProgressEvent) => void,
  onGiveUp?: () => void,
): ProgressSubscription {
  const base = API_BASE
    ? API_BASE.replace(/^http/, 'ws')
    : `${window.location.protocol === 'https:' ? 'wss' : 'ws'}://${window.location.host}`;
  let socket: WebSocket | null = null;
  let closed = false;
  let attempts = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const connect = () => {
    if (closed) return;
    socket = new WebSocket(`${base}${wsPath}`);
    socket.onopen = () => {
      attempts = 0;
    };
    socket.onmessage = (msg) => {
      try {
        onEvent(JSON.parse(String(msg.data)) as ProgressEvent);
      } catch {
        /* ignore malformed frames */
      }
    };
    socket.onclose = () => {
      socket = null;
      if (closed) return;
      if (attempts >= RECONNECT_MAX_ATTEMPTS) {
        onGiveUp?.();
        return;
      }
      const delay = Math.min(RECONNECT_MAX_MS, RECONNECT_BASE_MS * 2 ** attempts);
      attempts += 1;
      timer = setTimeout(connect, delay);
    };
  };
  connect();

  return {
    close: () => {
      closed = true;
      clearTimeout(timer);
      socket?.close();
    },
  };
}
