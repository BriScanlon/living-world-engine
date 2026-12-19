"""The whole world at the region's detail, built in blocks (epic #128). Phase 1 (#129): the frame blocks follow.

The world round a region (``atlas/outer.py``) is generated in one piece at a broad brush (~100 km cells). At the
region's own detail (~20 km cells) one piece is out of reach: generation is linear, but turning cells into map
layers runs shape operations against planet-wide shapes and grows about with the square of the cells. So the
planet is detailed **in blocks** of about ``BLOCK_KM``, each made on its own and written to disk.

Blocks must agree where they meet, so they all follow one **frame**: the coarse pass itself (the same
``outer.generate_world`` the outer world is drawn from, same seed, so the same planet). It keeps what has to be
planet-wide: per cell its position, height, biome, realm, culture, flux and rain; the big rivers as lines with their
discharge; the trunk roads and sea lanes; the realms and their capitals; and the block grid, each block marked as
holding land, sea only, or part of the region's own map (which the region draws: no block detail goes there).

The grid is equal-area: rows of ``BLOCK_KM`` in latitude, each row cut into as many columns as fit its length at
its middle latitude, from the map's west edge (the region's longitude less 180 degrees, so the seam is on the far
side of the planet, as for the outer world). Block ids are ``"<column>_<row>"``.

The frame is saved beside the outer world (``outer/frame.npz`` + ``outer/frame.json``, written whole) and made on
demand (``ensure_frame``): it needs no rebuild of the outer world, only the coarse generation (~30 s).
"""
from __future__ import annotations

import json
import math
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

FRAME_VERSION = 1  # of what ``build_frame`` writes: an older frame is made again
BLOCK_KM = 2000.0  # a block's side, about: a few times the region's cells across, like a region's map
LAT_MAX = 80.0  # the planet map's edge (``outer.PLANET_KM``: 160 degrees tall); past it is sea
KM_PER_DEG = 111.32
LAND_H = 20  # the generator's sea level
BIG_RIVER_SHARE = 0.25  # rivers kept in the frame: the biggest quarter by discharge (and every river that's long)
BIG_RIVER_CELLS = 6  # ... or that crosses at least this many coarse cells
TRUNK = ("highways", "roads", "searoutes")  # route groups blocks keep (trails are their own business)


@dataclass
class Block:
    id: str
    col: int
    row: int
    bounds: tuple[float, float, float, float]  # lon W, lat S, lon E, lat N (lon in the map's frame: may pass 180)
    land_cells: int = 0  # coarse land cells in it, outside the region's map
    region: bool = False  # touches the region's own map frame

    @property
    def kind(self) -> str:
        """``land`` (to be detailed), ``sea`` (nothing to make) or ``region`` (part of the region's map; land
        outside that part is still to be detailed: see ``land_cells``)."""
        return "region" if self.region else ("land" if self.land_cells else "sea")

    def to_json(self) -> dict[str, Any]:
        return {"id": self.id, "col": self.col, "row": self.row, "bounds": [round(v, 6) for v in self.bounds],
                "land_cells": self.land_cells, "region": self.region, "kind": self.kind}


@dataclass
class Frame:
    """What every block follows. Arrays are per coarse cell, in the map's own longitudes."""
    lon: np.ndarray
    lat: np.ndarray
    h: np.ndarray
    biome: np.ndarray
    state: np.ndarray
    culture: np.ndarray
    flux: np.ndarray
    rain: np.ndarray  # relative yearly rain (land mean 1), planet-wide: blocks share one climate
    rivers: list[dict[str, Any]] = field(default_factory=list)  # {i, name, discharge, parent, points [[lon, lat]...]}
    routes: list[dict[str, Any]] = field(default_factory=list)  # {i, group, points [[lon, lat]...]}
    states: list[dict[str, Any]] = field(default_factory=list)  # {i, name, fullName, color, culture, capital}
    capitals: list[dict[str, Any]] = field(default_factory=list)  # {i, name, state, lon, lat, port}
    blocks: list[Block] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)  # centre_lon, cell_km, region_frame, version

    @property
    def land(self) -> np.ndarray:
        return self.h >= LAND_H

    def block(self, block_id: str) -> Block:
        return next(b for b in self.blocks if b.id == block_id)

    def block_of(self, lon, lat) -> np.ndarray:
        """Index into ``blocks`` for each point (map longitudes; -1 off the map)."""
        return block_index(np.asarray(lon, dtype=float), np.asarray(lat, dtype=float), self.meta["centre_lon"])


# --- the grid ------------------------------------------------------------------------------------------------------

def _rows() -> int:
    return max(1, round(2 * LAT_MAX * KM_PER_DEG / BLOCK_KM))


def _cols(row: int) -> int:
    n = _rows()
    dlat = 2 * LAT_MAX / n
    mid = -LAT_MAX + (row + 0.5) * dlat
    return max(1, round(2 * math.pi * 6371.0 * math.cos(math.radians(mid)) / BLOCK_KM))


