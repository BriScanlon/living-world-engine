"""Town plans on the globe: a saved plan's own streets and buildings, drawn at true scale where the town is.

Watabou's City Generator exports a plan as GeoJSON (its "Export as JSON", taken by the VTT when it saves the plan:
``vtt/backend/app/pipeline/plans.py``): metres, x east, y north, origin the town square, with layers ``earth``,
``water``, ``fields``, ``greens``, ``squares``, ``buildings``, ``walls`` (with ``width``), ``roads`` (with ``width``),
``planks`` (piers) and named ``districts``. :func:`build` places it around the town: the square on the town's
position, turned so the plan's sea lies where the atlas's sea is (the generator puts its coast on its own side), and
writes ``<atlas>/towns/<town uid>.geojson`` with a ``layer`` on every feature; the globe draws it with more detail
the closer you zoom (``Atlas.tsx``, ``town-*`` layers).
"""
from __future__ import annotations

import json
import logging
import math
import os
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from shapely.geometry import Point, box, mapping, shape
from shapely.ops import transform, unary_union

log = logging.getLogger(__name__)

AREAS = ("water", "fields", "greens", "squares", "buildings", "landmarks", "towers")  # the last two: our own plans
LINES = ("roads", "walls", "planks", "aqueducts")
M_PER_DEG_LAT = 110_574.0
RING_KM = (0.8, 1.5, 2.5, 3.5, 5.0)  # where to look for the sea round the town
MAX_SHIFT_M = 3000                   # the plan slides at most this far to meet the atlas's shore
SEARCH_TURNS = range(-6, 7)          # then, if buildings still stand in the sea: turns of 15 degrees either way
SEARCH_STEP_M, SEARCH_STEPS = 125, 12  # and slides on a 125 m grid up to 1.5 km
SAMPLE_BUILDINGS = 600
PIER_REACH_M = 100                   # a pier's shore end may stand this far out from the atlas's land
DOCKS_WEIGHT = 0.5                   # in the search, piers at the shore count as much as buildings on land
FRINGE_M = 900                       # water and fields are kept this far past the outermost building
DECIMALS = 6                         # ~0.1 m


def town_dir(folder: Path) -> Path:
    return folder / "towns"


def _sea_heading(is_water, scale_m: float = 1000.0) -> float | None:
    """The direction (radians, east = 0, anticlockwise) the sea lies in round a point: the mean of the unit vectors
    to sample points in water. None when no sample is in water (an inland town)."""
    vx = vy = 0.0
    n = 0
    for r in RING_KM:
        for k in range(36):
            a = math.radians(k * 10)
            if is_water(math.cos(a) * r * scale_m, math.sin(a) * r * scale_m):
                vx, vy, n = vx + math.cos(a), vy + math.sin(a), n + 1
    if not n or math.hypot(vx, vy) < 0.05 * n:
        return None
    return math.atan2(vy, vx)


def _shore(is_water, heading: float, step: float = 25.0, limit: float = 6000.0) -> float | None:
    """Metres from the centre to the first water along ``heading``."""
    d = 0.0
    while d <= limit:
        if is_water(math.cos(heading) * d, math.sin(heading) * d):
            return d
        d += step
    return None


def _land_geom(land):
    """The land as a plain geometry (travel.land gives a prepared one)."""
    return getattr(land, "context", land)


