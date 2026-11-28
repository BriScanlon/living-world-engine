"""The rest of the world around a campaign region (#74): other lands across the sea, drawn on the map only.

A region is a few thousand km of land ringed by sea (#60); on the globe it sat alone. This makes a coarse planet
around it from smooth 3D noise on the sphere (so nothing breaks at the dateline or the poles): continents, islands
and mountain ranges, biomes from latitude, height and moisture, and names for the large lands and the oceans. Near
the region the sea is kept open (a ring with a ragged edge, so it reads as a coast, not a box), and some land is
encouraged a little further out, so the region has neighbours across the water.

Nothing here is a graph document: forecasts, travel and the party know nothing of it. It is written as
``outer.geojson`` (land and biome polygons, labels; the generator's settings in the collection's ``outer``), made
from the region's land and slug, so the same region always gets the same world. Parchment tiles draw it through
:func:`OuterWorld.cells` (terrain points made on the fly at the region's own cell size, so one drawing covers both).
"""
from __future__ import annotations

import json
import math
import random
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from shapely.geometry import MultiPolygon, Polygon, box, mapping, shape
from shapely.ops import polylabel, unary_union

from atlas import cartography as carto

R_KM = 6371.0
LAND_SHARE = 0.3  # of the planet outside the region
RING_KM = 800.0  # open sea kept round the region's land (very ragged: bays and headlands, not a moat)
NEIGHBOURS_KM = (1500.0, 700.0)
NEAR_LAND_SHARE = 0.15  # of the band beyond the region's sea that is land, at least
OPEN_KM = 2600.0  # how far the open water reaches out on the open sides  # some land a little further out: (distance, width)
HEIGHT_OCTAVES = ((2600, 0.34), (1100, 0.24), (480, 0.16), (200, 0.11), (90, 0.08), (40, 0.07))
RIDGE_OCTAVES = ((700, 0.6), (260, 0.4))
MOIST_OCTAVES = ((1800, 0.45), (600, 0.35), (220, 0.2))
GRID_DEG = 0.25  # polygons for the globe (~28 km)
MIN_ISLAND_KM2 = 2500  # smaller specks of land are dropped
MIN_LAKE_KM2 = 600  # and of water inside the land
SKIP_SPAN_DEG = 100  # a map wider than this is a planet already: no outer world
# Azgaar biome ids (as atlas/sample_world.BIOMES) and their colours
BIOME_COLOURS = {1: "#fbe79f", 2: "#b5b887", 3: "#d2d082", 4: "#c8d68f", 5: "#b6d95d", 6: "#29bc56", 7: "#7dcb35",
                 8: "#409c43", 9: "#4b6b32", 10: "#96784b", 11: "#d5e7eb", 12: "#0b9131"}
BIOME_NAMES = {1: "Hot desert", 2: "Cold desert", 3: "Savanna", 4: "Grassland", 5: "Tropical seasonal forest",
               6: "Temperate deciduous forest", 7: "Tropical rainforest", 8: "Temperate rainforest", 9: "Taiga",
               10: "Tundra", 11: "Glacier", 12: "Wetland"}
SYLLABLES = [  # foreign tongues: none of the region's own
    ["ul", "ash", "ar", "ion", "eth", "um", "or", "is", "an", "el"],
    ["tla", "xo", "co", "pa", "te", "zin", "ca", "hu", "ma", "li"],
    ["ny", "ost", "gor", "va", "sk", "mir", "do", "ra", "ze", "ka"],
    ["ae", "lun", "sil", "ith", "aer", "on", "il", "en", "dae", "ri"],
    ["kh", "ar", "zan", "dur", "am", "bak", "ash", "ir", "tak", "sar"],
]


def _xyz(lon, lat):
    lo, la = np.radians(np.asarray(lon, dtype=float)), np.radians(np.asarray(lat, dtype=float))
    c = np.cos(la)
    return R_KM * c * np.cos(lo), R_KM * c * np.sin(lo), R_KM * np.sin(la)