def block_grid(centre_lon: float) -> list[Block]:
    """Equal-area blocks over the map, row by row from the south, west to east."""
    n = _rows()
    dlat = 2 * LAT_MAX / n
    west = centre_lon - 180.0
    out = []
    for r in range(n):
        s = -LAT_MAX + r * dlat
        k = _cols(r)
        dlon = 360.0 / k
        for c in range(k):
            out.append(Block(f"{c}_{r}", c, r, (west + c * dlon, s, west + (c + 1) * dlon, s + dlat)))
    return out


def block_index(lon: np.ndarray, lat: np.ndarray, centre_lon: float) -> np.ndarray:
    """The block each point is in, as an index into ``block_grid(centre_lon)`` (-1 past the map's poles)."""
    n = _rows()
    dlat = 2 * LAT_MAX / n
    cols = np.array([_cols(r) for r in range(n)])
    start = np.concatenate([[0], np.cumsum(cols)[:-1]])
    row = np.floor((lat + LAT_MAX) / dlat).astype(int)
    off = (row < 0) | (row >= n)
    row = np.clip(row, 0, n - 1)
    x = (lon - (centre_lon - 180.0)) % 360.0
    col = np.minimum((x / (360.0 / cols[row])).astype(int), cols[row] - 1)
    return np.where(off, -1, start[row] + col)


# --- making it -----------------------------------------------------------------------------------------------------

def from_world(raw: dict[str, Any], centre_lon: float, region_frame: tuple[float, float, float, float] | None,
               cell_km: float, carve: Any = None) -> Frame:
    """The frame from the coarse pass's raw world (Azgaar Full JSON shape, as ``outer.generate_world`` makes it)."""
    mc, info = raw["mapCoordinates"], raw["info"]
    w, hgt = info["width"], info["height"]
    to_lon = lambda x: mc["lonW"] + np.asarray(x, dtype=float) / w * mc["lonT"]  # noqa: E731
    to_lat = lambda y: mc["latN"] - np.asarray(y, dtype=float) / hgt * mc["latT"]  # noqa: E731
    pack = raw["pack"]
    cells = pack["cells"]
    p = np.array([c["p"] for c in cells], dtype=float)
    col = lambda k, dt=np.int32: np.array([c.get(k) or 0 for c in cells], dtype=dt)  # noqa: E731
    fr = Frame(lon=np.round(to_lon(p[:, 0]), 5), lat=np.round(to_lat(p[:, 1]), 5), h=col("h", np.int16),
               biome=col("biome", np.int16), state=col("state"), culture=col("culture", np.int16),
               flux=col("fl", np.float32), rain=np.zeros(len(cells), dtype=np.float32))
    from atlas.worldgen import climate
    centres = [tuple(c["p"]) for c in cells]
    nbrs = [c.get("c") or [] for c in cells]
    rain = climate.precipitation(centres, nbrs, [int(x) for x in fr.h], fr.lat)
    shaper = getattr(carve, "shaper", None)
    if shaper is not None:  # the DM's lands: the same rain as the coarse pass had
        rain = shaper.rain(fr.lon, fr.lat, rain)
    fr.rain = np.round(rain, 3).astype(np.float32)

    def line(idx: list[int]) -> list[list[float]]:
        return [[round(float(fr.lon[c]), 4), round(float(fr.lat[c]), 4)] for c in idx]

    rivers = [r for r in _live(pack.get("rivers")) if r.get("cells")]
    if rivers:
        cut = np.quantile([r.get("discharge") or 0 for r in rivers], 1 - BIG_RIVER_SHARE)
        big = {r["i"] for r in rivers if (r.get("discharge") or 0) >= cut or len(r["cells"]) >= BIG_RIVER_CELLS}
        for r in rivers:  # a big river's tributary that is kept keeps its parent too
            if r["i"] in big and r.get("parent"):
                big.add(r["parent"])
        fr.rivers = [{"i": r["i"], "name": r["name"], "discharge": round(float(r.get("discharge") or 0), 2),
                      "parent": r.get("parent") or 0, "points": line(r["cells"]),
                      **({"named": True} if r.get("named") else {})} for r in rivers if r["i"] in big or r.get("named")]
    fr.routes = [{"i": rt["i"], "group": rt["group"], "points": line([pt[2] for pt in rt["points"]])}
                 for rt in _live(pack.get("routes")) if rt.get("group") in TRUNK and len(rt.get("points", [])) > 1]
    fr.states = [{k: s.get(k) for k in ("i", "name", "fullName", "color", "culture", "capital")}
                 for s in _live(pack.get("states"))]
    fr.capitals = [{"i": b["i"], "name": b["name"], "state": b["state"], "port": b.get("port", 0),
                    "lon": round(float(to_lon(b["x"])), 4), "lat": round(float(to_lat(b["y"])), 4)}
                   for b in _live(pack.get("burgs")) if b.get("capital")]
    fr.blocks = classify(block_grid(centre_lon), fr, centre_lon, region_frame)
    fr.meta = {"version": FRAME_VERSION, "centre_lon": centre_lon, "cell_km": cell_km, "block_km": BLOCK_KM,
               "region_frame": list(region_frame) if region_frame else None, "cells": len(fr.h)}
    if shaper is not None:  # the lands' tongues and places, for the blocks to follow
        fr.meta["lands"] = {"stamp": shaper.stamp, **shaper.frame_meta(carve.tongues)}
    return fr


