// The Motives tab of a person's or faction's card: what they want, need and fear, and their goals with progress
// clocks. These are what the forecast's agents plan from, so this is how the DM sets someone's agenda.
import { useEffect, useState } from "react";
import { api, DesireKind, NamedDoc, PlaceDetail } from "../api";
import { Badge, Button, cx, ErrorBox, Field, inputCls, Spinner } from "../ui";
import { confirmWrite, Follow, RefPicker, useWritable } from "./cardParts";

type Desire = NonNullable<PlaceDetail["desires"]>[number];
type Goal = NonNullable<PlaceDetail["goals"]>[number];

const KINDS: { kind: DesireKind; label: string; tone: "blue" | "ember" | "violet"; hint: string }[] = [
  { kind: "WANTS", label: "Wants", tone: "blue", hint: "something they would like and will work for" },
  { kind: "NEEDS", label: "Needs", tone: "ember", hint: "something they can't do without: they act on it first" },
  { kind: "FEARS", label: "Fears", tone: "violet", hint: "something they avoid, or move against" },
];
/** what can be wanted: anything with a card */
const WANTABLE = ["Character", "Faction", "Location", "Item", "Monster", "Province"];

export function strength(p: number | null | undefined): string {
  const v = p ?? 0.5;
  return v >= 0.9 ? "above all" : v >= 0.7 ? "strongly" : v >= 0.45 ? "" : "a little";
}

/** A Blades-style progress clock: filled segments of a ring of ``segments``. */
export function Clock({ progress, segments, size = 18 }: { progress: number; segments: number; size?: number }) {
  const r = size / 2 - 1.5, c = size / 2;
  const slice = (i: number) => {
    const a0 = (i / segments) * 2 * Math.PI - Math.PI / 2, a1 = ((i + 1) / segments) * 2 * Math.PI - Math.PI / 2;
    const large = a1 - a0 > Math.PI ? 1 : 0;
    return `M${c},${c} L${c + r * Math.cos(a0)},${c + r * Math.sin(a0)} A${r},${r} 0 ${large} 1 ${c + r * Math.cos(a1)},${c + r * Math.sin(a1)} Z`;
  };
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-label={`${progress} of ${segments}`} className="shrink-0">
      {Array.from({ length: segments }, (_, i) => (
        <path key={i} d={slice(i)} className={i < progress ? "fill-amber-400" : "fill-ink-800"} stroke="#0d0f14" strokeWidth={1} />
      ))}
    </svg>
  );
}

