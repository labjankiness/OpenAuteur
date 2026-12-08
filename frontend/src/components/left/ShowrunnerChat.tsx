import { useEffect, useRef, useState } from 'react';
import { useShowrunnerStore } from '../../store/showrunnerStore';
import { Button, NumberInput, ProgressBar, inputClass } from '../ui';
import { PlanApprovalCard } from './PlanApprovalCard';

export function ShowrunnerChat() {
  const messages = useShowrunnerStore((s) => s.messages);
  const isGenerating = useShowrunnerStore((s) => s.isGenerating);
  const draftPlan = useShowrunnerStore((s) => s.draftPlan);
  const renderJob = useShowrunnerStore((s) => (s.activeRenderJobId ? s.jobs[s.activeRenderJobId] : undefined));
  const sendConcept = useShowrunnerStore((s) => s.sendConcept);

  const [concept, setConcept] = useState('');
  const [duration, setDuration] = useState(16);
  const [scenes, setScenes] = useState<number | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages.length, draftPlan?.plan_id]);

  const submit = () => {
    if (!concept.trim()) return;
    void sendConcept(concept, { targetDuration: duration, sceneCount: scenes });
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
            {m.content}
          </div>
        ))}
        {isGenerating && <div className="mr-6 animate-pulse rounded-lg bg-zinc-800 px-2.5 py-1.5 text-xs">Drafting plan…</div>}
        <PlanApprovalCard />
        {renderJob && (
          <div className="rounded border border-zinc-800 p-2 text-[11px]">
            <div className="mb-1 flex justify-between text-zinc-400">
              <span>Render {renderJob.job_id}</span>
              <span>{Math.round(renderJob.progress * 100)}%</span>
            </div>
            <ProgressBar value={renderJob.progress} failed={renderJob.status === 'failed'} />
            <div className="mt-1 truncate text-zinc-500" title={renderJob.lastMessage}>
              {renderJob.lastMessage}
            </div>
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      <div className="border-t border-zinc-800 p-2">
        <textarea
          className={`${inputClass} h-16 resize-none`}
          placeholder="Describe your video concept…"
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
          <span>Length</span>
          <div className="w-16 shrink-0">
            <NumberInput value={duration} min={2} max={600} step={1} onChange={(n) => setDuration(Math.max(2, n))} />
          </div>
          <span>s · Scenes</span>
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
          <Button variant="primary" className="ml-auto" disabled={isGenerating || !concept.trim()} onClick={submit}>
            Plan
          </Button>
        </div>
      </div>
    </div>
  );
}