def _live(items) -> list[dict[str, Any]]:
    """Azgaar lists keep index 0 as a placeholder (sometimes a bare 0) and mark deletions ``removed``."""
    return [x for x in items or [] if isinstance(x, dict) and x.get("i") and not x.get("removed")]


def _in_frame(lon: np.ndarray, lat: np.ndarray, region_frame) -> np.ndarray:
    if not region_frame:
        return np.zeros(len(lon), dtype=bool)
    w, s, e, n = region_frame
    return (lon >= w) & (lon <= e) & (lat >= s) & (lat <= n)


def classify(blocks: list[Block], fr: Frame, centre_lon: float, region_frame) -> list[Block]:
    """Count each block's coarse land outside the region's map, and mark the blocks the region's map touches."""
    land = fr.land & ~_in_frame(fr.lon, fr.lat, region_frame)
    idx = block_index(fr.lon[land], fr.lat[land], centre_lon)
    counts = np.bincount(idx[idx >= 0], minlength=len(blocks))
    for k, b in enumerate(blocks):
        b.land_cells = int(counts[k])
        if region_frame:
            w, s, e, n = region_frame
            bw, bs, be, bn = b.bounds
            b.region = bw < e and be > w and bs < n and bn > s
    return blocks


# --- on disk -------------------------------------------------------------------------------------------------------

ARRAYS = ("lon", "lat", "h", "biome", "state", "culture", "flux", "rain")


def save(fr: Frame, out_dir: Path) -> None:
    """``frame.npz`` + ``frame.json`` in ``out_dir``, each written whole."""
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = f"{os.getpid()}.{threading.get_ident()}"
    npz, js = out_dir / f"frame.{tag}.npz.part", out_dir / f"frame.{tag}.json.part"
    with open(npz, "wb") as f:
        np.savez_compressed(f, **{k: getattr(fr, k) for k in ARRAYS})
    js.write_text(json.dumps({"meta": fr.meta, "rivers": fr.rivers, "routes": fr.routes, "states": fr.states,
                              "capitals": fr.capitals, "blocks": [b.to_json() for b in fr.blocks]},
                             separators=(",", ":")), encoding="utf-8")
    os.replace(npz, out_dir / "frame.npz")
    os.replace(js, out_dir / "frame.json")  # last: its presence (and version) says the frame is whole


def load(out_dir: Path, lands: bool = True) -> Frame | None:
    """The frame saved in ``out_dir``, or None if it's missing, of another version, or (``lands``) made under other
    lands than the folder's ``lands.json``. A helper passes ``lands=False``: it is sent the frame alone, and the engine
    checks which frame a block is for."""
    js = out_dir / "frame.json"
    if not js.exists() or not (out_dir / "frame.npz").exists():
        return None
    d = json.loads(js.read_text(encoding="utf-8"))
    if d["meta"].get("version") != FRAME_VERSION:
        return None
    if lands:
        from atlas import shaped
        if (d["meta"].get("lands") or {}).get("stamp") != shaped.stamp(shaped.load(out_dir.parent)):
            return None  # made under other lands
    with np.load(out_dir / "frame.npz") as z:
        arrays = {k: z[k] for k in ARRAYS}
    blocks = [Block(b["id"], b["col"], b["row"], tuple(b["bounds"]), b["land_cells"], b["region"])
              for b in d["blocks"]]
    return Frame(**arrays, rivers=d["rivers"], routes=d["routes"], states=d["states"], capitals=d["capitals"],
                 blocks=blocks, meta=d["meta"])


_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


def ensure_frame(folder: Path, slug: str) -> Frame | None:
    """The frame for an atlas folder's region, made (and saved in ``outer/``) if it isn't there. None for a planet
    map (it has no world round it) or a folder with no land."""
    from atlas import outer
    out = outer.outer_dir(folder)
    fr = load(out)
    if fr is not None:
        return fr
    with _guard:
        lock = _locks.setdefault(str(folder.resolve()), threading.Lock())
    with lock:
        fr = load(out)
        if fr is not None:
            return fr
        land_file = folder / "land.geojson"
        if not land_file.exists():
            return None
        region_frame = outer.region_frame(folder)
        from atlas import shaped
        made = outer.generate_world(json.loads(land_file.read_text(encoding="utf-8")), slug, region_frame,
                                    shaped.load(folder))
        if made is None:
            return None
        raw, _carve = made
        centre_lon = raw["mapCoordinates"]["lonW"] + raw["mapCoordinates"]["lonT"] / 2
        fr = from_world(raw, centre_lon, region_frame, outer.CELL_KM, carve=_carve)
        if not out.exists():  # the frame may come before the outer world's own layers: keep it till they're made
            out.mkdir(parents=True)
        save(fr, out)
        return load(out)  # as saved (bounds rounded): worker processes and helper machines read it so too
