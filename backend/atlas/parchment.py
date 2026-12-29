"""Parchment tiles for the DM atlas (epic #58, phase 4c #57): the party map's drawn look, as Web Mercator raster
tiles the globe lays over its own layers.

Each tile is drawn by :func:`atlas.party_map.draw_world` (coast, ripples, washes, borders, terrain symbols, rivers,
roads, bridges, cliffs) plus settlement symbols, with everything that could differ between neighbouring tiles held
fixed: the cell size is set per zoom, nothing is wobbled or thinned, and each tile draws a margin around itself and
keeps only the symbols whose foot falls in its own square plus a band both neighbours draw alike. Lettering stays
with the atlas (MapLibre places it, with its own collisions). Tiles are cached under the atlas folder; a re-import
clears them.

Tiles are drawn the first time they are asked for (about a second each), and also ahead of time:
:func:`warm_in_background` draws every tile over land up to ``parchment_warm_zoom`` in one background thread per look (the
Parchment look after an import and at start-up; either look when a world's tiles in it are first asked for), so the regional zooms are ready before anyone
zooms in. It steps aside while a viewer's own tiles are drawing.
"""
from __future__ import annotations

import io
import json
import logging
import math
import os
import shutil
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw
import shapely
from shapely.geometry import box, shape

from atlas import cartography as carto
from atlas import emblems
from atlas.service import atlas_path

log = logging.getLogger(__name__)

TILE = 512  # pixels served per tile (shown as 256 css px: crisp on high-density screens)
RENDER = 2  # drawn at twice that, then scaled down: anti-aliasing
SS = 4.0  # line and symbol scale while drawing (= the party map's look at the size shown)
OUTER_WARM_ZOOM = 6     # the world round the region is drawn ahead up to this zoom (views zoomed out)
OUTER_WARM_TILES = 3000  # at most this many of its tiles, whole zooms only
MIN_ZOOM, MAX_ZOOM = 3, 15  # down to street level, where town plans are drawn over the tiles
# The globe asks for tiles about a zoom above the one it shows (high-density screens, the globe's curve), so tile
# zooms here run one ahead of the atlas's label zooms.
TOWN_SYMBOLS_FROM = 8  # towns drawn from this tile zoom (about zoom 7 on the globe, with their names); capitals always
BRIDGES_FROM = TOWN_SYMBOLS_FROM  # bridges and fords from this tile zoom: further out they crowded the land
BRIDGES_REDRAWN = "bridges-from-8"  # marker in a world's tile cache: its tiles below BRIDGES_FROM were redrawn
VILLAGES_FROM = 10  # villages (a small symbol) and hamlets (a dot) from this tile zoom (about zoom 9 on the globe, #72)
PLANS_FROM = 12  # a town with its plan on the globe (atlas/townmap.py) from this tile zoom: no woods on its streets,
PLAN_CLEAR_M = 120  # nor this far round them, and no town symbol (the globe draws its plan from zoom 11)
# bump when the drawing changes: older cached tiles are left behind. The world's blocks' version is part of it (#132):
# blocks made again by a newer generator draw differently
VERSION = "v15"
from atlas.blockgen import BLOCK_VERSION as _BLOCK_VERSION  # noqa: E402
VERSION = f"{VERSION}-b{_BLOCK_VERSION}"


STRONGHOLD_EMBLEM = {"castle": "castle", "keep": "castle", "fort": "castle", "tower": "tower", "watchtower": "tower"}
VILLAGE_K = 0.6  # villages' symbol scale (towns are 0.8, capitals 1)


def terrain_density(z: int) -> float:
    """Fewer terrain symbols far out, the full density from tile zoom 9 (about zoom 8 on the globe)."""
    return min(1.0, max(0.3, 0.3 + 0.175 * (z - 5)))


