import { createPortal } from "react-dom";
import { DungeonCard, DungeonWizard } from "./DungeonWizard";
import { ShopsPanel } from "./Shops";
import { MapKey, MATERIALS } from "./MapKey";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import maplibregl, { GeoJSONSource, ImageSource, Map as MlMap } from "maplibre-gl";
import { Protocol } from "pmtiles";
import "maplibre-gl/dist/maplibre-gl.css";
import { api, AtlasState, AtlasView, Branch, CatalogueHit, Condition, LocalBrief, Spot, LocalMaps, MapBrief, NamedDoc, PaintStatus, AtlasLook, PartyKnows, PartyMapStyle, PlaceDetail, PlanPins, TownPlan, VttMap, WizardVersion } from "../api";
import { navigate, WorldRoute } from "../route";
import { CALENDAR_EVENT, confirmWrite, Follow, RefPicker, setConfirmWrite, useWritable, Writable } from "./cardParts";
import { calendarNow, cap, dayText, useCalendar, useDayText } from "../calendar";
import MotivesEditor from "./Motives";
import { askNewFaction, newFaction } from "./NewFaction";
import EndIt, { Ended } from "./EndIt";
import { AT_NOUN, AtKind, NewAtPlace } from "./NewAtPlace";
import { accuracyTone, Badge, Button, Card, cx, Empty, ErrorBox, Field, inputCls, Spinner, TrustBar } from "../ui";

let protocolAdded = false;

function ensurePmtiles() {
  if (protocolAdded) return;
  maplibregl.addProtocol("pmtiles", new Protocol().tile);
  protocolAdded = true;
}

const EVENT_COLORS: [string, string][] = [
  ["party_action", "#f0ad4e"],
  ["conflict", "#f43f5e"],
  ["death", "#f43f5e"],
  ["faction_move", "#a78bfa"],
  ["goal_achieved", "#34d399"],
  ["goal_progress", "#7d8796"],
];

/** Place markers by zoom, like their names: capitals and the campaign's own places always, cities from 5, the rest
 * from 6.5 (#57: far out, only the main places). */
const PLACE_OPACITY: any = ["step", ["zoom"],
  ["case", ["any", ["==", ["get", "kind"], "capital"], ["get", "campaign"]], 1, 0], 5,
  ["case", ["any", ["in", ["get", "kind"], ["literal", ["capital", "city"]]], ["get", "campaign"]], 1, 0], 6.5, 1];

/** A short tag for the set of maps on the globe: it changes when one is made or unlinked (FNV-1a). */
function footprintVersion(ids: string[]): string {
  let h = 0x811c9dc5;
  for (const c of [...ids].sort().join(",")) h = Math.imul(h ^ c.charCodeAt(0), 0x01000193) >>> 0;
  return h.toString(36);
}

/** Battle maps' pictures are loaded only from this zoom, and only for maps on or near the screen (at most
 * FOOTPRINTS_AT_ONCE, nearest first): each is a texture of up to 1280 px, and all of a world's at once (85 in one
 * world, 49 of them over a whole town plan) ran a laptop's graphics memory out, so the tab crashed and reloaded. */
const FOOTPRINTS_FROM = 12;
/** A phone (iOS closes a tab that holds too much, and every iPhone browser is Safari underneath) gets smaller
 * pictures: 512 px is still ~12 cm a pixel on a 61 m map, finer than its screen shows, and ~1 MB of graphics memory
 * each (a 1280 px one is ~6.5 MB), so it can hold as many as a desktop: 30 left half of a town blank. */
const PHONE = typeof matchMedia !== "undefined" && matchMedia("(pointer: coarse)").matches;
const FOOTPRINTS_AT_ONCE = 60, FOOTPRINT_PX = PHONE ? "&px=512" : "";

type Footprint = NonNullable<AtlasState["maps"]>[number];

/** Show the pictures of the battle maps near the view and drop the rest. ``lift``: move the shown ones back over the
 * town plans (a plan drawn or redrawn since goes in just under the outline layer too, and would cover them). */
function syncFootprints(map: MlMap, fps: Footprint[], shown: { current: string[] }, lift: boolean) {
  const mapsNow = footprintVersion(fps.map((f) => f.id));
  let want: Footprint[] = [];
  if (map.getZoom() >= FOOTPRINTS_FROM) {
    const b = map.getBounds();
    const padX = (b.getEast() - b.getWest()) / 2, padY = (b.getNorth() - b.getSouth()) / 2;
    const within = (f: Footprint, pad: number) => f.corners.some(([x, y]) =>
      x >= b.getWest() - pad * padX && x <= b.getEast() + pad * padX
      && y >= b.getSouth() - pad * padY && y <= b.getNorth() + pad * padY);
    const c = map.getCenter();
    const away = (f: Footprint) => Math.hypot(f.corners[0][0] - c.lng, f.corners[0][1] - c.lat);
    const had = new Set(shown.current);
    // on screen first, then the ones already loaded round it, then the nearest others: ranking only by distance from
    // the middle swapped pictures in and out on every pan (each swap a blank tile until it loaded again)
    const rank = (f: Footprint) => (within(f, 0) ? 0 : had.has(`fp-${f.id}`) ? 1 : 2);
    want = fps
      .filter((f) => f.vtt_map_id && within(f, 1))
      .sort((p, q) => rank(p) - rank(q) || away(p) - away(q))
      .slice(0, FOOTPRINTS_AT_ONCE);
  }
  const ids = new Set(want.map((f) => `fp-${f.id}`));
  for (const old of shown.current) {
    if (ids.has(old)) continue;
    if (map.getLayer(old)) map.removeLayer(old);
    if (map.getSource(old)) map.removeSource(old);
  }
  shown.current = [...ids];
  for (const f of want) {
    const sid = `fp-${f.id}`;
    // a tile's picture steps aside where the maps made next to it since lie (atlas/footprint.py: with_margin), so it
    // is asked for again whenever the maps change; the same address was the browser's cached picture for a day
    const url = `${location.origin}/api/atlas/footprint/${encodeURIComponent(f.vtt_map_id as string)}?maps=${mapsNow}${FOOTPRINT_PX}`;
    const corners = f.corners as [[number, number], [number, number], [number, number], [number, number]];
    const had = map.getSource(sid) as ImageSource | undefined;
    if (had) {
      if (had.url !== url) had.updateImage({ url, coordinates: corners });
      if (lift && map.getLayer(sid)) map.moveLayer(sid, "footprint-line");
      continue;
    }
    // the map with soft, ragged edges (atlas/footprint.py), so it melts into the globe round it
    map.addSource(sid, { type: "image", url, coordinates: corners });
    map.addLayer({ id: sid, type: "raster", source: sid, minzoom: FOOTPRINTS_FROM,
      paint: { "raster-opacity": 1, "raster-fade-duration": 0 } }, "footprint-line");
  }
}

/** Fortunes (simulation.economy bands) on the map and in the key. */
export const FORTUNE_COLORS: Record<string, string> = { thriving: "#34d399", steady: "#e6c07b", poor: "#f97316", ruined: "#b91c1c" };
export const RESOURCE_COLORS: Record<string, string> = Object.fromEntries(MATERIALS.map(([m, , c]) => [m, c]));
const ICON_OF: Record<string, string> = Object.fromEntries(MATERIALS.map(([m, i]) => [m, i]));
const madeText = (made: Record<string, number>, top = 6) => Object.entries(made).sort((a, b) => b[1] - a[1]).slice(0, top)
  .filter(([, v]) => v >= 1).map(([k, v]) => `${ICON_OF[k] ?? ""} ${k} ${gpText(v)}`).join(" · ");