class OuterWorld:
    """The planet around a region: ``field`` (height, biome) anywhere, from the seed and the region's land."""

    def __init__(self, seed: int, region_land, threshold: float | None = None, boost: float | None = None):
        import shapely
        self.seed = seed
        self.region = region_land.simplify(0.1)
        shapely.prepare(self.region)
        self.box = tuple(self.region.bounds)
        coast = [np.asarray(r.coords) for g in getattr(self.region, "geoms", [self.region]) for r in [g.exterior]]
        pts = np.vstack(coast) if coast else np.zeros((0, 2))
        self.coast = pts[:: max(1, len(pts) // 900)]  # the region's coast, sampled
        if threshold is None or boost is None:
            threshold, boost = self._tune()
        self.threshold, self.boost = threshold, boost

    # -- the field
    def _ring_km(self, lon, lat):
        """Distance (km, roughly) from the region's coast (0 on its land), ragged by noise so the open sea round it
        follows its shape loosely, not a box."""
        import shapely
        x0, y0, x1, y1 = self.box
        lon, lat = np.asarray(lon, dtype=float), np.asarray(lat, dtype=float)
        shp = np.broadcast(lon, lat).shape
        lon, lat = np.broadcast_to(lon, shp).ravel(), np.broadcast_to(lat, shp).ravel()
        cx = (x0 + x1) / 2
        dl = (lon - cx + 180) % 360 - 180 + cx  # the nearer way round
        coslat = np.cos(np.radians(np.clip(lat, -89, 89)))
        dx = np.maximum(0, np.maximum(x0 - dl, dl - x1)) * 111.32 * coslat
        dy = np.maximum(0, np.maximum(y0 - lat, lat - y1)) * 111.32
        d = np.hypot(dx, dy)  # from the box: a floor for the true distance
        close = np.flatnonzero(d < 2000)
        for a in range(0, len(close), 20000):
            ix = close[a:a + 20000]
            ex = (dl[ix, None] - self.coast[None, :, 0]) * 111.32 * coslat[ix, None]
            ey = (lat[ix, None] - self.coast[None, :, 1]) * 111.32
            d[ix] = np.sqrt((ex * ex + ey * ey).min(axis=1))
        if len(close):
            inside = shapely.contains_xy(self.region, dl[close], lat[close])
            d[close[inside]] = 0.0
        x, y, z = _xyz(lon, lat)
        wobble = (carto.value_noise3(x, y, z, self.seed + 5, ((1300, 0.5), (450, 0.32), (150, 0.18))) - 0.5) * 2 * 520
        return (d + np.where(d > 0, wobble, 0)).reshape(shp)

    def _raw(self, lon, lat, boost: float | None = None):
        x, y, z = _xyz(lon, lat)
        n = carto.value_noise3(x, y, z, self.seed, HEIGHT_OCTAVES)
        d = self._ring_km(lon, lat)
        n = n - 0.55 * np.clip(1 - d / RING_KM, 0, 1) ** 2 - 0.6 * (d < 120)  # open sea round the region
        sides = carto.value_noise3(x, y, z, self.seed + 7, ((2400, 1.0),))
        some = np.clip((sides - 0.5) * 4, 0, 1)  # land across the water on some sides...
        b = self.boost if boost is None else boost
        n = n + b * (0.35 + 0.65 * some) * np.exp(-((d - NEIGHBOURS_KM[0]) / NEIGHBOURS_KM[1]) ** 2)
        opening = np.clip((0.5 - sides) * 4, 0, 1)  # ...and the open ocean on others: a sea, not a lake
        n = n - 0.25 * opening * np.exp(-(d / OPEN_KM) ** 2)
        return n, (x, y, z)

    def _tune(self) -> tuple[float, float]:
        """Sea level (for a third of the planet to be land) and how hard to raise land across the water, so the
        region has neighbours whatever the noise put there: at least ``NEAR_LAND_SHARE`` of the band beyond its sea."""
        k = 40000  # Fibonacci points: an even sample of the sphere
        i = np.arange(k) + 0.5
        lat = np.degrees(np.arcsin(1 - 2 * i / k))
        lon = (np.degrees(np.pi * (1 + 5 ** 0.5) * i) % 360) - 180
        d = self._ring_km(lon, lat)
        band = (d > RING_KM) & (d < 3000)
        for boost in (0.08, 0.13, 0.19, 0.26, 0.34):
            n, _ = self._raw(lon, lat, boost)
            thr = float(np.quantile(n, 1 - LAND_SHARE))
            if not band.any() or (n[band] > thr).mean() >= NEAR_LAND_SHARE:
                break
        return thr, boost

    def field(self, lon, lat):
        """(height 0..100 with sea level 20, biome id; 0 at sea) at points."""
        lon, lat = np.asarray(lon, dtype=float), np.asarray(lat, dtype=float)
        n, (x, y, z) = self._raw(lon, lat)
        above = (n - self.threshold) / max(1e-6, 0.78 - self.threshold)
        land = above > 0
        ridge = 1 - np.abs(2 * carto.value_noise3(x, y, z, self.seed + 11, RIDGE_OCTAVES) - 1)
        ranges = carto.value_noise3(x, y, z, self.seed + 13, ((1500, 1.0),))  # where the ranges run
        h = 20 + 55 * np.clip(above, 0, 1) ** 0.8 + 48 * np.clip(ridge - 0.55, 0, 1) / 0.45 * np.clip(
            (ranges - 0.45) * 3, 0, 1) * np.clip(above * 4, 0, 1)
        h = np.where(land, np.clip(h, 20, 100), np.clip(20 * (1 + np.clip(above, -1, 0)), 0, 19))
        # climate: warm at the equator, cold at the poles and on the heights; wet near the sea, dry inland
        temp = 32 * np.cos(np.radians(lat)) ** 1.3 - 7 - (h - 20) * 0.22             + (carto.value_noise3(x, y, z, self.seed + 19, ((900, 0.6), (300, 0.4))) - 0.5) * 10  # warm and cold airs
        broad = carto.value_noise3(x, y, z, self.seed, HEIGHT_OCTAVES[:2])
        inland = np.clip((broad - self.threshold) * 4, 0, 1)
        moist = 0.6 * carto.value_noise3(x, y, z, self.seed + 17, MOIST_OCTAVES) + 0.4 * (1 - inland)
        b = np.select(
            [temp < -6, temp < 0, temp < 6,
             (temp < 18) & (moist > 0.62), (temp < 18) & (moist > 0.42), (temp < 18) & (moist > 0.3), temp < 18,
             moist > 0.62, moist > 0.48, moist > 0.34],
            [11, 10, 9, 8, 6, 4, 2, 7, 5, 3], default=1)
        b = np.where((h > 88) & (temp < 4), 11, b)
        return h, np.where(land, b, 0)

    # -- terrain points for drawing (the same everywhere: tiles agree)
    def cells(self, rect: tuple[float, float, float, float], cell_km: float) -> np.ndarray:
        """Land points (lon, lat, h, b) about ``cell_km`` apart inside the lon/lat ``rect``: a staggered lattice in km,
        nudged by a hash of each point, outside the region's land box."""
        lon0, lat0, lon1, lat1 = rect
        dlat = cell_km / 111.32
        k0, k1 = int(math.floor(max(-85, lat0) / dlat)) - 1, int(math.ceil(min(85, lat1) / dlat)) + 1
        out = []
        for k in range(k0, k1 + 1):
            lat = k * dlat
            dlon = dlat / max(0.05, math.cos(math.radians(lat)))
            off = (k % 2) * dlon / 2
            j0, j1 = int(math.floor((lon0 - off) / dlon)) - 1, int(math.ceil((lon1 - off) / dlon)) + 1
            if j1 - j0 > 200000:
                continue
            j = np.arange(j0, j1 + 1)
            kk = np.full_like(j, k)
            jx = carto._lattice(j, kk, self.seed + 21) - 0.5
            jy = carto._lattice(j, kk, self.seed + 22) - 0.5
            lons = j * dlon + off + jx * 0.7 * dlon
            lats = lat + jy * 0.7 * dlat
            out.append(np.column_stack([lons, lats]))
        if not out:
            return np.zeros((0, 4))
        pts = np.vstack(out)
        h, b = self.field(pts[:, 0], pts[:, 1])  # sea on and around the region's own land: it draws that itself
        keep = h >= 20
        return np.column_stack([pts[keep], h[keep], b[keep]])

    # -- the globe's polygons
    def layers(self) -> list[dict[str, Any]]:
        """Land and biome polygons for the whole planet (lon/lat), and labels for the large lands and the oceans."""
        import contourpy
        lons = np.arange(-180, 180 + GRID_DEG / 2, GRID_DEG)
        lats = np.arange(-85, 85 + GRID_DEG / 2, GRID_DEG)
        LON, LAT = np.meshgrid(lons, lats)
        h, b = self.field(LON, LAT)
        feats: list[dict[str, Any]] = []
        # the coast: sea level traced through the smooth height field (not a yes/no mask: that gives a staircase)
        land_polys = [g for g in _filled(contourpy, lons, lats, h, 20.0, 1000.0) if _km2(g) >= MIN_ISLAND_KM2]
        land = _polygonal(unary_union(land_polys).simplify(0.06, preserve_topology=True)) if land_polys else Polygon()
        if land.is_empty:
            return feats
        feats.append({"type": "Feature", "geometry": mapping(land), "properties": {"kind": "land"}})
        for bid in sorted(set(np.unique(b)) - {0}):
            polys = _filled(contourpy, lons, lats, _soften((b == bid).astype(float)))
            if not polys:
                continue
            g = _polygonal(unary_union(polys).simplify(0.06, preserve_topology=True).intersection(land))
            if not g.is_empty and g.area > 0.05:
                feats.append({"type": "Feature", "geometry": mapping(g),
                              "properties": {"kind": "biome", "biome": int(bid), "name": BIOME_NAMES[int(bid)],
                                             "color": BIOME_COLOURS[int(bid)]}})
        feats += self._labels(land, LON, LAT, h)
        return feats

    def _labels(self, land, LON, LAT, h) -> list[dict[str, Any]]:
        rng = random.Random(self.seed)
        taken: set[str] = set()

        def name(parts: int | None = None) -> str:
            for _ in range(50):
                syl = rng.choice(SYLLABLES)
                bits = [rng.choice(syl) for _ in range(parts or rng.choice([2, 2, 3]))]
                n = "".join(bits).capitalize()
                if any(a == b_ for a, b_ in zip(bits, bits[1:])):
                    continue  # "Ithith", "Sarsar"
                if 4 <= len(n) <= 11 and n not in taken:
                    taken.add(n)
                    return n
            return n

        out = []
        polys = sorted(getattr(land, "geoms", [land]), key=lambda g: -_km2(g))
        for g in polys[:10]:
            km2 = _km2(g)
            if km2 < 400_000:
                break
            p = polylabel(g, 0.2)
            form = rng.choice(["{}", "{}", "{}ia", "{}a", "The {} Lands"]) if km2 > 2e6 else rng.choice(["{}", "Isle of {}"])
            out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(p.x, 3), round(p.y, 3)]},
                        "properties": {"kind": "label", "label": "land", "name": form.format(name()),
                                       "area_km2": round(km2)}})
        # oceans: the open water furthest from any land, apart from each other
        step = 8  # grid cells (2 degrees)
        sea = h[::step, ::step] < 20
        lon_s, lat_s = LON[::step, ::step], LAT[::step, ::step]
        dist = _sea_distance(sea)
        ring = self._ring_km(lon_s, lat_s)
        score = np.where(sea & (ring > RING_KM) & (np.abs(lat_s) < 70), dist, -1)
        picks: list[tuple[float, float]] = []
        for idx in np.argsort(-score, axis=None):
            r, c = np.unravel_index(idx, score.shape)
            if score[r, c] < 4 or len(picks) >= 5:
                break
            lo, la = float(lon_s[r, c]), float(lat_s[r, c])
            if all(_gc_km(lo, la, a, b_) > 4500 for a, b_ in picks):
                picks.append((lo, la))
                form = "The {} Ocean" if score[r, c] >= 10 else "The {} Sea"
                out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [lo, la]},
                            "properties": {"kind": "label", "label": "ocean", "name": form.format(name())}})
        return out