class MercatorTile:
    """Web Mercator pixels of one tile drawn with a margin: (0, 0) is the margin's top-left corner."""

    def __init__(self, z: int, x: int, y: int, size: int, margin: int):
        self.world = size * (2 ** z)
        self.ox, self.oy = x * size - margin, y * size - margin
        self.size, self.margin = size, margin
        lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + 0.5) / 2 ** z))))
        self._km_px = 40075.016 * math.cos(math.radians(lat)) / self.world

    def arr(self, a: np.ndarray) -> np.ndarray:
        lat = np.clip(a[:, 1], -85.0, 85.0)
        wx = (a[:, 0] + 180.0) / 360.0 * self.world
        wy = (1 - np.arcsinh(np.tan(np.radians(lat))) / math.pi) / 2 * self.world
        return np.column_stack([wx - self.ox, wy - self.oy])

    def __call__(self, lon: float, lat: float) -> tuple[float, float]:
        x, y = self.arr(np.array([[lon, lat]], dtype=float))[0]
        return float(x), float(y)

    def inverse(self, px: float, py: float) -> tuple[float, float]:
        wx, wy = px + self.ox, py + self.oy
        lon = wx / self.world * 360 - 180
        lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * wy / self.world))))
        return lon, lat

    def km_per_px(self) -> float:
        return self._km_px


def _layer(slug: str, name: str) -> list[dict[str, Any]]:
    p = atlas_path(slug) / f"{name}.geojson"
    return json.loads(p.read_text(encoding="utf-8")).get("features", []) if p.exists() else []


def _plans(slug: str) -> list[tuple[str, Any]]:
    """The towns with a plan on the globe: (town uid, the ground it covers in lon/lat)."""
    folder = atlas_path(slug) / "towns"
    files = sorted(folder.glob("*.geojson")) if folder.exists() else []
    return _plans_of(tuple((str(f), f.stat().st_mtime_ns) for f in files))


@lru_cache(maxsize=16)
def _plans_of(files: tuple[tuple[str, int], ...]) -> list[tuple[str, Any]]:
    from shapely.ops import unary_union
    out = []
    for path, _ in files:
        fc = json.loads(Path(path).read_text(encoding="utf-8"))
        feats = fc.get("features", [])
        # its districts cover the town (a plan without them: its buildings); mended, as plan shapes can touch themselves
        layers = ("districts", "walls") if any(f["properties"].get("layer") == "districts" for f in feats) else \
            ("buildings", "squares", "walls")
        parts = [shapely.make_valid(shape(f["geometry"])) for f in feats if f["properties"].get("layer") in layers]
        if parts:
            lat = (fc.get("properties") or {}).get("anchor", [0, 0])[1]
            out.append((Path(path).stem, unary_union(parts).buffer(PLAN_CLEAR_M / (111_320 * math.cos(math.radians(lat))))))
    return out


def forget_plan_tiles(slug: str, bounds: tuple[float, float, float, float]) -> int:
    """Drop the cached tiles a town plan covers (every look, from PLANS_FROM): they are drawn again round it."""
    return forget_tiles(slug, bounds, PLANS_FROM)


def forget_tiles(slug: str, bounds: tuple[float, float, float, float], from_zoom: int = 0) -> int:
    """Drop the cached tiles round ``bounds`` (lon/lat), every look, from ``from_zoom``: they are drawn again."""
    gone = 0
    for z in range(from_zoom, MAX_ZOOM + 1):
        n = 2 ** z
        tx = lambda lon: int((lon + 180) / 360 * n)  # noqa: E731
        ty = lambda lat: int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)  # noqa: E731
        for style_dir in (cache_dir(slug) / VERSION).glob("*"):
            for x in range(tx(bounds[0]) - 1, tx(bounds[2]) + 2):
                for y in range(ty(bounds[3]) - 1, ty(bounds[1]) + 2):
                    f = style_dir / str(z) / str(x) / f"{y}.webp"
                    if f.exists():
                        f.unlink()
                        gone += 1
    return gone


