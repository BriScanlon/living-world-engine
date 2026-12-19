"""The rest of the world around a campaign region (#74): a low-detail version of the region's own world.

A region is a few thousand km of land ringed by sea (#60); on the globe it sat alone. This makes the planet round it
with the **same generator** the region came from (``atlas.sample_world.generate`` on the Voronoi mesh: heightmap with
mountain chains, priority-flood water with rivers and lakes, wind-borne rain and rain shadows, Whittaker biomes,
realms, towns, ports and roads), only coarser: cells of ``CELL_KM`` instead of ~20 km, towns ``TOWN_SPACING_KM``
apart. ``AzgaarWorld.layers`` then gives it the same layers and the same fractal coast detail (#62), so on the globe
and on parchment it reads as one map with the region, just drawn with a broader brush.

Round the region the generator's heights are reshaped before water and climate run (``Carve``): the region's whole
map frame is sea (the region draws it; the world round it never reaches in), the sea is kept open off the region's
coast (ragged, so it reads as a coast, not a moat, but never narrower than ``HARD_RING_KM``), opened to the ocean on
some sides, and land is raised across the water on others until enough of it is there for the region to have
neighbours. About ``SEA_SHARE`` of the planet is sea, as on Earth. The map is centred
on the region's longitude, so its seam (the map's edge, where every generated map ends in sea) is on the far side of
the planet.

Nothing here is a graph document: forecasts, travel and the party know nothing of it. It lives in the atlas folder's
``outer/`` (the usual layer files, ``tiles.pmtiles`` for the globe, ``labels.geojson`` with names for the large
lands and the oceans, ``meta.json``), made from the region's land and slug, so the same region always gets the same
world. Building it takes a minute or so, in the background (the parchment warmer, or the first time the atlas or a
tile asks for it).
"""
from __future__ import annotations

import json
import logging
import math
import os
import random
import shutil
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from shapely.geometry import mapping, shape
from shapely.ops import polylabel, unary_union

from atlas import cartography as carto

log = logging.getLogger(__name__)

R_KM = 6371.0
PLANET_KM = (40030.0, 17790.0)  # the map: 360 x 160 degrees at the equator (the poles past 80 degrees stay sea)
CELL_KM = 100.0  # the region's cells are ~20 km: this is the broad brush
TOWN_SPACING_KM = 260.0
PROVINCE_KM2 = 900_000.0
MAX_TOWNS = 700
NOISE_SCALE = 7.0  # terrain noise this much finer than a planet-wide map would have it: a region's scale in km
RIVER_CELLS = 7.0  # flux (cells) that makes a river: the big rivers, as a low-detail map shows them
SIMPLIFY_DEG = 0.02  # ~2 km: far finer than the cells, far lighter than the region's 100 m coast
COAST_POINTS = 120_000  # fractal coast detail for the whole planet (the region alone gets up to 400k)
N_STATES, N_CULTURES = 24, 8
RING_KM = 900.0  # open sea kept off the region's coast (ragged)
HARD_RING_KM = 500.0  # ... and never less than this, whatever the ragged edge does
FRAME_MARGIN_DEG = 1.0  # sea this far beyond the region's own map frame too
SEA_SHARE = 0.70  # of the planet's cells (the generator's "continents" is 0.60: half the planet came out land)
VERSION = 2  # of what ``build`` makes: an older world round a region is made again
NEIGHBOURS_KM = (1600.0, 750.0)  # land raised across the water: (distance, width)
OPEN_KM = 2600.0  # how far the open ocean reaches out on the open sides
NEAR_LAND_SHARE = 0.15  # of the band beyond the region's sea that is land, at least
SKIP_SPAN_DEG = 100  # a map wider than this is a planet already: no world round it
SYLLABLES = [  # foreign tongues: none of the region's own (atlas.sample_world.SYLLABLES)
    ["ul", "ash", "ar", "ion", "eth", "um", "or", "is", "an", "el"],
    ["tla", "xo", "co", "pa", "te", "zin", "ca", "hu", "ma", "li"],
    ["ny", "ost", "gor", "va", "sk", "mir", "do", "ra", "ze", "ka"],
    ["ae", "lun", "sil", "ith", "aer", "on", "il", "en", "dae", "ri"],
    ["kh", "ar", "zan", "dur", "am", "bak", "ash", "ir", "tak", "sar"],
    ["qu", "eo", "ix", "al", "tu", "ve", "ro", "xa", "in", "ce"],
    ["bo", "ng", "ma", "ku", "lo", "wa", "da", "zi", "be", "ny"],
    ["hj", "or", "un", "vik", "ald", "is", "gr", "ey", "sk", "ar"],
]
FILES = ("land", "biomes", "provinces", "rivers", "roads", "burgs", "relief")


