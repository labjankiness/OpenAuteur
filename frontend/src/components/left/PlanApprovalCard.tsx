import { useEffect, useState } from 'react';
import { api } from '../../lib/api';
import { licenceKey, licenceWarning, planForAction, settingsForAction } from '../../lib/licence';
import { AUTO_APPROVE_SECONDS, secondsLeft } from '../../lib/showrunnerMode';
import { PRESET_LABELS } from '../../lib/presets';
import { useShowrunnerStore } from '../../store/showrunnerStore';
import { useIsPro, useUiStore } from '../../store/uiStore';
import type { LicenceAction, LicenceCheck } from '../../types/api';
import type { ProductionPlan, Scene } from '../../types/plan';
import { useMockMode } from '../ModeBar';
import { Button, Field, NumberInput, inputClass } from '../ui';
import { PolishButton, SOURCE_LABEL } from './PolishButton';

/** Plan and Auto: "Length: 5 s · right?" with a box to change it. A new total scales every scene's length
 * (changing it counts as an edit, so it also stops the Auto countdown). Bypass never shows the card. */
function LengthCheck({ plan }: { plan: ProductionPlan }) {
  const total = plan.scenes.reduce((sum, s) => sum + s.duration_sec, 0);
  const setTotal = (n: number) => {
    if (!total || n <= 0) return;
    const factor = n / total;
    useShowrunnerStore.getState().updatePlan({
      scenes: plan.scenes.map((s) => ({ ...s, duration_sec: Math.min(60, Math.max(1, Math.round(s.duration_sec * factor * 10) / 10)) })),
    });
  };
  return (
    <div className="mb-2 flex flex-wrap items-center gap-1.5 rounded border border-sky-800/60 bg-sky-950/30 px-2 py-1 text-[11px] text-sky-100" data-testid="length-check">
      <span>Length:</span>
      <div className="w-14">
        <NumberInput value={Math.round(total)} min={1} max={36000} step={1} onChange={(n) => setTotal(n)} />
      </div>
      <span>s · Is that the length you want?</span>
    </div>
  );
}

/** Auto mode: "Starting in 8 s" with Stop; editing the plan also stops it (the store cancels on edits). */
function AutoCountdown({ length }: { length?: number }) {
  const dueAt = useShowrunnerStore((s) => s.autoApproveAt);
  const cancel = useShowrunnerStore((s) => s.cancelAutoApprove);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (dueAt === null) return;
    const id = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(id);
  }, [dueAt]);
  if (dueAt === null) return null;
  const total = AUTO_APPROVE_SECONDS * 1000;
  const left = secondsLeft(dueAt, now);
  return (
    <div className="mt-2 rounded border border-indigo-700/60 bg-indigo-950/40 p-1.5 text-[11px] text-indigo-100">
      <div className="flex items-center justify-between">
        <span>Auto: starting {length ? `a ${length} s video ` : ''}in {left} s. Edit anything (or the length) to review it first.</span>
        <Button variant="ghost" onClick={cancel}>
          Stop
        </Button>
      </div>
      <div className="mt-1 h-0.5 overflow-hidden rounded bg-indigo-900">
        <div className="h-full bg-indigo-400 transition-[width] duration-200" style={{ width: `${Math.min(100, ((dueAt - now) / total) * 100)}%` }} />
      </div>
    </div>
  );
}

/** Non-commercial models + a monetised platform (YouTube, Shorts, TikTok, Reels): names the models and offers a
 * commercial alternative. Switching anything is the user's click; a plan that is not cleared also stops Auto. */
function LicenceWarning({ plan }: { plan: ProductionPlan }) {
  const [check, setCheck] = useState<LicenceCheck | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);
  const key = licenceKey(plan);
  useEffect(() => {
    let live = true;
    api
      .licenceCheck(plan)
      .then((c) => live && setCheck(c))
      .catch(() => live && setCheck(null)); // backend unreachable: no warning, the approve call will say why
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only what the licence depends on, not every typed character
  }, [key, refresh]);
  const warning = licenceWarning(check);
  const cancelAuto = useShowrunnerStore((s) => s.cancelAutoApprove);
  const warns = warning !== null;
  useEffect(() => {
    if (warns) cancelAuto();
  }, [warns, cancelAuto]);
  if (!warning || !check) return null;

  const apply = async (action: LicenceAction) => {
    setBusy(true);
    setError(null);
    try {
      const newPlan = planForAction(action, plan);
      if (newPlan) useShowrunnerStore.getState().updatePlan({ audio: newPlan.audio });
      const next = settingsForAction(action, await api.getSettings());
      if (next) await api.saveSettings(next);
      setRefresh((n) => n + 1);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mt-2 rounded border border-amber-600 bg-amber-950/70 p-2 text-[11px] text-amber-100" data-testid="plan-licence-warning">
      <b>{warning.headline}</b>
      <ul className="mt-1 list-disc pl-4">
        {warning.models.map((m) => (
          <li key={m}>{m}</li>
        ))}
      </ul>
      {warning.suggestion && <div className="mt-1">{warning.suggestion}</div>}
      <div className="mt-1.5 flex flex-wrap gap-1.5">
        {check.actions.map((a) => (
          <Button key={`${a.kind}:${a.value}:${a.task}`} variant="ghost" disabled={busy} onClick={() => void apply(a)}>
            {a.label}
          </Button>
        ))}
      </div>
      <div className="mt-1 text-amber-300/80">Nothing is switched unless you click. You can still approve as it is for a non-monetised video.</div>
      {error && <div className="mt-1 text-rose-300">{error}</div>}
    </div>
  );
}

