"""Shaped lands: the DM's own countries in the world round a region (``outer``), laid out as their notes describe.

A world's ``<atlas>/lands.json`` lists lands, each a box on the planet (``centre`` lon/lat, ``size_km`` east-west and
north-south) and what lies in it, by side::

    {"name": "Kai'Sharn", "centre": [25, 27.5], "size_km": [2200, 1700],
     "mountains": {"side": "north", "depth": 0.28, "gap": "east"},   # a high wall along one side (snow on its peaks)
     "river": {"name": "Celestial River", "from": "west", "to": "east", "fork": -0.35},
     "coast": {"side": "east", "at": 0.72, "islands": true},          # sea beyond this share of the box
     "highlands": {"side": "west"}, "dry": {"side": "west", "share": 0.45},
     "desert": {"side": "south"}, "peaks": [[0.25, -0.38]],         # lone mountains, in box units
     "states": [{"name": "Kai'Sharn", "fullName": "Empire of Kai'Sharn", "capital": "Xianzheng"},
                {"name": "Stoneheart", "fullName": "Kingdom of the Mountain Dwarves", "where": "mountains",
                 "capital": "Stoneheart Citadel", "syllables": [...]}],
     "syllables": ["xian", "zheng", ...],                             # the land's own tongue for its towns and rivers
     "places": [{"name": "Xianzheng", "at": [0.0, 0.12]}, ...]}       # towns put where the notes say (box units)

Box units: ``u`` -1 (west) .. 1 (east), ``v`` -1 (south) .. 1 (north). The land is drawn into the generator's heights
(``heights``, after the region's own sea is carved: the sea kept round the region always wins), its rain
(``rain``: dry sides, a wet valley; the climate then makes the biomes, and height makes the snow), and its names
(``name_world``: a realm per state, the land's tongue for towns and rivers, its places where the notes put them). The
same seed and file always make the same land; no file changes nothing.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import numpy as np

from atlas import cartography as carto

FILE = "lands.json"
FEATHER = 0.22        # the last share of the box (each side) blends into the land round it
SEA_H, LAND_H = 6.0, 33.0
RIDGE_H = 92.0        # the mountains' crest: about 3.5 km, so tundra and ice on the peaks (climate.temperature)
VALLEY_KM = 110.0     # the river valley's floor, either side of its line
BANK_KM = 260.0       # ... and its slopes
PEAK_KM = 70.0        # a lone mountain's radius
PEAK_H = 84.0
PLACE_KM = 300.0      # a place takes the nearest generated town within this, else a town is made for it
CLEAR_KM = 550.0     # the sea round the region: no land is drawn within this of its coast (outer.HARD_RING_KM + a bit)
CLEAR_FADE_KM = 200.0
SIDES = {"north": (0, 1), "south": (0, -1), "east": (1, 0), "west": (-1, 0)}


def load(folder: Path | None) -> list[dict[str, Any]]:
    """The world's shaped lands (``<atlas>/lands.json``), or none."""
    if folder is None:
        return []
    p = Path(folder) / FILE
    if not p.exists():
        return []
    d = json.loads(p.read_text(encoding="utf-8"))
    return list(d.get("lands", d) if isinstance(d, dict) else d)


def stamp(lands: list[dict[str, Any]]) -> str | None:
    """What the lands are, as a short hash (None for none): a world round a region made under other lands is made
    again."""
    if not lands:
        return None
    return hashlib.sha1(json.dumps(lands, sort_keys=True).encode()).hexdigest()[:12]


def _side(d: dict[str, Any] | None, u, v):
    """How far into a side (0 at the far side, 1 at its own edge) each point is."""
    sx, sy = SIDES[(d or {}).get("side", "north")]
    return (u * sx + v * sy + 1) / 2