def _xyz(lon, lat):
    lo, la = np.radians(np.asarray(lon, dtype=float)), np.radians(np.asarray(lat, dtype=float))
    c = np.cos(la)
    return R_KM * c * np.cos(lo), R_KM * c * np.sin(lo), R_KM * np.sin(la)


class Carve:
    """Reshapes the generated heights round the region: its sea, its open sides, its neighbours."""

    def __init__(self, seed: int, region_land, frame: tuple[float, float, float, float] | None = None):
        import shapely
        self.seed = seed
        self.frame = frame  # the region's map (lon W, lat S, lon E, lat N): it is all the region's
        self.region = region_land.simplify(0.1)
        shapely.prepare(self.region)
        self.box = tuple(self.region.bounds)
        rings = [np.asarray(g.exterior.coords) for g in getattr(self.region, "geoms", [self.region])]
        pts = np.vstack(rings) if rings else np.zeros((0, 2))
        self.coast = pts[:: max(1, len(pts) // 900)]  # the region's coast, sampled
        self.raised = 0.0

    def ring_km(self, lon, lat, ragged: bool = True) -> np.ndarray:
        """Distance (km, roughly) from the region's coast (0 on its land), ragged by noise (unless not ``ragged``)."""
        import shapely
        x0, y0, x1, y1 = self.box
        lon, lat = np.asarray(lon, dtype=float).ravel(), np.asarray(lat, dtype=float).ravel()
        cx = (x0 + x1) / 2
        dl = (lon - cx + 180) % 360 - 180 + cx  # the nearer way round
        coslat = np.cos(np.radians(np.clip(lat, -89, 89)))
        dx = np.maximum(0, np.maximum(x0 - dl, dl - x1)) * 111.32 * coslat
        dy = np.maximum(0, np.maximum(y0 - lat, lat - y1)) * 111.32
        d = np.hypot(dx, dy)  # from the box: a floor for the true distance
        close = np.flatnonzero(d < 3500)
        for a in range(0, len(close), 20000):
            ix = close[a:a + 20000]
            ex = (dl[ix, None] - self.coast[None, :, 0]) * 111.32 * coslat[ix, None]
            ey = (lat[ix, None] - self.coast[None, :, 1]) * 111.32
            d[ix] = np.sqrt((ex * ex + ey * ey).min(axis=1))
        if len(close):
            d[close[shapely.contains_xy(self.region, dl[close], lat[close])]] = 0.0
        if not ragged:
            return d
        x, y, z = _xyz(lon, lat)
        wobble = (carto.value_noise3(x, y, z, self.seed + 5, ((1300, 0.5), (450, 0.32), (150, 0.18))) - 0.5) * 2 * 450
        return d + np.where(d > 0, wobble, 0)

    def __call__(self, lon, lat, h) -> np.ndarray:
        """``adjust_heights`` for the generator: heights 0..100, sea below 20."""
        h = np.asarray(h, dtype=float)
        d = self.ring_km(lon, lat)
        x, y, z = _xyz(lon, lat)
        sides = carto.value_noise3(x, y, z, self.seed + 7, ((2400, 1.0),))
        sea = np.clip(1 - d / RING_KM, 0, 1) ** 1.3  # the region's own sea
        sea = np.where(self.ring_km(lon, lat, ragged=False) < HARD_RING_KM, 1.0, sea)
        if self.frame is not None:
            w, s, e, n = self.frame
            lon_, lat_ = np.asarray(lon, dtype=float).ravel(), np.asarray(lat, dtype=float).ravel()
            cx = (w + e) / 2
            dl = (lon_ - cx + 180) % 360 - 180 + cx
            m = FRAME_MARGIN_DEG
            sea = np.where((dl > w - m) & (dl < e + m) & (lat_ > s - m) & (lat_ < n + m), 1.0, sea)
        sea = np.maximum(sea, 0.55 * np.clip((0.5 - sides) * 4, 0, 1) * np.exp(-(d / OPEN_KM) ** 2))  # open sides
        h = h * (1 - sea) + 6 * sea
        some = 0.35 + 0.65 * np.clip((sides - 0.5) * 4, 0, 1)  # neighbours, mostly on the other sides
        bump = some * np.exp(-((d - NEIGHBOURS_KM[0]) / NEIGHBOURS_KM[1]) ** 2)
        band = (d > RING_KM) & (d < 3200)
        out = h
        for raise_ in (0.0, 6.0, 12.0, 18.0, 26.0, 36.0):
            out = np.clip(h + raise_ * bump, 0, 100)
            if not band.any() or (out[band] >= 20).mean() >= NEAR_LAND_SHARE:
                break
        self.raised = raise_
        return out


def _foreign_names(rng: random.Random, k: int) -> list[str]:
    names: list[str] = []
    while len(names) < k:
        syl = SYLLABLES[len(names) % len(SYLLABLES)]
        bits = [rng.choice(syl) for _ in range(2)]
        n = "".join(bits).capitalize() + rng.choice(["i", "an", "ese", "ar", "ic"])
        if bits[0] != bits[1] and n not in names:
            names.append(n)
    return names


def region_land(land_geojson: dict[str, Any]):
    geoms = [shape(f["geometry"]).buffer(0) for f in land_geojson.get("features", []) if f.get("geometry")]
    return unary_union(geoms) if geoms else None


def generate_world(land_geojson: dict[str, Any], slug: str,
                   frame: tuple[float, float, float, float] | None = None,
                   lands: list[dict[str, Any]] | None = None) -> tuple[dict[str, Any], Carve] | None:
    """The generator's raw world round a region (Azgaar Full JSON shape), or None for a map that is a planet.
    ``frame``: the region's own map (lon W, lat S, lon E, lat N), kept sea. ``lands``: the DM's shaped lands
    (``atlas.shaped``: drawn after the region's sea is carved, never over it); the Carve gets ``shaper`` and
    ``tongues`` (the lands' cultures' syllables)."""
    from atlas.sample_world import generate
    land = region_land(land_geojson)
    if land is None or land.is_empty:
        return None
    x0, y0, x1, y1 = land.bounds
    if x1 - x0 > SKIP_SPAN_DEG or y1 - y0 > SKIP_SPAN_DEG * 0.6:
        return None
    seed = carto.seed_of("outer", slug)
    carve = Carve(seed, land, frame)
    carve.shaper, carve.tongues = None, {}
    heights, rain, world = carve, None, None
    if lands:
        from atlas.shaped import Shaper
        shaper = Shaper(lands, seed, clear=lambda lo, la: carve.ring_km(lo, la, ragged=False))
        carve.shaper = shaper
        heights = lambda lo, la, h: shaper.heights(lo, la, carve(lo, la, h))  # noqa: E731
        rain = shaper.rain

        def world(raw: dict[str, Any]) -> None:
            carve.tongues = shaper.name_world(raw)
    rng = random.Random(seed)
    raw = generate(seed % (2 ** 31), name="The Wider World", region_km=PLANET_KM, cell_km=CELL_KM, mesh="voronoi",
                   centre=((x0 + x1) / 2, 0.0), adjust_heights=heights, adjust_rain=rain, adjust_world=world,
                   syllables=SYLLABLES, land="continents",
                   n_states=N_STATES, n_cultures=N_CULTURES, culture_names=_foreign_names(rng, N_CULTURES),
                   max_towns=MAX_TOWNS, province_km2=PROVINCE_KM2, town_spacing_km=TOWN_SPACING_KM,
                   river_threshold=RIVER_CELLS, edge_falloff=0.0, noise_scale=NOISE_SCALE, sea_share=SEA_SHARE)
    return raw, carve


def _land_labels(carve: Carve) -> list[dict[str, Any]]:
    """The DM's shaped lands' names, each at its heartland."""
    out = []
    for land in (carve.shaper.lands if getattr(carve, "shaper", None) else []):
        lo, la = land.lonlat(*(land.spec.get("label_at") or [0.0, 0.0]))
        out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(lo, 3), round(la, 3)]},
                    "properties": {"kind": "land", "name": land.spec["name"], "shaped": True}})
    return out


