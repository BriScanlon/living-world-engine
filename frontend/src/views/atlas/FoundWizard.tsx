import { useEffect, useState } from "react";
import { api, Spot, NamedDoc } from "../../api";
import { confirmWrite, RefPicker } from "../cardParts";
import { newFaction } from "../NewFaction";
import { Button, cx, ErrorBox, Field, inputCls, Spinner } from "../../ui";
import { PLACE_ICONS, SETTLE_CHIPS, SETTLEMENT_KINDS, POPULATION_GUESS } from "./mapLayers";
import { CataloguePicker } from "./AtPlace";
import { PLACE_KINDS } from "./EditDoc";

/** What a new settlement or stronghold usually has inside it, and who keeps each (the wizard's suggestions). */
const INSIDE_OF: Record<string, string[]> = {
  hamlet: ["inn", "shrine"], village: ["inn", "temple", "smithy", "mill", "market"],
  town: ["tavern", "inn", "temple", "market", "smithy", "guildhall", "barracks"],
  city: ["tavern", "inn", "temple", "market", "guildhall", "barracks", "palace", "library", "warehouse"],
  capital: ["palace", "temple", "market", "guildhall", "barracks", "library", "tavern", "inn"],
  castle: ["keep", "barracks", "chapel", "stables", "gatehouse"], keep: ["barracks", "chapel"],
  fort: ["barracks", "gatehouse", "stables"], tower: [],
};
const KEEPER_OF: Record<string, string> = {
  tavern: "innkeeper", inn: "innkeeper", temple: "priest", shrine: "priest", chapel: "chaplain", smithy: "smith",
  mill: "miller", market: "merchant", guildhall: "guildmaster", barracks: "captain of the guard", palace: "steward",
  library: "librarian", warehouse: "merchant", docks: "harbourmaster", stables: "stablemaster", gatehouse: "gatekeeper",
  keep: "steward",
};
const RULER_OF: Record<string, string> = {
  hamlet: "headman", village: "reeve", town: "mayor", city: "lord mayor", capital: "monarch", castle: "castellan",
  keep: "castellan", fort: "commander", tower: "warden",
};
const ADJ = ["Gilded", "Rusty", "Drowned", "Merry", "Crooked", "Silver", "Sleeping", "Red", "Wandering", "Golden", "Black", "Laughing"];
const NOUN = ["Gull", "Lantern", "Stag", "Kettle", "Boar", "Anchor", "Crown", "Goose", "Hound", "Barrel", "Rose", "Oak"];

/** A first name for a new place inside: inns get a sign, the rest the settlement's name. */
function suggestName(kind: string, town: string, n: number): string {
  if (kind === "tavern" || kind === "inn") return `The ${ADJ[(n * 7 + town.length) % ADJ.length]} ${NOUN[(n * 5 + town.length * 3) % NOUN.length]}`;
  const k = kind.charAt(0).toUpperCase() + kind.slice(1);
  return town ? `${town} ${k}` : k;
}

type WizPlace = { name: string; location_type: string; description: string };
type WizPerson = { name: string; role: string; at: number | null; description: string };
type WizCreature = { name: string; srd_ref: string; count: number; at: number | null };
const WIZ_STEPS = ["The place", "Who rules it", "Places inside", "People and creatures", "Who knows"];

