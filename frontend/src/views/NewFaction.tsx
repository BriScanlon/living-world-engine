// A new faction: a guild, a cult, a noble house, a band of smugglers. Opened from the Realms panel, or from any
// faction picker ("＋ New faction “…”"), which then picks it.
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { createRoot } from "react-dom/client";
import { api, NamedDoc } from "../api";
import { Badge, Button, cx, ErrorBox, Field, inputCls, Spinner } from "../ui";
import { confirmWrite, RefPicker } from "./cardParts";
import { MotiveDraft, MotiveLine, motiveOf, NO_MOTIVE } from "./Motives";

const COLOURS = ["#8b5cf6", "#0ea5e9", "#10b981", "#f59e0b", "#ef4444", "#ec4899", "#64748b", "#a3a3a3"];

export function NewFactionDialog({ name: start, branch, day, onClose, onMade }: {
  name: string; branch: string; day: number | null; onClose: () => void;
  onMade: (doc: NamedDoc) => void;
}) {
  const [name, setName] = useState(start);
  const [description, setDescription] = useState("");
  const [seat, setSeat] = useState("");
  const [members, setMembers] = useState<string[]>([]);
  const [major, setMajor] = useState(false);
  const [color, setColor] = useState(COLOURS[Math.floor(Math.random() * COLOURS.length)]);
  const [motive, setMotive] = useState<MotiveDraft>(NO_MOTIVE);
  const [known, setKnown] = useState(true);
  const [places, setPlaces] = useState<NamedDoc[]>([]);
  const [people, setPeople] = useState<NamedDoc[]>([]);
  const [things, setThings] = useState<NamedDoc[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api.names(["Location"], branch, day).then(setPlaces).catch(() => undefined);
    api.names(["Character"], branch, day).then(setPeople).catch(() => undefined);
    api.names(["Character", "Faction", "Location", "Item", "Monster", "Province"], branch, day).then(setThings).catch(() => undefined);
  }, [branch, day]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [onClose]);
  const save = async () => {
    if (!confirmWrite(`Adding ${name.trim()}`)) return;
    setBusy(true); setErr(null);
    try {
      const fields: Record<string, unknown> = { name: name.trim(), is_major: major, color };
      if (description.trim()) fields.description = description.trim();
      if (seat) fields.headquarters = seat;
      const r = await api.addDoc({ type: "Faction", fields, branch, day, locals_know: known && !!seat,
        motive: motiveOf(motive), members });
      onMade({ id: r.id, name: name.trim(), type: "Faction", kind: null });
    } catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  };
  const nameOf = (id: string) => people.find((p) => p.id === id)?.name ?? id;
  return createPortal(
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/60 p-4" onMouseDown={onClose}>
      <div className="max-h-[92dvh] w-full max-w-md overflow-y-auto rounded-xl border border-ink-700 bg-ink-900 p-4 shadow-2xl"
        onMouseDown={(e) => e.stopPropagation()} role="dialog" aria-label="A new faction">
        <h2 className="font-display text-lg text-ink-100">A new faction</h2>
        <p className="mb-3 text-xs text-ink-400">A guild, a cult, a noble house, a crew. Saved from day {day ?? "now"}.</p>
        <div className="space-y-2.5">
          <Field label="Name"><input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} autoFocus /></Field>
          <Field label="What they are"><textarea className={cx(inputCls, "min-h-[3.5rem]")} value={description}
            onChange={(e) => setDescription(e.target.value)} placeholder="Smugglers who run salt past the customs house." /></Field>
          <Field label="Seat" hint="Where they meet or rule from"><RefPicker value={seat} choices={places} onChange={setSeat} placeholder="Nowhere yet" /></Field>
          <Field label="Members" hint="People who join it (their faction changes from this day)">
            {!!members.length && (
              <div className="mb-1.5 flex flex-wrap gap-1">
                {members.map((m) => (
                  <Badge key={m} tone="slate">{nameOf(m)} <button type="button" aria-label={`Remove ${nameOf(m)}`}
                    onClick={() => setMembers(members.filter((x) => x !== m))}>×</button></Badge>
                ))}
              </div>
            )}
            <RefPicker value="" choices={people.filter((p) => !members.includes(p.id))} placeholder="Add someone…"
              onChange={(v) => v && setMembers([...members, v])} />
          </Field>
          <MotiveLine value={motive} choices={things} onChange={setMotive} />
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-2 text-sm text-ink-300">
              <input type="checkbox" className="accent-amber-500" checked={major} onChange={(e) => setMajor(e.target.checked)} />
              A major power
            </label>
            <span className="flex items-center gap-1.5 text-xs text-ink-400">Colour
              {COLOURS.map((c) => (
                <button key={c} type="button" aria-label={`Colour ${c}`} onClick={() => setColor(c)}
                  className={cx("h-4 w-4 rounded-full ring-offset-1 ring-offset-ink-900", color === c && "ring-2 ring-ember-300")}
                  style={{ background: c }} />
              ))}
            </span>
          </div>
          {seat && (
            <label className="flex items-start gap-2 text-xs text-ink-300">
              <input type="checkbox" className="mt-0.5 accent-amber-500" checked={known} onChange={(e) => setKnown(e.target.checked)} />
              Known round its seat: the people and factions there know of it (forecasts only use what someone knows)
            </label>
          )}
          <ErrorBox error={err} />
          <div className="flex items-center gap-2 pt-1">
            <Button variant="primary" onClick={save} disabled={busy || !name.trim()}>Add the faction</Button>
            <Button variant="ghost" onClick={onClose} disabled={busy}>Cancel</Button>
            {busy && <Spinner />}
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
}

/** Ask for a new faction outside any component tree: resolves to it, or null if cancelled. */
export function askNewFaction(name: string, branch: string, day: number | null): Promise<NamedDoc | null> {
  return new Promise((resolve) => {
    const host = document.createElement("div");
    document.body.appendChild(host);
    const root = createRoot(host);
    const finish = (doc: NamedDoc | null) => {
      root.unmount();
      host.remove();
      resolve(doc);
    };
    root.render(<NewFactionDialog name={name} branch={branch} day={day} onClose={() => finish(null)} onMade={finish} />);
  });
}

/** For a faction picker: ``create={newFaction(branch, day)}``. */
export const newFaction = (branch: string, day: number | null) =>
  ({ label: "faction", make: (name: string) => askNewFaction(name, branch, day) });