def labels(land, seed: int) -> list[dict[str, Any]]:
    """Names for the large lands (at their pole of inaccessibility) and the oceans (the open water furthest from any
    land, kept apart)."""
    import shapely
    rng = random.Random(seed + 1)
    taken: set[str] = set()

    def name() -> str:
        n = ""
        for _ in range(60):
            syl = rng.choice(SYLLABLES)
            bits = [rng.choice(syl) for _ in range(rng.choice([2, 2, 3]))]
            n = "".join(bits).capitalize()
            if any(a == b for a, b in zip(bits, bits[1:])) or not 4 <= len(n) <= 11 or n in taken:
                continue
            taken.add(n)
            return n
        return n

    out = []
    for g in sorted(getattr(land, "geoms", [land]), key=lambda g: -_km2(g))[:10]:
        km2 = _km2(g)
        if km2 < 400_000:
            break
        p = polylabel(g.simplify(0.1), 0.3)
        form = rng.choice(["{}", "{}", "{}ia", "{}a", "The {} Lands"]) if km2 > 2e6 else rng.choice(["{}", "Isle of {}"])
        out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(p.x, 3), round(p.y, 3)]},
                    "properties": {"kind": "land", "name": form.format(name()), "area_km2": round(km2)}})
    lons, lats = np.arange(-179, 180, 2.0), np.arange(-74, 75, 2.0)
    LON, LAT = np.meshgrid(lons, lats)
    sea = ~shapely.contains_xy(land.simplify(0.2), LON, LAT)
    dist = _sea_distance(sea)
    picks: list[tuple[float, float]] = []
    for idx in np.argsort(-np.where(sea, dist, -1), axis=None):
        r, c = np.unravel_index(idx, dist.shape)
        if not sea[r, c] or dist[r, c] < 5 or len(picks) >= 5:
            break
        lo, la = float(LON[r, c]), float(LAT[r, c])
        if all(_gc_km(lo, la, a, b) > 4500 for a, b in picks):
            picks.append((lo, la))
            form = "The {} Ocean" if dist[r, c] >= 9 else "The {} Sea"
            out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [lo, la]},
                        "properties": {"kind": "ocean", "name": form.format(name())}})
    return out