def _filled(contourpy, lons, lats, grid, lo: float = 0.5, hi: float = 2.0) -> list[Polygon]:
    """Polygons where ``lo`` < ``grid`` < ``hi`` (marching squares, interpolated; holes kept)."""
    gen = contourpy.contour_generator(lons, lats, grid, fill_type=contourpy.FillType.OuterOffset)
    polys = []
    for pts_list, offsets_list in zip(*gen.filled(lo, hi)):
        rings = [pts_list[offsets_list[i]:offsets_list[i + 1]] for i in range(len(offsets_list) - 1)]
        if rings and len(rings[0]) >= 4:
            holes = [r for r in rings[1:] if len(r) >= 4 and _km2(Polygon(r)) >= MIN_LAKE_KM2]  # specks of lake: none
            p = Polygon(rings[0], holes).buffer(0)
            if not p.is_empty:
                polys.extend(getattr(p, "geoms", [p]))
    return polys


def _polygonal(g):
    """Only the areas of a geometry (an intersection can leave lines and points along shared edges)."""
    if g.is_empty or g.geom_type in ("Polygon", "MultiPolygon"):
        return g
    parts = [p for p in getattr(g, "geoms", []) if p.geom_type in ("Polygon", "MultiPolygon")]
    return unary_union(parts) if parts else Polygon()


