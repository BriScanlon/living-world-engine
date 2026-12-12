"""Villages and hamlets for the atlas: the small places between the towns, drawn on the map only (#72).

They are not graph documents: no one in a forecast lives in them, so they cost the simulation nothing. They are
made from the atlas layers already on disk (relief cells, towns, roads, rivers, coast), so any world gets them, an
old import included, and the same layers always give the same villages.

Placement: each land cell gets candidate spots in proportion to how good its land is (biome and height, as the
world generator's habitability) and how settled its stretch is (smooth noise: busy vales, empty wilds); a spot near a
road, a river or the coast ranks higher, and spots are taken best first, each keeping its own room (less on good,
settled land, along roads and rivers and near towns, with some randomness) and clear of the towns. Some villages get
a hamlet or two close by. Names are made from pieces of the nearby towns' names, so a
village sounds like the people around it.
"""
from __future__ import annotations

import json
import math
import random
import re
from pathlib import Path
from typing import Any

import numpy as np
from shapely.geometry import LineString, MultiLineString, Point, shape
from shapely.ops import unary_union
from shapely.prepared import prep

from atlas import cartography as carto

# How good the land is to farm, by biome (as worldgen.polities.BIOME_HAB): glaciers and hot deserts stay empty
BIOME_HAB = {1: 0.1, 2: 0.15, 3: 0.6, 4: 0.9, 5: 0.8, 6: 1.0, 7: 0.5, 8: 0.75, 9: 0.45, 10: 0.1, 11: 0.0, 12: 0.3}
SPACING_KM = 8.0  # a village's elbow room on good land in a settled stretch: about two hours' walk
TOWN_CLEAR_KM = 4.0  # no village right under a town's walls
ROAD_KM, RIVER_KM, COAST_KM = 2.5, 2.0, 3.0  # "near" a road, a river, the coast
MAX_VILLAGES = 16000  # ~2.8 MB of GeoJSON, ~0.4 MB gzipped
VILLAGE_SHARE = 0.4  # the better-placed ones are villages, the rest hamlets
# Not a lattice: settlement comes in patches (noise over ~60 km and ~20 km: settled vales, empty wilds), crowds along
# roads and rivers and round the towns, and hamlets huddle near villages.
SETTLED_OCTAVES = ((60.0, 0.65), (20.0, 0.35))
NEAR_TOWN_KM = 18.0
HAMLETS_NEAR = (0.45, 0.2)  # chance a village has a hamlet close by, and a second
HAMLET_KM = (1.5, 3.5)  # how far from its village
MIN_GAP_KM = 1.2

_VOWELS = "aeiouy"
_ONSETS = {"st", "th", "sh", "ch", "wh", "br", "dr", "gr", "kr", "tr", "fr", "pr", "bl", "gl", "kl", "qu", "sk", "sl",
           "sp", "sw", "tw", "thr", "str"}


def syllables(name: str) -> list[str]:
    """A name's syllables, roughly: "Halfordthorp" -> ["hal", "ford", "thorp"], "Brinstead" -> ["brin", "stead"],
    "Thorpmere" -> ["thorp", "mere"] (a final silent e stays with its syllable)."""
    word = re.sub(r"[^a-z]", "", name.lower())
    groups = [(m.start(), m.end()) for m in re.finditer(r"[aeiouy]+", word)]
    if word.endswith("e") and len(groups) > 1 and groups[-1] == (len(word) - 1, len(word)) \
            and groups[-2][1] < len(word) - 1:
        groups.pop()  # "mere", "stede": one syllable
    if not groups:
        return [word] if word else []
    cuts = []
    for (_, end), (start, _) in zip(groups, groups[1:]):
        cluster = word[end:start]
        onset = next((cluster[i:] for i in range(len(cluster)) if cluster[i:] in _ONSETS), cluster[-1:])
        cuts.append(start - len(onset))
    bounds = [0] + cuts + [len(word)]
    return [word[a:b] for a, b in zip(bounds, bounds[1:]) if b > a]


_STUTTER = re.compile(r"(.)\1\1|([a-z]{2})\2")


def make_name(rng: random.Random, pool: list[list[str]], taken: set[str], tries: int = 60) -> str | None:
    """A new name from the syllables of nearby town names: the start of one and the end of another."""
    pool = [p for p in pool if p]
    if not pool:
        return None
    choice, randint, rand = rng.choice, rng.randint, rng.random  # hot: ~20k calls a world block (#128)
    for _ in range(tries):
        a, b = choice(pool), choice(pool)
        head = a[:randint(1, max(1, len(a) - 1))]
        tail = b[-randint(1, max(1, min(2, len(b) - 1))):] if len(b) > 1 else b
        parts = head + tail
        if rand() < 0.2 and len("".join(parts)) <= 6:
            parts = parts + [choice(pool)[-1]]
        if len(parts) > 3:
            continue
        word = "".join(parts)
        if not (4 <= len(word) <= 12):
            continue
        if any(x == y for x, y in zip(parts, parts[1:])) or _STUTTER.search(word):
            continue  # "Makaka", "Tototona"
        name = word.capitalize()
        if name.lower() not in taken:
            taken.add(name.lower())
            return name
    return None


