import { MAX_TRANSITION_SEC, MIN_TRANSITION_SEC, TRACK_LABELS, findClip, transformAt, upsertKeyframe } from '../../lib/timelineOps';
import { useShowrunnerStore } from '../../store/showrunnerStore';
import { useTimelineStore } from '../../store/timelineStore';
import { useIsPro } from '../../store/uiStore';
import {
  AI_CLIP_TYPES,
  AUDIO_TRACKS,
  EASINGS,
  TRANSITIONS,
  VISUAL_TRACKS,
  type Easing,
  type Keyframe,
  type Transition,
} from '../../types/timeline';
import { Button, Field, NumberInput, Section, StatusBadge, inputClass } from '../ui';
import { GenOverridesSection, PlatformSection } from './PlatformPanels';

function ProjectInfo() {
  const timeline = useTimelineStore((s) => s.timeline);
  const hardware = useShowrunnerStore((s) => s.hardware);
  const setTitle = useTimelineStore((s) => s.setTitle);
  const pro = useIsPro();
  return (
    <div className="h-full overflow-y-auto">
      <Section title="Project">
        <Field label="Title">
          <input className={inputClass} value={timeline.title} onChange={(e) => setTitle(e.target.value)} />
        </Field>
        <div className="text-[11px] text-zinc-400">
          {timeline.aspect_ratio} · {timeline.fps} fps · GPU mode {timeline.gpu_config.mode}
        </div>
      </Section>
      <PlatformSection />
      {pro && hardware && (
        <Section title="Compute">
          <div className="space-y-0.5 text-[11px] text-zinc-400">
            <div>
              {hardware.platform.system} · backend <b className="text-zinc-200">{hardware.compute.backend}</b> · mode{' '}
              <b className="text-zinc-200">{hardware.effective_gpu_config.mode}</b>
            </div>
            <div>Visual → {hardware.effective_gpu_config.primary_visual_device}</div>
            <div>Audio/LLM → {hardware.effective_gpu_config.secondary_audio_llm_device}</div>
            <div>Encoder → {hardware.encoders.preferred}</div>
          </div>
        </Section>
      )}
      <div className="p-3 text-[11px] text-zinc-500">Select a clip on the timeline to inspect it.</div>
    </div>
  );
}