def _soften(m: np.ndarray) -> np.ndarray:
    """A 3x3 box blur: biome edges from marching squares on a softened mask, not a staircase."""
    p = np.pad(m, 1, mode="edge")
    return sum(p[1 + dy:p.shape[0] - 1 + dy, 1 + dx:p.shape[1] - 1 + dx] for dy in (-1, 0, 1) for dx in (-1, 0, 1)) / 9


def _sea_distance(sea: np.ndarray) -> np.ndarray:
    """Grid steps from each sea cell to the nearest land (a few dozen dilations; wraps east-west)."""
    dist = np.where(sea, np.inf, 0.0)
    frontier = ~sea
    d = 0
    while frontier.any() and d < 40:
        d += 1
        grown = frontier.copy()
        grown[1:] |= frontier[:-1]
        grown[:-1] |= frontier[1:]
        grown |= np.roll(frontier, 1, axis=1) | np.roll(frontier, -1, axis=1)
        new = grown & np.isinf(dist)
        dist[new] = d
        frontier = new
    return np.where(np.isinf(dist), 41, dist)


def _km2(g) -> float:
    c = g.centroid
    return g.area * 111.32 ** 2 * math.cos(math.radians(c.y))


def _gc_km(lon1, lat1, lon2, lat2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * R_KM * math.asin(min(1.0, math.sqrt(a)))


def for_land(land_geojson: dict[str, Any], slug: str) -> OuterWorld | None:
    """The outer world for a region's land layer, or None for a map that is already a planet."""
    geoms = [shape(f["geometry"]).buffer(0) for f in land_geojson.get("features", []) if f.get("geometry")]
    if not geoms:
        return None
    land = unary_union(geoms)
    x0, y0, x1, y1 = land.bounds
    if x1 - x0 > SKIP_SPAN_DEG or y1 - y0 > SKIP_SPAN_DEG * 0.6:
        return None
    return OuterWorld(carto.seed_of("outer", slug), land)


def build(land_geojson: dict[str, Any], slug: str) -> dict[str, Any] | None:
    """``outer.geojson`` for a region (None for a planet map)."""
    ow = for_land(land_geojson, slug)
    if ow is None:
        return None
    return {"type": "FeatureCollection", "features": ow.layers(),
            "outer": {"seed": ow.seed, "region": mapping(ow.region), "threshold": ow.threshold, "boost": ow.boost}}


def ensure_outer(folder: Path, slug: str) -> Path | None:
    """``outer.geojson`` in an atlas folder, made from its land if it isn't there yet (older imports)."""
    out = folder / "outer.geojson"
    if out.exists():
        return out
    land = folder / "land.geojson"
    if not land.exists():
        return None
    fc = build(json.loads(land.read_text(encoding="utf-8")), slug)
    if fc is None:
        return None
    import os
    import threading
    tmp = out.with_name(f"{out.name}.{os.getpid()}.{threading.get_ident()}.part")  # two makers at once: whole files
    tmp.write_text(json.dumps(fc, separators=(",", ":")), encoding="utf-8")
    tmp.replace(out)
    return out


@lru_cache(maxsize=8)
def _loaded(path: str, stamp: int) -> tuple[OuterWorld, list, list]:
    fc = json.loads(Path(path).read_text(encoding="utf-8"))
    meta = fc["outer"]
    ow = OuterWorld(meta["seed"], shape(meta["region"]), meta["threshold"], meta.get("boost", 0.08))
    land, biomes = [], []
    for f in fc["features"]:
        k = f["properties"].get("kind")
        if k in ("land", "biome"):
            g = shape(f["geometry"]).buffer(0)
            for part in getattr(g, "geoms", [g]):  # one shape per part: tiles skip the parts out of frame
                (land if k == "land" else biomes).append((f["properties"], part, part.bounds))
    return ow, land, biomes


def load(folder: Path) -> tuple[OuterWorld, list, list] | None:
    """(the world, land shapes, biome shapes) from ``outer.geojson``, cached per file version; None if there's none."""
    p = folder / "outer.geojson"
    if not p.exists():
        return None
    return _loaded(str(p), p.stat().st_mtime_ns)
