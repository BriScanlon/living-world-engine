"""Dungeon layouts: rooms and the ways between them, level by level, in battle-map squares (5 ft).

Deterministic from the seed. Built dungeons get rectangular rooms on whole squares and corridors one square wide
along the half-square lines (so they fill whole squares), with a door where a corridor meets a room; cave dungeons
get rounded rock chambers joined by wandering passages two squares wide. Rooms are joined by a spanning tree (nearest
first) plus a few loops, so it isn't all dead ends; some loops are secret (a secret door, a hidden squeeze). Every
level after the first starts with its stairs up exactly under the level above's stairs down: the maps line up.

A level is a dict: ``size`` [w, h], ``rooms`` (id, n, role, cave, pts, x, y, w, h, cx, cy, hidden: reached only by a secret way), ``ways``
(a, b, pts = centre line, width, secret, doors: [{at, room, kind}]) and ``stairs`` (up/down room ids).
"""
from __future__ import annotations

import math
import random
from typing import Any

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from dungeon.kinds import BOSS, ENTRANCE, KINDS, STAIRS_DOWN, STAIRS_UP, TREASURE

GAP = 3            # squares between rooms (a corridor and its walls fit)
LOOPS = 0.3        # chance each room gets an extra way to a near room it isn't joined to
SECRET = 0.35      # chance a loop is secret
SIZES = {BOSS: (7, 10), TREASURE: (4, 6), ENTRANCE: (5, 7), STAIRS_UP: (4, 6), STAIRS_DOWN: (4, 6)}
SIZE = (4, 8)      # other rooms: side between these (squares)


def level_size(rooms: int) -> int:
    return max(24, min(80, int(round(math.sqrt(rooms) * 9 + 8))))


def _rect(x: int, y: int, w: int, h: int) -> dict[str, Any]:
    return {"x": x, "y": y, "w": w, "h": h, "pts": [[x, y], [x + w, y], [x + w, y + h], [x, y + h]],
            "cx": x + w // 2 + 0.5, "cy": y + h // 2 + 0.5}


BLOB_N = 14
BLOB_IN, BLOB_OUT = 0.75, 1.15
# A blob holds the disc of BLOB_CORE x r round its centre, less CORE_MARGIN: its points lie at BLOB_IN..BLOB_OUT x r,
# so an edge between two of them passes no nearer the centre than below (worst when one is at each end of the range);
# rounding off only adds, the 0.15 simplify and 0.01 rounding take away less than the margin. _place turns down a
# cave whose disc already comes too near a room before drawing it.
_K, _A = BLOB_OUT / BLOB_IN, 2 * math.pi / BLOB_N
BLOB_CORE = BLOB_IN * min(k * math.sin(_A) / math.sqrt(1 + k * k - 2 * k * math.cos(_A))
                          for k in [1 + (_K - 1) * i / 50 for i in range(51)])
CORE_MARGIN = 0.25


def _blob(cx: float, cy: float, r: float, rng: random.Random, radii: list[float] | None = None) -> dict[str, Any]:
    n = BLOB_N
    radii = radii if radii is not None else [r * rng.uniform(BLOB_IN, BLOB_OUT) for _ in range(n)]
    pts = []
    for i, rr in enumerate(radii):
        a = 2 * math.pi * i / n
        pts.append([round(cx + rr * math.cos(a), 2), round(cy + rr * math.sin(a), 2)])
    poly = Polygon(pts).buffer(0.6).buffer(-0.6)  # rounded off
    xs, ys = zip(*poly.exterior.coords)
    pts = [[round(x, 2), round(y, 2)] for x, y in list(poly.simplify(0.15).exterior.coords)[:-1]]
    return {"x": min(xs), "y": min(ys), "w": max(xs) - min(xs), "h": max(ys) - min(ys), "pts": pts,
            "cx": round(cx, 2), "cy": round(cy, 2)}


def _poly(room: dict[str, Any]) -> Polygon:
    return Polygon(room["pts"])


def _box(room: dict[str, Any]) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in room["pts"]], [p[1] for p in room["pts"]]
    return min(xs), min(ys), max(xs), max(ys)


