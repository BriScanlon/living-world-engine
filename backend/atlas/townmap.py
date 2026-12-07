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

from shapely.geometry import Point, mapping, shape
from shapely.ops import transform, unary_union

log = logging.getLogger(__name__)

AREAS = ("water", "fields", "greens", "squares", "buildings")
LINES = ("roads", "walls", "planks")
M_PER_DEG_LAT = 110_574.0
RING_KM = (0.8, 1.5, 2.5, 3.5, 5.0)  # where to look for the sea round the town
MAX_SHIFT_M = 3000                   # the plan slides at most this far to meet the atlas's shore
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


def fit(plan: dict[str, Any], land, lon: float, lat: float) -> tuple[float, float, float]:
    """How to lay the plan on the atlas: a turn (radians, anticlockwise) so its sea faces the atlas's sea, then a
    slide (metres east, north) along that way so its shore meets the atlas's shore (the town's dot is only as exact
    as the atlas's cells). (0, 0, 0) for an inland town, or a plan without a sea."""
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
    the atlas's coast (:func:`fit`). Water and fields are cut to a ring round the buildings: beyond it the atlas's own
    coast shows."""
    turn, dx, dy = fit(plan, land, lon, lat) if turn is None else (turn, 0.0, 0.0)
    c, s = math.cos(turn), math.sin(turn)
    mpd_lon = M_PER_DEG_LAT * math.cos(math.radians(lat))

    def to_lonlat(x, y, z=None):
        xr, yr = x * c - y * s + dx, x * s + y * c + dy
        return lon + xr / mpd_lon, lat + yr / M_PER_DEG_LAT

    def geo(g) -> dict[str, Any]:
        out = mapping(transform(to_lonlat, g))
        return json.loads(json.dumps(out), parse_float=lambda v: round(float(v), DECIMALS))

    buildings = [shape(g) for g in _geoms(plan, "buildings")]
    extent = unary_union(buildings).convex_hull.buffer(FRINGE_M) if buildings else Point(0, 0).buffer(3000)
    feats: list[dict[str, Any]] = []
    for layer in AREAS:
        for g in _geoms(plan, layer):
            shp = shape(g)
            if layer in ("water", "fields"):
                shp = shp.intersection(extent)
            if not shp.is_empty:
                feats.append({"type": "Feature", "properties": {"layer": layer}, "geometry": geo(shp)})
    for layer in LINES:
        for g in _geoms(plan, layer):
            shp = shape(g)
            if shp.geom_type in ("Polygon", "MultiPolygon"):  # walls come as a ring
                shp = shp.boundary
            feats.append({"type": "Feature", "properties": {"layer": layer, "width": g.get("width")},
                          "geometry": geo(shp)})
    for g in _geoms(plan, "districts"):
        shp = shape(g)
        props = {"layer": "districts", "name": g.get("name")}
        feats.append({"type": "Feature", "properties": props, "geometry": geo(shp)})
        feats.append({"type": "Feature", "properties": {**props, "layer": "district-label"},
                      "geometry": geo(shp.representative_point())})
    return {"type": "FeatureCollection", "features": feats,
            "properties": {"turn_deg": round(math.degrees(turn), 1), "slide_m": [round(dx), round(dy)],
                           "anchor": [lon, lat]}}


def write(folder: Path, place_uid: str, fc: dict[str, Any]) -> Path:
    """Write a town's plan into the atlas (whole: a part file, then a rename)."""
    out = town_dir(folder) / f"{place_uid}.geojson"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".part")
    tmp.write_text(json.dumps(fc, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, out)
    return out


def place_on_globe(folder: Path, place: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any] | None:
    """Georeference a town's exported plan and write it for the globe; None if the place has no position."""
    from atlas.travel import land
    if place.get("lon") is None or place.get("lat") is None:
        return None
    fc = build(plan, lon=place["lon"], lat=place["lat"], land=land(folder))
    write(folder, place["@id"].split("/", 1)[1], fc)
    log.info("Town plan of %s on the globe (turned %s°)", place.get("name"), fc["properties"]["turn_deg"])
    return fc["properties"]
