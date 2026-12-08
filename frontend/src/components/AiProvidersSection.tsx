import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { api } from '../lib/api';
import type { AiProviderInfo, AiProviderState, AiProvidersResponse, AiTestResult, AppSettings, OllamaModelsResponse } from '../types/api';
import { ChatModelPicker } from './ChatModelPicker';
import { Button, Field, Section, inputClass } from './ui';

/** States in which a provider can draft plans (others are shown but not offered as the default). */
export const USABLE_STATES: AiProviderState[] = ['configured', 'ready'];

const STATE_LABEL: Record<AiProviderState, string> = {
  configured: 'Configured',
  ready: 'Ready',
  needs_key: 'Needs API key',
  needs_setup: 'Needs setup',
  not_installed: 'Not installed',
  not_signed_in: 'Installed, not signed in',
  not_offered: 'Subscription not allowed',
  error: 'Error',
};

const STATE_CLASS: Record<AiProviderState, string> = {
  configured: 'bg-emerald-900 text-emerald-200',
  ready: 'bg-emerald-900 text-emerald-200',
  needs_key: 'bg-amber-900 text-amber-200',
  needs_setup: 'bg-amber-900 text-amber-200',
  not_signed_in: 'bg-amber-900 text-amber-200',
  not_installed: 'bg-zinc-800 text-zinc-300',
  not_offered: 'bg-zinc-800 text-zinc-400',
  error: 'bg-rose-900 text-rose-200',
};

