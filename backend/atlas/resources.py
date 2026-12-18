"""Raw materials from the land (economy phase 2, step 1): what each province's ground yields a day.

Read from the atlas's own layers, so nothing is entered by hand: every land cell of ``relief.geojson`` (height ``h``,
Azgaar biome ``b``) yields by its biome (timber from forests, grain and livestock from open and farmed land), its
height (stone, and ore deposits in hills and mountains: iron and stone common, copper and tin less so, silver rare,
gold and gems very rare, seeded by the cell's place so they never move) and its water (fish on the coast, less on
rivers and lakes). Cells are summed into their province (``provinces.geojson`` ``pid`` = ``Province.uid``) and
cached per atlas in ``resources.json`` (rebuilt when the layers change).

Values are gp of goods a day from a fully worked province in steady times; :func:`output` scales them by the
people there to work them (``WORKERS_PER_CELL``) and the province's fortunes. Places the DM marks (a Location whose
``location_type`` is in ``WORKINGS``, with ``produces`` naming what) add ``WORKING_GP`` a day of their material.
The holder takes ``ROYALTY`` of it (simulation.economy): metals and gems were the crown's (a fifth); timber, stone
and fish pay a little; grain and livestock nothing more, since the people who farm them already pay the head tax.
Shops price by supply (atlas.shops): a smithy in an iron province is cheap and full, one far from any is dear.
"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

MATERIALS = ("grain", "livestock", "timber", "fish", "stone", "iron", "copper", "tin", "silver", "gold", "gems")
METALS = ("iron", "copper", "tin", "silver", "gold", "gems")
LABEL = {"grain": "Grain", "livestock": "Livestock", "timber": "Timber", "fish": "Fish", "stone": "Stone",
         "iron": "Iron", "copper": "Copper", "tin": "Tin", "silver": "Silver", "gold": "Gold", "gems": "Gems"}
ICON = {"grain": "🌾", "livestock": "🐄", "timber": "🪵", "fish": "🐟", "stone": "🪨", "iron": "⚒️", "copper": "🟠",
        "tin": "🔘", "silver": "🥈", "gold": "🥇", "gems": "💎"}

# gp a day a fully worked cell yields, by Azgaar biome (1 hot desert, 2 cold desert, 3 savanna, 4 grassland,
# 5 tropical seasonal forest, 6 temperate deciduous forest, 7 tropical rainforest, 8 temperate rainforest, 9 taiga,
# 10 tundra, 11 glacier, 12 wetland)
BIOME_YIELD: dict[int, dict[str, float]] = {
    1: {"livestock": 2},
    2: {"livestock": 3},
    3: {"grain": 15, "livestock": 15},
    4: {"grain": 40, "livestock": 15},
    5: {"grain": 15, "timber": 15},
    6: {"grain": 25, "livestock": 5, "timber": 20},
    7: {"timber": 10},
    8: {"grain": 5, "timber": 25},
    9: {"timber": 15, "livestock": 3},
    10: {"livestock": 5},
    12: {"fish": 5, "livestock": 3},
}
HILLS, MOUNTAINS = 50, 66      # as atlas.symbols and atlas.terrain
STONE_GP = 10                  # a hill or mountain cell's quarries
UPLAND_FARMING = 0.5           # grain on hills; none on mountains
COAST_FISH = 25                # a cell on the sea
RIVER_FISH = 8                 # a cell on a river or lake
PORT_FISH = 60                 # a port town's own fleet
# (chance a hill or mountain cell holds it, gp a day it yields); mountains hold them twice as often
DEPOSITS = {"iron": (0.12, 40), "copper": (0.06, 40), "tin": (0.03, 50), "silver": (0.015, 150),
            "gold": (0.005, 300), "gems": (0.003, 250)}
WORKERS_PER_CELL = 1000        # people a cell needs for full output; fewer work it less
WORKINGS = ("mine", "quarry", "lumber camp", "fishery", "farm")  # places the DM can mark as producing
WORKING_GP = 200               # what a marked working adds a day, of its ``produces``
ROYALTY = {**{m: 0.20 for m in METALS}, "timber": 0.05, "stone": 0.05, "fish": 0.05, "grain": 0.0, "livestock": 0.0}
VERSION = 1
IDLE_DAYS = 30                 # a working raided (an event tagged raid, simulation.economy.raids) stands idle this long


def _seed(lon: float, lat: float, what: str) -> float:
    """A fixed roll in [0, 1) for a place on the map: deposits never move between runs or machines."""
    h = hashlib.sha1(f"{round(lon, 4)}|{round(lat, 4)}|{what}".encode()).digest()
    return int.from_bytes(h[:6], "big") / 2 ** 48


def cell_yield(lon: float, lat: float, h: float, b: int, coast: bool = False, water: bool = False) -> dict[str, float]:
    """What one fully worked land cell yields a day, by its ground."""
    out = dict(BIOME_YIELD.get(int(b), {}))
    if h >= HILLS:
        out["grain"] = out.get("grain", 0) * (UPLAND_FARMING if h < MOUNTAINS else 0)
        out["stone"] = STONE_GP
        twice = 2 if h >= MOUNTAINS else 1
        for metal, (chance, gp) in DEPOSITS.items():
            if _seed(lon, lat, metal) < chance * twice:
                out[metal] = gp
    if coast:
        out["fish"] = out.get("fish", 0) + COAST_FISH
    elif water:
        out["fish"] = out.get("fish", 0) + RIVER_FISH
    return {k: v for k, v in out.items() if v > 0}


def _read(folder: Path, name: str) -> list[dict[str, Any]]:
    p = folder / f"{name}.geojson"
    return json.loads(p.read_text(encoding="utf-8")).get("features", []) if p.exists() else []


def _vertices(geoms, step: float):
    """Points along lines (densified to ``step``), for nearest-distance lookups."""
    import numpy as np
    import shapely
    pts = [shapely.get_coordinates(shapely.segmentize(g, step)) for g in geoms if g is not None and not g.is_empty]
    pts = [p[:, :2] for p in pts if len(p)]
    return np.vstack(pts) if pts else None


def build(folder: Path) -> dict[str, Any]:
    """Per province: ``{"cells", "yield": {material: gp a day fully worked}, "deposits": {metal: cells}}``."""
    import numpy as np
    import shapely
    from scipy.spatial import cKDTree
    from shapely.geometry import shape
    relief = [f for f in _read(folder, "relief") if (f.get("geometry") or {}).get("type") == "Point"]
    provs = [(f["properties"].get("pid"), shape(f["geometry"])) for f in _read(folder, "provinces")
             if f.get("geometry") and f.get("properties", {}).get("pid")]
    if not relief or not provs:
        return {"version": VERSION, "provinces": {}}
    pts = np.array([f["geometry"]["coordinates"][:2] for f in relief], dtype=float)
    spacing = float(np.median(cKDTree(pts).query(pts, k=2)[0][:, 1])) if len(pts) > 1 else 0.2
    # which province each cell is in (vectorised point-in-polygon, province by province)
    owner = np.full(len(pts), -1)
    for i, (_, g) in enumerate(provs):
        free = owner < 0
        inside = shapely.contains_xy(g, pts[free, 0], pts[free, 1])
        owner[np.nonzero(free)[0][inside]] = i
    def near(lines, within: float) -> np.ndarray:
        v = _vertices(lines, spacing / 4)
        if v is None:
            return np.zeros(len(pts), dtype=bool)
        return cKDTree(v).query(pts, distance_upper_bound=within)[0] < within
    coast = near([shape(f["geometry"]).boundary for f in _read(folder, "land") if f.get("geometry")], spacing * 0.75)
    water = near([shape(f["geometry"]) for f in _read(folder, "rivers") if f.get("geometry")]
                 + [shape(f["geometry"]).boundary for f in _read(folder, "waters")
                    if f.get("geometry") and (f.get("properties") or {}).get("kind") == "lake"], spacing * 0.5)
    out: dict[str, dict[str, Any]] = {}
    for k, f in enumerate(relief):
        if owner[k] < 0:
            continue
        props = f.get("properties") or {}
        lon, lat = pts[k]
        y = cell_yield(lon, lat, props.get("h", 30), props.get("b", 0), bool(coast[k]), bool(water[k]))
        rec = out.setdefault(provs[owner[k]][0], {"cells": 0, "yield": {}, "deposits": {}})
        rec["cells"] += 1
        for m, v in y.items():
            rec["yield"][m] = rec["yield"].get(m, 0) + v
            if m in METALS:
                rec["deposits"][m] = rec["deposits"].get(m, 0) + 1
    for f in _read(folder, "burgs"):
        if not (f.get("properties") or {}).get("port"):
            continue
        x, y_ = f["geometry"]["coordinates"][:2]
        hit = next((provs[i][0] for i in range(len(provs)) if shapely.contains_xy(provs[i][1], x, y_)), None)
        if hit in out:
            out[hit]["yield"]["fish"] = out[hit]["yield"].get("fish", 0) + PORT_FISH
    for rec in out.values():
        rec["yield"] = {k: round(v, 1) for k, v in sorted(rec["yield"].items())}
    return {"version": VERSION, "provinces": out}


def _stamp(folder: Path) -> tuple:
    return tuple((folder / f"{n}.geojson").stat().st_mtime_ns if (folder / f"{n}.geojson").exists() else 0
                 for n in ("relief", "provinces", "land", "rivers", "waters", "burgs"))


@lru_cache(maxsize=16)
def _load(folder: str, stamp: tuple) -> dict[str, Any]:
    path = Path(folder) / "resources.json"
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("version") == VERSION and data.get("stamp") == list(stamp):
                return data
        except (OSError, ValueError):
            pass
    data = {**build(Path(folder)), "stamp": list(stamp)}
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)
    return data


def of_atlas(folder: Path | None) -> dict[str, dict[str, Any]]:
    """Every province's yields (``{uid: {...}}``), built once per atlas and kept in ``resources.json``."""
    if not folder or not (Path(folder) / "relief.geojson").exists():
        return {}
    return _load(str(folder), _stamp(Path(folder)))["provinces"]