@lru_cache(maxsize=16)
def _region(slug: str, stamp: float) -> dict[str, Any]:
    """What every tile of a world shares: its box, cell size (km), provinces and settlements."""
    from shapely.ops import unary_union
    land = unary_union([shape(f["geometry"]).buffer(0) for f in _layer(slug, "land")])
    relief = _layer(slug, "relief")
    kmf = carto.KmFrame((land.bounds[1] + land.bounds[3]) / 2) if not land.is_empty else carto.KmFrame(0)
    cell_km = math.sqrt(kmf.to_km(land).area / max(1, len(relief))) if relief and not land.is_empty else 20.0
    minx, miny, maxx, maxy = land.bounds if not land.is_empty else (0, 0, 0, 0)
    pad = 2.0
    provinces = {f["properties"].get("pid"): shape(f["geometry"]) for f in _layer(slug, "provinces")}
    added = _layer(slug, "added")
    gone = {f["properties"].get("uid") for f in added if f["properties"].get("gone")}  # ended in canon (atlas.added)
    burgs = [(f["geometry"]["coordinates"], f["properties"]) for f in _layer(slug, "burgs")
             if f["properties"].get("uid") not in gone]
    from atlas.villages import ensure_villages
    ensure_villages(atlas_path(slug), slug)  # older atlases: made from their layers the first time
    villages = [(f["geometry"]["coordinates"], f["properties"].get("kind")) for f in _layer(slug, "villages")]
    # the DM's own towns, villages and castles (atlas.added): towns are drawn with the import's, the rest as their kind
    for f in added:
        c, p = f["geometry"]["coordinates"], f["properties"]
        if p.get("gone"):
            continue
        if p.get("kind") in ("town", "city", "capital"):
            burgs.append((c, {**p, "added": True}))
        else:
            villages.append((c, p.get("kind")))
    return {"bbox": (minx - pad, miny - pad, maxx + pad, maxy + pad), "cell_km": cell_km, "provinces": provinces,
            "burgs": burgs, "villages": villages}


def _outer_burgs(folder: Path) -> list[dict[str, Any]]:
    from atlas.party_map import _features
    return _features(folder, "burgs")


def _block_villages(folder: Path) -> list[dict[str, Any]]:
    from atlas.party_map import _features
    return _features(folder, "villages")


def cache_dir(slug: str) -> Path:
    return atlas_path(slug) / "parchment"


_drawing: dict[Path, dict[str, Any]] = {}  # tile file -> {"done": Event, "data"}: the drawing under way
_drawing_lock = threading.Lock()
DRAW_WAIT_S = 120
_asked = 0  # viewers' tiles being drawn right now: the warmer waits for them
_asked_lock = threading.Lock()


def tile_file(slug: str, z: int, x: int, y: int, style: str) -> Path:
    return cache_dir(slug) / VERSION / style / str(z) / str(x) / f"{y}.webp"


def render_tile(slug: str, z: int, x: int, y: int, style: str = "colour", *, background: bool = False) -> bytes:
    """One parchment tile as WebP (transparent outside the world's region), cached on disk. ``background`` is the
    warmer drawing ahead; otherwise a viewer is waiting, and the warmer pauses until this one is done."""
    from atlas.party_map import STYLES
    style = style if style in STYLES else "colour"
    out = tile_file(slug, z, x, y, style)
    if out.exists():
        return out.read_bytes()
    global _asked
    with _drawing_lock:  # one drawing of a tile at a time: the map asks for a tile twice, or a viewer and the warmer
        mine = _drawing.get(out)
        first = mine is None
        if first:
            mine = _drawing[out] = {"done": threading.Event(), "data": None}
    if not first:
        mine["done"].wait(DRAW_WAIT_S)
        if mine["data"] is not None:
            return mine["data"]
        if out.exists():
            return out.read_bytes()
    if not background:
        with _asked_lock:
            _asked += 1
    try:
        data, final = _drawn(slug, z, x, y, style)
        if first:
            mine["data"] = data
    finally:
        if not background:
            with _asked_lock:
                _asked -= 1
        if first:
            mine["done"].set()
            with _drawing_lock:
                _drawing.pop(out, None)
    if not final:  # drawn before the world round the region was ready: shown, not kept
        return data
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(f"{out.name}.{os.getpid()}.{threading.get_ident()}.part")
    part.write_bytes(data)
    os.replace(part, out)  # whole files only: the warmer and a viewer may draw the same tile at once
    return data


