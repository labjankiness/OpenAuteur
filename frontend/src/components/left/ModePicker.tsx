import { useState } from 'react';
import { MODES, acknowledgeBypass, bypassAcknowledged, type ShowrunnerMode } from '../../lib/showrunnerMode';
import { useShowrunnerStore } from '../../store/showrunnerStore';
import { Button } from '../ui';

/** Chat · Plan · Auto · Bypass segmented control. Bypass asks once before it is first turned on. */
export function ModePicker() {
  const mode = useShowrunnerStore((s) => s.mode);
  const setMode = useShowrunnerStore((s) => s.setMode);
  const [confirmBypass, setConfirmBypass] = useState(false);

  const pick = (id: ShowrunnerMode) => {
    if (id === 'bypass' && !bypassAcknowledged()) {
      setConfirmBypass(true);
      return;
    }
    setConfirmBypass(false);
    setMode(id);
  };

  return (
    <div className="mb-1.5">
      <div role="radiogroup" aria-label="Showrunner mode" className="flex rounded-md bg-zinc-900 p-0.5 text-[11px]">
        {MODES.map((m) => {
          const active = m.id === mode;
          return (
            <button
              key={m.id}
              type="button"
              role="radio"
              aria-checked={active}
              title={m.description}
              onClick={() => pick(m.id)}
              className={`flex-1 rounded px-2 py-0.5 transition-colors ${
                active
                  ? m.id === 'bypass'
                    ? 'bg-amber-600 text-white'
                    : 'bg-indigo-600 text-white'
                  : 'text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200'
              }`}
            >
              {m.label}
            </button>
          );
        })}
      </div>
      {confirmBypass && (
        <div className="mt-1.5 rounded border border-amber-700/60 bg-amber-950/40 p-2 text-[11px] text-amber-100">
          Bypass starts rendering as soon as the plan is drafted, with no chance to review it. Renders can take a
          long time on your GPU. The app goes back to Plan mode when it restarts.
          <div className="mt-1.5 flex gap-2">
            <Button
              variant="primary"
              onClick={() => {
                acknowledgeBypass();
                setConfirmBypass(false);
                setMode('bypass');
              }}
            >
              Turn on Bypass
            </Button>
            <Button variant="ghost" onClick={() => setConfirmBypass(false)}>
              Cancel
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