def atlas_dir_of(w) -> Path | None:
    """The folder of the world's most recently imported atlas (as atlas.travel.for_world)."""
    atlases = [d for d in w.all.values() if d.get("@type") == "WorldAtlas"]
    if not atlases:
        return None
    from atlas.service import atlas_path
    return atlas_path(max(atlases, key=lambda d: d.get("imported_at") or "")["uid"])


def output(rec: dict[str, Any] | None, people: int, rate: float) -> dict[str, float]:
    """A province's yields a day as worked: by the people there to work its cells, and its fortunes' ``rate``."""
    if not rec or not rec.get("cells"):
        return {}
    worked = min(1.0, max(0, people) / (rec["cells"] * WORKERS_PER_CELL))
    return {k: round(v * worked * rate, 1) for k, v in rec["yield"].items() if v * worked * rate >= 0.05}


def royalty(made: dict[str, float]) -> float:
    """The holder's share of a day's output, gp."""
    return sum(v * ROYALTY.get(k, 0) for k, v in made.items())


def _province_of(w, l: dict[str, Any]) -> str | None:
    prov, p, seen = l.get("province"), l, 0
    while not prov and p and p.get("parent") and seen < 6:
        p, seen = w.get(p["parent"]), seen + 1
        prov = (p or {}).get("province")
    return prov


