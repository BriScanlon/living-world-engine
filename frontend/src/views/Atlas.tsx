import { DungeonWizard } from "./DungeonWizard";
import { ask } from "../dialogs";
import { MapKey } from "./MapKey";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import maplibregl, { GeoJSONSource, Map as MlMap } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { api, AtlasState, AtlasView, Branch, AtlasLook, PartyMapStyle, PlaceDetail } from "../api";
import { navigate, WorldRoute } from "../route";
import { CALENDAR_EVENT, confirmWrite, setConfirmWrite, Writable } from "./cardParts";
import { cap, dayText, useCalendar, useDayText } from "../calendar";
import { askNewFaction } from "./NewFaction";
import { Ended } from "./EndIt";
import { Button, Card, cx, Empty, ErrorBox, Field, inputCls, Spinner } from "../ui";
import { Footprint } from "./atlas/mapLayers";
import { useAtlasMap } from "./atlas/useAtlasMap";
import { PlaceCard } from "./atlas/PlaceCard";
import { CardTab, branchLabel, plural } from "./atlas/CardParts";
import { LocalPaint } from "./atlas/LocalMaps";
import { SpotMenu, AddHere, MovePin } from "./atlas/Spot";
import { DRAG_DOC } from "./atlas/AtPlace";
import { zoomFor, travelTo, MapSearch, ZoomHint } from "./atlas/Search";
import { CalendarDays, ChevronDown, ChevronUp, Icon, Pause, Play, Plus, Settings, X } from "../icons";

// what other modules imported from here before Atlas.tsx was split (#246)
type Preset = "political" | "trade" | "armies" | "party";
/** The map's presets: what each shows, said again at the top of the key. */
export const PRESETS: [Preset, string, string][] = [
  ["political", "Political", "Realms, places and what happened: the DM's whole map"],
  ["trade", "Trade and fortunes", "Towns and provinces coloured by their fortunes, or by what they're known for"],
  ["armies", "Armies", "Companies and their marches stand out; realms faded, events hidden"],
  ["party", "Party's eye", "Only what the player characters know: visited, heard of, or fog"],
];

export { FORTUNE_COLORS, RESOURCE_COLORS } from "./atlas/mapLayers";

