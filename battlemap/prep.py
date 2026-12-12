"""Cut a battle-map window out of any settlement plan and derive what the scene builder needs.

    python -m battlemap.prep <plan.json> <out.json> [--at market|docks|gate|centre|X,Y|lonlat:LON,LAT]
        [--size 40x28] [--land land.geojson] [--condition pristine|kept|worn|overgrown] [--describe "..."]
        [--climate dry|warm|temperate|wet|cold] [--people dwarf|...] [--culture naval|...] [--district rich|...]

A plan is a Watabou City Generator export (features keyed by ``id``: earth, water, fields, greens, squares,
buildings, roads, walls, planks, districts; metres, x east, y north), our own city or village generator's output
(the same shape, plus trees, landmarks, bridges), or a plan already laid on the globe (features with a ``layer``
property in lon/lat round ``properties.anchor``; its land then comes from ``--land``).

The window is ``--size`` five-foot squares, centred on a feature (``--at``) or a point in metres. Out comes, in
metres round the window's centre: land and water, the town's paved ground, roads, squares, greens, fields, houses (big
blocks split into house plots, the rest squared up), pavements along house fronts, a stone edge along every shore in
town, piers (to the shore, two squares wide), walls with towers and gates, bridges, trees and landmarks; plus a map
of distance from the shore for the water shader (``<out>_shore.png``).
"""
from __future__ import annotations

import argparse
import json
import math
import random

import numpy as np
import shapely
import shapely.ops
import shapely.affinity
from PIL import Image
from shapely.geometry import LineString, Point, box, shape
from shapely.ops import unary_union

try:
    from . import condition
except ImportError:  # run as a script
    import condition

SQ = 1.524  # metres in a five-foot square
ROAD_LAYERS = ("roads", "streets", "alleys")
# strongholds a plan marks as landmarks, built whole on one map: the half length and half width of the ground each
# takes (a watchtower and its yard; a keep in its walled bailey; a palisade fort and the ditch round it)
STRONGHOLDS = {"watchtower": (11.0, 9.0), "keep": (20.0, 15.0), "fort": (19.0, 16.0)}


# ----------------------------------------------------------------------------------------------- reading plans
def read_plan(path: str, land_path: str | None):
    """{layer: [(geometry in metres, properties)]} and the land (None: take it from the plan)."""
    fc = json.load(open(path, encoding="utf-8"))
    layers: dict[str, list] = {}
    feats = fc.get("features", [])
    placed = any("layer" in (f.get("properties") or {}) for f in feats)
    if placed:  # laid on the globe: lon/lat round the anchor
        lon0, lat0 = fc["properties"]["anchor"]
        k = 111320 * math.cos(math.radians(lat0))
        to_m = lambda g: shapely.transform(g, lambda xy: (xy - [lon0, lat0]) * [k, 110574])  # noqa: E731
        for f in feats:
            p = f.get("properties") or {}
            layers.setdefault(p.get("layer"), []).append((to_m(shape(f["geometry"])), p))
        land = shapely.make_valid(to_m(shape(json.load(open(land_path))["geometry"]))) if land_path else None
        return layers, land
    for f in feats:  # a generator's export
        lid = f.get("id")
        if lid == "values":
            layers["values"] = [(Point(0, 0), f)]
            continue
        if lid is None:
            continue
        members = f["geometries"] if "geometries" in f else [f] if f.get("coordinates") else []
        for g in members:
            if g.get("coordinates"):
                props = {k: v for k, v in g.items() if k not in ("type", "coordinates")}
                props.update({k: v for k, v in f.items() if k in ("width", "name") and k not in props})
                layers.setdefault(lid, []).append((shape(g), props))
    land = None
    if land_path:
        land = shapely.make_valid(shape(json.load(open(land_path))["geometry"]))
    elif "earth" in layers:
        land = shapely.make_valid(unary_union([g for g, _ in layers["earth"]]))
    return layers, land


def stronghold_ground(x, y, ang, kind):
    """The rectangle a stronghold takes, its long side along ``ang``."""
    hw, hh = STRONGHOLDS[kind]
    return shapely.affinity.rotate(box(x - hw, y - hh, x + hw, y + hh), ang, origin=(x, y), use_radians=True)