_pool = None
_pool_lock = threading.Lock()


def _workers():
    """The processes that draw tiles side by side (a tile is pure Python drawing: threads would take turns), started
    on first use; None when ``parchment_workers`` is 0."""
    global _pool
    from config import get_settings
    n = get_settings().parchment_workers
    if n <= 0:
        return None
    with _pool_lock:
        if _pool is None:
            import multiprocessing
            from concurrent.futures import ProcessPoolExecutor
            # spawned, not forked: the server's threads and open connections stay behind
            _pool = ProcessPoolExecutor(max_workers=n, mp_context=multiprocessing.get_context("spawn"))
        return _pool


def _drawn(slug: str, z: int, x: int, y: int, style: str) -> tuple[bytes, bool]:
    """Draw a tile in a worker process (in this thread without workers, or if the pool has failed)."""
    global _pool
    pool = _workers()
    if pool is None:
        return _draw(slug, z, x, y, style)
    from atlas import outer as outer_mod
    outer_mod.ensure(atlas_path(slug), slug, wait=False)  # the world round the region is started here, not there
    try:
        return pool.submit(_draw, slug, z, x, y, style, False).result()
    except Exception as e:  # noqa: BLE001 - a broken pool (a worker killed): start a new one next time
        from concurrent.futures.process import BrokenProcessPool
        if not isinstance(e, BrokenProcessPool):
            raise
        log.warning("Parchment tile workers stopped; drawing here and starting new ones")
        with _pool_lock:
            _pool = None
        return _draw(slug, z, x, y, style)


