import { useEffect, useState } from 'react';
import { Timeline } from './components/bottom/Timeline';
import { PreviewMonitor } from './components/center/PreviewMonitor';
import { LeftPanel } from './components/left/LeftPanel';
import { ClipInspector } from './components/right/ClipInspector';
import { MockBadge, ModeToggle } from './components/ModeBar';
import { NewProjectDialog } from './components/NewProjectDialog';
import { ProjectMenu } from './components/ProjectMenu';
import { SetupGuide } from './components/SetupGuide';
import { UpdateNotice } from './components/UpdateNotice';
import { SettingsModal } from './components/SettingsModal';
import { ShortcutSheet } from './components/ShortcutSheet';
import { Button } from './components/ui';
import { useKeyboardShortcuts } from './hooks/useKeyboardShortcuts';
import { usePlayback } from './hooks/usePlayback';
import { useShowrunnerStore } from './store/showrunnerStore';
import { LAST_PROJECT_KEY, hasUnsavedChanges, useTimelineStore } from './store/timelineStore';
import { useUiStore } from './store/uiStore';

function HardwareBadge({ onClick }: { onClick: () => void }) {
  const hardware = useShowrunnerStore((s) => s.hardware);
  const error = useShowrunnerStore((s) => s.hardwareError);
  const label = error
    ? 'backend offline'
    : hardware
      ? `${hardware.compute.backend.toUpperCase()} · ${hardware.effective_gpu_config.mode}`
      : 'detecting…';
  return (
    <button
      type="button"
      onClick={onClick}
      className={`rounded px-2 py-0.5 text-[11px] ${error ? 'bg-rose-900 text-rose-200' : 'bg-zinc-800 text-zinc-300 hover:bg-zinc-700'}`}
      title="Hardware & settings"
    >
      ● {label}
    </button>
  );
}

export default function App() {
  const title = useTimelineStore((s) => s.timeline.title);
  const loadHardware = useShowrunnerStore((s) => s.loadHardware);
  const resumeJobs = useShowrunnerStore((s) => s.resumeJobs);
  const [settingsOpen, setSettingsOpen] = useState(false);

  usePlayback();
  useKeyboardShortcuts();
  useEffect(() => {
    void loadHardware();
    // First visit: open the setup check so a missing model or mock mode is explained up front.
    if (!useUiStore.getState().firstRunDone) useUiStore.getState().openSetup();
  }, [loadHardware]);
  useEffect(() => {
    // Reopen the last project, then re-attach to any job that was running before a reload.
    const last = localStorage.getItem(LAST_PROJECT_KEY);
    void (async () => {
      if (last) await useTimelineStore.getState().loadProject(last);
      useTimelineStore.setState({ projectError: null }); // a missing last project is not an error
      await resumeJobs();
    })();
  }, [resumeJobs]);
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (hasUnsavedChanges(useTimelineStore.getState())) e.preventDefault();
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, []);

  return (
    <div className="grid h-full grid-cols-[300px_minmax(0,1fr)_280px] grid-rows-[36px_minmax(0,1fr)_300px] bg-zinc-950">
      <header className="col-span-3 flex items-center gap-3 border-b border-zinc-800 px-3">
        <span className="text-sm font-bold tracking-tight">
          Open<span className="text-indigo-400">Auteur</span>
        </span>
        <ProjectMenu />
        <span className="truncate text-xs text-zinc-500">{title}</span>
        <div className="ml-auto flex items-center gap-2">
          <MockBadge />
          <ModeToggle />
          <HardwareBadge onClick={() => setSettingsOpen(true)} />
          <Button variant="ghost" onClick={() => useUiStore.getState().openSetup()} title="Check Ollama, ComfyUI, models and FFmpeg">
            Setup check
          </Button>
          <Button variant="ghost" onClick={() => useTimelineStore.getState().setShortcutsOpen(true)} title="Keyboard shortcuts (?)">
            ?
          </Button>
          <Button variant="ghost" onClick={() => setSettingsOpen(true)}>
            ⚙ Settings
          </Button>
        </div>
      </header>

      <aside className="min-h-0 border-r border-zinc-800">
        <LeftPanel />
      </aside>
      <main className="min-h-0 min-w-0">
        <PreviewMonitor />
      </main>
      <aside className="min-h-0 border-l border-zinc-800">
        <div className="border-b border-zinc-800 px-3 py-1.5 text-[11px] uppercase tracking-wider text-zinc-400">Inspector</div>
        <div className="h-[calc(100%-29px)]">
          <ClipInspector />
        </div>
      </aside>
      <footer className="col-span-3 min-h-0 border-t border-zinc-800">
        <Timeline />
      </footer>

      {settingsOpen && <SettingsModal onClose={() => setSettingsOpen(false)} />}
      <ShortcutSheet />
      <SetupGuide />
      <UpdateNotice />
      <NewProjectDialog />
    </div>
  );
}
