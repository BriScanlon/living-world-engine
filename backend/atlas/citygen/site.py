"""A town's site from the atlas, in a local frame of metres (x east, y north, origin the town's position)."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from shapely.geometry import LineString, Point, box, shape
from shapely.ops import transform, unary_union

M_PER_DEG_LAT = 110_574.0
REACH_M = 9000      # how much of the surroundings a city is laid out in
ROAD_NEAR_M = 2500  # a road with a point this near the town reaches it


@dataclass
class Site:
    land: object                                       # (Multi)Polygon in metres; the rest is sea
    roads: list[float] = field(default_factory=list)   # bearings (radians, east = 0, anticlockwise) of roads leaving
    towns: list[tuple[float, float, str]] = field(default_factory=list)  # (bearing, metres, name) of towns round about
    lon: float = 0.0
    lat: float = 0.0

    def to_lonlat(self, x: float, y: float) -> tuple[float, float]:
        return (self.lon + x / (M_PER_DEG_LAT * math.cos(math.radians(self.lat))),
                self.lat + y / M_PER_DEG_LAT)


@lru_cache(maxsize=4)
def _layer(path: str, mtime: float):
    return [shape(f["geometry"]) for f in json.loads(Path(path).read_text(encoding="utf-8"))["features"]
            if f.get("geometry")]


def from_atlas(folder: Path, lon: float, lat: float) -> Site:
    """The land and the roads round (lon, lat) from an atlas folder."""
    kx = M_PER_DEG_LAT * math.cos(math.radians(lat))
    to_m = lambda x, y, z=None: ((x - lon) * kx, (y - lat) * M_PER_DEG_LAT)  # noqa: E731
    pad = REACH_M / M_PER_DEG_LAT
    window = box(lon - pad * M_PER_DEG_LAT / kx, lat - pad, lon + pad * M_PER_DEG_LAT / kx, lat + pad)
    lp = folder / "land.geojson"
    land = unary_union([g.intersection(window) for g in _layer(str(lp), lp.stat().st_mtime) if g.intersects(window)])
    roads: list[float] = []
    rp = folder / "roads.geojson"
    if rp.exists():
        feats = json.loads(rp.read_text(encoding="utf-8"))["features"]
        for f in feats:
            if (f.get("properties") or {}).get("group") == "searoutes":
                continue
            line = transform(to_m, shape(f["geometry"]))
            if line.distance(Point(0, 0)) > ROAD_NEAR_M:
                continue
            # which way it leaves: from the town to a point 3 km along it, away from the town
            d0 = line.project(Point(0, 0))
            for end in (max(0.0, d0 - 3000), min(line.length, d0 + 3000)):
                p = line.interpolate(end)
                if math.hypot(p.x, p.y) > 600:
                    roads.append(math.atan2(p.y, p.x))
    return Site(land=transform(to_m, land), roads=_distinct(roads), lon=lon, lat=lat,
                towns=_towns(folder, to_m))


TOWNS_KM = 150  # the towns a road out of the gates may be named after


def _towns(folder: Path, to_m) -> list[tuple[float, float, str]]:
    bp = folder / "burgs.geojson"
    if not bp.exists():
        return []
    out = []
    for f in json.loads(bp.read_text(encoding="utf-8"))["features"]:
        name = (f.get("properties") or {}).get("name")
        if not name or not f.get("geometry"):
            continue
        x, y = to_m(*f["geometry"]["coordinates"][:2])
        d = math.hypot(x, y)
        if 2000 < d < TOWNS_KM * 1000:  # not the town itself
            out.append((math.atan2(y, x), d, name))
    return out


def _distinct(bearings: list[float], apart: float = math.radians(25)) -> list[float]:
    out: list[float] = []
    for b in bearings:
        if all(abs(math.remainder(b - o, 2 * math.pi)) > apart for o in out):
            out.append(b)
    return out


def coast_line(site: Site, near: float = REACH_M) -> LineString | None:
    """The shore within ``near`` of the town, if there is one."""
    shore = site.land.boundary.intersection(Point(0, 0).buffer(near))
    return None if shore.is_empty else shore
