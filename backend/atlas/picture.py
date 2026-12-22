"""A world drawn from a picture of a map: the DM's own map (a published setting's, a hand-drawn one) as a region.

The picture is first read into a grid of terrain kinds (``KINDS``: one byte a pixel, made by whoever reads the
picture's colours; ``scripts/world_from_picture.py`` has a reader for painted atlas maps). ``Picture`` then steers
``sample_world.generate`` through its hooks: heights (sea deepening away from the coast, mountains high, hills
between), rain (forests wet, deserts dry), the land's cover (ice, desert, forest... as painted) and, with ``realms``
and ``places``, the realms, towns and provinces: each named place is a town on the land nearest where the picture has
it, each realm grows over the land from its towns up to its ``reach_km``, and its towns' lands are its provinces.
``name_world`` (``adjust_world``) then gives everything its name. Land the picture has and no realm reaches is
nobody's (Azgaar's neutrals). Same picture, same specs and seed: the same world.
"""
from __future__ import annotations

import heapq
import math
from typing import Any

import numpy as np

from atlas.sample_world import KM_PER_DEG_LAT

KINDS = ["water", "ice", "desert", "scrub", "hills", "grass", "forest", "mountains", "swamp", "jungle", "tundra"]
WATER, ICE, DESERT, SCRUB, HILLS, GRASS, FOREST, MOUNTAINS, SWAMP, JUNGLE, TUNDRA = range(len(KINDS))
# height (Azgaar 0-100, sea below 20) of each kind's land, and how far the generated terrain may move it
BASE = {ICE: 52, DESERT: 30, SCRUB: 28, HILLS: 44, GRASS: 26, FOREST: 30, MOUNTAINS: 62, SWAMP: 22, JUNGLE: 28, TUNDRA: 30}
SWING = {ICE: 8, DESERT: 6, SCRUB: 5, HILLS: 8, GRASS: 5, FOREST: 6, MOUNTAINS: 14, SWAMP: 1, JUNGLE: 5, TUNDRA: 4}
RAIN = {DESERT: 0.25, SCRUB: 0.6, FOREST: 1.6, GRASS: 1.1, SWAMP: 1.5, JUNGLE: 2.2, TUNDRA: 0.5}
# Azgaar biomes: 1 hot desert, 2 cold desert, 4 grassland, 6 temperate deciduous forest, 7 tropical rainforest,
# 9 taiga, 10 tundra, 11 glacier, 12 wetland
COLD_LAT = 50.0
WOODS = (5, 6, 7, 8, 9)  # the forest biomes
DESERT_NEAR_KM = 40.0  # hills and mountains this near the picture's desert may be desert
SHORE_PX = 2          # water this close to land in the picture still reads as land's edge, not sea
DEEP_KM = 120.0       # sea depth grows over this distance from the coast
CHANNEL_SHARE = 0.3   # land on a picture's river keeps this share of its height above the sea: a valley to follow
RIVER_NEAR_KM = 60.0  # a river named by a point it passes (``at``) passes within this of it


