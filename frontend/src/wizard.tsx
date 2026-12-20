/** What the step-by-step wizards share (#252): a step bar you can jump around (any step you've reached), a knob of
 * named sizes, and a summary row that takes you back to the step it came from. Entries live in the wizard's own
 * state, so going back or jumping keeps them. */
import { ReactNode } from "react";
import { cx } from "./ui";
import { Check, Icon } from "./icons";

/** The steps as a bar: done ones ticked, the current one marked; `reached` is the furthest step you may jump to. */
export function Steps({ steps, at, reached, onGo, done, className }: {
  steps: readonly string[]; at: number; reached: number; onGo: (i: number) => void;
  /** a step whose entries are filled in (ticked) */
  done?: (i: number) => boolean;
  className?: string;
}) {
  return (
    <nav aria-label="Steps" className={cx("min-w-0 overflow-x-auto", className)}>
      <ol className="flex gap-1 whitespace-nowrap">
        {steps.map((s, i) => {
          const here = i === at;
          const open = i <= reached;
          const ticked = !here && open && (done ? done(i) : i < at);
          return (
            <li key={s}>
              <button type="button" disabled={!open} onClick={() => onGo(i)} aria-current={here ? "step" : undefined}
                title={open ? undefined : "Not reached yet: use Next"}
                className={cx("tap inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs ring-1 transition",
                  here ? "bg-ember-500 font-semibold text-ink-950 ring-ember-400"
                    : open ? "bg-ink-800 text-ink-200 ring-ink-600 hover:ring-ink-400"
                      : "cursor-not-allowed text-ink-400 opacity-60 ring-ink-700")}>
                {ticked ? <Icon of={Check} className="text-emerald-300" /> : <span className="tabular-nums">{i + 1}.</span>} {s}
              </button>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

/** A row of named sizes (or densities): picks one; `value` none of them = "custom" (the finer controls moved). */
export function Knob<T extends string>({ label, options, value, onChange, hint }: {
  label: string; options: readonly { id: T; label: string; hint?: string }[]; value: T | null;
  onChange: (id: T) => void; hint?: ReactNode;
}) {
  return (
    <div role="radiogroup" aria-label={label}>
      <div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-400">{label}</div>
      <div className="inline-flex max-w-full flex-wrap rounded-lg bg-ink-800 p-0.5 ring-1 ring-ink-700">
        {options.map((o) => (
          <button key={o.id} type="button" role="radio" aria-checked={value === o.id} title={o.hint} onClick={() => onChange(o.id)}
            className={cx("tap rounded-md px-2.5 py-1 text-xs transition",
              value === o.id ? "bg-ember-500 font-semibold text-ink-950" : "text-ink-300 hover:bg-ink-700 hover:text-ink-100")}>
            {o.label}
          </button>
        ))}
      </div>
      <div className="mt-1 text-xs text-ink-400">
        {value === null ? "Custom: set by hand below" : hint ?? options.find((o) => o.id === value)?.hint}
      </div>
    </div>
  );
}

/** One line of a wizard's summary: what was chosen, and a way back to the step that chose it. */
export function SummaryRow({ k, children, onEdit, className }: {
  k: string; children: ReactNode; onEdit?: () => void; /** size and spacing: `gap-2 text-xs` unless given */ className?: string;
}) {
  return (
    <div className={cx("flex", className ?? "gap-2 text-xs")}>
      <dt className="w-20 shrink-0 text-ink-400">{k}</dt>
      <dd className="min-w-0 flex-1 text-ink-100">
        {onEdit ? (
          <button type="button" onClick={onEdit} className="text-left hover:text-ember-300 hover:underline" title={`Change: ${k}`}>
            {children}
          </button>
        ) : children}
      </dd>
    </div>
  );
}
