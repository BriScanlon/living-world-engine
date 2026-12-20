import { useCallback, useEffect, useState } from "react";
import { api, Countdown, Countdowns, NamedDoc, WROTE_EVENT } from "../api";
import { Day, useDayText } from "../calendar";
import { Badge, Button, Card, cx, ErrorBox, Field, inputCls, visibilityTone } from "../ui";
import { CardLink, RefPicker } from "./cardParts";
import { ChevronDown, ChevronRight, Icon, Plus, X } from "../icons";

const WHO = ["Character", "Faction", "Company"];
const SETTLE: [NonNullable<Countdown["status"]>, string][] = [["happened", "It happened"], ["failed", "It failed"], ["called_off", "Called off"]];
const ENDED: Record<string, string> = { happened: "happened", failed: "failed", called_off: "called off" };

/** "in 3 days", "tomorrow", "today", "due". */
function left(c: Countdown) {
  if (c.status === "due" || (c.in_days ?? 1) <= 0) return "due";
  return c.in_days === 1 ? "tomorrow" : `in ${c.in_days} days`;
}

/** Things set for a coming day (graph.countdowns): the list counting down on the Play page, with a form to add one
 * and buttons to say how one went. */
export default function ComingUp({ writable }: { writable: boolean }) {
  const [data, setData] = useState<Countdowns | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<Countdown | "new" | null>(null);
  const [showPast, setShowPast] = useState(false);
  const load = useCallback(() => { api.countdowns().then(setData, (e) => setError(String(e))); }, []);
  useEffect(() => {
    load();
    window.addEventListener(WROTE_EVENT, load);
    return () => window.removeEventListener(WROTE_EVENT, load);
  }, [load]);
  if (!data) return error ? <ErrorBox error={error} /> : null;
  const { coming, past } = data;

  return (
    <Card title="Coming up" subtitle="Things set for a coming day. Those taking part make ready as it nears; a forecast that reaches the day records it, and you say how it went."
      actions={writable && editing === null ? <Button onClick={() => setEditing("new")}><Icon of={Plus} /> Add</Button> : undefined}>
      <ErrorBox error={error} />
      {editing !== null && (
        <CountdownForm today={data.day} cd={editing === "new" ? null : editing} onDone={() => setEditing(null)} />
      )}
      {!coming.length && editing === null && <p className="text-sm text-ink-400">Nothing is set for a coming day.</p>}
      <ul className="space-y-2">
        {coming.map((c) => (
          <CountdownRow key={c.id} c={c} writable={writable} onEdit={() => setEditing(c)} onError={setError} />
        ))}
      </ul>
      {past.length > 0 && (
        <div className="mt-3">
          <button type="button" className="text-xs text-ink-400 hover:text-ink-200" onClick={() => setShowPast(!showPast)}>
            <Icon of={showPast ? ChevronDown : ChevronRight} /> Settled ({past.length})
          </button>
          {showPast && (
            <ul className="mt-1.5 space-y-1 text-sm text-ink-300">
              {past.map((c) => (
                <li key={c.id}>
                  <span className="text-ink-100">{c.name}</span> · <Day day={c.due_day} short /> ·{" "}
                  <Badge tone={c.status === "happened" ? "green" : c.status === "failed" ? "red" : "slate"}>{ENDED[c.status] ?? c.status}</Badge>
                  {c.outcome && <span className="text-ink-400"> {c.outcome}</span>}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </Card>
  );
}

function CountdownRow({ c, writable, onEdit, onError }: { c: Countdown; writable: boolean; onEdit: () => void; onError: (e: string) => void }) {
  const [settling, setSettling] = useState<Countdown["status"] | null>(null);
  const [outcome, setOutcome] = useState("");
  const [busy, setBusy] = useState(false);
  const due = left(c) === "due";
  const settle = async () => {
    setBusy(true);
    try {
      await api.countdown({ countdown: c.id, settle: settling as "happened" | "failed" | "called_off", outcome: outcome || null });
    } catch (e) { onError(String(e)); setBusy(false); }
  };
  return (
    <li className={cx("rounded-lg border px-3 py-2", due ? "border-ember-500/60 bg-ember-500/5" : "border-ink-700")}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <span className="font-medium text-ink-100">{c.name}</span>
          <span className="ml-2 text-sm text-ink-300"><Day day={c.due_day} /></span>
        </div>
        <div className="flex items-center gap-2">
          {c.visibility !== "public" && <Badge tone={visibilityTone(c.visibility)}>{c.visibility}</Badge>}
          <Badge tone={due ? "ember" : (c.in_days ?? 99) <= 7 ? "violet" : "neutral"}>
            {due ? (c.status === "due" ? "the day came: how did it go?" : "due") : left(c)}
          </Badge>
        </div>
      </div>
      {c.description && <p className="mt-1 text-sm text-ink-300">{c.description}</p>}
      <div className="mt-1 text-xs text-ink-400">
        {c.actors.length > 0 && <>Taking part: {c.actors.map((a, i) => <span key={a.id}>{i > 0 && ", "}<CardLink id={a.id} name={a.name} /></span>)}. </>}
        {c.location && <>At <CardLink id={c.location.id} name={c.location.name} />. </>}
        {c.known_by.length > 0 && <>Also known to {c.known_by.map((a, i) => <span key={a.id}>{i > 0 && ", "}<CardLink id={a.id} name={a.name} /></span>)}.</>}
      </div>
      {writable && (settling ? (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <input aria-label="What came of it" className={cx(inputCls, "min-w-[16rem] flex-1")} placeholder="What came of it (optional)"
            value={outcome} onChange={(e) => setOutcome(e.target.value)} autoFocus />
          <Button variant="primary" disabled={busy} onClick={settle}>Save: {ENDED[settling]}</Button>
          <Button onClick={() => setSettling(null)}>Cancel</Button>
        </div>
      ) : (
        <div className="mt-2 flex flex-wrap gap-2">
          <Button onClick={onEdit}>Edit</Button>
          {SETTLE.map(([s, label]) => <Button key={s} onClick={() => setSettling(s)}>{label}</Button>)}
        </div>
      ))}
    </li>
  );
}

function Picks({ label, ids, choices, onChange }: { label: string; ids: string[]; choices: NamedDoc[]; onChange: (ids: string[]) => void }) {
  const name = (id: string) => choices.find((c) => c.id === id)?.name ?? id;
  return (
    <Field label={label}>
      <div className="mb-1 flex flex-wrap gap-1">
        {ids.map((id) => (
          <button key={id} type="button" title="Take off" onClick={() => onChange(ids.filter((x) => x !== id))}
            className="rounded-full bg-ink-800 px-2 py-0.5 text-xs text-ink-200 ring-1 ring-ink-600 hover:ring-rose-500/60">
            {name(id)} <Icon of={X} />
          </button>
        ))}
      </div>
      <RefPicker value="" placeholder="＋ add someone…" choices={choices.filter((c) => !ids.includes(c.id))}
        onChange={(id) => id && onChange([...ids, id])} />
    </Field>
  );
}

function CountdownForm({ today, cd, onDone }: { today: number; cd: Countdown | null; onDone: () => void }) {
  const dayText = useDayText();
  const [name, setName] = useState(cd?.name ?? "");
  const [inDays, setInDays] = useState(cd ? cd.due_day - today : 7);
  const [description, setDescription] = useState(cd?.description ?? "");
  const [actors, setActors] = useState<string[]>(cd?.actors.map((a) => a.id) ?? []);
  const [knownBy, setKnownBy] = useState<string[]>(cd?.known_by.map((a) => a.id) ?? []);
  const [location, setLocation] = useState(cd?.location?.id ?? "");
  const [visibility, setVisibility] = useState<string>(cd?.visibility ?? "public");
  const [who, setWho] = useState<NamedDoc[]>([]);
  const [places, setPlaces] = useState<NamedDoc[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.names(WHO, "main", null).then(setWho, (e) => setError(String(e)));
    api.names(["Location"], "main", null).then(setPlaces, (e) => setError(String(e)));
  }, []);
  const due = today + Math.max(1, inDays || 0);
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.countdown({ countdown: cd?.id ?? null, name, due_day: due, description: description || null, actors,
        location: location || null, visibility, known_by: knownBy });
      onDone();
    } catch (e) { setError(String(e)); setBusy(false); }
  };
  return (
    <div className="mb-3 space-y-3 rounded-lg border border-ink-700 bg-ink-950/40 p-3">
      <ErrorBox error={error} />
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="What is coming">
          <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} placeholder="The Solstice ritual" autoFocus />
        </Field>
        <Field label="When" hint={`${dayText(due)} (day ${due})`}>
          <div className="flex items-center gap-2 text-sm text-ink-300">
            in <input type="number" min={1} className={cx(inputCls, "w-24")} value={inDays}
              onChange={(e) => setInDays(parseInt(e.target.value, 10) || 1)} /> days
          </div>
        </Field>
      </div>
      <Field label="What happens">
        <textarea className={cx(inputCls, "min-h-[4rem]")} value={description} onChange={(e) => setDescription(e.target.value)} />
      </Field>
      <div className="grid gap-3 sm:grid-cols-2">
        <Picks label="Taking part (they know, and make ready)" ids={actors} choices={who} onChange={setActors} />
        <Picks label="Also known to" ids={knownBy} choices={who} onChange={setKnownBy} />
        <Field label="Where">
          <RefPicker value={location} choices={places} onChange={setLocation} />
        </Field>
        <Field label="Who sees it happen">
          <select className={inputCls} value={visibility} onChange={(e) => setVisibility(e.target.value)}>
            <option value="public">public: everyone nearby</option>
            <option value="secret">secret: only those taking part</option>
            <option value="leaked">leaked: secret, but word gets out</option>
          </select>
        </Field>
      </div>
      <div className="flex gap-2">
        <Button variant="primary" disabled={busy || !name.trim()} onClick={save}>{cd ? "Save" : "Add"}</Button>
        <Button onClick={onDone}>Cancel</Button>
      </div>
    </div>
  );
}