/** "More details…": found a settlement or stronghold whole, step by step, in one save (POST /world/found). */
export function FoundWizard({ start, pos, spot, branch, day, onClose, onFounded }: {
  start: { name: string; kind: string; population: string; holder: string; port: boolean; description: string };
  pos: { lon: number; lat: number }; spot: Spot | null; branch: string; day: number | null;
  onClose: () => void; onFounded: (id: string) => void;
}) {
  const [step, setStep] = useState(0);
  const [name, setName] = useState(start.name);
  const [kind, setKind] = useState(start.kind);
  const [population, setPopulation] = useState(start.population);
  const [port, setPort] = useState(start.port);
  const [description, setDescription] = useState(start.description);
  const [holder, setHolder] = useState(start.holder);
  const [rulerMode, setRulerMode] = useState<"none" | "new" | "existing">("new");
  const [rulerId, setRulerId] = useState("");
  const [ruler, setRuler] = useState({ name: "", role: RULER_OF[start.kind] ?? "ruler", description: "" });
  const [places, setPlaces] = useState<WizPlace[]>([]);
  const [people, setPeople] = useState<WizPerson[]>([]);
  const [creatures, setCreatures] = useState<WizCreature[]>([]);
  const [move, setMove] = useState<string[]>([]);
  const [localsKnow, setLocalsKnow] = useState(true);
  const [party, setParty] = useState<"visited" | "heard" | null>(null);
  const [holders, setHolders] = useState<NamedDoc[]>([]);
  const [movable, setMovable] = useState<NamedDoc[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const settlement = SETTLEMENT_KINDS.includes(kind);
  useEffect(() => {
    api.names(["Faction", "Character"], branch, day).then(setHolders).catch(() => undefined);
    api.names(["Character", "Monster", "Item"], branch, day).then(setMovable).catch(() => undefined);
  }, [branch, day]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    document.addEventListener("keydown", key, true);
    return () => document.removeEventListener("keydown", key, true);
  }, [onClose]);
  const characters = holders.filter((h) => h.type === "Character");
  const where = (at: number | null) => (at === null ? name || "the settlement" : places[at]?.name || `place ${at + 1}`);
  const addPlace = (k: string) => setPlaces((ps) => [...ps, { name: suggestName(k, name.trim(), ps.length), location_type: k, description: "" }]);
  const suggestions = [...(INSIDE_OF[kind] ?? []), ...(settlement && port ? ["docks"] : [])];
  const keepers = () => setPeople((ps) => [...ps, ...places.map((p, i) => ({ name: "", role: KEEPER_OF[p.location_type] ?? "keeper", at: i, description: "" }))
    .filter((n) => !ps.some((p) => p.at === n.at))]);
  const nameless = people.filter((p) => !p.name.trim()).length + places.filter((p) => !p.name.trim()).length;
  const found = async () => {
    if (!confirmWrite("Founding the place")) return;
    setBusy(true); setErr(null);
    try {
      const place: Record<string, unknown> = { name: name.trim(), location_type: kind, lon: pos.lon, lat: pos.lat };
      if (population.trim()) place.population = population.trim();
      if (description.trim()) place.description = description.trim();
      if (holder) place.controller = holder;
      if (settlement && port) place.tags = ["port"];
      const r = await api.found({
        place, branch, day, locals_know: localsKnow, party, move,
        ruler: rulerMode === "existing" && rulerId ? { id: rulerId }
          : rulerMode === "new" && ruler.name.trim() ? { name: ruler.name.trim(), role: ruler.role.trim(), description: ruler.description.trim() } : null,
        places: places.filter((p) => p.name.trim()).map((p) => ({ ...p, name: p.name.trim() })),
        // a person or creature's "at" points into the places as saved: drop the nameless ones from the count
        people: people.filter((p) => p.name.trim()).map((p) => ({ ...p, name: p.name.trim(), at: reindex(p.at) })),
        creatures: creatures.filter((c) => c.name.trim()).map((c) => ({ ...c, at: reindex(c.at) })),
      });
      onFounded(r.id);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const reindex = (at: number | null) => {
    if (at === null || !places[at]?.name.trim()) return null;
    return places.slice(0, at).filter((p) => p.name.trim()).length;
  };
  const row = "grid gap-1.5 rounded-lg border border-ink-700 bg-ink-900/60 p-2";
  const rm = (fn: () => void) => <button type="button" aria-label="Remove" className="px-1 text-ink-500 hover:text-red-300" onClick={fn}>✕</button>;
  const whereSelect = (at: number | null, set: (v: number | null) => void) => (
    <select className={inputCls} value={at ?? ""} onChange={(e) => set(e.target.value === "" ? null : Number(e.target.value))}>
      <option value="">{name || "The settlement"} itself</option>
      {places.map((p, i) => <option key={i} value={i}>{p.name || `place ${i + 1}`}</option>)}
    </select>
  );
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink-950/70 p-3" role="dialog" aria-label="Found a settlement">
      <div className="flex max-h-[92vh] w-full max-w-xl flex-col rounded-xl border border-ink-600 bg-ink-900 shadow-2xl">
        <div className="flex items-center justify-between gap-2 border-b border-ink-700 px-4 py-3">
          <h3 className="font-display text-lg text-ink-100">{PLACE_ICONS[kind] ?? "🏘️"} Found {name.trim() || `a ${kind}`}</h3>
          <button type="button" aria-label="Close" className="rounded px-2 text-ink-400 hover:text-ink-100" onClick={onClose}>✕</button>
        </div>
        <ol className="flex flex-wrap gap-1 px-4 pt-3 text-[11px]">
          {WIZ_STEPS.map((s, i) => (
            <li key={s}>
              <button type="button" onClick={() => setStep(i)} disabled={!name.trim()}
                className={cx("rounded-full px-2 py-0.5 ring-1", i === step ? "bg-amber-500 text-ink-950 ring-amber-400"
                  : i < step ? "bg-ink-800 text-amber-200 ring-ink-600" : "bg-ink-800 text-ink-400 ring-ink-700")}>
                {i + 1}. {s}
              </button>
            </li>
          ))}
        </ol>
        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 py-3">
          {step === 0 && <>
            <Field label="Name">
              <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} placeholder="Harrowmere" />
            </Field>
            <Field label="Kind">
              <div className="flex flex-wrap gap-1">
                {SETTLE_CHIPS.map(([k, icon]) => (
                  <button key={k} type="button" onClick={() => { setKind(k); setRuler((r) => ({ ...r, role: RULER_OF[k] ?? r.role })); }}
                    className={cx("rounded-full px-2 py-0.5 text-xs ring-1", kind === k
                      ? "bg-amber-500 text-ink-950 ring-amber-400" : "bg-ink-800 text-amber-200 ring-amber-900/60 hover:ring-ink-500")}>
                    {icon} {k}
                  </button>
                ))}
              </div>
            </Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label="People">
                <input className={inputCls} type="number" min={0} value={population} placeholder={String(POPULATION_GUESS[kind] ?? "")}
                  onChange={(e) => setPopulation(e.target.value)} />
              </Field>
              {settlement && (
                <label className="mt-5 flex items-center gap-2 text-xs text-ink-300">
                  <input type="checkbox" className="accent-amber-500" checked={port} onChange={(e) => setPort(e.target.checked)} /> A port
                </label>
              )}
            </div>
            <Field label="Description">
              <textarea className={cx(inputCls, "min-h-[5rem]")} value={description} onChange={(e) => setDescription(e.target.value)}
                placeholder="What it looks like, what it lives on, what it's known for, what's wrong there…" />
            </Field>
          </>}
          {step === 1 && <>
            <Field label="Held by" hint={spot?.holder ? `${spot.holder.name} holds this province` : "A faction or a person; empty: its ruler holds it"}>
              <RefPicker value={holder} choices={holders} onChange={setHolder} create={newFaction(branch, day)} />
            </Field>
            <Field label="Ruler">
              <div className="flex flex-wrap gap-1">
                {([["new", "Someone new"], ["existing", "Someone already in the world"], ["none", "Nobody in particular"]] as const).map(([m, l]) => (
                  <button key={m} type="button" onClick={() => setRulerMode(m)}
                    className={cx("rounded-full px-2 py-0.5 text-xs ring-1", rulerMode === m ? "bg-amber-500 text-ink-950 ring-amber-400" : "bg-ink-800 text-ink-200 ring-ink-700")}>
                    {l}
                  </button>
                ))}
              </div>
            </Field>
            {rulerMode === "new" && (
              <div className={row}>
                <div className="grid grid-cols-2 gap-1.5">
                  <input className={inputCls} value={ruler.name} placeholder="Name" onChange={(e) => setRuler({ ...ruler, name: e.target.value })} />
                  <input className={inputCls} value={ruler.role} placeholder="Title" onChange={(e) => setRuler({ ...ruler, role: e.target.value })} />
                </div>
                <textarea className={cx(inputCls, "min-h-[3rem]")} value={ruler.description} placeholder="Who they are, what they want…"
                  onChange={(e) => setRuler({ ...ruler, description: e.target.value })} />
                <p className="text-[11px] text-ink-500">Lives in {name || "the place"}{holder.startsWith("Faction/") ? `, serves ${holders.find((h) => h.id === holder)?.name}` : ""}.</p>
              </div>
            )}
            {rulerMode === "existing" && <RefPicker value={rulerId} choices={characters} onChange={setRulerId} />}
          </>}
          {step === 2 && <>
            <div className="flex flex-wrap gap-1">
              {suggestions.map((k) => (
                <button key={k} type="button" onClick={() => addPlace(k)}
                  className="rounded-full bg-ink-800 px-2 py-0.5 text-xs text-ink-200 ring-1 ring-ink-700 hover:ring-ink-500">
                  ＋ {PLACE_ICONS[k] ?? ""} {k}
                </button>
              ))}
              <button type="button" onClick={() => addPlace("place")}
                className="rounded-full bg-ink-800 px-2 py-0.5 text-xs text-ink-200 ring-1 ring-ink-700 hover:ring-ink-500">＋ other</button>
            </div>
            {!places.length && <p className="text-xs text-ink-500">Nothing inside yet: tap a kind above. You can add more later from its card.</p>}
            {places.map((p, i) => (
              <div key={i} className={row}>
                <div className="flex items-center gap-1.5">
                  <input className={cx(inputCls, "min-w-0 flex-[2]")} value={p.name} placeholder="Name"
                    onChange={(e) => setPlaces(places.map((q, j) => (j === i ? { ...q, name: e.target.value } : q)))} />
                  <input className={cx(inputCls, "min-w-0 flex-1")} list="place-kinds" value={p.location_type}
                    onChange={(e) => setPlaces(places.map((q, j) => (j === i ? { ...q, location_type: e.target.value } : q)))} />
                  {rm(() => {
                    setPlaces(places.filter((_, j) => j !== i));
                    const shift = (at: number | null) => (at === null || at === i ? null : at > i ? at - 1 : at);
                    setPeople(people.map((q) => ({ ...q, at: shift(q.at) })));
                    setCreatures(creatures.map((q) => ({ ...q, at: shift(q.at) })));
                  })}
                </div>
                <input className={inputCls} value={p.description} placeholder="A line about it (optional)"
                  onChange={(e) => setPlaces(places.map((q, j) => (j === i ? { ...q, description: e.target.value } : q)))} />
              </div>
            ))}
            <datalist id="place-kinds">{PLACE_KINDS.map((k) => <option key={k} value={k} />)}</datalist>
          </>}
          {step === 3 && <>
            <div className="flex flex-wrap gap-1.5">
              <Button onClick={() => setPeople([...people, { name: "", role: "", at: null, description: "" }])}>＋ Person</Button>
              {!!places.length && <Button onClick={keepers} title="One person for each place inside, with the usual role">＋ Someone to run each place</Button>}
              <Button onClick={() => setCreatures([...creatures, { name: "", srd_ref: "", count: 1, at: null }])}>＋ Creatures</Button>
            </div>
            {people.map((p, i) => (
              <div key={`p${i}`} className={row}>
                <div className="flex items-center gap-1.5">
                  <input className={cx(inputCls, "min-w-0 flex-[2]")} value={p.name} placeholder={`Name (${p.role || "person"})`}
                    onChange={(e) => setPeople(people.map((q, j) => (j === i ? { ...q, name: e.target.value } : q)))} />
                  <input className={cx(inputCls, "min-w-0 flex-1")} value={p.role} placeholder="Role"
                    onChange={(e) => setPeople(people.map((q, j) => (j === i ? { ...q, role: e.target.value } : q)))} />
                  {rm(() => setPeople(people.filter((_, j) => j !== i)))}
                </div>
                {whereSelect(p.at, (v) => setPeople(people.map((q, j) => (j === i ? { ...q, at: v } : q))))}
              </div>
            ))}
            {creatures.map((c, i) => (
              <div key={`c${i}`} className={row}>
                <div className="flex items-center gap-1.5">
                  <div className="flex-1">
                    <CataloguePicker value={c.srd_ref} kind="monster"
                      onChange={(v) => setCreatures(creatures.map((q, j) => (j === i ? { ...q, srd_ref: v, name: q.name || v.replace(/^(srd|home):/, "").replace(/[-_]/g, " ").replace(/\b\w/g, (m) => m.toUpperCase()) } : q)))} />
                  </div>
                  <input className={cx(inputCls, "!w-16 shrink-0")} type="number" min={1} value={c.count}
                    onChange={(e) => setCreatures(creatures.map((q, j) => (j === i ? { ...q, count: Math.max(1, Number(e.target.value) || 1) } : q)))} />
                  {rm(() => setCreatures(creatures.filter((_, j) => j !== i)))}
                </div>
                <div className="grid grid-cols-2 gap-1.5">
                  <input className={inputCls} value={c.name} placeholder="Name (Wolves, the Old Wyrm…)"
                    onChange={(e) => setCreatures(creatures.map((q, j) => (j === i ? { ...q, name: e.target.value } : q)))} />
                  {whereSelect(c.at, (v) => setCreatures(creatures.map((q, j) => (j === i ? { ...q, at: v } : q))))}
                </div>
              </div>
            ))}
            <Field label="Move here" hint="People, creatures or things already in the world that are here from this day">
              <RefPicker value="" choices={movable.filter((m) => !move.includes(m.id))} onChange={(v) => v && setMove([...move, v])} />
            </Field>
            {!!move.length && (
              <div className="flex flex-wrap gap-1">
                {move.map((id) => (
                  <span key={id} className="rounded-full bg-ink-800 px-2 py-0.5 text-xs text-ink-200 ring-1 ring-ink-700">
                    {movable.find((m) => m.id === id)?.name ?? id} {rm(() => setMove(move.filter((x) => x !== id)))}
                  </span>
                ))}
              </div>
            )}
          </>}
          {step === 4 && <>
            <label className="flex items-start gap-2 text-sm text-ink-200"
              title="Forecasts only use what someone knows">
              <input type="checkbox" className="mt-1 accent-amber-500" checked={localsKnow} onChange={(e) => setLocalsKnow(e.target.checked)} />
              <span>Everyone who lives there{holder ? ", and whoever holds it," : ""} knows of it and the places inside it
                <span className="block text-[11px] text-ink-500">Forecasts only use what someone knows: without this, no one would act on it.</span></span>
            </label>
            <Field label="The players">
              <div className="flex flex-wrap gap-1">
                {([[null, "Don't know of it"], ["heard", "Have heard of it"], ["visited", "Have been there"]] as const).map(([v, l]) => (
                  <button key={l} type="button" onClick={() => setParty(v)}
                    className={cx("rounded-full px-2 py-0.5 text-xs ring-1", party === v ? "bg-amber-500 text-ink-950 ring-amber-400" : "bg-ink-800 text-ink-200 ring-ink-700")}>
                    {l}
                  </button>
                ))}
              </div>
            </Field>
            <div className="rounded-lg border border-ink-700 bg-ink-900/60 p-3 text-xs text-ink-300">
              <p className="mb-1 font-medium text-ink-100">{PLACE_ICONS[kind] ?? ""} {name || "—"}, a {kind}{population ? ` of ${population}` : ""}{settlement && port ? ", a port" : ""}</p>
              <ul className="list-disc space-y-0.5 pl-4">
                {holder && <li>Held by {holders.find((h) => h.id === holder)?.name ?? holder}</li>}
                {rulerMode === "new" && ruler.name.trim() && <li>Ruled by {ruler.name}, {ruler.role}</li>}
                {rulerMode === "existing" && rulerId && <li>Ruled by {characters.find((c) => c.id === rulerId)?.name}</li>}
                {places.filter((p) => p.name.trim()).map((p, i) => <li key={i}>{p.name} ({p.location_type})</li>)}
                {people.filter((p) => p.name.trim()).map((p, i) => <li key={`p${i}`}>{p.name}{p.role ? `, ${p.role}` : ""} at {where(p.at)}</li>)}
                {creatures.filter((c) => c.name.trim()).map((c, i) => <li key={`c${i}`}>{c.count} × {c.name} at {where(c.at)}</li>)}
                {move.map((id) => <li key={id}>{movable.find((m) => m.id === id)?.name} moves here</li>)}
              </ul>
              {nameless > 0 && <p className="mt-1 text-amber-300">{nameless} without a name will be left out.</p>}
              <p className="mt-1 text-ink-500">From day {day ?? "now"}. One save.</p>
            </div>
          </>}
          <ErrorBox error={err} />
        </div>
        <div className="flex items-center gap-2 border-t border-ink-700 px-4 py-3">
          <Button variant="ghost" onClick={() => (step ? setStep(step - 1) : onClose())} disabled={busy}>{step ? "← Back" : "Cancel"}</Button>
          <div className="flex-1" />
          {busy && <Spinner />}
          {step < WIZ_STEPS.length - 1 && <Button onClick={() => setStep(step + 1)} disabled={!name.trim()}>Next →</Button>}
          <Button variant="primary" onClick={found} disabled={busy || !name.trim()}>Found {name.trim() || "it"}</Button>
        </div>
      </div>
    </div>
  );
}