def _sea_distance(sea: np.ndarray) -> np.ndarray:
    """Grid steps from each sea cell to the nearest land (dilations; wraps east-west)."""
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


# --- on disk -------------------------------------------------------------------------------------------------------

def outer_dir(folder: Path) -> Path:
    return folder / "outer"


def build(folder: Path, slug: str) -> Path | None:
    """Make ``outer/`` in an atlas folder from its land. A planet map gets a marker instead (it needs no world)."""
    from atlas.azgaar import AzgaarWorld
    from atlas.vector_tiles import build_tiles
    land_file = folder / "land.geojson"
    if not land_file.exists():
        return None
    from atlas import shaped
    lands = shaped.load(folder)
    lands_stamp = shaped.stamp(lands)  # before making: the file as it is, whatever generation does with it
    made = generate_world(json.loads(land_file.read_text(encoding="utf-8")), slug, region_frame(folder), lands)
    tmp = folder / f"outer.{os.getpid()}.{threading.get_ident()}.part"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    if made is None:
        (tmp / "meta.json").write_text(json.dumps({"none": "planet map", "version": VERSION}), encoding="utf-8")
    else:
        raw, carve = made
        layers = AzgaarWorld(raw, f"{slug}-outer").layers(detail=True, extras=False, coast_points=COAST_POINTS)
        layers["provinces"] = {"type": "FeatureCollection", "features": []}  # not shown: realms are the region's
        land_all = region_land(layers["land"])
        r = 0.6 * CELL_KM / 111.32  # biomes come in whole 100 km cells: round them off, lone cells too (close, open)
        for f in layers["biomes"]["features"]:
            g = shape(f["geometry"]).buffer(r, quad_segs=3).buffer(-2 * r, quad_segs=3).buffer(r, quad_segs=3)
            f["geometry"] = mapping(g.intersection(land_all) if land_all is not None else g)
        layers["biomes"]["features"] = [f for f in layers["biomes"]["features"] if not shape(f["geometry"]).is_empty]
        for name in ("land", "biomes", "rivers"):  # a broad brush needs no 100 m detail: lighter files and tiles
            for f in layers[name]["features"]:
                g = shape(f["geometry"]).simplify(SIMPLIFY_DEG, preserve_topology=True)
                f["geometry"] = mapping(shapely.set_precision(g, 1e-4))
        for name in FILES:
            (tmp / f"{name}.geojson").write_text(json.dumps(layers[name], separators=(",", ":")), encoding="utf-8")
        land = region_land(layers["land"])
        (tmp / "labels.geojson").write_text(json.dumps(
            {"type": "FeatureCollection", "features": (labels(land, carve.seed) if land else [])
             + _land_labels(carve)}), encoding="utf-8")
        n_cells = len(layers["relief"]["features"])
        cell_km = math.sqrt(_km2(land) / max(1, n_cells)) if land is not None and n_cells else CELL_KM
        meta = {"cell_km": round(cell_km, 2), "raised": carve.raised, "version": VERSION, "tiles": build_tiles(tmp)}
        if lands:
            meta["lands"] = lands_stamp
        (tmp / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    out = outer_dir(folder)
    shutil.rmtree(out, ignore_errors=True)
    tmp.replace(out)
    return out


def region_frame(folder: Path) -> tuple[float, float, float, float] | None:
    """The region's own map (lon W, lat S, lon E, lat N) from its source file, if it has one."""
    for name in ("source.full.json", "source.json"):
        p = folder / name
        if p.exists():
            try:
                mc = json.loads(p.read_text(encoding="utf-8")).get("mapCoordinates") or {}
                return float(mc["lonW"]), float(mc["latS"]), float(mc["lonE"]), float(mc["latN"])
            except (ValueError, KeyError, TypeError):
                return None
    return None


def made(folder: Path) -> bool:
    """Whether this folder's world round the region is built, and by the current ``VERSION``."""
    p = outer_dir(folder) / "meta.json"
    if not p.exists():
        return False
    try:
        meta = json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return False
    if meta.get("none"):
        return meta.get("version", 1) >= VERSION
    from atlas import shaped
    return meta.get("version", 1) >= VERSION and meta.get("lands") == shaped.stamp(shaped.load(folder))


_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def ensure(folder: Path, slug: str, *, wait: bool = True) -> dict[str, Any] | None:
    """The outer world's ``meta`` (with ``dir``) when it's ready; otherwise make it (``wait``) or start making it in
    the background and return None. None too for a planet map."""
    if made(folder):
        return ready(folder)
    from config import get_settings
    if not get_settings().atlas_outer_world:
        return None
    with _locks_guard:
        lock = _locks.setdefault(str(folder), threading.Lock())
    if not wait:
        if not lock.locked():
            def run() -> None:
                try:
                    ensure(folder, slug, wait=True)
                    from atlas import blockrun
                    blockrun.start(folder, slug)  # then its detail, block by block (#128)
                except Exception:  # noqa: BLE001 - the atlas works without it
                    log.exception("Making the world round %s failed", slug)

            threading.Thread(target=run, name=f"outer-{slug}", daemon=True).start()
        return None
    with lock:
        if not made(folder):
            t0 = time.monotonic()
            build(folder, slug)
            log.info("The world round %s made in %.0f s", slug, time.monotonic() - t0)
            from atlas import blockrun
            blockrun.start(folder, slug)  # its detail next, whoever asked for it (the warmer waits here too)
    return ready(folder)


def pending(folder: Path) -> bool:
    """Whether a world round this region is still to come (switched on, not made yet): tiles drawn now are
    provisional."""
    from config import get_settings
    return get_settings().atlas_outer_world and not made(folder)


def ready(folder: Path) -> dict[str, Any] | None:
    """``meta`` (plus ``dir``) if the outer world is built and is a world (not the planet-map marker)."""
    p = outer_dir(folder) / "meta.json"
    if not made(folder):
        return None  # not there, or an older one being made again: tiles drawn now aren't kept
    meta = json.loads(p.read_text(encoding="utf-8"))
    if meta.get("none"):
        return None
    return {**meta, "dir": outer_dir(folder)}
