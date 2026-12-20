import { useEffect, useRef, useState } from "react";
import { Map as MlMap } from "maplibre-gl";
import { api } from "../../api";
import { cx } from "../../ui";
import { TOWN_FROM } from "./mapLayers";
import { LOCAL_ZOOM } from "./LocalMaps";
import { Icon, Plus } from "../../icons";

type SearchHit = { id: string; name: string; type: string; kind: string | null; where: string | null; lon: number | null; lat: number | null };
const HIT_KIND: Record<string, string> = { Location: "place", Province: "province", Faction: "realm", Character: "person", Monster: "creature", Item: "thing" };

/** How close to fly to something: a province shows its land, a city its walls, a person or thing the place they're in. */
export function zoomFor(type: string, kind?: string | null): number {
  if (type === "Province") return 7;
  if (type === "Faction") return 7;
  if (type === "Character" || type === "Monster" || type === "Item") return 12;
  if (type === "Company") return 9;  // on the road anywhere: wide enough to see its way
  return ({ capital: 10.5, city: 10.5, town: 11.5, village: 12.5 } as Record<string, number>)[kind ?? ""] ?? 13;
}

/** Fly to a spot unless it's already in view close enough (so a card opened beside it doesn't jolt the map). */
export function travelTo(map: MlMap | null, lon: number, lat: number, zoom: number) {
  if (!map) return;
  if (map.getBounds().contains([lon, lat]) && map.getZoom() >= zoom - 1.5) return;
  map.flyTo({ center: [lon, lat], zoom: Math.max(zoom, Math.min(map.getZoom(), 14)), speed: 1.4 });
}

/** Find a place, province, realm, person, creature or thing by name: it flies there and opens its card. "/" focuses
 * it. In the party's view it finds only places the party knows. */
export function MapSearch({ branch, day, view, onPick }: { branch: string; day: number | null; view: "dm" | "party"; onPick: (h: SearchHit) => void }) {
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
export function ZoomHint({ mapRef, zoom, towns, dm }: {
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
      {hint} <Icon of={Plus} />
    </div>
  );
}
