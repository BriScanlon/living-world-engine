import { useEffect, useState } from "react";
import { api, NamedDoc, PlaceDetail } from "../../api";
import { confirmWrite, Follow, RefPicker, useWritable } from "../cardParts";
import { Badge, Button, cx, ErrorBox, Field, inputCls, Spinner, TrustBar } from "../../ui";
import { Section } from "./CardParts";
import { Icon, Pencil, Plus, X } from "../../icons";

const TIE_LABELS = ["ally", "friend", "family", "lover", "liege", "vassal", "employer", "servant", "mentor", "student",
  "patron", "informant", "debtor", "creditor", "rival", "enemy"];
const KNOWABLE = ["Location", "Character", "Faction", "Item", "Monster", "Province"];
type TieDraft = { a: string; aName: string; b: string; bName: string; trust: number; label: string; old: boolean };

/** How a person or faction feels about others and how others feel about them, each changeable from the day shown. */
export function TiesEditor({ detail, branch, day, go, onChanged }: {
  detail: PlaceDetail; branch: string; day: number | null; go: (id: string) => void; onChanged: () => void;
}) {
  const rel = detail.relationships ?? [];
  const [draft, setDraft] = useState<TieDraft | null>(null);
  const writable = useWritable();
  const me = { id: detail.id, name: detail.name };
  const row = (r: (typeof rel)[number], i: number) => (
    <li key={`${r.way}-${r.id}-${i}`} className="flex items-center gap-2">
      <span className="min-w-0 flex-1 truncate"><Follow id={r.id} name={r.name} go={go} />{r.label && <span className="text-ink-400"> · {r.label}</span>}</span>
      <span className="w-20 shrink-0"><TrustBar value={r.trust ?? 0} /></span>
      <span className={cx("w-9 shrink-0 text-right font-mono text-xs", (r.trust ?? 0) < 0 ? "text-rose-300" : "text-emerald-300")}>
        {(r.trust ?? 0) > 0 ? "+" : ""}{r.trust ?? 0}</span>
      {writable && <button type="button" className="shrink-0 rounded px-1 text-xs text-ember-300 hover:bg-ink-800" title="Change this feeling"
        onClick={() => setDraft(r.way === "out"
          ? { a: me.id, aName: me.name, b: r.id, bName: r.name, trust: r.trust ?? 0, label: r.label ?? "", old: true }
          : { a: r.id, aName: r.name, b: me.id, bName: me.name, trust: r.trust ?? 0, label: r.label ?? "", old: true })}><Icon of={Pencil} /></button>}
    </li>
  );
  const out = rel.filter((r) => r.way === "out"), inn = rel.filter((r) => r.way === "in");
  return (
    <div>
      <div className="mt-3 flex items-center justify-between">
        <div className="text-xs font-medium uppercase tracking-wide text-ink-400">How {detail.name} feels</div>
        {!draft && writable && <button type="button" className="rounded px-1.5 text-sm text-ember-300 hover:bg-ink-800"
          onClick={() => setDraft({ a: me.id, aName: me.name, b: "", bName: "", trust: 0, label: "", old: false })}><Icon of={Plus} /> A tie</button>}
      </div>
      {draft && <TieForm draft={draft} branch={branch} day={day} onCancel={() => setDraft(null)}
        onDone={() => { setDraft(null); onChanged(); }} />}
      {out.length ? <ul className="mt-1 space-y-1 text-sm text-ink-200">{out.map(row)}</ul>
        : <p className="text-xs text-ink-500">No ties of their own yet.</p>}
      {!!inn.length && <Section title={`How others feel about ${detail.name}`}>{inn.map(row)}</Section>}
    </div>
  );
}

function TieForm({ draft, branch, day, onCancel, onDone }: {
  draft: TieDraft; branch: string; day: number | null; onCancel: () => void; onDone: () => void;
}) {
  const [b, setB] = useState(draft.b);
  const [trust, setTrust] = useState(draft.trust);
  const [label, setLabel] = useState(draft.label);
  const [both, setBoth] = useState(false);
  const [choices, setChoices] = useState<NamedDoc[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (draft.old) return;
    api.names(["Character", "Faction"], branch, day).then((n) => setChoices(n.filter((x) => x.id !== draft.a))).catch((e) => setErr((e as Error).message));
  }, [draft, branch, day]);
  const other = draft.old ? draft.bName : choices.find((c) => c.id === b)?.name ?? "them";
  const send = async (end: boolean) => {
    if (!(await confirmWrite(end ? "Ending the tie" : "Saving the tie"))) return;
    setBusy(true); setErr(null);
    try {
      await api.tie({ a: draft.a, b, trust, label, both, end, branch, day });
      onDone();
    } catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  };
  return (
    <div className="mt-1 space-y-2 rounded-lg border border-ink-700 bg-ink-950/50 p-2.5">
      <div className="text-xs text-ink-300">How <b>{draft.aName}</b> feels about {draft.old ? <b>{draft.bName}</b> : "…"}</div>
      {!draft.old && <Field label="About"><RefPicker value={b} choices={choices} onChange={setB} /></Field>}
      <Field label="What they are to them">
        <input className={inputCls} list="tie-labels" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="friend, rival, liege…" />
        <datalist id="tie-labels">{TIE_LABELS.map((l) => <option key={l} value={l} />)}</datalist>
      </Field>
      <Field label={`Trust: ${trust > 0 ? "+" : ""}${trust}`} hint="From −100 (hatred) to +100 (devotion)">
        <input type="range" min={-100} max={100} step={5} value={trust} className="w-full accent-amber-500"
          onChange={(e) => setTrust(+e.target.value)} />
      </Field>
      {!draft.old && b && (
        <label className="flex items-center gap-2 text-xs text-ink-300">
          <input type="checkbox" className="accent-amber-500" checked={both} onChange={(e) => setBoth(e.target.checked)} />
          {other} feels the same about {draft.aName}
        </label>
      )}
      <ErrorBox error={err} />
      <div className="flex items-center gap-2">
        <Button variant="primary" onClick={() => send(false)} disabled={busy || !b}>Save</Button>
        {draft.old && <Button variant="ghost" onClick={() => send(true)} disabled={busy}>End the tie</Button>}
        <Button variant="ghost" onClick={onCancel} disabled={busy}>Cancel</Button>
        {busy && <Spinner />}
      </div>
      <p className="text-[11px] text-ink-500">From day {day ?? "now"}; before then it stays as it was.</p>
    </div>
  );
}

