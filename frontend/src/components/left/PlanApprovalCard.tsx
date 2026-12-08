import { useShowrunnerStore } from '../../store/showrunnerStore';
import { Button, Field, NumberInput, inputClass } from '../ui';
import { PolishButton, SOURCE_LABEL } from './PolishButton';

/** Human-in-the-Loop gate: nothing renders until the user clicks "Approve & Render". */
export function PlanApprovalCard() {
  const plan = useShowrunnerStore((s) => s.draftPlan);
  const isApproving = useShowrunnerStore((s) => s.isApproving);
  const { updatePlan, updateScene, removeScene, discardPlan, approvePlan } = useShowrunnerStore.getState();
  if (!plan) return null;

  const total = plan.scenes.reduce((sum, s) => sum + s.duration_sec, 0);

  return (
    <div className="rounded-lg border border-indigo-700/60 bg-zinc-900/80 p-3 shadow-lg">
      <div className="mb-2 flex items-center justify-between">
        <span className="text-[11px] font-semibold uppercase tracking-wider text-indigo-300">Production Plan</span>
        <span className={`rounded px-1.5 py-0.5 text-[10px] ${plan.source === 'mock' ? 'bg-amber-800' : 'bg-emerald-800'}`}>
          {SOURCE_LABEL[plan.source] ?? plan.source} · {total.toFixed(1)}s
        </span>
      </div>

      <Field label="Title">
        <input className={inputClass} value={plan.title} onChange={(e) => updatePlan({ title: e.target.value })} />
      </Field>

      <div className="space-y-2">
        {plan.scenes.map((scene) => (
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
            <textarea
              className={`${inputClass} mb-1 h-16 resize-y`}
              value={scene.visual_prompt}
              placeholder="Visual prompt"
              onChange={(e) => updateScene(scene.id, { visual_prompt: e.target.value })}
            />
            <input
              className={`${inputClass} mb-1`}
              value={scene.camera}
              placeholder="Camera move"
              onChange={(e) => updateScene(scene.id, { camera: e.target.value })}
            />
            <textarea
              className={`${inputClass} mb-1 h-10 resize-y`}
              value={scene.narration}
              placeholder="Narration (voiceover)"
              onChange={(e) => updateScene(scene.id, { narration: e.target.value })}
            />
            <div className="flex gap-3 text-[11px]">
              <label className="flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={scene.requires_3d}
                  onChange={(e) => updateScene(scene.id, { requires_3d: e.target.checked })}
                />
                3D
              </label>
              <label className="flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={scene.requires_sim}
                  onChange={(e) => updateScene(scene.id, { requires_sim: e.target.checked })}
                />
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
          </div>
        ))}
      </div>

      <div className="mt-2">
        <Field label="Music prompt">
          <input
            className={inputClass}
            value={plan.audio.music_prompt}
            onChange={(e) => updatePlan({ audio: { ...plan.audio, music_prompt: e.target.value } })}
          />
        </Field>
        <label className="mb-2 flex items-center gap-1 text-[11px]">
          <input
            type="checkbox"
            checked={plan.audio.generate_captions}
            onChange={(e) => updatePlan({ audio: { ...plan.audio, generate_captions: e.target.checked } })}
          />
          Generate captions
        </label>
        <Field label="Thumbnail prompt">
          <input
            className={inputClass}
            value={plan.thumbnail.prompt}
            onChange={(e) => updatePlan({ thumbnail: { prompt: e.target.value } })}
          />
        </Field>
      </div>

      <div className="mt-2 flex gap-2">
        <Button variant="primary" className="flex-1 py-1.5" disabled={isApproving} onClick={() => void approvePlan()}>
          {isApproving ? 'Approving…' : 'Approve & Render'}
        </Button>
        <Button variant="ghost" onClick={discardPlan}>
          Discard
        </Button>
      </div>
    </div>
  );
}