def strongholds(layers, road_u, land, win_big, out, rings, polys):
    """The plan's strongholds (landmarks of a ``STRONGHOLDS`` kind), sited where they can stand: clear of the road
    (the nearest clear spot, tried in rings round the mark), the gate side turned to the nearest road, a track from
    the gate out to it. Writes ``out["strongholds"]`` (kind, centre, angle, seed) and adds the tracks to the roads;
    returns the ground they take, which houses and trees keep off. Everything comes from the plan, not the window,
    so every map that shows a stronghold sites it alike."""
    out["strongholds"], ground = [], []
    for g, p in layers.get("landmarks", []):
        kind = p.get("kind")
        if kind not in STRONGHOLDS or g.geom_type != "Point":
            continue
        seed = str(p.get("seed") or p.get("name") or kind)
        r = random.Random(f"stronghold:{seed}")
        best = None
        for d in [0.0] + [4.0 * i for i in range(1, 11)]:
            for k in range(1 if d == 0 else 12):
                a = k * math.pi / 6 + r.uniform(0, 0.3) * (d > 0)
                x, y = g.x + d * math.cos(a), g.y + d * math.sin(a)
                if road_u.is_empty:
                    face = r.uniform(0, 2 * math.pi)
                else:
                    near = shapely.ops.nearest_points(Point(x, y), road_u)[1]
                    face = math.atan2(near.y - y, near.x - x) if near.distance(Point(x, y)) > 0.5 else 0.0
                fp = stronghold_ground(x, y, face - math.pi / 2, kind)  # the gate side (+v) faces the road
                if fp.buffer(4.0).intersects(road_u) or not land.buffer(0.5).contains(fp):  # a verge to the road
                    continue
                best = (x, y, face)
                break
            if best:
                break
        if best is None:  # nowhere clear: where it was put
            best = (g.x, g.y, r.uniform(0, 2 * math.pi))
        x, y, face = best
        ang = face - math.pi / 2
        fp = stronghold_ground(x, y, ang, kind)
        ground.append(fp)
        if not fp.intersects(win_big):
            continue
        out["strongholds"].append({"kind": kind, "x": x, "y": y, "ang": ang, "seed": seed})
        if not road_u.is_empty:  # a track from inside the gate out to the road
            hh = STRONGHOLDS[kind][1] * 0.6
            gate = Point(x + math.cos(face) * hh, y + math.sin(face) * hh)
            near = shapely.ops.nearest_points(gate, road_u)[1]
            if gate.distance(near) > 0.5:
                track = LineString([(gate.x, gate.y), (near.x, near.y)]).buffer(1.4).intersection(land)
                out["roads"] += [rings(q) for q in polys(track)]
    return unary_union(ground) if ground else shapely.Polygon()


def union(layers, name):
    gs = [shapely.make_valid(g) for g, _ in layers.get(name, [])]
    return unary_union(gs) if gs else shapely.Polygon()


# ----------------------------------------------------------------------------------------------- choosing the window
def anchor(layers, at: str) -> tuple[float, float, str]:
    """The window's centre in plan metres for ``--at``."""
    if "," in at:
        x, y = map(float, at.split(","))
        return x, y, "point"
    houses = union(layers, "buildings")
    marks = [(g, p) for g, p in layers.get("landmarks", []) if g.geom_type == "Point"]
    for g, p in marks:  # a landmark by kind: --at well, inn, smithy, chapel, mill, shrine
        if p.get("kind") == at:
            return g.x, g.y, p.get("name") or at
    if at == "green":
        parts = [p for g, _ in layers.get("greens", []) for p in shapely.get_parts(g)]
        if parts:
            c = min(parts, key=lambda p: p.centroid.distance(houses.centroid)).centroid
            return c.x, c.y, "the green"
    if at == "market":
        sq = [g for g, _ in layers.get("squares", [])]
        parts = [p for g in sq for p in shapely.get_parts(g)]
        if parts:
            c = max(parts, key=lambda p: p.area).centroid
            return c.x, c.y, "the largest square"
    if at == "docks":
        piers = [g for g, _ in layers.get("planks", [])]
        if piers:
            lines = [p for g in piers for p in shapely.get_parts(g)]
            pt = min((Point(l.coords[0]) for l in lines), key=lambda p: p.distance(houses.centroid))
            return pt.x, pt.y, "the docks"
    if at == "gate":
        walls = unary_union([g.boundary if g.geom_type.endswith("Polygon") else g for g, _ in layers.get("walls", [])])
        roads = unary_union([g for n in ROAD_LAYERS for g, _ in layers.get(n, [])])
        hits = [p for p in shapely.get_parts(walls.intersection(roads)) if p.geom_type == "Point"]
        if hits:
            pt = min(hits, key=lambda p: p.distance(houses.centroid))
            return pt.x, pt.y, "a gate"
    c = houses.centroid if not houses.is_empty else Point(0, 0)
    return c.x, c.y, "the middle"


# ----------------------------------------------------------------------------------------------- houses
def plots(block, keep_off, rnd):
    """A town-scale block as street-scale houses: an oriented grid of plots (about 8 x 10 m), each house its plot less
    a lane round it, some plots left open as yards; odd plots squared up or left open."""
    mrr = block.minimum_rotated_rectangle
    xy = list(mrr.exterior.coords)[:4]
    a, b, c = xy[0], xy[1], xy[2]
    if math.dist(a, b) < math.dist(b, c):
        a, b, c = b, c, xy[3]
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    local = shapely.affinity.rotate(block, -ang, origin=(0, 0), use_radians=True)
    x0, y0, x1, y1 = local.bounds
    pw, ph = rnd.uniform(7, 9), rnd.uniform(9, 11)
    out = []
    y = y0
    while y < y1:
        x = x0
        while x < x1:
            w = pw * rnd.uniform(0.8, 1.25)
            cell = box(x, y, x + w, y + ph).intersection(local)
            x += w
            if cell.area < 25 or rnd.random() < 0.18:
                continue
            h = cell.buffer(-0.7, join_style="mitre")
            if h.is_empty or h.area < 18:
                continue
            h = shapely.affinity.rotate(h, ang, origin=(0, 0), use_radians=True).difference(keep_off)
            out += squared(h)
        y += ph
    return out