def _lines(features: list[dict[str, Any]]):
    geoms = [shape(f["geometry"]) for f in features if f.get("geometry")]
    geoms = [g for g in geoms if isinstance(g, (LineString, MultiLineString)) and not g.is_empty]
    return unary_union(geoms) if geoms else None


def find_villages(layers: dict[str, Any], seed: int) -> list[dict[str, Any]]:
    """Village and hamlet points for a world's layers (``relief``, ``burgs``, ``roads``, ``rivers``, ``land``):
    GeoJSON features with ``name``, ``kind`` (village | hamlet), ``near`` (the nearest town) and ``near_km``."""
    feats = lambda k: (layers.get(k) or {}).get("features", [])  # noqa: E731
    relief, burgs = feats("relief"), feats("burgs")
    land_geoms = [shape(f["geometry"]).buffer(0) for f in feats("land") if f.get("geometry")]
    if not relief or not land_geoms:
        return []
    land_ll = unary_union(land_geoms)
    lat0 = (land_ll.bounds[1] + land_ll.bounds[3]) / 2
    kmf = carto.KmFrame(lat0)
    land = kmf.to_km(land_ll).simplify(0.5)
    land_p = prep(land)
    coast_p = prep(land.boundary.buffer(COAST_KM))
    roads, rivers = _lines(feats("roads")), _lines(feats("rivers"))
    near_road = prep(kmf.to_km(roads).buffer(ROAD_KM)) if roads is not None else None
    near_river = prep(kmf.to_km(rivers).buffer(RIVER_KM)) if rivers is not None else None

    cells = np.array([[f["geometry"]["coordinates"][0] * kmf.kx, f["geometry"]["coordinates"][1] * kmf.ky]
                      for f in relief])
    cell_km = math.sqrt(land.area / max(1, len(relief)))
    towns = [(f["geometry"]["coordinates"][0] * kmf.kx, f["geometry"]["coordinates"][1] * kmf.ky,
              f["properties"].get("name") or "") for f in burgs]
    town_xy = np.array([(x, y) for x, y, _ in towns]) if towns else np.zeros((0, 2))

    rng = random.Random(seed)
    settled_at = lambda xs, ys: carto.value_noise(xs, ys, seed, SETTLED_OCTAVES)  # noqa: E731
    # candidate spots: more on better land, and many more in the settled stretches
    cand: list[tuple[float, float, float]] = []  # (habitability, x, y)
    per_cell = (cell_km / SPACING_KM) ** 2
    cell_settled = settled_at(cells[:, 0], cells[:, 1]) if len(cells) else np.zeros(0)
    for (cx, cy), f, st in zip(cells, relief, cell_settled):
        p = f["properties"]
        h = int(p.get("h", 0))
        hab = BIOME_HAB.get(int(p.get("b", 0)), 0.3) * (1 - min(0.85, max(0.0, (h - 45) / 55)))
        if hab <= 0.05:
            continue
        n = per_cell * hab * (0.1 + 3.2 * float(st) ** 2)
        k = int(n) + (rng.random() < n - int(n))
        for _ in range(k):
            cand.append((hab, cx + (rng.random() - 0.5) * cell_km, cy + (rng.random() - 0.5) * cell_km))
    # each spot: how good it is, and how much room it wants (less where the land is good and settled, along a road
    # or river and near a town; uneven, as real parishes are)
    scored = []
    settled = settled_at(np.array([c[1] for c in cand]), np.array([c[2] for c in cand])) if cand else []
    for (hab, x, y), st in zip(cand, settled):
        pt = Point(x, y)
        if not land_p.contains(pt):
            continue
        road = bool(near_road and near_road.contains(pt))
        river = bool(near_river and near_river.contains(pt))
        coast = coast_p.contains(pt)
        town_km = float(np.hypot(town_xy[:, 0] - x, town_xy[:, 1] - y).min()) if len(town_xy) else 1e9
        room = SPACING_KM * (1.35 - 0.45 * min(1.0, hab)) * (1.6 - 1.0 * float(st)) * rng.uniform(0.7, 1.3)
        room *= (0.75 if road or river else 1.0) * (0.7 if town_km < NEAR_TOWN_KM else 1.0)
        score = hab + 0.45 * road + 0.3 * river + 0.12 * coast + 0.5 * float(st) + rng.random() * 0.35
        scored.append((score, x, y, max(MIN_GAP_KM * 2, room)))
    scored.sort(key=lambda c: -c[0])

    # best first, each keeping its room from the others (a grid of buckets for the distance checks)
    def pick(stretch: float) -> list[tuple[float, float, float, str]]:
        g = max(SPACING_KM * 2.6 * stretch, TOWN_CLEAR_KM)
        grid: dict[tuple[int, int], list[tuple]] = {}
        for tx, ty, _ in towns:
            grid.setdefault((int(tx // g), int(ty // g)), []).append((tx, ty, None))

        def clear(x: float, y: float, room: float | None) -> bool:
            ix, iy = int(x // g), int(y // g)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for qx, qy, qroom in grid.get((ix + dx, iy + dy), ()):
                        d = math.hypot(qx - x, qy - y)
                        if qroom is None:  # a town
                            if d < TOWN_CLEAR_KM:
                                return False
                        elif d < (MIN_GAP_KM if room is None else (room + qroom) / 2):
                            return False
            return True

        got = []
        for s, x, y, room in scored:
            room *= stretch
            if clear(x, y, room):
                grid.setdefault((int(x // g), int(y // g)), []).append((x, y, room))
                got.append((s, x, y, "main"))
        if not got:
            return got
        cut = sorted((c[0] for c in got), reverse=True)[max(0, int(len(got) * VILLAGE_SHARE) - 1)]
        out = [(s, x, y, "village" if s >= cut else "hamlet") for s, x, y, _ in got]
        # hamlets huddled near a village
        for s, x, y, kind in list(out):
            if kind != "village":
                continue
            for chance in HAMLETS_NEAR:
                if rng.random() >= chance:
                    break
                ang, dist = rng.uniform(0, 2 * math.pi), rng.uniform(*HAMLET_KM)
                hx, hy = x + dist * math.cos(ang), y + dist * math.sin(ang)
                if land_p.contains(Point(hx, hy)) and clear(hx, hy, None):
                    grid.setdefault((int(hx // g), int(hy // g)), []).append((hx, hy, MIN_GAP_KM))
                    out.append((s - 1.0, hx, hy, "hamlet"))
        return out

    chosen = pick(1.0)
    if len(chosen) > MAX_VILLAGES:  # a big land: everything a little roomier, not only the best land kept
        chosen = pick(math.sqrt(len(chosen) / MAX_VILLAGES) * 1.05)
        chosen = sorted(chosen, key=lambda c: -c[0])[:MAX_VILLAGES]
    if not chosen:
        return []

    # names from the nearest towns' names
    sylls = [syllables(n) for _, _, n in towns]
    taken = {n.lower() for _, _, n in towns if n}
    out = []
    for s, x, y, kind in sorted(chosen, key=lambda c: (round(c[1], 3), round(c[2], 3))):  # stable order for naming
        if len(town_xy):
            d = np.hypot(town_xy[:, 0] - x, town_xy[:, 1] - y)
            order = np.argsort(d)[:6]
            near_i = int(order[0])
            pool = [sylls[int(i)] for i in order]
            near, near_km = towns[near_i][2], float(d[near_i])
        else:
            pool, near, near_km = [], "", 0.0
        name = make_name(rng, pool, taken) or make_name(rng, sylls, taken, 200)  # else from the whole land's
        if not name:
            continue
        lon, lat = x / kmf.kx, y / kmf.ky
        out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(lon, 4), round(lat, 4)]},
                    "properties": {"name": name, "kind": kind, "near": near,
                                   "near_km": round(near_km, 1)}})
    return out


def ensure_villages(folder: Path, slug: str) -> Path | None:
    """``villages.geojson`` in an atlas folder, made from its other layers if it isn't there yet (older imports)."""
    out = folder / "villages.geojson"
    if out.exists():
        return out
    names = ("relief", "burgs", "roads", "rivers", "land")
    if not all((folder / f"{n}.geojson").exists() for n in ("relief", "burgs", "land")):
        return None
    layers = {n: json.loads((folder / f"{n}.geojson").read_text(encoding="utf-8"))
              for n in names if (folder / f"{n}.geojson").exists()}
    fc = {"type": "FeatureCollection", "features": find_villages(layers, carto.seed_of("villages", slug))}
    import os
    import threading
    tmp = out.with_name(f"{out.name}.{os.getpid()}.{threading.get_ident()}.part")  # two makers at once: whole files
    tmp.write_text(json.dumps(fc, separators=(",", ":")), encoding="utf-8")
    tmp.replace(out)
    return out
