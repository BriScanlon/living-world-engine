import type { ReactNode } from 'react'
import { LOOKS, currentLook, setLook, type LookId } from '../looks'

/* The tabletop's component kit drawn like the engine's (frontend/src/ui.tsx, #252): ink/ember tokens, the same
   button shapes and colours, display-font panel titles. */

export function Panel({ title, actions, children, className = '' }: { title: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`rounded-xl border border-ink-700/70 bg-ink-900/80 shadow-sm ${className}`}>
      <header className="flex items-center justify-between gap-2 border-b border-ink-800 px-4 py-2.5">
        <h2 className="font-display text-lg text-ink-100">{title}</h2>
        {actions && <div className="flex items-center gap-2">{actions}</div>}
      </header>
      <div className="p-4">{children}</div>
    </section>
  )
}

type Variant = 'primary' | 'ghost' | 'danger' | 'subtle'
const variants: Record<Variant, string> = {
  primary: 'bg-ember-500 font-semibold text-ink-950 hover:bg-ember-400 disabled:opacity-40',
  ghost: 'bg-ink-800 text-ink-100 ring-1 ring-ink-600 hover:bg-ink-700 disabled:opacity-40',
  danger: 'bg-rose-600/20 text-rose-200 ring-1 ring-rose-500/50 hover:bg-rose-600/35 disabled:opacity-40',
  subtle: 'text-ink-300 hover:bg-ink-800 hover:text-ink-100 disabled:opacity-40',
}

export function Button({
  variant = 'ghost',
  active,
  className = '',
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; active?: boolean }) {
  return (
    <button
      type="button"
      {...props}
      className={`tap inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-sm transition-colors disabled:cursor-not-allowed ${
        active ? 'bg-ember-500/20 text-ember-200 ring-1 ring-ember-400/60' : variants[variant]
      } ${className}`}
    />
  )
}

export function Toggle({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label: ReactNode }) {
  return (
    <label className="flex cursor-pointer items-center justify-between gap-3 py-1 text-sm text-ink-200">
      <span>{label}</span>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        onClick={() => onChange(!checked)}
        className={`relative h-6 w-11 shrink-0 rounded-full transition-colors ${checked ? 'bg-ember-500' : 'bg-ink-700'}`}
      >
        <span
          className={`absolute top-0.5 left-0.5 h-5 w-5 rounded-full bg-ink-100 shadow transition-transform ${checked ? 'translate-x-5' : ''}`}
        />
      </button>
    </label>
  )
}

export function Slider({
  label,
  value,
  min,
  max,
  step = 0.01,
  onChange,
  format = (v) => v.toFixed(2),
  disabled,
}: {
  label: ReactNode
  value: number
  min: number
  max: number
  step?: number
  onChange: (v: number) => void
  format?: (v: number) => string
  disabled?: boolean
}) {
  return (
    <label className={`block py-1 text-sm ${disabled ? 'opacity-40' : ''}`}>
      <div className="mb-1 flex justify-between text-ink-300">
        <span>{label}</span>
        <span className="font-mono text-xs text-ink-400">{format(value)}</span>
      </div>
      <input
        type="range"
        className="w-full"
        min={min}
        max={max}
        step={step}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(parseFloat(e.target.value))}
      />
    </label>
  )
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
}: {
  value: T
  options: { value: T; label: ReactNode }[]
  onChange: (v: T) => void
}) {
  return (
    <div className="inline-flex w-full rounded-lg bg-ink-800 p-0.5 ring-1 ring-ink-700">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          onClick={() => onChange(o.value)}
          className={`flex-1 rounded-md px-2 py-1.5 text-xs font-medium transition-colors ${
            o.value === value ? 'bg-ember-500 text-ink-950' : 'text-ink-300 hover:bg-ink-700'
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function ProgressBar({ value, tone = 'amber' }: { value: number; tone?: 'amber' | 'red' | 'green' }) {
  const color = tone === 'red' ? 'bg-rose-500' : tone === 'green' ? 'bg-emerald-500' : 'bg-ember-500'
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-ink-800">
      <div className={`h-full ${color} transition-[width] duration-300`} style={{ width: `${Math.round(value * 100)}%` }} />
    </div>
  )
}

/** The engine's Look setting (looks.ts), for this browser: the tabletop's screens follow it. */
export function LookPicker() {
  return (
    <label className="flex items-center gap-1.5 text-xs text-ink-400" title="How the screens look (this browser)">
      Look
      <select
        className="rounded-md border border-ink-600 bg-ink-950 px-1.5 py-1 text-xs text-ink-100"
        defaultValue={currentLook()}
        onChange={(e) => setLook(e.target.value as LookId)}
      >
        {LOOKS.map((l) => (
          <option key={l.id} value={l.id} title={l.hint}>{l.name}</option>
        ))}
      </select>
    </label>
  )
}