def _building_samples(plan: dict[str, Any]) -> tuple[np.ndarray, np.ndarray]:
    """Up to SAMPLE_BUILDINGS building centres (metres), evenly through the town."""
    pts = [p.centroid for g in _geoms(plan, "buildings") for p in getattr(shape(g), "geoms", [shape(g)])]
    pts = pts[::max(1, len(pts) // SAMPLE_BUILDINGS)]
    return np.array([p.x for p in pts]), np.array([p.y for p in pts])


def _pier_ends(plan: dict[str, Any]) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """Each pier's (``planks``) sea end, shore end and a point PIER_REACH_M behind its shore end (metres, rows of
    x, y); the sea end is the one farther from the buildings. None for a plan without piers."""
    piers = [p for g in _geoms(plan, "planks") for p in getattr(shape(g), "geoms", [shape(g)])
             if p.geom_type == "LineString" and p.length > 0]
    if not piers:
        return None
    town = unary_union([shape(g) for g in _geoms(plan, "buildings")])
    sea, shore = [], []
    for p in piers:
        a, b = np.array(p.coords[0][:2]), np.array(p.coords[-1][:2])
        if not town.is_empty and town.distance(Point(*a)) > town.distance(Point(*b)):
            a, b = b, a
        sea.append(b)
        shore.append(a)
    sea, shore = np.array(sea), np.array(shore)
    out = sea - shore
    out /= np.maximum(np.hypot(out[:, 0], out[:, 1]), 1e-9)[:, None]
    return sea, shore, shore - out * PIER_REACH_M


def _laid(xs, ys, lon: float, lat: float, turn: float, dx: float, dy: float) -> tuple[np.ndarray, np.ndarray]:
    """Plan metres to lon/lat, turned and slid."""
    c, s = math.cos(turn), math.sin(turn)
    mpd_lon = M_PER_DEG_LAT * math.cos(math.radians(lat))
    return lon + (xs * c - ys * s + dx) / mpd_lon, lat + (xs * s + ys * c + dy) / M_PER_DEG_LAT


def on_land(plan: dict[str, Any], land, lon: float, lat: float, turn: float, dx: float, dy: float,
            samples=None) -> float:
    """The share of the plan's buildings that stand on the atlas's land when laid so."""
    xs, ys = samples if samples is not None else _building_samples(plan)
    if land is None or not len(xs):
        return 1.0
    return float(shapely.contains_xy(_land_geom(land), *_laid(xs, ys, lon, lat, turn, dx, dy)).mean())


def docks_at_sea(plan: dict[str, Any], land, lon: float, lat: float, turn: float, dx: float, dy: float,
                 ends=None) -> float | None:
    """The share of the plan's piers on the atlas's coast when laid so: the sea end in the atlas's sea, the shore
    end on its land or within PIER_REACH_M of it. None for a plan without piers."""
    ends = ends if ends is not None else _pier_ends(plan)
    if ends is None:
        return None
    if land is None:
        return 1.0
    g = _land_geom(land)
    sea, shore, behind = (shapely.contains_xy(g, *_laid(p[:, 0], p[:, 1], lon, lat, turn, dx, dy)) for p in ends)
    return float((~sea & (shore | behind)).mean())


def fit(plan: dict[str, Any], land, lon: float, lat: float) -> tuple[float, float, float]:
    """How to lay the plan on the atlas: a turn (radians, anticlockwise) so its sea faces the atlas's sea and a slide
    (metres east, north) so its shore meets the atlas's shore (the town's dot is only as exact as the atlas's cells);
    then, if some of its buildings would still stand in the sea (a town on a small headland) or its piers would miss
    the shore, the nearby turn and slide that puts most buildings on land and most piers at the water's edge. (0, 0, 0) for an inland town or a plan without a sea."""
    base = _coast_fit(plan, land, lon, lat)
    if land is None:
        return base
    near = _land_geom(land).intersection(box(lon - 0.15, lat - 0.12, lon + 0.15, lat + 0.12))
    shapely.prepare(near)
    samples, ends = _building_samples(plan), _pier_ends(plan)

    def score(turn, dx, dy):
        built = on_land(plan, near, lon, lat, turn, dx, dy, samples)
        docks = docks_at_sea(plan, near, lon, lat, turn, dx, dy, ends)
        return (built if docks is None else (1 - DOCKS_WEIGHT) * built + DOCKS_WEIGHT * docks), built, docks

    best = base
    best_score, built, docks = score(*base)
    if built >= 0.98 and (docks is None or docks >= 0.9):
        return base
    for k in SEARCH_TURNS:
        turn = base[0] + math.radians(15 * k)
        for i in range(-SEARCH_STEPS, SEARCH_STEPS + 1):
            for j in range(-SEARCH_STEPS, SEARCH_STEPS + 1):
                dx, dy = base[1] + i * SEARCH_STEP_M, base[2] + j * SEARCH_STEP_M
                # on land with its piers at the shore first; among equals, the least moved from the coast fit
                s = score(turn, dx, dy)[0] - 0.01 * math.hypot(i, j) / SEARCH_STEPS - 0.005 * abs(k)
                if s > best_score:
                    best, best_score = (turn, dx, dy), s
    return best


def _coast_fit(plan: dict[str, Any], land, lon: float, lat: float) -> tuple[float, float, float]:
    """The turn that faces the plan's sea to the atlas's sea and the slide that meets the shores."""
    water = [shape(g) for g in _geoms(plan, "water")]
    if not water or land is None:
        return 0.0, 0.0, 0.0
    plan_water = unary_union(water)
    mpd_lon = M_PER_DEG_LAT * math.cos(math.radians(lat))
    in_plan_sea = lambda x, y: plan_water.contains(Point(x, y))  # noqa: E731
    in_atlas_sea = lambda x, y: not land.contains(Point(lon + x / mpd_lon, lat + y / M_PER_DEG_LAT))  # noqa: E731
    plan_heading, atlas_heading = _sea_heading(in_plan_sea), _sea_heading(in_atlas_sea)
    if plan_heading is None or atlas_heading is None:
        return 0.0, 0.0, 0.0
    to_plan_shore, to_atlas_shore = _shore(in_plan_sea, plan_heading), _shore(in_atlas_sea, atlas_heading)
    slide = 0.0
    if to_plan_shore is not None and to_atlas_shore is not None:
        slide = max(-MAX_SHIFT_M, min(MAX_SHIFT_M, to_atlas_shore - to_plan_shore))
    return atlas_heading - plan_heading, slide * math.cos(atlas_heading), slide * math.sin(atlas_heading)


def turn_for(plan: dict[str, Any], land, lon: float, lat: float) -> float:
    """How far to turn the plan (radians, anticlockwise) so its sea faces the atlas's sea; 0 if either has none."""
    return fit(plan, land, lon, lat)[0]


def _geoms(plan: dict[str, Any], layer: str) -> list[dict[str, Any]]:
    """A layer's geometries: a GeometryCollection's members, or the feature itself (MultiPolygon, Polygon)."""
    f = next((f for f in plan.get("features", []) if f.get("id") == layer), None)
    if not f:
        return []
    if "geometries" in f:
        return [g for g in f["geometries"] if g.get("coordinates")]
    return [f] if f.get("coordinates") else []


def build(plan: dict[str, Any], *, lon: float, lat: float, land=None, turn: float | None = None) -> dict[str, Any]:
    """The plan as a FeatureCollection in lon/lat round (lon, lat), turned by ``turn``, or with ``land`` laid to fit
    the atlas's coast (:func:`fit`) and cut to it: nothing of the town stands in the atlas's sea, and the plan never
    turns the atlas's land into water (its own water is left out: where it is right, the atlas's sea shows; piers stay
    where they reach the shore). Fields are also cut to a ring round the buildings."""
    turn, dx, dy = fit(plan, land, lon, lat) if turn is None else (turn, 0.0, 0.0)
    share = on_land(plan, land, lon, lat, turn, dx, dy)
    docks = docks_at_sea(plan, land, lon, lat, turn, dx, dy)
    near = None
    if land is not None:
        near = _land_geom(land).intersection(box(lon - 0.15, lat - 0.12, lon + 0.15, lat + 0.12))
        dry = near.buffer(-2 / M_PER_DEG_LAT)  # 2 m in from the shore: a pier's root may touch the land
    c, s = math.cos(turn), math.sin(turn)
    mpd_lon = M_PER_DEG_LAT * math.cos(math.radians(lat))

    def to_lonlat(x, y, z=None):
        xr, yr = x * c - y * s + dx, x * s + y * c + dy
        return lon + xr / mpd_lon, lat + yr / M_PER_DEG_LAT

    def placed(g, clip=None):
        """The shape on the globe, cut to ``clip`` (the land, or the sea's edge); None if nothing is left. The
        generator's shapes aren't always valid (rings touching themselves), so they're mended before cutting, and
        only pieces of the shape's own kind are kept (a cut can leave stray lines or points)."""
        out = transform(to_lonlat, g)
        if clip is None:
            return out
        out = shapely.make_valid(out).intersection(clip)
        dim = 2 if g.geom_type.endswith("Polygon") else 1
        parts = [p for p in shapely.get_parts(out) if shapely.get_dimensions(p) == dim and not p.is_empty]
        if not parts:
            return None
        if len(parts) == 1:
            return parts[0]
        # gathered, not merged: terraced houses keep their own outlines
        return shapely.multipolygons(parts) if dim == 2 else shapely.multilinestrings(parts)

    def geo(g) -> dict[str, Any]:
        return json.loads(json.dumps(mapping(g)), parse_float=lambda v: round(float(v), DECIMALS))

    buildings = [shape(g) for g in _geoms(plan, "buildings")]
    extent = unary_union(buildings).convex_hull.buffer(FRINGE_M) if buildings else Point(0, 0).buffer(3000)
    feats: list[dict[str, Any]] = []
    for layer in AREAS:
        for g in _geoms(plan, layer):
            shp = shape(g)
            if layer in ("water", "fields"):
                shp = shp.intersection(extent)
            if layer == "water" and near is not None:
                continue  # the atlas's sea is the sea
            out = placed(shp, near)
            if out is None:
                continue
            props = {"layer": layer}
            if layer == "landmarks":  # our own plans' great buildings, named once each
                props.update(kind=g.get("kind"), name=g.get("name"))
                if g.get("name"):
                    feats.append({"type": "Feature", "properties": {**props, "layer": "landmark-label"},
                                  "geometry": geo(out.representative_point())})
            feats.append({"type": "Feature", "properties": props, "geometry": geo(out)})
    for layer in LINES:
        for g in _geoms(plan, layer):
            shp = shape(g)
            if shp.geom_type in ("Polygon", "MultiPolygon"):  # walls come as a ring
                shp = shp.boundary
            # piers stand in the water: they stay if they reach the shore, never on dry land
            out = placed(shp, None if layer == "planks" else near)
            if out is not None and (layer != "planks" or near is None
                                    or (out.distance(near) < PIER_REACH_M / M_PER_DEG_LAT
                                        and not dry.contains(out))):
                props = {"layer": layer, "width": g.get("width")}
                if g.get("name"):  # our own plans name their streets
                    props["name"] = g["name"]
                feats.append({"type": "Feature", "properties": props,
                              "geometry": geo(out)})
    for g in _geoms(plan, "districts"):
        whole = placed(shape(g))
        out = placed(shape(g), near)
        if out is None or out.area < 0.05 * whole.area:  # a district (nearly) all in the sea is left out
            continue
        props = {"layer": "districts", "name": g.get("name")}
        feats.append({"type": "Feature", "properties": props, "geometry": geo(out)})
        feats.append({"type": "Feature", "properties": {**props, "layer": "district-label"},
                      "geometry": geo(out.representative_point())})
    return {"type": "FeatureCollection", "features": feats,
            "properties": {"turn_deg": round(math.degrees(turn), 1), "slide_m": [round(dx), round(dy)],
                           "on_land": round(share, 3),
                           "docks_at_sea": None if docks is None else round(docks, 3), "anchor": [lon, lat]}}


def write(folder: Path, place_uid: str, fc: dict[str, Any]) -> Path:
    """Write a town's plan into the atlas (whole: a part file, then a rename)."""
    out = town_dir(folder) / f"{place_uid}.geojson"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".part")
    tmp.write_text(json.dumps(fc, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, out)
    return out


def place_on_globe(folder: Path, place: dict[str, Any], plan: dict[str, Any],
                   shops: dict[str, int] | None = None) -> dict[str, Any] | None:
    """Georeference a town's exported plan and write it for the globe; None if the place has no position. ``shops``:
    the town's shops of each kind (atlas.shops.counts_for), which its houses become."""
    from atlas.travel import land
    if place.get("lon") is None or place.get("lat") is None:
        return None
    values = next((f for f in plan.get("features", []) if f.get("id") == "values"), {})
    # our own generator laid the town out where it is on the atlas (north up, its own coast): no turn or slide
    ours = values.get("generator") == "lwe-citygen"
    fc = build(plan, lon=place["lon"], lat=place["lat"], land=land(folder), turn=0.0 if ours else None)
    from atlas.buildings import given
    fc = given(fc, place, shops=shops)  # what each building is: temples, inns, smithies, mills... (atlas.buildings)
    write(folder, place["@id"].split("/", 1)[1], fc)
    from atlas.parchment import forget_plan_tiles
    shapes = [shape(f["geometry"]) for f in fc["features"]]
    if shapes:  # the drawn map's close-in tiles round it are drawn again, with clear ground for its streets
        # (bounds alone: a union of a big plan's shapes can fail on a generator's self-touching outlines)
        x0, y0, x1, y1 = shapely.total_bounds(shapes)
        forget_plan_tiles(folder.name, (x0 - 0.01, y0 - 0.01, x1 + 0.01, y1 + 0.01))
    props = fc["properties"]
    log.info("Town plan of %s on the globe (turned %s°, slid %s m, %.0f%% of its buildings on land, piers at the "
             "shore: %s)", place.get("name"), props["turn_deg"], props["slide_m"], 100 * props["on_land"],
             props["docks_at_sea"])
    if props["docks_at_sea"] is not None and props["docks_at_sea"] < 0.5:
        log.warning("Town plan of %s: most of its piers miss the atlas's coast", place.get("name"))
    return fc["properties"]