def _square(room: dict[str, Any]) -> bool:
    """An upright rectangle (a built room): four corners on two xs and two ys."""
    pts = room["pts"]
    return len(pts) == 4 and len({p[0] for p in pts}) == 2 and len({p[1] for p in pts}) == 2


def _box_gap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    dx, dy = max(0.0, b[0] - a[2], a[0] - b[2]), max(0.0, b[1] - a[3], a[1] - b[3])
    return math.hypot(dx, dy)


def _clear(cand: dict[str, Any], rooms: list[dict], polys: list, boxes: list, rect: list[bool]) -> bool:
    """Every room at least GAP away. The boxes' gap is never more than the shapes' (so a wide one settles it), and
    is the shapes' gap between two rectangles: geometry only for near curved rooms."""
    box, square = _box(cand), _square(cand)
    p = None
    for i, o in enumerate(rooms):
        gap = _box_gap(box, boxes[i])
        if gap >= GAP:
            continue
        if square and rect[i]:
            return False
        p = p or _poly(cand)
        if p.distance(polys[i]) < GAP:
            return False
    return True


def _place(rng: random.Random, size: int, rooms: list[dict], cave: bool, role: str,
           at: tuple[float, float] | None = None) -> dict[str, Any] | None:
    lo, hi = SIZES.get(role, SIZE)
    polys = [_poly(o) for o in rooms]
    boxes = [_box(o) for o in rooms]
    rect = [_square(o) for o in rooms]
    for _ in range(400):
        if cave:
            r = rng.uniform(lo, hi) / 2 + 0.5
            cx, cy = at if at else (rng.uniform(r + 1, size - r - 1), rng.uniform(r + 1, size - r - 1))
            radii = [r * rng.uniform(BLOB_IN, BLOB_OUT) for _ in range(BLOB_N)]
            core = r * BLOB_CORE - CORE_MARGIN
            centre = Point(cx, cy)
            if any(_box_gap((cx, cy, cx, cy), boxes[i]) - core < GAP and centre.distance(polys[i]) - core < GAP
                   for i in range(len(rooms))):
                cand = None  # holds a disc that already comes too near a room: it can't fit
            else:
                cand = _blob(cx, cy, r, rng, radii)
        else:
            w, h = rng.randint(lo, hi), rng.randint(lo, hi)
            if at:
                x, y = int(at[0] - w // 2 - 0.5), int(at[1] - h // 2 - 0.5)
            else:
                x, y = rng.randint(1, size - w - 1), rng.randint(1, size - h - 1)
            if x < 1 or y < 1 or x + w > size - 1 or y + h > size - 1:
                if at:
                    x, y = max(1, min(size - w - 1, x)), max(1, min(size - h - 1, y))
                else:
                    continue
            cand = _rect(x, y, w, h)
        if cand is not None and _clear(cand, rooms, polys, boxes, rect):
            return cand
        if at:  # the stairs must line up: shrink until it fits
            lo, hi = max(3, lo - 1), max(3, hi - 1)
    return None


def _route(a: dict, b: dict, cave: bool, rng: random.Random) -> list[list[LineString]]:
    """Candidate centre lines from a to b, best first."""
    (ax, ay), (bx, by) = (a["cx"], a["cy"]), (b["cx"], b["cy"])
    if cave:
        out = []
        for _ in range(3):
            mid = [(ax + bx) / 2 + rng.uniform(-3, 3), (ay + by) / 2 + rng.uniform(-3, 3)]
            q1 = [(ax + mid[0]) / 2 + rng.uniform(-1.5, 1.5), (ay + mid[1]) / 2 + rng.uniform(-1.5, 1.5)]
            q3 = [(mid[0] + bx) / 2 + rng.uniform(-1.5, 1.5), (mid[1] + by) / 2 + rng.uniform(-1.5, 1.5)]
            out.append(LineString([(ax, ay), q1, mid, q3, (bx, by)]))
        return out
    first = [LineString([(ax, ay), (bx, ay), (bx, by)]), LineString([(ax, ay), (ax, by), (bx, by)])]
    rng.shuffle(first)
    return first


def _join(a: dict, b: dict, rooms: list[dict], cave: bool, rng: random.Random, must: bool) -> dict | None:
    width = 2.0 if cave else 1.0
    others = [_poly(r).buffer(0.75) for r in rooms if r is not a and r is not b]
    best, hits_best = None, None
    for line in _route(a, b, cave, rng):
        body = line.buffer(width / 2, cap_style=2)
        hits = sum(1 for o in others if body.intersects(o))
        if hits_best is None or hits < hits_best:
            best, hits_best = line, hits
        if hits == 0:
            break
    if best is None or (hits_best and not must):
        return None
    pa, pb = _poly(a), _poly(b)
    rest = best.difference(unary_union([pa, pb]))
    parts = [rest] if rest.geom_type == "LineString" else list(getattr(rest, "geoms", []))
    parts = [p for p in parts if p.length > 0.01]
    if not parts:  # rooms touching: a doorway in the shared wall
        mid = pa.exterior.interpolate(pa.exterior.project(Point(b["cx"], b["cy"])))
        line = LineString([(mid.x, mid.y), (mid.x + 0.01, mid.y)])
    else:
        line = max(parts, key=lambda p: p.length) if len(parts) > 1 else parts[0]
        # keep the whole of the line between the two rooms (it may wander out and back into one)
        coords = [c for p in parts for c in p.coords]
        line = LineString(coords) if len(parts) > 1 and len(coords) > 1 else line
    ends = [Point(line.coords[0]), Point(line.coords[-1])]

    def door(room: dict, poly: Polygon) -> dict:
        p = min(ends, key=lambda e: e.distance(poly))
        q = poly.exterior.interpolate(poly.exterior.project(p))
        return {"at": [round(q.x, 2), round(q.y, 2)], "room": room["id"]}

    return {"a": a["id"], "b": b["id"], "pts": [[round(x, 2), round(y, 2)] for x, y in line.coords],
            "width": width, "secret": False, "doors": [door(a, pa), door(b, pb)], "crosses": hits_best or 0}


def _graph(n: int, ways: list[dict], ids: list[str]) -> dict[str, set[str]]:
    g = {i: set() for i in ids}
    for w in ways:
        g[w["a"]].add(w["b"])
        g[w["b"]].add(w["a"])
    return g


def _far(g: dict[str, set[str]], start: str, open_only: set[str] | None = None) -> list[str]:
    """Rooms by number of steps from ``start`` (nearest first)."""
    seen, order, q = {start}, [start], [start]
    while q:
        nxt = []
        for r in q:
            for o in sorted(g[r]):
                if o not in seen:
                    seen.add(o)
                    order.append(o)
                    nxt.append(o)
        q = nxt
    return order


def make_level(seed: Any, kind: str, index: int, levels: int, rooms: int, size: int,
               stairs_at: tuple[float, float] | None, numbering: int, d: dict[str, Any] | None = None) -> dict[str, Any]:
    d = d or KINDS[kind]
    cave = d["cave"]
    rng = random.Random(f"{seed}|level|{index}")
    placed: list[dict] = []
    first_role = ENTRANCE if index == 0 else STAIRS_UP
    if index == 0:
        at = (size / 2 + rng.uniform(-size / 6, size / 6), size - 5.0)  # the way in at the map's bottom edge
    else:
        at = stairs_at
    first = _place(rng, size, placed, cave, first_role, at)
    first = first or _place(rng, size, placed, cave, first_role)
    first["role"] = first_role
    placed.append(first)
    tries = 0
    while len(placed) < rooms and tries < rooms * 6:
        tries += 1
        r = _place(rng, size, placed, cave, "room" if len(placed) < rooms - 1 or index < levels - 1 else BOSS)
        if r:
            r["role"] = ""
            placed.append(r)
    for i, r in enumerate(placed):
        r["id"] = f"L{index + 1}R{i + 1}"
        r["cave"] = cave
        r["hidden"] = False
    ids = [r["id"] for r in placed]
    by = {r["id"]: r for r in placed}
    # spanning tree, nearest first (Prim)
    ways: list[dict] = []
    inside, outside = {ids[0]}, set(ids[1:])
    dist = lambda a, b: math.hypot(by[a]["cx"] - by[b]["cx"], by[a]["cy"] - by[b]["cy"])  # noqa: E731
    while outside:
        a, b = min(((a, b) for a in sorted(inside) for b in sorted(outside)), key=lambda p: (dist(*p), p))
        w = _join(by[a], by[b], placed, cave, rng, must=True)
        ways.append(w)
        inside.add(b)
        outside.discard(b)
    joined = {(w["a"], w["b"]) for w in ways} | {(w["b"], w["a"]) for w in ways}
    for a in ids:  # a few loops
        if rng.random() >= LOOPS:
            continue
        near = sorted((b for b in ids if b != a and (a, b) not in joined), key=lambda b: (dist(a, b), b))[:2]
        for b in near:
            w = _join(by[a], by[b], placed, cave, rng, must=False)
            if w:
                w["secret"] = rng.random() < SECRET
                ways.append(w)
                joined |= {(a, b), (b, a)}
                break
    # roles: the far end is the stairs down (or the boss on the last level), treasure near the boss, a dead end
    # reached only by a secret way becomes a secret room
    g = _graph(len(ids), [w for w in ways if not w["secret"]], ids)
    order = _far(g, ids[0])
    last = index == levels - 1
    far = order[-1] if len(order) > 1 else ids[0]
    by[far]["role"] = BOSS if last else STAIRS_DOWN
    if last and len(order) > 2:
        beside = sorted(_graph(len(ids), ways, ids)[far] - {ids[0]}) or [order[-2]]
        tre = next((r for r in beside if not by[r]["role"]), order[-2])
        if not by[tre]["role"]:
            by[tre]["role"] = TREASURE
    unreached = [r for r in ids if r not in order]  # only reached by a secret way
    for r in unreached:
        by[r]["hidden"] = True
        if last and not any(x["role"] == TREASURE for x in placed):
            by[r]["role"] = TREASURE
    pool = list(d["rooms"])
    rng.shuffle(pool)
    k = 0
    for r in placed:
        if not r["role"]:
            r["role"] = pool[k % len(pool)]
            k += 1
    for i, r in enumerate(placed):
        r["n"] = numbering + i
    for w in ways:
        kindof = "secret" if w["secret"] else ("arch" if cave else "door")
        for dr in w["doors"]:
            dr["kind"] = kindof
    stairs = {"up": ids[0] if index else None, "down": far if not last else None}
    return {"index": index, "size": [size, size], "cave": cave, "rooms": placed, "ways": ways, "stairs": stairs}


def make(seed: Any, kind: str, levels: int, rooms_per_level: int, d: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """``d``: the kind as a flavour makes it (``dungeon.flavours.definition``), else the kind's own."""
    levels = max(1, min(4, int(levels)))
    rooms_per_level = max(3, min(15, int(rooms_per_level)))
    size = level_size(rooms_per_level)
    out, stairs_at, n = [], None, 1
    for i in range(levels):
        lv = make_level(seed, kind, i, levels, rooms_per_level, size, stairs_at, n, d)
        n += len(lv["rooms"])
        down = next((r for r in lv["rooms"] if r["id"] == lv["stairs"]["down"]), None)
        stairs_at = (down["cx"], down["cy"]) if down else None
        out.append(lv)
    return out