def _smooth(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


class Land:
    def __init__(self, spec: dict[str, Any], seed: int):
        self.spec = spec
        self.seed = seed + int(hashlib.sha1(spec.get("name", "").encode()).hexdigest()[:6], 16)
        self.lon0, self.lat0 = map(float, spec["centre"])
        self.wkm, self.hkm = map(float, spec["size_km"])

    # --- where things are --------------------------------------------------------------------------------------
    def uv(self, lon, lat):
        lon, lat = np.asarray(lon, dtype=float), np.asarray(lat, dtype=float)
        dl = (lon - self.lon0 + 180) % 360 - 180
        x = dl * 111.32 * math.cos(math.radians(self.lat0))
        y = (lat - self.lat0) * 111.32
        return x / (self.wkm / 2), y / (self.hkm / 2)

    def lonlat(self, u: float, v: float) -> tuple[float, float]:
        x, y = u * self.wkm / 2, v * self.hkm / 2
        return (self.lon0 + x / (111.32 * math.cos(math.radians(self.lat0))), self.lat0 + y / 111.32)

    def _noise(self, lon, lat, salt: int, scales=((900, 0.5), (300, 0.3), (100, 0.2))):
        from atlas.outer import _xyz
        x, y, z = _xyz(lon, lat)
        return carto.value_noise3(x, y, z, self.seed + salt, scales)

    def weight(self, u, v, lon, lat):
        """1 inside the land, fading over its edge band (wobbled, so the border isn't a box)."""
        wob = (self._noise(lon, lat, 1, ((700, 0.6), (250, 0.4))) - 0.5) * 0.25
        edge = 1 - np.maximum(np.abs(u), np.abs(v)) + wob
        return _smooth(edge / FEATHER)

    def valley_v(self, u):
        """Where the river runs (v) along u: a wide meander."""
        r = self.spec.get("river") or {}
        base = float(r.get("v", 0.0))
        return base + 0.10 * np.sin(np.asarray(u, dtype=float) * 2.3 + 0.7) + 0.05 * np.sin(np.asarray(u, dtype=float) * 5.1 + 2.0)

    def coast_u(self, v, lon=None, lat=None):
        c = self.spec.get("coast")
        if not c:
            return None
        at = float(c.get("at", 0.72))
        bay = 0.06 * np.sin(np.asarray(v, dtype=float) * 4.0 + 1.3)
        if lon is not None:
            bay = bay + (self._noise(lon, lat, 3, ((250, 0.6), (80, 0.4))) - 0.5) * 0.12
        return at + bay

    # --- the generator's hooks ---------------------------------------------------------------------------------
    def _sea_reach(self) -> float:
        """How far past the box (box units, along the coast's side) the land's own sea goes."""
        c = self.spec.get("coast") or {}
        sx, sy = SIDES[c.get("side", "east")]
        half = self.wkm / 2 if sx else self.hkm / 2
        return 1.0 + float(c.get("sea_km", 0.0)) / half

    def heights(self, lon, lat, h, clear) -> np.ndarray:
        """The land drawn into heights ``h`` (0..100, sea below 20). ``clear``: 0 where the region's sea must stay."""
        h = np.asarray(h, dtype=float)
        u, v = self.uv(lon, lat)
        s = self.spec
        c = s.get("coast")
        box = (np.abs(u) < 1.0) & (np.abs(v) < 1.0)
        inside = box.copy()
        if c:  # the sea goes on past the coast's side of the box
            sx, sy = SIDES[c.get("side", "east")]
            a, b = u * sx + v * sy, v * abs(sx) + u * abs(sy)
            inside |= (np.abs(b) < 1.0) & (a > -1.0) & (a < self._sea_reach())
        if not inside.any():
            return h
        idx = np.flatnonzero(inside)
        U, V, LO, LA = u[idx], v[idx], np.asarray(lon, dtype=float).ravel()[idx], np.asarray(lat, dtype=float).ravel()[idx]
        n1 = self._noise(LO, LA, 11)
        t = LAND_H + (n1 - 0.5) * 8
        if s.get("highlands"):
            t = t + 15 * _smooth((_side(s["highlands"], U, V) - 0.55) / 0.35)
        if s.get("desert"):
            t = t - 3 * _smooth((_side(s["desert"], U, V) - 0.6) / 0.3)
        r = s.get("river")
        dist_km = None
        if r:  # a valley falling all the way to the river's mouth, below the land either side
            dist_km = np.abs(V - self.valley_v(U)) * self.hkm / 2
            sx, sy = SIDES[r.get("to", "east")]
            down = np.clip((U * sx + V * sy + 1) / 2, 0, 1)  # 0 at the source side, 1 at the mouth
            floor = 36.0 - 14.0 * down
            bank = _smooth((dist_km - VALLEY_KM) / BANK_KM)
            t = floor * (1 - bank) + np.maximum(t, floor + 4) * bank
        m = s.get("mountains")
        if m:
            depth = float(m.get("depth", 0.28))
            into = (_side(m, U, V) - (1 - depth)) / depth  # 0 at the foothills, 1 at the box's edge
            ridged = 1 - np.abs(self._noise(LO, LA, 21, ((260, 0.6), (90, 0.4))) * 2 - 1)
            crest = np.exp(-((into - 0.55) / 0.33) ** 2)
            mount = 55 + (RIDGE_H - 55) * crest * (0.65 + 0.35 * ridged)
            wall = _smooth(into / 0.25)
            if m.get("gap"):  # the mountains stop short of that side: a pass round them
                gx, gy = SIDES[m["gap"]]
                wall = wall * _smooth((0.8 - (U * gx + V * gy)) / 0.2)
            if dist_km is not None:
                wall = wall * _smooth((dist_km - VALLEY_KM) / BANK_KM)
            t = t * (1 - wall) + mount * wall
        for pu, pv in s.get("peaks") or []:
            dkm = np.hypot((U - pu) * self.wkm / 2, (V - pv) * self.hkm / 2)
            t = np.maximum(t, LAND_H + (PEAK_H - LAND_H) * np.exp(-(dkm / PEAK_KM) ** 2))
        keep = np.asarray(clear, dtype=float).ravel()[idx]
        out = h.copy().ravel()
        wl = np.where(box[idx], self.weight(U, V, LO, LA), 0.0) * keep
        out[idx] = out[idx] * (1 - wl) + t * wl
        if c:  # the sea: from the coast out past the box, fading only at its far end and its ends along the coast
            sx, sy = SIDES[c.get("side", "east")]
            a, b = U * sx + V * sy, V * abs(sx) + U * abs(sy)
            cu = self.coast_u(b, LO, LA)
            sea = _smooth((a - cu) / 0.04)
            if c.get("islands"):
                isl = self._noise(LO, LA, 31, ((160, 0.7), (60, 0.3)))
                sea = sea * (1 - _smooth((isl - 0.66) / 0.05) * _smooth((a - cu - 0.04) / 0.05))
            wob = (self._noise(LO, LA, 2, ((700, 0.6), (250, 0.4))) - 0.5) * 0.25
            ws = _smooth((np.minimum(1 - np.abs(b), self._sea_reach() - a) + wob) / FEATHER) * keep
            out[idx] = out[idx] * (1 - sea * ws) + SEA_H * sea * ws
        out[idx] = np.clip(out[idx], 0, 100)
        return out.reshape(h.shape)

    def rain(self, lon, lat, rain) -> np.ndarray:
        """The land's rain (``rain``, 1 = the world's land average) with its dry sides (desert, steppe) and a wet
        valley, in place of the belt's own."""
        rain = np.asarray(rain, dtype=float)
        u, v = self.uv(lon, lat)
        inside = (np.abs(u) < 1.0) & (np.abs(v) < 1.0)
        if not inside.any():
            return rain
        idx = np.flatnonzero(inside)
        U, V = u[idx], v[idx]
        LO, LA = np.asarray(lon, dtype=float).ravel()[idx], np.asarray(lat, dtype=float).ravel()[idx]
        s = self.spec
        # the land's own rain (1 = the world's land average: temperate forest), a little patchy, whatever belt it's in
        k = float(s.get("rain", 1.0)) * (0.85 + 0.3 * self._noise(LO, LA, 41, ((500, 0.6), (150, 0.4))))
        if s.get("desert"):
            k = k * (1 - 0.92 * _smooth((_side(s["desert"], U, V) - 0.62) / 0.25))
        if s.get("dry"):
            k = k * (1 - float(s["dry"].get("share", 0.45)) * _smooth((_side(s["dry"], U, V) - 0.6) / 0.3))
        if s.get("river"):
            dkm = np.abs(V - self.valley_v(U)) * self.hkm / 2
            k = k * (1 + 0.25 * np.exp(-(dkm / (VALLEY_KM + BANK_KM)) ** 2))
        w = self.weight(U, V, LO, LA)
        out = rain.copy().ravel()
        out[idx] = out[idx] * (1 - w) + k * w
        return out.reshape(rain.shape)

    def mountains_at(self, u, v) -> np.ndarray:
        m = self.spec.get("mountains")
        if not m:
            return np.zeros_like(np.asarray(u, dtype=float), dtype=bool)
        return _side(m, u, v) > 1 - float(m.get("depth", 0.28)) * 0.75


class Shaper:
    """Every shaped land of a world, for the generator."""

    def __init__(self, lands: list[dict[str, Any]], seed: int, clear=None):
        self.lands = [Land(copy.deepcopy(s), seed) for s in lands]  # its own copies: the caller's stay as given
        self.stamp = stamp(lands)
        self.clear = clear  # (lon, lat) -> km from the region's coast (no wobble): its sea is never drawn over

    def _clear(self, lon, lat):
        if self.clear is None:
            return np.ones(np.asarray(lon).shape)
        d = self.clear(lon, lat)
        return _smooth((np.asarray(d) - CLEAR_KM) / CLEAR_FADE_KM).reshape(np.asarray(lon).shape)

    def heights(self, lon, lat, h):
        clear = self._clear(lon, lat)
        for land in self.lands:
            h = land.heights(lon, lat, h, clear)
        return h

    def rain(self, lon, lat, rain):
        for land in self.lands:
            rain = land.rain(lon, lat, rain)
        return rain

    def frame_meta(self, cultures: dict[int, list[str]]) -> dict[str, Any]:
        """What blocks need to follow the lands: their tongues (by culture id) and their places."""
        return {"names": {str(k): v for k, v in cultures.items()},
                "places": [{"name": p["name"], "lon": round(lon, 4), "lat": round(lat, 4), "kind": p.get("kind", "city")}
                           for land in self.lands for p in land.spec.get("places") or []
                           for lon, lat in [land.lonlat(*p["at"])]]}

    def name_world(self, raw: dict[str, Any]) -> dict[int, list[str]]:
        """Name the generated world inside the lands (in place): a realm per state, a culture with the land's tongue,
        its towns, its river, its places put where the notes say. Returns the new cultures' tongues by id."""
        import random
        mc, info, pack = raw["mapCoordinates"], raw["info"], raw["pack"]
        W, H = info["width"], info["height"]
        cells = pack["cells"]
        lon = np.array([mc["lonW"] + c["p"][0] / W * mc["lonT"] for c in cells])
        lat = np.array([mc["latN"] - c["p"][1] / H * mc["latT"] for c in cells])
        land_cell = np.array([c.get("h", 0) >= 20 for c in cells])
        states, cultures, burgs = pack["states"], pack["cultures"], pack["burgs"]
        tongues: dict[int, list[str]] = {}
        for land in self.lands:
            s = land.spec
            u, v = land.uv(lon, lat)
            inside = land_cell & (np.maximum(np.abs(u), np.abs(v)) < 1.0)
            if not inside.any():
                continue
            rng = random.Random(land.seed)
            # the land's peoples and realms
            groups = []
            for st in s.get("states") or [{"name": s.get("name", "Land"), "fullName": s.get("name", "Land")}]:
                where = inside & (land.mountains_at(u, v) if st.get("where") == "mountains" else True)
                groups.append((st, where))
            taken = np.zeros(len(cells), dtype=bool)
            for st, where in sorted(groups, key=lambda g: g[0].get("where") is None):  # the narrow ones first
                where = where & ~taken
                taken |= where
                ci = len(cultures)
                tongue = st.get("syllables") or s.get("syllables") or []
                cultures.append({"i": ci, "name": st.get("people") or st["name"], "base": 0, "removed": False})
                if tongue:
                    tongues[ci] = tongue
                si = len(states)
                states.append({"i": si, "name": st["name"], "fullName": st.get("fullName") or st["name"],
                               "color": st.get("color") or ("#b8860b" if si % 2 else "#a33b3b"), "culture": ci,
                               "capital": 0, "removed": False, "diplomacy": []})
                for i in np.flatnonzero(where):
                    cells[i]["state"], cells[i]["culture"] = si, ci
                st["_i"], st["_c"] = si, ci
            # towns inside: the land's tongue, its realm; a capital of another realm stops being one
            for b in burgs[1:] if burgs and not isinstance(burgs[0], dict) else burgs:
                if not isinstance(b, dict) or b.get("removed") or b.get("i", 0) == 0:
                    continue
                c = b.get("cell")
                if c is None or not inside[c]:
                    continue
                b["state"], b["culture"] = cells[c]["state"], cells[c]["culture"]
                b["capital"] = 0
                syl = tongues.get(b["culture"]) or s.get("syllables")
                if syl:
                    reserved = {p["name"] for p in s.get("places") or []}
                    b["name"] = "".join(rng.choice(syl) for _ in range(2)).capitalize()
                    while b["name"] in reserved:
                        b["name"] = "".join(rng.choice(syl) for _ in range(2)).capitalize()
            # places where the notes put them: the nearest town moves there (or a town is made), named
            live = [b for b in burgs if isinstance(b, dict) and b.get("i") and not b.get("removed")]
            pos = {b["i"]: (b["x"], b["y"]) for b in live}
            used: set[int] = set()
            for p in s.get("places") or []:
                plon, plat = land.lonlat(*p["at"])
                d = (lon - plon) ** 2 + (lat - plat) ** 2
                d[~land_cell] = np.inf
                cell = int(np.argmin(d))
                cx, cy = cells[cell]["p"]
                cand = [b for b in live if b["i"] not in used and b.get("cell") is not None and inside[b["cell"]]]
                near = min(cand, key=lambda b: (pos[b["i"]][0] - cx) ** 2 + (pos[b["i"]][1] - cy) ** 2, default=None)
                far = near is None or math.hypot(lon[near["cell"]] - plon, lat[near["cell"]] - plat) * 111.32 > PLACE_KM
                if far:  # no town near enough to move there: a new one
                    if cells[cell].get("burg"):
                        continue
                    near = {"i": len(burgs), "cell": cell, "x": cx, "y": cy, "name": p["name"], "population": 6.0,
                            "capital": 0, "port": 0, "type": "Generic", "feature": cells[cell].get("f", 1)}
                    burgs.append(near)
                    live.append(near)
                    pos[near["i"]] = (cx, cy)
                used.add(near["i"])
                if cells[cell].get("burg") not in (None, 0, near["i"]):
                    continue  # another town stands on that very cell
                if cells[near["cell"]].get("burg") == near["i"]:
                    cells[near["cell"]]["burg"] = 0
                cells[cell]["burg"] = near["i"]
                near.update(cell=cell, x=cx, y=cy, name=p["name"], state=cells[cell]["state"],
                            culture=cells[cell]["culture"], port=near.get("port", 0) if p.get("kind") != "port" else 1)
                for st, _ in groups:
                    if st.get("capital") == p["name"]:
                        near["capital"] = 1
                        states[st["_i"]]["capital"] = near["i"]
            # other realms whose capitals were taken: the biggest town they still have, else they're gone
            for st in states:
                if not isinstance(st, dict) or not st.get("i") or st.get("removed"):
                    continue
                cap = next((b for b in live if b["i"] == st.get("capital")), None)
                if cap is not None and cap.get("state") == st["i"] and cap.get("capital"):
                    continue
                mine = [b for b in live if b.get("state") == st["i"]]
                if not mine:
                    st["removed"] = True
                    continue
                best = max(mine, key=lambda b: b.get("population") or 0)
                best["capital"] = 1
                st["capital"] = best["i"]
            # the river: the generated one that runs most along the valley takes its name
            r = s.get("river") or {}
            if r.get("name"):
                vv = land.valley_v(u)
                along = inside & (np.abs(v - vv) * land.hkm / 2 < VALLEY_KM + BANK_KM / 2)
                best, score = None, 0
                for rv in pack.get("rivers") or []:
                    if not isinstance(rv, dict) or not rv.get("cells"):
                        continue
                    cs = [c for c in rv["cells"] if c < len(cells)]
                    sx, sy = SIDES[r.get("to", "east")]
                    mouth = cs[-1]
                    if (u[mouth] * sx + v[mouth] * sy) < 0.3:
                        continue  # it doesn't run out on the mouth's side
                    k = int(along[cs].sum())
                    if k > score:
                        best, score = rv, k
                if best is not None:
                    best["name"] = r["name"]
                    best["named"] = True
        return tongues


def frame_shaper(folder: Path | None, seed: int, clear=None) -> Shaper | None:
    lands = load(folder)
    return Shaper(lands, seed, clear) if lands else None
