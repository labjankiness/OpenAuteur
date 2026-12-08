import { useShowrunnerStore } from '../store/showrunnerStore';
import { useUiStore, type UiMode } from '../store/uiStore';

/** True while the backend is set to mock mode (placeholder media instead of real models). */
export function useMockMode(): boolean {
  return useShowrunnerStore((s) => s.hardware?.settings.mock_mode ?? false);
}

/** Top-bar MOCK badge: impossible to miss while renders are placeholders. Opens the setup check. */
export function MockBadge() {
  const mock = useMockMode();
  const openSetup = useUiStore((s) => s.openSetup);
  if (!mock) return null;
  return (
    <button
      type="button"
      onClick={openSetup}
      data-testid="mock-badge"
      className="rounded bg-amber-500 px-2 py-0.5 text-[11px] font-black tracking-widest text-black hover:bg-amber-400"
      title="Mock mode is on: renders are placeholder colour bars and noise, not real video. Click to check your setup and turn it off."
    >
      MOCK
    </button>
  );
}

const MODES: { id: UiMode; label: string; title: string }[] = [
  { id: 'beginner', label: 'Beginner', title: 'One simple path: describe, pick a platform, make the video' },
  { id: 'pro', label: 'Pro', title: 'Every plan field, per-clip model/seed/steps/CFG, encoder settings' },
];

/** Beginner / Pro switch (remembered in this browser). */
export function ModeToggle() {
  const mode = useUiStore((s) => s.mode);
  const setMode = useUiStore((s) => s.setMode);
  return (
    <div className="flex overflow-hidden rounded border border-zinc-700 text-[11px]" role="group" aria-label="Interface mode">
      {MODES.map((m) => (
        <button
          key={m.id}
          type="button"
          aria-pressed={mode === m.id}
          title={m.title}
          onClick={() => setMode(m.id)}
          className={`px-2 py-0.5 ${mode === m.id ? 'bg-indigo-600 text-white' : 'bg-zinc-900 text-zinc-400 hover:bg-zinc-800'}`}
        >
          {m.label}
        </button>
      ))}
    </div>
  );
}
