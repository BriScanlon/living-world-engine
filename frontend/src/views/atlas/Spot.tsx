import { MATERIALS } from "../MapKey";
import { useEffect, useRef, useState } from "react";
import maplibregl, { Map as MlMap } from "maplibre-gl";
import { api, Spot, NamedDoc } from "../../api";
import { confirmWrite, RefPicker } from "../cardParts";
import { newFaction } from "../NewFaction";
import { Button, cx, ErrorBox, Field, inputCls, Spinner } from "../../ui";
import { PLACE_ICONS, WORKINGS, KIND_CHIPS, SETTLE_CHIPS, SETTLEMENT_KINDS, HELD_KINDS, POPULATION_GUESS, kindAt } from "./mapLayers";
import { FoundWizard } from "./FoundWizard";
import { PLACE_KINDS } from "./EditDoc";
import { GameIcon, Icon, Plus, X } from "../../icons";

/** Right-click or long-press on the globe: what to do at that spot. */
export function SpotMenu({ at, onAdd, onLocalMap, onDungeon, onClose }: {
  at: { x: number; y: number }; onAdd: () => void; onLocalMap: (battle: boolean) => void; onDungeon: () => void;
  onClose: () => void;
}) {
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [onClose]);
  const item = "block w-full px-3 py-2 text-left text-sm text-ink-100 hover:bg-ink-700";
  return (
    <>
      <div className="absolute inset-0 z-20" onClick={onClose} onContextMenu={(e) => { e.preventDefault(); onClose(); }} />
      <div role="menu" className="absolute z-30 w-48 overflow-hidden rounded-lg border border-ink-600 bg-ink-900 shadow-xl shadow-black/60"
        style={{ left: `min(${at.x}px, calc(100% - 12.5rem))`, top: `min(${at.y}px, calc(100% - 12rem))` }}>
        <button role="menuitem" className={item} onClick={onAdd}><Icon of={Plus} /> Add a place here</button>
        <button role="menuitem" className={item} onClick={onDungeon}
          title="A lair, warren, crypt, hideout... planned level by level, stocked for the party, drawn for your tabletop"><GameIcon name="dungeon-gate" /> Dungeon here…</button>
        <button role="menuitem" className={item} onClick={() => onLocalMap(true)}
          title="Built from the town's plan, or from the atlas out in the country, then painted (a few minutes)"><GameIcon name="crossed-swords" /> Battle map here</button>
        <button role="menuitem" className={item} onClick={() => onLocalMap(false)}
          title="Everything that can be made here: a town's plan, battle maps (one or a whole area), a painting from the words"><GameIcon name="treasure-map" /> Local map here…</button>
        <button role="menuitem" className={cx(item, "text-ink-400")} onClick={onClose}>Cancel</button>
      </div>
    </>
  );
}

/** A pin the DM can drag on the globe while a panel is open (adding or moving a place). */
function useDragPin(mapRef: React.MutableRefObject<MlMap | null>, start: { lon: number; lat: number },
  onDrop: (p: { lon: number; lat: number }) => void) {
  const drop = useRef(onDrop);
  drop.current = onDrop;
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const m = new maplibregl.Marker({ draggable: true, color: "#f0ad4e" }).setLngLat([start.lon, start.lat]).addTo(map);
    m.on("dragend", () => { const p = m.getLngLat(); drop.current({ lon: +p.lng.toFixed(6), lat: +p.lat.toFixed(6) }); });
    return () => { m.remove(); };
  }, [mapRef, start.lon, start.lat]);
}

const panelCls = "absolute inset-x-2 bottom-2 z-20 max-h-[70%] overflow-y-auto rounded-xl border border-ink-600 bg-ink-900/95 p-3 shadow-2xl shadow-black/60 sm:inset-x-auto sm:left-3 sm:w-80";

