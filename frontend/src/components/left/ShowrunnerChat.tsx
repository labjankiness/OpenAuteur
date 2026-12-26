import { useEffect, useRef, useState } from 'react';
import { PLATFORM_PRESETS, PRESET_LABELS } from '../../lib/presets';
import { useShowrunnerStore } from '../../store/showrunnerStore';
import { useTimelineStore } from '../../store/timelineStore';
import { useIsPro } from '../../store/uiStore';
import type { PlatformPreset } from '../../types/timeline';
import { Button, NumberInput, ProgressBar, inputClass } from '../ui';
import { appendTranscript } from '../../lib/voice';
import { etaText } from '../../lib/jobMessages';
import { formatLength, lengthFromText } from '../../lib/lengthFromText';
import { platformFromText } from '../../lib/platformFromText';
import { presetById } from '../../lib/presets';

/** Longest video a plan can ask for (backend PlanRequest.target_duration_sec). */
const MAX_LENGTH_SEC = 36_000; // 10 hours: the user's own hardware decides
/** One plan holds at most 40 scenes of up to 60 s (backend MAX_PLAN_SCENES). */
const MAX_PLAN_SEC = 40 * 60;
import { placeholder, sendLabel, splitBold } from '../../lib/showrunnerMode';
import { ModePicker } from './ModePicker';
import { PlanApprovalCard } from './PlanApprovalCard';
import { VoiceButton } from './VoiceButton';

/** Chat replies from LLMs use **bold**; show it as bold instead of raw asterisks (no HTML is ever injected). */
function RichText({ text }: { text: string }) {
  return (
    <>
      {splitBold(text).map((part, i) => (part.bold ? <strong key={i}>{part.text}</strong> : <span key={i}>{part.text}</span>))}
    </>
  );
}

const MODE_TITLES = {
  chat: 'Send to the Showrunner (nothing renders in Chat mode)',
  plan: 'Draft a plan you can check, then approve it',
  auto: 'Draft a plan; it starts after a countdown you can stop',
  bypass: 'Draft a plan and start rendering right away',
} as const;

