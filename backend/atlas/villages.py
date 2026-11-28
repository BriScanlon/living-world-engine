"""Villages and hamlets for the atlas: the small places between the towns, drawn on the map only (#72).

They are not graph documents: no one in a forecast lives in them, so they cost the simulation nothing. They are
made from the atlas layers already on disk (relief cells, towns, roads, rivers, coast), so any world gets them, an
old import included, and the same layers always give the same villages.

Placement: each land cell gets candidate spots in proportion to how good its land is (biome and height, as the
world generator's habitability); a spot near a road, a river or the coast ranks higher, and spots are taken best
first, kept a few km apart and clear of the towns. Names are made from pieces of the nearby towns' names, so a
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
SPACING_KM = 8.0  # villages on the best land: about two hours' walk apart
TOWN_CLEAR_KM = 6.0  # no village right under a town's walls
ROAD_KM, RIVER_KM, COAST_KM = 2.5, 2.0, 3.0  # "near" a road, a river, the coast
MAX_VILLAGES = 16000  # ~2.8 MB of GeoJSON, ~0.4 MB gzipped
VILLAGE_SHARE = 0.4  # the better-placed ones are villages, the rest hamlets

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


def make_name(rng: random.Random, pool: list[list[str]], taken: set[str], tries: int = 60) -> str | None:
    """A new name from the syllables of nearby town names: the start of one and the end of another."""
    pool = [p for p in pool if p]
    if not pool:
        return None
    for _ in range(tries):
        a, b = rng.choice(pool), rng.choice(pool)
        head = a[:rng.randint(1, max(1, len(a) - 1))]
        tail = b[-rng.randint(1, max(1, min(2, len(b) - 1))):] if len(b) > 1 else b
        parts = head + tail
        if rng.random() < 0.2 and len("".join(parts)) <= 6:
            parts = parts + [rng.choice(pool)[-1]]
        word = "".join(parts)
        if not (4 <= len(word) <= 12) or len(parts) > 3:
            continue
        if any(x == y for x, y in zip(parts, parts[1:])) or re.search(r"(.)\1\1|([a-z]{2})\2", word):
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
    # candidate spots: more on better land
    cand: list[tuple[float, float, float]] = []  # (score, x, y)
    per_cell = (cell_km / SPACING_KM) ** 2
    for (cx, cy), f in zip(cells, relief):
        p = f["properties"]
        h = int(p.get("h", 0))
        hab = BIOME_HAB.get(int(p.get("b", 0)), 0.3) * (1 - min(0.85, max(0.0, (h - 45) / 55)))
        if hab <= 0.05:
            continue
        n = per_cell * hab * 1.6
        k = int(n) + (rng.random() < n - int(n))
        for _ in range(k):
            x = cx + (rng.random() - 0.5) * cell_km
            y = cy + (rng.random() - 0.5) * cell_km
            cand.append((hab + rng.random() * 0.35, x, y))
    # what makes a spot better: a road, a river, the sea
    scored = []
    for s, x, y in cand:
        pt = Point(x, y)
        if not land_p.contains(pt):
            continue
        road = bool(near_road and near_road.contains(pt))
        river = bool(near_river and near_river.contains(pt))
        coast = coast_p.contains(pt)
        scored.append((s + 0.45 * road + 0.3 * river + 0.12 * coast, x, y, road or river))
    scored.sort(key=lambda c: -c[0])

    # best first, kept apart (a grid of buckets for the distance checks)
    def pick(spacing: float) -> list[tuple[float, float, float]]:
        g = max(spacing, TOWN_CLEAR_KM)
        grid: dict[tuple[int, int], list[tuple]] = {}
        for tx, ty, _ in towns:
            grid.setdefault((int(tx // g), int(ty // g)), []).append((tx, ty, "town"))

        def clear(x: float, y: float, gap: float) -> bool:
            ix, iy = int(x // g), int(y // g)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for q in grid.get((ix + dx, iy + dy), ()):
                        if math.hypot(q[0] - x, q[1] - y) < (TOWN_CLEAR_KM if len(q) == 3 else gap):
                            return False
            return True

        got = []
        for s, x, y, on_way in scored:
            if clear(x, y, spacing * (0.75 if on_way else 1.0)):
                grid.setdefault((int(x // g), int(y // g)), []).append((x, y))
                got.append((s, x, y))
        return got

    chosen = pick(SPACING_KM)
    if len(chosen) > MAX_VILLAGES:  # a big land: spread them thinner everywhere, not only on the best land
        chosen = pick(SPACING_KM * math.sqrt(len(chosen) / MAX_VILLAGES) * 1.03)[:MAX_VILLAGES]
    if not chosen:
        return []
    cut = sorted((c[0] for c in chosen), reverse=True)[max(0, int(len(chosen) * VILLAGE_SHARE) - 1)]

    # names from the nearest towns' names
    sylls = [syllables(n) for _, _, n in towns]
    taken = {n.lower() for _, _, n in towns if n}
    out = []
    for s, x, y in sorted(chosen, key=lambda c: (round(c[1], 3), round(c[2], 3))):  # stable order for naming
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
                    "properties": {"name": name, "kind": "village" if s >= cut else "hamlet", "near": near,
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
    tmp = out.with_suffix(".part")
    tmp.write_text(json.dumps(fc, separators=(",", ":")), encoding="utf-8")
    tmp.replace(out)
    return out
