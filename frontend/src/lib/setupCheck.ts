/** Turns `GET /api/status?setup=true` into the first-run guide's checklist: what is missing and how to fix it. */
import type { EngineStatus } from '../types/api';

export type CheckState = 'ok' | 'missing' | 'warn';

export interface SetupItem {
  id: string;
  label: string;
  state: CheckState;
  /** What was found, in plain words. */
  detail: string;
  /** Exact next step (a command or where to click), when something is missing. */
  fix?: string;
}

export function ffmpegInstallHint(system: string | undefined): string {
  if (system === 'Darwin') return 'brew install ffmpeg';
  if (system === 'Linux') return 'sudo apt install ffmpeg   (or your distro’s package manager)';
  return 'winget install Gyan.FFmpeg   (then restart OpenAuteur)';
}

export function setupItems(status: EngineStatus, system?: string): SetupItem[] {
  const items: SetupItem[] = [];
  const setup = status.setup;

  items.push(
    status.mock_mode
      ? {
          id: 'mock',
          label: 'Mock mode',
          state: 'warn',
          detail: 'ON — renders are placeholder colour bars and noise, not real video or voices.',
          fix: 'Turn mock mode off (button below, or Settings) once the checks below are green.',
        }
      : { id: 'mock', label: 'Mock mode', state: 'ok', detail: 'Off — renders use your real models.' },
  );

  if (setup) {
    const o = setup.ollama;
    items.push(
      !o.reachable
        ? {
            id: 'ollama',
            label: 'Ollama (writes the plan)',
            state: 'warn', // optional: plans fall back to a template
            detail: `Not running at ${o.url}. Without it plans come from a simple template.`,
            fix: 'Install it from https://ollama.com, start it, then run: ollama pull ' + o.model,
          }
        : !o.model_installed
          ? {
              id: 'ollama',
              label: 'Ollama (writes the plan)',
              state: 'warn',
              detail: `Running, but the model “${o.model}” is not downloaded${o.models.length ? ` (installed: ${o.models.join(', ')})` : ''}.`,
              fix: `ollama pull ${o.model}   (or pick an installed model in Settings)`,
            }
          : { id: 'ollama', label: 'Ollama (writes the plan)', state: 'ok', detail: `Running with ${o.model}.` },
    );
  }

  const c = status.comfyui;
  if (!c.reachable) {
    items.push({
      id: 'comfyui',
      label: 'ComfyUI (video and images)',
      state: 'missing',
      detail: `Not running at ${c.url}.`,
      fix: undefined, // the Setup card offers Install / Start ComfyUI buttons here (docs/COMFYUI.md has the manual steps)
    });
  } else {
    items.push({ id: 'comfyui', label: 'ComfyUI (video and images)', state: 'ok', detail: `Running${c.version ? ` (v${c.version})` : ''}.` });
    const models = setup?.comfyui_models;
    if (models && !models.checked) {
      items.push({
        id: 'models',
        label: 'Video / image models',
        state: 'warn',
        detail: `Could not list ComfyUI's models${models.error ? `: ${models.error}` : ''}.`,
      });
    } else if (models) {
      items.push(
        models.missing.length
          ? {
              id: 'models',
              label: 'Video / image models',
              state: 'missing',
              detail: `${models.missing.length} model file${models.missing.length === 1 ? ' is' : 's are'} missing from ComfyUI.`,
              fix: models.missing.map((m) => `ComfyUI/models/${m.folder}/${m.file}   (${m.workflow})`).join('\n'),
            }
          : { id: 'models', label: 'Video / image models', state: 'ok', detail: 'Every model the workflows load is installed.' },
      );
    }
  }

  if (setup) {
    items.push(
      setup.ffmpeg.found
        ? { id: 'ffmpeg', label: 'FFmpeg (export)', state: 'ok', detail: `Found at ${setup.ffmpeg.path}.` }
        : {
            id: 'ffmpeg',
            label: 'FFmpeg (export)',
            state: 'missing',
            detail: 'Not found, so videos cannot be exported.',
            fix: ffmpegInstallHint(system),
          },
    );
    const missing = Object.entries(setup.packages)
      .filter(([, ok]) => !ok)
      .map(([name]) => name);
    items.push(
      missing.length
        ? {
            id: 'audio',
            label: 'Voice and captions (Kokoro, Whisper)',
            state: 'missing',
            detail: `Python packages not installed: ${missing.join(', ')}.`,
            fix: setup.packages_install ?? 'pip install -r backend/requirements-ai.txt   (inside backend/.venv)',
          }
        : { id: 'audio', label: 'Voice and captions (Kokoro, Whisper)', state: 'ok', detail: 'Installed.' },
    );
  }

  if (!status.scheduler_available) {
    items.push({ id: 'scheduler', label: 'Render engine', state: 'warn', detail: 'Not installed: renders use the mock pipeline.' });
  }
  for (const [n, w] of status.warnings.entries()) items.push({ id: `warning_${n}`, label: 'Music / sound effects', state: 'warn', detail: w });
  return items;
}

/** True when everything a real render needs is in place (mock mode aside). */
export function readyForRealRenders(items: SetupItem[]): boolean {
  return items.every((i) => i.id === 'mock' || i.state !== 'missing');
}
