import { SHORTCUT_GROUPS } from '../lib/shortcuts';
import { useTimelineStore } from '../store/timelineStore';

/** "?" sheet: every keyboard shortcut and mouse gesture (from `lib/shortcuts.ts`). Esc, "?" or a click outside closes it. */
export function ShortcutSheet() {
  const open = useTimelineStore((s) => s.shortcutsOpen);
  if (!open) return null;
  const close = () => useTimelineStore.getState().setShortcutsOpen(false);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={close}>
      <div
        role="dialog"
        aria-label="Keyboard shortcuts"
        className="max-h-[85vh] w-[760px] max-w-[95vw] overflow-auto rounded-lg border border-zinc-700 bg-zinc-900 p-4 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-zinc-100">Keyboard shortcuts</h2>
          <button type="button" onClick={close} className="rounded px-2 py-0.5 text-xs text-zinc-400 hover:bg-zinc-800" aria-label="Close">
            Esc ✕
          </button>
        </div>
        <div className="columns-2 gap-6">
          {SHORTCUT_GROUPS.map((group) => (
            <section key={group.title} className="mb-4 break-inside-avoid">
              <h3 className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-indigo-300">{group.title}</h3>
              <table className="w-full text-[11px]">
                <tbody>
                  {group.items.map((item) => (
                    <tr key={item.action} className="border-b border-zinc-800/60 align-top">
                      <td className="whitespace-nowrap py-1 pr-3">
                        {item.keys.map((k, i) => (
                          <span key={k}>
                            {i > 0 && <span className="text-zinc-600"> / </span>}
                            <kbd className="rounded border border-zinc-600 bg-zinc-800 px-1 font-mono text-[10px] text-zinc-100">{k}</kbd>
                          </span>
                        ))}
                      </td>
                      <td className="py-1 text-zinc-300">{item.action}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          ))}
        </div>
        <p className="text-[10px] text-zinc-500">On macOS, Cmd works wherever Ctrl is listed.</p>
      </div>
    </div>
  );
}