def _draw(slug: str, z: int, x: int, y: int, style: str, start_outer: bool = True) -> tuple[bytes, bool]:
    """(the tile, whether it is final): not final while the world round the region (#74) is still being made.
    ``start_outer``: start making that world if it isn't there (a worker process only looks)."""
    from atlas.party_map import STYLES, draw_world
    land_file = atlas_path(slug) / "land.geojson"
    added_file = atlas_path(slug) / "added.geojson"
    reg = _region(slug, (land_file.stat().st_mtime if land_file.exists() else 0.0)
                  + (added_file.stat().st_mtime if added_file.exists() else 0.0))
    T = TILE * RENDER
    probe = MercatorTile(z, x, y, T, 0)
    lon0, lat1 = probe.inverse(0, 0)
    lon1, lat0 = probe.inverse(T, T)
    bx0, by0, bx1, by1 = reg["bbox"]
    from atlas import outer as outer_mod
    ow = outer_mod.ensure(atlas_path(slug), slug, wait=False) if start_outer else \
        outer_mod.ready(atlas_path(slug))  # starts making it if it isn't there
    final = not outer_mod.pending(atlas_path(slug))
    off_region = lon1 < bx0 or lon0 > bx1 or lat1 < by0 or lat0 > by1
    if z < MIN_ZOOM or z > MAX_ZOOM or (off_region and ow is None):
        data = _blank()
    else:
        # one cell size for every tile of a zoom (at the region's middle latitude): from each tile's own latitude it
        # changed from row to row, and tiles above and below each other scattered different symbols (a seam)
        mid_lat = (reg["bbox"][1] + reg["bbox"][3]) / 2
        cell_px = reg["cell_km"] / (40075.016 * math.cos(math.radians(mid_lat)) / probe.world)
        margin = int(min(700, max(160, 3 * 0.8 * cell_px if STYLES[style]["washes"] else 0)))
        proj = MercatorTile(z, x, y, T, margin)
        W = H = T + 2 * margin
        band = int(60 * SS)
        outer_burgs = [(f["geometry"]["coordinates"], f["properties"]) for f in _outer_burgs(ow["dir"])] if ow else []
        bk = {"made": [], "cut": None, "pending": False}
        if ow:  # the world's detailed blocks under this tile and its margin (#132), a cell or so beyond
            from atlas import blockrun
            (cx0, cy1), (cx1, cy0) = proj.inverse(0, 0), proj.inverse(W, H)
            bk = blockrun.blocks_at(atlas_path(slug), (cx0 - 1, cy0 - 1, cx1 + 1, cy1 + 1))
            final = final and not bk["pending"]  # a block still to come: shown from the coarse world, not kept
        block_villages = []
        if bk["made"]:
            if bk["cut"] is not None and outer_burgs:
                import shapely
                inside = shapely.contains_xy(bk["cut"], [c[0] for c, _ in outer_burgs], [c[1] for c, _ in outer_burgs])
                outer_burgs = [b for b, cut in zip(outer_burgs, inside) if not cut]
            for d, _, _ in bk["made"]:
                outer_burgs += [(f["geometry"]["coordinates"], f["properties"]) for f in _outer_burgs(d)]
                if z >= VILLAGES_FROM:
                    block_villages += [(f["geometry"]["coordinates"], f["properties"].get("kind"))
                                       for f in _block_villages(d)]
        towns = [(c, p) for c, p in reg["burgs"] + outer_burgs if p.get("capital") or z >= TOWN_SYMBOLS_FROM]
        avoid, avoid_shapes = [], []
        if z >= PLANS_FROM:  # the globe draws these towns' own plans: clear ground for them, and no symbol
            tile_box = box(lon0, lat0, lon1, lat1)
            planned = set()
            for uid, ground in _plans(slug):
                if ground.intersects(tile_box):
                    planned.add(uid)
                    for poly in getattr(ground, "geoms", [ground]):
                        avoid_shapes.append([proj(*pt) for pt in poly.exterior.coords])
            towns = [(c, p) for c, p in towns if p.get("uid") not in planned]
        marks = []
        for c, p in towns:
            px_, py_ = proj(c[0], c[1])
            if -band <= px_ - margin <= T + band and -band <= py_ - margin <= T + band:
                emblem = "castle" if p.get("capital") else "town"
                k = 1.0 if p.get("capital") else 0.8
                half = emblems.SIZE[emblem] * SS * k * 0.5
                avoid.append((px_ - half * 1.3, py_ - half * 1.4, px_ + half * 1.3, py_ + half * 1.2))
                marks.append((emblem, px_, py_, k, p.get("port")))
        dots = []
        if z >= VILLAGES_FROM:
            for c, kind in reg["villages"] + block_villages:
                px_, py_ = proj(c[0], c[1])
                if -band <= px_ - margin <= T + band and -band <= py_ - margin <= T + band:
                    if kind in STRONGHOLD_EMBLEM:  # the DM's castles and towers (atlas.added)
                        emblem = STRONGHOLD_EMBLEM[kind]
                        half = emblems.SIZE.get(emblem, 20) * SS * VILLAGE_K * 0.5
                        avoid.append((px_ - half * 1.2, py_ - half * 1.3, px_ + half * 1.2, py_ + half * 1.1))
                        marks.append((emblem, px_, py_, VILLAGE_K, False))
                    elif kind == "village":
                        half = emblems.SIZE["village"] * SS * VILLAGE_K * 0.5
                        avoid.append((px_ - half * 1.2, py_ - half * 1.3, px_ + half * 1.2, py_ + half * 1.1))
                        marks.append(("village", px_, py_, VILLAGE_K, False))
                    else:
                        r = 2.2 * SS
                        avoid.append((px_ - r * 2, py_ - r * 2, px_ + r * 2, py_ + r * 2))
                        dots.append((px_, py_, r))
        img, *_ = draw_world(proj, W, H, slug, STYLES[style], carto.seed_of(slug), SS,
                             provinces=reg["provinces"], avoid_boxes=avoid, avoid_shapes=avoid_shapes,
                             cell_px=cell_px, budget=10 ** 7,
                             wobble=False, keep=(margin - band, margin - band, margin + T + band, margin + T + band),
                             density=terrain_density(z), bridges=z >= BRIDGES_FROM,
                             outer={"dir": ow["dir"], "cell_km_deg": ow["cell_km"] / 111.32,
                                    "cell_px": ow["cell_km"] / (40075.016 * math.cos(math.radians(mid_lat)) / probe.world),
                                    "cut": bk["cut"],
                                    "blocks": [{"dir": d, "cell_km_deg": ckm / 111.32,
                                                "cell_px": ckm / (40075.016 * math.cos(math.radians(mid_lat))
                                                                  / probe.world)} for d, _, ckm in bk["made"]]}
                             if ow else None)
        d = ImageDraw.Draw(img, "RGBA")
        for px_, py_, r in dots:
            d.ellipse([px_ - r, py_ - r, px_ + r, py_ + r], fill=emblems.INK)
        for emblem, px_, py_, k, port in marks:
            emblems.draw(d, emblem, px_, py_, SS * k)
            if port:
                emblems.draw(d, "anchor", px_ + emblems.SIZE[emblem] * SS * k * 0.5 + 8 * SS * k, py_, SS * k)
        tile = img.crop((margin, margin, margin + T, margin + T))
        tile.putalpha(255)  # opaque: a few symbols write their own alpha
        if ow is None:  # no world round the region (a planet map): outside it transparent, so the globe's sea shows
            alpha = Image.new("L", (T, T), 0)
            rx0, ry1 = proj(bx0, by0)
            rx1, ry0 = proj(bx1, by1)
            ImageDraw.Draw(alpha).rectangle((rx0 - margin, ry0 - margin, rx1 - margin, ry1 - margin), fill=255)
            tile.putalpha(alpha)
        tile = tile.resize((TILE, TILE), Image.LANCZOS)
        buf = io.BytesIO()
        tile.save(buf, "WEBP", quality=86, method=4)
        data = buf.getvalue()
    return data, final


