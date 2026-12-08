import { create } from 'zustand';

/** Beginner (default): one simple path, advanced fields folded away. Pro: every field and override. */
export type UiMode = 'beginner' | 'pro';

export const UI_MODE_KEY = 'openauteur.uiMode';
export const FIRST_RUN_KEY = 'openauteur.firstRunDone';

function readMode(): UiMode {
  try {
    return localStorage.getItem(UI_MODE_KEY) === 'pro' ? 'pro' : 'beginner';
  } catch {
    return 'beginner';
  }
}

function readFirstRunDone(): boolean {
  try {
    return localStorage.getItem(FIRST_RUN_KEY) === '1';
  } catch {
    return false;
  }
}

interface UiStore {
  mode: UiMode;
  setMode: (mode: UiMode) => void;
  /** First-run / setup guide modal. */
  setupOpen: boolean;
  firstRunDone: boolean;
  openSetup: () => void;
  /** Close the guide; it no longer opens by itself on later visits. */
  closeSetup: () => void;
  /** "New project" platform picker. */
  newProjectOpen: boolean;
  setNewProjectOpen: (open: boolean) => void;
}

export const useUiStore = create<UiStore>((set) => ({
  mode: readMode(),
  setMode: (mode) => {
    localStorage.setItem(UI_MODE_KEY, mode);
    set({ mode });
  },
  setupOpen: false,
  firstRunDone: readFirstRunDone(),
  openSetup: () => set({ setupOpen: true }),
  closeSetup: () => {
    localStorage.setItem(FIRST_RUN_KEY, '1');
    set({ setupOpen: false, firstRunDone: true });
  },
  newProjectOpen: false,
  setNewProjectOpen: (open) => set({ newProjectOpen: open }),
}));

export const useIsPro = () => useUiStore((s) => s.mode === 'pro');
