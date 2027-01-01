import { useState } from 'react';
import { api } from '../../lib/api';
import type { PlanSource } from '../../types/plan';

/** Short names for the plan card badge. anthropic/openai/gemini/openrouter: removed providers, for plans saved by older versions. */
export const SOURCE_LABEL: Record<PlanSource, string> = {
  ollama: 'ollama',
  openai_compat: 'local server',
  anthropic: 'claude',
  openai: 'openai',
  gemini: 'gemini',
  openrouter: 'openrouter',
  codex_cli: 'codex (your plan)',
  mock: 'template',
};

/** Rewrites one visual prompt with the prompt-polishing provider (text only; nothing renders). */
export function PolishButton({ value, context, onPolished }: { value: string; context?: string; onPolished: (p: string) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      onPolished((await api.polishPrompt(value, context)).prompt);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <span className="inline-flex items-center gap-1">
      <button
        type="button"
        className="text-[10px] text-indigo-300 hover:text-indigo-200 disabled:opacity-40"
        disabled={busy || !value.trim()}
        onClick={() => void run()}
        title={error ?? 'Polish this prompt with the AI provider chosen in Settings'}
      >
        {busy ? 'Polishing…' : '✨ Polish'}
      </button>
      {error && <span className="text-[10px] text-rose-400" title={error}>failed</span>}
    </span>
  );
}