/** Comma-separated sound effects, committed on blur so typing a trailing comma works. */
function SfxInput({ scene }: { scene: Scene }) {
  const [text, setText] = useState(scene.sfx.join(', '));
  const commit = () => {
    const sfx = text.split(',').map((x) => x.trim()).filter(Boolean);
    useShowrunnerStore.getState().updateScene(scene.id, { sfx });
    setText(sfx.join(', '));
  };
  return (
    <input
      className={`${inputClass} mb-1`}
      value={text}
      placeholder="Sound effects, comma-separated"
      aria-label="Sound effects"
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
    />
  );
}

/** Every editable field of one scene (always shown in Pro mode; "Edit" unfolds it in Beginner mode). */
function SceneEditor({ scene, pro }: { scene: Scene; pro: boolean }) {
  const { updateScene } = useShowrunnerStore.getState();
  return (
    <>
      <textarea
        className={`${inputClass} mb-1 h-16 resize-y`}
        value={scene.visual_prompt}
        placeholder="What we see"
        aria-label="Visual prompt"
        onChange={(e) => updateScene(scene.id, { visual_prompt: e.target.value })}
      />
      <textarea
        className={`${inputClass} mb-1 h-10 resize-y`}
        value={scene.narration}
        placeholder="What the narrator says (leave empty for no voice)"
        aria-label="Narration"
        onChange={(e) => updateScene(scene.id, { narration: e.target.value })}
      />
      <input
        className={`${inputClass} mb-1`}
        value={scene.camera}
        placeholder="Camera move (e.g. slow dolly in)"
        aria-label="Camera move"
        onChange={(e) => updateScene(scene.id, { camera: e.target.value })}
      />
      {pro && (
        <>
          <input
            className={`${inputClass} mb-1`}
            value={scene.on_screen_text ?? ''}
            placeholder="On-screen title text (optional)"
            aria-label="On-screen text"
            onChange={(e) => updateScene(scene.id, { on_screen_text: e.target.value || null })}
          />
          <SfxInput scene={scene} />
          <div className="flex gap-3 text-[11px]">
            <label className="flex items-center gap-1">
              <input type="checkbox" checked={scene.requires_3d} onChange={(e) => updateScene(scene.id, { requires_3d: e.target.checked })} />
              3D
            </label>
            <label className="flex items-center gap-1">
              <input type="checkbox" checked={scene.requires_sim} onChange={(e) => updateScene(scene.id, { requires_sim: e.target.checked })} />
              Sim
            </label>
          </div>
          {scene.requires_sim && (
            <input
              className={`${inputClass} mt-1`}
              value={scene.sim_notes ?? ''}
              placeholder="Simulation notes (e.g. cloth, rigid-body)"
              onChange={(e) => updateScene(scene.id, { sim_notes: e.target.value || null })}
            />
          )}
        </>
      )}
    </>
  );
}

