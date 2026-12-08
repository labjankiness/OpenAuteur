import { useCallback, useEffect, useState } from 'react';
import { api } from '../lib/api';
import { fitWarning, pullLabel, sizeLabel } from '../lib/chatModels';
import type { AppSettings, ChatModelEntry, ChatModelsResponse, PullProgress } from '../types/api';
import { Button } from './ui';

type Props = {
  draft: AppSettings;
  set: (patch: Partial<AppSettings>) => void;
  /** Called after a pull finishes, so the Ollama model list can refresh */
  onPulled?: () => void;
};

/**
 * Prompt A11: chat models grouped by how much GPU memory they need, with the recommended one for this
 * GPU, "Use" to pick it, "Pull" for Ollama (only when the user clicks), and LM Studio's loaded models.
 */
export function ChatModelPicker({ draft, set, onPulled }: Props) {
  const [data, setData] = useState<ChatModelsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pulls, setPulls] = useState<Record<string, PullProgress>>({});

  const refresh = useCallback(async () => {
    try {
      setData(await api.chatModels());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);
  useEffect(() => {
    void refresh();
  }, [refresh]);

  const pull = async (model: string) => {
    setPulls((p) => ({ ...p, [model]: { status: 'Starting…', done: false } }));
    try {
      const last = await api.pullOllamaModel(model, (line) => setPulls((p) => ({ ...p, [model]: line })));
      setPulls((p) => ({ ...p, [model]: last }));
      if (last.done && !last.error) {
        await refresh();
        onPulled?.();
      }
    } catch (e) {
      setPulls((p) => ({ ...p, [model]: { done: true, error: e instanceof Error ? e.message : String(e) } }));
    }
  };

  const useOllama = (id: string) => set({ ollama_model: id });
  const useLmStudio = (id: string) => set({ llm_models: { ...draft.llm_models, openai_compat: id } });

  if (error) return <div className="text-[11px] text-rose-400">Couldn't load the model list: {error}</div>;
  if (!data) return <div className="text-[11px] text-zinc-500">Loading chat models…</div>;

  const gpu = data.gpu_vram_gb;
  return (
    <details className="rounded border border-zinc-800 p-2 text-[11px]" open>
      <summary className="cursor-pointer text-zinc-300">
        More chat models · {data.tier.label}
        {gpu != null ? ` (${gpu} GB)` : ''} · recommended <b className="text-indigo-300">{data.recommended}</b>
      </summary>
      <p className="mt-1 text-zinc-500">
        Sizes are for the usual 4-bit download with room for a long plan. A model bigger than your GPU still works but spills to the
        CPU and gets much slower. ComfyUI needs the same GPU while rendering.
        {/* TODO(B10): tier comes from a local VRAM table until Prompt B10's hardware tiers merge. */}
      </p>
      {!data.ollama.reachable && <p className="mt-1 text-amber-300">Ollama isn't running, so models can't be pulled right now.</p>}

      <div className="mt-2 space-y-2">
        {data.groups.map((g) => (
          <div key={g.label}>
            <h5 className="mb-0.5 font-semibold text-zinc-400">{g.label}</h5>
            <ul className="space-y-0.5">
              {g.models.map((m) => (
                <ModelRow
                  key={m.id}
                  model={m}
                  gpu={gpu}
                  recommended={m.id === data.recommended}
                  selected={draft.ollama_model === m.id}
                  canPull={data.ollama.reachable}
                  progress={pulls[m.id] ?? null}
                  onUse={() => useOllama(m.id)}
                  onPull={() => void pull(m.id)}
                />
              ))}
            </ul>
          </div>
        ))}

        <div>
          <h5 className="mb-0.5 font-semibold text-zinc-400">Your LM Studio models</h5>
          {data.lmstudio.reachable ? (
            data.lmstudio.models.length ? (
              <ul className="space-y-0.5">
                {data.lmstudio.models.map((id) => (
                  <li key={id} className="flex items-center gap-2">
                    <span className="flex-1 truncate text-zinc-200" title={id}>
                      {id}
                    </span>
                    {draft.llm_models.openai_compat === id ? (
                      <span className="text-emerald-400">in use</span>
                    ) : (
                      <Button variant="ghost" onClick={() => useLmStudio(id)} aria-label={`Use ${id} from LM Studio`}>
                        Use
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-zinc-500">LM Studio is running but lists no models. Download one in LM Studio first.</p>
            )
          ) : (
            <p className="text-zinc-500">
              LM Studio's server isn't answering at {data.lmstudio.url}. Start it in LM Studio (Developer → Start server) to pick
              its models here.
            </p>
          )}
        </div>
      </div>
      <div className="mt-2">
        <Button variant="ghost" onClick={() => void refresh()}>
          Re-check
        </Button>
      </div>
    </details>
  );
}

function ModelRow({
  model,
  gpu,
  recommended,
  selected,
  canPull,
  progress,
  onUse,
  onPull,
}: {
  model: ChatModelEntry;
  gpu: number | null;
  recommended: boolean;
  selected: boolean;
  canPull: boolean;
  progress: PullProgress | null;
  onUse: () => void;
  onPull: () => void;
}) {
  const warn = fitWarning(model, gpu);
  const pulling = progress != null && !progress.done;
  return (
    <li className="flex flex-wrap items-center gap-x-2">
      <span className={`min-w-[9rem] ${model.fits ? 'text-zinc-200' : 'text-zinc-500'}`} title={`LM Studio search: ${model.lmstudio_search}`}>
        {model.label}
      </span>
      <span className="text-zinc-500">{sizeLabel(model)}</span>
      {recommended && <span className="rounded bg-indigo-900 px-1 text-[10px] text-indigo-200">Recommended</span>}
      {model.installed && <span className="rounded bg-emerald-900 px-1 text-[10px] text-emerald-200">Pulled</span>}
      {warn && (
        <span className="text-amber-400" title={warn}>
          ⚠ too big
        </span>
      )}
      {model.note && <span className="text-zinc-500">{model.note}</span>}
      <span className="ml-auto flex items-center gap-1">
        {progress && <span className={progress.error ? 'text-rose-400' : 'text-zinc-400'}>{pullLabel(progress)}</span>}
        {!model.installed && canPull && !pulling && !(progress?.done && !progress.error) && (
          <Button variant="ghost" onClick={onPull} aria-label={`Pull ${model.id}`} title={`ollama pull ${model.id}`}>
            Pull
          </Button>
        )}
        {selected ? (
          <span className="text-emerald-400">in use</span>
        ) : (
          <Button variant="ghost" onClick={onUse} aria-label={`Use ${model.id}`}>
            Use
          </Button>
        )}
      </span>
    </li>
  );
}
