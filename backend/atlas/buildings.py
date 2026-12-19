"""What each building in a town plan is: the plan's houses become temples, inns, smithies, mills and the rest.

A generator's plan (Watabou's, ours) draws buildings but doesn't say what they are. :func:`assign` decides, from
where each stands and what the town is like: a temple and a guildhall front the main square, inns and smithies stand
by the gates and on the main roads (inside the walls: every trade and shop is, until the town inside is full),
warehouses on the quay, a mill by the water (or a windmill on the edge), barns
round a village; a town's bathhouse on its square, its brewery, granaries, and the trades that stink or smoke
(the tannery by the water downstream, the potters' kilns) out on the edge; a big town's playhouse out on its edge,
as the Bankside playhouses stood outside the city, and a fighting pit; how many of each from the population. Given the
town's shop counts (atlas.shops.counts_for), its houses on the streets become those shops too (bakers, tailors, a
livery stable, a fishmonger by the quay...), so every shop on the town's Shops tab stands somewhere on its plan, and
the taverns, inns, temples and smithies are as many as the tab's. The answer is stored in the plan on the globe (``buildings``
features grouped by ``kind``), so every battle map of the town agrees, and the globe can show it. Everything is
seeded by the town, so a plan is given the same kinds every time.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
from pathlib import Path
from typing import Any

import shapely
from shapely.geometry import mapping, shape
from shapely.ops import unary_union

VERSION = 5                       # bump when the rules change: plans are given kinds again
M_PER_DEG_LAT = 110_574.0
VILLAGE_MAX = 1000                # fewer people than this (and not a capital): a village's buildings
KINDS = ("house", "temple", "chapel", "guildhall", "inn", "tavern", "smithy", "stables", "warehouse", "watermill",
         "windmill", "barn", "bathhouse", "brewery", "granary", "tannery", "pottery", "playhouse", "fightpit",
         "general", "baker", "butcher", "tailor", "livery", "armourer", "bowyer", "apothecary", "magic", "bookseller",
         "fishmonger")
# the shops (atlas.shops.SHOPS kinds) a town's ordinary houses become, beyond the trades placed on their own
# (tavern, inn, temple, smithy): the building kind for each, and where it likes to stand
SHOP_KINDS = {"general": "general", "baker": "baker", "butcher": "butcher", "tailor": "tailor", "stables": "livery",
              "armourer": "armourer", "bowyer": "bowyer", "apothecary": "apothecary", "magic": "magic",
              "bookseller": "bookseller", "fishmonger": "fishmonger"}
# what the lore says the town has, whatever its size
SHOWS = {"playhouse": r"\b(play ?houses?|theat(re|er)s?|players|actors|troupes?|the stage)\b",
         "fightpit": r"\b(fighting pits?|pit fights?|arenas?|gladiators?|(bear|bull)[- ]baiting|cock ?fights?)\b"}
UNLABELLED = {"house", "barn", "stables"}


def _seed(*parts: Any) -> random.Random:
    return random.Random(int(hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:12], 16))


def _parts(g) -> list:
    return [p for p in shapely.get_parts(g) if p.geom_type == "Polygon"]


def _metres(fc: dict[str, Any]):
    """lon/lat -> metres east and north of the plan's middle, and the plan's features in metres by layer."""
    pts = [shape(f["geometry"]).representative_point() for f in fc.get("features", [])
           if f.get("properties", {}).get("layer") == "buildings"]
    lon0 = sum(p.x for p in pts) / len(pts) if pts else 0.0
    lat0 = sum(p.y for p in pts) / len(pts) if pts else 0.0
    kx = 111_320.0 * math.cos(math.radians(lat0))
    return lambda g: shapely.transform(g, lambda xy: (xy - [lon0, lat0]) * [kx, M_PER_DEG_LAT])


def assign(fc: dict[str, Any], *, people: int, capital: bool = False, temple: bool = False,
           seed: str = "", shows: frozenset[str] = frozenset(), shops: dict[str, int] | None = None) -> list[str]:
    """A kind for each building of the plan, in order (each ``buildings`` feature's polygons, feature by feature).
    ``shops``: the town's shops of each kind (atlas.shops.counts_for); without them, trades from the population."""
    to_m = _metres(fc)
    layers: dict[str, list] = {}
    for f in fc.get("features", []):
        layer = f.get("properties", {}).get("layer")
        if layer in ("buildings", "squares", "roads", "walls", "planks", "water", "districts"):
            layers.setdefault(layer, []).append((to_m(shape(f["geometry"])), f.get("properties", {})))
    # each building as drawn (so the kinds line up with :func:`grouped`), mended where a generator's outline crosses
    # itself: an unmended one makes unions and distances fail
    houses = [p if p.is_valid else shapely.make_valid(p) for g, _ in layers.get("buildings", []) for p in _parts(g)]
    for layer in ("squares", "water", "districts"):
        layers[layer] = [(g if g.is_valid else shapely.make_valid(g), p) for g, p in layers.get(layer, [])]
    kinds = ["house"] * len(houses)
    if not houses:
        return kinds
    rnd = _seed("buildings", seed, VERSION)
    village = people < VILLAGE_MAX and not capital
    town = unary_union(houses)
    centre = town.centroid
    radius = max(30.0, max(h.centroid.distance(centre) for h in houses))
    squares = sorted((g for g, _ in layers.get("squares", [])), key=lambda g: -g.area)
    main_sq = squares[0] if squares else centre.buffer(12)
    roads = unary_union([g for g, _ in layers.get("roads", [])]) if layers.get("roads") else None
    walls = unary_union([g if g.geom_type != "Polygon" else g.boundary for g, _ in layers.get("walls", [])]) \
        if layers.get("walls") else None
    # the ways in: where roads cross the walls; without walls, where they leave the built-up area
    rim = walls if walls is not None and not walls.is_empty else town.convex_hull.boundary
    gates = roads.intersection(rim) if roads is not None and not roads.is_empty else None
    if gates is None or gates.is_empty:
        gates = rim
    piers = unary_union([g for g, _ in layers.get("planks", [])]) if layers.get("planks") else None
    water = unary_union([g for g, _ in layers.get("water", [])]) if layers.get("water") else None
    # inside the walls: the walls' hull (a port's walls stop at the sea, so they never close); no walls, all of it
    within = walls.convex_hull if walls is not None and not walls.is_empty else None
    harbour = unary_union([g for g, p in layers.get("districts", [])
                           if any(w in (p.get("name") or "").lower() for w in ("harbour", "harbor", "dock", "wharf",
                                                                                "port", "quay"))]) \
        if layers.get("districts") else None

    def d(h, g):
        return h.distance(g) if g is not None and not g.is_empty else 1e9

    info = [{"area": h.area, "short": _short(h), "sq": d(h, main_sq), "road": d(h, roads), "gate": d(h, gates), "pier": d(h, piers),
             "water": d(h, water), "r": h.centroid.distance(centre) / radius,
             "harbour": harbour is not None and not harbour.is_empty and harbour.contains(h.centroid),
             "in": within is None or within.contains(h.centroid)}
            for h in houses]
    taken: dict[str, list] = {}

    def pick(kind: str, n: int, ok, score, apart: float = 0.0, fill: bool = False, walled: bool = False) -> list[int]:
        """The ``n`` best free buildings for ``kind`` (each ``apart`` metres from the others of its kind). With
        ``fill``, a town short of such buildings gives the kind any free house it can (a shop on the Shops tab has to
        stand somewhere), nearest first to what ``score`` likes. ``walled``: a trade of the town, inside its walls
        (the main roads run on out through the gates and the suburbs): outside only once the inside is full."""
        got = []
        order = sorted((i for i in range(len(houses)) if kinds[i] == "house" and ok(info[i])),
                       key=lambda i: (-(walled and info[i]["in"]), -(score(info[i]) + rnd.uniform(0, 0.05))))
        if walled:  # inside first: the good spots, then any house on its streets, before a spot outside
            inner = [i for i in order if info[i]["in"]]
            good = set(inner)
            spare = sorted((i for i in range(len(houses)) if kinds[i] == "house" and info[i]["in"]
                            and info[i]["area"] >= 18 and i not in good),
                           key=lambda i: -(score(info[i]) + rnd.uniform(0, 0.05))) if fill else []
            order = inner + spare + [i for i in order if not info[i]["in"]]
        for i in order:
            if len(got) >= n:
                break
            if apart and any(houses[i].centroid.distance(houses[j].centroid) < apart for j in taken.get(kind, [])):
                continue
            kinds[i] = kind
            taken.setdefault(kind, []).append(i)
            got.append(i)
        if fill and len(got) < n:
            rest = sorted((i for i in range(len(houses)) if kinds[i] == "house" and info[i]["area"] >= 18),
                          key=lambda i: (-(walled and info[i]["in"]), -(score(info[i]) + rnd.uniform(0, 0.05))))
            for i in rest[:n - len(got)]:
                kinds[i] = kind
                taken.setdefault(kind, []).append(i)
                got.append(i)
        return got

    def wanted(kind: str, default: int) -> int:
        """How many of a trade: the town's shops of that kind if they're given, else from its population."""
        return default if shops is None else int(shops.get(kind, 0))

    p = max(people, 1)
    # the faith: a temple on the main square of a town; a chapel near a village's middle
    if not village and (temple or p >= 2000 or (shops or {}).get("temple")):
        pick("temple", max(1, wanted("temple", 1 + min(2, p // 15_000))), lambda b: b["area"] >= 120,
             lambda b: b["area"] / 300 + 2 / (1 + b["sq"] / 20), apart=120 if shops is None else 80,
             fill=shops is not None, walled=True)
    elif village and (p >= 150 or (shops or {}).get("temple")):
        pick("chapel", 1, lambda b: 40 <= b["area"] <= 300, lambda b: 1 / (1 + b["sq"] / 15) + b["area"] / 400)
    if not village and p >= 2000:  # the guildhall: a big house on the main square
        pick("guildhall", 1, lambda b: b["area"] >= 100 and b["sq"] < 12, lambda b: b["area"])
    # the shows, before the trades take the broad footprints: a ring of galleries wants one; the playhouse out on
    # the edge, as the Bankside playhouses stood beyond the city; the pit nearer the docks and the poor streets
    if "playhouse" in shows or (not village and p >= 5000):
        pick("playhouse", 1 + min(1, p // 40_000), lambda b: b["area"] >= 300 and b["short"] >= 16,
             lambda b: b["r"] + b["area"] / 1500, apart=200)
    if "fightpit" in shows or (not village and p >= 3000):
        pick("fightpit", 1 + min(1, p // 30_000), lambda b: b["area"] >= 180 and b["short"] >= 12,
             lambda b: 0.6 * b["r"] + 0.5 / (1 + b["pier"] / 60) + b["area"] / 2000, apart=200)
    # inns where travellers come in: by the gates, on the roads; taverns round the square and along the streets
    pick("inn", wanted("inn", 0 if p < 80 else max(1, min(12, p // 800))),
         lambda b: 70 <= b["area"] <= 500 and b["road"] < 10,
         lambda b: 1 / (1 + b["gate"] / 40) + 0.5 / (1 + b["sq"] / 40), apart=50, fill=shops is not None, walled=True)
    pick("tavern", wanted("tavern", 0 if p < 40 else max(1, min(20, p // 400))),
         lambda b: 35 <= b["area"] <= 260 and b["road"] < 12,
         lambda b: 1 / (1 + b["sq"] / 60) + 0.3 / (1 + b["pier"] / 40), apart=35 if shops is None else 20,
         fill=shops is not None, walled=True)
    pick("smithy", wanted("smithy", 0 if p < 50 else max(1, min(10, p // 700))),
         lambda b: 30 <= b["area"] <= 260 and b["road"] < 12,
         lambda b: 1 / (1 + b["gate"] / 50) + 0.5 * b["r"], apart=60 if shops is None else 25,
         fill=shops is not None, walled=True)
    for i in list(taken.get("inn", [])):  # each inn's stables: the next building along, behind its yard
        near = sorted((j for j in range(len(houses)) if kinds[j] == "house" and 40 <= info[j]["area"] <= 320
                       and houses[i].distance(houses[j]) < 25), key=lambda j: houses[i].distance(houses[j]))
        if near:
            kinds[near[0]] = "stables"
    if piers is not None and not piers.is_empty:  # warehouses on the quay
        pick("warehouse", max(1, min(15, p // 600)), lambda b: b["area"] >= 80 and b["pier"] < 80,
             lambda b: 1 / (1 + b["pier"] / 30) + (0.5 if b["harbour"] else 0))
    if p >= 60:  # a mill by the water if there is any near, else a windmill out on the edge
        n = 1 + min(2, p // 3000)
        if water is not None and not water.is_empty and min(b["water"] for b in info) < 150:
            pick("watermill", n, lambda b: 30 <= b["area"] <= 260 and b["water"] < 150,
                 lambda b: 1 / (1 + b["water"] / 20), apart=80)
        else:
            pick("windmill", n, lambda b: 20 <= b["area"] <= 140, lambda b: b["r"], apart=80)
    if not village and p >= 3000:  # the baths: a big building near the main square
        pick("bathhouse", 1 + min(1, p // 20_000), lambda b: 150 <= b["area"] <= 900 and b["sq"] < 80,
             lambda b: 1 / (1 + b["sq"] / 30) + b["area"] / 900 + 0.3 / (1 + b["water"] / 60), apart=150)
    if p >= 1500:  # a brewery (the inns' ale), on a road
        pick("brewery", max(1, min(4, p // 5000)), lambda b: 80 <= b["area"] <= 450 and b["road"] < 15,
             lambda b: b["area"] / 450 + 0.5 * b["r"], apart=100)
    if p >= 150:  # granaries: the harvest kept, near the mill or the middle
        pick("granary", 1 + min(3, p // 6000), lambda b: 50 <= b["area"] <= 320,
             lambda b: 1 / (1 + b["sq"] / 80) + 0.4 * (1 - abs(b["r"] - 0.5)), apart=70)
    if p >= 800:  # the tannery: it stinks, and it needs water: by the water if there's any near, else out on the edge
        wet = water is not None and not water.is_empty and min(b["water"] for b in info) < 120
        pick("tannery", 1 + min(2, p // 8000), lambda b: 60 <= b["area"] <= 400 and (b["water"] < 120 or not wet),
             lambda b: (1 / (1 + b["water"] / 30) if wet else 0) + b["r"], apart=60)
    if p >= 500:  # the potters' kilns: smoke and fire, out on the edge
        pick("pottery", 1 + min(2, p // 6000), lambda b: 40 <= b["area"] <= 260 and b["r"] > 0.5,
             lambda b: b["r"], apart=60)
    # the rest of the town's shops, on its streets: a market's trades near the square, the butcher and the livery
    # stable toward the gates, the fishmonger by the quay or the water; the most common kinds first, so a plan short
    # of houses still has its tailors and bakers
    where = {"butcher": lambda b: 1 / (1 + b["gate"] / 60) + 0.4 * b["r"],
             "livery": lambda b: 1 / (1 + b["gate"] / 40),
             "fishmonger": lambda b: 1 / (1 + min(b["pier"], b["water"]) / 30) + 0.3 / (1 + b["sq"] / 60)}
    for shop, n in sorted((shops or {}).items(), key=lambda kv: -kv[1]):
        kind = SHOP_KINDS.get(shop)
        if kind and n > 0:
            pick(kind, n, lambda b: 20 <= b["area"] <= 300 and b["road"] < 15,
                 where.get(kind, lambda b: 1 / (1 + b["sq"] / 80) + 0.3 / (1 + b["road"] / 5)), apart=12, fill=True,
                 walled=True)
    if village:  # barns round the edge of a village
        for i in range(len(houses)):
            if kinds[i] == "house" and info[i]["r"] > 0.55 and info[i]["area"] >= 60 and rnd.random() < 0.3:
                kinds[i] = "barn"
    return kinds


def _short(h) -> float:
    """A footprint's short side (of the smallest rectangle round it): how broad a building can stand on it."""
    r = h.minimum_rotated_rectangle
    if r.geom_type != "Polygon":
        return 0.0
    (ax, ay), (bx, by), (cx, cy) = list(r.exterior.coords)[:3]
    return min(math.dist((ax, ay), (bx, by)), math.dist((bx, by), (cx, cy)))


def grouped(fc: dict[str, Any], kinds: list[str]) -> dict[str, Any]:
    """The plan with its buildings regrouped as one feature per kind (``properties.kind``), in the same lon/lat."""
    parts = [p for f in fc["features"] if f.get("properties", {}).get("layer") == "buildings"
             for p in _parts(shape(f["geometry"]))]
    by_kind: dict[str, list] = {}
    for g, k in zip(parts, kinds):
        by_kind.setdefault(k, []).append(g)
    keep = [f for f in fc["features"] if f.get("properties", {}).get("layer") not in ("buildings", "building-label")]
    first = next((i for i, f in enumerate(fc["features"]) if f.get("properties", {}).get("layer") == "buildings"),
                 len(keep))
    new = [{"type": "Feature", "properties": {"layer": "buildings", "kind": k},
            "geometry": mapping(shapely.MultiPolygon(gs))} for k, gs in sorted(by_kind.items())]
    # a label on each building worth naming on the globe (not the houses, barns and stables)
    new += [{"type": "Feature", "properties": {"layer": "building-label", "kind": k},
             "geometry": mapping(g.representative_point())}
            for k, gs in sorted(by_kind.items()) if k not in UNLABELLED for g in gs]
    out = dict(fc)
    out["features"] = keep[:first] + new + keep[first:]
    out["properties"] = {**fc.get("properties", {}), "building_kinds": VERSION}
    return out


def given(fc: dict[str, Any], place: dict[str, Any], lore: str = "", shops: dict[str, int] | None = None) -> dict[str, Any]:
    """The plan with its buildings' kinds, for this town (a Location doc): from its population, rank and lore, and
    its shops (atlas.shops.counts_for) when given."""
    from atlas.townplan import lore_features
    people = int(place.get("population") or 0) or 1000
    capital = place.get("location_type") == "capital"
    words = " ".join(t for t in (place.get("description"), lore) if t)
    temple = "temple" in lore_features(words)
    shows = frozenset(k for k, pat in SHOWS.items() if re.search(pat, words, re.I))
    return grouped(fc, assign(fc, people=people, capital=capital, temple=temple, seed=place.get("@id") or "",
                              shows=shows, shops=shops))


def ensure(path: Path, place: dict[str, Any] | None, shops: dict[str, int] | None = None) -> bool:
    """Give a plan on the globe its buildings' kinds if it hasn't them yet (plans saved before kinds were, or under
    older rules): True if it was written."""
    if not place:
        return False
    fc = json.loads(path.read_text("utf-8"))
    if fc.get("properties", {}).get("building_kinds") == VERSION:
        return False
    out = given(fc, place, shops=shops)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(out), "utf-8")
    tmp.replace(path)
    return True