/** A province's raw materials on its card: what its land yields a day as worked, and its holder's royalty. */
function OutputLine({ output }: { output: import("../api").Output }) {
  const deposits = Object.entries(output.deposits);
  return (
    <div className="mt-1 rounded-lg bg-ink-900/70 px-2.5 py-1.5 text-xs text-ink-300 ring-1 ring-ink-800"
      title="From the land: forests, farmland, hills and mountains, coast and rivers; worked by the province's people at its fortunes. Mines, quarries, lumber camps, fisheries and farms you mark add more.">
      <span className="text-ink-400">Produces a day</span> <span className="font-mono text-ink-100">{gpText(output.gp_day)}</span>
      {output.known_for && <span className="text-ink-500"> · known for its {output.known_for}</span>}
      {output.royalty_gp_day > 0 && <span className="text-emerald-300"> · holder's royalty +{gpText(output.royalty_gp_day)}</span>}
      <div className="mt-0.5">{madeText(output.made, 11) || "Nothing worked yet"}</div>
      {deposits.length > 0 && <div className="mt-0.5 text-ink-400">Deposits: {deposits.map(([k, n]) => `${ICON_OF[k] ?? ""} ${k} (${n})`).join(", ")}</div>}
    </div>
  );
}

const gpText = (gp: number) => {
  const a = Math.abs(gp);
  return `${a >= 1e6 ? `${(a / 1e6).toFixed(a >= 1e7 ? 0 : 1)}M` : a >= 1000 ? `${(a / 1000).toFixed(a >= 10000 ? 0 : 1)}k` : Math.round(a)} gp`;
};

/** A faction's money on its card: what's in the treasury, what comes in and goes out a day, how long it lasts. */
function PurseLine({ purse }: { purse: import("../api").Purse }) {
  const net = purse.net_gp_day;
  const BURDEN: Record<string, string> = { light: "light taxes", heavy: "heavy taxes", war: "war-footing taxes" };
  return (
    <div className="mt-1 rounded-lg bg-ink-900/70 px-2.5 py-1.5 text-xs text-ink-300 ring-1 ring-ink-800"
      title="Taxes from the places it holds (by their people, fortunes and its tax burden), royalties on their raw materials and other income, less its troops' wages. Caravans' takings come by the trip.">
      <span className="text-ink-400">Treasury</span> <span className="font-mono text-ink-100">{gpText(purse.treasury_gp)}</span>
      {!purse.set && <span className="text-ink-500" title="No treasury set: worked out from its resources"> (estimated)</span>}
      <span className="text-ink-500"> · means {purse.means}</span>
      {BURDEN[purse.burden] && <span className={purse.burden === "light" ? "text-emerald-300" : "text-amber-300"}> · {BURDEN[purse.burden]}</span>}
      <div className="mt-0.5">
        <span className="text-ink-400">A day:</span>{" "}
        <span className="font-mono text-emerald-300">+{gpText(purse.taxes_gp_day)}</span> taxes ({purse.taxed_places} place{purse.taxed_places === 1 ? "" : "s"})
        {purse.royalties_gp_day > 0 && <>, <span className="font-mono text-emerald-300">+{gpText(purse.royalties_gp_day)}</span> royalties</>}
        {purse.other_gp_day > 0 && <>, <span className="font-mono text-emerald-300">+{gpText(purse.other_gp_day)}</span> other</>}
        {purse.wages_gp_day > 0 && <>, <span className="font-mono text-rose-300">−{gpText(purse.wages_gp_day)}</span> wages ({purse.troops.toLocaleString()} troops)</>}
        {" = "}<span className={cx("font-mono", net < 0 ? "text-rose-300" : "text-emerald-300")}>{net < 0 ? "−" : "+"}{gpText(net)}</span>
        {purse.caravans > 0 && <>, {purse.caravans} caravan{purse.caravans === 1 ? "" : "s"} trading</>}
      </div>
      {Object.keys(purse.output ?? {}).length > 0 && <div className="mt-0.5 text-ink-400">Its lands produce: {madeText(purse.output, 5)}</div>}
      {purse.days_left !== null && <div className={cx("mt-0.5", purse.days_left < 30 ? "text-rose-300" : "text-amber-300")}>
        Runs dry in about {purse.days_left.toLocaleString()} day{purse.days_left === 1 ? "" : "s"}; then troops desert.</div>}
    </div>
  );
}

/** A place's kind as a small picture on the globe, close in (from PLACE_ICONS_FROM): what the DM adds with "Add a
 * place here", and the kinds a town plan gives its buildings (atlas/buildings.py). Drawn from emoji on a disc, so no
 * sprite sheet: the label fonts are bundled glyphs, which have no emoji. */
const PLACE_ICONS: Record<string, string> = {
  tavern: "🍺", inn: "🛏️", temple: "🏛️", chapel: "⛪", shrine: "🕯️", shop: "🧺", market: "⚖️", smithy: "⚒️",
  guildhall: "📜", manor: "🏡", palace: "👑", castle: "🏰", keep: "🏰", fort: "🛡️", tower: "🗼", barracks: "⚔️", docks: "⚓",
  warehouse: "📦", hideout: "🗝️", park: "🌳", landmark: "🗿", ruin: "🏚️", camp: "⛺", cave: "🕳️", mine: "⛏️",
  mill: "🌾", watermill: "🌾", windmill: "🌾", granary: "🌾", stables: "🐎", bathhouse: "♨️", brewery: "🍺",
  playhouse: "🎭", theatre: "🎭", fightpit: "🥊", arena: "🥊", graveyard: "🪦", library: "📚", school: "📚",
  workshop: "🔨", tannery: "🔨", pottery: "🔨", house: "🏠", building: "🏠", farm: "🐄", bridge: "🌉", lair: "🐉", dungeon: "⛏",
  quarry: "🪨", "lumber camp": "🪓", fishery: "🐟",
};
/** Workings that add a material to their province (atlas/resources.py WORKINGS): what each makes unless told. */
const WORKINGS: Record<string, string> = { mine: "iron", quarry: "stone", "lumber camp": "timber", fishery: "fish", farm: "grain" };
/** The kinds offered as buttons when adding a place (any other can be typed). */
const KIND_CHIPS = ["tavern", "inn", "temple", "shrine", "shop", "smithy", "guildhall", "manor", "house", "barracks",
  "docks", "hideout", "landmark", "ruin", "camp", "cave", "tower", "lair", "mine", "quarry", "lumber camp", "fishery", "farm"];
const PLACE_ICONS_FROM = 13;
/** Settlements and strongholds the DM can found: they stand on their own, have people and a holder, and are drawn on
 * the parchment map (atlas/added.py). */
const SETTLE_CHIPS: [string, string][] = [["hamlet", "🛖"], ["village", "🏘️"], ["town", "🏙️"], ["city", "🏙️"],
  ["capital", "👑"], ["castle", "🏰"], ["fort", "🛡️"], ["tower", "🗼"]];
const SETTLEMENT_KINDS = ["hamlet", "village", "town", "city", "capital"];
const HELD_KINDS = [...SETTLEMENT_KINDS, "castle", "keep", "fort", "tower"];
const POPULATION_GUESS: Record<string, number> = { hamlet: 60, village: 300, town: 3000, city: 15000, capital: 40000,
  castle: 150, keep: 80, fort: 120, tower: 10 };
/** Settlements aren't moved by hand: their plans, villages and battle maps are laid where they stand. */
const NOT_MOVED = ["continent", "capital", "city", "town", "village", "hamlet"];

function addPlaceIcons(map: MlMap) {
  for (const [kind, emoji] of Object.entries(PLACE_ICONS)) {
    if (map.hasImage(`kind-${kind}`)) continue;
    const c = document.createElement("canvas");
    c.width = c.height = 56;
    const g = c.getContext("2d");
    if (!g) return;
    g.beginPath(); g.arc(28, 28, 25, 0, Math.PI * 2);
    g.fillStyle = "rgba(244,236,214,0.95)"; g.fill();
    g.lineWidth = 3; g.strokeStyle = "#2a2018"; g.stroke();
    g.font = "30px 'Apple Color Emoji','Segoe UI Emoji','Noto Color Emoji',sans-serif";
    g.textAlign = "center"; g.textBaseline = "middle";
    g.fillText(emoji, 28, 30);
    map.addImage(`kind-${kind}`, g.getImageData(0, 0, 56, 56), { pixelRatio: 2 });
  }
}

/** The kind a place dropped on this spot most likely is: the building's under it, else a building in a town, else a
 * landmark out in the country. */
function kindAt(s: Spot): string {
  const b = s.building?.kind;
  if (b) return ({ watermill: "mill", windmill: "mill", playhouse: "theatre", fightpit: "arena", tannery: "workshop",
    pottery: "workshop", barn: "farm" } as Record<string, string>)[b] ?? b;
  return s.settlement ? "building" : "landmark";
}

/** Villages and hamlets (#72): map only, between the towns, from regional-close zoom. */
const VILLAGE_DOTS_FROM = 8.5, VILLAGE_NAMES_FROM = 9.5, HAMLET_NAMES_FROM = 10.5;

// ------------------------------------------------------------------ town plans at true scale (atlas/townmap.py)
// Level of detail: the town as district blocks with their names from zoom 11, its buildings from 12, each one
// outlined from 15.5, so you can go down to street level. Widths are metres (walls 7.6 m, roads 8 m) at any zoom.
const TOWN_FROM = 11, BUILDINGS_FROM = 12, OUTLINES_FROM = 15.5;
const TOWN_INK = "#2a2418", TOWN_PAPER = "#f3ead2";
/** A line `metres` wide whatever the zoom (Web Mercator at mid latitudes: ~0.48 m/px at zoom 18 near 37°). */
const metres = (m: number, min = 0.6): any =>
  ["interpolate", ["exponential", 2], ["zoom"], 10, Math.max(min, m / 123), 18, Math.max(min, m / 0.48)];
/** One source per town and version (`?v=` changes when its plan is drawn again, so the old one is swapped out). */
const townSource = (url: string) => {
  const [file, query = ""] = url.split("/towns/")[1].split("?");
  return `town-${file.replace(".geojson", "")}-${new URLSearchParams(query).get("v") ?? "0"}`;
};
const TOWN_LAYERS = ["water", "districts", "fields", "greens", "squares", "buildings", "outlines", "aqueducts", "roads",
  "landmarks", "walls", "towers", "planks", "labels", "street-labels", "landmark-labels", "building-labels"];

/** The outer world's fills and lines go under the region's own land: the region may have land outside its frame. */
const UNDER_REGION = "land";

/** What each building of a town plan is (the engine's atlas.buildings), tinted in each look; houses the base colour. */
const KIND_TINTS: Record<"data" | "paper", Record<string, string>> = {
  data: { temple: "#7a3b3b", chapel: "#7a3b3b", guildhall: "#6a4a7a", inn: "#8a6a2e", tavern: "#8a6a2e",
    smithy: "#2a2c33", warehouse: "#3d5a78", watermill: "#4e6b45", windmill: "#4e6b45", barn: "#5e5a44",
    stables: "#5e4a3a", bathhouse: "#3f6f7a", brewery: "#8a6a2e", granary: "#7a6a3a", tannery: "#6a4a2e",
    pottery: "#8a4a2e", general: "#6e5a3e", baker: "#8a6a3a", butcher: "#7a3e34", tailor: "#5e4e6e",
    livery: "#5e4a3a", armourer: "#3a3c44", bowyer: "#4e5e3a", apothecary: "#3e6e5a", magic: "#5a3e7a",
    bookseller: "#4e4a6e", fishmonger: "#3d5a78" },
  paper: { temple: "#8b2e22", chapel: "#8b2e22", guildhall: "#6b3f6e", inn: "#9a6a1e", tavern: "#9a6a1e",
    smithy: "#2b2219", warehouse: "#3b5670", watermill: "#55703c", windmill: "#55703c", barn: "#6f6a48",
    stables: "#6a4a2e", bathhouse: "#386a74", brewery: "#9a6a1e", granary: "#857036", tannery: "#6e4a28",
    pottery: "#94482a", general: "#735c3a", baker: "#94702e", butcher: "#7f3324", tailor: "#5f4670",
    livery: "#6a4a2e", armourer: "#3a3026", bowyer: "#56653a", apothecary: "#3a6e57", magic: "#5e3a80",
    bookseller: "#4c466e", fishmonger: "#3b5670" },
};
const byKind = (look: "data" | "paper", base: string): any =>
  ["match", ["get", "kind"], ...Object.entries(KIND_TINTS[look]).flat(), base];
const KIND_NAMES: Record<string, string> = { temple: "Temple", chapel: "Chapel", guildhall: "Guildhall", inn: "Inn",
  tavern: "Tavern", smithy: "Smithy", warehouse: "Warehouse", watermill: "Watermill", windmill: "Windmill",
  bathhouse: "Baths", brewery: "Brewery", granary: "Granary", tannery: "Tannery", pottery: "Potter",
  playhouse: "Playhouse", fightpit: "Fighting Pit",
  // the town's shops: its plan's houses get the kinds on its Shops tab (the engine's atlas.buildings)
  general: "General Store", baker: "Baker", butcher: "Butcher", tailor: "Tailor", livery: "Livery Stable",
  armourer: "Armourer", bowyer: "Bowyer", apothecary: "Apothecary", magic: "Curios", bookseller: "Bookseller",
  fishmonger: "Fishmonger" };

/** A town plan's colours in each look of the globe: the dark data map, or inked on the parchment's paper. */
const TOWN_LOOKS: Record<"data" | "paper", Record<string, [string, string, any]>> = {
  data: {
    fields: ["fill", "fill-color", "#c8bd8a"], greens: ["fill", "fill-color", "#7d9a5a"],
    buildings: ["fill", "fill-color", byKind("data", "#4a5165")], outlines: ["line", "line-color", "#1b1e26"],
    roads: ["line", "line-color", "#e9dfc3"], squares: ["fill", "fill-color", "#e4d9bc"],
    districts: ["fill", "fill-color", "#bdb39c"],  // the town's ground: worn stone and packed earth
    landmarks: ["fill", "fill-color", "#3b4152"],
  },
  paper: {
    fields: ["fill", "fill-color", "#d6c99c"], greens: ["fill", "fill-color", "#a9ab7c"],
    buildings: ["fill", "fill-color", byKind("paper", "#5b4a34")], outlines: ["line", "line-color", TOWN_INK],
    roads: ["line", "line-color", "#f1e8cf"], squares: ["fill", "fill-color", "#ebe0c2"],
    districts: ["fill", "fill-color", "#e2d6b6"],
    landmarks: ["fill", "fill-color", "#3f3222"],
  },
};

function styleTown(map: MlMap, sid: string, look: AtlasLook) {
  for (const [layer, [, prop, value]] of Object.entries(TOWN_LOOKS[look === "data" ? "data" : "paper"])) {
    if (map.getLayer(`${sid}-${layer}`)) map.setPaintProperty(`${sid}-${layer}`, prop, value);
  }
}

function removeTown(map: MlMap, sid: string) {
  for (const l of TOWN_LAYERS) if (map.getLayer(`${sid}-${l}`)) map.removeLayer(`${sid}-${l}`);
  if (map.getSource(sid)) map.removeSource(sid);
}

function addTown(map: MlMap, sid: string, url: string, look: AtlasLook) {
  if (map.getSource(sid)) return styleTown(map, sid, look);
  map.addSource(sid, { type: "geojson", data: url });
  const before = map.getLayer("footprint-line") ? "footprint-line" : undefined;  // battle maps stay on top
  const of = (layer: string) => ["==", ["get", "layer"], layer];
  const fadeIn = (from: number, to: number, opacity: number): any =>
    ["interpolate", ["linear"], ["zoom"], from, 0, from + 0.8, opacity, to, opacity];
  const add = (l: any) => map.addLayer({ ...l, id: `${sid}-${l.id}`, source: sid, minzoom: l.minzoom ?? TOWN_FROM }, before);
  add({ id: "water", type: "fill", filter: of("water"), paint: { "fill-color": "#1c3354", "fill-opacity": fadeIn(TOWN_FROM, 22, 0.9) } });
  // far out the town reads as its districts; close in they are its ground, street-coloured over the region's own
  // colours (parks and fields drawn over it)
  add({ id: "districts", type: "fill", filter: of("districts"), paint: {
    "fill-color": TOWN_PAPER, "fill-outline-color": TOWN_INK,
    "fill-opacity": ["interpolate", ["linear"], ["zoom"], TOWN_FROM, 0, TOWN_FROM + 0.6, 0.55, BUILDINGS_FROM + 1, 0.55, 14, 1] } });
  add({ id: "fields", type: "fill", filter: of("fields"), paint: { "fill-color": "#c8bd8a", "fill-opacity": fadeIn(TOWN_FROM, 22, 0.35) } });
  add({ id: "greens", type: "fill", filter: of("greens"), paint: { "fill-color": "#7d9a5a", "fill-opacity": fadeIn(TOWN_FROM, 22, 0.75) } });
  add({ id: "squares", type: "fill", minzoom: BUILDINGS_FROM, filter: of("squares"), paint: { "fill-color": "#e4d9bc", "fill-opacity": 0.9 } });
  add({ id: "buildings", type: "fill", minzoom: BUILDINGS_FROM, filter: of("buildings"), paint: {
    "fill-color": byKind("data", "#4a5165"), "fill-opacity": fadeIn(BUILDINGS_FROM, 22, 0.95) } });
  add({ id: "outlines", type: "line", minzoom: OUTLINES_FROM, filter: of("buildings"), paint: {
    "line-color": "#1b1e26", "line-width": 0.6, "line-opacity": fadeIn(OUTLINES_FROM, 22, 0.9) } });
  add({ id: "roads", type: "line", filter: of("roads"), layout: { "line-cap": "round", "line-join": "round" },
    paint: { "line-color": "#e9dfc3", "line-width": metres(8), "line-opacity": fadeIn(TOWN_FROM, 22, 0.9) } });
  // our own plans: aqueducts, great buildings (named) and wall towers
  add({ id: "aqueducts", type: "line", filter: of("aqueducts"), paint: { "line-color": "#8a7a5c", "line-width": metres(5),
    "line-dasharray": [1, 0.6], "line-opacity": fadeIn(TOWN_FROM, 22, 0.9) } });
  add({ id: "landmarks", type: "fill", minzoom: BUILDINGS_FROM, filter: of("landmarks"), paint: {
    "fill-color": "#3b4152", "fill-outline-color": TOWN_INK, "fill-opacity": fadeIn(BUILDINGS_FROM, 22, 0.95) } });
  add({ id: "walls", type: "line", filter: of("walls"), layout: { "line-join": "round" },
    paint: { "line-color": TOWN_INK, "line-width": metres(7.6, 1), "line-opacity": fadeIn(TOWN_FROM, 22, 0.95) } });
  add({ id: "towers", type: "fill", minzoom: BUILDINGS_FROM, filter: of("towers"), paint: { "fill-color": TOWN_INK } });
  add({ id: "planks", type: "line", minzoom: 13, filter: of("planks"), paint: { "line-color": "#7a6648", "line-width": metres(3) } });
  add({ id: "labels", type: "symbol", minzoom: TOWN_FROM + 0.5, maxzoom: 16.5, filter: of("district-label"),
    layout: { "text-field": ["upcase", ["get", "name"]], "text-font": ["Noto Sans Italic"],
      "text-size": ["interpolate", ["linear"], ["zoom"], 12, 10, 15, 14], "text-letter-spacing": 0.2,
      "text-max-width": 8, "symbol-sort-key": 8 },
    paint: { "text-color": "#7a2a1e", "text-halo-color": TOWN_PAPER, "text-halo-width": 1.4 } });
  add({ id: "street-labels", type: "symbol", minzoom: 14.5, filter: ["all", of("roads"), ["has", "name"]],
    layout: { "symbol-placement": "line", "text-field": ["get", "name"], "text-font": ["Noto Sans Italic"],
      "text-size": ["interpolate", ["linear"], ["zoom"], 14.5, 10, 18, 14], "symbol-spacing": 400, "text-max-angle": 30 },
    paint: { "text-color": TOWN_INK, "text-halo-color": "#efe5c8", "text-halo-width": 1.6 } });
  add({ id: "landmark-labels", type: "symbol", minzoom: 14, filter: of("landmark-label"),
    layout: { "text-field": ["get", "name"], "text-font": ["Noto Sans Italic"], "text-size": 11, "text-max-width": 7,
      "symbol-sort-key": 9 },
    paint: { "text-color": TOWN_INK, "text-halo-color": TOWN_PAPER, "text-halo-width": 1.4 } });
  // what the special buildings are, close in: inns, temples, smithies, mills...
  add({ id: "building-labels", type: "symbol", minzoom: 16, filter: of("building-label"),
    layout: { "text-field": ["match", ["get", "kind"], ...Object.entries(KIND_NAMES).flat(), ""],
      "text-font": ["Noto Sans Italic"], "text-size": ["interpolate", ["linear"], ["zoom"], 16, 10, 19, 13],
      "symbol-sort-key": 10 },
    paint: { "text-color": TOWN_INK, "text-halo-color": TOWN_PAPER, "text-halo-width": 1.4 } });
  styleTown(map, sid, look);
}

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
    if (!confirmWrite(`Moving ${who.name}`)) return;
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
  const compareTo = branch !== "main" && compare ? "main" : null;
  const today = state ? state.today ?? state.max_day : null;
  const toToday = () => setDay(null);
  setConfirmWrite((what) => {
    if (day === null || today === null || day >= today) return true;
    return window.confirm(`${what} changes ${branchLabel(branch)} from day ${day} on, ${plural(today - day, "day")} `
      + `before today (day ${today}). Go ahead?`);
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

  // ------------------------------------------------------------------ map init
  useEffect(() => {
    if (!mapEl.current || mapRef.current) return;
    ensurePmtiles();
    const map = new maplibregl.Map({
      container: mapEl.current,
      style: {
        version: 8,
        projection: { type: "globe" },
        glyphs: `${location.origin}/fonts/{fontstack}/{range}.pbf`,
        sources: {},
        layers: [{ id: "space", type: "background", paint: { "background-color": "#16324f" } }],
      },
      center: [0, 15],
      zoom: 1.4,
      attributionControl: { compact: true, customAttribution: "World: Azgaar FMG format · MapLibre" },
    });
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "top-right");
    map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");
    map.on("load", () => setReady(true));
    map.on("zoomend", () => setZoom(map.getZoom()));
    map.on("moveend", () => { if (map.getLayer("footprint-line")) syncFootprints(map, footprintsRef.current, footprintIds, false); });
    const openMenu = (ll: maplibregl.LngLat, pt: maplibregl.Point) => {
      if (viewRef.current !== "dm") return;  // the party view is the players' map: nothing is added from it
      if (!writableRef.current) return;  // a world you can only look at
      setMenu({ lon: +ll.lng.toFixed(6), lat: +ll.lat.toFixed(6), x: pt.x, y: pt.y });
    };
    let rightAt: [number, number] | null = null;
    map.getCanvas().addEventListener("mousedown", (e) => { if (e.button === 2) rightAt = [e.clientX, e.clientY]; });
    map.on("contextmenu", (e) => {
      e.preventDefault();
      const o = e.originalEvent as MouseEvent;
      if (rightAt && Math.hypot(o.clientX - rightAt[0], o.clientY - rightAt[1]) > 6) return;  // a right-drag turned the globe
      openMenu(e.lngLat, e.point);
    });
    let press: ReturnType<typeof setTimeout> | null = null;
    const unpress = () => { if (press) { clearTimeout(press); press = null; } };
    map.on("touchstart", (e) => {
      unpress();
      if (e.originalEvent.touches.length !== 1) return;  // two fingers: a pinch
      const { lngLat, point } = e;
      press = setTimeout(() => { press = null; quietUntil.current = Date.now() + 700; openMenu(lngLat, point); }, 550);
    });
    map.on("touchend", unpress);
    map.on("touchcancel", unpress);
    map.on("movestart", () => { unpress(); setMenu(null); });
    mapRef.current = map;
    if (import.meta.env.DEV) (window as unknown as { __atlasMap: MlMap }).__atlasMap = map; // for debugging
    return () => {
      map.remove();
      mapRef.current = null;
      loadedSlug.current = null; // a new map needs its layers added again
      footprintIds.current = [];
      townIds.current = [];
      setReady(false);
    };
  }, []);

  // ------------------------------------------------------------------ the look: data or parchment (#57)
  useEffect(() => {
    const map = mapRef.current;
    const slug = state?.atlas?.slug;
    if (!map || !ready || !slug || !map.getLayer("parchment")) return;
    const parchment = look !== "data";
    if (parchment) {
      (map.getSource("parchment") as maplibregl.RasterTileSource).setTiles(
        [`${location.origin}/api/atlas/parchment/${slug}/{z}/{x}/{y}.webp?style=${look === "ink" ? "ink" : "colour"}&v=${state?.atlas?.parchment ?? ""}`]);
    }
    map.setLayoutProperty("parchment", "visibility", parchment ? "visible" : "none");
    for (const id of ["biomes", "outer-biomes", "detail-biomes", "rivers", "outer-rivers", "detail-rivers", "roads",
      "outer-roads", "detail-roads", "sea-lanes"]) {  // drawn into the parchment instead
      if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", parchment ? "none" : "visible");
    }
    if (map.getLayer("province-fill")) {  // realm colours: faint on parchment, fainter still in ink
      map.setPaintProperty("province-fill", "fill-opacity", look === "ink" ? 0.1 : parchment ? 0.22 : 0.5);
    }
    if (map.getLayer("province-line")) map.setLayoutProperty("province-line", "visibility", parchment ? "none" : "visible");
    for (const sid of townIds.current) styleTown(map, sid, look);  // town plans: inked on paper, or data colours
    if (map.getLayer("places")) {  // the parchment draws castles at capitals: there a marker only needs to be clickable
      map.setPaintProperty("places", "circle-color", parchment ? "#2a2018" : ["case", ["get", "campaign"], "#f0ad4e", "#e6eaf0"]);
      map.setPaintProperty("places", "circle-stroke-color", parchment ? "#f1e8cf" : "#0d0f12");
      map.setPaintProperty("places", "circle-radius", parchment ? ["match", ["get", "kind"], "capital", 6, "city", 3, 2.5]
        : ["match", ["get", "kind"], "capital", 5, "city", 4, 3]);
      const shown = parchment ? ["step", ["zoom"], ["case", ["==", ["get", "start"], true], 1, 0], 5, ["case",
        ["==", ["get", "kind"], "capital"], 0, ["==", ["get", "kind"], "city"], 1, ["==", ["get", "start"], true], 1, 0], 6.5,
        ["case", ["==", ["get", "kind"], "capital"], 0, 1]] : PLACE_OPACITY;
      map.setPaintProperty("places", "circle-opacity", shown);
      map.setPaintProperty("places", "circle-stroke-opacity", shown);
    }
    for (const fog of ["party-fog-outer", "party-fog-detail"]) {  // the rest of the world: unknown to the party, named only for the DM
      if (map.getLayer(fog)) map.setLayoutProperty(fog, "visibility", view === "party" ? "visible" : "none");
    }
    for (const id of ["label-water-ocean", "label-outer-land", "label-outer-town", "outer-towns", "detail-towns",
      "detail-villages", "label-detail-town", "label-detail-village", "label-detail-hamlet"]) {
      if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", view === "party" ? "none" : "visible");
    }
    if (map.getLayer("detail-villages")) {  // on parchment the tiles draw them: the dots would double them
      map.setPaintProperty("detail-villages", "circle-opacity", parchment ? 0 : 0.85);
      map.setPaintProperty("detail-villages", "circle-stroke-opacity", parchment ? 0 : 0.85);
    }
    if (map.getLayer("villages")) {  // map only: the party's view shows what the party knows, and these aren't in it
      for (const id of ["villages", "label-village", "label-hamlet"]) {
        map.setLayoutProperty(id, "visibility", view === "party" ? "none" : "visible");
      }
      map.setPaintProperty("villages", "circle-color", parchment ? "#2a2018" : "#cfc6ae");
      map.setPaintProperty("villages", "circle-stroke-color", parchment ? "#f1e8cf" : "#0d0f12");
      const fade = (to: number) => ["interpolate", ["linear"], ["zoom"], VILLAGE_DOTS_FROM, 0, VILLAGE_DOTS_FROM + 0.5, to];
      // on parchment the tiles draw villages (a symbol) and hamlets (a dot): the marker only needs to be clickable
      map.setPaintProperty("villages", "circle-opacity", parchment ? 0 : fade(0.85));
      map.setPaintProperty("villages", "circle-stroke-opacity", parchment ? 0 : fade(0.85));
    }
    // lettering: ink on paper, or light on the dark data map
    for (const l of map.getStyle().layers ?? []) {
      if (l.type !== "symbol" || !l.id.startsWith("label-") || l.id === "label-province") continue;
      if (l.id.startsWith("label-water")) {
        map.setPaintProperty(l.id, "text-color", parchment ? (look === "ink" ? "#2e2822" : "#34566e") : "#b9d6ea");
        map.setPaintProperty(l.id, "text-halo-color", parchment ? "#e8e2cc" : "#0b0f16");
        continue;
      }
      map.setPaintProperty(l.id, "text-color", parchment
        ? ["case", ["==", ["get", "start"], true], "#8a4a10", "#281e14"]
        : ["case", ["==", ["get", "start"], true], "#f5c77e", ["==", ["get", "campaign"], true], "#f3d9a8", "#e6eaf0"]);
      // (a bare ["get", "campaign"] on a feature without it is an error, and MapLibre then draws the label black)
      map.setPaintProperty(l.id, "text-halo-color", parchment ? "#f1e8cf" : "#0b0f16");
    }
  }, [look, ready, state?.atlas?.slug, view, outerAdded]);

  // ------------------------------------------------------------------ static layers (once per atlas)
  useEffect(() => {
    const map = mapRef.current;
    const a = state?.atlas;
    if (!map || !ready || !a || loadedSlug.current === a.slug) return;
    loadedSlug.current = a.slug;
    const tiled = a.has_tiles;
    const src = (layer: string) => (tiled ? "base" : `l-${layer}`);
    const srcLayer = (layer: string) => (tiled ? { "source-layer": layer } : {});
    if (tiled) {
      map.addSource("base", {
        type: "vector",
        url: `pmtiles://${location.origin}${api.atlasFile(a.slug, "tiles.pmtiles")}`,
        promoteId: { provinces: "pid" },
      });
    } else {
      for (const l of a.layers) {
        map.addSource(`l-${l}`, {
          type: "geojson",
          // absolute: MapLibre fetches GeoJSON in a web worker, where relative URLs don't resolve
          data: `${location.origin}${api.atlasFile(a.slug, `${l}.geojson`)}`,
          ...(l === "provinces" ? { promoteId: "pid" } : {}),
        });
      }
    }
    map.addLayer({ id: "land", type: "fill", source: src("land"), ...srcLayer("land"), paint: { "fill-color": "#cdbf95" } });
    map.addLayer({
      id: "biomes", type: "fill", source: src("biomes"), ...srcLayer("biomes"),
      paint: { "fill-color": ["get", "color"], "fill-opacity": 0.75 },
    });
    // Parchment: the party map's drawn look as raster tiles (atlas/parchment.py); hidden until chosen
    map.addSource("parchment", {
      type: "raster", tileSize: 256, minzoom: 3, maxzoom: 15,  // drawn down to street level (parchment.MAX_ZOOM)
      tiles: [`${location.origin}/api/atlas/parchment/${a.slug}/{z}/{x}/{y}.webp?style=colour&v=${a.parchment ?? ""}`],
    });
    map.addLayer({ id: "parchment", type: "raster", source: "parchment", minzoom: 3, layout: { visibility: "none" },
      paint: { "raster-fade-duration": 150 } });
    map.addLayer({
      id: "province-fill", type: "fill", source: src("provinces"), ...srcLayer("provinces"),
      paint: { "fill-color": ["coalesce", ["feature-state", "color"], "rgba(0,0,0,0)"], "fill-opacity": 0.5 },
    });
    map.addLayer({
      id: "province-line", type: "line", source: src("provinces"), ...srcLayer("provinces"),
      paint: { "line-color": "#1b1f24", "line-width": 0.7, "line-opacity": 0.7 },
    });
    map.addLayer({
      id: "province-changed", type: "line", source: src("provinces"), ...srcLayer("provinces"),
      paint: {
        "line-color": "#f5c77e",
        "line-width": ["case", ["boolean", ["feature-state", "changed"], false], 3, 0],
        "line-dasharray": [2, 1],
      },
    });
    map.addLayer({
      id: "rivers", type: "line", source: src("rivers"), ...srcLayer("rivers"),
      paint: { "line-color": "#5b9bd5", "line-width": ["interpolate", ["linear"], ["zoom"], 1, 0.6, 7, 2.2] },
    });
    map.addLayer({
      id: "roads", type: "line", source: src("roads"), ...srcLayer("roads"), minzoom: 3,
      filter: ["!=", ["get", "group"], "searoutes"],
      paint: {
        "line-color": ["match", ["get", "group"], "highways", "#7a2d1e", "trails", "#8a6a3f", "#6b4f2a"],
        "line-width": ["match", ["get", "group"], "highways", 1.8, "trails", 0.7, 1],
        "line-dasharray": [3, 2], "line-opacity": 0.8,
      },
    });
    // Sea lanes between ports: sailed, not walked (atlas/travel.py)
    map.addLayer({
      id: "sea-lanes", type: "line", source: src("roads"), ...srcLayer("roads"), minzoom: 3,
      filter: ["==", ["get", "group"], "searoutes"],
      paint: { "line-color": "#cfe6ff", "line-width": 1, "line-dasharray": [1, 2], "line-opacity": 0.75 },
    });
    // Party view: fog over provinces the party doesn't know (0 seen, 1 heard of, 2 unknown)
    map.addLayer({
      id: "party-fog", type: "fill", source: src("provinces"), ...srcLayer("provinces"),
      paint: {
        "fill-color": ["match", ["coalesce", ["feature-state", "fog"], 0], 2, "#0b0f16", "#1c2433"],
        "fill-opacity": ["match", ["coalesce", ["feature-state", "fog"], 0], 2, 0.9, 1, 0.5, 0],
        "fill-opacity-transition": { duration: 500 },
      },
    });
    // live layers
    const empty: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };
    map.addSource("places", { type: "geojson", data: empty });
    map.addSource("events", { type: "geojson", data: empty });
    map.addSource("rumors", { type: "geojson", data: empty });
    map.addSource("companies", { type: "geojson", data: empty });
    map.addSource("marches", { type: "geojson", data: empty });
    map.addSource("footprints", { type: "geojson", data: empty });
    map.addSource("route", { type: "geojson", data: empty });
    // Province names: one label per province (a point at its centre, not per-tile polygon labels, which repeat), faint,
    // once zoomed in a little; in the party view only the provinces the party knows are named
    map.addSource("province-labels", { type: "geojson", data: empty });
    map.addLayer({
      id: "label-province", type: "symbol", source: "province-labels", minzoom: 6,
      layout: {
        "text-field": ["upcase", ["get", "name"]], "text-font": ["Noto Sans Italic"], "text-size": 10,
        "text-letter-spacing": 0.15, "text-max-width": 8, "text-padding": 6, "symbol-sort-key": 10,
      },
      paint: {
        "text-color": "#2a2418", "text-halo-color": "#f3ead2", "text-halo-width": 1.4,
        "text-opacity": ["case", ["==", ["get", "known"], "heard"], 0.5, 0.8],
      },
    });
    // Seas, gulfs, bays, straits and lakes (atlas/waters.py): slanted, spaced, sea-blue (DM view)
    map.addSource("waters", { type: "geojson", data: empty });
    fetch(`${location.origin}${api.atlasFile(a.slug, "waters.geojson")}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((fc: GeoJSON.FeatureCollection | null) => {
        if (!fc) return;
        const pts = fc.features.filter((f) => f.properties?.label).map((f) => ({
          type: "Feature" as const, properties: f.properties,
          geometry: { type: "Point" as const, coordinates: f.properties!.label as number[] },
        }));
        (map.getSource("waters") as maplibregl.GeoJSONSource | undefined)?.setData({ type: "FeatureCollection", features: pts });
      })
      .catch(() => undefined);
    const waterLabel = (id: string, kinds: string[], minzoom: number) => map.addLayer({
      id, type: "symbol", source: "waters", minzoom, filter: ["in", ["get", "kind"], ["literal", kinds]],
      layout: {
        "text-field": ["case", ["==", ["get", "kind"], "lake"], ["get", "name"], ["upcase", ["get", "name"]]],
        "text-font": ["Noto Sans Italic"],
        "text-size": ["match", ["get", "kind"], "sea", 15, "gulf", 12, 11],
        "text-letter-spacing": ["case", ["==", ["get", "kind"], "lake"], 0.05, 0.3], "text-max-width": 14,
        "symbol-sort-key": 20,
      },
      paint: { "text-color": "#b9d6ea", "text-halo-color": "#0b0f16", "text-halo-width": 1, "text-opacity": 0.9 },
    });
    waterLabel("label-water", ["sea", "gulf"], 3);
    waterLabel("label-water-small", ["bay", "strait", "lake"], 5.5);
    map.addLayer({
      id: "route", type: "line", source: "route",
      layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": "#f5c77e", "line-width": 2.5, "line-dasharray": [1.5, 1.5], "line-opacity": 0.9 },
    });
    map.addLayer({
      id: "footprint-line", type: "line", source: "footprints", minzoom: 11,
      // drawn as nothing: the maps themselves show where they are (an outline round each made a yellow grid over
      // an area of maps); kept as the layer the maps' pictures and town plans are stacked under
      paint: { "line-opacity": 0 },
    });
    // the whole of a battle map, to click: opens the place it's of (a map's spot has no dot on the globe)
    map.addLayer({ id: "footprint-hit", type: "fill", source: "footprints", minzoom: 11, paint: { "fill-opacity": 0 } });
    map.addSource("villages", { type: "geojson", data: `${location.origin}${api.atlasFile(a.slug, "villages.geojson")}` });
    map.addLayer({
      id: "villages", type: "circle", source: "villages", minzoom: VILLAGE_DOTS_FROM,
      paint: {
        "circle-radius": ["case", ["==", ["get", "kind"], "village"], 2.6, 1.8],
        "circle-color": "#cfc6ae", "circle-stroke-color": "#0d0f12", "circle-stroke-width": 0.8,
        "circle-opacity": ["interpolate", ["linear"], ["zoom"], VILLAGE_DOTS_FROM, 0, VILLAGE_DOTS_FROM + 0.5, 0.85],
        "circle-stroke-opacity": ["interpolate", ["linear"], ["zoom"], VILLAGE_DOTS_FROM, 0, VILLAGE_DOTS_FROM + 0.5, 0.85],
      },
    });
    map.addLayer({
      id: "places", type: "circle", source: "places",
      paint: {
        "circle-radius": ["match", ["get", "kind"], "capital", 5, "city", 4, 3],
        "circle-color": ["case", ["get", "campaign"], "#f0ad4e", "#e6eaf0"],
        "circle-stroke-color": "#0d0f12", "circle-stroke-width": 1.2,
        // markers appear as you zoom in, like their names: capitals and the campaign's own places always
        "circle-opacity": PLACE_OPACITY, "circle-stroke-opacity": PLACE_OPACITY,
      },
    });
    map.addLayer({
      id: "events", type: "circle", source: "events",
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["get", "age"], 0, 9, 30, 4],
        "circle-color": ["match", ["get", "event_type"], ...EVENT_COLORS.flat(), "#e6eaf0"] as any,
        "circle-opacity": 0.35,
        "circle-stroke-color": ["case", ["get", "new"], "#f5c77e", "#e6eaf0"],
        "circle-stroke-width": ["case", ["get", "new"], 2, 1],
      },
    });
    map.addLayer({
      id: "rumors", type: "circle", source: "rumors",
      paint: { "circle-radius": 3, "circle-color": "#a78bfa", "circle-stroke-color": "#0d0f12", "circle-stroke-width": 1, "circle-translate": [8, -8] },
    });
    // companies on the move: the road still to go dashed in their colour, the road behind them faint
    map.addLayer({
      id: "marches", type: "line", source: "marches",
      layout: { "line-cap": "round", "line-join": "round" },
      paint: {
        "line-color": ["get", "color"], "line-width": ["case", ["==", ["get", "part"], "ahead"], 2.5, 1.5],
        "line-opacity": ["case", ["==", ["get", "part"], "ahead"], 0.9, 0.35],
        "line-dasharray": [2, 1.5],
      },
    });
    map.addLayer({
      id: "companies", type: "circle", source: "companies",
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 3, 5, 10, 8],
        "circle-color": ["get", "color"],
        "circle-stroke-color": ["case", ["get", "marching"], "#f5c77e", "#0d0f12"], "circle-stroke-width": 2,
      },
    });
    map.addLayer({
      id: "label-company", type: "symbol", source: "companies", minzoom: 4,
      layout: {
        "text-field": ["case", ["get", "marching"], ["concat", ["get", "name"], " → ", ["get", "to"]], ["get", "name"]],
        "text-font": ["Noto Sans Italic"], "text-size": 11, "text-offset": [0, 1.2], "text-anchor": "top", "text-optional": true,
      },
      paint: { "text-color": "#f5e6c8", "text-halo-color": "#0d0f12", "text-halo-width": 1.4 },
    });
    addPlaceIcons(map);
    map.addLayer({
      id: "place-icons", type: "symbol", source: "places", minzoom: PLACE_ICONS_FROM,
      filter: ["all", ["==", ["get", "spot"], true], ["in", ["get", "kind"], ["literal", Object.keys(PLACE_ICONS)]]],
      layout: { "icon-image": ["concat", "kind-", ["get", "kind"]], "icon-size": 0.9, "icon-allow-overlap": true },
    });
    // Place names as real map labels (glyphs bundled in /fonts): they collide instead of piling up, the start town and
    // capitals win, smaller places appear as you zoom in, and nothing on the far side of the globe is drawn.
    const placeLabel = (id: string, filter: any, minzoom: number, size: number, font = "Noto Sans Regular") =>
      map.addLayer({
        id, type: "symbol", source: "places", minzoom, filter,
        layout: {
          "text-field": ["get", "name"], "text-font": [font], "text-size": size, "text-anchor": "bottom",
          "text-offset": [0, -0.6], "text-max-width": 9, "text-padding": 3,
          "symbol-sort-key": ["case", ["==", ["get", "start"], true], 0, ["==", ["get", "kind"], "capital"], 1,
            ["==", ["get", "kind"], "city"], 2, ["==", ["get", "kind"], "town"], 3, 4],
        },
        paint: {
          "text-color": ["case", ["==", ["get", "start"], true], "#f5c77e", ["==", ["get", "campaign"], true], "#f3d9a8", "#e6eaf0"],
          "text-halo-color": "#0b0f16", "text-halo-width": 1.4, "text-halo-blur": 0.4,
        },
      });
    map.addLayer({
      id: "label-continent", type: "symbol", source: "places", maxzoom: 4.5, filter: ["==", ["get", "kind"], "continent"],
      layout: {
        "text-field": ["upcase", ["get", "name"]], "text-font": ["Noto Sans Italic"], "text-size": 14,
        "text-letter-spacing": 0.25, "text-max-width": 12,
      },
      paint: { "text-color": "#f3ead2", "text-opacity": 0.85, "text-halo-color": "#0b0f16", "text-halo-width": 1.2 },
    });
    for (const [id, kind, minzoom, size] of [["label-village", "village", VILLAGE_NAMES_FROM, 10.5],
      ["label-hamlet", "hamlet", HAMLET_NAMES_FROM, 9.5]] as const) {
      map.addLayer({
        id, type: "symbol", source: "villages", minzoom, filter: ["==", ["get", "kind"], kind],
        layout: {
          "text-field": ["get", "name"], "text-font": ["Noto Sans Regular"], "text-size": size, "text-anchor": "bottom",
          "text-offset": [0, -0.45], "text-max-width": 9, "text-padding": 2, "symbol-sort-key": kind === "village" ? 5 : 6,
        },
        paint: { "text-color": "#d6dbe2", "text-halo-color": "#0b0f16", "text-halo-width": 1.2 },
      });
    }
    const notStart = ["!=", ["get", "start"], true];  // the start town has its own (capital) label
    placeLabel("label-local", ["all", notStart, ["!", ["in", ["get", "kind"], ["literal", ["continent", "capital", "city", "town"]]]]], 9, 11);
    map.setLayoutProperty("label-local", "text-offset", ["step", ["zoom"], ["literal", [0, -0.6]], PLACE_ICONS_FROM, ["literal", [0, -1.4]]]);
    placeLabel("label-town", ["all", notStart, ["==", ["get", "kind"], "town"]], 6.5, 11);
    placeLabel("label-city", ["all", notStart, ["==", ["get", "kind"], "city"]], 5, 12);
    placeLabel("label-capital", ["any", ["==", ["get", "kind"], "capital"], ["==", ["get", "start"], true]], 0, 12.5,
      "Noto Sans Medium");
    const pick = (layer: string) => (e: maplibregl.MapLayerMouseEvent) => {
      const f = e.features?.[0];
      if (!f || Date.now() < quietUntil.current) return;
      if (layer === "province-fill" && map.getLayer("place-icons")
        && map.queryRenderedFeatures(e.point, { layers: ["place-icons"] }).length) return;  // the place's card instead
      if (layer === "villages") {
        const p = f.properties ?? {};
        const popup = new maplibregl.Popup({ closeButton: false, maxWidth: "240px" })
          .setLngLat(e.lngLat)
          .setHTML(`<div style="color:#14171c"><b>${escape(p.name)}</b><br/>A ${escape(p.kind)}${p.near ? `, ${escape(String(p.near_km))} km from ${escape(p.near)}` : ""}`
            + `<br/><span class="lwe-village-plan" style="color:#6b7280">Village plan…</span></div>`)
          .addTo(map);
        const [vlon, vlat] = (f.geometry as GeoJSON.Point).coordinates;
        api.villagePlan(String(p.name ?? ""), String(p.kind ?? "village"), vlon, vlat).then((plan) => {
          const el = popup.getElement()?.querySelector(".lwe-village-plan");
          if (el) el.outerHTML = `<a href="${escape(plan.link)}" target="_blank" rel="noreferrer" style="color:#b86d12">Village plan ↗</a>`;
        }).catch(() => undefined);
        return;
      }
      if (layer === "province-fill" && map.getLayer("villages")
        && map.queryRenderedFeatures(e.point, { layers: ["villages"] }).length) return;  // the village's note instead
      if (layer === "province-fill" && map.getLayer("footprint-hit")
        && map.queryRenderedFeatures(e.point, { layers: ["footprint-hit"] }).length) return;  // the map's place instead
      if (layer === "footprint-hit"
        && map.queryRenderedFeatures(e.point, { layers: ["places", "events", "villages", "companies"].filter((l) => map.getLayer(l)) }).length) return;
      if (layer !== "companies" && map.getLayer("companies")
        && map.queryRenderedFeatures(e.point, { layers: ["companies"] }).length) return;  // the company's card instead
      const id = layer === "province-fill" ? `Province/${f.id ?? f.properties?.pid}`
        : layer === "footprint-hit" ? f.properties?.place : f.properties?.id;
      if (id && layer !== "events") openRef.current(id);
      if (layer === "events") {
        new maplibregl.Popup({ closeButton: false, maxWidth: "280px" })
          .setLngLat(e.lngLat)
          .setHTML(`<div style="color:#14171c"><b>${escape(cap(dayText(calendarNow(), f.properties?.day)))}: ${escape(f.properties?.title)}</b><br/>${escape(f.properties?.summary ?? "")}</div>`)
          .addTo(map);
      }
    };
    for (const l of ["province-fill", "places", "place-icons", "events", "villages", "footprint-hit", "companies"]) {
      map.on("click", l, pick(l));
      map.on("mouseenter", l, () => (map.getCanvas().style.cursor = "pointer"));
      map.on("mouseleave", l, () => (map.getCanvas().style.cursor = ""));
    }
    // the whole world, unless a link is taking the map somewhere
    if (a.centre && !travelNext.current && !travelled.current) map.flyTo({ center: a.centre, zoom: 2.2, speed: 0.6 });
  }, [ready, state]);

  // ------------------------------------------------------------------ the world round the region (#74)
  useEffect(() => {
    const map = mapRef.current;
    const a = state?.atlas;
    if (!map || !ready || !a || loadedSlug.current !== a.slug || !map.getLayer("land")) return;
    if (!a.outer) {  // still being made: look again in a while
      const timer = window.setTimeout(() => void load(), 30000);
      return () => window.clearTimeout(timer);
    }
    if (map.getSource("outer-base")) return;
    map.addSource("outer-base", { type: "vector", url: `pmtiles://${location.origin}${api.atlasOuterFile(a.slug, "tiles.pmtiles")}?v=${a.outer}` });
    const o = (layer: string) => ({ source: "outer-base", "source-layer": layer });
    // the same paints as the region's own layers, beneath the region's own (land it has outside its map frame, an
    // island the DM added, shows over the sea round it) and the parchment (which draws all of it in its own hand)
    map.addLayer({ id: "outer-land", type: "fill", ...o("land"), paint: { "fill-color": "#cdbf95" } }, UNDER_REGION);
    map.addLayer({ id: "outer-biomes", type: "fill", ...o("biomes"),
      paint: { "fill-color": ["get", "color"], "fill-opacity": 0.75 } }, UNDER_REGION);
    map.addLayer({ id: "outer-rivers", type: "line", ...o("rivers"),
      paint: { "line-color": "#5b9bd5", "line-width": ["interpolate", ["linear"], ["zoom"], 1, 0.5, 7, 1.8] } }, UNDER_REGION);
    map.addLayer({ id: "outer-roads", type: "line", ...o("roads"), minzoom: 3,
      filter: ["!=", ["get", "group"], "searoutes"],
      paint: { "line-color": ["match", ["get", "group"], "highways", "#7a2d1e", "trails", "#8a6a3f", "#6b4f2a"],
        "line-width": ["match", ["get", "group"], "highways", 1.4, "trails", 0.6, 0.9], "line-opacity": 0.8 } }, UNDER_REGION);
    map.addLayer({ id: "party-fog-outer", type: "fill", ...o("land"), layout: { visibility: "none" },
      paint: { "fill-color": "#0b0f16", "fill-opacity": 0.9 } }, "places");
    map.addLayer({ id: "outer-towns", type: "circle", ...o("burgs"), minzoom: 4,
      filter: ["any", ["get", "capital"], [">=", ["zoom"], 6]],
      paint: { "circle-radius": ["case", ["get", "capital"], 3.5, 2.2], "circle-color": "#d9d2bd",
        "circle-stroke-color": "#0d0f12", "circle-stroke-width": 1, "circle-opacity": 0.8 } }, "places");
    map.addLayer({ id: "label-outer-town", type: "symbol", ...o("burgs"), minzoom: 5,
      filter: ["any", ["get", "capital"], [">=", ["zoom"], 6.5]],
      layout: { "text-field": ["get", "name"], "text-font": ["Noto Sans Regular"], "text-size": 11, "text-anchor": "bottom",
        "text-offset": [0, -0.5], "text-max-width": 9, "text-padding": 3, "symbol-sort-key": 7 },
      paint: { "text-color": "#d6dbe2", "text-halo-color": "#0b0f16", "text-halo-width": 1.2, "text-opacity": 0.85 } });
    // names for the great lands and the oceans, far out
    map.addSource("outer-labels", { type: "geojson", data: `${location.origin}${api.atlasOuterFile(a.slug, "labels.geojson")}?v=${a.outer}` });
    map.addLayer({ id: "label-water-ocean", type: "symbol", source: "outer-labels", maxzoom: 6,
      filter: ["==", ["get", "kind"], "ocean"],
      layout: { "text-field": ["upcase", ["get", "name"]], "text-font": ["Noto Sans Italic"], "text-size": 16,
        "text-letter-spacing": 0.35, "text-max-width": 12, "symbol-sort-key": 25 },
      paint: { "text-color": "#b9d6ea", "text-halo-color": "#0b0f16", "text-halo-width": 1, "text-opacity": 0.85 } });
    map.addLayer({ id: "label-outer-land", type: "symbol", source: "outer-labels", maxzoom: 5.5,
      filter: ["==", ["get", "kind"], "land"],
      layout: { "text-field": ["upcase", ["get", "name"]], "text-font": ["Noto Sans Italic"], "text-size": 13,
        "text-letter-spacing": 0.25, "text-max-width": 12, "symbol-sort-key": 24 },
      paint: { "text-color": "#f3ead2", "text-halo-color": "#0b0f16", "text-halo-width": 1.2, "text-opacity": 0.85 } });
    setOuterAdded((n) => n + 1);  // the look and the view apply to the new layers
  }, [ready, state, load]);

  // ------------------------------------------------------------------ the world in detail, block by block (#132)
  useEffect(() => {
    const map = mapRef.current;
    const a = state?.atlas;
    const d = a?.outer_detail;
    if (!map || !ready || !a || !d || !map.getSource("outer-base")) return;
    const timer = d.building ? window.setTimeout(() => void load(), 60000) : undefined;  // more blocks on the way
    if (d.mask) {
      const mask = d.mask;
      const src = map.getSource("outer-detail-mask") as maplibregl.GeoJSONSource | undefined;
      if (src) src.setData(mask as any);
      else {
        map.addSource("outer-detail-mask", { type: "geojson", data: mask as any });
        // the coarse world is covered where the detail stands in for it: sea, then the blocks' own layers
        map.addLayer({ id: "outer-detail-sea", type: "fill", source: "outer-detail-mask",
          paint: { "fill-color": "#16324f" } }, UNDER_REGION);
      }
      const away = ["!", ["within", mask]];  // coarse towns where a block now has its own
      map.setFilter("outer-towns", ["all", ["any", ["get", "capital"], [">=", ["zoom"], 6]], away] as any);
      map.setFilter("label-outer-town", ["all", ["any", ["get", "capital"], [">=", ["zoom"], 6.5]], away] as any);
    }
    if (d.tiles && d.v) {
      const url = `pmtiles://${location.origin}${api.atlasOuterFile(a.slug, "detail.pmtiles")}?v=${d.v}`;
      const src = map.getSource("outer-detail") as maplibregl.VectorTileSource | undefined;
      if (src) {
        if ((src as any).url !== url) src.setUrl(url);
      } else {
        map.addSource("outer-detail", { type: "vector", url });
        const o = (layer: string) => ({ source: "outer-detail", "source-layer": layer });
        map.addLayer({ id: "detail-land", type: "fill", ...o("land"), paint: { "fill-color": "#cdbf95" } }, UNDER_REGION);
        map.addLayer({ id: "detail-biomes", type: "fill", ...o("biomes"),
          paint: { "fill-color": ["get", "color"], "fill-opacity": 0.75 } }, UNDER_REGION);
        map.addLayer({ id: "detail-rivers", type: "line", ...o("rivers"),
          paint: { "line-color": "#5b9bd5", "line-width": ["interpolate", ["linear"], ["zoom"], 1, 0.5, 7, 1.8] } }, UNDER_REGION);
        map.addLayer({ id: "detail-roads", type: "line", ...o("roads"), minzoom: 3,
          filter: ["!=", ["get", "group"], "searoutes"],
          paint: { "line-color": ["match", ["get", "group"], "highways", "#7a2d1e", "trails", "#8a6a3f", "#6b4f2a"],
            "line-width": ["match", ["get", "group"], "highways", 1.4, "trails", 0.6, 0.9], "line-opacity": 0.8 } }, UNDER_REGION);
        map.addLayer({ id: "party-fog-detail", type: "fill", ...o("land"), layout: { visibility: "none" },
          paint: { "fill-color": "#0b0f16", "fill-opacity": 0.9 } }, "places");
        // towns and villages at the zooms the region's own appear
        map.addLayer({ id: "detail-towns", type: "circle", ...o("burgs"), minzoom: 4,
          filter: ["any", ["get", "capital"], [">=", ["zoom"], 6]],
          paint: { "circle-radius": ["case", ["get", "capital"], 3.5, 2.2], "circle-color": "#d9d2bd",
            "circle-stroke-color": "#0d0f12", "circle-stroke-width": 1, "circle-opacity": 0.8 } }, "places");
        map.addLayer({ id: "detail-villages", type: "circle", ...o("villages"), minzoom: VILLAGE_DOTS_FROM,
          paint: { "circle-radius": ["case", ["==", ["get", "kind"], "village"], 2.6, 1.8], "circle-color": "#cfc6ae",
            "circle-stroke-color": "#0d0f12", "circle-stroke-width": 0.8, "circle-opacity": 0.85 } }, "places");
        map.addLayer({ id: "label-detail-town", type: "symbol", ...o("burgs"), minzoom: 5,
          filter: ["any", ["get", "capital"], [">=", ["zoom"], 6.5]],
          layout: { "text-field": ["get", "name"], "text-font": ["Noto Sans Regular"], "text-size": 11, "text-anchor": "bottom",
            "text-offset": [0, -0.5], "text-max-width": 9, "text-padding": 3, "symbol-sort-key": 7 },
          paint: { "text-color": "#d6dbe2", "text-halo-color": "#0b0f16", "text-halo-width": 1.2, "text-opacity": 0.85 } });
        for (const [id, kind, minzoom, size] of [["label-detail-village", "village", VILLAGE_NAMES_FROM, 10.5],
          ["label-detail-hamlet", "hamlet", HAMLET_NAMES_FROM, 9.5]] as const) {
          map.addLayer({ id, type: "symbol", ...o("villages"), minzoom, filter: ["==", ["get", "kind"], kind],
            layout: { "text-field": ["get", "name"], "text-font": ["Noto Sans Regular"], "text-size": size,
              "text-anchor": "bottom", "text-offset": [0, -0.45], "text-max-width": 9, "text-padding": 2,
              "symbol-sort-key": kind === "village" ? 8 : 9 },
            paint: { "text-color": "#d6dbe2", "text-halo-color": "#0b0f16", "text-halo-width": 1.2 } });
        }
        setOuterAdded((n) => n + 1);  // the look and the view apply to the new layers
      }
    }
    return () => window.clearTimeout(timer);
  }, [ready, state, load]);

  // ------------------------------------------------------------------ live layers on every state change
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !state?.atlas || loadedSlug.current !== state.atlas.slug || !map.getSource("places")) return;
    const tiled = state.atlas.has_tiles;
    for (const [uid, p] of Object.entries(state.provinces)) {
      map.setFeatureState(
        tiled ? { source: "base", sourceLayer: "provinces", id: uid } : { source: "l-provinces", id: uid },
        { color: fortunesOn && state.view !== "party" ? (p.fortunes ? FORTUNE_COLORS[p.fortunes] : "rgba(0,0,0,0)")
            : resourcesOn && state.view !== "party" ? (p.known_for ? RESOURCE_COLORS[p.known_for] : "rgba(0,0,0,0)") : p.color,
          changed: p.changed, fog: p.known === "visited" ? 0 : p.known === "heard" ? 1 : 2 },
      );
    }
    (map.getSource("places") as GeoJSONSource).setData(state.places);
    map.setPaintProperty("places", "circle-color", fortunesOn && state.view !== "party"
      ? ["match", ["coalesce", ["get", "fortunes"], ""], ...Object.entries(FORTUNE_COLORS).flat(), ["case", ["get", "campaign"], "#f0ad4e", "#e6eaf0"]]
      : ["case", ["get", "campaign"], "#f0ad4e", "#e6eaf0"]);
    (map.getSource("province-labels") as GeoJSONSource).setData({
      type: "FeatureCollection",
      features: Object.values(state.provinces)
        .filter((p) => p.name && p.lon !== null && p.lat !== null && (state.view !== "party" || p.known))
        .map((p) => ({ type: "Feature", properties: { name: p.name, known: p.known },
          geometry: { type: "Point", coordinates: [p.lon as number, p.lat as number] } })),
    });
    const evs = showSecret ? state.events : { ...state.events, features: state.events.features.filter((f) => f.properties?.visibility !== "secret") };
    (map.getSource("events") as GeoJSONSource).setData(evs);
    (map.getSource("rumors") as GeoJSONSource).setData(state.rumors);
    (map.getSource("companies") as GeoJSONSource).setData(state.companies ?? { type: "FeatureCollection", features: [] });
    (map.getSource("marches") as GeoJSONSource).setData(state.marches ?? { type: "FeatureCollection", features: [] });
    // Linked VTT battle maps, drawn at true scale (visible once zoomed into a town)
    const fps = state.maps ?? [];
    (map.getSource("footprints") as GeoJSONSource).setData({
      type: "FeatureCollection",
      features: fps.map((f) => ({ type: "Feature", properties: { id: f.id, name: f.name, place: f.place },
        geometry: { type: "Polygon", coordinates: [[...f.corners, f.corners[0]]] } })),
    });
    // Town plans at true scale (atlas/townmap.py): districts first, buildings and streets as you zoom in
    const towns = state.towns ?? [];
    for (const old of townIds.current) {
      if (!towns.some((t) => townSource(t.url) === old)) removeTown(map, old);
    }
    townIds.current = towns.map((t) => townSource(t.url));
    for (const t of towns) addTown(map, townSource(t.url), `${location.origin}${t.url}`, lookRef.current);
    footprintsRef.current = fps;
    syncFootprints(map, fps, footprintIds, true);
  }, [ready, state, showSecret, fortunesOn, resourcesOn]);  // ready too: the world can arrive before the globe has loaded, and the layers
  // effect above adds the sources only once it has; without it the places, events and battle maps stayed empty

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
  // a card opened from a link or a name in another card takes the map to it once it has loaded (a click on the map or
  // a search hit has already moved it)
  const travelNext = useRef<string | null>(null);
  const travelled = useRef(false);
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
        <Button variant="primary" className="mt-3" onClick={() => navigate({ page: "new" })}>✦ Make a new world…</Button>
      </Empty>
    );
  }

  const dmWrite = !!detail && detail.view !== "party" && writable;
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
            ⚙ Options {optsOpen ? "▴" : "▾"}
          </Button>
          <div className="col-span-2 md:col-span-1">
          <Field label={day === null || !calendar ? `In-world day: ${day ?? "…"}${state ? ` of ${state.max_day}` : ""}` : `${dayTxt(day)} (day ${day}${state ? ` of ${state.max_day}` : ""})`}>
            <div className="flex items-center gap-2">
              <Button variant="ghost" onClick={() => { if (!playing && state && (day ?? 0) >= state.max_day) setDay(0); setPlaying(!playing); }} title="Play through the days">
                {playing ? "❚❚" : "▶"}
              </Button>
              <input type="range" min={0} max={state?.max_day ?? 30} value={day ?? today ?? 0} onChange={(e) => setDay(+e.target.value)}
                aria-label="In-world day" className="w-full accent-amber-500" />
              {writable && branch === "main" && (
                <Button variant="ghost" title="The world's calendar: months, festivals, eras and today"
                  onClick={() => window.dispatchEvent(new Event(CALENDAR_EVENT))}>📅</Button>
              )}
            </div>
            {branch === "main" && state && today !== null && (
              day !== null && day !== today ? (
                <div className="mt-1 flex flex-wrap gap-x-3 text-xs">
                  <button type="button" className="text-ember-300 underline-offset-2 hover:underline" onClick={toToday}>Back to today</button>
                  <button type="button" className="text-ink-400 underline-offset-2 hover:text-ink-200 hover:underline"
                    title="Move the world's today here: where the map opens and new things are dated"
                    onClick={async () => {
                      if (!window.confirm(`Make ${dayTxt(day)} (day ${day}) today? The map opens there and new things are dated from it.`)) return;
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
            <div className="inline-flex rounded-lg bg-ink-800 p-0.5 ring-1 ring-ink-700" title="Party view: only what the player characters know">
              {(["dm", "party"] as const).map((v) => (
                <button key={v} type="button"
                  className={cx("rounded-md px-2.5 py-1 text-xs font-medium", view === v ? "bg-amber-500 text-ink-950" : "text-ink-300 hover:text-ink-100")}
                  onClick={() => { setView(v); closeDetail(); }}>
                  {v === "dm" ? "DM view" : "Party view"}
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
                  {tableBusy ? <Spinner /> : "▶"} Party map on the tabletop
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
                <label className="flex items-center gap-1.5" title="Colour towns and provinces by their fortunes: thriving, steady, poor, ruined">
                  <input type="checkbox" className="accent-amber-500" checked={fortunesOn} onChange={(e) => { setFortunesOn(e.target.checked); if (e.target.checked) setResourcesOn(false); }} />
                  Fortunes
                </label>
                <label className="flex items-center gap-1.5" title="Colour provinces by what they're known for: timber, fish, stone, a metal, or their farms">
                  <input type="checkbox" className="accent-amber-500" checked={resourcesOn} onChange={(e) => { setResourcesOn(e.target.checked); if (e.target.checked) setFortunesOn(false); }} />
                  Resources
                </label>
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
          <MapKey look={look} view={view} fortunes={fortunesOn && view === "dm"} resources={resourcesOn && view === "dm"} />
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
          {dungeonAt && createPortal(
            <DungeonWizard at={dungeonAt} branch={branch} day={day} onClose={() => setDungeonAt(null)}
              onMade={(id) => { setDungeonAt(null); load(); setTrail([]); setEditing(false); openDetail(id); }} />,
            document.body)}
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
              <button type="button" aria-label="Dismiss" className="text-ink-400 hover:text-ink-100" onClick={() => setEnded(null)}>✕</button>
              {ended.error && <span className="w-full text-xs text-rose-300">{ended.error}</span>}
            </div>
          )}
          {detail ? (
            <div className={cx("fixed inset-x-0 bottom-[var(--tabbar)] z-30 overflow-y-auto overscroll-contain rounded-t-2xl bg-ink-900 shadow-2xl shadow-black/60 xl:static xl:bg-transparent xl:z-auto xl:max-h-none xl:overflow-visible xl:rounded-none xl:shadow-none",
              sheetTall ? "max-h-[calc(100dvh-var(--tabbar)-env(safe-area-inset-top)-0.5rem)]" : "max-h-[45dvh]")}>
            <button type="button" onClick={() => setSheetTall((t) => !t)}
              aria-label={sheetTall ? "Show less of the card" : "Show more of the card"} aria-expanded={sheetTall}
              className="sticky top-0 z-10 flex h-7 w-full items-center justify-center rounded-t-2xl bg-ink-900 xl:hidden">
              <span className="h-1 w-10 rounded-full bg-ink-600" />
            </button>
            <Card className="rounded-t-none border-t-0 xl:rounded-t-xl xl:border-t" title={detail.name} subtitle={[detail.type, typeof detail.fields?.role === "string" ? detail.fields.role : null, detail.kind, detail.population ? `pop. ${detail.population.toLocaleString()}` : null].filter(Boolean).join(" · ")}
              actions={<>
                {!!trail.length && <Button variant="ghost" onClick={back} title="Back to what was open before">← Back</Button>}
                {dmWrite && !!Object.keys(detail.editable ?? {}).length && (
                  <Button variant="ghost" onClick={() => setEditing((e) => !e)}>{editing ? "Cancel" : "Edit"}</Button>
                )}
                {dmWrite && detail.editable?.lon && !NOT_MOVED.includes(detail.kind ?? "") && (
                  <Button variant="ghost" title="Drag its pin to where it stands on the map"
                    onClick={() => {
                      const c = mapRef.current?.getCenter();
                      const lon = typeof detail.fields?.lon === "number" ? detail.fields.lon : c?.lng ?? 0;
                      const lat = typeof detail.fields?.lat === "number" ? detail.fields.lat : c?.lat ?? 0;
                      setAdding(null);
                      setMoving({ id: detail.id, name: detail.name, lon, lat });
                      mapRef.current?.easeTo({ center: [lon, lat], zoom: Math.max(mapRef.current.getZoom(), PLACE_ICONS_FROM) });
                    }}>Move</Button>
                )}
                {dmWrite && MARCHERS.includes(detail.type) && !editing && (
                  <Button variant="ghost" title="Send it along the roads to a place: it arrives days later, at its pace"
                    onClick={() => setMarching((m) => !m)}>{marching ? "Stay" : "March…"}</Button>
                )}
                {dmWrite && !!detail.endings?.length && !editing && (
                  <Button variant="ghost" title="A death, a departure, a faction disbanded, a place destroyed…"
                    onClick={() => setEnding((e) => !e)}>{ending ? "Keep" : "End…"}</Button>
                )}
                <Button variant="ghost" aria-label="Close the card" onClick={() => { closeDetail(); setTrail([]); setEditing(false); }}>✕</Button>
              </>}>
              {dmWrite && <WriteBar branch={branch} day={day} today={today} onToday={toToday} />}
              {marching && (
                <MarchTo key={detail.id} detail={detail} branch={branch} day={day} onCancel={() => setMarching(false)}
                  onDone={() => { setMarching(false); openDetail(detail.id); load(); }} />
              )}
              {ending && (
                <EndIt key={detail.id} detail={detail} branch={branch} day={day} onCancel={() => setEnding(false)}
                  onEnded={(e) => { setEnded(e); closeDetail(); setTrail([]); load(); }} />
              )}
              {editing && detail.editable && (
                <EditDoc detail={detail} branch={branch} day={day} onCancel={() => setEditing(false)}
                  bar={<WriteBar branch={branch} day={day} today={today} onToday={toToday} />}
                  onSaved={() => { setEditing(false); openDetail(detail.id); load(); }} />
              )}
              <CardTabs tabs={cardTabs(detail)} tab={cardTab} onTab={setCardTab} />
              {cardTab === "about" && <>
                {detail.view === "party" && (
                  <p className="mb-1 text-xs text-ember-300">
                    {detail.party?.here ? "The party is here. " : ""}
                    {detail.party?.state === "visited" ? "The party has been here." : "The party has only heard of this place."}
                  </p>
                )}
                {detail.last_edit && dmWrite && (
                  <LastEdit edit={detail.last_edit} branch={branch} onUndone={() => { openDetail(detail.id); load(); }} />
                )}
                {detail.description && <p className="text-sm text-ink-300">{detail.description}</p>}
                {detail.on_road && (
                  <p className="mt-1 text-sm text-amber-200">
                    On the road to <Follow id={detail.on_road.to.id} name={detail.on_road.to.name} go={follow} />
                    {detail.on_road.from && <> from <Follow id={detail.on_road.from.id} name={detail.on_road.from.name} go={follow} /></>}
                    <span className="text-ink-400"> · set out d{detail.on_road.set_out}, arrives d{detail.on_road.arrives}{detail.on_road.pace ? ` (${detail.on_road.pace} pace)` : ""}</span>
                  </p>
                )}
                {detail.watching && (
                  <p className="mt-1 text-sm text-violet-300">
                    Watching <Follow id={detail.watching.town.id} name={detail.watching.town.name} go={follow} />: what happens there
                    reaches {detail.watching.faction.name} {detail.watching.late ? `${detail.watching.late} day${detail.watching.late === 1 ? "" : "s"} later` : "the same day"}.
                    <span className="text-ink-400"> The town's holder may catch them.</span>
                  </p>
                )}
                {detail.strength && detail.type === "Company" && (
                  <p className="mt-1 text-xs text-ink-400" title={detail.strength.units.join(", ")}>
                    Strength <span className="font-mono text-ink-200">{detail.strength.strength}</span> · {detail.strength.units.slice(0, 3).join(", ")}
                  </p>
                )}
                {detail.purse && view === "dm" && <PurseLine purse={detail.purse} />}
                {detail.output && view === "dm" && <OutputLine output={detail.output} />}
                {detail.summary && <p className="text-sm text-ink-300">{detail.day != null && <span className="mr-1 font-mono text-xs text-ink-400">d{detail.day}</span>}{detail.summary}</p>}
                <div className="mt-2 space-y-1 text-sm">
                  {detail.controller && <div><span className="text-ink-400">Held by</span> <Follow id={detail.controller.id} name={detail.controller.name} go={follow} /></div>}
                  {detail.province && <div><span className="text-ink-400">Province</span> <Follow id={detail.province.id} name={detail.province.name} go={follow} /></div>}
                  {detail.links?.map((l, i) => (
                    <div key={`${l.label}-${l.id}-${i}`}><span className="text-ink-400">{l.label}</span> <Follow id={l.id} name={l.name} go={follow} />{l.note && <span className="text-ink-400"> · {l.note}</span>}</div>
                  ))}
                </div>
                {!!detail.whereabouts?.length && <Section title="Whereabouts">{detail.whereabouts.map((p, i) => (
                  <li key={i} className={cx(day !== null && p.from <= day && (p.to === null || day < p.to) && "font-medium")}>
                    <span className="font-mono text-xs text-ink-400">{p.to === null ? `since d${p.from}` : `d${p.from}–${p.to}`}</span>{" "}
                    <Follow id={p.id} name={p.name} go={follow} />
                  </li>
                ))}</Section>}
                {!!detail.desires?.length && <Section title="Wants, needs and fears">{detail.desires.map((d, i) => (
                  <li key={i}><Badge tone={d.kind === "FEARS" ? "violet" : d.kind === "NEEDS" ? "ember" : "blue"}>{DESIRE[d.kind] ?? d.kind}</Badge>{" "}
                    {d.target ? <Follow id={d.target.id} name={d.target.name} go={follow} /> : <span className="text-ink-200">{d.text}</span>}
                    {d.target && d.text && <span className="text-ink-400"> · {d.text}</span>}
                  </li>
                ))}</Section>}
                {!!detail.relationships?.length && detail.view === "party" && <Relationships rel={detail.relationships} name={detail.name} go={follow} />}
                {detail.view !== "party" && detail.type === "Location" ? <>
                  {detail.kind === "dungeon" && <DungeonCard id={detail.id} branch={branch} />}
                  <AtPlace kind="Character" title="Who's here" place={detail} branch={branch} day={day} go={follow}
                    onChanged={() => { openDetail(detail.id); load(); }}
                    rows={detail.people.map((p) => ({ id: p.id, name: p.name, here: p.here,
                      note: [p.role, [p.species, p.char_class].filter(Boolean).join(" ")].filter(Boolean).join(" · ") }))} />
                  <AtPlace kind="Monster" title="Creatures" place={detail} branch={branch} day={day} go={follow}
                    onChanged={() => { openDetail(detail.id); load(); }}
                    rows={(detail.monsters ?? []).map((m) => ({ id: m.id, name: m.name, here: m.here,
                      note: [m.count && m.count > 1 ? `×${m.count}` : null, m.challenge ? `CR ${m.challenge}` : null].filter(Boolean).join(" · ") }))} />
                  <AtPlace kind="Item" title="Things" place={detail} branch={branch} day={day} go={follow}
                    onChanged={() => { openDetail(detail.id); load(); }}
                    rows={(detail.items ?? []).map((i) => ({ id: i.id, name: i.name, here: i.here,
                      note: [i.item_type, i.rarity].filter(Boolean).join(" · ") }))} />
                </> : <>
                {!!detail.people.length && <Section title="Who's here">{detail.people.map((p) => (
                  <li key={p.id}><Follow id={p.id} name={p.name} go={follow} /> <span className="text-ink-400">{p.role}{p.species ? ` · ${p.species}` : ""}{p.char_class ? ` ${p.char_class}` : ""}{p.srd_ref ? ` · SRD ${p.srd_ref.replace("srd:", "")}` : ""}</span></li>
                ))}</Section>}
                {!!detail.monsters?.length && <Section title="Creatures (SRD)">{detail.monsters.map((m) => (
                  <li key={m.id}><Follow id={m.id} name={m.name} go={follow} /> <span className="text-ink-400">CR {m.challenge}</span></li>
                ))}</Section>}
                </>}
                {!!detail.rumors.length && <Section title="Rumours heard here">{detail.rumors.map((r, i) => <li key={i} className="italic">{r.dialogue} {r.accuracy && <Badge tone={accuracyTone(r.accuracy)}>{r.accuracy}</Badge>}</li>)}</Section>}
                {detail.travel && <TravelInfo t={detail.travel} />}
              </>}
              {cardTab === "motives" && (
                <MotivesEditor detail={detail} branch={branch} day={day} go={follow}
                  onChanged={() => { openDetail(detail.id); load(); }} />
              )}
              {cardTab === "places" && <>
                {!!detail.places.length
                  ? <Section title={`Places in ${detail.name}`}>{detail.places.map((p) => <li key={p.id}><Follow id={p.id} name={p.name} go={follow} /> <span className="text-ink-400">{p.kind}</span></li>)}</Section>
                  : <p className="text-sm text-ink-400">No places inside {detail.name} yet.</p>}
                {dmWrite && detail.type === "Location" && (
                  <AddPlace key={detail.id} parent={detail} branch={branch} day={day} onAdded={(id) => { load(); follow(id); }} />
                )}
              </>}
              {cardTab === "shops" && (
                <ShopsPanel key={detail.id} place={detail.id} branch={branch} day={day} go={follow}
                  onChanged={() => { openDetail(detail.id); load(); }} />
              )}
              {cardTab === "ties" && <>
                {(detail.type === "Character" || detail.type === "Faction") && <>
                  <TiesEditor detail={detail} branch={branch} day={day} go={follow} onChanged={() => { openDetail(detail.id); load(); }} />
                  <KnowsEditor detail={detail} mode="knows" branch={branch} day={day} go={follow} onChanged={() => openDetail(detail.id)} />
                </>}
                <KnowsEditor detail={detail} mode="known_by" branch={branch} day={day} go={follow} onChanged={() => openDetail(detail.id)} />
              </>}
              {cardTab === "history" && <>
                {!!detail.events.length && <Section title="What happened">{detail.events.map((e) => <li key={e.id}><span className="font-mono text-xs text-ink-400">d{e.day}</span> <Follow id={e.id} name={e.title} go={follow} /></li>)}</Section>}
                {!!detail.goals?.length && detail.view === "party" && <Section title="Goals">{detail.goals.map((g) => (
                  <li key={g.id}>{g.name} <span className="text-ink-400">{g.progress ?? 0}/{g.segments ?? "?"}</span>{g.target && <> · <Follow id={g.target.id} name={g.target.name} go={follow} /></>}</li>
                ))}</Section>}
              </>}
              {cardTab === "maps" && <>
                {detail.town_plan && (
                  <TownPlanView plan={detail.town_plan} name={detail.name} placeId={detail.id} branch={branch} day={day}
                    dm={dmWrite} onSaved={() => { openDetail(detail.id); load(); }} />
                )}
                {detail.type === "Location" && dmWrite && (
                  <TableLink detail={detail} branch={branch} day={day}
                    onChanged={() => { openDetail(detail.id); load(); }} />
                )}
              </>}
              {cardTab === "tools" && <>
                {detail.party && writable && (
                  <PartyMark detail={detail} branch={branch} day={day} onChanged={() => { openDetail(detail.id); load(); }} />
                )}
                {["capital", "city", "town", "village"].includes(detail.kind ?? "") && (
                  <ReplaceWizardVersion placeId={detail.id} name={detail.name} branch={branch} day={day}
                    onDone={() => { openDetail(detail.id); load(); }} />
                )}
              </>}
            </Card>
            </div>
          ) : (
            <Card title="Realms" subtitle="Click a realm to see its lands, or a province, town or event pin on the map."
              actions={view !== "party" ? <Button variant="ghost" title="A guild, a cult, a noble house, a crew"
                onClick={async () => {
                  const f = await askNewFaction("", branch, day);
                  if (f) { load(); openDetail(f.id); }
                }}>＋ New faction</Button> : undefined}>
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

/** A settlement's plan from Watabou's Medieval Fantasy City Generator (villages too, so their plans go on the globe
 * like a town's), linked the way Azgaar's map generator links it. Drawn on Watabou's site; nothing is stored. */
function TownPlanView({ plan, name, placeId, branch, day, dm, onSaved }: {
  plan: TownPlan; name: string; placeId: string; branch: string; day: number | null; dm: boolean; onSaved: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [pinning, setPinning] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const what = plan.generator === "village" ? "Village plan" : "Town plan";
  // Render it into the tabletop's library (Chromium on the VTT draws Watabou's page), link it to this place, and
  // with `push` put it on the table: polled like a painting.
  const save = async (push: boolean) => {
    if (!confirmWrite("Saving the town plan")) return;
    setBusy(true); setErr(null); setStatus("Asking the tabletop to draw it…");
    try {
      const { job } = await api.saveTownPlan(placeId, { branch, day, push });
      for (;;) {
        await new Promise((r) => setTimeout(r, 2000));
        if (!alive.current) return;
        const s = await api.collectPaint(job);
        if (s.status === "error") throw new Error(s.error ?? "The tabletop couldn't save the plan");
        if (s.status === "done" && s.linked) {
          setStatus(push ? `Saved to your tabletop library and shown on the tabletop.` : `Saved to your tabletop library.`);
          onSaved();
          return;
        }
        setStatus(`${s.message || "Drawing the plan"}… ${s.progress != null ? Math.round(s.progress * 100) + "%" : ""}`);
      }
    } catch (e) {
      if (alive.current) { setErr(e instanceof Error ? e.message : String(e)); setStatus(null); }
    } finally {
      if (alive.current) setBusy(false);
    }
  };
  return (
    <div className="mt-3">
      <div className="mb-1 flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-ink-400">
        {what}
        <a className="ml-auto normal-case tracking-normal text-ember-300 hover:underline" href={plan.link} target="_blank"
          rel="noreferrer" title={`Open ${name} full size on Watabou's ${plan.generator === "village" ? "Village" : "Medieval Fantasy City"} Generator`}>
          Open full size ↗
        </a>
      </div>
      {open ? (
        <iframe src={plan.preview} title={`${what}: ${name}`} loading="lazy"
          className="h-56 w-full rounded-lg border border-ink-700 bg-[#f4efe1]" referrerPolicy="no-referrer" />
      ) : (
        <button type="button" onClick={() => setOpen(true)}
          className="flex h-14 w-full items-center justify-center gap-2 rounded-lg border border-dashed border-ink-600 text-sm text-ink-300 hover:border-ember-500 hover:text-ember-300">
          ▦ Show the {what.toLowerCase()} of {name}
        </button>
      )}
      {plan.from_lore && Object.keys(plan.from_lore).length > 0 && (
        <p className="mt-1 text-[11px] text-ink-400">
          Matches its lore: {Object.entries(plan.from_lore).map(([k, words]) =>
            `${{ plaza: "a market square", temple: "a temple", walls: "walls", citadel: "a castle", shanty: "a shanty town" }[k] ?? k} (${words.join(", ")})`).join("; ")}.
        </p>
      )}
      {dm && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          <Button variant="primary" disabled={busy} onClick={() => save(true)}
            title="Save this plan to your tabletop's library, link it to this place, and show it on the tabletop">
            {busy ? <Spinner /> : "▶"} Show on the tabletop
          </Button>
          <Button variant="secondary" disabled={busy} onClick={() => save(false)}
            title="Save it to your tabletop's library and link it to this place, without changing the table">
            Save to library
          </Button>
          {plan.generator !== "custom" && (
            <Button variant="secondary" disabled={busy} onClick={() => setPinning(true)}
              title="Show where this place's districts, buildings and hideouts are on its saved plan">
              📍 Pin places
            </Button>
          )}
        </div>
      )}
      {dm && (
        <OwnPlan placeId={placeId} name={name} branch={branch} day={day} onSaved={onSaved} />
      )}
      {pinning && (
        <PlanPinEditor placeId={placeId} branch={branch} day={day} onClose={() => setPinning(false)}
          onResave={() => save(false)} onSaved={onSaved} />
      )}
      {status && <p className="mt-1 text-xs text-emerald-300">{status}</p>}
      {err && <p className="mt-1 text-xs text-rose-300">{err}</p>}
      <p className="mt-1 text-[11px] text-ink-500">
        Drawn by Watabou's free generators, the same plan every time{dm ? "; saved plans stay in your tabletop's map library" : ""}.
      </p>
    </div>
  );
}

const LAYOUT_CHOICES: [string, string, string][] = [
  ["grown", "Grown", "Old Rome or London: streets that grew over centuries, winding from the gates to the centre"],
  ["planned", "Planned", "A founded Roman colony: a regular grid at the core, each newer quarter turned a little"],
  ["grid", "Grid", "Alexandria: one grid for the whole city, two great avenues crossing at the centre"],
];

/** Our own city generator (atlas/citygen): the town laid out where it is on the atlas, from what the world says about
 * it (its people, walls, port, great buildings and districts), saved as its plan and laid on the globe. */
function OwnPlan({ placeId, name, branch, day, onSaved }: {
  placeId: string; name: string; branch: string; day: number | null; onSaved: () => void;
}) {
  const [layout, setLayout] = useState("planned");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const draw = async (push: boolean) => {
    if (!confirmWrite("Drawing the plan")) return;
    setBusy(true); setErr(null); setStatus("Laying out the streets…");
    try {
      const { job } = await api.ownPlan(placeId, { branch, day, layout, push });
      for (;;) {
        await new Promise((r) => setTimeout(r, 2000));
        if (!alive.current) return;
        const s = await api.ownPlanJob(job);
        if (s.status === "failed") throw new Error(s.error ?? "The plan couldn't be drawn");
        if (s.status === "done") {
          const sp = s.spec;
          setStatus(`Drawn and saved${push ? " and put on the table" : ""}${sp ? `: ${sp.population.toLocaleString()} people, ${sp.walls === "boundary" ? "walled" : "unwalled"}${sp.wharves ? `, ${sp.wharves} wharves` : ""}, ${sp.landmarks.join(", ")}` : ""}. Zoom in on the globe to walk its streets.`);
          onSaved();
          return;
        }
        setStatus(s.message ?? "Working…");
      }
    } catch (e) {
      if (alive.current) { setErr(e instanceof Error ? e.message : String(e)); setStatus(null); }
    } finally {
      if (alive.current) setBusy(false);
    }
  };
  return (
    <div className="mt-3 rounded-lg border border-ink-700 bg-ink-950/40 p-2.5">
      <div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-400">Draw our own plan</div>
      <p className="mb-2 text-[11px] text-ink-400">
        {name} laid out where it stands on the atlas, from its population, lore (walls, port, palace, baths…) and
        districts. Takes about a minute; it replaces the saved plan and the streets on the globe.
      </p>
      <div className="flex flex-wrap items-center gap-1.5">
        <select className={cx(inputCls, "w-auto")} value={layout} onChange={(e) => setLayout(e.target.value)} disabled={busy}
          title={LAYOUT_CHOICES.find((l) => l[0] === layout)?.[2]}>
          {LAYOUT_CHOICES.map(([v, label, hint]) => <option key={v} value={v} title={hint}>{label} streets</option>)}
        </select>
        <Button variant="primary" disabled={busy} onClick={() => draw(false)}
          title="Draw it, save it to your tabletop's library as this town's plan, and lay it on the globe">
          {busy ? <Spinner /> : "✎"} Draw
        </Button>
        <Button variant="secondary" disabled={busy} onClick={() => draw(true)} title="The same, and show it on the tabletop">
          Draw and show on the tabletop
        </Button>
      </div>
      <p className="mt-1 text-[11px] text-ink-500">{LAYOUT_CHOICES.find((l) => l[0] === layout)?.[2]}.</p>
      {status && <p className="mt-1 text-xs text-emerald-300">{status}</p>}
      {err && <p className="mt-1 text-xs text-rose-300">{err}</p>}
    </div>
  );
}

/** Pin a town's places on its saved plan: Watabou's plan doesn't say where its districts are, so the DM shows where
 * each place is. Pins are numbered like the key; saving redraws the library map (and the table, if it's showing). */
function PlanPinEditor({ placeId, branch, day, onClose, onResave, onSaved }: {
  placeId: string; branch: string; day: number | null; onClose: () => void; onResave: () => void; onSaved: () => void;
}) {
  const [info, setInfo] = useState<PlanPins | null>(null);
  const [pins, setPins] = useState<Record<string, [number, number] | null>>({});
  const [pick, setPick] = useState<string | null>(null);
  const [broken, setBroken] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api.planPins(placeId, branch, day).then((i) => {
      setInfo(i);
      setPins(Object.fromEntries(i.places.map((p) => [p.id, p.pin])));
      setPick(i.places.find((p) => !p.pin)?.id ?? i.places[0]?.id ?? null);
    }).catch((e) => setErr(e instanceof Error ? e.message : String(e)));
  }, [placeId, branch, day]);
  const places = info?.places ?? [];
  const place = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!pick) return;
    const r = e.currentTarget.getBoundingClientRect();
    const xy: [number, number] = [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height];
    const next = { ...pins, [pick]: xy };
    setPins(next);
    // then the next place still without a pin, so placing them all is click, click, click
    const after = places.slice(places.findIndex((p) => p.id === pick) + 1).concat(places);
    setPick(after.find((p) => !next[p.id])?.id ?? pick);
  };
  const changed = places.some((p) => JSON.stringify(p.pin) !== JSON.stringify(pins[p.id] ?? null));
  const save = async () => {
    setBusy(true); setErr(null); setStatus("Redrawing the plan…");
    try {
      const r = await api.setPlanPins(placeId, { branch, day, pins });
      if (r.job) {
        for (;;) {
          await new Promise((res) => setTimeout(res, 2000));
          const s = await api.collectPaint(r.job);
          if (s.status === "error") throw new Error(s.error ?? "The tabletop couldn't draw the plan");
          if (s.status === "done") break;
          setStatus(`${s.message || "Drawing the plan"}…`);
        }
      }
      setStatus(r.map ? "Saved: the plan in your library has its pins (and the table, if it's showing it)."
        : "Pins saved. Save the plan to your library to see them on it.");
      onSaved();
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); setStatus(null); }
    finally { setBusy(false); }
  };
  return (
    <div className="fixed inset-0 z-50 flex flex-col gap-2 overflow-auto bg-ink-950/95 p-3" role="dialog"
      aria-label={`Pin places on the plan of ${info?.name ?? "this town"}`}>
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-semibold text-ink-100">Pin places on the plan of {info?.name ?? "…"}</h2>
        <span className="text-xs text-ink-400">Pick a place, then click where it is on the plan.</span>
        <div className="ml-auto flex gap-1.5">
          <Button variant="primary" disabled={busy || !changed} onClick={save}>{busy ? <Spinner /> : null} Save pins</Button>
          <Button variant="ghost" onClick={onClose}>Close</Button>
        </div>
      </div>
      {status && <p className="text-xs text-emerald-300">{status}</p>}
      {err && <p className="text-xs text-rose-300">{err}</p>}
      {info && !places.length && (
        <p className="text-sm text-ink-300">{info.name} has no places in it yet: add some (or ingest your notes), then pin them.</p>)}
      {info && places.length > 0 && (!info.bare || broken) && (
        <div className="space-y-2 text-sm text-ink-300">
          <p>{info.bare ? "This plan was saved before pins could be added." : "The plan isn't in your tabletop's library yet."}
            {" "}Save it there first, then pin its places.</p>
          <Button variant="secondary" onClick={() => { onResave(); onClose(); }}>Save the plan to the library</Button>
        </div>
      )}
      {info?.bare && !broken && places.length > 0 && (
        <div className="flex flex-col gap-3 lg:flex-row">
          <div className={`relative min-w-0 flex-1 self-start ${pick ? "cursor-crosshair" : ""}`} onClick={place}>
            <img src={info.bare} alt={`Plan of ${info.name}`} onError={() => setBroken(true)}
              className="block w-full select-none rounded border border-ink-700" draggable={false} />
            {places.map((p, i) => pins[p.id] && (
              <span key={p.id} title={p.name}
                className={`pointer-events-none absolute flex h-6 w-6 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border-2 text-xs font-bold shadow ${p.id === pick ? "border-ember-400 bg-ember-200 text-ink-950" : "border-[#342822] bg-[#faf4e6] text-[#342822]"}`}
                style={{ left: `${pins[p.id]![0] * 100}%`, top: `${pins[p.id]![1] * 100}%` }}>{i + 1}</span>
            ))}
          </div>
          <ol className="space-y-1 lg:w-72">
            {places.map((p, i) => (
              <li key={p.id}>
                <button type="button" onClick={() => setPick(p.id)}
                  className={`flex w-full items-start gap-2 rounded px-2 py-1 text-left text-sm ${p.id === pick ? "bg-ember-900/40 text-ember-200 ring-1 ring-ember-600" : "text-ink-200 hover:bg-ink-800"}`}>
                  <span className="w-5 shrink-0 text-right font-semibold">{i + 1}.</span>
                  <span className="min-w-0 flex-1">
                    {p.name}
                    <span className="block text-[11px] text-ink-400">
                      {[p.kind, p.faction].filter(Boolean).join(", ")}{pins[p.id] ? " · pinned" : p.id === pick ? " · click the plan" : " · in the key only"}
                    </span>
                  </span>
                  {pins[p.id] && (
                    <span role="button" tabIndex={0} className="text-[11px] text-ink-400 hover:text-rose-300"
                      onClick={(e) => { e.stopPropagation(); setPins({ ...pins, [p.id]: null }); }}
                      onKeyDown={(e) => { if (e.key === "Enter") { e.stopPropagation(); setPins({ ...pins, [p.id]: null }); } }}>
                      unpin
                    </span>
                  )}
                </button>
              </li>
            ))}
          </ol>
        </div>
      )}
    </div>
  );
}

/** End what the New World wizard invented at a town (its districts, notables, factions based there, their goals and
 * rumors) so the DM's own lore stands alone: lists it first, ends it on confirmation (kept in history). */
function ReplaceWizardVersion({ placeId, name, branch, day, onDone }: {
  placeId: string; name: string; branch: string; day: number | null; onDone: () => void;
}) {
  const [found, setFound] = useState<WizardVersion | null>(null);
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const run = async (dry_run: boolean) => {
    if (!dry_run && !confirmWrite("Replacing the wizard's version")) return;
    setBusy(true); setErr(null);
    try {
      const r = await api.replaceGenerated(placeId, { branch, day, dry_run });
      if (dry_run) {
        setFound(r);
        if (!r.places.length && !r.people.length && !r.factions.length && !r.goals.length && !r.rumors.length) {
          setMsg(`Nothing the wizard invented is left in ${name}.`); setFound(null);
        }
      } else {
        setFound(null); setMsg(`Ended ${r.ended} invented facts in ${name} from day ${r.day}. They stay in its history.`);
        onDone();
      }
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  const group = (label: string, refs: { id: string; name: string }[]) => refs.length > 0 && (
    <li><span className="text-ink-400">{label}:</span> {refs.map((r) => r.name).join(", ")}</li>
  );
  return (
    <div className="mt-4 rounded-lg border border-rose-500/30 p-2.5">
      <div className="mb-1 text-xs font-medium uppercase tracking-wide text-rose-300">Careful</div>
      {!found ? (
        <button type="button" disabled={busy} onClick={() => run(true)} className="text-xs text-ink-300 hover:text-ember-300"
          title="Your own lore for this place replaces what the New World wizard made up">
          {busy ? "Looking…" : "Replace the wizard's version of this place…"}
        </button>
      ) : (
        <div className="space-y-1.5 text-xs text-ink-200">
          <p>The New World wizard invented these for {name}. End them from day {found.day}, so only your own lore is
            left here? They stay in history; your party, your own additions and past events are kept.</p>
          <ul className="space-y-0.5">
            {group("Places", found.places)}{group("People", found.people)}{group("Factions", found.factions)}
            {group("Goals", found.goals)}{group("Rumours", found.rumors)}
          </ul>
          <label className="block pt-1">
            <span className="text-ink-300">Type <b>{name}</b> to confirm:</span>
            <input className={cx(inputCls, "mt-1 py-1 text-sm")} value={typed} onChange={(e) => setTyped(e.target.value)} />
          </label>
          <div className="flex gap-1.5">
            <Button variant="danger" disabled={busy || typed.trim().toLowerCase() !== name.trim().toLowerCase()}
              onClick={() => run(false)}>{busy ? <Spinner /> : null} End them</Button>
            <Button variant="ghost" onClick={() => { setFound(null); setTyped(""); }}>Cancel</Button>
          </div>
        </div>
      )}
      {msg && <p className="mt-1 text-xs text-emerald-300">{msg}</p>}
      {err && <p className="mt-1 text-xs text-rose-300">{err}</p>}
    </div>
  );
}

const LOCAL_ZOOM = 9; // close enough to pick a spot for a battle map

/** Zoomed in close: paint a battle map of the spot under the crosshair, described from the world around it. */
/** Battle maps of a whole area at once (#160): the tiles round the spot or the town's whole plan, sent across the
 * battle-map farm in waves so each is painted to match the ones made before it; followed in the job tray. */
function AreaMaps({ lon, lat, branch, day, town, cond, onStarted }: {
  lon: number; lat: number; branch: string; day: number | null; town: string | null; cond: Condition | "";
  onStarted: (message: string) => void;
}) {
  const [area, setArea] = useState<string>("");
  const [redo, setRedo] = useState(false);
  const [plan, setPlan] = useState<LocalMaps | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const body = useMemo(() => area ? {
    lon, lat, branch, day, redo, area: (area === "town" ? "town" : "around") as "town" | "around",
    radius: area === "town" ? 1 : Number(area), condition: cond || null,
  } : null, [area, lon, lat, branch, day, redo, cond]);
  useEffect(() => {
    setPlan(null); setErr(null);
    if (!body) return;
    let live = true;
    api.localMaps({ ...body, preview: true }).then((p) => { if (live) setPlan(p); })
      .catch((e) => { if (live) setErr((e as Error).message); });
    return () => { live = false; };
  }, [body]);
  const start = async () => {
    if (!body || !plan || !confirmWrite("Making the battle maps")) return;
    setBusy(true); setErr(null);
    try {
      const r = await api.localMaps(body);
      onStarted(r.job ? `${r.tiles} battle maps queued in ${r.waves.length} waves: follow them in the job tray.`
        : "Every tile there already has a battle map.");
    } catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  };
  return (
    <div className="space-y-1 border-t border-ink-800 pt-1.5">
      <div className="flex flex-wrap items-center gap-1.5">
        <select className={cx(inputCls, "w-auto py-1 text-xs")} value={area} onChange={(e) => setArea(e.target.value)}
          title="Battle maps that join up edge to edge, made across your battle-map machines">
          <option value="">Or a whole area at once…</option>
          <option value="1">This map and the 8 round it (3 × 3)</option>
          <option value="2">5 × 5 maps round here</option>
          <option value="3">7 × 7 maps round here</option>
          {town && <option value="town">All of {town}</option>}
        </select>
        {area && (
          <label className="flex items-center gap-1 text-xs text-ink-300" title="Make tiles that already have a map again">
            <input type="checkbox" checked={redo} onChange={(e) => setRedo(e.target.checked)} /> Redo existing
          </label>
        )}
      </div>
      {area && !plan && !err && <p className="text-xs text-ink-400"><Spinner className="h-3 w-3" /> Counting the maps…</p>}
      {plan && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-xs text-ink-300">
            {plan.tiles ? `${plan.tiles} battle maps in ${plan.waves.length} waves (neighbours never at once, so they join up)`
              : "Nothing to make"}
            {plan.existing ? `; ${plan.existing} already made, left as they are` : ""}
          </span>
          {plan.tiles > 0 && (
            <Button variant="primary" disabled={busy} onClick={start}
              title="Rendered across your battle-map machines; tiles with nothing to build are skipped">
              {busy ? <Spinner /> : "✦"} Make {plan.tiles} battle maps
            </Button>
          )}
        </div>
      )}
      {err && <p className="text-xs text-rose-300">{err}</p>}
    </div>
  );
}

/** A local map of the spot chosen from the map's menu (right-click or long-press: "Local map here"): a town's plan,
 * a battle map built from the plan or the atlas, or a painting from the words. */
function LocalPaint({ at, mapRef, branch, day, today, onToday, onClose, onLinked }: {
  at: { lon: number; lat: number; battle?: boolean }; mapRef: React.MutableRefObject<MlMap | null>; branch: string; day: number | null;
  today: number | null; onToday: () => void; onClose: () => void; onLinked: (place: string) => void;
}) {
  const [brief, setBrief] = useState<LocalBrief | null>(null);
  const [name, setName] = useState("");
  const [text, setText] = useState("");
  const [status, setStatus] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [cond, setCond] = useState<Condition | "">("");
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);

  useEffect(() => {
    let live = true;
    setErr(null); setStatus(null); setBusy(true);
    api.localBrief(+at.lon.toFixed(6), +at.lat.toFixed(6), branch, day)
      .then((b) => {
        if (!live) return;
        setBrief(b); setName(b.name); setText(b.description);
        if (!at.battle) return;
        // "Battle map here": built from the town's plan or the atlas straight away, if it can be
        if (b.look.settlement?.plan ? b.look.settlement.on_globe : b.look.renderable) {
          setBusy(false);
          paint(true, b);
        } else {
          setErr(b.look.settlement?.plan
            ? `${b.look.settlement.name}'s plan isn't on the globe yet, so no battle map can be built from it: save its plan first, or paint one.`
            : b.look.on_land ? "No battle map can be built from the atlas here (it needs a road or river through it, in country with trees): paint one from the words instead."
            : "That's open water: no battle map here.");
        }
      })
      .catch((e) => live && setErr((e as Error).message))
      .finally(() => live && setBusy(false));
    return () => { live = false; };
  }, [at, branch, day]);
  useEffect(() => {  // where the map will be: a pin on the spot
    const map = mapRef.current;
    if (!map) return;
    const pin = new maplibregl.Marker({ color: "#e0913a" }).setLngLat([at.lon, at.lat]).addTo(map);
    return () => { pin.remove(); };
  }, [at, mapRef]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape" && !busy) onClose(); };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [onClose, busy]);

  // A town or village under the crosshair: its Watabou plan is the local map (saved to the tabletop library, linked
  // to the place, and with `push` put on the table), polled like a painting.
  const savePlan = async (push: boolean) => {
    if (!brief) return;
    const s = brief.look.settlement!;
    if (!confirmWrite("Saving the plan")) return;
    setErr(null); setBusy(true);
    try {
      const r = await api.planHere({ lon: brief.look.lon, lat: brief.look.lat, branch, day, push });
      setBrief(null); setStatus(`Drawing the plan of ${s.name}…`);
      for (;;) {
        await new Promise((res) => setTimeout(res, 2000));
        if (!alive.current) return;
        const st = await api.collectPaint(r.job);
        if (!alive.current) return;
        if (st.status === "error") { setErr(st.error ?? "The tabletop couldn't save the plan"); setStatus(null); return; }
        if (st.linked) {
          setStatus(push ? `${s.name}'s plan is saved and on the tabletop.` : `${s.name}'s plan is saved to your library.`);
          onLinked(r.place);
          return;
        }
        setStatus(`Drawing the plan of ${s.name}… ${st.progress != null ? Math.round(st.progress * 100) + "%" : ""}`);
      }
    } catch (e) { setErr((e as Error).message); setStatus(null); }
    finally { setBusy(false); }
  };

  // `fromPlan`: rendered from the town's own streets (Blender + the painter) rather than painted from the words
  const paint = async (fromPlan = false, from: LocalBrief | null = brief) => {
    const brief = from;
    if (!brief || !confirmWrite("Painting the map")) return;
    setErr(null); setBusy(true);
    try {
      const r = await api.paintLocal({ lon: brief.look.lon, lat: brief.look.lat, branch, day,
        name: name !== brief.name ? name : undefined, description: text !== brief.description ? text : undefined,
        renderer: fromPlan ? "plan" : "paint", condition: fromPlan && cond ? cond : null });
      setBrief(null); setStatus(fromPlan ? "Queued: rendering from the town plan…" : "Queued on the tabletop…");
      for (;;) {
        await new Promise((res) => setTimeout(res, 2000));
        if (!alive.current) return;
        const s = await api.collectPaint(r.job);
        if (!alive.current) return;
        if (s.status === "error") { setErr(s.error ?? "The tabletop couldn't paint it"); setStatus(null); return; }
        if (s.linked) {
          setStatus(`Painted “${r.name}”. It's on the globe here at true scale; zooming in…`);
          onLinked(r.place);
          mapRef.current?.flyTo({ center: [brief.look.lon, brief.look.lat], zoom: 18.5, speed: 1.2 });
          return;
        }
        setStatus(`Painting on the tabletop… ${s.progress != null ? Math.round(s.progress * 100) + "%" : ""}`);
      }
    } catch (e) { setErr((e as Error).message); setStatus(null); }
    finally { setBusy(false); }
  };

  // how well kept a map rendered from the atlas looks (left unset: read from the descriptions)
  const condSelect = (
    <select className={cx(inputCls, "w-auto py-1 text-xs")} value={cond}
      onChange={(e) => setCond(e.target.value as Condition | "")}
      title="How well kept it looks: from the description unless you choose">
      <option value="">Condition: from its description</option>
      <option value="pristine">Pristine: clean dressed stone</option>
      <option value="kept">Kept: lived in</option>
      <option value="worn">Worn: grime and moss</option>
      <option value="overgrown">Overgrown: ivy and weeds</option>
    </select>
  );

  return (
    <>
      <div className="absolute bottom-10 left-1/2 w-[min(28rem,90%)] -translate-x-1/2 rounded-lg bg-ink-950/90 p-2.5 text-sm shadow-lg ring-1 ring-ink-700">
        {!brief ? (
          <div className="flex items-center gap-2">
            {busy && <Spinner />}
            <span className="flex-1 text-xs text-ink-300">{status ?? (busy ? "Looking at the spot…" : "")}</span>
            <button type="button" aria-label="Close" className="rounded px-2 text-ink-400 hover:text-ink-100" onClick={onClose}>✕</button>
          </div>
        ) : null}
        {brief && <WriteBar branch={branch} day={day} today={today} onToday={onToday} compact />}
        {!brief ? null : brief.look.settlement?.plan ? (
          <div className="space-y-1.5">
            <div className="flex items-baseline gap-2">
              <span className="font-display text-base text-ink-100">{brief.look.settlement.name}</span>
              <span className="text-xs text-ink-400">{brief.look.settlement.kind}</span>
              <a className="ml-auto text-xs text-ember-300 hover:underline" href={brief.look.settlement.plan.link}
                target="_blank" rel="noreferrer">Open the plan ↗</a>
            </div>
            <p className="text-xs text-ink-300">
              Its {["village", "hamlet"].includes(brief.look.settlement.kind) ? "village" : "town"} plan from Watabou's City Generator,
              saved to your tabletop's library{brief.look.settlement.id ? "" : " (the village is added to the world)"}.
            </p>
            <div className="flex flex-wrap items-center gap-1.5">
              <Button variant="primary" disabled={busy} onClick={() => savePlan(true)}>
                {busy ? <Spinner /> : "▶"} Show on the tabletop
              </Button>
              <Button variant="secondary" disabled={busy} onClick={() => savePlan(false)}>Save to library</Button>
              <Button variant="ghost" onClick={onClose}>Cancel</Button>
            </div>
            {brief.look.settlement.on_globe && (
              <div className="mt-1 space-y-1 border-t border-ink-800 pt-1.5">
                <p className="text-xs text-ink-300">
                  Or a battle map of this spot, built from the plan's own streets and houses (and the atlas's roads up to
                  them) and painted (a few minutes).
                </p>
                <div className="flex flex-wrap items-center gap-1.5">
                  <Button variant="primary" disabled={busy} onClick={() => paint(true)}
                    title="Rendered in 3D from the town plan, then painted in the illustrated style">
                    {busy ? <Spinner /> : "✦"} Battle map here
                  </Button>
                  {condSelect}
                </div>
                <AreaMaps lon={brief.look.lon} lat={brief.look.lat} branch={branch} day={day} cond={cond}
                  town={brief.look.settlement.name}
                  onStarted={(m) => { setBrief(null); setStatus(m); }} />
              </div>
            )}
          </div>
        ) : (
          <div className="space-y-1.5">
            <input className={cx(inputCls, "py-1 text-sm")} maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
            <textarea className={cx(inputCls, "h-24 resize-y text-xs leading-snug")} maxLength={600} value={text}
              onChange={(e) => setText(e.target.value)} />
            {brief.look.renderable && (
              <div className="flex flex-wrap items-center gap-1.5">
                <Button variant="primary" disabled={busy} onClick={() => paint(true)}
                  title="Rendered in 3D from the atlas, its roads and rivers where the globe has them, then painted">
                  {busy ? <Spinner /> : "✦"} Battle map from the atlas
                </Button>
                {condSelect}
              </div>
            )}
            {brief.look.renderable && (
              <AreaMaps lon={brief.look.lon} lat={brief.look.lat} branch={branch} day={day} cond={cond} town={null}
                onStarted={(m) => { setBrief(null); setStatus(m); }} />
            )}
            <div className="flex items-center gap-1.5">
              <Button variant={brief.look.renderable ? "secondary" : "primary"} disabled={busy || text.trim().length < 3}
                onClick={() => paint()} title="Painted from the description above">
                {brief.existing ? "Repaint" : "Paint"} on day {brief.day}
              </Button>
              <Button variant="ghost" onClick={onClose}>Cancel</Button>
              {!brief.look.on_land && <span className="text-xs text-amber-300">That's open water.</span>}
            </div>
          </div>
        )}
        {err && <p className="mt-1 text-xs text-rose-300">{err}</p>}
      </div>
    </>
  );
}

function days(n: number) {
  if (n < 0.5) return "under a day";
  const r = Math.round(n * 2) / 2;
  return `${r} day${r === 1 ? "" : "s"}`;
}

function TravelInfo({ t }: { t: NonNullable<PlaceDetail["travel"]> }) {
  const legs = [t.road_km ? `${t.road_km.toLocaleString()} by road` : "", t.sea_km ? `${t.sea_km.toLocaleString()} by ship` : ""]
    .filter(Boolean);
  return (
    <div className="mt-3">
      <div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-400">Travel from {t.from}</div>
      <div className="text-sm text-ink-200">
        {days(t.days.foot)} on foot · {days(t.days.horse)} on horseback · {days(t.days.army)} for an army
      </div>
      <div className="text-xs text-ink-400">
        {t.km.toLocaleString()} km{legs.length ? ` (${legs.join(", ")})` : " across country"} · news takes {days(t.days.rumor)}
      </div>
    </div>
  );
}

/** DM control: what the party knows of this place, from the day on the slider (bi-temporal, per branch). */
function PartyMark({ detail, branch, day, onChanged }: { detail: PlaceDetail; branch: string; day: number | null; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const p = detail.party!;
  const set = async (state: "visited" | "heard" | "unknown") => {
    if (!confirmWrite("Marking what the party knows")) return;
    setBusy(true); setErr(null);
    try { await api.markParty({ place: detail.id, state, branch, day }); onChanged(); }
    catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  };
  const current: PartyKnows | "unknown" = p.state ?? "unknown";
  const derived = p.state && !p.marked; // known through events, members or a place inside it, not a DM mark
  return (
    <div className="mt-3">
      <div className="mb-1 flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-ink-400">
        Party knowledge {busy && <Spinner />}
      </div>
      <div className="inline-flex rounded-lg bg-ink-800 p-0.5 ring-1 ring-ink-700">
        {([["visited", "Been there"], ["heard", "Heard of"], ["unknown", "Unknown"]] as const).map(([v, label]) => (
          <button key={v} type="button" disabled={busy}
            className={cx("rounded-md px-2.5 py-1 text-xs font-medium", current === v ? "bg-ember-500/80 text-ink-950" : "text-ink-300 hover:text-ink-100")}
            onClick={() => set(v)}>{label}</button>
        ))}
      </div>
      <p className="mt-1 text-xs text-ink-400">
        {p.here ? "The party is here now. " : ""}
        {derived ? "Known from what the party did or learned; marking it records it from this day." : `Marks apply from day ${day ?? "now"} on this branch.`}
      </p>
      {err && <p className="mt-1 text-xs text-rose-300">{err}</p>}
    </div>
  );
}

/** Right-click or long-press on the globe: what to do at that spot. */
function SpotMenu({ at, onAdd, onLocalMap, onDungeon, onClose }: {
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
        <button role="menuitem" className={item} onClick={onAdd}>＋ Add a place here</button>
        <button role="menuitem" className={item} onClick={onDungeon}
          title="A lair, warren, crypt, hideout... planned level by level, stocked for the party, drawn for your tabletop">⛏ Dungeon here…</button>
        <button role="menuitem" className={item} onClick={() => onLocalMap(true)}
          title="Built from the town's plan, or from the atlas out in the country, then painted (a few minutes)">⚔️ Battle map here</button>
        <button role="menuitem" className={item} onClick={() => onLocalMap(false)}
          title="Everything that can be made here: a town's plan, battle maps (one or a whole area), a painting from the words">✦ Local map here…</button>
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
function AddHere({ at, mapRef, branch, day, onClose, onAdded }: {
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
    if (!confirmWrite("Adding the place")) return;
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
        <button type="button" aria-label="Close" className="rounded px-2 text-ink-400 hover:text-ink-100" onClick={onClose}>✕</button>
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
      {wizard && createPortal(
        <FoundWizard start={{ name, kind: kind.trim(), population, holder, port, description }} pos={pos} spot={spot}
          branch={branch} day={day} onClose={() => setWizard(false)} onFounded={onAdded} />, document.body)}
    </div>
  );
}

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
function FoundWizard({ start, pos, spot, branch, day, onClose, onFounded }: {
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

/** Move a place: drag its pin, then save its new spot. */
function MovePin({ place, mapRef, branch, day, onClose, onMoved }: {
  place: { id: string; name: string; lon: number; lat: number }; mapRef: React.MutableRefObject<MlMap | null>;
  branch: string; day: number | null; onClose: () => void; onMoved: () => void;
}) {
  const [pos, setPos] = useState({ lon: place.lon, lat: place.lat });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useDragPin(mapRef, place, setPos);
  const moved = pos.lon !== place.lon || pos.lat !== place.lat;
  const save = async () => {
    if (!confirmWrite("Moving the place")) return;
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

const DRAG_DOC = "application/x-lwe-doc";  // a person, creature or thing dragged from a card onto the map
const CATALOGUE_KIND: Record<AtKind, "monster" | "item"> = { Character: "monster", Monster: "monster", Item: "item" };

/** A list on a place's card (who's here, creatures, things) with its own ＋: someone already in the world moved here,
 * an SRD or homebrew entry, or someone new. */
function AtPlace({ kind, title, place, rows, branch, day, go, onChanged }: {
  kind: AtKind; title: string; place: { id: string; name: string };
  rows: { id: string; name: string; note: string; here?: boolean }[];
  branch: string; day: number | null; go: (id: string) => void; onChanged: () => void;
}) {
  const [open, setOpen] = useState(false);
  const writable = useWritable();
  return (
    <div className="mt-3">
      <div className="mb-1 flex items-center justify-between gap-2">
        <div className="text-xs font-medium uppercase tracking-wide text-ink-400">{title}</div>
        {!open && writable && (
          <button type="button" className="rounded px-1.5 text-sm text-ember-300 hover:bg-ink-800"
            title={`Put a ${AT_NOUN[kind]} in ${place.name}`} onClick={() => setOpen(true)}>＋ Add</button>
        )}
      </div>
      {!!rows.length && (
        <ul className="space-y-1 text-sm text-ink-200">
          {rows.map((r) => (
            <li key={r.id} className={cx(r.here === false ? "opacity-70" : "", writable && "cursor-grab")} draggable={writable}
              title={writable ? "Drag onto a place on the map to move them there" : undefined}
              onDragStart={(e) => { e.dataTransfer.setData(DRAG_DOC, JSON.stringify({ id: r.id, name: r.name })); e.dataTransfer.effectAllowed = "move"; }}>
              <Follow id={r.id} name={r.name} go={go} /> <span className="text-ink-400">{r.note}</span>
            </li>
          ))}
        </ul>
      )}
      {!rows.length && !open && <p className="text-xs text-ink-500">None yet.</p>}
      {open && (
        <LinkOrCreate kind={kind} place={place} here={new Set(rows.filter((r) => r.here !== false).map((r) => r.id))}
          branch={branch} day={day} onClose={() => setOpen(false)} onDone={() => { setOpen(false); onChanged(); }} />
      )}
    </div>
  );
}

/** One box: type a name; pick someone already in the world (moved here from the day shown), an SRD or homebrew
 * entry, or make someone new. */
function LinkOrCreate({ kind, place, here, branch, day, onClose, onDone }: {
  kind: AtKind; place: { id: string; name: string }; here: Set<string>; branch: string; day: number | null;
  onClose: () => void; onDone: () => void;
}) {
  const [q, setQ] = useState("");
  const [names, setNames] = useState<NamedDoc[] | null>(null);
  const [hits, setHits] = useState<CatalogueHit[]>([]);
  const [making, setMaking] = useState<{ srd: CatalogueHit | null } | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.names([kind], branch, day).then(setNames).catch((e) => setErr((e as Error).message)); }, [kind, branch, day]);
  useEffect(() => {
    if (kind === "Character") return;  // people are made by hand; a stat block can be set on their card
    let live = true;
    const t = setTimeout(() => {
      api.catalogue(q, CATALOGUE_KIND[kind]).then((h) => live && setHits(h)).catch(() => undefined);
    }, 200);
    return () => { live = false; clearTimeout(t); };
  }, [q, kind]);
  const needle = q.trim().toLowerCase();
  const found = (names ?? []).filter((n) => !here.has(n.id) && (!needle || n.name.toLowerCase().includes(needle))).slice(0, 8);
  const moveHere = async (n: NamedDoc) => {
    if (!confirmWrite(`Moving ${n.name}`)) return;
    setBusy(true); setErr(null);
    try {
      await api.editDoc(n.id, { changes: { location: place.id }, branch, day });
      onDone();
    } catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  };
  if (making) {
    return <NewAtPlace kind={kind} place={place} name={making.srd?.name ?? q.trim()} srd={making.srd} branch={branch} day={day}
      onBack={() => setMaking(null)} onDone={onDone} />;
  }
  const row = "flex w-full items-baseline justify-between gap-2 rounded px-2 py-1 text-left text-sm hover:bg-ink-800 disabled:opacity-50";
  return (
    <div className="mt-1 rounded-lg border border-ink-700 bg-ink-950/50 p-2">
      <input className={inputCls} value={q} onChange={(e) => setQ(e.target.value)} autoFocus
        placeholder={kind === "Character" ? "A name: someone in the world, or someone new" : kind === "Monster"
          ? "Goblin, wolf, your own creature…" : "A sword, a letter, a magic item…"}
        onKeyDown={(e) => { if (e.key === "Escape") onClose(); }} />
      <div className="mt-1 max-h-64 overflow-y-auto">
        {!!found.length && <div className="px-2 pt-1 text-[11px] uppercase tracking-wide text-ink-500">In the world: move here</div>}
        {found.map((n) => (
          <button key={n.id} type="button" className={row} disabled={busy} onClick={() => moveHere(n)}>
            <span className="text-ink-100">{n.name}{n.kind ? <span className="text-ink-400"> · {n.kind}</span> : null}</span>
            <span className="shrink-0 text-xs text-ink-500">{n.at ? `now at ${n.at}` : "nowhere yet"}</span>
          </button>
        ))}
        {!!hits.length && <div className="px-2 pt-1 text-[11px] uppercase tracking-wide text-ink-500">{kind === "Monster" ? "Bestiary" : "Catalogue"}: new here</div>}
        {hits.slice(0, 8).map((h) => (
          <button key={h.id} type="button" className={row} disabled={busy} onClick={() => setMaking({ srd: h })}>
            <span className="text-ink-100">{h.name} <span className="text-ink-400">{h.detail}</span></span>
            {h.homebrew && <Badge tone="violet">homebrew</Badge>}
          </button>
        ))}
        <button type="button" className={cx(row, "text-ember-300")} disabled={busy} onClick={() => setMaking({ srd: null })}>
          ＋ {q.trim() ? `New ${AT_NOUN[kind]} “${q.trim()}”` : `A new ${AT_NOUN[kind]}`}
        </button>
      </div>
      <ErrorBox error={err} />
      <div className="mt-1 flex items-center gap-2">
        <Button variant="ghost" onClick={onClose} disabled={busy}>Cancel</Button>
        {(busy || names === null) && <Spinner />}
        <span className="text-[11px] text-ink-500">From day {day ?? "now"}.</span>
      </div>
    </div>
  );
}

/** The short form for someone or something new at a place. */

/** A stat block from the SRD or the homebrew, for the edit sheet. */
function CataloguePicker({ value, kind, onChange }: { value: string; kind: "monster" | "item"; onChange: (id: string) => void }) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [hits, setHits] = useState<CatalogueHit[]>([]);
  useEffect(() => {
    if (!open) return;
    let live = true;
    const t = setTimeout(() => { api.catalogue(q, kind).then((h) => live && setHits(h)).catch(() => undefined); }, 200);
    return () => { live = false; clearTimeout(t); };
  }, [q, kind, open]);
  return (
    <div className="relative">
      <input className={inputCls} value={open ? q : value} placeholder="—"
        onFocus={() => { setQ(""); setOpen(true); }} onBlur={() => setTimeout(() => setOpen(false), 150)}
        onChange={(e) => setQ(e.target.value)} />
      {open && (
        <div className="absolute inset-x-0 top-full z-10 mt-1 max-h-56 overflow-y-auto rounded-lg border border-ink-600 bg-ink-900 shadow-xl">
          <button type="button" className="block w-full px-2 py-1 text-left text-sm text-ink-400 hover:bg-ink-800"
            onMouseDown={(e) => e.preventDefault()} onClick={() => { onChange(""); setOpen(false); }}>— none</button>
          {hits.map((h) => (
            <button key={h.id} type="button" className="block w-full px-2 py-1 text-left text-sm text-ink-100 hover:bg-ink-800"
              onMouseDown={(e) => e.preventDefault()} onClick={() => { onChange(h.id); setOpen(false); }}>
              {h.name} <span className="text-ink-400">{h.detail}{h.homebrew ? " · homebrew" : ""}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

const TIE_LABELS = ["ally", "friend", "family", "lover", "liege", "vassal", "employer", "servant", "mentor", "student",
  "patron", "informant", "debtor", "creditor", "rival", "enemy"];
const KNOWABLE = ["Location", "Character", "Faction", "Item", "Monster", "Province"];
type TieDraft = { a: string; aName: string; b: string; bName: string; trust: number; label: string; old: boolean };

/** How a person or faction feels about others and how others feel about them, each changeable from the day shown. */
function TiesEditor({ detail, branch, day, go, onChanged }: {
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
          : { a: r.id, aName: r.name, b: me.id, bName: me.name, trust: r.trust ?? 0, label: r.label ?? "", old: true })}>✎</button>}
    </li>
  );
  const out = rel.filter((r) => r.way === "out"), inn = rel.filter((r) => r.way === "in");
  return (
    <div>
      <div className="mt-3 flex items-center justify-between">
        <div className="text-xs font-medium uppercase tracking-wide text-ink-400">How {detail.name} feels</div>
        {!draft && writable && <button type="button" className="rounded px-1.5 text-sm text-ember-300 hover:bg-ink-800"
          onClick={() => setDraft({ a: me.id, aName: me.name, b: "", bName: "", trust: 0, label: "", old: false })}>＋ A tie</button>}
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
    if (!confirmWrite(end ? "Ending the tie" : "Saving the tie")) return;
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
function KnowsEditor({ detail, mode, branch, day, go, onChanged }: {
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
    if (!confirmWrite(what)) return;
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
        {!adding && writable && <button type="button" className="rounded px-1.5 text-sm text-ember-300 hover:bg-ink-800" onClick={() => setAdding(true)}>＋ Add</button>}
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
                onClick={() => send(r.id, null, "Forgetting it")}>✕</button>}
            </li>
          ))}
        </ul>
      ) : !adding && <p className="text-xs text-ink-500">{mode === "knows" ? "Nothing marked yet: they still know where they are, their own people and ties." : "Nobody is marked as knowing of it yet."}</p>}
      {total > rows.length && <p className="mt-1 text-[11px] text-ink-500">and {total - rows.length} more</p>}
    </div>
  );
}

const FIELD_LABELS: Record<string, string> = {
  char_class: "Class", location_type: "Kind", is_major: "Major figure", controller: "Held by", kind: "Kind (npc, pc)",
  headquarters: "Seat", parent: "Inside (the place it's part of)", srd_ref: "Stat block (SRD or homebrew)", location: "Where", challenge: "Challenge rating", count: "How many", item_type: "Item type",
};
const PLACE_KINDS = [...new Set(["district", "ward", "quarter", "street", "market", "building",
  ...KIND_CHIPS, ...Object.keys(PLACE_ICONS)])];

/** Add a place inside this one: a district of a city, a tavern in a district, a hideout under a warehouse. */
function AddPlace({ parent, branch, day, onAdded }: {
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
        ＋ Add a place in {parent.name}
      </button>
    );
  }
  const save = async () => {
    if (!confirmWrite("Adding the place")) return;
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
  produces: [["", "Nothing"], ...MATERIALS.map(([m, icon]) => [m, `${icon} ${m}`] as [string, string])],
};
const FIELD_HINTS: Record<string, string> = {
  treasury: "Gold pieces. Left empty, it's worked out from Resources.",
  resources: "Means, 0-100, a log scale of the treasury (prompts and battles read it). Set the treasury instead.",
  other_income: "gp a day besides taxes: mines, tribute, tolls, a patron.",
  produces: "For a mine, quarry, lumber camp, fishery or farm: it adds 200 gp a day of this to its province (at its fortunes).",
  wage: "gp a trooper a day: 0.2 untrained (the default), 2 trained, more for an elite guard.",
};
const fieldLabel = (f: string) => FIELD_LABELS[f] ?? f.charAt(0).toUpperCase() + f.slice(1).replace(/_/g, " ");
const shown = (v: unknown) => (Array.isArray(v) ? v.join(", ") : v == null ? "" : String(v));

/** The DM's edit form for anything in the world: the fields the engine lets them change, saved as one commit. */
function EditDoc({ detail, branch, day, bar, onSaved, onCancel }: {
  detail: PlaceDetail; branch: string; day: number | null; bar: React.ReactNode; onSaved: () => void; onCancel: () => void;
}) {
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") onCancel(); };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [onCancel]);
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
    if (!confirmWrite("Saving the changes")) return;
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
    <div className="fixed inset-0 z-50 flex justify-end bg-black/60" onMouseDown={onCancel}>
    <div role="dialog" aria-modal="true" aria-label={`Edit ${detail.name}`} onMouseDown={(e) => e.stopPropagation()}
      className="flex h-full w-full max-w-lg flex-col border-l border-ink-700 bg-ink-900 shadow-2xl shadow-black/60">
      <div className="border-b border-ink-800 px-4 pb-2 pt-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="font-display text-lg text-ink-100">Edit {detail.name}</h2>
          <button type="button" aria-label="Close without saving" className="rounded px-2 text-ink-400 hover:text-ink-100" onClick={onCancel}>✕</button>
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
    </div>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="mt-3">
      <div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-400">{title}</div>
      <ul className="space-y-1 text-sm text-ink-200">{children}</ul>
    </div>
  );
}

function escape(s: string) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);
}


/** Link a VTT battle map to this place and put it on the table (with the scene on the VTT's DM screen). */
function TableLink({ detail, branch, day, onChanged }: { detail: PlaceDetail; branch: string; day: number | null; onChanged: () => void }) {
  const [status, setStatus] = useState<{ configured: boolean; reachable: boolean; error?: string } | null>(null);
  const [library, setLibrary] = useState<VttMap[] | null>(null);
  const [pick, setPick] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api.vttStatus().then(setStatus).catch(() => setStatus({ configured: false, reachable: false }));
  }, []);

  const run = async (label: string, fn: () => Promise<string | void>) => {
    setBusy(label); setErr(null); setNote(null);
    try {
      const msg = await fn();
      if (msg) setNote(msg);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(null);
    }
  };
  const maps = detail.maps ?? [];
  if (status && !status.reachable) {
    return (
      <Section title="On the tabletop">
        <li className="text-xs text-ink-400">{status.configured ? `The tabletop isn't answering: ${status.error ?? ""}` : "No tabletop is linked to this engine."}</li>
      </Section>
    );
  }
  return (
    <div className="mt-3">
      <div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-400">On the tabletop</div>
      <ul className="space-y-2">
        {maps.map((m) => (
          <li key={m.id} className="flex items-center gap-2 rounded-lg border border-ink-800 p-1.5">
            {m.thumb ? <img src={m.thumb} alt="" className="h-10 w-16 rounded object-cover" /> : <div className="h-10 w-16 rounded bg-ink-800" />}
            <div className="min-w-0 flex-1 text-sm">
              <div className="truncate text-ink-100">{m.name}</div>
              <div className="text-xs text-ink-400">{m.kind} map · from day {m.from_day}</div>
            </div>
            <Button variant="primary" disabled={!!busy} onClick={() => run("show", async () => {
              const r = await api.toTable(detail.id, { branch, day, map_doc_id: m.id });
              return `On the table: ${r.map?.name ?? detail.name}. Scene sent (${plural(r.scene.people, "person", "people")}, ${plural(r.scene.rumors, "rumour")}).`;
            })}>{busy === "show" ? <Spinner /> : "▶"} Show</Button>
            <Button variant="ghost" disabled={!!busy} title="Unlink from this day on" onClick={() => confirmWrite("Unlinking the map") && run("unlink", async () => {
              await api.unlinkMap(m.id, branch, day); onChanged(); return "Unlinked.";
            })}>✕</Button>
          </li>
        ))}
      </ul>
      {!maps.length && (
        <Button className="mt-1" disabled={!!busy} onClick={() => run("scene", async () => {
          const r = await api.toTable(detail.id, { branch, day });
          return `Scene sent to your tabletop (${plural(r.scene.people, "person", "people")}, ${plural(r.scene.rumors, "rumour")}). Link a map to show it to the players too.`;
        })}>{busy === "scene" ? <Spinner /> : "↗"} Send the scene to your tabletop</Button>
      )}
      <div className="mt-2 flex gap-1.5">
        <select className={cx(inputCls, "py-1 text-xs")} value={pick}
          onFocus={() => !library && api.vttMaps().then(setLibrary).catch((e) => setErr(e.message))}
          onChange={(e) => setPick(e.target.value)}>
          <option value="">{library ? "Link a map from the tabletop library…" : "Loading the tabletop library…"}</option>
          {library?.map((m) => <option key={m.id} value={m.id}>{m.title}{m.source ? ` (${m.source})` : ""}</option>)}
        </select>
        <Button disabled={!pick || !!busy} onClick={() => confirmWrite("Linking the map") && run("link", async () => {
          await api.linkMap(detail.id, { vtt_map_id: pick, branch, day });
          setPick(""); onChanged();
          return `Linked from day ${day ?? "now"}.`;
        })}>{busy === "link" ? <Spinner /> : "Link"}</Button>
      </div>
      <PaintPlace detail={detail} branch={branch} day={day} onChanged={onChanged} busy={!!busy}
        onTokens={() => run("tokens", async () => {
          const r = await api.paintTokens(detail.id, { branch, day });
          if (!r.queued.length) return r.already.length ? "Everyone here already has a portrait." : "Nobody is here to paint.";
          return `Painting ${plural(r.queued.length, "portrait")} on the tabletop${r.already.length ? ` (${r.already.length} already done)` : ""}. They show in the World panel next time you send the scene.`;
        })} tokensBusy={busy === "tokens"} />
      {note && <p className="mt-1.5 text-xs text-emerald-300">{note}</p>}
      {err && <p className="mt-1.5 text-xs text-rose-300">{err}</p>}
    </div>
  );
}

/** Paint this place on the VTT as it stands on this branch and day, then link the map from that day. */
function PaintPlace({ detail, branch, day, onChanged, busy, onTokens, tokensBusy }: {
  detail: PlaceDetail; branch: string; day: number | null; onChanged: () => void;
  busy: boolean; onTokens: () => void; tokensBusy: boolean;
}) {
  const [brief, setBrief] = useState<MapBrief | null>(null);
  const [text, setText] = useState("");
  const [job, setJob] = useState<PaintStatus | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => { setBrief(null); setJob(null); setErr(null); }, [detail.id, branch, day]);

  const open = async () => {
    setErr(null);
    try {
      const b = await api.mapBrief(detail.id, branch, day);
      setBrief(b); setText(b.description);
    } catch (e) { setErr((e as Error).message); }
  };

  const paint = async () => {
    if (!brief || !confirmWrite("Painting the map")) return;
    setErr(null);
    try {
      const r = await api.paintMap(detail.id, { branch, day: brief.day, description: text !== brief.description ? text : undefined });
      setJob({ job: r.job, status: "queued", progress: 0, message: "Queued", error: null, linked: null });
      setBrief(null);
      for (;;) {
        await new Promise((res) => setTimeout(res, 2000));
        if (!alive.current) return;
        const s = await api.collectPaint(r.job);
        if (!alive.current) return;
        setJob(s);
        if (s.status === "error") { setErr(s.error ?? "The tabletop couldn't paint it"); return; }
        if (s.linked) { onChanged(); return; }
      }
    } catch (e) { setErr((e as Error).message); }
  };

  const running = job && !job.linked && job.status !== "error";
  return (
    <div className="mt-2 border-t border-ink-800 pt-2">
      {!brief && (
        <div className="flex flex-wrap gap-1.5">
          <Button disabled={busy || !!running} onClick={open} title="Paint a battle map of this place as it is now, from world state">
            ✦ Paint it as it is{day !== null ? ` on day ${day}` : ""}
          </Button>
          <Button variant="ghost" disabled={busy} onClick={onTokens} title="Portrait tokens for the people here">
            {tokensBusy ? <Spinner /> : "◉"} Portraits
          </Button>
        </div>
      )}
      {brief && (
        <div className="space-y-1.5">
          <div className="text-xs text-ink-400">
            The tabletop paints from this brief{brief.events.length ? `, after ${brief.events.join("; ")}` : ""}. Edit it if you like.
          </div>
          <textarea className={cx(inputCls, "h-28 resize-y text-xs leading-snug")} maxLength={600} value={text}
            onChange={(e) => setText(e.target.value)} />
          <div className="flex gap-1.5">
            <Button variant="primary" disabled={text.trim().length < 3} onClick={paint}>Paint “{brief.title}”</Button>
            <Button variant="ghost" onClick={() => setBrief(null)}>Cancel</Button>
          </div>
        </div>
      )}
      {job && (
        <p className={cx("mt-1.5 text-xs", job.linked ? "text-emerald-300" : "text-ink-300")}>
          {job.linked
            ? `Painted and linked from day ${job.linked.day}. Press Show to put it on the table.`
            : job.status === "error" ? null
            : <><Spinner /> Painting on the tabletop… {job.progress != null ? `${Math.round(job.progress * 100)}%` : ""} {job.message ?? ""}</>}
        </p>
      )}
      {err && <p className="mt-1.5 text-xs text-rose-300">{err}</p>}
    </div>
  );
}


type SearchHit = { id: string; name: string; type: string; kind: string | null; where: string | null; lon: number | null; lat: number | null };
const HIT_KIND: Record<string, string> = { Location: "place", Province: "province", Faction: "realm", Character: "person", Monster: "creature", Item: "thing" };

/** How close to fly to something: a province shows its land, a city its walls, a person or thing the place they're in. */
function zoomFor(type: string, kind?: string | null): number {
  if (type === "Province") return 7;
  if (type === "Faction") return 7;
  if (type === "Character" || type === "Monster" || type === "Item") return 12;
  if (type === "Company") return 9;  // on the road anywhere: wide enough to see its way
  return ({ capital: 10.5, city: 10.5, town: 11.5, village: 12.5 } as Record<string, number>)[kind ?? ""] ?? 13;
}

/** Fly to a spot unless it's already in view close enough (so a card opened beside it doesn't jolt the map). */
function travelTo(map: MlMap | null, lon: number, lat: number, zoom: number) {
  if (!map) return;
  if (map.getBounds().contains([lon, lat]) && map.getZoom() >= zoom - 1.5) return;
  map.flyTo({ center: [lon, lat], zoom: Math.max(zoom, Math.min(map.getZoom(), 14)), speed: 1.4 });
}

/** Find a place, province, realm, person, creature or thing by name: it flies there and opens its card. "/" focuses
 * it. In the party's view it finds only places the party knows. */
function MapSearch({ branch, day, view, onPick }: { branch: string; day: number | null; view: "dm" | "party"; onPick: (h: SearchHit) => void }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [at, setAt] = useState(0);
  const [open, setOpen] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (e.key === "/" && !/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) && !t.isContentEditable) {
        e.preventDefault(); input.current?.focus();
      }
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, []);
  useEffect(() => {
    if (q.trim().length < 2) { setHits([]); return; }
    const t = setTimeout(() => {
      api.searchAtlas(q.trim(), branch, day, view).then((h) => { setHits(h); setAt(0); setOpen(true); }).catch(() => setHits([]));
    }, 180);
    return () => clearTimeout(t);
  }, [q, branch, day, view]);
  const pick = (h: SearchHit) => { onPick(h); setOpen(false); setQ(""); input.current?.blur(); };
  return (
    <div className="absolute left-1/2 top-2 z-10 w-[min(22rem,calc(100%-7rem))] -translate-x-1/2 sm:top-3">
      <input ref={input} value={q} onChange={(e) => setQ(e.target.value)} onFocus={() => hits.length && setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") { e.preventDefault(); setAt((i) => Math.min(i + 1, hits.length - 1)); }
          else if (e.key === "ArrowUp") { e.preventDefault(); setAt((i) => Math.max(i - 1, 0)); }
          else if (e.key === "Enter" && hits[at]) pick(hits[at]);
          else if (e.key === "Escape") { setQ(""); setOpen(false); input.current?.blur(); }
        }}
        role="combobox" aria-expanded={open && hits.length > 0} aria-controls="map-search-hits"
        aria-label={view === "party" ? "Find a place the party knows" : "Find a place, realm, person or thing"}
        placeholder={view === "party" ? "Find a place the party knows…  ( / )" : "Find a place, person or thing…  ( / )"}
        className="w-full rounded-lg border border-ink-600 bg-ink-950/90 px-3 py-1.5 text-sm text-ink-100 shadow-lg placeholder:text-ink-400 focus:border-ember-500 focus:outline-none" />
      {open && hits.length > 0 && (
        <ul id="map-search-hits" role="listbox" className="mt-1 max-h-72 overflow-y-auto rounded-lg border border-ink-700 bg-ink-900 p-1 shadow-2xl shadow-black/60">
          {hits.map((h, i) => (
            <li key={h.id} role="option" aria-selected={i === at}>
              <button type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => pick(h)} onMouseEnter={() => setAt(i)}
                className={cx("flex w-full items-baseline gap-2 rounded-md px-2 py-1.5 text-left text-sm", i === at ? "bg-ink-800 text-ink-100" : "text-ink-200")}>
                <span className="truncate">{h.name}</span>
                <span className="ml-auto shrink-0 truncate text-right text-xs text-ink-400">
                  {h.kind || HIT_KIND[h.type] || h.type}{h.where && <span className="text-ink-500"> · {h.where}</span>}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** A line over the map saying what more there is to see by zooming in: a town plan's streets, its street names, a
 * local map of any spot. */
function ZoomHint({ mapRef, zoom, towns, dm }: {
  mapRef: React.MutableRefObject<MlMap | null>; zoom: number; towns: { name: string; lon?: number | null; lat?: number | null }[]; dm: boolean;
}) {
  const [moved, setMoved] = useState(0);
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const on = () => setMoved((n) => n + 1);
    map.on("moveend", on);
    return () => { map.off("moveend", on); };
  }, [mapRef]);
  const map = mapRef.current;
  let hint: string | null = null;
  if (map && moved >= 0) {
    const b = map.getBounds(), c = map.getCenter();
    const near = towns.filter((t) => t.lon != null && t.lat != null && b.contains([t.lon, t.lat]))
      .sort((a, z) => Math.hypot(a.lon! - c.lng, a.lat! - c.lat) - Math.hypot(z.lon! - c.lng, z.lat! - c.lat));
    if (near.length && zoom >= 7 && zoom < TOWN_FROM) hint = `Zoom in to see the streets of ${near[0].name}`;
    else if (near.length && zoom >= TOWN_FROM && zoom < 14.5) hint = "Zoom in further for the street names";
    else if (dm && zoom >= LOCAL_ZOOM && zoom < TOWN_FROM) hint = "Right-click or long-press a spot for a local map of it";
  }
  if (!hint) return null;
  return (
    <div role="status" className="pointer-events-none absolute left-1/2 top-12 z-[5] -translate-x-1/2 rounded-full bg-ink-950/80 px-3 py-1 text-xs text-ink-200 shadow sm:top-14">
      {hint} <span aria-hidden>＋</span>
    </div>
  );
}

type CardTab = "about" | "motives" | "places" | "shops" | "ties" | "history" | "maps" | "tools";
const DESIRE: Record<string, string> = { WANTS: "Wants", NEEDS: "Needs", FEARS: "Fears" };
const TOWNISH = ["capital", "city", "town", "village"];
const SETTLEMENT = [...TOWNISH, "hamlet"];  // places with shops (simulation/economy.py SETTLEMENTS)

/** The card's tabs: About always, the rest only when there is something under them. */
function cardTabs(d: PlaceDetail): { id: CardTab; label: string }[] {
  const dm = d.view !== "party", place = d.type === "Location";
  const out: { id: CardTab; label: string }[] = [{ id: "about", label: "About" }];
  if (dm && (d.type === "Character" || d.type === "Faction")) out.push({ id: "motives", label: "Motives" });
  if (place && (d.places.length || dm)) out.push({ id: "places", label: d.places.length ? `Places (${d.places.length})` : "Places" });
  if (dm && place && SETTLEMENT.includes(d.kind ?? "") && !d.fields?.parent) out.push({ id: "shops", label: "Shops" });
  if (dm && d.type !== "Event" && d.known_by) out.push({ id: "ties", label: d.type === "Character" || d.type === "Faction" ? "Ties" : "Who knows" });
  if (d.events.length || (!dm && d.goals?.length)) out.push({ id: "history", label: "History" });
  if (place && (d.town_plan || dm)) out.push({ id: "maps", label: "Maps & tabletop" });
  if (dm && (d.party || TOWNISH.includes(d.kind ?? ""))) out.push({ id: "tools", label: "DM tools" });
  return out;
}

function CardTabs({ tabs, tab, onTab }: { tabs: { id: CardTab; label: string }[]; tab: CardTab; onTab: (t: CardTab) => void }) {
  if (tabs.length < 2) return null;
  return (
    <div role="tablist" aria-label="Card sections" className="-mx-1 mb-3 flex flex-wrap gap-x-1 border-b border-ink-800 px-1">
      {tabs.map((t) => (
        <button key={t.id} type="button" role="tab" aria-selected={tab === t.id} onClick={() => onTab(t.id)}
          className={cx("whitespace-nowrap border-b-2 px-2 py-1.5 text-xs font-medium transition",
            tab === t.id ? "border-ember-400 text-ember-300" : "border-transparent text-ink-400 hover:text-ink-200")}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

/** How someone feels about others and how others feel about them, strongest feelings first. */
function Relationships({ rel, name, go }: { rel: NonNullable<PlaceDetail["relationships"]>; name: string; go: (id: string) => void }) {
  const row = (r: (typeof rel)[number], i: number) => (
    <li key={`${r.way}-${r.id}-${i}`} className="flex items-center gap-2">
      <span className="min-w-0 flex-1 truncate"><Follow id={r.id} name={r.name} go={go} />{r.label && <span className="text-ink-400"> · {r.label}</span>}</span>
      <span className="w-24 shrink-0"><TrustBar value={r.trust ?? 0} /></span>
      <span className={cx("w-9 shrink-0 text-right font-mono text-xs", (r.trust ?? 0) < 0 ? "text-rose-300" : "text-emerald-300")}
        title="Trust, from -100 (hatred) to +100 (devotion)">{(r.trust ?? 0) > 0 ? "+" : ""}{r.trust ?? 0}</span>
    </li>
  );
  const out = rel.filter((r) => r.way === "out"), inn = rel.filter((r) => r.way === "in");
  return <>
    {!!out.length && <Section title={`How ${name} feels`}>{out.map(row)}</Section>}
    {!!inn.length && <Section title={`How others feel about ${name}`}>{inn.map(row)}</Section>}
  </>;
}

/** The DM's last edit to this, with Undo (a new save that takes just that edit back). */
function LastEdit({ edit, branch, onUndone }: { edit: NonNullable<PlaceDetail["last_edit"]>; branch: string; onUndone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const undo = async () => {
    setBusy(true); setErr(null);
    try { await api.undoEdit(edit.commit, branch); onUndone(); }
    catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  };
  return (
    <div className="mb-2 text-xs text-ink-400">
      You changed {edit.fields} on {new Date(edit.timestamp * 1000).toLocaleString()}.{" "}
      <button type="button" disabled={busy} onClick={undo} className="font-medium text-ember-300 underline-offset-2 hover:underline">
        {busy ? "Undoing…" : "Undo"}
      </button>
      {err && <span className="text-rose-300"> {err}</span>}
    </div>
  );
}

function branchLabel(branch: string) {
  return branch === "main" ? "canon" : `the forecast ${branch.replace(/^forecast\//, "")}`;
}

/** Where a change made here lands: canon or a forecast, from which day. Amber, with a way back, when the day slider
 * isn't on today (a change then rewrites the world from that past day on). */
const MARCHERS = ["Company", "Character"];
const PACE_LABEL: Record<string, string> = { army: "Army (slowest: baggage and foot)", foot: "On foot", horse: "Mounted" };

/** Send a company (its people go with it) or a person to a place: the road, the days, the arrival (POST /world/march). */
function MarchTo({ detail, branch, day, onDone, onCancel }: {
  detail: PlaceDetail; branch: string; day: number | null; onDone: () => void; onCancel: () => void;
}) {
  const [places, setPlaces] = useState<NamedDoc[]>([]);
  const [to, setTo] = useState("");
  const [pace, setPace] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.names(["Location"], branch, day).then(setPlaces).catch(() => undefined); }, [branch, day]);
  const go = async () => {
    if (!to || !(confirmWrite(`Sending ${detail.name} on the march`))) return;
    setBusy(true); setErr(null);
    try {
      await api.march({ id: detail.id, to, branch, day, pace: pace || null });
      onDone();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <div className="mb-3 space-y-2 rounded-lg border border-amber-500/30 bg-amber-500/5 p-3">
      <Field label={detail.on_road ? "Turn about: march instead to" : "March to"}
        hint={detail.type === "Company" ? "Its people with it go too. Along the roads where there are any." : "Along the roads where there are any."}>
        <RefPicker value={to} choices={places.filter((p) => p.id !== detail.id)} onChange={setTo} placeholder="Pick a place" />
      </Field>
      <Field label="Pace">
        <select className={inputCls} value={pace} onChange={(e) => setPace(e.target.value)}>
          <option value="">{detail.type === "Company" ? "As suits it" : "On foot"}</option>
          {Object.entries(PACE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </Field>
      <ErrorBox error={err} />
      <div className="flex gap-2">
        <Button variant="primary" disabled={!to || busy} onClick={go}>{busy ? "Setting out…" : "Set out"}</Button>
        <Button variant="ghost" onClick={onCancel}>Cancel</Button>
      </div>
    </div>
  );
}

function WriteBar({ branch, day, today, onToday, compact }: {
  branch: string; day: number | null; today: number | null; onToday: () => void; compact?: boolean;
}) {
  const past = day !== null && today !== null && day < today;
  const on = day ?? today;
  return (
    <div role="status" className={cx("flex flex-wrap items-center gap-x-2 gap-y-1 rounded-md text-xs",
      compact ? "mb-1.5" : "mb-2", past ? "bg-amber-500/15 px-2 py-1.5 text-amber-200 ring-1 ring-amber-500/40" : "text-ink-400")}>
      <span>
        Changes here save to <b className={past ? "" : "text-ink-200"}>{branchLabel(branch)}</b>
        {on !== null && <>, from day {on}{past ? <>: {plural(today! - day!, "day")} before today</> : " (today)"}</>}.
      </span>
      {past && <button type="button" className="font-medium text-amber-100 underline underline-offset-2" onClick={onToday}>Jump to today</button>}
    </div>
  );
}

function plural(n: number, one: string, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}