@lru_cache(maxsize=1)
def _blank() -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (TILE, TILE), (0, 0, 0, 0)).save(buf, "WEBP", lossless=True)
    return buf.getvalue()


# --- drawing ahead -------------------------------------------------------------------------------------------------

_warming: dict[str, dict[str, Any]] = {}  # atlas folder + version + look -> {"running", "done", "total", "finished"}
_warm_lock = threading.Lock()


@lru_cache(maxsize=16)
def _land(slug: str, stamp: float):
    """The world's land, simplified for quick tests of which tiles touch it: (prepared geometry, bounds)."""
    from shapely.ops import unary_union
    from shapely.prepared import prep
    g = unary_union([shape(f["geometry"]).buffer(0) for f in _layer(slug, "land")]).simplify(0.05)
    return (prep(g), g.bounds) if not g.is_empty else (None, None)


@lru_cache(maxsize=8)
def _outer_land(folder: str, stamp: float):
    """The land of the world round the region (``outer/land.geojson``), as :func:`_land`, copied a turn of the globe
    either way (its longitudes may run past 180)."""
    from shapely import affinity
    from shapely.ops import unary_union
    from shapely.prepared import prep
    feats = json.loads((Path(folder) / "outer" / "land.geojson").read_text(encoding="utf-8"))["features"]
    g = unary_union([shape(f["geometry"]).buffer(0) for f in feats]).simplify(0.1)
    if g.is_empty:
        return None, None
    g = unary_union([affinity.translate(g, xoff=d) for d in (-360.0, 0.0, 360.0)])
    return prep(g), (-180.0, max(-85.0, g.bounds[1]), 180.0, min(85.0, g.bounds[3]))


