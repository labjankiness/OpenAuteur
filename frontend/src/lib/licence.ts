import type { AppSettings, LicenceAction, LicenceCheck, LicenceOffence, ModelTask } from '../types/api';
import type { ProductionPlan } from '../types/plan';

const TASK_NAMES: Partial<Record<ModelTask, string>> = {
  video: 'video',
  image: 'image',
  tts: 'voice',
  music: 'music',
  sfx: 'sound effects',
  upscale: 'upscaler',
};

/** "Wan 2.1 T2V 1.3B (CausVid LoRA, CC BY-NC-SA 4.0 (CausVid LoRA))" style label for one offending model. */
export function offenceLabel(o: LicenceOffence): string {
  const what = TASK_NAMES[o.task] ?? o.task;
  return o.part ? `${o.name} (${what}: ${o.part}, ${o.licence})` : `${o.name} (${what}, ${o.licence})`;
}

/** The warning shown on the approval card, or null when nothing needs saying. Names every offending model. */
export function licenceWarning(check: LicenceCheck | null): { headline: string; models: string[]; suggestion: string | null } | null {
  if (!check || !check.warn || check.offending.length === 0) return null;
  const models = check.offending.map(offenceLabel);
  const video = check.offending.find((o) => o.task === 'video');
  const alts = video?.alternatives.slice(0, 2) ?? [];
  const altText = alts.map((a) => `${a.name} (${a.commercial === 'yes' ? 'commercial use allowed' : (a.note ?? a.licence)})`);
  let suggestion: string | null = null;
  if (video?.via_preset === 'fast') {
    suggestion = 'The quality preset uses only the commercially licensed Wan weights (slower).';
    if (altText.length) suggestion += ` For a faster commercial option try ${altText.join(' or ')}.`;
  } else if (altText.length) {
    suggestion = `A commercially licensed alternative: ${altText.join(' or ')}.`;
  }
  return {
    headline: 'Not cleared for monetised videos: this plan uses non-commercial models.',
    models,
    suggestion,
  };
}

/** Settings after the user clicks one offered action (video preset or model choice); null for actions that
 * change the plan instead (clear_music). The caller saves the result with PUT /api/settings. */
export function settingsForAction(action: LicenceAction, settings: AppSettings): AppSettings | null {
  if (action.kind === 'video_preset') return { ...settings, video_preset: action.value as 'fast' | 'quality' };
  if (action.kind === 'model_choice') return { ...settings, model_choices: { ...(settings.model_choices ?? {}), [action.task]: action.value } };
  return null;
}

/** The plan after "Render without music" (the other actions leave the plan alone). */
export function planForAction(action: LicenceAction, plan: ProductionPlan): ProductionPlan | null {
  return action.kind === 'clear_music' ? { ...plan, audio: { ...plan.audio, music_prompt: '' } } : null;
}

/** What the licence check depends on in a plan: re-ask the backend only when this changes. */
export function licenceKey(plan: ProductionPlan): string {
  return JSON.stringify([
    plan.platform_preset ?? 'custom',
    plan.audio.music_prompt.trim() !== '',
    plan.scenes.some((s) => s.narration.trim() !== ''),
    plan.scenes.some((s) => s.sfx.length > 0),
  ]);
}
