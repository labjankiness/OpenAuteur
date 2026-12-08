import { useState } from 'react';
import { api } from '../lib/api';
import { hasUnsavedChanges, useTimelineStore } from '../store/timelineStore';
import { useUiStore } from '../store/uiStore';
import type { ProjectSummary } from '../types/api';
import { Button } from './ui';

const confirmDiscard = () =>
  !hasUnsavedChanges(useTimelineStore.getState()) || window.confirm('Discard unsaved changes?');

export function ProjectMenu() {
  const dirty = useTimelineStore(hasUnsavedChanges);
  const isSaving = useTimelineStore((s) => s.isSaving);
  const projectError = useTimelineStore((s) => s.projectError);
  const projectId = useTimelineStore((s) => s.timeline.project_id);
  const { saveProject, loadProject } = useTimelineStore.getState();
  const [open, setOpen] = useState(false);
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [listError, setListError] = useState<string | null>(null);

  const toggleOpen = async () => {
    if (open) return setOpen(false);
    setOpen(true);
    try {
      setProjects(await api.listProjects());
      setListError(null);
    } catch (e) {
      setListError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="relative flex items-center gap-1">
      <Button
        variant="ghost"
        onClick={() => confirmDiscard() && useUiStore.getState().setNewProjectOpen(true)}
        title="New project (pick a platform)"
      >
        New
      </Button>
      <Button variant="ghost" onClick={() => void toggleOpen()} title="Open project">
        Open ▾
      </Button>
      <Button
        variant={dirty ? 'primary' : 'ghost'}
        disabled={isSaving}
        onClick={() => void saveProject()}
        title={`Save project ${projectId} (Ctrl+S)`}
      >
        {isSaving ? 'Saving…' : dirty ? 'Save •' : 'Saved'}
      </Button>
      {projectError && <span className="max-w-64 truncate text-[11px] text-rose-400" title={projectError}>{projectError}</span>}

      {open && (
        <div className="absolute left-0 top-7 z-40 w-72 rounded border border-zinc-700 bg-zinc-900 p-1 shadow-xl">
          {listError && <div className="p-2 text-[11px] text-rose-400">{listError}</div>}
          {projects?.length === 0 && <div className="p-2 text-[11px] text-zinc-500">No saved projects yet.</div>}
          {projects === null && !listError && <div className="p-2 text-[11px] text-zinc-500">Loading…</div>}
          {projects?.map((p) => (
            <button
              key={p.project_id}
              type="button"
              className={`block w-full rounded px-2 py-1 text-left text-xs hover:bg-zinc-800 ${p.project_id === projectId ? 'text-indigo-300' : ''}`}
              onClick={() => {
                setOpen(false);
                if (confirmDiscard()) void loadProject(p.project_id);
              }}
            >
              <div className="truncate">{p.title}</div>
              <div className="text-[10px] text-zinc-500">
                {p.project_id} · {new Date(p.updated_at).toLocaleString()}
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