export function ShowrunnerChat() {
  const messages = useShowrunnerStore((s) => s.messages);
  const isGenerating = useShowrunnerStore((s) => s.isGenerating);
  const draftPlan = useShowrunnerStore((s) => s.draftPlan);
  const renderJob = useShowrunnerStore((s) => (s.activeRenderJobId ? s.jobs[s.activeRenderJobId] : undefined));
  const sendConcept = useShowrunnerStore((s) => s.sendConcept);
  const sendChat = useShowrunnerStore((s) => s.sendChat);
  const isChatting = useShowrunnerStore((s) => s.isChatting);
  const mode = useShowrunnerStore((s) => s.mode);
  const busy = isGenerating || isChatting;

  const pro = useIsPro();
  const preset = useTimelineStore((s) => s.timeline.platform_preset);
  const target = useTimelineStore((s) => s.timeline.target_duration_sec);
  const maxDuration = useTimelineStore((s) => s.timeline.export_settings.max_duration_sec);
  const setPlatformPreset = useTimelineStore((s) => s.setPlatformPreset);

  const [concept, setConcept] = useState('');
  const [duration, setDuration] = useState(target ?? 16);
  // The box was changed by hand while this message was being written: it wins over a length in the text.
  const [boxTouched, setBoxTouched] = useState(false);
  const asked = mode === 'chat' ? null : lengthFromText(concept);
  const spoken = asked == null ? null : Math.min(asked, MAX_LENGTH_SEC);
  // A platform named in the message ("a YouTube Short") sets "Made for" when none is picked yet (Custom).
  const named = mode === 'chat' ? null : platformFromText(concept);
  const autoPlatform = named && preset === 'custom' ? named : null;
  const platformTarget = autoPlatform ? presetById(autoPlatform)?.target_duration_sec ?? null : null;
  const length = spoken != null && !boxTouched ? spoken : !boxTouched && platformTarget ? platformTarget : duration;
  const [scenes, setScenes] = useState<number | null>(null);
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  // A new platform (or project) brings its own target length.
  useEffect(() => {
    if (target) setDuration(target);
  }, [target, preset]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages.length, draftPlan?.plan_id]);

  const submit = () => {
    if (!concept.trim() || busy) return;
    if (mode === 'chat') void sendChat(concept);
    else {
      if (autoPlatform) setPlatformPreset(autoPlatform);
      void sendConcept(concept, { targetDuration: length, sceneCount: pro ? scenes : null });
    }
    if (length !== duration) setDuration(length);
    setBoxTouched(false);
    setConcept('');
  };

  return (
    <div className="flex h-full flex-col">
      <div className="flex-1 space-y-2 overflow-y-auto p-3">
        {messages.map((m) => (
          <div
            key={m.id}
            className={`whitespace-pre-wrap rounded-lg px-2.5 py-1.5 text-xs ${
              m.role === 'user'
                ? 'ml-6 bg-indigo-700/70'
                : m.role === 'system'
                  ? 'border border-rose-800 bg-rose-950/50 text-rose-200'
                  : 'mr-6 bg-zinc-800'
            }`}
          >
            <RichText text={m.content} />
            {m.note && <div className="mt-0.5 text-[10px] text-amber-300/80">{m.note}</div>}
          </div>
        ))}
        {busy && (
          <div className="mr-6 animate-pulse rounded-lg bg-zinc-800 px-2.5 py-1.5 text-xs">
            {isChatting ? 'Thinking…' : 'Drafting plan…'}
          </div>
        )}
        <PlanApprovalCard />
        {renderJob && (
          <div className="rounded border border-zinc-800 p-2 text-[11px]">
            <div className="mb-1 flex justify-between text-zinc-400">
              <span>Render {renderJob.job_id}</span>
              <span>
                {Math.round(renderJob.progress * 100)}%
                {renderJob.status === 'running' && etaText(renderJob.etaSec, renderJob.etaGuess)
                  ? ` · ${etaText(renderJob.etaSec, renderJob.etaGuess)}`
                  : ''}
              </span>
            </div>
            <ProgressBar value={renderJob.progress} failed={renderJob.status === 'failed' || !!renderJob.failedCount} />
            {(renderJob.notices ?? []).map((n) => (
              <div key={n} className="mt-1 text-amber-300" data-testid="render-notice">
                {n}
              </div>
            ))}
            {!!renderJob.failedCount && (
              <div className="mt-1 text-rose-400" data-testid="render-failures">
                {renderJob.stoppedMessage
                  ? renderJob.stoppedMessage
                  : `${renderJob.failedCount} clip${renderJob.failedCount === 1 ? '' : 's'} failed${renderJob.status === 'running' ? ' so far' : ''}. Red clips on the timeline show which.`}
              </div>
            )}
            <div className="mt-1 truncate text-zinc-500" title={renderJob.lastMessage}>
              {renderJob.lastMessage}
            </div>
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      <div className="border-t border-zinc-800 p-2">
        <ModePicker />
        <textarea
          className={`${inputClass} h-16 resize-none`}
          placeholder={placeholder(mode)}
          value={concept}
          onChange={(e) => setConcept(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              submit();
            }
          }}
        />
        <div className="mt-1 flex flex-wrap items-center gap-2 whitespace-nowrap text-[11px] text-zinc-400">
          <select
            className={`${inputClass} w-auto shrink-0`}
            value={preset}
            aria-label="Platform"
            title="Where the video will be posted: sets the frame, captions and export settings"
            onChange={(e) => setPlatformPreset(e.target.value as PlatformPreset)}
          >
            {PLATFORM_PRESETS.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
            <option value="custom">{PRESET_LABELS.custom}</option>
          </select>
          <div className="w-14 shrink-0">
            <NumberInput
              value={length}
              min={2}
              max={MAX_LENGTH_SEC}
              step={1}
              onChange={(n) => {
                setDuration(Math.max(2, n));
                setBoxTouched(true);
              }}
            />
          </div>
          <span>s</span>
          {pro && (
            <>
              <span>· Scenes</span>
              <div className="w-16 shrink-0">
                <select
                  className={inputClass}
                  value={scenes ?? ''}
                  onChange={(e) => setScenes(e.target.value ? Number(e.target.value) : null)}
                >
                  <option value="">auto</option>
                  {[1, 2, 3, 4, 5, 6, 8, 10].map((n) => (
                    <option key={n} value={n}>
                      {n}
                    </option>
                  ))}
                </select>
              </div>
            </>
          )}
          <div className="ml-auto flex items-center gap-1.5">
            <VoiceButton
              disabled={busy}
              onText={(text) => setConcept((c) => appendTranscript(c, text))}
              onError={setVoiceError}
            />
            <Button
              variant="primary"
              disabled={busy || !concept.trim()}
              onClick={submit}
              title={MODE_TITLES[mode]}
              className={mode === 'bypass' ? '!bg-amber-600 hover:!bg-amber-500' : undefined}
            >
              {sendLabel(mode, pro)}
            </Button>
          </div>
        </div>
        {voiceError && <div className="mt-1 text-[11px] text-amber-400">{voiceError}</div>}
        {autoPlatform && (
          <div className="mt-1 text-[11px] text-sky-300" data-testid="platform-from-text">
            {PRESET_LABELS[autoPlatform]} ({presetById(autoPlatform)?.aspect_ratio}), from your message.
          </div>
        )}
        {named && preset !== 'custom' && named !== preset && (
          <div className="mt-1 text-[11px] text-amber-400" data-testid="platform-mismatch">
            Your message says {PRESET_LABELS[named]}; Made for is {PRESET_LABELS[preset]}.{' '}
            <button type="button" className="underline" onClick={() => setPlatformPreset(named)}>
              Use {PRESET_LABELS[named]}
            </button>
          </div>
        )}
        {spoken != null && !boxTouched && spoken !== duration && (
          <div className="mt-1 text-[11px] text-sky-300" data-testid="length-from-text">
            {asked != null && asked > MAX_LENGTH_SEC
              ? `Your message asks for ${formatLength(asked)}; the longest video is ${formatLength(MAX_LENGTH_SEC)}, so it is set to that.`
              : `${formatLength(spoken)}, from your message.`}
          </div>
        )}
        {spoken != null && boxTouched && spoken !== duration && (
          <div className="mt-1 text-[11px] text-amber-400" data-testid="length-mismatch">
            Your message says {formatLength(spoken)}; the box ({duration} s) will be used.{' '}
            <button type="button" className="underline" onClick={() => setBoxTouched(false)}>
              Use {formatLength(spoken)}
            </button>
          </div>
        )}
        {length > MAX_PLAN_SEC && (
          <div className="mt-1 text-[11px] text-amber-400" data-testid="length-long">
            {formatLength(length)} is a very long render on most machines. One plan holds up to {formatLength(MAX_PLAN_SEC)} today
            (40 scenes of up to 60 s); planning longer videos in parts is coming.
          </div>
        )}
        {maxDuration !== null && length > maxDuration && (
          <div className="mt-1 text-[11px] text-amber-400">
            {PRESET_LABELS[preset]} allows at most {maxDuration} s.
          </div>
        )}
      </div>
    </div>
  );
}