export default function MotivesEditor({ detail, branch, day, go, onChanged }: {
  detail: PlaceDetail; branch: string; day: number | null; go: (id: string) => void; onChanged: () => void;
}) {
  const desires = detail.desires ?? [], goals = detail.goals ?? [];
  const writable = useWritable();
  const [desire, setDesire] = useState<Desire | "new" | null>(null);
  const [goal, setGoal] = useState<Goal | "new" | null>(null);
  const [choices, setChoices] = useState<NamedDoc[]>([]);
  useEffect(() => {
    if (!desire && !goal) return;
    api.names(WANTABLE, branch, day).then((n) => setChoices(n.filter((x) => x.id !== detail.id))).catch(() => undefined);
  }, [!!desire || !!goal, branch, day, detail.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const done = () => { setDesire(null); setGoal(null); onChanged(); };
  const head = "text-xs font-medium uppercase tracking-wide text-ink-400";
  const add = "rounded px-1.5 text-sm text-ember-300 hover:bg-ink-800";
  return (
    <div>
      <p className="mt-2 text-xs text-ink-400">
        What {detail.name} acts on in forecasts: the most pressing first. Saved from day {day ?? "now"}.
      </p>
      <div className="mt-3 flex items-center justify-between">
        <div className={head}>Wants, needs and fears</div>
        {!desire && writable && <button type="button" className={add} onClick={() => setDesire("new")}>＋ Add</button>}
      </div>
      {desire === "new" && <DesireForm agent={detail} choices={choices} branch={branch} day={day}
        onCancel={() => setDesire(null)} onDone={done} />}
      {desires.length ? (
        <ul className="mt-1 space-y-1 text-sm text-ink-200">
          {desires.map((d, i) => desire !== "new" && desire?.id === d.id && d.id
            ? <li key={d.id}><DesireForm agent={detail} old={d} choices={choices} branch={branch} day={day}
                onCancel={() => setDesire(null)} onDone={done} /></li>
            : (
              <li key={d.id ?? i} className="flex items-start gap-2">
                <Badge tone={KINDS.find((k) => k.kind === d.kind)?.tone ?? "blue"}>{KINDS.find((k) => k.kind === d.kind)?.label ?? d.kind}</Badge>
                <span className="min-w-0 flex-1">
                  {d.target ? <Follow id={d.target.id} name={d.target.name} go={go} /> : <span>{d.text}</span>}
                  {d.target && d.text && <span className="text-ink-400"> · {d.text}</span>}
                  {strength(d.priority) && <span className="text-ink-500"> · {strength(d.priority)}</span>}
                </span>
                {d.id && writable && <button type="button" className="shrink-0 rounded px-1 text-xs text-ember-300 hover:bg-ink-800"
                  title="Change it" onClick={() => setDesire(d)}>✎</button>}
              </li>
            ))}
        </ul>
      ) : desire !== "new" && <p className="text-xs text-ink-500">Nothing yet. Without motives they only react to what happens to them.</p>}

      <div className="mt-4 flex items-center justify-between">
        <div className={head}>Goals</div>
        {!goal && writable && <button type="button" className={add} onClick={() => setGoal("new")}>＋ A goal</button>}
      </div>
      {goal === "new" && <GoalForm owner={detail} choices={choices} branch={branch} day={day}
        onCancel={() => setGoal(null)} onDone={done} />}
      {goals.length ? (
        <ul className="mt-1 space-y-1.5 text-sm text-ink-200">
          {goals.map((g) => goal !== "new" && goal?.id === g.id
            ? <li key={g.id}><GoalForm owner={detail} old={g} choices={choices} branch={branch} day={day}
                onCancel={() => setGoal(null)} onDone={done} /></li>
            : (
              <li key={g.id} className="flex items-start gap-2">
                <Clock progress={g.progress ?? 0} segments={g.segments ?? 6} />
                <span className="min-w-0 flex-1">
                  <span className="text-ink-100">{g.name}</span>
                  {g.target && <> · <Follow id={g.target.id} name={g.target.name} go={go} /></>}
                  <span className="block text-xs text-ink-500">
                    {g.progress ?? 0} of {g.segments ?? "?"}{g.every ? ` · ticks every ${g.every === 1 ? "day" : `${g.every} days`}` : ""}
                    {g.description ? ` · ${g.description}` : ""}
                  </span>
                </span>
                {writable && <button type="button" className="shrink-0 rounded px-1 text-xs text-ember-300 hover:bg-ink-800"
                  title="Change it, or end it" onClick={() => setGoal(g)}>✎</button>}
              </li>
            ))}
        </ul>
      ) : goal !== "new" && <p className="text-xs text-ink-500">No goals: forecasts won't move them forward on their own.</p>}
    </div>
  );
}

function useSend(onDone: () => void) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const send = async (what: string, fn: () => Promise<unknown>) => {
    if (!confirmWrite(what)) return;
    setBusy(true); setErr(null);
    try { await fn(); onDone(); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return { busy, err, send };
}

const box = "mt-1 space-y-2 rounded-lg border border-ink-700 bg-ink-950/50 p-2.5";

function Strength({ value, onChange }: { value: number; onChange: (v: number) => void }) {
  return (
    <Field label={`How much: ${strength(value) || "somewhat"}`}>
      <input type="range" min={0.1} max={1} step={0.05} value={value} className="w-full accent-amber-500"
        onChange={(e) => onChange(+e.target.value)} />
    </Field>
  );
}

export function DesireForm({ agent, old, choices, branch, day, onCancel, onDone }: {
  agent: { id: string; name: string }; old?: Desire; choices: NamedDoc[]; branch: string; day: number | null;
  onCancel: () => void; onDone: () => void;
}) {
  const [kind, setKind] = useState<DesireKind>(old?.kind ?? "WANTS");
  const [target, setTarget] = useState(old?.target?.id ?? "");
  const [text, setText] = useState(old?.text ?? "");
  const [priority, setPriority] = useState(old?.priority ?? 0.6);
  const { busy, err, send } = useSend(onDone);
  const save = () => send("Saving the motive", () => api.desire({ agent: agent.id, kind, target: target || null,
    text: text.trim() || null, priority, replace: old?.id ?? null, branch, day }));
  return (
    <div className={box}>
      <div className="inline-flex rounded-lg bg-ink-800 p-0.5 ring-1 ring-ink-700">
        {KINDS.map((k) => (
          <button key={k.kind} type="button" onClick={() => setKind(k.kind)} title={k.hint}
            className={cx("rounded-md px-2.5 py-1 text-xs font-medium", kind === k.kind ? "bg-amber-500 text-ink-950" : "text-ink-300 hover:text-ink-100")}>{k.label}</button>
        ))}
      </div>
      <Field label="Someone or something" hint="Anyone or anything in the world; they'll know of it">
        <RefPicker value={target} choices={choices} onChange={setTarget} />
      </Field>
      <Field label={target ? "Why, or what about it" : "…or in words"}>
        <input className={inputCls} value={text} onChange={(e) => setText(e.target.value)} maxLength={200}
          placeholder={target ? "revenge for his brother" : "gold to repay the crown debt"} />
      </Field>
      <Strength value={priority} onChange={setPriority} />
      <ErrorBox error={err} />
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="primary" onClick={save} disabled={busy || (!target && !text.trim())}>Save</Button>
        {old?.id && <Button variant="ghost" disabled={busy}
          onClick={() => send("Ending the motive", () => api.desire({ agent: agent.id, end: old.id, branch, day }))}>No longer</Button>}
        <Button variant="ghost" onClick={onCancel} disabled={busy}>Cancel</Button>
        {busy && <Spinner />}
      </div>
    </div>
  );
}

export function GoalForm({ owner, old, choices, branch, day, onCancel, onDone }: {
  owner: { id: string; name: string }; old?: Goal; choices: NamedDoc[]; branch: string; day: number | null;
  onCancel: () => void; onDone: () => void;
}) {
  const [name, setName] = useState(old?.name ?? "");
  const [target, setTarget] = useState(old?.target?.id ?? "");
  const [segments, setSegments] = useState(old?.segments ?? 6);
  const [progress, setProgress] = useState(old?.progress ?? 0);
  const [every, setEvery] = useState(old?.every ?? 3);
  const [priority, setPriority] = useState(old?.priority ?? 0.6);
  const [description, setDescription] = useState(old?.description ?? "");
  const { busy, err, send } = useSend(onDone);
  const save = () => send(old ? "Changing the goal" : "Adding the goal", () => api.goal({ owner: owner.id, goal: old?.id ?? null,
    name: name.trim(), target: target || null, segments, progress: Math.min(progress, segments - 1), every, priority,
    description: description.trim() || null, branch, day }));
  const end = (how: "achieved" | "failed" | "abandoned") =>
    send(`Marking the goal ${how}`, () => api.goal({ owner: owner.id, goal: old!.id, end: how, branch, day }));
  const num = (v: string, lo: number, hi: number) => Math.max(lo, Math.min(hi, Math.round(+v || lo)));
  return (
    <div className={box}>
      <Field label="What they are trying to do">
        <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} maxLength={120} autoFocus={!old}
          placeholder="Take the docks from the Guild" />
      </Field>
      <Field label="Aimed at" hint="Taking a place or a thing ends the goal once they hold it">
        <RefPicker value={target} choices={choices} onChange={setTarget} />
      </Field>
      <div className="flex items-end gap-2">
        <Field label="Clock"><input type="number" min={1} max={12} className={cx(inputCls, "!w-16")} value={segments}
          onChange={(e) => setSegments(num(e.target.value, 1, 12))} /></Field>
        <Field label="Done"><input type="number" min={0} max={segments - 1} className={cx(inputCls, "!w-16")} value={Math.min(progress, segments - 1)}
          onChange={(e) => setProgress(num(e.target.value, 0, segments - 1))} /></Field>
        <Field label="Ticks every"><input type="number" min={1} max={60} className={cx(inputCls, "!w-16")} value={every}
          onChange={(e) => setEvery(num(e.target.value, 1, 60))} /></Field>
        <span className="pb-2 text-xs text-ink-400">days</span>
        <span className="ml-auto pb-1"><Clock progress={Math.min(progress, segments - 1)} segments={segments} size={28} /></span>
      </div>
      <Strength value={priority} onChange={setPriority} />
      <Field label="Notes"><textarea className={cx(inputCls, "min-h-[3rem]")} value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
      <ErrorBox error={err} />
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="primary" onClick={save} disabled={busy || !name.trim()}>Save</Button>
        <Button variant="ghost" onClick={onCancel} disabled={busy}>Cancel</Button>
        {busy && <Spinner />}
      </div>
      {old && (
        <div className="flex flex-wrap items-center gap-1.5 border-t border-ink-800 pt-2 text-xs text-ink-400">
          End it:
          <Button variant="ghost" className="py-0.5 text-xs" disabled={busy} onClick={() => end("achieved")}>Achieved</Button>
          <Button variant="ghost" className="py-0.5 text-xs" disabled={busy} onClick={() => end("failed")}>Failed</Button>
          <Button variant="ghost" className="py-0.5 text-xs" disabled={busy} onClick={() => end("abandoned")}>Abandoned</Button>
        </div>
      )}
    </div>
  );
}

export type MotiveDraft = { kind: DesireKind; target: string; text: string };
export const NO_MOTIVE: MotiveDraft = { kind: "WANTS", target: "", text: "" };
/** what ``/world/add``'s ``motive`` takes, or null when nothing was said */
export const motiveOf = (m: MotiveDraft) => (m.target || m.text.trim()
  ? { kind: m.kind, target: m.target || null, text: m.text.trim() || null, priority: 0.75 } : null);

/** One want, need or fear for something new (a person, a faction): more on its Motives tab afterwards. */
export function MotiveLine({ value, choices, onChange }: {
  value: MotiveDraft; choices: NamedDoc[]; onChange: (m: MotiveDraft) => void;
}) {
  return (
    <Field label="What drives them" hint="One want, need or fear to start; more on their Motives tab">
      <div className="flex gap-1.5">
        <select className={cx(inputCls, "!w-24 shrink-0")} value={value.kind}
          onChange={(e) => onChange({ ...value, kind: e.target.value as DesireKind })}>
          {KINDS.map((k) => <option key={k.kind} value={k.kind}>{k.label}</option>)}
        </select>
        <div className="min-w-0 flex-1"><RefPicker value={value.target} choices={choices} placeholder="someone or something"
          onChange={(t) => onChange({ ...value, target: t })} /></div>
      </div>
      <input className={cx(inputCls, "mt-1.5")} value={value.text} maxLength={200}
        onChange={(e) => onChange({ ...value, text: e.target.value })}
        placeholder={value.target ? "why: revenge for his brother" : "…or in words: a ship of her own"} />
    </Field>
  );
}
