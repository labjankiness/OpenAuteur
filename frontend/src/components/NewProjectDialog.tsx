import { useEffect, useState } from 'react';
import { PLATFORM_PRESETS, RESOLUTION_LABELS } from '../lib/presets';
import { useTimelineStore } from '../store/timelineStore';
import { useUiStore } from '../store/uiStore';
import type { ExportResolution, PlatformPreset } from '../types/timeline';
import { Button } from './ui';

const SHAPE: Record<string, string> = { '16:9': 'h-6 w-10', '9:16': 'h-10 w-6' };

/** "New project": pick the platform first, so frame, captions and export settings are right from the start. */
export function NewProjectDialog() {
  const open = useUiStore((s) => s.newProjectOpen);
  const setOpen = useUiStore((s) => s.setNewProjectOpen);
  const [preset, setPreset] = useState<PlatformPreset>('youtube');
  const [resolution, setResolution] = useState<ExportResolution>('1080p');

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, setOpen]);

  if (!open) return null;
  const chosen = PLATFORM_PRESETS.find((p) => p.id === preset);
  const create = () => {
    useTimelineStore.getState().newProject(preset, resolution);
    setOpen(false);
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={() => setOpen(false)}>
      <div
        role="dialog"
        aria-label="New project"
        className="w-[560px] max-w-[95vw] rounded-lg border border-zinc-700 bg-zinc-900 p-4 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 className="mb-1 text-sm font-semibold text-zinc-100">New project — where will you post it?</h2>
        <p className="mb-3 text-[11px] text-zinc-400">This sets the frame shape, caption style and export settings. You can change it later.</p>
        <div className="grid grid-cols-2 gap-2">
          {[...PLATFORM_PRESETS, null].map((p) => {
            const id: PlatformPreset = p?.id ?? 'custom';
            const active = id === preset;
            return (
              <button
                key={id}
                type="button"
                onClick={() => setPreset(id)}
                aria-pressed={active}
                className={`flex items-center gap-3 rounded border p-2 text-left ${
                  active ? 'border-indigo-500 bg-indigo-950/60' : 'border-zinc-700 bg-zinc-950/60 hover:border-zinc-500'
                }`}
              >
                <span className={`shrink-0 rounded-sm border-2 border-zinc-400 ${SHAPE[p?.aspect_ratio ?? ''] ?? 'h-8 w-8 border-dashed'}`} />
                <span className="min-w-0">
                  <span className="block text-xs font-semibold text-zinc-100">{p?.label ?? 'Blank (custom)'}</span>
                  <span className="block text-[10px] leading-tight text-zinc-400">
                    {p?.description ?? 'Landscape 16:9 with default settings; set everything yourself.'}
                  </span>
                </span>
              </button>
            );
          })}
        </div>
        {chosen && chosen.resolutions.length > 1 && (
          <div className="mt-3 flex items-center gap-2 text-[11px] text-zinc-300">
            Quality
            {chosen.resolutions.map((r) => (
              <label key={r} className="flex items-center gap-1">
                <input type="radio" name="resolution" checked={resolution === r} onChange={() => setResolution(r)} />
                {RESOLUTION_LABELS[r]}
              </label>
            ))}
            {resolution === '2160p' && <span className="text-zinc-500">(4K exports take longer)</span>}
          </div>
        )}
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button variant="primary" onClick={create}>
            Create project
          </Button>
        </div>
      </div>
    </div>
  );
}