ARENAS = ("playhouse", "fightpit")  # built round (blender/build.py arena)


def arena_plot(rect):
    """The round plot of a playhouse or a fighting pit: the circle in its rectangle (as a 32-gon)."""
    xy = list(rect.exterior.coords)[:4]
    r = min(math.dist(xy[0], xy[1]), math.dist(xy[1], xy[2])) / 2
    return rect.centroid.buffer(r, quad_segs=8)


def squared(g):
    """Each part as a house: a rectangle inside it (square to it) when it is nearly one or a bit odd, nothing when it
    is a sliver. Inside, never round it: a plan's houses share walls, and a rectangle round a skewed one pokes into
    the house next door, so two houses are built through each other."""
    out = []
    for part in shapely.get_parts(g):
        if part.geom_type != "Polygon" or part.area < 18:
            continue
        r = part.minimum_rotated_rectangle
        if part.area / r.area > 0.55:
            r = inscribed(part, r)
            if r is not None and r.area >= 18:
                out.append(r)
    return out


def inscribed(part, r, slack=0.15, step=0.1):
    """The rectangle ``r`` (round ``part``) shrunk, a side at a time, until it lies inside ``part`` (give or take
    ``slack`` metres): each step moves in whichever side leaves the least of it outside."""
    xy = list(r.exterior.coords)[:4]
    a, b = xy[0], xy[1]
    if math.dist(xy[0], xy[1]) < math.dist(xy[1], xy[2]):
        a, b = xy[1], xy[2]
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    local = shapely.affinity.rotate(part, -ang, origin=(0, 0), use_radians=True).buffer(slack, join_style="mitre")
    x0, y0, x1, y1 = shapely.affinity.rotate(r, -ang, origin=(0, 0), use_radians=True).bounds
    out_of = lambda s: box(*s).difference(local).area  # noqa: E731
    sides = [x0, y0, x1, y1]
    while out_of(sides) > 0.05:
        if sides[2] - sides[0] < 2 * step or sides[3] - sides[1] < 2 * step:
            return None
        tries = []
        for k, d in ((0, step), (1, step), (2, -step), (3, -step)):
            s = list(sides)
            s[k] += d
            tries.append((out_of(s), k, s))
        sides = min(tries, key=lambda t: (t[0], t[1]))[2]
    return shapely.affinity.rotate(box(*sides), ang, origin=(0, 0), use_radians=True)


def church_parts(poly, big=True):
    """A church outline (tower, nave, chancel, porch drawn as one shape) cut along its long axis wherever its width
    changes, each run a rectangle. Small side bits (a porch) come off first and keep their own roof; then at most one
    run, a near-square one at an end of a church (not a chapel), is the tower."""
    mrr = poly.minimum_rotated_rectangle
    xy = list(mrr.exterior.coords)[:4]
    a, b = (xy[0], xy[1]) if math.dist(xy[0], xy[1]) > math.dist(xy[1], xy[2]) else (xy[1], xy[2])
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    c = poly.centroid
    local = shapely.affinity.rotate(poly, -ang, origin=c, use_radians=True)
    body = local.buffer(-1.8, join_style=2).buffer(1.8, join_style=2)
    if body.is_empty:
        body = local
    if body.geom_type != "Polygon":
        body = max(shapely.get_parts(body), key=lambda g: g.area)
    extras = [g for g in shapely.get_parts(local.difference(body).buffer(-0.3, join_style=2).buffer(0.3, join_style=2))
              if g.area > 4]
    x0, y0, x1, y1 = body.bounds
    runs, step = [], 0.5
    x = x0
    while x < x1:
        cut = body.intersection(box(x, y0 - 1, x + step, y1 + 1))
        lo, hi = (cut.bounds[1], cut.bounds[3]) if not cut.is_empty else (None, None)
        if lo is not None and runs and abs(runs[-1][2] - lo) < 0.6 and abs(runs[-1][3] - hi) < 0.6:
            runs[-1][1] = x + step
        elif lo is not None:
            runs.append([x, x + step, lo, hi])
        x += step
    merged = []  # short runs (steps in the outline) join the longer neighbour
    for r in runs:
        if merged and (r[1] - r[0] < 1.5 or merged[-1][1] - merged[-1][0] < 1.5):
            m = merged[-1]
            m[1], m[2], m[3] = r[1], min(m[2], r[2]), max(m[3], r[3])
        else:
            merged.append(r)
    runs = merged
    tower = None
    if big and len(runs) >= 3:
        ends = [i for i in (0, len(runs) - 1)
                if max(runs[i][1] - runs[i][0], runs[i][3] - runs[i][2]) /
                min(runs[i][1] - runs[i][0], runs[i][3] - runs[i][2]) < 1.15 and runs[i][1] - runs[i][0] < 8]
        if ends:
            tower = min(ends, key=lambda i: abs((runs[i][1] - runs[i][0]) - (runs[i][3] - runs[i][2])))
    out = []
    for i, (rx0, rx1, lo, hi) in enumerate(runs):
        g = shapely.affinity.rotate(box(rx0, lo, rx1, hi), ang, origin=c, use_radians=True)
        out.append((g, "tower" if i == tower else "church"))
    for e in extras:
        out.append((shapely.affinity.rotate(e.minimum_rotated_rectangle, ang, origin=c, use_radians=True), "church"))
    return out


