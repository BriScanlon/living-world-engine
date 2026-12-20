// A new person, creature or thing at a place: from a place card's Who's here / Creatures / Things, or the codex.
import { useEffect, useState } from "react";
import { api, CatalogueHit, NamedDoc } from "../api";
import { Button, cx, ErrorBox, Field, inputCls, Spinner } from "../ui";
import { confirmWrite, RefPicker } from "./cardParts";
import { MotiveDraft, MotiveLine, motiveOf, NO_MOTIVE } from "./Motives";
import { newFaction } from "./NewFaction";

export type AtKind = "Character" | "Monster" | "Item";
export const AT_NOUN: Record<AtKind, string> = { Character: "person", Monster: "creature", Item: "thing" };

export function NewAtPlace({ kind, place, name: start, srd, branch, day, onBack, onDone }: {
  kind: AtKind; place: { id: string; name: string }; name: string; srd: CatalogueHit | null; branch: string;
  day: number | null; onBack: () => void; onDone: () => void;
}) {
  const [v, setV] = useState<Record<string, string>>({ name: start, count: "1", challenge: srd?.cr ?? "", rarity: srd?.rarity ?? "" });
  const [species, setSpecies] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const person = kind === "Character";
  const [faction, setFaction] = useState("");
  const [factions, setFactions] = useState<NamedDoc[]>([]);
  const [others, setOthers] = useState<NamedDoc[]>([]);
  const [motive, setMotive] = useState<MotiveDraft>(NO_MOTIVE);
  const [known, setKnown] = useState(person);
  useEffect(() => {
    if (!person) return;
    api.catalogue("", "species").then((h) => setSpecies(h.map((x) => x.name))).catch(() => undefined);
    api.names(["Faction"], branch, day).then(setFactions).catch(() => undefined);
    api.names(["Character", "Faction", "Location", "Item", "Monster"], branch, day).then(setOthers).catch(() => undefined);
  }, [person, branch, day]);
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setV((o) => ({ ...o, [k]: e.target.value }));
  const save = async () => {
    if (!(await confirmWrite(`Adding ${v.name.trim()}`))) return;
    setBusy(true); setErr(null);
    try {
      const fields: Record<string, unknown> = { name: v.name.trim(), location: place.id };
      const keep = kind === "Character" ? ["role", "species", "description"] : kind === "Monster"
        ? ["count", "challenge", "description"] : ["item_type", "rarity", "description"];
      for (const k of keep) if ((v[k] ?? "").trim()) fields[k] = v[k].trim();
      if (srd) fields.srd_ref = srd.id;
      if (person && faction) fields.faction = faction;
      await api.addDoc({ type: kind, fields, branch, day, locals_know: known, motive: person ? motiveOf(motive) : null });
      onDone();
    } catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  };
  return (
    <div className="mt-1 space-y-2 rounded-lg border border-ink-700 bg-ink-950/50 p-2.5">
      <div className="text-xs font-medium uppercase tracking-wide text-ink-400">
        A new {AT_NOUN[kind]} in {place.name}{srd ? <> · from {srd.homebrew ? "your homebrew" : "the SRD"}: {srd.name}</> : null}
      </div>
      <Field label="Name"><input className={inputCls} value={v.name} onChange={set("name")} autoFocus /></Field>
      {kind === "Character" && <>
        <Field label="Role" hint="What they do here: innkeeper, priest, smuggler…"><input className={inputCls} value={v.role ?? ""} onChange={set("role")} /></Field>
        <Field label="Species">
          <input className={inputCls} list="at-species" value={v.species ?? ""} onChange={set("species")} />
          <datalist id="at-species">{species.map((s) => <option key={s} value={s} />)}</datalist>
        </Field>
        <Field label="Faction"><RefPicker value={faction} choices={factions} onChange={setFaction} placeholder="None"
          create={newFaction(branch, day)} /></Field>
        <MotiveLine value={motive} choices={others} onChange={setMotive} />
      </>}
      {kind === "Monster" && (
        <div className="grid grid-cols-2 gap-2">
          <Field label="How many"><input className={inputCls} type="number" min={1} value={v.count} onChange={set("count")} /></Field>
          <Field label="Challenge rating"><input className={inputCls} value={v.challenge} onChange={set("challenge")} placeholder="1/4" /></Field>
        </div>
      )}
      {kind === "Item" && (
        <div className="grid grid-cols-2 gap-2">
          <Field label="Kind of thing"><input className={inputCls} value={v.item_type ?? ""} onChange={set("item_type")} placeholder="weapon, letter…" /></Field>
          <Field label="Rarity"><input className={inputCls} value={v.rarity} onChange={set("rarity")} /></Field>
        </div>
      )}
      <Field label="Description">
        <textarea className={cx(inputCls, "min-h-[3.5rem]")} value={v.description ?? ""} onChange={set("description")} />
      </Field>
      <label className="flex items-start gap-2 text-xs text-ink-300">
        <input type="checkbox" className="mt-0.5 accent-amber-500" checked={known} onChange={(e) => setKnown(e.target.checked)} />
        <span>Known in {place.name}{person ? " and by their faction" : ""}: its people and factions know of {person ? "them" : "it"}
          {" "}(forecasts only use what someone knows)</span>
      </label>
      <ErrorBox error={err} />
      <div className="flex items-center gap-2">
        <Button variant="primary" onClick={save} disabled={busy || !v.name.trim()}>Add</Button>
        <Button variant="ghost" onClick={onBack} disabled={busy}>Back</Button>
        {busy && <Spinner />}
      </div>
    </div>
  );
}
