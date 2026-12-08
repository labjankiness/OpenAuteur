import { useCallback, useEffect, useState } from 'react';
import { api } from '../lib/api';
import { fitWarning, optionLabel, pullLabel, sizeLabel } from '../lib/chatModels';
import type { AppSettings, ChatModelEntry, ChatModelsResponse, PullProgress } from '../types/api';
import { GgufPanel } from './GgufPanel';
import { Button, Field, inputClass } from './ui';

type Props = {
  draft: AppSettings;
  set: (patch: Partial<AppSettings>) => void;
  /** Called after a pull finishes, so the Ollama model list can refresh */
  onPulled?: () => void;
};

/**
 * Prompt A11: one dropdown with every chat model under VRAM headings. Nothing is locked: the detected
 * GPU only marks the recommended model and warns about ones bigger than the card. "Pull" fetches an
 * Ollama model after the user clicks; LM Studio's models and GGUF files from Hugging Face sit below.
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
      return last;
    } catch (e) {
      const failed = { done: true, error: e instanceof Error ? e.message : String(e) };
      setPulls((p) => ({ ...p, [model]: failed }));
      return failed;
    }
  };

  if (error) return <div className="text-[11px] text-rose-400">Couldn't load the model list: {error}</div>;
  if (!data) return <div className="text-[11px] text-zinc-500">Loading chat models…</div>;

  const gpu = data.gpu_vram_gb;
  const all = data.groups.flatMap((g) => g.models);
  const selected: ChatModelEntry | undefined = all.find((m) => m.id === draft.ollama_model);
  const progress = pulls[draft.ollama_model] ?? null;
  const pulling = progress != null && !progress.done;
  const warn = selected ? fitWarning(selected, gpu) : null;

  return (
    <div className="space-y-2 rounded border border-zinc-800 p-2 text-[11px]">
      <div className="flex items-center justify-between">
        <h5 className="font-semibold text-zinc-300">Chat models</h5>
        <span className="text-zinc-500">
          Your GPU: {gpu != null ? `${gpu} GB` : 'none detected'} · {data.tier.label}
          {/* TODO(B10): tier labels come from shared/model_catalog.json; a fallback table is used until it lands. */}
        </span>
      </div>

      <Field label="Ollama model (any model can be picked; sizes are a guide)">
        <div className="flex gap-1">
          <select
            aria-label="Chat model by GPU memory"
            className={inputClass}
            value={draft.ollama_model}
            onChange={(e) => set({ ollama_model: e.target.value })}
          >
            {!selected && <option value={draft.ollama_model}>{draft.ollama_model} (your choice)</option>}
            {data.groups.map((g) => (
              <optgroup key={g.label} label={g.label}>
                {g.models.map((m) => (
                  <option key={m.id} value={m.id}>
                    {optionLabel(m, data.recommended, gpu)}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
          {draft.ollama_model !== data.recommended && (
            <Button variant="ghost" onClick={() => set({ ollama_model: data.recommended })} title="Use the recommended model for your GPU">
              ★
            </Button>
          )}
        </div>
      </Field>

      <div className="flex flex-wrap items-center gap-x-2 text-zinc-400">
        {selected && <span>{sizeLabel(selected)}</span>}
        {selected?.note && <span className="text-zinc-500">{selected.note}</span>}
        {warn && <span className="text-amber-400">⚠ {warn}</span>}
        <span className="ml-auto flex items-center gap-1">
          {progress && <span className={progress.error ? 'text-rose-400' : 'text-zinc-400'}>{pullLabel(progress)}</span>}
          {selected?.installed ? (
            <span className="text-emerald-400">pulled</span>
          ) : data.ollama.reachable ? (
            !pulling && (
              <Button aria-label={`Pull ${draft.ollama_model}`} onClick={() => void pull(draft.ollama_model)} title={`ollama pull ${draft.ollama_model}`}>
                Pull
              </Button>
            )
          ) : (
            <span className="text-amber-300">Ollama isn't running, so it can't pull.</span>
          )}
        </span>
      </div>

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
                    <Button variant="ghost" onClick={() => set({ llm_models: { ...draft.llm_models, openai_compat: id } })} aria-label={`Use ${id} from LM Studio`}>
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
            LM Studio's server isn't answering at {data.lmstudio.url}. Start it in LM Studio (Developer → Start server) to pick its
            models here.
          </p>
        )}
      </div>

      <GgufPanel draft={draft} set={set} gpu={gpu} ollamaReachable={data.ollama.reachable} pullWithOllama={pull} />

      <Button variant="ghost" onClick={() => void refresh()}>
        Re-check
      </Button>
    </div>
  );
}