# ----------------------------------------------------------------------------------------------- piers
def to_shore(line, land):
    """A pier as (sea end, shore end), its landward end run on to meet the land if the plan stops it short."""
    a, b = map(Point, (line.coords[0], line.coords[-1]))
    near, far = (a, b) if land.distance(a) < land.distance(b) else (b, a)
    if land.distance(near) >= 0.5:
        ux, uy = near.x - far.x, near.y - far.y
        n = math.hypot(ux, uy) or 1
        ux, uy = ux / n, uy / n
        hit = LineString([(near.x, near.y), (near.x + ux * 300, near.y + uy * 300)]).intersection(land.boundary)
        if not hit.is_empty:
            pts = list(shapely.get_parts(hit))
            p = min(pts, key=near.distance)
            near = Point(p.x + ux * 0.2, p.y + uy * 0.2)
    return LineString([(far.x, far.y), (near.x, near.y)])


def drifts(cond, scatter, blocks, wall_geoms, road_u, town, village, land, win, polys, rings) -> list:
    """Sand and dust blown against the house and wall feet and in ragged patches over the paving: how a neglected
    place in dry country looks (rings, window metres). None where it rains, or the place is kept."""
    amount = (cond["grime"] - 1.0) / 0.8 if cond["dust"] > 0 else 0  # worn ~0.4, overgrown 1
    if amount <= 0:
        return []
    walls_g = unary_union(wall_geoms) if wall_geoms else shapely.Polygon()
    paved = (road_u.union(town) if not village else road_u).intersection(land).intersection(win)         .difference(blocks).difference(walls_g)
    feet = blocks.buffer(1.5).difference(blocks).union(walls_g.buffer(2.0).difference(walls_g))         .intersection(land).intersection(win)
    blobs = []
    for area, per, r0, r1 in ((feet, 5.0, 0.7, 2.2), (paved, 70.0, 1.0, 3.0)):
        for q in polys(area, 0.5):
            for pt, r_ in scatter(q, per / amount, f"drift{per}"):
                r = r_.uniform(r0, r1)  # a squashed, turned blob: drifts are longer than they are wide
                b = shapely.affinity.scale(pt.buffer(r, 6), r_.uniform(1.0, 2.2), r_.uniform(0.5, 1.0))
                blobs.append(shapely.affinity.rotate(b, r_.uniform(0, 180)))
    if not blobs:
        return []
    sand = unary_union(blobs).intersection(paved.union(feet)).simplify(0.15)
    return [rings(p) for p in polys(sand, 0.3)]


# ----------------------------------------------------------------------------------------------- main
def prepare(plan: str, out: str, *, at: str = "market", size: str = "40x28", land: str | None = None, seed: int = 5,
            condition: str | None = None, describe: str | None = None, climate: str | None = None,
            people: str | None = None, culture: str | None = None, district: str | None = None) -> dict:
    """Write the window JSON (and its shore map beside it) to ``out``; returns it. ``at`` may also be
    ``lonlat:LON,LAT`` for a plan laid on the globe."""
    world = None
    if at.startswith("lonlat:"):
        lon, lat = map(float, at[7:].split(","))
        lon0, lat0 = json.load(open(plan, encoding="utf-8"))["properties"]["anchor"]
        at = f"{(lon - lon0) * 111320 * math.cos(math.radians(lat0))},{(lat - lat0) * 110574}"
        world = world_at(lon, lat)
    return _run(argparse.Namespace(plan=plan, out=out, at=at, size=size, land=land, seed=seed, condition=condition,
                                   describe=describe, climate=climate, people=people, culture=culture,
                                   district=district, world=world))


BAND_DEG = 0.25  # as the engine's battle-map tiles (backend atlas/tiles.py): the rows of a band share their columns