def idle(w, day: int | None) -> set[str]:
    """Workings raided in the ``IDLE_DAYS`` up to ``day`` (targets or places of events tagged raid)."""
    if day is None:
        return set()
    out: set[str] = set()
    for e in w.all.values():
        if e.get("@type") == "Event" and "raid" in (e.get("tags") or []) \
                and day - IDLE_DAYS < (e.get("in_world_start") or 0) <= day:
            out.update(e.get("targets") or [])
            if e.get("location"):
                out.add(e["location"])
    return out


def workings_in(w, province: str | None = None, day: int | None = None) -> list[dict[str, Any]]:
    """Places the DM marked as producing (in ``province``, if given) that are working on ``day`` (default the
    view's): not idle after a raid."""
    day = getattr(w, "day", None) if day is None else day
    down = idle(w, day)
    out = []
    for l in w.of_type("Location"):
        what = (l.get("produces") or "").strip().lower()
        if l.get("location_type") in WORKINGS and what in MATERIALS and l["@id"] not in down:
            if province is None or _province_of(w, l) == province:
                out.append({**l, "produces": what})
    return out


def workings(w, day: int | None = None) -> dict[str, dict[str, float]]:
    """Places the DM marked as producing, by province: province id -> {material: gp a day} (idle ones left out)."""
    out: dict[str, dict[str, float]] = {}
    for l in workings_in(w, None, day):
        prov = _province_of(w, l)
        if prov:
            d = out.setdefault(prov, {})
            d[l["produces"]] = d.get(l["produces"], 0) + WORKING_GP
    return out


def supply(made: dict[str, float], people: int, imported=()) -> dict[str, str]:
    """Plenty / usual / scarce of each material for a province's shops, by what it makes per head; a material
    caravans brought in lately (``imported``) is never scarce."""
    out = {}
    for k, per_k in PER_THOUSAND.items():
        have = made.get(k, 0) / max(1, people) * 1000
        out[k] = "plentiful" if have >= per_k * 2 else "scarce" if have < per_k / 4 else "usual"
        if out[k] == "scarce" and k in imported:
            out[k] = "usual"
    return out


# gp a day per 1,000 people that counts as a usual supply (for shops): a province making twice this is plentiful
PER_THOUSAND = {"grain": 15, "livestock": 6, "timber": 6, "fish": 3, "iron": 1.5}


def summary(made: dict[str, float], top: int = 4) -> list[str]:
    """The biggest few, for agents and lists: ``["timber 340", "iron 60"]``."""
    return [f"{k} {round(v)}" for k, v in sorted(made.items(), key=lambda kv: -kv[1])[:top] if v >= 1]


def worth(made: dict[str, float]) -> float:
    return round(sum(made.values()), 1)


def deposits_line(rec: dict[str, Any] | None) -> str:
    d = (rec or {}).get("deposits") or {}
    return ", ".join(f"{k} ({n})" for k, n in sorted(d.items(), key=lambda kv: METALS.index(kv[0])))


FARMING = ("grain", "livestock")


def known_for(made: dict[str, float]) -> str | None:
    """What a province is known for: its biggest trade (by value) beyond farming, else its biggest farm produce.
    Metals count double: a silver mine makes a name a wheat field doesn't."""
    trade = {k: v * (2 if k in METALS else 1) for k, v in made.items() if k not in FARMING and v >= 1}
    pool = trade or {k: v for k, v in made.items() if v >= 1}
    return max(pool, key=pool.get) if pool else None

