import type { ButtonHTMLAttributes, ReactNode } from 'react';
import type { ClipStatus } from '../types/timeline';

type Variant = 'primary' | 'ghost' | 'danger' | 'subtle';

const VARIANTS: Record<Variant, string> = {
  primary: 'bg-indigo-600 hover:bg-indigo-500 text-white disabled:bg-indigo-900 disabled:text-indigo-300',
  ghost: 'bg-transparent hover:bg-zinc-800 text-zinc-200 disabled:text-zinc-600',
  danger: 'bg-rose-700 hover:bg-rose-600 text-white disabled:bg-rose-950',
  subtle: 'bg-zinc-800 hover:bg-zinc-700 text-zinc-100 disabled:text-zinc-500',
};

export function Button({
  variant = 'subtle',
  className = '',
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button
      type="button"
      className={`inline-flex items-center justify-center gap-1 rounded px-2 py-1 text-xs font-medium transition-colors disabled:cursor-not-allowed ${VARIANTS[variant]} ${className}`}
      {...props}
    />
  );
}

export function ToggleButton({
  active,
  activeClass = 'bg-indigo-600 text-white',
  className = '',
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { active: boolean; activeClass?: string }) {
  return (
    <button
      type="button"
      aria-pressed={active}
      className={`rounded px-1.5 py-0.5 text-[10px] font-bold transition-colors ${
        active ? activeClass : 'bg-zinc-800 text-zinc-400 hover:bg-zinc-700'
      } ${className}`}
      {...props}
    />
  );
}

export function Section({ title, children, actions }: { title: string; children: ReactNode; actions?: ReactNode }) {
  return (
    <section className="border-b border-zinc-800 p-3">
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">{title}</h3>
        {actions}
      </div>
      {children}
    </section>
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="mb-2 block text-xs">
      <span className="mb-1 block text-zinc-400">{label}</span>
      {children}
    </label>
  );
}

export const inputClass =
  'w-full rounded border border-zinc-700 bg-zinc-900 px-2 py-1 text-xs text-zinc-100 outline-none focus:border-indigo-500 disabled:opacity-50';

export function NumberInput({
  value,
  onChange,
  step = 0.1,
  min,
  max,
  disabled,
}: {
  value: number;
  onChange: (n: number) => void;
  step?: number;
  min?: number;
  max?: number;
  disabled?: boolean;
}) {
  return (
    <input
      type="number"
      className={inputClass}
      value={Number.isFinite(value) ? Math.round(value * 1000) / 1000 : 0}
      step={step}
      min={min}
      max={max}
      disabled={disabled}
      onChange={(e) => {
        const n = parseFloat(e.target.value);
        if (Number.isFinite(n)) onChange(n);
      }}
    />
  );
}

const STATUS_COLORS: Record<ClipStatus, string> = {
  planned: 'bg-zinc-700 text-zinc-200',
  queued: 'bg-amber-800 text-amber-100',
  generating: 'bg-sky-700 text-sky-50 animate-pulse',
  ready: 'bg-emerald-700 text-emerald-50',
  failed: 'bg-rose-700 text-rose-50',
};

export function StatusBadge({ status }: { status: ClipStatus }) {
  return <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${STATUS_COLORS[status]}`}>{status}</span>;
}

export function ProgressBar({ value, failed = false }: { value: number; failed?: boolean }) {
  return (
    <div className="h-1.5 w-full overflow-hidden rounded bg-zinc-800">
      <div
        className={`h-full transition-all ${failed ? 'bg-rose-600' : 'bg-indigo-500'}`}
        style={{ width: `${Math.round(Math.min(1, Math.max(0, value)) * 100)}%` }}
      />
    </div>
  );
}