def tiles_over_land(slug: str, z: int, outer: bool = False) -> list[tuple[int, int]]:
    """The tiles at zoom ``z`` with land on them (or within a quarter tile), nearest the land's middle first;
    ``outer``: the land of the world round the region instead (what a view zoomed out shows)."""
    land_file = atlas_path(slug) / ("outer/land.geojson" if outer else "land.geojson")
    if not land_file.exists() or z < MIN_ZOOM or z > MAX_ZOOM:
        return []
    land, bounds = (_outer_land(str(atlas_path(slug)), land_file.stat().st_mtime) if outer
                    else _land(slug, land_file.stat().st_mtime))
    if land is None:
        return []
    probe = MercatorTile(z, 0, 0, 1, 0)
    (ax, ay), (bx, by) = probe(bounds[0], bounds[3]), probe(bounds[2], bounds[1])
    out = []
    for tx in range(max(0, int(ax) - 1), min(2 ** z, int(bx) + 2)):
        for ty in range(max(0, int(ay) - 1), min(2 ** z, int(by) + 2)):
            w, n = probe.inverse(tx - 0.25, ty - 0.25)
            e, s = probe.inverse(tx + 1.25, ty + 1.25)
            if land.intersects(box(w, s, e, n)):
                out.append((tx, ty))
    mx, my = (ax + bx) / 2, (ay + by) / 2
    return sorted(out, key=lambda c: (c[0] + 0.5 - mx) ** 2 + (c[1] + 0.5 - my) ** 2)


def warm_plan(slug: str, max_zoom: int, cap: int) -> list[tuple[int, int, int]]:
    """The tiles (z, x, y) to draw ahead, in order: zoom by zoom (the far views first), at most ``cap``, whole
    zooms only."""
    plan: list[tuple[int, int, int]] = []
    for z in range(MIN_ZOOM, min(max_zoom, MAX_ZOOM) + 1):
        tiles = tiles_over_land(slug, z)
        if len(plan) + len(tiles) > cap:
            break  # half a zoom drawn ahead helps nobody: the view would still wait
        plan += [(z, x, y) for x, y in tiles]
    # then the world round the region, for the views zoomed out (each such tile took 3-8 s when first looked at)
    seen = set(plan)
    for z in range(MIN_ZOOM, min(OUTER_WARM_ZOOM, MAX_ZOOM) + 1):
        more = [(z, x, y) for x, y in tiles_over_land(slug, z, outer=True) if (z, x, y) not in seen]
        if len(plan) + len(more) > cap + OUTER_WARM_TILES:
            break
        plan += more
        seen.update(more)
    return plan


def warm(slug: str, max_zoom: int, cap: int, style: str = "colour", *, status: dict[str, Any] | None = None) -> int:
    """Draw ahead, in one look, every tile of :func:`warm_plan` not yet cached; returns how many were drawn."""
    status = status if status is not None else {}
    for d in cache_dir(slug).glob("*"):
        if d.is_dir() and d.name != VERSION:
            shutil.rmtree(d, ignore_errors=True)  # older drawings: nobody asks for them any more
    _forget_far_bridges(slug)
    from atlas import outer as outer_mod
    outer_mod.ensure(atlas_path(slug), slug, wait=True)  # the world round the region first: every tile draws it
    plan = warm_plan(slug, max_zoom, cap)
    status.update(total=len(plan), done=0)
    drawn = 0
    for z, x, y in plan:
        if not tile_file(slug, z, x, y, style).exists():
            while _asked:
                time.sleep(0.05)
            if not (atlas_path(slug) / "land.geojson").exists():
                break  # the world went away
            render_tile(slug, z, x, y, style, background=True)
            drawn += 1
        status["done"] += 1
    return drawn


def _forget_far_bridges(slug: str) -> None:
    """Once per world: drop its tiles below BRIDGES_FROM, drawn with bridges before they were left out there (the rest
    are unchanged, so VERSION stays and they are kept)."""
    d = cache_dir(slug) / VERSION
    mark = d / BRIDGES_REDRAWN
    if mark.exists() or not d.exists():
        return
    for look in d.iterdir():
        if look.is_dir():
            for z in range(MIN_ZOOM, BRIDGES_FROM):
                shutil.rmtree(look / str(z), ignore_errors=True)
    mark.write_text("tiles below zoom %d redrawn without bridges\n" % BRIDGES_FROM, encoding="utf-8")