export function ClipInspector() {
  const timeline = useTimelineStore((s) => s.timeline);
  const selectedId = useTimelineStore((s) => s.selectedClipId);
  const selectionCount = useTimelineStore((s) => s.selectedClipIds.length);
  const playhead = useTimelineStore((s) => s.playhead);
  const { updateClip, extendClip, deleteClip, setPlayhead } = useTimelineStore.getState();
  const regenerateClip = useShowrunnerStore((s) => s.regenerateClip);
  const pro = useIsPro();

  const hit = selectedId ? findClip(timeline, selectedId) : null;
  if (!hit) return <ProjectInfo />;

  const { clip, track } = hit;
  const locked = timeline.track_state[track]?.locked ?? false;
  const isAi = AI_CLIP_TYPES.includes(clip.type);
  const isVisual = VISUAL_TRACKS.includes(track);
  const hasAudio = AUDIO_TRACKS.includes(track) || clip.type === 'media_video' || clip.type === 'ai_video';
  const hasText = clip.type === 'text' || clip.type === 'caption' || clip.type === 'tts';
  const busy = clip.status === 'queued' || clip.status === 'generating';
  const localTime = playhead - clip.start_sec;
  const playheadInside = localTime >= 0 && localTime <= clip.duration_sec;

  const setKeyframes = (keyframes: Keyframe[]) => updateClip(clip.id, { keyframes });

  return (
    <div className="h-full overflow-y-auto">
      <Section title="Clip" actions={<StatusBadge status={clip.status} />}>
        <div className="mb-2 text-[11px] text-zinc-400">
          <span className="font-mono text-zinc-200">{clip.id}</span> · {clip.type} · {TRACK_LABELS[track]}
          {locked && <span className="ml-1 text-amber-400">(locked)</span>}
          {selectionCount > 1 && (
            <div className="mt-1 text-sky-300">
              {selectionCount} clips selected · Del deletes all · Shift+Del ripple-deletes · Ctrl+C copies
            </div>
          )}
        </div>
        <fieldset disabled={locked} className="contents">
          <div className="grid grid-cols-2 gap-2">
            <Field label="Start (s)">
              <NumberInput value={clip.start_sec} min={0} onChange={(n) => updateClip(clip.id, { start_sec: Math.max(0, n) })} />
            </Field>
            <Field label="Duration (s)">
              <NumberInput
                value={clip.duration_sec}
                min={0.1}
                onChange={(n) => updateClip(clip.id, { duration_sec: Math.max(0.1, n) })}
              />
            </Field>
          </div>
          {(isAi || clip.prompt) && (
            <Field label={isAi ? 'Prompt' : 'Source'}>
              <textarea
                className={`${inputClass} h-20 resize-y`}
                value={clip.prompt}
                onChange={(e) => updateClip(clip.id, { prompt: e.target.value })}
              />
            </Field>
          )}
          {hasText && (
            <Field label={clip.type === 'tts' ? 'Narration text' : 'Text'}>
              <textarea
                className={`${inputClass} h-14 resize-y`}
                value={clip.text ?? ''}
                onChange={(e) => updateClip(clip.id, { text: e.target.value })}
              />
            </Field>
          )}
          {clip.type === 'ai_video' && (
            <div className="mb-2 flex gap-3 text-[11px]">
              <label className="flex items-center gap-1">
                <input type="checkbox" checked={clip.requires_3d} onChange={(e) => updateClip(clip.id, { requires_3d: e.target.checked })} />
                3D pass
              </label>
              <label className="flex items-center gap-1">
                <input type="checkbox" checked={clip.requires_sim} onChange={(e) => updateClip(clip.id, { requires_sim: e.target.checked })} />
                Simulation
              </label>
            </div>
          )}
          <div className="flex flex-wrap gap-1">
            {isAi && (
              <Button variant="primary" disabled={busy} onClick={() => void regenerateClip(clip.id)}>
                {busy ? 'Generating…' : '↻ Regenerate Clip'}
              </Button>
            )}
            <Button onClick={() => extendClip(clip.id, 3)}>Extend +3s</Button>
            <Button variant="danger" onClick={() => deleteClip(clip.id)}>
              Delete
            </Button>
          </div>
        </fieldset>
      </Section>

      {hasAudio && (
        <Section title="Audio">
          <Field label={`Volume ${clip.volume_db > 0 ? '+' : ''}${clip.volume_db.toFixed(1)} dB`}>
            <input
              type="range"
              min={-60}
              max={12}
              step={0.5}
              disabled={locked}
              value={clip.volume_db}
              onChange={(e) => updateClip(clip.id, { volume_db: parseFloat(e.target.value) }, false)}
              onPointerDown={() => useTimelineStore.getState().checkpoint()}
              className="w-full accent-indigo-500"
            />
          </Field>
        </Section>
      )}

      {isVisual && (
        <Section title="Transition In">
          <select
            className={inputClass}
            disabled={locked}
            value={clip.transition_in}
            onChange={(e) => updateClip(clip.id, { transition_in: e.target.value as Transition })}
          >
            {TRANSITIONS.map((t) => (
              <option key={t} value={t}>
                {t.replace('_', ' ')}
              </option>
            ))}
          </select>
          {clip.transition_in !== 'none' && (
            <Field label={`Length (s) · ${MIN_TRANSITION_SEC}-${MAX_TRANSITION_SEC}`}>
              <NumberInput
                value={clip.transition_duration_sec}
                step={0.1}
                min={MIN_TRANSITION_SEC}
                max={MAX_TRANSITION_SEC}
                disabled={locked}
                onChange={(n) => useTimelineStore.getState().setTransitionDuration(clip.id, n)}
              />
            </Field>
          )}
        </Section>
      )}

      {pro && (clip.type === 'ai_video' || clip.type === 'ai_image') && <GenOverridesSection clip={clip} locked={locked} />}

      {isVisual && pro && (
        <Section
          title="Keyframes"
          actions={
            <Button
              disabled={locked || !playheadInside}
              title={playheadInside ? 'Capture transform at playhead' : 'Move the playhead inside this clip'}
              onClick={() => setKeyframes(upsertKeyframe(clip, localTime, transformAt(clip, localTime)))}
            >
              + At playhead
            </Button>
          }
        >
          {clip.keyframes.length === 0 && (
            <div className="text-[11px] text-zinc-500">No keyframes — static transform from the Preview controls is used.</div>
          )}
          <div className="space-y-1">
            {clip.keyframes.map((k, i) => {
              const patch = (p: Partial<Keyframe>) =>
                setKeyframes(clip.keyframes.map((x, j) => (j === i ? { ...x, ...p } : x)).sort((a, b) => a.time_sec - b.time_sec));
              return (
                <div key={`${k.time_sec}-${i}`} className="rounded border border-zinc-800 p-1.5">
                  <div className="mb-1 flex items-center gap-1 text-[11px]">
                    <button
                      type="button"
                      className="font-mono text-indigo-300 hover:underline"
                      onClick={() => setPlayhead(clip.start_sec + k.time_sec)}
                    >
                      @{k.time_sec.toFixed(2)}s
                    </button>
                    <select
                      className={`${inputClass} ml-auto w-24`}
                      disabled={locked}
                      value={k.easing}
                      onChange={(e) => patch({ easing: e.target.value as Easing })}
                    >
                      {EASINGS.map((e) => (
                        <option key={e} value={e}>
                          {e}
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      disabled={locked}
                      className="px-1 text-zinc-500 hover:text-rose-400"
                      onClick={() => setKeyframes(clip.keyframes.filter((_, j) => j !== i))}
                    >
                      ✕
                    </button>
                  </div>
                  <div className="grid grid-cols-4 gap-1 text-[10px] text-zinc-500">
                    {(['x', 'y', 'scale', 'rotation'] as const).map((key) => (
                      <label key={key}>
                        {key}
                        <NumberInput
                          value={k[key]}
                          step={key === 'scale' ? 0.05 : 1}
                          disabled={locked}
                          onChange={(n) => {
                            const p: Partial<Keyframe> = {};
                            p[key] = n;
                            patch(p);
                          }}
                        />
                      </label>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        </Section>
      )}
    </div>
  );
}
