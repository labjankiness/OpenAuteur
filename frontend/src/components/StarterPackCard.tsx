import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../lib/api';
import { formatGb } from './ModelsSection';
import { confirmText, downloadTotalGb, gbLabel, hasWork, itemState, licenseLabel } from '../lib/starterPack';
import type { ModelDownload, PullProgress, StarterPack } from '../types/api';
import { Button } from './ui';

const STATE_TEXT = { installed: 'installed', missing: 'not installed', first_use: 'downloads on first use', unknown: 'not checked' } as const;

/** B13: click-only starter pack for the detected VRAM group. Lists sizes and licences, asks, then downloads (resumable). */
export function StarterPackCard({ onChanged }: { onChanged: () => void }) {
  const [pack, setPack] = useState<StarterPack | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [causvid, setCausvid] = useState(false);
  const [quality, setQuality] = useState(true);
  const [busy, setBusy] = useState(false);
  const [download, setDownload] = useState<ModelDownload | null>(null);
  const [pull, setPull] = useState<PullProgress | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const timer = useRef<number | null>(null);

  const load = useCallback(async () => {
    try {
      setPack(await api.starterPack());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  const stopPolling = () => {
    if (timer.current != null) window.clearInterval(timer.current);
    timer.current = null;
  };
  useEffect(() => stopPolling, []);

  const watch = (id: string) => {
    stopPolling();
    timer.current = window.setInterval(() => {
      void api.modelDownloads().then((all) => {
        const d = all.find((x) => x.id === id);
        if (!d) return;
        setDownload(d);
        if (d.status !== 'running' && d.status !== 'queued') {
          stopPolling();
          setBusy(false);
          void load();
          onChanged();
        }
      });
    }, 1500);
  };

  const start = async () => {
    if (!pack || !window.confirm(confirmText(pack, causvid))) return;
    setBusy(true);
    setMessage(null);
    setError(null);
    try {
      const ollama = pack.items.find((i) => i.kind === 'ollama' && i.installed === false);
      const comfy = pack.items.find((i) => i.kind === 'comfyui');
      const comfyNeeded = comfy && (comfy.installed === false || (causvid && pack.optional.some((o) => !o.present)));
      if (comfyNeeded) {
        const res = await api.downloadStarterPack({ include_causvid: causvid, set_quality_preset: quality && !causvid });
        setDownload(res.download);
        if (res.preset_changed)
          setMessage(
            res.video_preset === 'fast'
              ? 'Video speed set to Fast (CausVid). Do not monetise videos made with it: switch to Quality in Settings → Models for those.'
              : 'Video preset switched to Quality (the fast preset needs the non-commercial CausVid LoRA).',
          );
        watch(res.download.id);
      }
      if (ollama?.ollama_tag) {
        setPull({ done: false, status: 'starting' });
        const last = await api.pullOllamaModel(ollama.ollama_tag, setPull);
        if (last.error) setError(`${ollama.name}: ${last.error}`);
        if (!comfyNeeded) setBusy(false);
        void load();
        onChanged();
      } else if (!comfyNeeded) {
        setBusy(false);
      }
    } catch (e) {
      setBusy(false);
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  if (!pack) {
    return error ? <div className="mt-3 rounded bg-rose-950 p-2 text-[11px] text-rose-200">Starter pack: {error}</div> : null;
  }
  const work = hasWork(pack, causvid);
  const total = downloadTotalGb(pack, causvid);
  const lora = pack.optional[0];
  const pct = download && download.bytes_total ? Math.min(100, Math.round((100 * download.bytes_done) / download.bytes_total)) : null;

  return (
    <section className="mt-3 rounded border border-zinc-700 bg-zinc-950/60 p-2" aria-label="Starter pack" data-testid="starter-pack">
      <h3 className="text-xs font-semibold text-zinc-100">Starter pack for {pack.tier.heading ?? pack.tier.id}</h3>
      <p className="mb-1 text-[11px] text-zinc-400">
        A minimal, commercially licensed set that makes a first video. Nothing downloads until you confirm.
        {pack.vram_gb ? ` Detected ${pack.vram_gb} GB of video memory.` : ''}
      </p>
      <ul className="space-y-1">
        {pack.items.map((item) => (
          <li key={item.id} className="rounded bg-zinc-900 p-1.5 text-[11px]" data-state={itemState(item)}>
            <div className="flex flex-wrap items-baseline gap-x-2">
              <span className="font-semibold text-zinc-100">{item.name}</span>
              <span className="text-zinc-400">{gbLabel(item.size_gb)}</span>
              <span className="text-zinc-500">{STATE_TEXT[itemState(item)]}</span>
            </div>
            <div className="text-zinc-400">
              {licenseLabel(item.license)}
              {item.license.url && (
                <>
                  {' '}
                  <a href={item.license.url} target="_blank" rel="noreferrer" className="text-indigo-400 hover:underline">
                    licence
                  </a>
                </>
              )}
            </div>
            <div className="text-zinc-500">{item.note}</div>
            {item.files.map((f) => (
              <div key={f.file} className="font-mono text-[10px] text-zinc-500 [overflow-wrap:anywhere]">
                {f.present ? '✓' : f.partial_bytes ? `↻ resumes at ${formatGb(f.partial_bytes)}` : '·'} {f.folder}/{f.file} ({gbLabel(f.size_gb)})
              </div>
            ))}
          </li>
        ))}
      </ul>

      {lora && (
        <label className="mt-1.5 flex items-start gap-1.5 rounded bg-amber-950/50 p-1.5 text-[11px] text-amber-100">
          <input type="checkbox" checked={causvid} disabled={busy} onChange={(e) => setCausvid(e.target.checked)} className="mt-0.5" />
          <span>
            Also download {lora.name} ({gbLabel(lora.size_gb)}): faster video (about 4 to 8 steps) but licensed{' '}
            <b>{licenseLabel(lora.license)}</b>. Do not use it for monetised videos.
          </span>
        </label>
      )}
      {pack.quality_preset_needed && !causvid && (
        <label className="mt-1.5 flex items-start gap-1.5 text-[11px] text-zinc-300">
          <input type="checkbox" checked={quality} disabled={busy} onChange={(e) => setQuality(e.target.checked)} className="mt-0.5" />
          <span>Switch the video preset to Quality (slower, about 30 steps), which needs no non-commercial LoRA.</span>
        </label>
      )}
      {!pack.comfyui_models_dir && (
        <div className="mt-1.5 text-[11px] text-amber-300">Set the ComfyUI folder in Settings → Models to download the video model.</div>
      )}

      {(download || pull) && (
        <div className="mt-1.5 space-y-0.5 text-[11px] text-zinc-300" role="status">
          {download && (
            <div>
              Video files: {download.status}
              {pct != null && ` · ${pct}% (${formatGb(download.bytes_done)} of ${formatGb(download.bytes_total)})`}
              {download.error && <span className="text-rose-300"> · {download.error}</span>}
            </div>
          )}
          {pull && (
            <div>
              Chat model: {pull.error ? <span className="text-rose-300">{pull.error}</span> : pull.done ? 'done' : `${pull.status ?? ''}${pull.percent != null ? ` · ${pull.percent}%` : ''}`}
            </div>
          )}
        </div>
      )}
      {message && <div className="mt-1 text-[11px] text-emerald-300">{message}</div>}
      {error && <div className="mt-1 rounded bg-rose-950 p-1.5 text-[11px] text-rose-200">{error}</div>}

      <div className="mt-2 flex items-center gap-2">
        <Button variant="primary" disabled={busy || !work || (!pack.comfyui_models_dir && !pack.items.some((i) => i.kind === 'ollama' && i.installed === false))} onClick={() => void start()}>
          {busy ? 'Downloading…' : work ? `Download starter pack (${gbLabel(total)})` : 'Everything is downloaded'}
        </Button>
        <span className="text-[10px] text-zinc-500">
          Kokoro and Whisper ({gbLabel(pack.first_use_gb)}) fetch themselves the first time they run.
        </span>
      </div>
    </section>
  );
}