/** Human-in-the-Loop gate: nothing renders until the user approves. */
export function PlanApprovalCard() {
  const plan = useShowrunnerStore((s) => s.draftPlan);
  const isApproving = useShowrunnerStore((s) => s.isApproving);
  const pro = useIsPro();
  const mock = useMockMode();
  const [editing, setEditing] = useState<Record<string, boolean>>({});
  const [moreOpen, setMoreOpen] = useState(false);
  const { updatePlan, updateScene, removeScene, discardPlan, approvePlan } = useShowrunnerStore.getState();
  if (!plan) return null;

  const total = plan.scenes.reduce((sum, s) => sum + s.duration_sec, 0);
  const preset = plan.platform_preset ?? 'custom';
  const showMore = pro || moreOpen;

  return (
    <div className="rounded-lg border border-indigo-700/60 bg-zinc-900/80 p-3 shadow-lg" data-testid="plan-card">
      <div className="mb-2 flex items-center justify-between">
        <span className="text-[11px] font-semibold uppercase tracking-wider text-indigo-300">{pro ? 'Production Plan' : 'Your video plan'}</span>
        <span className={`rounded px-1.5 py-0.5 text-[10px] ${plan.source === 'mock' ? 'bg-amber-800' : 'bg-emerald-800'}`}>
          {SOURCE_LABEL[plan.source] ?? plan.source} · {preset !== 'custom' ? `${PRESET_LABELS[preset]} · ` : ''}
          {total.toFixed(1)}s
        </span>
      </div>

      <LengthCheck plan={plan} />

      {mock && (
        <div className="mb-2 rounded border border-amber-600 bg-amber-950/70 p-2 text-[11px] text-amber-100" data-testid="plan-mock-warning">
          <b>Mock mode is on:</b> approving makes placeholder colour bars and noise, not real video or voices.{' '}
          <button type="button" className="underline hover:text-white" onClick={() => useUiStore.getState().openSetup()}>
            Check setup
          </button>
        </div>
      )}
      {plan.source === 'mock' && !pro && (
        <div className="mb-2 text-[11px] text-amber-300">Ollama was not reachable, so this plan is a simple template. Edit the scenes below.</div>
      )}

      <Field label="Title">
        <input className={inputClass} value={plan.title} onChange={(e) => updatePlan({ title: e.target.value })} />
      </Field>

      <div className="space-y-2">
        {plan.scenes.map((scene) => {
          const open = pro || editing[scene.id];
          return (
            <div key={scene.id} className="rounded border border-zinc-800 bg-zinc-950/60 p-2">
              <div className="mb-1 flex items-center justify-between text-[11px] text-zinc-400">
                <span className="font-semibold text-zinc-200">
                  Scene {scene.order}{' '}
                  <PolishButton
                    value={scene.visual_prompt}
                    context={plan.concept}
                    onPolished={(p) => updateScene(scene.id, { visual_prompt: p })}
                  />
                </span>
                <div className="flex items-center gap-2">
                  {open ? (
                    <>
                      <div className="w-16">
                        <NumberInput
                          value={scene.duration_sec}
                          min={1}
                          max={60}
                          step={0.5}
                          onChange={(n) => updateScene(scene.id, { duration_sec: Math.min(60, Math.max(1, n)) })}
                        />
                      </div>
                      <span>s</span>
                    </>
                  ) : (
                    <span>{scene.duration_sec.toFixed(scene.duration_sec % 1 ? 1 : 0)} s</span>
                  )}
                  {!pro && (
                    <button
                      type="button"
                      className="text-indigo-300 hover:text-indigo-200"
                      onClick={() => setEditing((e) => ({ ...e, [scene.id]: !e[scene.id] }))}
                    >
                      {open ? 'Done' : 'Edit'}
                    </button>
                  )}
                  <button
                    type="button"
                    className="text-zinc-500 hover:text-rose-400 disabled:opacity-30"
                    disabled={plan.scenes.length <= 1}
                    onClick={() => removeScene(scene.id)}
                    title="Remove scene"
                  >
                    ✕
                  </button>
                </div>
              </div>
              {open ? (
                <SceneEditor scene={scene} pro={pro} />
              ) : (
                <div className="space-y-0.5 text-[11px]" data-testid="scene-summary">
                  <div>
                    <span className="text-zinc-500">Shows: </span>
                    <span className="text-zinc-200">{scene.visual_prompt || '—'}</span>
                  </div>
                  <div>
                    <span className="text-zinc-500">Says: </span>
                    <span className="text-zinc-200">{scene.narration ? `“${scene.narration}”` : '(no voice)'}</span>
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>

      {!pro && (
        <button type="button" className="mt-2 text-[11px] text-indigo-300 hover:text-indigo-200" onClick={() => setMoreOpen((o) => !o)}>
          {moreOpen ? '▾ Fewer options' : '▸ Music, captions and thumbnail'}
        </button>
      )}
      {showMore && (
        <div className="mt-2">
          <Field label="Music">
            <input
              className={inputClass}
              value={plan.audio.music_prompt}
              placeholder="Describe the background music (empty = none)"
              onChange={(e) => updatePlan({ audio: { ...plan.audio, music_prompt: e.target.value } })}
            />
          </Field>
          {pro && (
            <Field label="Voice (Kokoro voice id)">
              <input className={inputClass} value={plan.audio.voice} onChange={(e) => updatePlan({ audio: { ...plan.audio, voice: e.target.value } })} />
            </Field>
          )}
          <label className="mb-2 flex items-center gap-1 text-[11px]">
            <input
              type="checkbox"
              checked={plan.audio.generate_captions}
              onChange={(e) => updatePlan({ audio: { ...plan.audio, generate_captions: e.target.checked } })}
            />
            Captions
          </label>
          <Field label="Thumbnail">
            <input className={inputClass} value={plan.thumbnail.prompt} onChange={(e) => updatePlan({ thumbnail: { prompt: e.target.value } })} />
          </Field>
        </div>
      )}

      {!mock && <LicenceWarning plan={plan} />}
      <AutoCountdown length={Math.round(total)} />
      <div className="mt-2 flex gap-2">
        <Button variant="primary" className="flex-1 py-1.5" disabled={isApproving} onClick={() => void approvePlan()}>
          {isApproving ? 'Approving…' : pro ? 'Approve & Render' : mock ? 'Approve & make placeholder video' : 'Approve & make video'}
        </Button>
        <Button variant="ghost" onClick={discardPlan}>
          Discard
        </Button>
      </div>
    </div>
  );
}