/** "Add a place here": a name and a kind, inside the town (and district) under the pin, at the pin's own spot. */
export function AddHere({ at, mapRef, branch, day, onClose, onAdded }: {
  at: { lon: number; lat: number }; mapRef: React.MutableRefObject<MlMap | null>; branch: string; day: number | null;
  onClose: () => void; onAdded: (id: string) => void;
}) {
  const [pos, setPos] = useState(at);
  const [spot, setSpot] = useState<Spot | null>(null);
  const [name, setName] = useState("");
  const [kind, setKind] = useState("");
  const [inside, setInside] = useState("");
  const [description, setDescription] = useState("");
  const [locals, setLocals] = useState(true);
  const [population, setPopulation] = useState("");
  const [holder, setHolder] = useState("");
  const [holders, setHolders] = useState<NamedDoc[]>([]);
  const [port, setPort] = useState(false);
  const [wizard, setWizard] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const chose = useRef({ kind: false, inside: false, holder: false, port: false });  // the DM's picks stay when the pin moves
  const held = HELD_KINDS.includes(kind.trim()), settlement = SETTLEMENT_KINDS.includes(kind.trim());
  const working = WORKINGS[kind.trim()];
  const [produces, setProduces] = useState("");
  useEffect(() => {
    if (held && !holders.length) api.names(["Faction", "Character"], branch, day).then(setHolders).catch(() => undefined);
  }, [held, branch, day]); // eslint-disable-line react-hooks/exhaustive-deps
  const pickKind = (k: string) => {
    chose.current.kind = true;
    setKind(k);
    if (HELD_KINDS.includes(k) && !chose.current.inside) setInside("");  // a new town or castle stands on its own
  };
  useDragPin(mapRef, at, setPos);
  useEffect(() => {
    let live = true;
    api.spot(pos.lon, pos.lat, branch, day).then((s) => {
      if (!live) return;
      setSpot(s);
      if (!chose.current.inside || !s.inside.some((p) => p.id === inside))
        setInside(chose.current.kind && HELD_KINDS.includes(kind) ? "" : s.inside[0]?.id ?? "");
      if (!chose.current.kind) setKind(kindAt(s));
      if (!chose.current.holder) setHolder(s.holder?.id ?? "");
      if (!chose.current.port) setPort(s.coast_km != null && s.coast_km < 1.5);
    }).catch((e) => live && setErr((e as Error).message));
    return () => { live = false; };
  }, [pos, branch, day]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape" && !wizard) onClose(); };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [onClose, wizard]);
  const save = async () => {
    if (!(await confirmWrite("Adding the place"))) return;
    setBusy(true); setErr(null);
    try {
      const fields: Record<string, unknown> = { name: name.trim(), location_type: kind.trim() || "place", lon: pos.lon, lat: pos.lat };
      if (inside) fields.parent = inside;
      if (description.trim()) fields.description = description.trim();
      if (working) fields.produces = produces || working;
      if (held) {
        if (population.trim()) fields.population = population.trim();
        if (holder) fields.controller = holder;
        if (settlement && port) fields.tags = ["port"];
      }
      const r = await api.addDoc({ type: "Location", fields, branch, day, locals_know: (!!inside || (held && !!holder)) && locals });
      onAdded(r.id);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const where = !spot ? null
    : spot.settlement
      ? [`In ${spot.settlement.name}`, spot.district?.name, spot.building ? `on a ${spot.building.kind}` : null].filter(Boolean).join(" · ")
      : spot.province ? `Out in ${spot.province.name}, in no town` : spot.on_land ? "Open country" : "At sea";
  return (
    <div className={panelCls} role="dialog" aria-label="Add a place here">
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-display text-base text-ink-100">A new place</h3>
        <button type="button" aria-label="Close" className="rounded px-2 text-ink-400 hover:text-ink-100" onClick={onClose}><Icon of={X} /></button>
      </div>
      <p className="mb-2 text-xs text-ink-400">{where ?? <Spinner />} <span className="text-ink-500">· drag the pin to move it</span></p>
      <div className="space-y-2">
        <Field label="Name">
          <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} autoFocus
            placeholder="The Gilded Gull" onKeyDown={(e) => { if (e.key === "Enter" && name.trim() && !busy) save(); }} />
        </Field>
        <Field label="Kind">
          <div className="mb-1.5 flex flex-wrap gap-1">
            {SETTLE_CHIPS.map(([k, icon]) => (
              <button key={k} type="button" onClick={() => pickKind(k)}
                className={cx("rounded-full px-2 py-0.5 text-xs ring-1", kind === k
                  ? "bg-amber-500 text-ink-950 ring-amber-400" : "bg-ink-800 text-amber-200 ring-amber-900/60 hover:ring-ink-500")}>
                {icon} {k}
              </button>
            ))}
          </div>
          <div className="mb-1.5 flex flex-wrap gap-1">
            {KIND_CHIPS.map((k) => (
              <button key={k} type="button" onClick={() => pickKind(k)}
                className={cx("rounded-full px-2 py-0.5 text-xs ring-1", kind === k
                  ? "bg-amber-500 text-ink-950 ring-amber-400" : "bg-ink-800 text-ink-200 ring-ink-700 hover:ring-ink-500")}>
                {PLACE_ICONS[k]} {k}
              </button>
            ))}
          </div>
          <input className={inputCls} list="place-kinds" value={kind} placeholder="or any other kind"
            onChange={(e) => pickKind(e.target.value)} />
          <datalist id="place-kinds">{PLACE_KINDS.map((k) => <option key={k} value={k} />)}</datalist>
        </Field>
        {held && spot && !spot.on_land && (
          <p className="text-[11px] text-amber-300">The pin is at sea: drag it onto land.</p>
        )}
        {working && (
          <Field label="Produces">
            <select className={inputCls} value={produces || working} onChange={(e) => setProduces(e.target.value)}
              title="It adds 200 gp a day of this to its province's output (at the province's fortunes); the holder takes a royalty">
              {MATERIALS.map(([m, icon]) => <option key={m} value={m}>{icon} {m}</option>)}
            </select>
          </Field>
        )}
        {settlement && spot?.settlement && (
          <p className="text-[11px] text-amber-300">This spot is already in {spot.settlement.name}: a new {kind} here would sit on top of it.</p>
        )}
        {held && <>
          <div className="grid grid-cols-2 gap-2">
            <Field label="People">
              <input className={inputCls} type="number" min={0} value={population} placeholder={String(POPULATION_GUESS[kind.trim()] ?? "")}
                onChange={(e) => setPopulation(e.target.value)} />
            </Field>
            {settlement && (
              <label className="mt-5 flex items-center gap-2 text-xs text-ink-300" title="Its town plan gets a harbour">
                <input type="checkbox" className="accent-amber-500" checked={port} onChange={(e) => { chose.current.port = true; setPort(e.target.checked); }} />
                A port
              </label>
            )}
          </div>
          <Field label="Held by" hint={spot?.holder ? `${spot.holder.name} holds this province` : undefined}>
            <RefPicker value={holder} choices={holders} onChange={(v) => { chose.current.holder = true; setHolder(v); }}
              create={newFaction(branch, day)} />
          </Field>
        </>}
        <Field label="Inside">
          <select className={inputCls} value={inside} onChange={(e) => { chose.current.inside = true; setInside(e.target.value); }}>
            {(spot?.inside ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}{p.kind ? ` (${p.kind})` : ""}</option>)}
            <option value="">Nowhere: a place of its own</option>
          </select>
          {spot?.settlement && !spot.settlement.id && (
            <p className="mt-1 text-[11px] text-ink-500">{spot.settlement.name} is a village on the map but not yet in the world.</p>
          )}
        </Field>
        <Field label="Description">
          <textarea className={cx(inputCls, "min-h-[3.5rem]")} value={description} onChange={(e) => setDescription(e.target.value)}
            placeholder="What it's like, who runs it, who drinks there…" />
        </Field>
        {(inside || (held && holder)) && (
          <label className="flex items-start gap-2 text-xs text-ink-300"
            title="Forecasts only use what someone knows: the people and factions of the town (or whoever holds it) learn of it">
            <input type="checkbox" className="mt-0.5 accent-amber-500" checked={locals} onChange={(e) => setLocals(e.target.checked)} />
            {inside ? "The locals know about it" : "Whoever holds it knows about it"}
          </label>
        )}
        <ErrorBox error={err} />
        <div className="flex items-center gap-2">
          <Button variant="primary" onClick={save} disabled={busy || !name.trim() || !spot}>Add</Button>
          {held && <Button onClick={() => setWizard(true)} disabled={busy || !spot}
            title="Who rules it, the places inside it, its people and creatures, who knows of it">More details…</Button>}
          <Button variant="ghost" onClick={onClose} disabled={busy}>Cancel</Button>
          {busy && <Spinner />}
        </div>
        <p className="text-[11px] text-ink-500">It exists from day {day ?? "now"}.</p>
      </div>
      {wizard && (
        <FoundWizard start={{ name, kind: kind.trim(), population, holder, port, description }} pos={pos} spot={spot}
          branch={branch} day={day} onClose={() => setWizard(false)} onFounded={onAdded} />)}
    </div>
  );
}

/** Move a place: drag its pin, then save its new spot. */
export function MovePin({ place, mapRef, branch, day, onClose, onMoved }: {
  place: { id: string; name: string; lon: number; lat: number }; mapRef: React.MutableRefObject<MlMap | null>;
  branch: string; day: number | null; onClose: () => void; onMoved: () => void;
}) {
  const [pos, setPos] = useState({ lon: place.lon, lat: place.lat });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useDragPin(mapRef, place, setPos);
  const moved = pos.lon !== place.lon || pos.lat !== place.lat;
  const save = async () => {
    if (!(await confirmWrite("Moving the place"))) return;
    setBusy(true); setErr(null);
    try {
      await api.editDoc(place.id, { changes: { lon: pos.lon, lat: pos.lat }, branch, day });
      onMoved();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className={panelCls} role="dialog" aria-label={`Move ${place.name}`}>
      <p className="text-sm text-ink-100">Drag the pin to where <b>{place.name}</b> stands.</p>
      <ErrorBox error={err} />
      <div className="mt-2 flex items-center gap-2">
        <Button variant="primary" onClick={save} disabled={busy || !moved}>Save</Button>
        <Button variant="ghost" onClick={onClose} disabled={busy}>Cancel</Button>
        {busy && <Spinner />}
      </div>
    </div>
  );
}