class Picture:
    def __init__(self, kinds: np.ndarray, km_px: float, *, centre_lat: float = 44.0, centre_lon: float = 0.0,
                 realms: list[dict[str, Any]] | None = None, places: list[dict[str, Any]] | None = None,
                 rivers: list[dict[str, Any]] | None = None, channels: np.ndarray | None = None) -> None:
        """``kinds``: the map's inner frame as a grid of ``KINDS`` indices; ``km_px``: its scale. ``realms``:
        ``{name, fullName?, form?, capital (a place's name), reach_km, color?}``; ``places``: ``{name, at: [x, y]
        (pixels of the grid), pop (thousands), realm?}``; ``rivers``: ``{name, mouth: [x, y]}`` or ``{name, at: [x, y]}``
        (a point it passes); ``channels``: the picture's rivers, a grid of booleans like ``kinds``: the land along
        them is lowered into valleys, so the generated rivers run there."""
        from scipy import ndimage as ndi
        self.kinds = kinds.astype(np.uint8)
        self.h_px, self.w_px = kinds.shape
        self.km_px = km_px
        self.wkm, self.hkm = self.w_px * km_px, self.h_px * km_px
        self.lat0, self.lon0 = centre_lat, centre_lon
        self.lat_t = self.hkm / KM_PER_DEG_LAT
        self.lon_t = self.wkm / (KM_PER_DEG_LAT * math.cos(math.radians(centre_lat)))
        self.lat_n = centre_lat + self.lat_t / 2
        self.lon_w = centre_lon - self.lon_t / 2
        water = self.kinds == WATER
        self.sea_km = ndi.distance_transform_edt(water) * km_px     # how far into the sea
        self.mount = ndi.gaussian_filter((self.kinds == MOUNTAINS).astype(float), 25 / km_px)  # range's mass
        self.realms, self.places, self.rivers = realms or [], places or [], rivers or []
        self._town_cells: dict[int, dict[str, Any]] = {}
        self.channel_km = (ndi.distance_transform_edt(~channels.astype(bool)) * km_px
                           if channels is not None and channels.any() else None)
        self.cell_km = 20.0

    # ------------------------------------------------------------------ frame
    def generate_args(self, cell_km: float = 20.0) -> dict[str, Any]:
        self.cell_km = cell_km
        return {"region_km": (self.wkm, self.hkm), "cell_km": cell_km, "centre": (self.lon0, self.lat0),
                "mesh": "voronoi", "n_states": max(1, len(self.realms)), "adjust_heights": self.heights,
                "adjust_rain": self.rain, "adjust_biomes": self.biomes, "lake_min_cells": 10**9,
                "adjust_polities": self.polities if self.realms else None,
                "adjust_world": self.name_world if self.realms or self.rivers else None}

    def px(self, lon, lat) -> tuple[np.ndarray, np.ndarray]:
        x = (np.asarray(lon, dtype=float) - self.lon_w) / self.lon_t * self.w_px
        y = (self.lat_n - np.asarray(lat, dtype=float)) / self.lat_t * self.h_px
        return np.clip(x, 0, self.w_px - 1).astype(int), np.clip(y, 0, self.h_px - 1).astype(int)

    def lonlat(self, x: float, y: float) -> tuple[float, float]:
        return self.lon_w + x / self.w_px * self.lon_t, self.lat_n - y / self.h_px * self.lat_t

    def near_desert(self) -> np.ndarray:
        """Where the picture has desert within ``DESERT_NEAR_KM``."""
        if getattr(self, "_near_desert", None) is None:
            from scipy import ndimage as ndi
            far = ndi.distance_transform_edt(self.kinds != DESERT) * self.km_px
            self._near_desert = far <= DESERT_NEAR_KM
        return self._near_desert

    def kind(self, lon, lat) -> np.ndarray:
        x, y = self.px(lon, lat)
        return self.kinds[y, x]

    # ------------------------------------------------------------------ generator hooks
    def heights(self, lon, lat, h) -> np.ndarray:
        x, y = self.px(lon, lat)
        k = self.kinds[y, x]
        wiggle = (np.asarray(h, dtype=float) - 50) / 50  # the generated terrain's own rise and fall, -1..1
        out = np.zeros(len(k))
        for kd, base in BASE.items():
            m = k == kd
            out[m] = base + SWING[kd] * wiggle[m]
        m = k == MOUNTAINS
        out[m] += 14 * self.mount[y[m], x[m]]  # the heart of a range is higher than its foothills
        sea = k == WATER
        depth = np.clip(self.sea_km[y[sea], x[sea]] / DEEP_KM, 0, 1)
        out[sea] = 18 - 14 * depth
        out[~sea] = np.maximum(out[~sea], 21)
        if self.channel_km is not None:  # valleys along the picture's rivers
            on = ~sea & (self.channel_km[y, x] <= self.cell_km * 0.6)
            out[on] = 21 + (out[on] - 21) * CHANNEL_SHARE
        return np.clip(np.round(out), 0, 100)

    def rain(self, lon, lat, rain) -> np.ndarray:
        k = self.kind(lon, lat)
        out = np.asarray(rain, dtype=float).copy()
        for kd, f in RAIN.items():
            out[k == kd] *= f
        return out

    def biomes(self, lon, lat, biome) -> np.ndarray:
        k = self.kind(lon, lat)
        lat = np.asarray(lat, dtype=float)
        out = np.asarray(biome).copy()
        land = out != 0
        cold = lat > COLD_LAT
        out[land & (k != ICE) & (out == 11)] = 10  # glaciers only where the picture has ice; high ground is bare
        out[land & (k == ICE)] = 11
        out[land & (k == DESERT)] = np.where(cold, 2, 1)[land & (k == DESERT)]
        out[land & (k == SCRUB)] = 4
        # open land: forests only where the picture paints them (taiga in the far north is tundra)
        grass = land & (k == GRASS)
        out[grass & ~np.isin(out, (3, 4, 10, 12))] = 4
        out[grass & (np.asarray(biome) == 9) & cold] = 10
        # bare heights, as the picture draws them: no woods, and desert only beside the picture's own
        x, y = self.px(lon, lat)
        dry = self.near_desert()[y, x]
        high = land & np.isin(k, (HILLS, MOUNTAINS)) & (np.isin(out, WOODS) | (np.isin(out, (1, 2)) & ~dry))
        out[high] = np.where(cold, 10, 4)[high]
        out[land & (k == FOREST)] = np.where(cold, 9, 6)[land & (k == FOREST)]
        out[land & (k == SWAMP)] = 12
        out[land & (k == JUNGLE)] = 7
        out[land & (k == TUNDRA)] = 10
        return out

    def polities(self, pol, lon, lat, *, nbrs, h):
        """The realms, towns and provinces of ``realms``/``places`` in place of the generated ones."""
        from scipy.spatial import cKDTree
        lon, lat = np.asarray(lon, dtype=float), np.asarray(lat, dtype=float)
        land = np.asarray(h) >= 20
        n = len(land)
        k = math.cos(math.radians(self.lat0))
        idx = np.flatnonzero(land)
        tree = cKDTree(np.c_[lon[idx] * k, lat[idx]])
        towns, pops, ports, used = [], [], [], set()
        realm_of = {r["name"]: i for i, r in enumerate(self.realms)}
        for p in self.places:
            plon, plat = self.lonlat(*p["at"])
            for c in tree.query([plon * k, plat], k=6)[1]:
                cell = int(idx[c])
                if cell not in used:
                    break
            else:
                continue
            used.add(cell)
            towns.append(cell)
            pops.append(float(p.get("pop") or 3.0))
            ports.append(1 if any(not land[j] for j in nbrs[cell]) else 0)
            self._town_cells[cell] = p
        caps = []
        for r in self.realms:
            cap = next((c for c, p in self._town_cells.items() if p["name"] == r["capital"]), None)
            if cap is None:
                raise ValueError(f"{r['name']}: its capital {r['capital']} isn't among the places")
            caps.append(cap)
        # each realm spreads over the land from its towns, nearest first, up to its reach
        km = KM_PER_DEG_LAT
        state = [0] * n
        dist = np.full(n, np.inf)
        pq = []
        for cell, p in self._town_cells.items():
            ri = realm_of.get(p.get("realm") or "")
            if ri is not None:
                dist[cell] = 0
                heapq.heappush(pq, (0.0, cell, ri + 1))
        reach = [0.0] + [float(r.get("reach_km", 150)) for r in self.realms]
        while pq:
            d, a, s = heapq.heappop(pq)
            if d > dist[a] or state[a] and state[a] != s:
                continue
            state[a] = s
            for b in nbrs[a]:
                if not land[b]:
                    continue
                nd = d + math.hypot((lon[a] - lon[b]) * k, lat[a] - lat[b]) * km * (1.6 if h[b] >= 60 else 1.0)
                if nd <= reach[s] and nd < dist[b]:
                    dist[b] = nd
                    heapq.heappush(pq, (nd, b, s))
        # provinces: each town's lands within its realm
        seeds = [[c for c in towns if state[c] == s + 1] for s in range(len(self.realms))]
        for s, cap in enumerate(caps):  # the capital first
            if cap in seeds[s]:
                seeds[s].remove(cap)
            seeds[s].insert(0, cap)
            state[cap] = s + 1
        pid, pq = {}, []
        nxt = 1
        for s in range(len(self.realms)):
            for c in seeds[s]:
                pid[c] = nxt
                heapq.heappush(pq, (0.0, c, nxt, s + 1))
                nxt += 1
        province = [0] * n
        pd = np.full(n, np.inf)
        while pq:
            d, a, p_, s = heapq.heappop(pq)
            if province[a]:
                continue
            province[a] = p_
            for b in nbrs[a]:
                if land[b] and state[b] == s and not province[b]:
                    nd = d + math.hypot((lon[a] - lon[b]) * k, lat[a] - lat[b])
                    if nd < pd[b]:
                        pd[b] = nd
                        heapq.heappush(pq, (nd, b, p_, s))
        order = caps + [t for t in towns if t not in caps]
        info = dict(zip(towns, zip(pops, ports)))
        pol.capitals, pol.state, pol.province, pol.province_seeds = caps, state, province, seeds
        pol.towns = order
        pol.population = [info[t][0] for t in order]
        pol.port = [info[t][1] for t in order]
        return pol

    def name_world(self, raw: dict[str, Any]) -> None:
        """Names from the specs: realms, towns (by their cells), provinces (their towns'), rivers (by their mouths)."""
        pack = raw["pack"]
        for i, r in enumerate(self.realms):
            s = pack["states"][i + 1]
            form = r.get("form") or s.get("form") or "Realm"
            s.update(name=r["name"], fullName=r.get("fullName") or r["name"], form=form, formName=form)
            if r.get("color"):
                s["color"] = r["color"]
        names = {c: p["name"] for c, p in self._town_cells.items()}
        for b in pack["burgs"]:
            if isinstance(b, dict) and b.get("cell") in names:
                b["name"] = names[b["cell"]]
        burgs = {b["i"]: b for b in pack["burgs"] if isinstance(b, dict)}
        for p in pack["provinces"]:
            if isinstance(p, dict) and p.get("burg") in burgs:
                town = burgs[p["burg"]]["name"]
                p.update(name=town, formName="Lands", fullName=f"The lands of {town}")
        if self.rivers or self.realms:
            cells = pack["cells"]
            W, H = raw["info"]["width"], raw["info"]["height"]
            for rv in pack.get("rivers") or []:
                if isinstance(rv, dict):
                    rv["name"] = ""
            kx = math.cos(math.radians(self.lat0))

            def km(c, wlon, wlat):
                x, y = cells[c]["p"]
                rlon, rlat = self.lon_w + x / W * self.lon_t, self.lat_n - y / H * self.lat_t
                return math.hypot((rlon - wlon) * kx, rlat - wlat) * KM_PER_DEG_LAT

            for want in self.rivers:
                passes = "at" in want
                wlon, wlat = self.lonlat(*(want["at"] if passes else want["mouth"]))
                best, bd = None, RIVER_NEAR_KM if passes else 80.0
                for rv in pack.get("rivers") or []:
                    if not isinstance(rv, dict) or not rv.get("cells") or rv.get("named"):
                        continue
                    if passes:  # any river, a tributary too, by how near it runs
                        d = min(km(c, wlon, wlat) for c in rv["cells"] if 0 <= c < len(cells))
                    elif rv.get("parent"):
                        continue
                    else:
                        d = km(rv["cells"][-1], wlon, wlat)
                    if d < bd:
                        best, bd = rv, d
                if best is not None:
                    best["name"] = want["name"]
                    best["named"] = True
