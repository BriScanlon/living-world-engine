import { MATERIALS } from "../MapKey";
import maplibregl, { ImageSource, Map as MlMap } from "maplibre-gl";
import { Protocol } from "pmtiles";
import { AtlasState, Spot, AtlasLook } from "../../api";

let protocolAdded = false;

export function ensurePmtiles() {
  if (protocolAdded) return;
  maplibregl.addProtocol("pmtiles", new Protocol().tile);
  protocolAdded = true;
}

export const EVENT_COLORS: [string, string][] = [
  ["party_action", "#f0ad4e"],
  ["conflict", "#f43f5e"],
  ["death", "#f43f5e"],
  ["faction_move", "#a78bfa"],
  ["goal_achieved", "#34d399"],
  ["goal_progress", "#7d8796"],
];

/** Place markers by zoom, like their names: capitals and the campaign's own places always, cities from 5, the rest
 * from 6.5 (#57: far out, only the main places). */
export const PLACE_OPACITY: any = ["step", ["zoom"],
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

export type Footprint = NonNullable<AtlasState["maps"]>[number];

/** Show the pictures of the battle maps near the view and drop the rest. ``lift``: move the shown ones back over the
 * town plans (a plan drawn or redrawn since goes in just under the outline layer too, and would cover them). */
export function syncFootprints(map: MlMap, fps: Footprint[], shown: { current: string[] }, lift: boolean) {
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
/** A place's kind as a small picture on the globe, close in (from PLACE_ICONS_FROM): what the DM adds with "Add a
 * place here", and the kinds a town plan gives its buildings (atlas/buildings.py). Drawn from emoji on a disc, so no
 * sprite sheet: the label fonts are bundled glyphs, which have no emoji. */
export const PLACE_ICONS: Record<string, string> = {
  tavern: "🍺", inn: "🛏️", temple: "🏛️", chapel: "⛪", shrine: "🕯️", shop: "🧺", market: "⚖️", smithy: "⚒️",
  guildhall: "📜", manor: "🏡", palace: "👑", castle: "🏰", keep: "🏰", fort: "🛡️", tower: "🗼", barracks: "⚔️", docks: "⚓",
  warehouse: "📦", hideout: "🗝️", park: "🌳", landmark: "🗿", ruin: "🏚️", camp: "⛺", cave: "🕳️", mine: "⛏️",
  mill: "🌾", watermill: "🌾", windmill: "🌾", granary: "🌾", stables: "🐎", bathhouse: "♨️", brewery: "🍺",
  playhouse: "🎭", theatre: "🎭", fightpit: "🥊", arena: "🥊", graveyard: "🪦", library: "📚", school: "📚",
  workshop: "🔨", tannery: "🔨", pottery: "🔨", house: "🏠", building: "🏠", farm: "🐄", bridge: "🌉", lair: "🐉", dungeon: "⛏",
  quarry: "🪨", "lumber camp": "🪓", fishery: "🐟",
};
/** Workings that add a material to their province (atlas/resources.py WORKINGS): what each makes unless told. */
export const WORKINGS: Record<string, string> = { mine: "iron", quarry: "stone", "lumber camp": "timber", fishery: "fish", farm: "grain" };
/** The kinds offered as buttons when adding a place (any other can be typed). */
export const KIND_CHIPS = ["tavern", "inn", "temple", "shrine", "shop", "smithy", "guildhall", "manor", "house", "barracks",
  "docks", "hideout", "landmark", "ruin", "camp", "cave", "tower", "lair", "mine", "quarry", "lumber camp", "fishery", "farm"];
export const PLACE_ICONS_FROM = 13;
/** Settlements and strongholds the DM can found: they stand on their own, have people and a holder, and are drawn on
 * the parchment map (atlas/added.py). */
export const SETTLE_CHIPS: [string, string][] = [["hamlet", "🛖"], ["village", "🏘️"], ["town", "🏙️"], ["city", "🏙️"],
  ["capital", "👑"], ["castle", "🏰"], ["fort", "🛡️"], ["tower", "🗼"]];
export const SETTLEMENT_KINDS = ["hamlet", "village", "town", "city", "capital"];
export const HELD_KINDS = [...SETTLEMENT_KINDS, "castle", "keep", "fort", "tower"];
export const POPULATION_GUESS: Record<string, number> = { hamlet: 60, village: 300, town: 3000, city: 15000, capital: 40000,
  castle: 150, keep: 80, fort: 120, tower: 10 };
/** Settlements aren't moved by hand: their plans, villages and battle maps are laid where they stand. */
export const NOT_MOVED = ["continent", "capital", "city", "town", "village", "hamlet"];

export function addPlaceIcons(map: MlMap) {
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
export function kindAt(s: Spot): string {
  const b = s.building?.kind;
  if (b) return ({ watermill: "mill", windmill: "mill", playhouse: "theatre", fightpit: "arena", tannery: "workshop",
    pottery: "workshop", barn: "farm" } as Record<string, string>)[b] ?? b;
  return s.settlement ? "building" : "landmark";
}

/** Villages and hamlets (#72): map only, between the towns, from regional-close zoom. */
export const VILLAGE_DOTS_FROM = 8.5, VILLAGE_NAMES_FROM = 9.5, HAMLET_NAMES_FROM = 10.5;

// ------------------------------------------------------------------ town plans at true scale (atlas/townmap.py)
// Level of detail: the town as district blocks with their names from zoom 11, its buildings from 12, each one
// outlined from 15.5, so you can go down to street level. Widths are metres (walls 7.6 m, roads 8 m) at any zoom.
export const TOWN_FROM = 11, BUILDINGS_FROM = 12, OUTLINES_FROM = 15.5;
const TOWN_INK = "#2a2418", TOWN_PAPER = "#f3ead2";
/** A line `metres` wide whatever the zoom (Web Mercator at mid latitudes: ~0.48 m/px at zoom 18 near 37°). */
const metres = (m: number, min = 0.6): any =>
  ["interpolate", ["exponential", 2], ["zoom"], 10, Math.max(min, m / 123), 18, Math.max(min, m / 0.48)];
/** One source per town and version (`?v=` changes when its plan is drawn again, so the old one is swapped out). */
export const townSource = (url: string) => {
  const [file, query = ""] = url.split("/towns/")[1].split("?");
  return `town-${file.replace(".geojson", "")}-${new URLSearchParams(query).get("v") ?? "0"}`;
};
const TOWN_LAYERS = ["water", "districts", "fields", "greens", "squares", "buildings", "outlines", "aqueducts", "roads",
  "landmarks", "walls", "towers", "planks", "labels", "street-labels", "landmark-labels", "building-labels"];

/** The outer world's fills and lines go under the region's own land: the region may have land outside its frame. */
export const UNDER_REGION = "land";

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

export function styleTown(map: MlMap, sid: string, look: AtlasLook) {
  for (const [layer, [, prop, value]] of Object.entries(TOWN_LOOKS[look === "data" ? "data" : "paper"])) {
    if (map.getLayer(`${sid}-${layer}`)) map.setPaintProperty(`${sid}-${layer}`, prop, value);
  }
}

export function removeTown(map: MlMap, sid: string) {
  for (const l of TOWN_LAYERS) if (map.getLayer(`${sid}-${l}`)) map.removeLayer(`${sid}-${l}`);
  if (map.getSource(sid)) map.removeSource(sid);
}

export function addTown(map: MlMap, sid: string, url: string, look: AtlasLook) {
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

export function escape(s: string) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);
}