/** What a person or faction is told of (``knows``), or who knows of this (``known_by``): forecasts only use what an
 * agent knows, so this is how a new place or person enters their plans. */
export function KnowsEditor({ detail, mode, branch, day, go, onChanged }: {
  detail: PlaceDetail; mode: "knows" | "known_by"; branch: string; day: number | null; go: (id: string) => void;
  onChanged: () => void;
}) {
  const rows = (mode === "knows" ? detail.knows : detail.known_by) ?? [];
  const total = (mode === "knows" ? detail.knows_total : detail.known_by_total) ?? rows.length;
  const [adding, setAdding] = useState(false);
  const writable = useWritable();
  const [pick, setPick] = useState("");
  const [kind, setKind] = useState<"KNOWS" | "BELIEVES">("KNOWS");
  const [choices, setChoices] = useState<NamedDoc[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!adding) return;
    api.names(mode === "knows" ? KNOWABLE : ["Character", "Faction"], branch, day)
      .then((n) => setChoices(n.filter((x) => x.id !== detail.id && !rows.some((r) => r.id === x.id))))
      .catch((e) => setErr((e as Error).message));
  }, [adding, mode, branch, day]); // eslint-disable-line react-hooks/exhaustive-deps
  const send = async (other: string, k: "KNOWS" | "BELIEVES" | null, what: string) => {
    if (!(await confirmWrite(what))) return;
    setBusy(true); setErr(null);
    try {
      await api.knows(mode === "knows" ? { agent: detail.id, fact: other, kind: k, branch, day }
        : { agent: other, fact: detail.id, kind: k, branch, day });
      setAdding(false); setPick("");
      onChanged();
    } catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  };
  return (
    <div className="mt-3">
      <div className="flex items-center justify-between">
        <div className="text-xs font-medium uppercase tracking-wide text-ink-400">
          {mode === "knows" ? `What ${detail.name} knows of` : `Who knows of ${detail.name}`}
        </div>
        {!adding && writable && <button type="button" className="rounded px-1.5 text-sm text-ember-300 hover:bg-ink-800" onClick={() => setAdding(true)}><Icon of={Plus} /> Add</button>}
      </div>
      {adding && (
        <div className="mt-1 space-y-2 rounded-lg border border-ink-700 bg-ink-950/50 p-2.5">
          <RefPicker value={pick} choices={choices} onChange={setPick} />
          <div className="inline-flex rounded-lg bg-ink-800 p-0.5 ring-1 ring-ink-700">
            {([["KNOWS", "Knows"], ["BELIEVES", "Only believes"]] as const).map(([k, l]) => (
              <button key={k} type="button" onClick={() => setKind(k)}
                className={cx("rounded-md px-2.5 py-1 text-xs font-medium", kind === k ? "bg-amber-500 text-ink-950" : "text-ink-300 hover:text-ink-100")}>{l}</button>
            ))}
          </div>
          <div className="flex items-center gap-2">
            <Button variant="primary" disabled={busy || !pick} onClick={() => send(pick, kind, "Adding what they know")}>Add</Button>
            <Button variant="ghost" disabled={busy} onClick={() => setAdding(false)}>Cancel</Button>
            {busy && <Spinner />}
          </div>
        </div>
      )}
      <ErrorBox error={err} />
      {rows.length ? (
        <ul className="mt-1 space-y-1 text-sm text-ink-200">
          {rows.map((r) => (
            <li key={r.id} className="flex items-center gap-2">
              <span className="min-w-0 flex-1 truncate"><Follow id={r.id} name={r.name} go={go} />
                <span className="text-ink-400"> · {r.type?.toLowerCase()}</span></span>
              {r.kind === "BELIEVES" && <Badge tone="violet">believes</Badge>}
              {writable && <button type="button" className="shrink-0 rounded px-1 text-xs text-ink-400 hover:text-rose-300" disabled={busy} aria-label={`Forget ${r.name}`}
                title={mode === "knows" ? "Forget it from this day" : "They forget it from this day"}
                onClick={() => send(r.id, null, "Forgetting it")}><Icon of={X} /></button>}
            </li>
          ))}
        </ul>
      ) : !adding && <p className="text-xs text-ink-500">{mode === "knows" ? "Nothing marked yet: they still know where they are, their own people and ties." : "Nobody is marked as knowing of it yet."}</p>}
      {total > rows.length && <p className="mt-1 text-[11px] text-ink-500">and {total - rows.length} more</p>}
    </div>
  );
}
