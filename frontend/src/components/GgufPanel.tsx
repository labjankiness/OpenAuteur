import { useCallback, useEffect, useState } from 'react';
import { api } from '../lib/api';
import { isGgufFile, isHfRepo, ollamaHfTag, pullLabel } from '../lib/chatModels';
import type { AppSettings, GgufFiles, GgufStatus, PullProgress } from '../types/api';
import { Button, Field, inputClass } from './ui';

type Props = {
  draft: AppSettings;
  set: (patch: Partial<AppSettings>) => void;
  gpu: number | null;
  ollamaReachable: boolean;
  pullWithOllama: (tag: string) => Promise<PullProgress>;
};

/**
 * Prompt A11: any GGUF chat model from Hugging Face. Download (after a click) and run it with llama.cpp
 * `llama-server` (OpenAI-compatible, so plans go through the "OpenAI-compatible server" provider), or
 * let Ollama pull the same file as hf.co/<repo>:<quant>. OpenAuteur never installs llama.cpp.
 */
export function GgufPanel({ draft, set, gpu, ollamaReachable, pullWithOllama }: Props) {
  const [status, setStatus] = useState<GgufStatus | null>(null);
  const [repo, setRepo] = useState('');
  const [file, setFile] = useState('');
  const [listing, setListing] = useState<GgufFiles | null>(null);
  const [progress, setProgress] = useState<PullProgress | null>(null);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    try {
      setStatus(await api.ggufStatus());
    } catch (e) {
      setMessage({ ok: false, text: e instanceof Error ? e.message : String(e) });
    }
  }, []);
  useEffect(() => {
    void refresh();
  }, [refresh]);

  const valid = isHfRepo(repo) && isGgufFile(file);
  const tag = valid ? ollamaHfTag(repo, file) : null;
  const already = status?.downloaded.some((d) => d.repo === repo && d.file === file);

  const listFiles = async () => {
    setBusy(true);
    setMessage(null);
    try {
      const out = await api.ggufFiles(repo);
      setListing(out);
      if (out.files.length && !out.files.some((f) => f.file === file)) {
        setFile((out.files.find((f) => f.quant === 'Q4_K_M') ?? out.files[0]).file);
      }
      if (!out.files.length) setMessage({ ok: false, text: 'No single-file .gguf models in that repo.' });
    } catch (e) {
      setListing(null);
      setMessage({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  };

  const download = async () => {
    setMessage(null);
    setProgress({ status: 'Starting…', done: false });
    try {
      const last = await api.downloadGguf(repo, file, setProgress);
      setProgress(last);
      await refresh();
    } catch (e) {
      setProgress({ done: true, error: e instanceof Error ? e.message : String(e) });
    }
  };

  const pullOllama = async () => {
    if (!tag) return;
    setMessage(null);
    const last = await pullWithOllama(tag);
    if (last.done && !last.error) {
      set({ ollama_model: tag });
      setMessage({ ok: true, text: `Ollama pulled ${tag} and it's now the Ollama model.` });
    } else {
      setMessage({ ok: false, text: pullLabel(last) });
    }
  };

  const start = async (r: string, f: string) => {
    setBusy(true);
    setMessage(null);
    try {
      const out = await api.startGguf(r, f);
      // Keep the open Settings draft in step with what the backend saved
      set({ openai_compat_url: out.openai_compat_url, llm_models: { ...draft.llm_models, openai_compat: out.model } });
      setMessage({
        ok: true,
        text: `llama-server is running ${out.model} on ${out.openai_compat_url}. Choose "OpenAI-compatible server" for plan drafting to use it. ${out.note}`,
      });
    } catch (e) {
      setMessage({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
      await refresh();
    }
  };

  const stop = async () => {
    setBusy(true);
    try {
      await api.stopGguf();
    } finally {
      setBusy(false);
      await refresh();
    }
  };

  if (!status) return null;
  const help = status.install_help;
  const running = status.server.running;

  return (
    <details className="rounded border border-zinc-800 p-2">
      <summary className="cursor-pointer font-semibold text-zinc-300">GGUF from Hugging Face (llama.cpp)</summary>
      <p className="mt-1 text-zinc-500">
        Any chat model published as a .gguf file. Nothing downloads until you click Download. It runs with llama.cpp's
        llama-server, or Ollama can pull the same file.
      </p>

      <div className="mt-1">
        {status.llama_server.found ? (
          <span className="text-emerald-400">llama-server found: {status.llama_server.path}</span>
        ) : (
          <div className="rounded border border-amber-900 bg-amber-950/30 p-1.5 text-amber-200">
            llama-server isn't installed. On {help.os}: <code className="rounded bg-zinc-800 px-1">{help.command}</code>, or get a build
            from{' '}
            <a className="text-indigo-300 hover:underline" href={help.url} target="_blank" rel="noreferrer">
              the llama.cpp releases ↗
            </a>{' '}
            and set its path below. {help.note}
          </div>
        )}
      </div>

      <Field label="llama-server path (empty = find it automatically)">
        <input
          aria-label="llama-server path"
          className={inputClass}
          placeholder={status.llama_server.path ?? 'not found'}
          value={draft.llama_server_path ?? ''}
          onChange={(e) => set({ llama_server_path: e.target.value.trim() || null })}
        />
      </Field>
      <Field label="Suggested">
        <select
          aria-label="Suggested GGUF models"
          className={inputClass}
          value=""
          onChange={(e) => {
            const s = status.suggested[Number(e.target.value)];
            if (s) {
              setRepo(s.repo);
              setFile(s.file);
              setListing(null);
            }
          }}
        >
          <option value="">Pick a suggestion…</option>
          {status.suggested.map((s, i) => (
            <option key={`${s.repo}/${s.file}`} value={i}>
              {s.label} · ~{s.vram_gb} GB{gpu != null && s.vram_gb > gpu ? ' · ⚠ bigger than your GPU' : ''} · {s.license}
            </option>
          ))}
        </select>
      </Field>
      <div className="grid grid-cols-2 gap-2">
        <Field label="Hugging Face repo">
          <div className="flex gap-1">
            <input
              aria-label="Hugging Face repo"
              className={inputClass}
              placeholder="owner/name-GGUF"
              value={repo}
              onChange={(e) => {
                setRepo(e.target.value.trim());
                setListing(null);
              }}
            />
            <Button variant="ghost" className="whitespace-nowrap" disabled={busy || !isHfRepo(repo)} onClick={() => void listFiles()} title="List the repo's .gguf files">
              List files
            </Button>
          </div>
        </Field>
        <Field label=".gguf file">
          {listing?.files.length ? (
            <select aria-label="GGUF file" className={inputClass} value={file} onChange={(e) => setFile(e.target.value)}>
              {listing.files.map((f) => (
                <option key={f.file} value={f.file}>
                  {f.file}
                  {f.size_gb ? ` · ${f.size_gb} GB` : ''}
                </option>
              ))}
            </select>
          ) : (
            <input aria-label="GGUF file" className={inputClass} placeholder="model-Q4_K_M.gguf" value={file} onChange={(e) => setFile(e.target.value.trim())} />
          )}
        </Field>
      </div>

      <div className="mt-1 flex flex-wrap items-center gap-1">
        <Button disabled={!valid || already || (progress != null && !progress.done)} onClick={() => void download()}>
          {already ? 'Downloaded' : 'Download'}
        </Button>
        {tag && (
          <Button variant="ghost" disabled={!ollamaReachable} onClick={() => void pullOllama()} title={`ollama pull ${tag}`}>
            Pull with Ollama instead
          </Button>
        )}
        {progress && <span className={progress.error ? 'text-rose-400' : 'text-zinc-400'}>{pullLabel(progress).replace('Pulled', 'Downloaded')}</span>}
      </div>

      {status.downloaded.length > 0 && (
        <div className="mt-2">
          <h6 className="font-semibold text-zinc-400">Downloaded ({status.gguf_dir})</h6>
          <ul className="space-y-0.5">
            {status.downloaded.map((d) => {
              const alias = d.file.replace(/\.gguf$/i, '');
              const isRunning = running && status.server.model === alias;
              return (
                <li key={d.path} className="flex items-center gap-2">
                  <span className="flex-1 truncate text-zinc-200" title={d.path}>
                    {d.repo} / {d.file} · {d.size_gb} GB
                  </span>
                  {isRunning ? (
                    <Button variant="ghost" disabled={busy} onClick={() => void stop()}>
                      Stop
                    </Button>
                  ) : (
                    <Button
                      variant="ghost"
                      disabled={busy || !status.llama_server.found}
                      onClick={() => void start(d.repo, d.file)}
                      title={status.llama_server.found ? `Start llama-server on port ${status.port}` : 'Install llama-server first'}
                    >
                      Run with llama-server
                    </Button>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}
      {status.server.exit_code != null && (
        <p className="mt-1 text-rose-400">llama-server stopped (exit {status.server.exit_code}). {status.server.log.slice(-200)}</p>
      )}
      {message && <p className={`mt-1 ${message.ok ? 'text-emerald-400' : 'text-rose-400'}`}>{message.text}</p>}
    </details>
  );
}
