"""One block of the world at the region's detail (epic #128, phase 2 #130).

A block (``atlas.blocks``) is made on its own: a Voronoi mesh of ``CELL_KM`` cells over its square plus a ``MARGIN_KM``
band borrowed from its neighbours, then clipped back to the square. Neighbours never see each other, so everything
that has to meet at a shared edge comes from **planet-wide functions** of position, never from the block's own mesh
or random draws:

* **Heights** = the frame's coarse heights, smoothly interpolated (a Gaussian over the nearest coarse cells), plus
  detail noise (``value_noise3`` on the sphere, seeded by the world), stronger in the hills. So the coast falls in
  the same place on both sides of an edge, within a cell.
* **Big rivers** (the frame's) are carved in as valleys along a meandering course (each river's points densified and
  pushed by noise at their own position, the same in every block), with a floor that never climbs downstream. A river
  arriving from beyond the block's margin brings its water with it (the frame's flux where it enters, scaled to the
  fine cells), so it is a river at once, and joins its course in the next block.
* **Lakes** are the frame's (low ground in its heights); a block fills its own hollows, since whether a hollow is a
  lake hangs on a basin a block sees only in part.
* **Rain** is the frame's (one planet-wide wind sweep), interpolated; temperature follows latitude and height.
* **Realms and peoples** are the frame's: each land cell takes the realm and culture of the nearest coarse land cell
  to a noise-shifted copy of its position (so borders wander instead of following coarse cell edges). Realm ids are
  the frame's, so a realm keeps its id, name and colour across blocks. The frame's capitals are the block's capitals.
* **Trunk roads and sea lanes** are the frame's lines, smoothed the same way everywhere, so they meet exactly.

What the block makes for itself: towns (spaced ``TOWN_SPACING_KM`` like a region's, best land first), provinces of
about ``PROVINCE_KM2`` inside each realm, local roads and trails, lakes and small rivers, and then the region's own
layers (``AzgaarWorld.layers``: detailed coast, biomes, provinces, rivers, roads, towns, relief, named waters,
villages), clipped to the block's square (less the region's own map, which the region draws). Known seams: a town
near an edge does not see the neighbour's towns, and a province is cut where a block ends.

Seeds come from the world and the block's id, so a block made again is the same, byte for byte.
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
from shapely import box
from shapely.geometry import mapping, shape

from atlas import cartography as carto
from atlas.blocks import LAND_H, Block, Frame

log = logging.getLogger(__name__)

BLOCK_VERSION = 2  # of what ``build_block`` writes: an older block is made again
CELL_KM = 20.0  # the region's cells (``wizard.builder.REGION_SIZES``: 18-24)
MARGIN_KM = 300.0  # borrowed from the neighbours: a river's catchment, a town's road
TOWN_SPACING_KM = 45.0  # as a region's (``sample_world.TOWN_SPACING_KM``)
TOWN_POOR_SPACING = 2.4  # towns on the poorest land that has any are this many times further apart than on the best
PROVINCE_KM2 = 22_000.0  # as a region's (``sample_world.PROVINCE_KM2``)
RIVER_FLUX = 18.0  # flux (fine cells of rain) that makes a river: what a medium region's land gives
WET_REF = 60.0  # flux at which low ground counts as poorly drained (wetland), fixed so every block agrees
COAST_POINTS = 150_000  # fractal coast detail per block (a region gets up to 400k)
SMOOTH_SIGMA = 0.55  # the Gaussian over coarse cells, in coarse cells
DETAIL = ((350.0, 0.5), (120.0, 0.3), (45.0, 0.2))  # detail noise octaves (km, weight)
DETAIL_AMP = 16.0  # +-8 heights in the lowlands ...
HILL_AMP = 0.6  # ... plus this much of the height above 40 in the hills
RIVER_STEP_KM = 5.0  # big rivers densified to this before they meander
MEANDER = ((180.0, 0.6), (60.0, 0.4))  # meander noise (km, weight)
MEANDER_KM = 14.0  # how far a river wanders off its coarse line
CHANNEL_KM = 0.6 * CELL_KM  # the river's floor: cells this near are cut to it
VALLEY_KM = 70.0  # the valley's slopes reach this far
BORDER_JITTER = ((260.0, 0.6), (90.0, 0.4))  # realm borders wander (km, weight) ...
BORDER_KM = 60.0  # ... this far
R_KM = 6371.0


def _xyz(lon, lat) -> np.ndarray:
    lo, la = np.radians(np.asarray(lon, dtype=float)), np.radians(np.asarray(lat, dtype=float))
    return np.stack([R_KM * np.cos(la) * np.cos(lo), R_KM * np.cos(la) * np.sin(lo), R_KM * np.sin(la)], axis=-1)


def _noise(lon, lat, seed: int, octaves) -> np.ndarray:
    """Planet-wide noise in [-0.5, 0.5] at points (the same wherever it is asked for)."""
    p = _xyz(lon, lat)
    return carto.value_noise3(p[..., 0], p[..., 1], p[..., 2], seed, octaves) - 0.5


class Field:
    """Planet-wide functions of position from a frame: heights, rain, realm and culture."""

    def __init__(self, fr: Frame, seed: int):
        from scipy.spatial import cKDTree
        self.fr, self.seed = fr, seed
        self.coarse_km = float(fr.meta.get("cell_km") or 100.0)
        self.tree = cKDTree(_xyz(fr.lon, fr.lat))
        land = np.flatnonzero(fr.land)
        self.land_idx = land
        self.land_tree = cKDTree(_xyz(fr.lon[land], fr.lat[land]))

    def smooth(self, values: np.ndarray, lon, lat) -> np.ndarray:
        """``values`` (per coarse cell) at points, as a Gaussian-weighted mean of the nearest coarse cells."""
        shp = np.broadcast(np.asarray(lon), np.asarray(lat)).shape
        d, i = self.tree.query(_xyz(lon, lat).reshape(-1, 3), k=12)
        w = np.exp(-(d / (SMOOTH_SIGMA * self.coarse_km)) ** 2) + 1e-12
        return ((values[i] * w).sum(axis=1) / w.sum(axis=1)).reshape(shp)

    def base_height(self, lon, lat) -> np.ndarray:
        return self.smooth(self.fr.h.astype(float), lon, lat)

    def height(self, lon, lat) -> np.ndarray:
        hc = self.base_height(lon, lat)
        n = _noise(lon, lat, self.seed + 1, DETAIL)
        return hc + n * (DETAIL_AMP + HILL_AMP * np.maximum(0.0, hc - 40))

    def rain(self, lon, lat) -> np.ndarray:
        return self.smooth(self.fr.rain.astype(float), lon, lat)

    def polity(self, lon, lat) -> tuple[np.ndarray, np.ndarray]:
        """Realm and culture (the frame's ids) at points: the nearest coarse land cell to a wandering position."""
        lon, lat = np.asarray(lon, dtype=float), np.asarray(lat, dtype=float)
        k = BORDER_KM * 2 / 111.32
        dlon = _noise(lon, lat, self.seed + 3, BORDER_JITTER) * k / np.maximum(np.cos(np.radians(lat)), 0.2)
        dlat = _noise(lon, lat, self.seed + 4, BORDER_JITTER) * k
        _, j = self.land_tree.query(_xyz(lon + dlon, lat + dlat))
        c = self.land_idx[j]
        return self.fr.state[c].astype(int), self.fr.culture[c].astype(int)


# --- big rivers ----------------------------------------------------------------------------------------------------

def river_course(points: list[list[float]], seed: int) -> np.ndarray:
    """A frame river's course: its coarse points densified to ``RIVER_STEP_KM`` and pushed sideways by noise at each
    point's own position (the same course in every block). The first and last points stay put."""
    pts = np.asarray(points, dtype=float)
    out = [pts[:1]]
    for a, b in zip(pts[:-1], pts[1:]):
        km = 111.32 * math.hypot((b[0] - a[0]) * math.cos(math.radians((a[1] + b[1]) / 2)), b[1] - a[1])
        k = max(1, int(math.ceil(km / RIVER_STEP_KM)))
        t = np.arange(1, k + 1)[:, None] / k
        out.append(a + (b - a) * t)
    line = np.concatenate(out)
    lon, lat = line[:, 0], line[:, 1]
    k = MEANDER_KM * 2 / 111.32
    shift_lon = _noise(lon, lat, seed + 5, MEANDER) * k / np.maximum(np.cos(np.radians(lat)), 0.2)
    shift_lat = _noise(lon, lat, seed + 6, MEANDER) * k
    taper = np.minimum(1.0, np.minimum(np.arange(len(line)), np.arange(len(line))[::-1]) / 3.0)  # ends stay put
    return np.stack([lon + shift_lon * taper, lat + shift_lat * taper], axis=1)


def _to_plane(lon, lat, lon0: float, lat0: float) -> np.ndarray:
    """An orthographic plane (km) round (lon0, lat0): true to a few per cent across a block and its margin."""
    lo, la = np.radians(np.asarray(lon, dtype=float) - lon0), np.radians(np.asarray(lat, dtype=float))
    p0 = math.radians(lat0)
    x = R_KM * np.cos(la) * np.sin(lo)
    y = R_KM * (math.cos(p0) * np.sin(la) - math.sin(p0) * np.cos(la) * np.cos(lo))
    return np.stack([x, y], axis=-1)


def carve_rivers(h: np.ndarray, lon: np.ndarray, lat: np.ndarray, field: Field, area: tuple[float, float, float, float],
                 seed: int) -> tuple[np.ndarray, list[tuple[int, float]]]:
    """Cut the frame's big rivers into the heights ``h`` (per fine cell) and find where each enters the area.
    Returns the new heights and ``(cell, inflow)`` for rivers arriving from beyond it."""
    from scipy.spatial import cKDTree
    w, s, e, n = area
    lon0, lat0 = (w + e) / 2, (s + n) / 2
    cells_xy = _to_plane(lon, lat, lon0, lat0)
    tree = cKDTree(cells_xy)
    out = h.astype(float).copy()
    inflow: list[tuple[int, float]] = []
    reach = (VALLEY_KM + MEANDER_KM) / 111.32 * 2
    ratio = (field.coarse_km / CELL_KM) ** 2
    for r in field.fr.rivers:
        pts = np.asarray(r["points"], dtype=float)
        if not ((pts[:, 0] > w - reach * 3).any() and (pts[:, 0] < e + reach * 3).any()
                and (pts[:, 1] > s - reach).any() and (pts[:, 1] < n + reach).any()):
            continue
        course = river_course(r["points"], seed)
        inside = (course[:, 0] >= w) & (course[:, 0] <= e) & (course[:, 1] >= s) & (course[:, 1] <= n)
        near = (course[:, 0] >= w - reach * 3) & (course[:, 0] <= e + reach * 3) & \
               (course[:, 1] >= s - reach) & (course[:, 1] <= n + reach)
        if not near.any():
            continue
        # the floor: the smooth heights along the course, never climbing downstream, on land at least sea level + 1
        floor = np.minimum.accumulate(field.base_height(course[:, 0], course[:, 1]) - 2.0)
        floor[:-1] = np.maximum(floor[:-1], LAND_H + 1)
        cxy = _to_plane(course[:, 0], course[:, 1], lon0, lat0)
        sel = np.flatnonzero(near)
        ctree = cKDTree(cxy[sel])
        idx = sorted({c for lst in tree.query_ball_point(cxy[sel], VALLEY_KM) for c in lst})
        if not idx:
            continue
        idx = np.asarray(idx)
        d, j = ctree.query(cells_xy[idx])
        f = floor[sel[j]]
        cut = np.where(d <= CHANNEL_KM, np.minimum(out[idx], f),
                       np.minimum(out[idx], f + (out[idx] - f) * np.clip((d - CHANNEL_KM) / (VALLEY_KM - CHANNEL_KM), 0, 1) ** 0.7))
        out[idx] = np.where(out[idx] >= LAND_H, cut, out[idx])  # the sea stays sea
        # arriving from beyond the area: its water comes with it, at the first point inside
        first = int(np.argmax(inside)) if inside.any() else -1
        if first > 0 and not inside[first - 1]:
            src = course[first - 1]
            _, k = field.tree.query(_xyz(src[0], src[1]))
            flux = float(field.fr.flux[int(k)]) * ratio
            dd, c = tree.query(cxy[first])
            if flux > 0 and dd <= CELL_KM * 1.5:
                inflow.append((int(c), flux))
    return out, inflow


def chaikin(line: np.ndarray, rounds: int = 2) -> np.ndarray:
    for _ in range(rounds):
        if len(line) < 3:
            return line
        q = 0.75 * line[:-1] + 0.25 * line[1:]
        r = 0.25 * line[:-1] + 0.75 * line[1:]
        mid = np.empty((2 * len(q), 2))
        mid[0::2], mid[1::2] = q, r
        line = np.concatenate([line[:1], mid, line[-1:]])
    return line


# --- the block -----------------------------------------------------------------------------------------------------

def area_of(block: Block) -> tuple[float, float, float, float]:
    """The block's square plus its margin (lon W, lat S, lon E, lat N), kept off the poles."""
    w, s, e, n = block.bounds
    mlat = MARGIN_KM / 111.32
    mid = (s + n) / 2
    mlon = MARGIN_KM / (111.32 * max(math.cos(math.radians(mid)), 0.15))
    return w - mlon, max(-88.0, s - mlat), e + mlon, min(88.0, n + mlat)


def _fresh(rng: random.Random, culture: int, table, reserved: set[str]) -> str:
    """A town's name that isn't one the DM gave a place (with no lands, exactly the old name)."""
    from atlas.sample_world import _name
    n = _name(rng, culture, None, table)
    tries = 0
    while n in reserved and tries < 20:
        n = _name(rng, culture, None, table)
        tries += 1
    return n


def generate_block(fr: Frame, block: Block, slug: str) -> dict[str, Any]:
    """The block's raw world (Azgaar Full JSON shape) over its square and margin, following the frame."""
    from atlas.sample_world import BIOMES, _name
    from atlas.settlements import population_for
    from atlas.worldgen import climate
    from atlas.worldgen import mesh as wg_mesh
    from atlas.worldgen import polities as pol
    from atlas.worldgen import routes as wg_routes
    from atlas.worldgen import water as wg_water
    from atlas import outer

    world_seed = carto.seed_of("blocks", slug)
    seed = carto.seed_of("block", slug, block.id)
    rng = random.Random(seed)
    field = Field(fr, world_seed)
    lands = fr.meta.get("lands") or {}  # the DM's shaped lands (atlas.shaped): their tongues, places, named rivers
    syl = list(outer.SYLLABLES)
    for k, tongue in sorted((int(k), v) for k, v in (lands.get("names") or {}).items()):
        while len(syl) < k:
            syl.append(outer.SYLLABLES[len(syl) % len(outer.SYLLABLES)])
        syl[k - 1] = tongue
    w, s, e, n = area_of(block)
    mid = (s + n) / 2
    width = (e - w) * 111.32 * math.cos(math.radians(mid))  # px = km at the middle latitude
    height = (n - s) * 111.32
    coords = {"lonW": w, "lonE": e, "lonT": e - w, "latN": n, "latS": s, "latT": n - s}
    m = wg_mesh.voronoi(width, height, CELL_KM, np.random.default_rng(seed % (2 ** 32)))
    centers, nbrs = m.centers, m.nbrs
    nc = len(centers)
    cx = np.array([c[0] for c in centers])
    cy = np.array([c[1] for c in centers])
    lon = w + cx / width * (e - w)
    lat = n - cy / height * (n - s)

    hf = field.height(lon, lat)
    if fr.meta.get("region_frame"):  # the region's own map is the region's: sea here
        rw, rs, re_, rn = fr.meta["region_frame"]
        hf = np.where((lon >= rw) & (lon <= re_) & (lat >= rs) & (lat <= rn), np.minimum(hf, 8.0), hf)
    hf, inflow = carve_rivers(hf, lon, lat, field, (w, s, e, n), world_seed)
    h = [int(v) for v in np.clip(np.round(hf), 0, 100)]
    edge_px = lambda x, y: x <= 0.01 or y <= 0.01 or x >= width - 0.01 or y >= height - 0.01  # noqa: E731
    edge = [any(edge_px(*m.vpos[v]) for v in m.cell_v[i]) for i in range(nc)]
    rain = np.maximum(field.rain(lon, lat), 0.05)
    precip = [float(x) for x in rain]
    for c, f in inflow:
        precip[c] += f
    # hollows are filled, never made lakes: whether one is a lake hangs on its whole basin, which a block sees only in
    # part, so neighbours disagreed. Lakes are the frame's (low in its heights, so every block has them alike).
    hydro = wg_water.hydrology(h, nbrs, edge, precip=precip, threshold=RIVER_FLUX, lake_min_cells=10 ** 9)
    h = hydro.h
    land = [x >= LAND_H for x in h]
    temp = climate.temperature(lat, np.asarray(h, dtype=float))
    wet = np.clip(np.asarray(hydro.flux) / WET_REF, 0, 1)
    biome = [climate.biome_for(float(temp[i]), float(rain[i]), h[i], float(wet[i])) for i in range(nc)]

    # features: the ocean, landmasses, lakes
    from collections import deque
    feature = [0] * nc
    features: list[Any] = [0, {"i": 1, "type": "ocean", "land": False, "border": True}]
    for i in range(nc):
        if not land[i]:
            feature[i] = 1
    for i in range(nc):
        if land[i] and feature[i] == 0:
            fid = len(features)
            features.append({"i": fid, "type": "island", "land": True, "border": False})
            q = deque([i])
            feature[i] = fid
            while q:
                a = q.popleft()
                for b in nbrs[a]:
                    if land[b] and feature[b] == 0:
                        feature[b] = fid
                        q.append(b)
    for lake in hydro.lakes:
        fid = len(features)
        features.append({"i": fid, "type": "lake", "land": False, "border": False, "cells": len(lake)})
        for c in lake:
            feature[c] = fid

    # realms and peoples from the frame
    st, cu = field.polity(lon, lat)
    state = [int(st[i]) if land[i] and biome[i] != 11 else 0 for i in range(nc)]
    culture = [int(cu[i]) if land[i] else 0 for i in range(nc)]
    states = [{"i": 0, "name": "Neutrals", "diplomacy": [], "removed": False}]
    by_id = {x["i"]: x for x in fr.states}
    for k in range(1, max(by_id, default=0) + 1):
        x = by_id.get(k)
        states.append({"i": k, "name": x["name"], "fullName": x.get("fullName") or x["name"], "capital": 0,
                       "culture": x.get("culture") or 1, "color": x.get("color") or "#9aa3ad",
                       "removed": False} if x else {"i": k, "name": f"Realm {k}", "removed": True})

    # towns: the frame's capitals, then the best land first, each keeping its room: ``TOWN_SPACING_KM`` on the
    # best land, more on poorer (a rule of the spot, not of the block, so towns thin out alike on both sides of an
    # edge). Distances (towns, provinces, roads) are true km on a plane round the block.
    xy = _to_plane(lon, lat, (w + e) / 2, (s + n) / 2)
    hab = pol.habitability(biome, h, hydro.flux, hydro.harbor)
    from scipy.spatial import cKDTree
    land_ids = np.flatnonzero(np.asarray(land))
    caps: dict[int, int] = {}  # cell -> realm
    if len(land_ids):
        ltree = cKDTree(np.stack([lon[land_ids], lat[land_ids]], axis=1))
        for c in fr.capitals:
            if w <= c["lon"] <= e and s <= c["lat"] <= n:
                d, j = ltree.query([c["lon"], c["lat"]])
                if d * 111.32 <= field.coarse_km * 1.5:
                    caps[int(land_ids[j])] = c["state"]
    jitter = np.array([rng.random() * 0.3 for _ in range(nc)])
    spacing = TOWN_SPACING_KM
    best = float(max(pol.BIOME_HAB.values()))
    room = spacing * np.clip(np.sqrt(best / np.maximum(hab, 1e-3)), 1.0, TOWN_POOR_SPACING)
    named: dict[int, str] = {}  # cell -> the notes' name for a town there
    ports: set[int] = set()     # ... and which of them are ports
    reserved = {p["name"] for p in lands.get("places") or []}
    if len(land_ids):
        for p in lands.get("places") or []:
            if w <= p["lon"] <= e and s <= p["lat"] <= n:
                d, j = ltree.query([p["lon"], p["lat"]])
                c = int(land_ids[j])
                if d * 111.32 <= field.coarse_km and c not in caps:
                    named[c] = p["name"]
                    if p.get("kind") == "port":
                        ports.add(c)
        for c, r in list(caps.items()):  # a capital the notes name and place: it stands where they put it
            cname = next((x["name"] for x in fr.capitals if x["state"] == r), None)
            spot = next((k for k, v in named.items() if v == cname), None)
            if spot is not None:
                del caps[c]
                caps[spot] = r
                del named[spot]
    towns = list(caps) + [c for c in named if c not in caps]
    taken = set(towns)
    order = [int(i) for i in np.argsort(-(hab + jitter), kind="stable") if land[i] and hab[i] > 0.1]
    grid: dict[tuple[int, int], list[int]] = {}
    cell_of = lambda p: (int(p[0] // (spacing * TOWN_POOR_SPACING)), int(p[1] // (spacing * TOWN_POOR_SPACING)))  # noqa: E731

    def free(i: int) -> bool:
        gx, gy = cell_of(xy[i])
        r2 = room[i] ** 2
        return all(float(((xy[t] - xy[i]) ** 2).sum()) >= r2
                   for dx in (-1, 0, 1) for dy in (-1, 0, 1) for t in grid.get((gx + dx, gy + dy), ()))

    for t in towns:
        grid.setdefault(cell_of(xy[t]), []).append(t)
    for i in order:
        if i not in taken and free(i):
            towns.append(i)
            taken.add(i)
            grid.setdefault(cell_of(xy[i]), []).append(i)

    # provinces inside each realm (within the area: a province is cut where the block ends)
    cell_km2 = math.sqrt(3) / 2 * CELL_KM ** 2
    province = [0] * nc
    provinces: list[Any] = [0]
    town_rank = {t: r for r, t in enumerate(towns)}
    for sid in sorted({x for x in state if x}):
        cells = [i for i in range(nc) if state[i] == sid]
        want = max(1, round(len(cells) / (PROVINCE_KM2 / cell_km2)))
        mine = [t for t in towns if state[t] == sid]
        cap = next((c for c, r in caps.items() if r == sid and state[c] == sid), None)
        first = cap if cap is not None else (mine[0] if mine else max(cells, key=lambda c: (float(hab[c]), -c)))
        seeds = pol._balanced_seeds(cells, first, want, xy, hab, mine, town_rank, all_towns=towns,
                                    min_gap=0.6 * spacing)
        for s_ in seeds:
            if s_ not in taken and hab[s_] > 0:
                towns.append(s_)
                taken.add(s_)
        base = len(provinces)
        local = pol.expand({c: base + j for j, c in enumerate(seeds)}, nbrs,
                           lambda a, b, o, sid=sid: 2.0 + 0.25 * pol.BIOME_COST.get(biome[b], 3)
                           if land[b] and state[b] == sid else None, land)
        cul = states[sid].get("culture") or 1
        for j, c in enumerate(seeds):
            pname = _name(rng, cul - 1, None, syl)
            form = rng.choice(["Province", "County", "March", "Barony", "Shire"])
            provinces.append({"i": base + j, "state": sid, "center": c, "burg": 0, "name": pname, "formName": form,
                              "fullName": f"{pname} {form}", "color": states[sid].get("color")})
        for c in cells:
            province[c] = local[c] or base

    burg_of = [0] * nc
    burgs: list[Any] = [0]
    seats = {p["center"] for p in provinces[1:]}
    for t in towns:
        bid = len(burgs)
        capital = t in caps
        share = min(1.0, float(hab[t]) / 1.2)
        kind = "capital" if capital else "city" if t in seats else "town"
        cap_name = next((c["name"] for c in fr.capitals if caps.get(t) == c["state"]), None) if capital else None
        port = 1 if hydro.harbor[t] in (1, 2) or t in ports else 0
        burgs.append({"i": bid, "cell": t, "x": centers[t][0], "y": centers[t][1],
                      "name": cap_name or named.get(t) or _fresh(rng, (culture[t] or 1) - 1, syl, reserved),
                      "state": state[t], "culture": culture[t], "capital": 1 if capital else 0, "port": port,
                      "population": round(population_for(kind, share if kind != "town" else share ** 1.6) / 1000, 3),
                      "type": "Naval" if port else "Generic", "feature": feature[t]})
        burg_of[t] = bid
    for p in provinces[1:]:
        p["burg"] = burg_of[p["center"]]

    # roads: the block's own, then the frame's trunk lines (smoothed alike everywhere, so they meet)
    routes: list[dict[str, Any]] = []
    town_cells = [b["cell"] for b in burgs[1:]]
    for r in wg_routes.plan(xy, nbrs, h, biome, feature, hydro.flux, town_cells, [],
                            [b["cell"] for b in burgs[1:] if b["port"]], max_link_px=3.5 * spacing, max_sea_px=450.0):
        if r["group"] == "searoutes":
            continue  # the frame's sea lanes are the ones that reach other lands
        routes.append({"i": len(routes), "group": r["group"],
                       "points": [[centers[c][0], centers[c][1], c] for c in r["cells"]]})
    reach = 2.0
    for r in fr.routes:
        pts = np.asarray(r["points"], dtype=float)
        if not ((pts[:, 0] > w - reach).any() and (pts[:, 0] < e + reach).any()
                and (pts[:, 1] > s - reach).any() and (pts[:, 1] < n + reach).any()):
            continue
        line = chaikin(pts)
        px = [[round((lo - w) / (e - w) * width, 2), round((n - la) / (n - s) * height, 2), -1] for lo, la in line]
        routes.append({"i": len(routes), "group": "highways" if r["group"] != "searoutes" else "searoutes",
                       "points": px})

    rivers = []
    keep = [(x["name"], np.asarray(x["points"], dtype=float)) for x in fr.rivers if x.get("named")]
    for k, r in enumerate(hydro.rivers):
        src = r["source"]
        kind = "River" if r["discharge"] >= 3 * RIVER_FLUX else "Stream"
        name = f"{_name(rng, (culture[src] or 1) - 1, None, syl)} {kind}"
        if keep and kind == "River":  # a river the DM named, where it runs: the big one along its course
            mid = r["cells"][len(r["cells"]) // 2]
            for nm_, pts in keep:
                if (np.hypot((pts[:, 0] - lon[mid]) * math.cos(math.radians(lat[mid])), pts[:, 1] - lat[mid]).min()
                        * 111.32 < 0.8 * field.coarse_km):
                    name = nm_
        rivers.append({"i": k + 1, "name": name,
                       "type": kind, "source": src, "mouth": r["mouth"], "cells": r["cells"],
                       "discharge": r["discharge"], "parent": (r["parent"] + 1) if r["parent"] is not None else 0})
    river_cell = {c: r["i"] for r in rivers for c in r["cells"][:-1]}
    # the area's own frame is drawn as sea: a land outline along it would be one straight edge a whole margin long,
    # and the detailed coast (#62) displaces a segment in proportion to its length (hundreds of km). As sea it is
    # an ordinary coast of cell outlines, out in the margin, clipped away with it.
    cells_out = [{"i": i, "v": m.cell_v[i], "c": nbrs[i], "p": [round(centers[i][0], 3), round(centers[i][1], 3)],
                  "h": 5 if edge[i] else h[i], "f": 1 if edge[i] else feature[i], "biome": biome[i], "state": state[i], "province": province[i],
                  "culture": culture[i], "religion": 0, "burg": burg_of[i], "pop": 0,
                  "fl": round(hydro.flux[i], 1), "r": river_cell.get(i, 0), "harbor": hydro.harbor[i]}
                 for i in range(nc)]
    return {
        "info": {"version": "block-1", "description": f"Living World Engine world block {block.id}", "mesh": "voronoi",
                 "mapName": f"{slug} block {block.id}", "width": width, "height": height, "seed": str(seed)},
        "settings": {"mapName": f"{slug} block {block.id}", "distanceUnit": "mi"},
        "mapCoordinates": coords,
        "pack": {"cells": cells_out, "vertices": [{"i": i, "p": p, "c": m.vcells[i]} for i, p in enumerate(m.vpos)],
                 "features": features, "biomes": [{"i": i, "name": nm, "color": col} for i, nm, col in BIOMES],
                 "cultures": [{"i": 0, "name": "Wildlands"}], "burgs": burgs, "states": states,
                 "provinces": provinces, "religions": [{"i": 0, "name": "No religion"}], "routes": routes,
                 "rivers": rivers},
    }


LAYER_FILES = ("land", "biomes", "provinces", "rivers", "roads", "burgs", "relief", "waters", "villages")
# On the globe (#132): each block's own vector tiles (``tiles.pmtiles``), joined into ``outer/detail.pmtiles``
TILE_LAYERS = ("land", "biomes", "provinces", "rivers", "roads", "burgs", "villages")


def keep_shape(fr: Frame, block: Block):
    """The part of the map a block draws: its square, less the region's own map."""
    keep = box(*block.bounds)
    if fr.meta.get("region_frame"):
        keep = keep.difference(box(*fr.meta["region_frame"]))
    return keep


def clip_layers(layers: dict[str, Any], keep) -> dict[str, Any]:
    """Each layer cut to ``keep``: shapes clipped, points (and named waters by their label) kept if inside."""
    import shapely
    shapely.prepare(keep)
    out = {}
    for name, fc in layers.items():
        feats = []
        for f in fc.get("features", []):
            g = shape(f["geometry"]) if f.get("geometry") else None
            if g is None or g.is_empty:
                continue
            props = f.get("properties") or {}
            if name == "waters":  # a named water belongs to the block its label is in
                lab = props.get("label")
                if lab and keep.contains(shapely.Point(lab)):
                    feats.append(f)
                continue
            if g.geom_type == "Point":
                if keep.contains(g):
                    feats.append(f)
                continue
            cut = g.intersection(keep)
            if cut.is_empty:
                continue
            if g.geom_type in ("Polygon", "MultiPolygon"):
                cut = shapely.make_valid(cut)
                parts = [p for p in shapely.get_parts(cut) if p.geom_type == "Polygon" and p.area > 0]
                if not parts:
                    continue
                cut = parts[0] if len(parts) == 1 else shapely.MultiPolygon(parts)
            else:
                parts = [p for p in shapely.get_parts(cut) if p.geom_type == "LineString" and p.length > 0]
                if not parts:
                    continue
                cut = parts[0] if len(parts) == 1 else shapely.MultiLineString(parts)
            feats.append({**f, "geometry": mapping(cut)})
        out[name] = {"type": "FeatureCollection", "features": feats}
    return out


def blocks_dir(folder: Path) -> Path:
    from atlas import outer
    return outer.outer_dir(folder) / "blocks"


def block_made(folder: Path, block_id: str) -> bool:
    p = blocks_dir(folder) / block_id / "meta.json"
    try:
        return p.exists() and json.loads(p.read_text(encoding="utf-8")).get("version") == BLOCK_VERSION
    except ValueError:
        return False


def build_block(folder: Path, slug: str, fr: Frame, block_id: str) -> dict[str, Any]:
    """Make one block into ``outer/blocks/<id>/`` (the usual layer files + ``meta.json``), written whole. Returns
    its stats (time per step, counts); time is logged, never written, so a block made again is byte-identical."""
    from atlas.azgaar import AzgaarWorld
    block = fr.block(block_id)
    stats: dict[str, Any] = {"block": block_id, "kind": block.kind}
    t0 = time.monotonic()
    raw = generate_block(fr, block, slug)
    stats["generate_s"] = round(time.monotonic() - t0, 1)
    t1 = time.monotonic()
    world = AzgaarWorld(raw, f"{slug}-b{block_id}")
    layers = world.layers(detail=True, extras=True, coast_points=COAST_POINTS)
    stats["layers_s"] = round(time.monotonic() - t1, 1)
    t2 = time.monotonic()
    layers = clip_layers({k: layers[k] for k in LAYER_FILES if k in layers}, keep_shape(fr, block))
    stats["clip_s"] = round(time.monotonic() - t2, 1)
    out = blocks_dir(folder) / block_id
    tmp = out.parent / f"{block_id}.{os.getpid()}.{threading.get_ident()}.part"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for name, fc in layers.items():
        (tmp / f"{name}.geojson").write_text(json.dumps(fc, separators=(",", ":")), encoding="utf-8")
    counts = {k: len(v["features"]) for k, v in layers.items()}
    land_cells = sum(1 for c in raw["pack"]["cells"] if c["h"] >= LAND_H)
    meta = {"version": BLOCK_VERSION, "block": block_id, "bounds": list(block.bounds), "cell_km": CELL_KM,
            "cells": len(raw["pack"]["cells"]), "land_cells": land_cells, "counts": counts}
    from atlas.vector_tiles import build_tiles
    t3 = time.monotonic()
    meta["tiles"] = build_tiles(tmp, TILE_LAYERS)  # False without tippecanoe: the parchment still draws the block
    stats["tiles_s"] = round(time.monotonic() - t3, 1)
    (tmp / "meta.json").write_text(json.dumps(meta, separators=(",", ":")), encoding="utf-8")
    shutil.rmtree(out, ignore_errors=True)
    tmp.replace(out)
    stats.update(cells=meta["cells"], land_cells=land_cells, counts=counts,
                 total_s=round(time.monotonic() - t0, 1))
    log.info("World block %s of %s made: %s", block_id, slug, stats)
    return stats