def world_at(lon: float, lat: float) -> tuple[float, float]:
    """Where a spot is in a frame fixed to the world, in metres: from the south-west corner of its 0.25 degree band
    cell, a degree of longitude as long as at the band's middle (as the tiles' columns). Everything a map seeds by
    position (scattered tufts and patches, the ground's textures) is seeded here, so every map that shows a piece of
    ground draws it alike, whatever plan it was made from (a town's, anchored at the town; open country's, anchored
    at the spot) and wherever its own middle is. Small numbers, so Blender's float32 textures stay sharp."""
    b_lat = math.floor(lat / BAND_DEG) * BAND_DEG
    b_lon = math.floor(lon / BAND_DEG) * BAND_DEG
    k = 111320 * math.cos(math.radians(b_lat + BAND_DEG / 2))
    return round((lon - b_lon) * k, 3), round((lat - b_lat) * 110574, 3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("out")
    ap.add_argument("--at", default="market")
    ap.add_argument("--size", default="40x28")
    ap.add_argument("--land")
    ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--condition", choices=tuple(condition.LEVELS), help="how well kept (default: from --describe)")
    ap.add_argument("--describe", help="the place's description; picks --condition when that isn't given")
    ap.add_argument("--climate", choices=tuple(condition.CLIMATES), help="what neglect looks like (default: temperate)")
    ap.add_argument("--people", choices=tuple(condition.PEOPLES), help="who builds (default: the climate's folk)")
    ap.add_argument("--culture", choices=tuple(condition.CULTURES), help="what they live by (default: generic)")
    ap.add_argument("--district", choices=tuple(condition.DISTRICTS), help="rich, ordinary or poor (default: from the "
                                                                          "plan's district names)")
    a = ap.parse_args()
    prepare(a.plan, a.out, at=a.at, size=a.size, land=a.land, seed=a.seed, condition=a.condition, describe=a.describe,
            climate=a.climate, people=a.people, culture=a.culture, district=a.district)


def _run(a) -> dict:
    sw, sh = map(int, a.size.lower().split("x"))
    W, H = sw * SQ, sh * SQ
    layers, land = read_plan(a.plan, a.land)
    cx, cy, what = anchor(layers, a.at)
    # where things are seeded from: the world's frame when the map is laid on the globe, else the plan's
    wx, wy = getattr(a, "world", None) or (cx, cy)
    move = lambda g: shapely.affinity.translate(g, -cx, -cy)  # noqa: E731
    layers = {k: [(move(g), p) for g, p in v] for k, v in layers.items()}
    win = box(-W / 2 - 4, -H / 2 - 4, W / 2 + 4, H / 2 + 4)
    # houses, squares and the blocks split into plots are kept whole this far past the frame: a house the frame cuts
    # is built (and roofed) as it stands, so the map next door builds the same one
    win_big = win.buffer(30, join_style="mitre")

    # everything chosen at random is chosen by where it is in the plan, not by what came before it in this window:
    # the same house, tree and tuft wherever the window falls, so neighbouring maps agree where they overlap
    def wr(key, x, y):
        return random.Random(f"{key}:{x + wx:.1f},{y + wy:.1f}")

    def scatter(q, per, key):
        """Points over ``q`` about one per ``per`` m2, each with its own random: one jittered point in each cell of a
        grid laid on the plan (not the window)."""
        s = math.sqrt(max(per, 0.5))
        x0, y0, x1, y1 = q.bounds
        for i in range(math.floor((x0 + wx) / s), math.floor((x1 + wx) / s) + 1):
            for j in range(math.floor((y0 + wy) / s), math.floor((y1 + wy) / s) + 1):
                r = random.Random(f"{key}:{i},{j}:{s:.3f}")
                pt = Point(i * s + r.random() * s - wx, j * s + r.random() * s - wy)
                if q.contains(pt):
                    yield pt, r
    # no land given (nor an "earth" layer): all land; already in window coordinates, so not moved
    land = win.buffer(50) if land is None else move(land)
    water = union(layers, "water")
    rivers = [g.buffer((p.get("width") or 20) / 2) for g, p in layers.get("rivers", []) if not g.is_empty]
    if rivers:
        water = water.union(unary_union(rivers))
    if not water.is_empty:  # the plan's own water (rivers, ponds) is not land
        land = land.difference(water)

    def polys(g, min_area=0.5, within=None):
        g = shapely.make_valid(g).intersection(win if within is None else within)
        return [p for p in shapely.get_parts(g) if p.geom_type == "Polygon" and p.area > min_area]

    def rings(p):
        return [list(map(list, p.exterior.coords))[:-1]] + [list(map(list, h.coords))[:-1] for h in p.interiors]

    values = (layers.get("values") or [(None, {})])[0][1]
    village = values.get("generator") == "lwe-village" or len(list(shapely.get_parts(union(layers, "buildings")))) < 150
    out = {"size": [W, H], "squares_wh": [sw, sh], "centre": [cx, cy], "world": [wx, wy], "at": what, "kind": "village" if village else "town",
           "condition": a.condition or condition.from_text(a.describe), "climate": a.climate or "temperate"}
    cond = condition.get(out["condition"], out["climate"])
    people = a.people or condition.people_from(a.describe)
    # a village isn't paved, nor a halfling's, an orc's, a wood elf's town...: grass, earth lanes and yards
    rural = village or not condition.style(condition.buildings(out["climate"], people, a.culture))["paved"]
    dry = cond["dust"] > 0
    tuft_w = [7, 0, 2] if dry else [7, 2, 1]  # tufts, flowers, bushes: dry country has no meadow flowers, more scrub
    out["land"] = [rings(p) for p in polys(land)]
    out["sea"] = [rings(p) for p in polys(win.difference(land))]
    buildings = union(layers, "buildings")
    districts = union(layers, "districts")
    town = districts if not districts.is_empty else buildings.buffer(14, join_style="mitre")
    town = town.intersection(land)
    # the quarter the window is in, from the plan's district names (outside them: the outskirts, ordinary)
    here = shapely.Point(0, 0)
    named = next((p.get("name") for g, p in layers.get("districts", []) if g.contains(here)), None)
    out["people"], out["culture"] = people, a.culture
    out["district"] = a.district or condition.district_of(named)
    if rural:  # not paved: grass, earth lanes and yards
        town = shapely.Polygon()
    out["town"] = [rings(p) for p in polys(town)]
    roads, bridges = [], []
    for n in ROAD_LAYERS:
        for g, p in layers.get(n, []):
            band = g.buffer((p.get("width") or 4.5) / 2, cap_style="flat") if g.geom_type.endswith("String") else g
            roads.append(band)
            over = band.intersection(win.difference(land))  # where a road crosses water: a bridge
            for q in polys(over, 2):
                bridges.append(rings(q.buffer(1.0, join_style="mitre")))
    road_u = unary_union(roads) if roads else shapely.Polygon()
    out["roads"] = [rings(q) for q in polys(road_u.intersection(land).difference(town))]  # earth roads outside town
    out["bridges"] = bridges
    out["squares"] = [rings(q) for q in polys(union(layers, "squares").intersection(land), within=win_big)]
    out["greens"] = [rings(q) for q in polys(union(layers, "greens").intersection(land))]
    out["fields"] = [rings(q) for q in polys(union(layers, "fields").intersection(land).difference(road_u))]
    # walls, their towers and gates
    walls, towers, gates, wall_geoms = [], [], [], []
    for g, p in layers.get("walls", []):
        # a generator's wall width is drawn at city scale (7-8 m): a real curtain wall is about 3 m
        width = min(3.0, p.get("width") or 3.0)
        line = g.boundary if g.geom_type.endswith("Polygon") else g
        gaps = road_u.intersection(line).buffer(5.5)  # gates where roads pass
        pieces = line.difference(gaps)
        for q in polys(pieces.buffer(width / 2, cap_style="flat", join_style="mitre")):
            walls.append(rings(q))
            wall_geoms.append(q)
        for part in shapely.get_parts(line):  # towers at the wall's corners...
            for x, y in list(part.coords)[:-1] if part.is_ring else part.coords:
                pt = Point(x, y)
                if win.contains(pt) and gaps.distance(pt) > 4:
                    towers.append([x, y, 3.2])
        for piece in shapely.get_parts(pieces):  # ...and a pair either side of every gate
            for x, y in (piece.coords[0], piece.coords[-1]):
                pt = Point(x, y)
                if win.contains(pt) and gaps.distance(pt) < 1:
                    towers.append([x, y, 3.0])
        for q in shapely.get_parts(gaps):
            c = q.centroid
            if win.contains(c):  # the wall's direction through the gate, for the arch
                seg = line.intersection(q)
                seg = max(shapely.get_parts(seg), key=lambda s_: s_.length) if not seg.is_empty else None
                if seg is not None and seg.length > 0:  # the arch spans tower to tower, on the wall's line
                    (ax, ay), (bx, by) = seg.coords[0], seg.coords[-1]
                    ang = math.atan2(by - ay, bx - ax)
                    m_ = seg.interpolate(0.5, normalized=True)
                    gates.append([m_.x, m_.y, width, ang, seg.length])
                else:
                    gates.append([c.x, c.y, width, 0.0, 8.0])
    out["walls"], out["towers"], out["gates"] = walls, towers, gates
    held = strongholds(layers, road_u, land, win_big, out, rings, polys)
    # houses: plan footprints squared up; town-scale blocks split into plots; kept off the quay and the roads
    quay = win_big.difference(land).buffer(5)
    houses = []
    # each footprint on its own: a generator's houses share walls, so a union would merge whole streets into blocks
    house_kinds = []
    # our own city plans draw their temples as landmarks: built as temples (their other landmarks, the palace,
    # baths and amphitheatre, wait for builders of their own)
    temples = [(g, {"kind": "temple"}) for g, p in layers.get("landmarks", [])
               if p.get("kind") == "temple" and g.geom_type in ("Polygon", "MultiPolygon")]
    for g0, p0 in layers.get("buildings", []) + temples:
        kinds = p0.get("kinds") or []  # our village plans name each building: house, barn, church, inn...
        for idx, g in enumerate(shapely.get_parts(g0)):
            # a plan on the globe groups its buildings by kind (the engine's atlas.buildings); a temple is built
            # as the climate builds its church
            kind = kinds[idx] if idx < len(kinds) else p0.get("kind") or "house"
            kind = "church" if kind == "temple" else kind
            # whole, not cut by the window: a block is split into the same plots wherever the window falls
            for q in [p for p in shapely.get_parts(shapely.make_valid(g))
                      if p.geom_type == "Polygon" and p.area > 0.5 and p.intersects(win_big)]:
                keep_off = quay.union(road_u)
                if q.area > 260 and kind == "house":
                    new = [h for h in plots(q, keep_off, wr("plots", q.centroid.x, q.centroid.y))
                           if h.intersects(win_big)]
                elif kind in ("church", "chapel"):  # split into tower, nave and chancel, each its own roof
                    parts_ = church_parts(q, big=kind == "church")
                    houses += [g_ for g_, _ in parts_]
                    house_kinds += [k_ for _, k_ in parts_]
                    continue
                else:
                    new = squared(q.difference(keep_off))
                    if kind in ARENAS:  # a ring of galleries: its plot is the circle in the footprint's rectangle
                        new = [arena_plot(h) for h in new]
                houses += new
                house_kinds += [kind] * len(new)
    if not held.is_empty:  # a stronghold's ground is its own
        keep_h = [i for i, h in enumerate(houses) if not h.intersects(held)]
        houses, house_kinds = [houses[i] for i in keep_h], [house_kinds[i] for i in keep_h]
    out["houses"] = [rings(h) for h in houses]
    out["house_kinds"] = house_kinds
    # who lives in each house: the district it stands in (a house on a quarter's edge as its own quarter builds)
    named_d = [(g, p.get("name")) for g, p in layers.get("districts", [])]
    out["house_districts"] = [a.district or condition.district_of(
        next((n for g, n in named_d if g.contains(h.centroid)), None)) for h in houses]
    blocks = unary_union(houses) if houses else shapely.Polygon()
    # the churchyard: the open ground round a temple or chapel, grassed, its graves in rows (heads west, facing east)
    kirk = unary_union([h for h, k in zip(houses, house_kinds) if k in ("church", "tower")])
    out["churchyards"], out["graves"] = [], []
    if not kirk.is_empty:
        yard = (kirk.buffer(14, join_style="mitre").difference(blocks.buffer(1.0)).difference(road_u.buffer(0.8))
                .difference(union(layers, "squares")).intersection(land))
        yard = unary_union([q for q in polys(yard, 30) if q.distance(kirk) < 3])
        out["churchyards"] = [rings(q) for q in polys(yard.intersection(win_big))]
        inner = yard.buffer(-0.9).intersection(win_big)
        x0, y0, x1, y1 = inner.bounds if not inner.is_empty else (0, 0, 0, 0)
        # on the plan's own grid (rows run north-south, a grave every 1.5 m), so the map next door has the same ones
        for i in range(math.floor((x0 + wx) / 2.6), math.floor((x1 + wx) / 2.6) + 1):
            for j in range(math.floor((y0 + wy) / 1.5), math.floor((y1 + wy) / 1.5) + 1):
                gx_, gy_, gr = i * 2.6 - wx, j * 1.5 - wy, random.Random(f"grave:{i},{j}")
                pt = Point(gx_ + gr.uniform(-0.15, 0.15), gy_ + gr.uniform(-0.1, 0.1))
                if gr.random() < 0.25 or not inner.contains(pt.buffer(0.6)) or pt.distance(kirk) < 2.0:
                    continue
                out["graves"].append([pt.x, pt.y, gr.choices(["stone", "ledger", "tomb", "mound"], [6, 2, 1, 2])[0]])
    out["yards"] = [rings(q) for q in polys(blocks.buffer(2.5, join_style="round").difference(road_u)
                                             .intersection(land))] if rural else []
    out["pavements"] = [] if rural else [rings(q) for q in polys(blocks.buffer(1.6, join_style="mitre").difference(blocks)
                                                .intersection(town))]
    # verges: where one ground meets another, a patchy band of trodden earth and grime (house feet, lane edges, the
    # foot of a wall), so materials don't meet at a ruled line
    edge = [unary_union(wall_geoms).buffer(1.6)] if wall_geoms else []
    if rural:
        yards_g = blocks.buffer(2.5, join_style="round").difference(road_u).intersection(land)
        greens_g = union(layers, "greens")
        edge.append(yards_g.buffer(1.2).difference(yards_g.buffer(-0.8)).difference(greens_g))  # the yard frays out
        edge.append(road_u.buffer(1.5).difference(road_u))
    else:
        edge.append(road_u.buffer(1.5).difference(road_u).difference(town))
    verge = unary_union(edge).difference(blocks).intersection(land).intersection(win) if edge else shapely.Polygon()
    out["verges"] = [rings(q) for q in polys(verge)]
    # hedgerows: along the edges of a village's fields (not across its lanes or into its houses)
    out["hedges"] = []
    if village:
        fields_u = union(layers, "fields").intersection(land).difference(road_u)
        keep = road_u.buffer(1.5).union(blocks.buffer(2.0))
        for q in polys(fields_u):
            line = q.exterior.intersection(win.buffer(-0.5)).difference(keep)
            for part in shapely.get_parts(line):
                if part.length > 3:
                    out["hedges"].append([list(c) for c in part.coords])
    out["coping"] = [rings(p) for p in polys(land.difference(land.buffer(-0.8)).intersection(town.buffer(6)))]
    # piers
    out["piers"] = []
    for g, p in layers.get("planks", []):
        for part in shapely.get_parts(g):
            line = to_shore(part, land)
            if line.intersects(win):
                out["piers"].append({"line": list(map(list, line.coords)), "width": min(3.2, p.get("width") or 3.0)})
    # trees: the plan's own, else scattered over greens and round the edge of town
    trees = [[pt.x, pt.y, wr("tree", pt.x, pt.y).uniform(2.2, 3.6)] for g, _ in layers.get("trees", [])
             for pt in shapely.get_parts(g) if win.contains(pt)]
    if not trees:
        grow = union(layers, "greens").intersection(land).difference(road_u).difference(blocks.buffer(2))
        for q in polys(grow, 20):
            for pt, r in scatter(q, 45, "green"):
                if r.random() < 0.7:
                    trees.append([pt.x, pt.y, r.uniform(2.0, 3.4)])
    # a village green dressed as the references dress open grass: paths worn from the well (or whatever stands on
    # the green) to the nearest lanes, trees round its edge, and tufts, flowers and bushes scattered through it
    out["tufts"] = []
    if village:
        greens_v = union(layers, "greens").intersection(land).intersection(win).difference(road_u)
        worn = []
        for g, p in layers.get("landmarks", []):
            if greens_v.buffer(1).contains(g) and not road_u.is_empty:
                for k in range(2):
                    near = shapely.ops.nearest_points(g, road_u.difference(g.buffer(8 + 14 * k)))[1]                         if k else shapely.ops.nearest_points(g, road_u)[1]
                    worn.append(LineString([(g.x, g.y), (near.x, near.y)]).buffer(0.9))
        worn_u = unary_union(worn).intersection(win) if worn else shapely.Polygon()
        if not worn_u.is_empty:
            out["verges"] += [rings(q) for q in polys(worn_u.difference(blocks))]
        busy = worn_u.buffer(0.6).union(road_u.buffer(0.8)).union(blocks.buffer(2))
        greens_all = union(layers, "greens").intersection(land).difference(road_u)
        for q in [p for p in shapely.get_parts(shapely.make_valid(greens_all))
                  if p.geom_type == "Polygon" and p.area > 60 and p.intersects(win_big)]:
            rim = q.buffer(-3.0).exterior if not q.buffer(-3.0).is_empty and q.buffer(-3.0).geom_type == "Polygon" \
                else None
            if rim is not None and q.area > 400:
                r = wr("rim", q.centroid.x, q.centroid.y)
                d = r.uniform(0, 10)
                while d < rim.length:
                    pt = rim.interpolate(d)
                    if win.contains(pt) and not busy.contains(pt) and \
                            all(math.dist((pt.x, pt.y), t[:2]) > 5 for t in trees):
                        trees.append([pt.x, pt.y, r.uniform(2.2, 3.4)])
                    else:
                        r.uniform(2.2, 3.4)  # the same draws either way, so the next tree is the same one
                    d += r.uniform(9, 18)
        # tufts over all open grass, not only the green
        fields_g = union(layers, "fields")
        open_ = land.intersection(win).difference(road_u).difference(fields_g).difference(busy)
        for q in polys(open_, 4):
            for pt, r in scatter(q, 7 / cond["weeds"], "tuft"):
                out["tufts"].append([pt.x, pt.y, r.choices(["tuft", "flowers", "bush"], tuft_w)[0]])
    if cond["weeds"] > 1:  # a neglected place: weeds in the cobbles' joints and thick at the house feet
        walls_g = unary_union(wall_geoms) if wall_geoms else shapely.Polygon()
        paved = (road_u.union(town) if not village else road_u).intersection(land).intersection(win)            .difference(blocks).difference(walls_g)
        feet = blocks.buffer(0.9).difference(blocks).union(walls_g.buffer(1.2).difference(walls_g))            .intersection(land).intersection(win)
        grass = shapely.Polygon() if village else             land.intersection(win).difference(town).difference(road_u).difference(walls_g.buffer(0.5))
        for q, per, key in [(g, 45 / cond["weeds"], "weed_paved") for g in polys(paved, 1)] + \
                [(g, 6 / cond["weeds"], "weed_feet") for g in polys(feet, 0.5)] + \
                [(g, 14 / cond["weeds"], "weed_grass") for g in polys(grass, 2)]:
            for pt, r in scatter(q, per, key):
                out["tufts"].append([pt.x, pt.y, r.choices(["tuft", "flowers", "bush"],
                                                           [8, 0 if dry else 1, cond["weeds"] / (1.5 if dry else 3)])[0]])
    out["drifts"] = drifts(cond, scatter, blocks, wall_geoms, road_u, town, rural, land, win, polys, rings)
    if not held.is_empty:
        trees = [t for t in trees if held.distance(Point(t[:2])) > t[2] * 0.6]
        out["tufts"] = [t for t in out["tufts"] if not held.contains(Point(t[:2]))]
    out["trees"] = trees
    out["landmarks"] = [{"x": g.x, "y": g.y, **p} for g, p in layers.get("landmarks", [])
                        if g.geom_type == "Point" and win.contains(g)]
    # distance from the shore, for the water shader: 0..255 is 0..25 m, over the frame plus 10 m round it
    RES = 0.15
    ew, eh = W + 20, H + 20
    xs = np.arange(-ew / 2 + RES / 2, ew / 2, RES)
    ys = np.arange(eh / 2 - RES / 2, -eh / 2, -RES)
    gx, gy = np.meshgrid(xs, ys)
    dist = shapely.distance(shapely.points(gx.ravel(), gy.ravel()), land).reshape(gx.shape)
    out["shore_png"] = a.out.replace(".json", "_shore.png")
    Image.fromarray(np.clip(dist / 25 * 255, 0, 255).astype(np.uint8)).save(out["shore_png"])
    json.dump(out, open(a.out, "w"))
    print(what, {k: len(v) for k, v in out.items() if isinstance(v, list) and k not in ("size", "squares_wh", "centre")})
    return out


if __name__ == "__main__":
    main()
