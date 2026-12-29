import { MATERIALS } from "../MapKey";
import { useEffect, useMemo, useState } from "react";
import { api, NamedDoc, PlaceDetail } from "../../api";
import { confirmWrite, RefPicker } from "../cardParts";
import { Sheet } from "../../dialogs";
import { newFaction } from "../NewFaction";
import { Button, cx, ErrorBox, Field, inputCls, Spinner } from "../../ui";
import { PLACE_ICONS, KIND_CHIPS } from "./kinds";
import { CataloguePicker } from "./AtPlace";
import { Icon, Plus, X } from "../../icons";

const FIELD_LABELS: Record<string, string> = {
  char_class: "Class", location_type: "Kind", is_major: "Major figure", controller: "Held by", kind: "Kind (npc, pc)",
  headquarters: "Seat", parent: "Inside (the place it's part of)", srd_ref: "Stat block (SRD or homebrew)", location: "Where", challenge: "Challenge rating", count: "How many", item_type: "Item type",
};
export const PLACE_KINDS = [...new Set(["district", "ward", "quarter", "street", "market", "building",
  ...KIND_CHIPS, ...Object.keys(PLACE_ICONS)])];

/** Add a place inside this one: a district of a city, a tavern in a district, a hideout under a warehouse. */
export function AddPlace({ parent, branch, day, onAdded }: {
  parent: PlaceDetail; branch: string; day: number | null; onAdded: (id: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [kind, setKind] = useState(["capital", "city", "town", "village", "hamlet"].includes(parent.kind ?? "") ? "district" : "building");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  if (!open) {
    return (
      <button type="button" onClick={() => setOpen(true)}
        className="mt-2 text-sm text-ember-300 hover:underline" title="A district, a street, a tavern, a hideout…">
        <Icon of={Plus} /> Add a place in {parent.name}
      </button>
    );
  }
  const save = async () => {
    if (!(await confirmWrite("Adding the place"))) return;
    setBusy(true); setErr(null);
    try {
      const fields: Record<string, unknown> = { name: name.trim(), location_type: kind.trim(), parent: parent.id };
      if (description.trim()) fields.description = description.trim();
      const { id } = await api.addDoc({ type: "Location", fields, branch, day });
      setOpen(false); setName(""); setDescription("");
      onAdded(id);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="mt-3 space-y-2 rounded-lg border border-ink-700 bg-ink-950/50 p-2.5">
      <div className="text-xs font-medium uppercase tracking-wide text-ink-400">A new place in {parent.name}</div>
      <Field label="Name">
        <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} autoFocus />
      </Field>
      <Field label="Kind" hint="Districts, wards and quarters name the districts on our own plans of the town">
        <input className={inputCls} list="place-kinds" value={kind} onChange={(e) => setKind(e.target.value)} />
        <datalist id="place-kinds">{PLACE_KINDS.map((k) => <option key={k} value={k} />)}</datalist>
      </Field>
      <Field label="Description">
        <textarea className={cx(inputCls, "min-h-[4rem]")} value={description} onChange={(e) => setDescription(e.target.value)}
          placeholder="What it's like, who lives or meets there…" />
      </Field>
      <ErrorBox error={err} />
      <div className="flex items-center gap-2">
        <Button variant="primary" onClick={save} disabled={busy || !name.trim()}>Add</Button>
        <Button variant="ghost" onClick={() => setOpen(false)} disabled={busy}>Cancel</Button>
        {busy && <Spinner />}
      </div>
      <p className="text-[11px] text-ink-500">
        It exists from day {day ?? "now"}. To move a place that's already here into it, open that place and Edit its "Inside".
      </p>
    </div>
  );
}

const LONG_FIELDS = new Set(["description", "personality", "summary", "consequences"]);
/** Fields whose values are one of a few (graph/edit.py checks them too). */
const FIELD_CHOICES: Record<string, [string, string][]> = {
  magic: [["open", "Open: magic shops as usual"], ["distrusted", "Distrusted: a quarter of the magic shops"],
    ["shunned", "Shunned: no magic shops in its places"]],
  tax_burden: [["light", "Light: half the taxes, its places prosper"], ["normal", "Normal"],
    ["heavy", "Heavy: 1.5x the taxes, its places slip"], ["war", "War footing: 2x the taxes, its places grow poor"]],
  building_style: [["", "From its description"], ["volcanic_citadel", "Volcanic citadel: cut grey stone, terraces, hot springs"],
    ["moon_elf", "Moon elves: stone carved as trees, set into the land"], ["high_elf", "High (sun) elves: marble, spires, pools"],
    ["wood_elf", "Wood elves: tree houses and rope bridges"], ["dwarf", "Dwarves: granite and basalt halls"],
    ["halfling", "Halflings: burrows and cottages"], ["gnome", "Gnomes: copper roofs and tinker towers"],
    ["orc", "Orcs: hide tents and scrap shacks"], ["lizardfolk", "Lizardfolk: reed huts on stilts"],
    ["necropolis", "Necropolis: tombs and mausoleums"], ["arcane", "Arcane: pale towers and glowing runes"]],
  produces: [["", "Nothing"], ...MATERIALS.map(([m, icon]) => [m, `${icon} ${m}`] as [string, string])],
};
const FIELD_HINTS: Record<string, string> = {
  treasury: "Gold pieces. Left empty, it's worked out from Resources.",
  resources: "Means, 0-100, a log scale of the treasury (prompts and battles read it). Set the treasury instead.",
  other_income: "gp a day besides taxes: mines, tribute, tolls, a patron.",
  building_style: "How the places it holds look on battle maps. Left empty, it's read from their descriptions.",
  produces: "For a mine, quarry, lumber camp, fishery or farm: it adds 200 gp a day of this to its province (at its fortunes).",
  wage: "gp a trooper a day: 0.2 untrained (the default), 2 trained, more for an elite guard.",
};
const fieldLabel = (f: string) => FIELD_LABELS[f] ?? f.charAt(0).toUpperCase() + f.slice(1).replace(/_/g, " ");
export const shown = (v: unknown) => (Array.isArray(v) ? v.join(", ") : v == null ? "" : String(v));

/** The DM's edit form for anything in the world: the fields the engine lets them change, saved as one commit. */
export function EditDoc({ detail, branch, day, bar, onSaved, onCancel }: {
  detail: PlaceDetail; branch: string; day: number | null; bar: React.ReactNode; onSaved: () => void; onCancel: () => void;
}) {
  // a place's spot is set by dragging its pin (Move), not typed
  const kinds = useMemo(() => Object.fromEntries(Object.entries(detail.editable ?? {}).filter(([f]) => f !== "lon" && f !== "lat")), [detail]);
  const start = useMemo(() => Object.fromEntries(Object.keys(kinds).map((f) => [f, shown(detail.fields?.[f])])), [kinds, detail]);
  const [vals, setVals] = useState<Record<string, string>>(start);
  const [choices, setChoices] = useState<Record<string, NamedDoc[]>>({});
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    const types = [...new Set(Object.values(kinds).filter((k) => k.startsWith("ref:")).flatMap((k) => k.slice(4).split("|")))];
    if (!types.length) return;
    api.names(types, branch, day).then((docs) => {
      const out: Record<string, NamedDoc[]> = {};
      for (const [f, k] of Object.entries(kinds)) {
        if (!k.startsWith("ref:")) continue;
        const allowed = k.slice(4).split("|");
        out[f] = docs.filter((d) => allowed.includes(d.type) && d.id !== detail.id);
      }
      setChoices(out);
    }).catch((e) => setErr(e.message));
  }, [kinds, detail.id, branch, day]);
  const save = async () => {
    const changes: Record<string, unknown> = {};
    for (const [f, k] of Object.entries(kinds)) {
      if (vals[f] === start[f]) continue;
      changes[f] = k === "bool" ? vals[f] === "true" : k === "list" ? vals[f].split(",").map((x) => x.trim()).filter(Boolean) : vals[f];
    }
    if (!Object.keys(changes).length) { onSaved(); return; }
    if (!(await confirmWrite("Saving the changes"))) return;
    setBusy(true); setErr(null);
    try {
      await api.editDoc(detail.id, { changes, branch, day });
      onSaved();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };
  const set = (f: string, v: string) => setVals((o) => ({ ...o, [f]: v }));
  return (
    <Sheet open onClose={onCancel} label={`Edit ${detail.name}`}>
      <div className="border-b border-ink-800 px-4 pb-2 pt-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="font-display text-lg text-ink-100">Edit {detail.name}</h2>
          <button type="button" aria-label="Close without saving" className="rounded px-2 text-ink-400 hover:text-ink-100" onClick={onCancel}><Icon of={X} /></button>
        </div>
        {bar}
      </div>
      <div className="flex-1 space-y-2 overflow-y-auto px-4 py-3">
      {Object.entries(kinds).map(([f, k], i) => (
        <Field key={f} label={fieldLabel(f)}
          hint={f === "controller" ? `From day ${day ?? "now"}: the old holder's hold ends then.` : k === "list" ? "Separate with commas" : FIELD_HINTS[f]}>
          {k.startsWith("ref:") ? (
            <RefPicker value={vals[f]} choices={choices[f] ?? []} onChange={(v) => set(f, v)}
              create={k.includes("Faction") ? newFaction(branch, day) : undefined} />
          ) : k === "catalogue" ? (
            <CataloguePicker value={vals[f]} kind={detail.type === "Item" ? "item" : "monster"} onChange={(v) => set(f, v)} />
          ) : FIELD_CHOICES[f] ? (
            <select className={inputCls} value={vals[f] || ""} onChange={(e) => set(f, e.target.value)}>
              <option value="">(normal)</option>
              {FIELD_CHOICES[f].map(([v, label]) => <option key={v} value={v}>{label}</option>)}
            </select>
          ) : k === "bool" ? (
            <select className={inputCls} value={vals[f] === "true" ? "true" : "false"} onChange={(e) => set(f, e.target.value)}>
              <option value="false">No</option>
              <option value="true">Yes</option>
            </select>
          ) : LONG_FIELDS.has(f) ? (
            <textarea className={cx(inputCls, "min-h-[5rem]")} value={vals[f]} onChange={(e) => set(f, e.target.value)} />
          ) : (
            <input className={inputCls} type={k === "int" || k === "float" ? "number" : "text"} step={k === "float" ? "any" : undefined}
              value={vals[f]} autoFocus={i === 0}
              onChange={(e) => set(f, e.target.value)} />
          )}
        </Field>
      ))}
      </div>
      <div className="space-y-2 border-t border-ink-800 px-4 py-3">
        <ErrorBox error={err} />
        <div className="flex items-center gap-2">
          <Button variant="primary" onClick={save} disabled={busy}>Save</Button>
          <Button variant="ghost" onClick={onCancel} disabled={busy}>Cancel</Button>
          {busy && <Spinner />}
        </div>
      </div>
    </Sheet>
  );
}