export default function Atlas({ branches, route, writable = true }: {
  branches: Branch[];
  /** false on a world you can only look at: no adding, editing, moving or ending */
  writable?: boolean;
  /** the link: the place open, the day, the forecast shown (none: canon) and the look */
  route: WorldRoute;
}) {
  const mapEl = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MlMap | null>(null);
  const writableRef = useRef(writable);
  writableRef.current = writable;
  const calendar = useCalendar();
  const dayTxt = useDayText();
  const loadedSlug = useRef<string | null>(null);
  const [outerAdded, setOuterAdded] = useState(0);
  const openRef = useRef<(id: string) => void>(() => undefined);
  const wanted = useRef<string | null>(null); // the card being opened (until it arrives)
  const pending = useRef<string | null>(route.place ?? null); // a linked place, opened once its forecast has loaded
  const footprintIds = useRef<string[]>([]);
  const footprintsRef = useRef<Footprint[]>([]);  // the world's battle maps, for loading their pictures as you move
  const townIds = useRef<string[]>([]);
  const [ready, setReady] = useState(false);
  const [branch, setBranch] = useState(route.forecast ?? "main");
  const [compare, setCompare] = useState(true);
  const [view, setView] = useState<AtlasView>("dm");
  // the atlas's look: data colours, or the drawn parchment map in colour or ink (#57)
  const [look, setLook] = useState<AtlasLook>(["data", "colour", "ink"].includes(route.look ?? "") ? route.look as AtlasLook : "data");
  const lookRef = useRef<AtlasLook>("data");
  lookRef.current = look;
  const [zoom, setZoom] = useState(0);
  const [tableNote, setTableNote] = useState<string | null>(null);
  const [tableBusy, setTableBusy] = useState(false);
  const [mapStyle, setMapStyle] = useState<PartyMapStyle>("colour");
  const [optsOpen, setOptsOpen] = useState(false); // phones: the display options are folded away
  const partyToTable = async () => {
    setTableBusy(true); setTableNote(null); setError(null);
    try {
      const r = await api.partyMapToTable({ branch, day, style: mapStyle });
      setTableNote(`On the table: ${r.title}. It redraws itself when you mark what the party learns.`);
    } catch (e) { setError((e as Error).message); }
    finally { setTableBusy(false); }
  };
  const [day, setDay] = useState<number | null>(route.day ?? null);
  const [state, setState] = useState<AtlasState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [detail, setDetail] = useState<PlaceDetail | null>(null);
  const detailRef = useRef<PlaceDetail | null>(null);
  detailRef.current = detail;
  useEffect(() => setCardTab("about"), [detail?.id]); // every card opens on About
  const [trail, setTrail] = useState<string[]>([]); // what was open before, for Back
  const [editing, setEditing] = useState(false);
  const [cardTab, setCardTab] = useState<CardTab>("about");
  // right-click or long-press on the globe: a small menu there; "Add a place here" and moving a place's pin
  const [menu, setMenu] = useState<{ lon: number; lat: number; x: number; y: number } | null>(null);
  const [adding, setAdding] = useState<{ lon: number; lat: number } | null>(null);
  const [dungeonAt, setDungeonAt] = useState<{ lon: number; lat: number } | null>(null);
  const [localAt, setLocalAt] = useState<{ lon: number; lat: number; n: number; battle: boolean } | null>(null);  // "Local map here"
  const [moving, setMoving] = useState<{ id: string; name: string; lon: number; lat: number } | null>(null);
  const viewRef = useRef(view);
  viewRef.current = view;
  const quietUntil = useRef(0);  // a long-press's finger lifting is not a click on what's under it
  const [dropNote, setDropNote] = useState<string | null>(null);
  useEffect(() => { if (!dropNote) return; const t = setTimeout(() => setDropNote(null), 4000); return () => clearTimeout(t); }, [dropNote]);
  // someone dragged from a card onto a place's marker: they're there from the day shown
  const dropOnMap = async (e: React.DragEvent) => {
    const raw = e.dataTransfer.getData(DRAG_DOC);
    const map = mapRef.current;
    if (!raw || !map) return;
    e.preventDefault();
    const who = JSON.parse(raw) as { id: string; name: string };
    const r = map.getCanvas().getBoundingClientRect();
    const x = e.clientX - r.left, y = e.clientY - r.top;
    const layers = ["place-icons", "places"].filter((l) => map.getLayer(l));
    const f = map.queryRenderedFeatures([[x - 10, y - 10], [x + 10, y + 10]], { layers })[0];
    const place = f?.properties?.id as string | undefined;
    if (!place) { setDropNote(`Drop ${who.name} on a place's marker`); return; }
    if (!(await confirmWrite(`Moving ${who.name}`))) return;
    try {
      await api.editDoc(who.id, { changes: { location: place }, branch, day });
      setDropNote(`${who.name} is now at ${f.properties?.name ?? "that place"}`);
      load();
      if (detailRef.current) openDetail(detailRef.current.id);
    } catch (err) { setError((err as Error).message); }
  };
  const [playing, setPlaying] = useState(false);
  const [showSecret, setShowSecret] = useState(false);
  const [fortunesOn, setFortunesOn] = useState(false);  // colour towns and provinces by their fortunes (DM view)
  const [resourcesOn, setResourcesOn] = useState(false);  // colour provinces by what they're known for (DM view)
  const [armiesOn, setArmiesOn] = useState(false);  // the Armies preset: companies and marches stand out
  const compareTo = branch !== "main" && compare ? "main" : null;
  const today = state ? state.today ?? state.max_day : null;
  const toToday = () => setDay(null);
  setConfirmWrite((what) => {
    if (day === null || today === null || day >= today) return true;
    return ask({
      title: `${what} in the past?`,
      body: `This changes ${branchLabel(branch)} from day ${day} on, ${plural(today - day, "day")} before today `
        + `(day ${today}). Everything after it is rewritten to follow.`,
      yes: "Go ahead",
    });
  });

  // ------------------------------------------------------------------ data
  // What the map holds (or is fetching): opening on "today" learns the day and sets it, which would fetch the same
  // state again; the automatic load skips a request it already has, edits and timers call load() and always fetch.
  const loadedFor = useRef<string | null>(null);
  const load = useCallback(async (again: unknown = true) => {
    const key = JSON.stringify([branch, day, compareTo, view]);
    if (again === false && key === loadedFor.current) return;
    loadedFor.current = key;
    setLoading(true);
    setError(null);
    try {
      const s = await api.atlas(branch, day, compareTo, view);
      if (loadedFor.current !== key) return;  // something newer was asked for meanwhile
      loadedFor.current = JSON.stringify([branch, s.day, compareTo, view]);
      setState(s);
      if (day === null) setDay(s.day);
    } catch (e) {
      if (loadedFor.current === key) loadedFor.current = null;
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [branch, day, compareTo, view]);

  useEffect(() => {
    void load(false);
  }, [load]);

  useEffect(() => {
    if (!playing || !state) return;
    if ((day ?? 0) >= state.max_day) {
      setPlaying(false);
      return;
    }
    const t = setTimeout(() => setDay((d) => (d ?? 0) + 1), 700);
    return () => clearTimeout(t);
  }, [playing, day, state]);

  // a card opened from a link or a name in another card takes the map to it once it has loaded (a click on the map or
  // a search hit has already moved it)
  const travelNext = useRef<string | null>(null);
  const travelled = useRef(false);
  // ------------------------------------------------------------------ the map and its layers (atlas/useAtlasMap.ts)
  useAtlasMap({ mapEl, mapRef, writableRef, viewRef, lookRef, quietUntil, loadedSlug, openRef, footprintIds,
    footprintsRef, townIds, travelNext, travelled, ready, setReady, setZoom, setMenu, state, look, view, outerAdded,
    setOuterAdded, load, showSecret, fortunesOn, resourcesOn, armiesOn });

  const openDetail = useCallback(
    (id: string) => {
      if (view === "party" && id.startsWith("Province/")) {
        const p = Object.values(stateRef.current?.provinces ?? {}).find((x) => x.id === id);
        if (p && !p.known) return; // fog: nothing to show
      }
      wanted.current = id;
      api.place(id, branch, day, view).then(setDetail).catch((e) => { wanted.current = null; setError(e.message); });
    },
    [branch, day, view],
  );
  const closeDetail = () => { wanted.current = null; setDetail(null); setEnding(false); };
  // the open card follows the day slider (where people were, who held what) and the DM/party view
  const firstOpen = useRef(true);
  useEffect(() => {
    if (firstOpen.current) { firstOpen.current = false; return; }
    const id = detailRef.current?.id;
    if (!id) return;
    let live = true;  // a later day's answer wins
    api.place(id, branch, day, view)
      .then((d) => { if (live && detailRef.current?.id === id) { if (d?.id) setDetail(d); else closeDetail(); } })
      .catch(() => undefined);
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [branch, day, view]);
  const [ending, setEnding] = useState(false);
  const [marching, setMarching] = useState(false);
  const [ended, setEnded] = useState<(Ended & { undoing?: boolean; error?: string }) | null>(null);
  useEffect(() => setEnding(false), [detail?.id]);
  openRef.current = (id: string) => { setTrail([]); setEditing(false); openDetail(id); };
  useEffect(() => {
    if (!detail || travelNext.current !== detail.id || !mapRef.current || !ready) return;  // the map loads first
    travelNext.current = null;
    if (detail.at) {
      travelled.current = true;
      travelTo(mapRef.current, detail.at[0], detail.at[1], zoomFor(detail.type, detail.kind));
    }
  }, [detail, ready]);
  // The link and the atlas follow each other. A link opened (Back, Forward, a bookmark, the job tray's Open)
  // switches to its forecast and opens its place once that forecast has loaded; opening or closing a card here
  // adds a history entry (so Back returns to the card before), moving the day, forecast or look only updates it.
  useEffect(() => {
    const want = route.forecast ?? "main";
    if (want !== branch) { setBranch(want); closeDetail(); }
    if (route.place && route.place !== detailRef.current?.id) {
      travelNext.current = route.place;  // opened from a link: take the map there too
      if (want === branch && stateRef.current?.branch === branch) { setTrail([]); setEditing(false); openDetail(route.place); }
      else pending.current = route.place;  // opened once that forecast has loaded
    }
    if (!route.place && detailRef.current) closeDetail();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [route.place, route.forecast]);
  useEffect(() => {
    if (!pending.current || state?.branch !== branch) return;
    const id = pending.current;
    pending.current = null;
    setTrail([]); setEditing(false);
    openDetail(id);
  }, [state, branch, openDetail]);
  useEffect(() => {
    if (pending.current || (wanted.current && wanted.current !== detail?.id)) return; // a card is still opening
    const placeMoved = (route.place ?? null) !== (detail?.id ?? null);
    // today isn't written into the link, so a bookmark follows the world as it moves on
    const past = day !== null && today !== null && day < today ? day : undefined;
    navigate({ page: "world", place: detail?.id, day: past, forecast: branch !== "main" ? branch : undefined, look },
             !placeMoved);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detail?.id, day, branch, look, today]);
  // follow a name in the open card to its own card (Back returns)
  const follow = (id: string) => {
    travelNext.current = id;
    if (detail) setTrail((t) => [...t, detail.id]);
    setEditing(false);
    openDetail(id);
  };
  // a realm in the list: fly to its lands (its provinces' shapes where the map has them, else their centres) and
  // open its card
  const showRealm = (id: string) => {
    const map = mapRef.current;
    const provs = Object.entries(stateRef.current?.provinces ?? {}).filter(([, p]) => p.controller === id);
    if (map && provs.length) {
      const pids = new Set(provs.map(([pid]) => pid));
      const b = new maplibregl.LngLatBounds();
      const tiled = stateRef.current?.atlas?.has_tiles;
      const feats = map.getSource(tiled ? "base" : "l-provinces")
        ? map.querySourceFeatures(tiled ? "base" : "l-provinces", tiled ? { sourceLayer: "provinces" } : {}) : [];
      const extend = (c: any): void => { if (typeof c[0] === "number") b.extend(c as [number, number]); else c.forEach(extend); };
      for (const f of feats) if (pids.has(String(f.properties?.pid ?? f.id))) extend((f.geometry as any).coordinates);
      for (const [, p] of provs) if (p.lon !== null && p.lat !== null) b.extend([p.lon, p.lat]);
      if (!b.isEmpty()) map.fitBounds(b, { padding: 60, maxZoom: 7, speed: 0.9 });
    }
    setTrail([]);
    setEditing(false);
    openDetail(id);
  };
  const back = () => {
    const prev = trail[trail.length - 1];
    setTrail((t) => t.slice(0, -1));
    setEditing(false);
    if (prev) openDetail(prev);
  };

  // The way from the party to the open place, drawn on the globe
  useEffect(() => {
    const src = mapRef.current?.getSource("route") as GeoJSONSource | undefined;
    if (!src) return;
    const path = detail?.travel?.path;
    src.setData({ type: "FeatureCollection", features: path && path.length > 1
      ? [{ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: path } }] : [] });
  }, [detail, state]);
  const stateRef = useRef<AtlasState | null>(null);
  stateRef.current = state;

  // Phones: the card is a sheet over the map's foot, half height until its handle is tapped; opening one brings the
  // map into view above it.
  const [sheetTall, setSheetTall] = useState(false);
  const detailId = detail?.id;
  useEffect(() => {
    setSheetTall(false);
    if (!detailId || !matchMedia("(max-width: 1279px)").matches) return;
    mapEl.current?.scrollIntoView({ block: "start", behavior: "smooth" });
  }, [detailId]);
  const changed = useMemo(() => Object.values(state?.provinces ?? {}).filter((p) => p.changed), [state]);
  const recent = useMemo(
    () => [...(state?.events.features ?? [])]
      .filter((f) => showSecret || f.properties?.visibility !== "secret")
      .sort((a, b) => (b.properties?.day ?? 0) - (a.properties?.day ?? 0))
      .slice(0, 14),
    [state, showSecret],
  );

  if (state && !state.atlas) {
    return (
      <Empty>
        <p>This world has no map yet.</p>
        <p className="mt-1 text-xs">The new-world wizard makes one with its world; an Azgaar map (“Full JSON” export) can be
          imported with <code>scripts/import_azgaar.py</code>.</p>
        <Button variant="primary" className="mt-3" onClick={() => navigate({ page: "new" })}><Icon of={Plus} /> Make a new world…</Button>
      </Empty>
    );
  }

  const dmWrite = !!detail && detail.view !== "party" && writable;
  // map presets (#247): one choice instead of a row of switches; the key says what each shows
  const preset: Preset = view === "party" ? "party" : armiesOn ? "armies" : fortunesOn || resourcesOn ? "trade" : "political";
  const choosePreset = (p: Preset) => {
    setArmiesOn(p === "armies");
    if (p === "trade") { if (!resourcesOn) setFortunesOn(true); } else { setFortunesOn(false); setResourcesOn(false); }
    const v: AtlasView = p === "party" ? "party" : "dm";
    if (v !== view) { setView(v); closeDetail(); }
  };
  const hereMenu = () => {  // "＋ Here…": the right-click menu, at the middle of the map
    const map = mapRef.current;
    if (!map) return;
    const c = map.getCenter(), r = map.getCanvas().getBoundingClientRect();
    setMenu({ lon: +c.lng.toFixed(6), lat: +c.lat.toFixed(6), x: r.width / 2, y: r.height / 2 });
  };
  return (
    <Writable.Provider value={writable}>
    <div className="space-y-4">
      <Card>
        <div className="grid grid-cols-[minmax(0,1fr)_auto] items-end gap-x-3 gap-y-3 md:grid-cols-[1fr_2fr_auto] md:gap-4">
          <Field label="Showing">
            <select className={inputCls} value={branch} onChange={(e) => { setBranch(e.target.value); setDay(null); closeDetail(); }}>
              {branches.map((b) => <option key={b.id} value={b.name}>
                {b.name === "main" ? "Canon" : !b.is_forecast ? `Draft: ${b.name}` : `Forecast: ${b.run ? `session ${b.run.session_number}, days ${b.run.start_day}–${b.run.end_day}` : b.name.replace(/^forecast\//, "")}`}
              </option>)}
            </select>
          </Field>
          <Button variant="secondary" className="md:hidden" onClick={() => setOptsOpen(!optsOpen)}
            title="DM or party view, the map's look, and more">
            <Icon of={Settings} /> Options <Icon of={optsOpen ? ChevronUp : ChevronDown} />
          </Button>
          <div className="col-span-2 md:col-span-1">
          <Field label={day === null || !calendar ? `In-world day: ${day ?? "…"}${state ? ` of ${state.max_day}` : ""}` : `${dayTxt(day)} (day ${day}${state ? ` of ${state.max_day}` : ""})`}>
            <div className="flex items-center gap-2">
              <Button variant="ghost" onClick={() => { if (!playing && state && (day ?? 0) >= state.max_day) setDay(0); setPlaying(!playing); }} title="Play through the days">
                <Icon of={playing ? Pause : Play} />
              </Button>
              <input type="range" min={0} max={state?.max_day ?? 30} value={day ?? today ?? 0} onChange={(e) => setDay(+e.target.value)}
                aria-label="In-world day" className="w-full accent-amber-500" />
              {writable && branch === "main" && (
                <Button variant="ghost" title="The world's calendar: months, festivals, eras and today"
                  onClick={() => window.dispatchEvent(new Event(CALENDAR_EVENT))}><Icon of={CalendarDays} /></Button>
              )}
            </div>
            {branch === "main" && state && today !== null && (
              day !== null && day !== today ? (
                <div className="mt-1 flex flex-wrap gap-x-3 text-xs">
                  <button type="button" className="text-ember-300 underline-offset-2 hover:underline" onClick={toToday}>Back to today</button>
                  <button type="button" className="text-ink-400 underline-offset-2 hover:text-ink-200 hover:underline"
                    title="Move the world's today here: where the map opens and new things are dated"
                    onClick={async () => {
                      if (!(await ask({ title: `Make ${dayTxt(day)} today?`, body: "The map opens there and new things are dated from it.", yes: "Make it today" }))) return;
                      await api.setToday(day); setDay(null); load();
                    }}>Make this today</button>
                </div>
              ) : state.max_day > today ? (
                <div className="mt-1 text-xs text-ink-500">Today; what's still to come runs to {dayText(calendar, state.max_day)}.</div>
              ) : null
            )}
          </Field>
          </div>
          <div className={cx(optsOpen ? "flex" : "hidden", "col-span-2 flex-wrap items-center gap-3 pb-1 text-sm text-ink-300 md:col-span-1 md:flex")}>
            <div role="radiogroup" aria-label="What the map shows" className="inline-flex flex-wrap rounded-lg bg-ink-800 p-0.5 ring-1 ring-ink-700">
              {PRESETS.map(([p, label, hint]) => (
                <button key={p} type="button" role="radio" aria-checked={preset === p} title={hint}
                  className={cx("rounded-md px-2.5 py-1 text-xs font-medium", preset === p ? "bg-amber-500 text-ink-950" : "text-ink-300 hover:text-ink-100")}
                  onClick={() => choosePreset(p)}>
                  {label}
                </button>
              ))}
            </div>
<div className="inline-flex rounded-lg bg-ink-800 p-0.5 ring-1 ring-ink-700" title="The globe's look: data colours, or the drawn parchment map, in colour or ink (from regional zoom)">
              {([["data", "Data"], ["colour", "Parchment"], ["ink", "Ink"]] as const).map(([v, label]) => (
                <button key={v} type="button"
                  className={cx("rounded-md px-2.5 py-1 text-xs font-medium", look === v ? "bg-amber-500 text-ink-950" : "text-ink-300 hover:text-ink-100")}
                  onClick={() => setLook(v)}>
                  {label}
                </button>
              ))}
            </div>
            {view === "party" && (
              <>
                <Button variant="primary" disabled={tableBusy || !state?.party?.name} onClick={partyToTable}
                  title="Draw this view as an overland map and show it on the players' table">
                  {tableBusy ? <Spinner /> : <Icon of={Play} />} Party map on the tabletop
                </Button>
    <div className="inline-flex rounded-lg bg-ink-800 p-0.5 ring-1 ring-ink-700" title="The party map's look: colour washes, or paper and ink only like Tolkien's maps">
                  {([["colour", "Colour"], ["ink", "Ink"]] as const).map(([v, label]) => (
                    <button key={v} type="button"
                      className={cx("rounded-md px-2.5 py-1 text-xs font-medium", mapStyle === v ? "bg-amber-500 text-ink-950" : "text-ink-300 hover:text-ink-100")}
                      onClick={() => setMapStyle(v)}>
                      {label}
                    </button>
                  ))}
                </div>
                <a className="text-xs text-ember-300 hover:underline" href={api.partyMapUrl(branch, day, mapStyle)} target="_blank" rel="noreferrer">preview</a>
              </>
            )}
            {view === "dm" && (
              <>
                <label className="flex items-center gap-1.5" title="Highlight what differs from canon">
                  <input type="checkbox" className="accent-amber-500" disabled={branch === "main"} checked={compare && branch !== "main"} onChange={(e) => setCompare(e.target.checked)} />
                  Compare with canon
                </label>
                <label className="flex items-center gap-1.5">
                  <input type="checkbox" className="accent-amber-500" checked={showSecret} onChange={(e) => setShowSecret(e.target.checked)} />
                  Secret events
                </label>
                {preset === "trade" && (
                  <div className="inline-flex rounded-lg bg-ink-800 p-0.5 ring-1 ring-ink-700" title="Colour by fortunes (thriving to ruined), or by what provinces are known for">
                    {([["fortunes", "Fortunes"], ["resources", "Resources"]] as const).map(([k, label]) => {
                      const on = k === "fortunes" ? fortunesOn : resourcesOn;
                      return (
                        <button key={k} type="button" aria-pressed={on}
                          className={cx("rounded-md px-2.5 py-1 text-xs font-medium", on ? "bg-ink-600 text-ink-50" : "text-ink-300 hover:text-ink-100")}
                          onClick={() => { setFortunesOn(k === "fortunes"); setResourcesOn(k === "resources"); }}>
                          {label}
                        </button>
                      );
                    })}
                  </div>
                )}
              </>
            )}
            {loading && <Spinner />}
          </div>
        </div>
        <div className="mt-2"><ErrorBox error={error} /></div>
        {tableNote && view === "party" && <p className="mt-1 text-xs text-emerald-300">{tableNote}</p>}
      </Card>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,3fr)_minmax(300px,1fr)]">
        <div className="relative overflow-hidden rounded-xl border border-ink-700/70"
          onDragOver={(e) => { if (e.dataTransfer.types.includes(DRAG_DOC)) { e.preventDefault(); e.dataTransfer.dropEffect = "move"; } }}
          onDrop={dropOnMap}>
          {dropNote && <div className="pointer-events-none absolute inset-x-0 top-12 z-20 mx-auto w-fit rounded-lg bg-ink-950/90 px-3 py-1.5 text-sm text-ink-100">{dropNote}</div>}
          <div ref={mapEl} className="h-[78dvh] min-h-[360px] w-full xl:h-[70vh] xl:min-h-[480px]" />
          <MapKey look={look} view={view} fortunes={fortunesOn && view === "dm"} resources={resourcesOn && view === "dm"}
            preset={PRESETS.find(([p]) => p === preset)!} />
          {view === "dm" && writable && !menu && !adding && !moving && (
            <Button className="absolute bottom-8 right-2 z-10 shadow-lg" onClick={hereMenu}
              title="Add a place, a dungeon or a map at the middle of the map (or right-click / long-press a spot)">
              <Icon of={Plus} /> Here…
            </Button>
          )}
          {menu && (
            <SpotMenu at={menu} onClose={() => setMenu(null)}
              onAdd={() => { setMenu(null); setMoving(null); setAdding({ lon: menu.lon, lat: menu.lat }); }}
              onDungeon={() => { setMenu(null); setAdding(null); setMoving(null); setDungeonAt({ lon: menu.lon, lat: menu.lat }); }}
              onLocalMap={(battle) => {
                setMenu(null); setAdding(null); setMoving(null);
                setLocalAt({ lon: menu.lon, lat: menu.lat, n: (localAt?.n ?? 0) + 1, battle });
                mapRef.current?.easeTo({ center: [menu.lon, menu.lat], zoom: Math.max(mapRef.current.getZoom(), 15) });
              }} />
          )}
          {dungeonAt && (
            <DungeonWizard at={dungeonAt} branch={branch} day={day} onClose={() => setDungeonAt(null)}
              onMade={(id) => { setDungeonAt(null); load(); setTrail([]); setEditing(false); openDetail(id); }} />)}
          {adding && (
            <AddHere key={`${adding.lon},${adding.lat}`} at={adding} mapRef={mapRef} branch={branch} day={day}
              onClose={() => setAdding(null)}
              onAdded={(id) => { setAdding(null); load(); setTrail([]); setEditing(false); openDetail(id); }} />
          )}
          {moving && (
            <MovePin key={moving.id} place={moving} mapRef={mapRef} branch={branch} day={day}
              onClose={() => setMoving(null)}
              onMoved={() => { const id = moving.id; setMoving(null); load(); openDetail(id); }} />
          )}
          {view === "dm" && localAt && (
            <LocalPaint key={localAt.n} at={localAt} mapRef={mapRef} branch={branch} day={day} today={today} onToday={toToday}
              onClose={() => setLocalAt(null)} onLinked={(place) => { load(); openDetail(place); }} />
          )}
          {state?.atlas && (
            <MapSearch branch={branch} day={day} view={view}
              onPick={(h) => {
                if (h.type === "Faction") { showRealm(h.id); return; }
                if (h.lon != null && h.lat != null) travelTo(mapRef.current, h.lon, h.lat, zoomFor(h.type, h.kind));
                setTrail([]); setEditing(false); openDetail(h.id);
              }} />
          )}
          {state?.atlas && <ZoomHint mapRef={mapRef} zoom={zoom} towns={state.towns ?? []} dm={view === "dm"} />}
          {state?.atlas && (
            <div className={cx(view === "dm" ? "hidden sm:block" : "", "pointer-events-none absolute left-2 top-2 max-w-[65%] rounded-lg bg-ink-950/80 px-2.5 py-1.5 text-[11px] text-ink-200 sm:left-3 sm:top-3 sm:px-3 sm:py-2 sm:text-xs")}>
              <div className="font-display text-sm text-ink-100">{state.atlas.name}</div>
              <div>{cap(dayTxt(state.day))} · {state.branch === "main" ? "canon" : `forecast ${state.branch.replace(/^forecast\//, "")}`}{compareTo && view === "dm" ? ", compared with canon" : ""}</div>
              {state.view === "party" && (
                <div className="mt-1 border-t border-ink-700 pt-1 text-ember-300">
                  {state.party?.name
                    ? <>What {state.party.name} knows{state.party.where ? <> · at <b>{state.party.where}</b></> : ""}<br />
                        <span className="text-ink-300">{plural(state.party.visited, "place")} visited · {state.party.heard} heard of</span></>
                    : "This world has no party faction yet"}
                </div>
              )}
            </div>
          )}
        </div>

        <div className="scroll-thin space-y-4 xl:sticky xl:top-20 xl:max-h-[calc(100dvh-6rem)] xl:overflow-y-auto xl:pr-1">
          {ended && (
            <div className="flex flex-wrap items-center gap-2 rounded-xl border border-ink-700 bg-ink-900 px-3 py-2 text-sm text-ink-200" role="status">
              <span className="min-w-0 flex-1">{ended.text}</span>
              {ended.commit && (
                <Button variant="ghost" className="py-0.5" disabled={ended.undoing} onClick={async () => {
                  setEnded({ ...ended, undoing: true });
                  try { await api.undoEdit(ended.commit!, ended.branch); setEnded(null); load(); }
                  catch (e) { setEnded({ ...ended, undoing: false, error: (e as Error).message }); }
                }}>Undo</Button>
              )}
              <button type="button" aria-label="Dismiss" className="text-ink-400 hover:text-ink-100" onClick={() => setEnded(null)}><Icon of={X} /></button>
              {ended.error && <span className="w-full text-xs text-rose-300">{ended.error}</span>}
            </div>
          )}
          {detail ? (
            <PlaceCard detail={detail} trail={trail} setTrail={setTrail} back={back} dmWrite={dmWrite}
              editing={editing} setEditing={setEditing} mapRef={mapRef} setAdding={setAdding} setMoving={setMoving}
              marching={marching} setMarching={setMarching} ending={ending} setEnding={setEnding} setEnded={setEnded}
              closeDetail={closeDetail} branch={branch} day={day} today={today} toToday={toToday} load={load}
              openDetail={openDetail} cardTab={cardTab} setCardTab={setCardTab} follow={follow} view={view}
              writable={writable} sheetTall={sheetTall} setSheetTall={setSheetTall} />
          ) : (
            <Card title="Realms" subtitle="Click a realm to see its lands, or a province, town or event pin on the map."
              actions={view !== "party" ? <Button variant="ghost" title="A guild, a cult, a noble house, a crew"
                onClick={async () => {
                  const f = await askNewFaction("", branch, day);
                  if (f) { load(); openDetail(f.id); }
                }}><Icon of={Plus} /> New faction</Button> : undefined}>
              <ul className="scroll-thin max-h-72 space-y-1.5 overflow-auto text-sm">
                {state?.factions.filter((f) => f.provinces > 0).map((f) => (
                  <li key={f.id}>
                    <button className="flex w-full items-center gap-2 rounded px-1 text-left hover:bg-ink-800/70"
                      onClick={() => showRealm(f.id)} title="Show its lands on the map">
                      <span className="h-3 w-3 shrink-0 rounded-sm" style={{ background: f.color }} />
                      <span className="truncate text-ink-100 hover:text-ember-300">{f.name}</span>
                      <span className="ml-auto text-xs text-ink-400">{f.provinces} prov.</span>
                    </button>
                  </li>
                ))}
              </ul>
            </Card>
          )}

          {compareTo && (
            <Card title={`Borders changed vs main (${changed.length})`}>
              {!changed.length ? <p className="text-sm text-ink-400">No province has changed hands by day {state?.day}.</p> : (
                <ul className="space-y-1.5 text-sm">
                  {changed.map((p) => (
                    <li key={p.id}>
                      <button
                        className="text-ember-300 hover:underline"
                        onClick={() => {
                          openDetail(p.id);
                          if (p.lon !== null && p.lat !== null) mapRef.current?.flyTo({ center: [p.lon, p.lat], zoom: 4, speed: 0.8 });
                        }}
                      >
                        {p.name}
                      </button>
                      <div className="text-xs text-ink-400">{p.previous} → <span className="text-ink-200">{p.controller_name}</span></div>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          )}

          <Card title="Recent events" subtitle="Last 30 in-world days; ringed pins are new on this branch.">
            <ul className="scroll-thin max-h-80 space-y-2 overflow-auto text-sm">
              {recent.map((f) => (
                <li key={f.properties?.id} className="flex gap-2">
                  <span className="w-8 shrink-0 font-mono text-xs text-ink-400">d{f.properties?.day}</span>
                  <button
                    className={cx("text-left hover:text-ember-300", f.properties?.new ? "text-ink-100" : "text-ink-300")}
                    onClick={() => {
                      mapRef.current?.flyTo({ center: (f.geometry as GeoJSON.Point).coordinates as [number, number], zoom: 5, speed: 0.8 });
                      if (view === "dm" && f.properties?.id) follow(f.properties.id);
                    }}
                  >
                    {f.properties?.title}
                  </button>
                </li>
              ))}
              {!recent.length && <li className="text-ink-400">Nothing in the last 30 days.</li>}
            </ul>
          </Card>
        </div>
      </div>
    </div>
    </Writable.Provider>
  );
}