def _key(slug: str, style: str) -> str:
    return f"{atlas_path(slug)}|{VERSION}|{style}"


def _claim(slug: str, style: str) -> dict[str, Any] | None:
    """The status to fill in for drawing ``slug`` ahead in ``style``, or None: turned off (``parchment_warm_zoom``
    below 3), no such world, or already running or done for this drawing."""
    from atlas.party_map import STYLES
    from config import get_settings
    if style not in STYLES or get_settings().parchment_warm_zoom < MIN_ZOOM \
            or not (atlas_path(slug) / "land.geojson").exists():
        return None
    with _warm_lock:
        st = _warming.get(_key(slug, style))
        if st and (st["running"] or st["finished"]):
            return None
        st = _warming[_key(slug, style)] = {"running": True, "finished": False, "done": 0, "total": 0}
        return st


def _run_warm(slug: str, style: str, st: dict[str, Any]) -> None:
    from config import get_settings
    s = get_settings()
    t0 = time.monotonic()
    try:
        n = warm(slug, s.parchment_warm_zoom, s.parchment_warm_tiles, style, status=st)
        log.info("Parchment (%s) tiles for %s drawn ahead: %s new, %s in all, %.0f s", style, slug, n,
                 st["total"], time.monotonic() - t0)
        st["finished"] = True
    except Exception:  # noqa: BLE001 - tiles are still drawn when asked for
        log.exception("Drawing parchment (%s) tiles ahead for %s failed", style, slug)
    finally:
        st["running"] = False


def warm_in_background(slug: str, style: str = "colour") -> bool:
    """Start drawing ``slug``'s tiles ahead in one look, in a background thread, unless that is turned off,
    already running, or done for this drawing. Returns whether it started. Start-up draws every world's ``colour``
    (:func:`warm_all`); ink is drawn ahead once an ink tile is asked for."""
    st = _claim(slug, style)
    if st is None:
        return False
    threading.Thread(target=_run_warm, args=(slug, style, st), name=f"parchment-warm-{slug}-{style}",
                     daemon=True).start()
    return True


def warm_all(first: list[str] | None = None, style: str = "colour") -> list[str]:
    """Draw every world on disk ahead (every user's, as the world blocks are), one after another in one thread,
    ``first`` ones first; a world whose drawing is already running or done is left alone. Returns the slugs."""
    from atlas.service import atlas_root
    root = atlas_root()
    if not root.exists():
        return []
    slugs = sorted(p.name for p in root.iterdir() if p.is_dir() and (p / "land.geojson").exists())
    slugs = [x for x in (first or []) if x in slugs] + [x for x in slugs if x not in (first or [])]
    for slug in slugs:  # every world's far tiles at once, not when its turn to be drawn comes
        try:
            _forget_far_bridges(slug)
        except OSError:
            log.exception("Could not clear %s's far tiles", slug)
    jobs = [(slug, st) for slug in slugs if (st := _claim(slug, style)) is not None]
    if not jobs:
        return []

    def run() -> None:
        for slug, st in jobs:
            _run_warm(slug, style, st)
    threading.Thread(target=run, name="parchment-warm-all", daemon=True).start()
    return [slug for slug, _ in jobs]


def forget_warm(slug: str) -> None:
    """A re-import: the next :func:`warm_in_background` starts over."""
    with _warm_lock:
        for k in [k for k in _warming if k.startswith(f"{atlas_path(slug)}|")]:
            _warming.pop(k)


def warm_status(slug: str) -> dict[str, dict[str, Any]]:
    """How far drawing ahead has got, per look started: ``{look: {running, done, total}}``."""
    pre = f"{atlas_path(slug)}|{VERSION}|"
    return {k[len(pre):]: {f: st[f] for f in ("running", "done", "total")}
            for k, st in list(_warming.items()) if k.startswith(pre)}