export function StatusPill({ state }: { state: AiProviderState }) {
  return <span className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${STATE_CLASS[state]}`}>{STATE_LABEL[state]}</span>;
}

/** Provider ids that can be chosen for a task: usable now, or the current choice (so it isn't silently dropped). */
export function choosableProviders(providers: AiProviderInfo[], current: string | null): AiProviderInfo[] {
  return providers.filter((p) => p.status.state !== 'not_offered' && (USABLE_STATES.includes(p.status.state) || p.id === current));
}

/** Same order the backend tries (api/showrunner.py provider_chain): chosen provider, then fallbacks, no repeats. */
export function chainOrder(s: Pick<AppSettings, 'llm_provider' | 'llm_fallbacks'>): string[] {
  return [s.llm_provider, ...s.llm_fallbacks].filter((id, i, all) => id && id !== 'mock' && all.indexOf(id) === i);
}

type Props ={ draft: AppSettings; set: (patch: Partial<AppSettings>) => void };

/**
 * Settings → AI Providers: who drafts the Showrunner plan and polishes prompts.
 * Keys are sent once to the backend (OS keychain) and only "•••• last 4" ever comes back.
 */
export function AiProvidersSection({ draft, set }: Props) {
  const [info, setInfo] = useState<AiProvidersResponse | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [ollama, setOllama] = useState<OllamaModelsResponse | null>(null);

  const refresh = useCallback(async () => {
    try {
      setInfo(await api.aiProviders());
      setLoadError(null);
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : String(e));
    }
  }, []);
  const refreshOllama = useCallback(async (url: string) => {
    try {
      setOllama(await api.ollamaModels(url));
    } catch {
      setOllama(null);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);
  useEffect(() => {
    void refreshOllama(draft.ollama_url);
    // Only on open: the Ollama URL is re-read with the ↻ button.
  }, [refreshOllama]);

  const setModel = (id: string, model: string) => {
    const next = { ...draft.llm_models };
    if (model) next[id] = model;
    else delete next[id];
    set({ llm_models: next });
  };

  const providers = info?.providers ?? [];
  const choosable = choosableProviders(providers, draft.llm_provider);
  const labelOf = (id: string) => providers.find((p) => p.id === id)?.label ?? id;
  const toggleFallback = (id: string) =>
    set({
      llm_fallbacks: draft.llm_fallbacks.includes(id) ? draft.llm_fallbacks.filter((f) => f !== id) : [...draft.llm_fallbacks, id],
    });

  return (
    <Section
      title="AI Providers · Showrunner"
      actions={
        <Button variant="ghost" onClick={() => void refresh()} title="Re-check providers">
          Re-check
        </Button>
      }
    >
      {loadError && <div className="mb-2 text-[11px] text-rose-400">Couldn't load providers: {loadError}</div>}
      {info && !info.keychain.available && (
        <div className="mb-2 rounded border border-amber-800 bg-amber-950/40 p-2 text-[11px] text-amber-200">
          API keys can't be saved: {info.keychain.detail} OpenAuteur only stores keys in the OS keychain.
        </div>
      )}

      <div className="grid grid-cols-2 gap-2">
        <Field label="Plan drafting uses">
          <select
            aria-label="Plan drafting provider"
            className={inputClass}
            value={draft.llm_provider}
            onChange={(e) => set({ llm_provider: e.target.value })}
          >
            {(choosable.length ? choosable : [{ id: draft.llm_provider, label: draft.llm_provider } as AiProviderInfo]).map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Prompt polishing uses">
          <select
            aria-label="Prompt polishing provider"
            className={inputClass}
            value={draft.llm_polish_provider ?? ''}
            onChange={(e) => set({ llm_polish_provider: e.target.value || null })}
          >
            <option value="">Same as plan drafting</option>
            {choosableProviders(providers, draft.llm_polish_provider).map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
        </Field>
      </div>
      <div className="mb-2 text-[11px] text-zinc-400">
        <span className="mr-1">If it fails, try:</span>
        {choosable
          .filter((p) => p.id !== draft.llm_provider)
          .map((p) => (
            <label key={p.id} className="mr-2 inline-flex items-center gap-1">
              <input type="checkbox" checked={draft.llm_fallbacks.includes(p.id)} onChange={() => toggleFallback(p.id)} />
              {p.label}
            </label>
          ))}
        {choosable.every((p) => p.id === draft.llm_provider) && <span className="mr-1 text-zinc-500">(no other provider is set up)</span>}
        <div className="text-zinc-500">Order: {[...chainOrder(draft), 'template plan'].map(labelOf).join(' → ')}</div>
      </div>

      <Group title="On this computer">
        {providers
          .filter((p) => p.kind === 'local')
          .map((p) => (
            <ProviderCard key={p.id} provider={p} draft={draft} onKeyChange={refresh}>
              {p.id === 'ollama' ? (
                <OllamaFields draft={draft} set={set} models={ollama} onRescan={() => void refreshOllama(draft.ollama_url)} />
              ) : (
                <div className="grid grid-cols-2 gap-2">
                  <Field label="Server URL">
                    <input
                      className={inputClass}
                      value={draft.openai_compat_url}
                      onChange={(e) => set({ openai_compat_url: e.target.value.trim() })}
                    />
                  </Field>
                  <Field label="Model id">
                    <input
                      className={inputClass}
                      placeholder="as the server lists it"
                      value={draft.llm_models[p.id] ?? ''}
                      onChange={(e) => setModel(p.id, e.target.value.trim())}
                    />
                  </Field>
                </div>
              )}
            </ProviderCard>
          ))}
        <ChatModelPicker draft={draft} set={set} onPulled={() => void refreshOllama(draft.ollama_url)} />
        {info && info.large_open_models.length > 0 && (
          <details className="text-[11px] text-zinc-400">
            <summary className="cursor-pointer">Very large open models (need a server or an API)</summary>
            <ul className="ml-4 mt-1 list-disc">
              {info.large_open_models.map((m) => (
                <li key={m.name}>
                  <b className="text-zinc-300">{m.name}</b> ({m.params}) — too big for a 16 GB card; use {m.via}.
                </li>
              ))}
            </ul>
          </details>
        )}
      </Group>

      <Group title="Cloud, by API key (billed by the provider)">
        {providers
          .filter((p) => p.kind === 'cloud')
          .map((p) => (
            <ProviderCard key={p.id} provider={p} draft={draft} onKeyChange={refresh}>
              <ModelPicker provider={p} value={draft.llm_models[p.id] ?? ''} onChange={(m) => setModel(p.id, m)} />
            </ProviderCard>
          ))}
      </Group>

      <Group title="Your subscription, through the provider's own app">
        <p className="mb-2 text-[11px] text-zinc-500">
          Install the provider's official command-line app and sign in there; OpenAuteur never sees your password or token. This uses
          your own plan's limits.
        </p>
        {providers
          .filter((p) => p.kind === 'cli')
          .map((p) => (
            <CliCard key={p.id} provider={p} draft={draft} labelOf={labelOf}>
              {p.cli?.subscription_allowed && (
                <ModelPicker provider={p} value={draft.llm_models[p.id] ?? ''} onChange={(m) => setModel(p.id, m)} />
              )}
            </CliCard>
          ))}
      </Group>
    </Section>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mb-3">
      <h4 className="mb-1 text-[11px] font-semibold text-zinc-300">{title}</h4>
      <div className="space-y-2">{children}</div>
    </div>
  );
}

function ModelPicker({ provider, value, onChange }: { provider: AiProviderInfo; value: string; onChange: (m: string) => void }) {
  const listId = `models-${provider.id}`;
  return (
    <Field label={`Model (default ${provider.default_model || 'the app’s own'})`}>
      <input
        aria-label={`${provider.label} model`}
        className={inputClass}
        list={listId}
        placeholder={provider.default_model || 'default'}
        value={value}
        onChange={(e) => onChange(e.target.value.trim())}
      />
      <datalist id={listId}>
        {provider.models
          .filter((m) => m.id)
          .map((m) => (
            <option key={m.id} value={m.id}>
              {m.label}
              {m.note ? ` — ${m.note}` : ''}
            </option>
          ))}
      </datalist>
    </Field>
  );
}

function OllamaFields({
  draft,
  set,
  models,
  onRescan,
}: {
  draft: AppSettings;
  set: (patch: Partial<AppSettings>) => void;
  models: OllamaModelsResponse | null;
  onRescan: () => void;
}) {
  const installed = models?.models ?? [];
  const names = new Set(installed.map((m) => m.name));
  return (
    <div className="grid grid-cols-2 gap-2">
      <Field label="Ollama URL">
        <input className={inputClass} value={draft.ollama_url} onChange={(e) => set({ ollama_url: e.target.value.trim() })} />
      </Field>
      <Field label={models?.reachable ? `Model (${installed.length} pulled)` : 'Model (Ollama not reachable)'}>
        <div className="flex gap-1">
          <select
            aria-label="Ollama model"
            className={inputClass}
            value={draft.ollama_model}
            onChange={(e) => set({ ollama_model: e.target.value })}
          >
            {!names.has(draft.ollama_model) && <option value={draft.ollama_model}>{draft.ollama_model} (not pulled)</option>}
            {installed.map((m) => (
              <option key={m.name} value={m.name}>
                {m.name}
                {m.parameter_size ? ` · ${m.parameter_size}` : ''}
                {m.size_gb ? ` · ${m.size_gb} GB` : ''}
              </option>
            ))}
            {(models?.suggested ?? [])
              .filter((s) => !names.has(s.id) && s.id !== draft.ollama_model)
              .map((s) => (
                <option key={s.id} value={s.id}>
                  {s.id} (not pulled · {s.note})
                </option>
              ))}
          </select>
          <Button variant="ghost" onClick={onRescan} title="Re-read pulled models">
            ↻
          </Button>
        </div>
      </Field>
      {!names.has(draft.ollama_model) && models?.reachable && (
        <div className="col-span-2 text-[11px] text-amber-300">
          Pull it first: <code className="rounded bg-zinc-800 px-1">ollama pull {draft.ollama_model}</code>
        </div>
      )}
    </div>
  );
}

function TestButton({ provider, draft }: { provider: AiProviderInfo; draft: AppSettings }) {
  const [result, setResult] = useState<AiTestResult | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    try {
      setResult(await api.testAiProvider(provider.id, draft));
    } catch (e) {
      setResult({ ok: false, message: e instanceof Error ? e.message : String(e), latency_ms: 0, models: [] });
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="flex items-start gap-2">
      <Button disabled={busy} onClick={() => void run()} aria-label={`Test ${provider.label}`}>
        {busy ? 'Testing…' : 'Test connection'}
      </Button>
      {result && (
        <span role="status" className={`text-[11px] ${result.ok ? 'text-emerald-400' : 'text-rose-400'}`}>
          {result.ok ? '✓' : '✕'} {result.message}
          {result.latency_ms ? ` (${result.latency_ms} ms)` : ''}
        </span>
      )}
    </div>
  );
}

function KeyField({ provider, onChange }: { provider: AiProviderInfo; onChange: () => void }) {
  const [value, setValue] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const key = provider.key;
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.saveAiKey(provider.id, value);
      setValue(''); // never keep the key in the page after it's saved
      onChange();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  const remove = async () => {
    setBusy(true);
    try {
      await api.deleteAiKey(provider.id);
      onChange();
    } finally {
      setBusy(false);
    }
  };
  return (
    <Field label={provider.needs_key ? 'API key' : 'API key (optional)'}>
      <div className="flex items-center gap-1">
        <input
          type="password"
          autoComplete="off"
          aria-label={`${provider.label} API key`}
          className={inputClass}
          placeholder={key?.set ? `•••• ${key.last4 ?? ''} saved in the OS keychain` : 'Paste a key'}
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
        <Button disabled={busy || !value.trim()} onClick={() => void save()}>
          Save key
        </Button>
        {key?.set && (
          <Button variant="ghost" disabled={busy} onClick={() => void remove()} title="Remove the key from the keychain">
            Remove
          </Button>
        )}
      </div>
      {provider.key_url && (
        <a className="text-[10px] text-indigo-300 hover:underline" href={provider.key_url} target="_blank" rel="noreferrer">
          Get a key ↗
        </a>
      )}
      {error && <div className="text-[11px] text-rose-400">{error}</div>}
    </Field>
  );
}

function ProviderCard({
  provider,
  draft,
  onKeyChange,
  children,
}: {
  provider: AiProviderInfo;
  draft: AppSettings;
  onKeyChange: () => void;
  children?: ReactNode;
}) {
  return (
    <div className="rounded border border-zinc-800 bg-zinc-900/50 p-2" data-provider={provider.id}>
      <div className="mb-1 flex items-center justify-between">
        <span className="text-xs font-semibold text-zinc-200">
          {provider.label}
          {draft.llm_provider === provider.id && <span className="ml-1 text-[10px] text-indigo-300">· plan drafting</span>}
        </span>
        <StatusPill state={provider.status.state} />
      </div>
      <p className="mb-1 text-[11px] text-zinc-500">{provider.description}</p>
      {children}
      {provider.key && <KeyField provider={provider} onChange={onKeyChange} />}
      <TestButton provider={provider} draft={draft} />
    </div>
  );
}

function CliCard({
  provider,
  draft,
  labelOf,
  children,
}: {
  provider: AiProviderInfo;
  draft: AppSettings;
  labelOf: (id: string) => string;
  children?: ReactNode;
}) {
  const cli = provider.cli;
  if (!cli) return null;
  const state = provider.status.state;
  return (
    <div className="rounded border border-zinc-800 bg-zinc-900/50 p-2" data-provider={provider.id}>
      <div className="mb-1 flex items-center justify-between">
        <span className="text-xs font-semibold text-zinc-200">
          {cli.app_name} <span className="font-normal text-zinc-500">({provider.label})</span>
        </span>
        <StatusPill state={state} />
      </div>
      {!cli.subscription_allowed ? (
        <p className="text-[11px] text-zinc-400">
          {cli.terms_note}{' '}
          <a className="text-indigo-300 hover:underline" href={cli.terms_url} target="_blank" rel="noreferrer">
            Terms ↗
          </a>{' '}
          · Use <b>{labelOf(cli.api_key_provider)}</b> under Cloud instead.
        </p>
      ) : (
        <>
          <p className="mb-1 text-[11px] text-zinc-500">{provider.description}</p>
          {state === 'not_installed' && (
            <p className="text-[11px] text-zinc-400">
              Install:{' '}
              <code className="rounded bg-zinc-800 px-1">{cli.install_command}</code> ·{' '}
              <a className="text-indigo-300 hover:underline" href={cli.install_url} target="_blank" rel="noreferrer">
                Official install guide ↗
              </a>
            </p>
          )}
          {state === 'not_signed_in' && (
            <p className="text-[11px] text-amber-300">
              Open a terminal, run <code className="rounded bg-zinc-800 px-1">{cli.sign_in_command}</code> once and sign in there, then
              press Re-check.
            </p>
          )}
          {state === 'ready' && <p className="text-[11px] text-emerald-300">{provider.status.detail || 'Signed in.'}</p>}
          <p className="mt-1 text-[11px] text-zinc-500">{cli.terms_note}</p>
          {children}
          <TestButton provider={provider} draft={draft} />
        </>
      )}
    </div>
  );
}
