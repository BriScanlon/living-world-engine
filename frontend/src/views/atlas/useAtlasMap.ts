import { useEffect } from "react";
import maplibregl, { GeoJSONSource, Map as MlMap } from "maplibre-gl";
import { api, AtlasState, AtlasView, AtlasLook } from "../../api";
import { calendarNow, cap, dayText } from "../../calendar";
import { ensurePmtiles, EVENT_COLORS, PLACE_OPACITY, Footprint, syncFootprints, FORTUNE_COLORS, RESOURCE_COLORS, PLACE_ICONS, PLACE_ICONS_FROM, addPlaceIcons, VILLAGE_DOTS_FROM, townSource, UNDER_REGION, styleTown, removeTown, addTown, escape, VILLAGE_NAMES_FROM, HAMLET_NAMES_FROM } from "./mapLayers";

type Ref<T> = React.MutableRefObject<T>;

/** The globe: made once, then its layers (the look, the atlas's own, the world round it, its detail, and what changes
 * with every state) kept in step with the atlas's state. */
export function useAtlasMap({ mapEl, mapRef, writableRef, viewRef, lookRef, quietUntil, loadedSlug, openRef, footprintIds,
  footprintsRef, townIds, travelNext, travelled, ready, setReady, setZoom, setMenu, state, look, view, outerAdded,
  setOuterAdded, load, showSecret, fortunesOn, resourcesOn, armiesOn }: {
  mapEl: React.RefObject<HTMLDivElement>;
  mapRef: Ref<MlMap | null>;
  writableRef: Ref<boolean>;
  viewRef: Ref<AtlasView>;
  lookRef: Ref<AtlasLook>;
  quietUntil: Ref<number>;
  loadedSlug: Ref<string | null>;
  openRef: Ref<(id: string) => void>;
  footprintIds: Ref<string[]>;
  footprintsRef: Ref<Footprint[]>;
  townIds: Ref<string[]>;
  travelNext: Ref<string | null>;
  travelled: Ref<boolean>;
  ready: boolean;
  setReady: (ready: boolean) => void;
  setZoom: (zoom: number) => void;
  setMenu: (menu: { lon: number; lat: number; x: number; y: number } | null) => void;
  state: AtlasState | null;
  look: AtlasLook;
  view: AtlasView;
  outerAdded: number;
  setOuterAdded: React.Dispatch<React.SetStateAction<number>>;
  load: (again?: unknown) => Promise<void>;
  showSecret: boolean;
  fortunesOn: boolean;
  resourcesOn: boolean;
  /** the Armies preset: realms faded, events hidden, companies and their marches bigger */
  armiesOn: boolean;
}) {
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
      map.setPaintProperty("province-fill", "fill-opacity", (look === "ink" ? 0.1 : parchment ? 0.22 : 0.5) * (armiesOn ? 0.4 : 1));
    }
    if (map.getLayer("events")) map.setLayoutProperty("events", "visibility", armiesOn ? "none" : "visible");
    if (map.getLayer("companies")) {
      map.setPaintProperty("companies", "circle-radius", ["interpolate", ["linear"], ["zoom"], 3, armiesOn ? 8 : 5, 10, armiesOn ? 12 : 8]);
    }
    if (map.getLayer("marches")) {
      map.setPaintProperty("marches", "line-width", ["case", ["==", ["get", "part"], "ahead"], armiesOn ? 4 : 2.5, armiesOn ? 2.5 : 1.5]);
    }
    if (map.getLayer("label-company")) map.setLayerZoomRange("label-company", armiesOn ? 2 : 4, 24);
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
  }, [look, ready, state?.atlas?.slug, view, outerAdded, armiesOn]);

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
}
