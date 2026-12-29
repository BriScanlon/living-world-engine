"""Lay a city out on its site (metres, x east, y north, origin the town): a Roman city of around 300 AD first.

The steps, each seeded so the same town always gets the same city:

1. **Footprint**: grown over the land from the town's spot (a wobbly disc, cut to the land) until its area fits the
   population (:data:`PEOPLE_PER_HA`).
2. **Axis**: the street grid runs along the coast (or along the main road, inland).
3. **Harbour** (``Spec.wharves``): the stretch of shore nearest the centre gets a quay, wharves out into the water
   at even spacing, two moles closing it and a lighthouse on one of them; warehouses (horrea) stand along the quay.
4. **Walls** (``Spec.walls == "boundary"``): round the whole footprint, a tower every :data:`TOWER_EVERY` m, a gate
   where each road arrives and at the ends of the two main streets; open at the harbour.
5. **Landmarks** carve their ground first: the forum (with its basilica and a temple) at the centre, then the
   palace, baths, amphitheatre, circus and temples where they fit.
6. **Wards** (Voronoi cells over the footprint) each carry a grid of streets, the old core on the main axis and the
   rest turned a little, so the city reads as grown rather than drawn; the main streets run straight from each gate
   to the forum.
7. **Buildings**: each block becomes an insula, a ring of houses round a courtyard (small blocks are built over
   whole), cut into lots.
8. **Districts**: wards grouped round the core and by direction, named from what is in them (or the DM's names).
9. **Outside the walls**: the roads on to the country, tombs along them, a little sprawl at the gates, an aqueduct
   from the hills, and fields.

The result is a FeatureCollection in the shape Watabou's City Generator exports (``atlas.townmap``: ``earth``,
``water``, ``roads``, ``walls``, ``planks``, ``buildings``, ``squares``, ``greens``, ``fields``, named ``districts``)
plus ``towers``, ``landmarks`` (named, with a ``kind``) and ``aqueducts``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import LineString, MultiPoint, Point, Polygon, box, mapping
from shapely.ops import linemerge, nearest_points, substring, unary_union

from atlas.citygen.site import Site

PEOPLE_PER_HA = 180          # a crowded ancient city inside its walls
WARD_KM2 = 0.22              # ground per ward
BLOCK = (75.0, 48.0)         # insula, along and across the grid (m)
STREET_W, MAIN_W, WARD_STREET_W = 6.0, 12.0, 7.0
INSULA_DEPTH = (13.0, 19.0)  # houses round the courtyard
LOT = (11.0, 15.0)           # lots along the street
WALL_W, TOWER_EVERY, TOWER_SIZE = 6.0, 30.0, 9.0
RING_W = 10.0               # the street inside the walls
WHARF_EVERY, WHARF_LEN = 38.0, (45.0, 85.0)
FIELDS_OUT = (220.0, 2600.0)  # farmland, from and to this far outside the walls


# Street layouts, chosen apart from the style of the buildings and landmarks:
# * "grown": lanes that grew over centuries (old Rome, medieval London): irregular blocks, main streets that wander
#   from the gates to the centre;
# * "planned": a founded colony (a Roman castrum): a regular core on the main axis, each outer ward's grid turned a
#   little, main streets straight from the gates to the forum;
# * "grid": one plan for the whole city (Alexandria): a single grid, two great avenues crossing at the centre, the
#   roads from the gates joining the grid.
LAYOUTS = {
    "grown": {"cell": 64.0, "main_w": 10.0},
    "planned": {"block": BLOCK, "main_w": MAIN_W, "turn": 0.16},
    "grid": {"block": (96.0, 58.0), "main_w": 24.0},
    # * "citadel": a proud people's walled mountain hold in rings (atlas.citygen.citadel), not a Roman city at all
    "citadel": {"main_w": 8.0},
}


@dataclass
class Spec:
    population: int
    style: str = "roman"
    layout: str = "planned"            # see LAYOUTS
    walls: str = "boundary"            # "boundary" | "none"
    wharves: int = 0                   # 0: no port
    landmarks: list[str] = field(default_factory=lambda: ["forum", "temple"])
    district_names: list[str] = field(default_factory=list)
    landmark_names: dict[str, str] = field(default_factory=dict)  # kind -> the world's own name (palace: "Palace of the Sun")
    seed: int = 0
    name: str = ""
    street_style: str = ""             # atlas.citygen.streets.STYLES; "" = from ``style``


def _rect(cx: float, cy: float, w: float, h: float, angle: float) -> Polygon:
    return affinity.rotate(box(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2), angle, origin=(cx, cy),
                           use_radians=True)


def _oval(cx: float, cy: float, w: float, h: float, angle: float) -> Polygon:
    return affinity.rotate(affinity.scale(Point(cx, cy).buffer(1, 48), w / 2, h / 2), angle, origin=(cx, cy),
                           use_radians=True)


def _polys(g) -> list[Polygon]:
    return [p for p in shapely.get_parts(g) if p.geom_type == "Polygon" and not p.is_empty]


def _largest(g):
    ps = _polys(g)
    return max(ps, key=lambda p: p.area) if ps else Polygon()


# ------------------------------------------------------------------------------------------- 1, 2: footprint, axis
def _sea_heading(land) -> float | None:
    vx = vy = 0.0
    n = 0
    for r in (600, 1200, 2000, 3000, 4500):
        for k in range(36):
            a = math.radians(k * 10 + 5)
            if not land.contains(Point(r * math.cos(a), r * math.sin(a))):
                vx, vy, n = vx + math.cos(a), vy + math.sin(a), n + 1
    if not n or math.hypot(vx, vy) < 0.05 * n:
        return None
    return math.atan2(vy, vx)


def _centre(land) -> Point:
    """The town's spot, or the nearest point well inside the land."""
    o = Point(0, 0)
    inner = land.buffer(-150)
    if inner.contains(o):
        return o
    return nearest_points(inner if not inner.is_empty else land, o)[0]


def footprint(site: Site, spec: Spec, rng: np.random.Generator) -> tuple[Polygon, Point]:
    target = spec.population / PEOPLE_PER_HA * 10_000
    c = _centre(site.land)
    k = np.arange(96) * 2 * math.pi / 96
    wobble = sum(rng.uniform(0.10, 0.20) / h ** 0.7 * np.cos(h * k + rng.uniform(0, 2 * math.pi))
                 for h in (2, 3, 4, 6, 9))

    def grown(r: float) -> Polygon:
        disc = Polygon(np.c_[c.x + r * (1 + wobble) * np.cos(k), c.y + r * (1 + wobble) * np.sin(k)])
        parts = _polys(disc.intersection(site.land))
        hit = [p for p in parts if p.buffer(1).contains(c)] or parts
        return max(hit, key=lambda p: p.area) if hit else Polygon()

    lo, hi = 100.0, 7000.0
    for _ in range(28):
        mid = (lo + hi) / 2
        if grown(mid).area < target:
            lo = mid
        else:
            hi = mid
    fp = grown(hi).buffer(40).buffer(-40).simplify(4)
    return _largest(fp), c


def axis_angle(site: Site, centre: Point) -> tuple[float, float | None]:
    """The grid's angle (radians, folded into [0, pi/2)) and which way the sea lies (None inland)."""
    sea = _sea_heading(site.land)
    a = (sea + math.pi / 2) if sea is not None else (site.roads[0] if site.roads else 0.0)
    return a % (math.pi / 2), sea


# ------------------------------------------------------------------------------------------- 3: harbour
def harbour(fp: Polygon, site: Site, centre: Point, spec: Spec, rng: np.random.Generator) -> dict[str, Any]:
    out: dict[str, Any] = {"wharves": [], "moles": [], "quay": Polygon(), "stretch": None, "lighthouse": None,
                           "horrea": []}
    if spec.wharves <= 0:
        return out
    sea = fp.buffer(3000).difference(site.land)
    shore = fp.boundary.intersection(sea.buffer(8))
    if shore.geom_type == "MultiLineString":
        shore = linemerge(shore)
    lines = [g for g in shapely.get_parts(shore) if g.geom_type == "LineString" and g.length > 100]
    if not lines:
        return out
    line = min(lines, key=lambda g: g.distance(centre))
    mid = line.project(centre)
    want = min(max(spec.wharves * WHARF_EVERY, 250.0), line.length * 0.7)
    a0 = max(0.0, min(mid - want / 2, line.length - want))
    stretch = substring(line, a0, a0 + want)
    out["stretch"] = stretch
    out["quay"] = stretch.buffer(16, cap_style="flat").intersection(fp)

    def normal_to_sea(d: float) -> tuple[Point, float, float]:
        p = stretch.interpolate(d)
        q = stretch.interpolate(min(stretch.length, d + 5)) if d + 5 <= stretch.length else stretch.interpolate(d - 5)
        tx, ty = q.x - p.x, q.y - p.y
        n = math.hypot(tx, ty) or 1
        nx, ny = -ty / n, tx / n
        if site.land.contains(Point(p.x + nx * 20, p.y + ny * 20)):
            nx, ny = -nx, -ny
        return p, nx, ny

    count = max(2, int(stretch.length // WHARF_EVERY))
    for i in range(count):
        p, nx, ny = normal_to_sea((i + 0.5) * stretch.length / count)
        ln = rng.uniform(*WHARF_LEN)
        pier = LineString([(p.x, p.y), (p.x + nx * ln, p.y + ny * ln)])
        if pier.difference(site.land.buffer(2)).length > ln * 0.6:
            out["wharves"].append(pier)
    # two moles from the ends, curving towards each other
    for end, sign in ((0.0, 1), (stretch.length, -1)):
        p, nx, ny = normal_to_sea(min(max(end, 1), stretch.length - 1))
        q = stretch.interpolate(stretch.length - end if end == 0 else 0)
        tx, ty = q.x - p.x, q.y - p.y
        t = math.hypot(tx, ty) or 1
        tx, ty = tx / t, ty / t
        reach = WHARF_LEN[1] + 90
        pts = [(p.x, p.y), (p.x + nx * reach * 0.6, p.y + ny * reach * 0.6),
               (p.x + nx * reach + tx * want * 0.22, p.y + ny * reach + ty * want * 0.22)]
        out["moles"].append(LineString(pts))
    tip = out["moles"][0].coords[-1]
    out["lighthouse"] = Point(tip).buffer(11)
    # warehouses along the quay, just inland
    for i in range(min(6, max(2, spec.wharves // 5))):
        p, nx, ny = normal_to_sea((i + 0.5) * stretch.length / min(6, max(2, spec.wharves // 5)))
        cx, cy = p.x - nx * 45, p.y - ny * 45
        out["horrea"].append(_rect(cx, cy, 62, 26, math.atan2(-nx, ny)))
    return out


# ------------------------------------------------------------------------------------------- 4: walls
def walls(fp: Polygon, site: Site, centre: Point, a: float, port: dict[str, Any], spec: Spec):
    """The wall line (with gaps for gates and the harbour), towers along it, and the gates."""
    if spec.walls != "boundary":
        return [], [], []
    ring = _largest(fp.buffer(-WALL_W)).exterior
    bearings = list(site.roads) + [a + k * math.pi / 2 for k in range(4)]
    gates: list[tuple[Point, float]] = []
    for b in bearings:
        ray = LineString([(centre.x, centre.y), (centre.x + 9000 * math.cos(b), centre.y + 9000 * math.sin(b))])
        hit = ray.intersection(ring)
        pts = [p for p in shapely.get_parts(hit) if p.geom_type == "Point"]
        if not pts:
            continue
        p = min(pts, key=lambda q: q.distance(centre))
        on_shore = not site.land.buffer(-60).contains(p)
        if on_shore or any(p.distance(g) < 120 for g, _ in gates):
            continue
        gates.append((p, b))
    cut = unary_union([g.buffer(9) for g, _ in gates] + ([port["stretch"].buffer(28)] if port["stretch"] else []))
    line = ring.difference(cut)
    towers = []
    for part in shapely.get_parts(line):
        if part.geom_type != "LineString" or part.length < 10:
            continue
        n = max(1, int(part.length // TOWER_EVERY))
        for i in range(n + 1):
            d = i * part.length / n
            p, q = part.interpolate(d), part.interpolate(min(part.length, d + 2) if d + 2 <= part.length else d - 2)
            ang = math.atan2(q.y - p.y, q.x - p.x)
            towers.append(_rect(p.x, p.y, TOWER_SIZE, TOWER_SIZE, ang))
    for g, b in gates:  # a pair of towers at each gate
        for side in (-1, 1):
            towers.append(_rect(g.x + side * 12 * math.cos(b + math.pi / 2), g.y + side * 12 * math.sin(b + math.pi / 2),
                                TOWER_SIZE + 3, TOWER_SIZE + 3, b))
    return [p for p in shapely.get_parts(line) if p.geom_type == "LineString"], towers, gates


# ------------------------------------------------------------------------------------------- 5: landmarks
LANDMARKS = {  # kind: (size along, across, prefer from the centre as a share of the city's radius, label)
    "palace": ((250, 190), 0.38, "Palace"),
    "baths": ((170, 130), 0.42, "Baths"),
    "amphitheatre": ((188, 156), 0.62, "Amphitheatre"),
    "circus": ((520, 90), 0.55, "Circus"),
    "temple": ((48, 28), 0.3, "Temple"),
}


def landmarks(fp: Polygon, centre: Point, a: float, sea: float | None, spec: Spec, rng: np.random.Generator,
              taken) -> list[dict[str, Any]]:
    """Ground for each landmark (its ``zone``, cleared of streets and houses) and what stands on it."""
    radius = math.sqrt(fp.area / math.pi)
    inner = fp.buffer(-45)
    placed: list[dict[str, Any]] = []
    blocked = taken

    def put(kind: str, zone: Polygon, parts: list[tuple[str, Polygon]], label: str) -> None:
        nonlocal blocked
        placed.append({"kind": kind, "zone": zone, "parts": parts, "label": label})
        blocked = unary_union([blocked, zone.buffer(10)])

    # the forum at the centre: an open square, its basilica along one side and a temple at the end
    fw, fh = 150, 95
    forum = _rect(centre.x, centre.y, fw, fh, a)
    bas = _rect(centre.x - (fh / 2 + 22) * math.sin(a), centre.y + (fh / 2 + 22) * math.cos(a), 110, 36, a)
    tem = _rect(centre.x + (fw / 2 - 26) * math.cos(a), centre.y + (fw / 2 - 26) * math.sin(a), 30, 46, a)
    put("forum", unary_union([forum, bas]), [("squares", forum.difference(tem)), ("landmarks", bas),
                                              ("landmarks:temple", tem)], spec.landmark_names.get("forum", "Forum"))
    landward = (sea + math.pi) if sea is not None else rng.uniform(0, 2 * math.pi)
    wanted = [k for k in spec.landmarks if k in LANDMARKS and k != "temple"]
    temples = spec.landmarks.count("temple") + (spec.population // 30_000)
    for kind in wanted + ["temple"] * temples:
        (w, h), share, label = LANDMARKS[kind]
        best = None
        for _ in range(60):
            ang = landward + rng.normal(0, 1.1) if kind != "temple" else rng.uniform(0, 2 * math.pi)
            r = radius * float(np.clip(rng.normal(share, 0.12), 0.15, 0.85))
            cx, cy = centre.x + r * math.cos(ang), centre.y + r * math.sin(ang)
            zone = _oval(cx, cy, w, h, a) if kind == "amphitheatre" else _rect(cx, cy, w, h, a)
            if inner.contains(zone) and not zone.intersects(blocked):
                best = (cx, cy, zone)
                break
        if not best:
            continue
        cx, cy, zone = best
        parts: list[tuple[str, Polygon]]
        if kind == "palace":
            court = _rect(cx, cy, w * 0.42, h * 0.42, a)
            halls = zone.buffer(-6).difference(zone.buffer(-40)).difference(_rect(cx, cy - h / 2, 30, 30, a))
            parts = [("landmarks", halls), ("landmarks", _rect(cx, cy, w * 0.28, h * 0.2, a)),
                     ("greens", zone.buffer(-40).difference(court.buffer(4)).difference(_rect(cx, cy, w * 0.28, h * 0.2, a).buffer(4))),
                     ("squares", court)]
        elif kind == "baths":
            parts = [("squares", zone), ("landmarks", _rect(cx, cy, w * 0.58, h * 0.55, a)),
                     ("greens", zone.buffer(-6).difference(_rect(cx, cy, w * 0.58, h * 0.55, a).buffer(14)))]
        elif kind == "amphitheatre":
            arena = _oval(cx, cy, w * 0.48, h * 0.42, a)
            parts = [("landmarks", zone.difference(arena)), ("squares", arena)]
        elif kind == "circus":
            spina = _rect(cx, cy, w * 0.6, 8, a)
            parts = [("landmarks", zone.difference(zone.buffer(-22))), ("squares", zone.buffer(-22)), ("landmarks", spina)]
        else:
            parts = [("squares", zone.buffer(8)), ("landmarks", zone)]
        # the world's own name for it (a temple's goes on the first temple only: see _one_name_each)
        put(kind, zone if kind != "temple" else zone.buffer(8), parts,
            label if kind == "temple" else spec.landmark_names.get(kind, label))
    return placed


# ------------------------------------------------------------------------------------------- 6, 7: wards, streets, houses
def _grid_lines(poly: Polygon, cx: float, cy: float, angle: float, step: tuple[float, float], phase) -> list[LineString]:
    minx, miny, maxx, maxy = poly.bounds
    span = math.hypot(maxx - minx, maxy - miny) + 2 * max(step)
    out = []
    for k, (sx, ang) in enumerate(((step[0], angle + math.pi / 2), (step[1], angle))):
        ux, uy = math.cos(ang - math.pi / 2), math.sin(ang - math.pi / 2)  # across the lines
        dx, dy = math.cos(ang), math.sin(ang)
        n = int(span / sx) + 2
        for i in range(-n, n + 1):
            o = i * sx + phase[k]
            px, py = cx + ux * o, cy + uy * o
            out.append(LineString([(px - dx * span, py - dy * span), (px + dx * span, py + dy * span)]))
    return out


def _insula(block: Polygon, angle: float, rng: np.random.Generator) -> list[Polygon]:
    """A block's houses: in the block's own grid frame, rows of lots along its four sides round a courtyard (or
    across the whole of a small block), clipped to the block in one go (no unions: fast)."""
    b = affinity.rotate(block, -angle, origin=(0, 0), use_radians=True)
    minx, miny, maxx, maxy = b.bounds
    depth, lot, gap = rng.uniform(*INSULA_DEPTH), rng.uniform(*LOT), 0.9
    rects = []
    if maxx - minx < 2 * depth + 12 or maxy - miny < 2 * depth + 12:
        along_x = maxx - minx >= maxy - miny
        lo, hi = (minx, maxx) if along_x else (miny, maxy)
        for t in np.arange(lo, hi, lot):
            rects.append(box(t, miny, t + lot - gap, maxy) if along_x else box(minx, t, maxx, t + lot - gap))
    else:
        for x in np.arange(minx, maxx, lot):
            rects += [box(x, maxy - depth, x + lot - gap, maxy), box(x, miny, x + lot - gap, miny + depth)]
        for y in np.arange(miny + depth + gap, maxy - depth - gap, lot):
            rects += [box(minx, y, minx + depth, min(y + lot - gap, maxy - depth - gap)),
                      box(maxx - depth, y, maxx, min(y + lot - gap, maxy - depth - gap))]
    if not rects:
        return []
    houses = shapely.intersection(np.array(rects, dtype=object), b.buffer(-1.2, join_style="mitre"))
    keep = [h for g in houses for h in _polys(g) if h.area > 22]
    return [affinity.rotate(h, angle, origin=(0, 0), use_radians=True) for h in keep]


def _main_streets(layout: str, fp: Polygon, centre: Point, a: float, gates, rng: np.random.Generator) -> list:
    """The main streets: straight from each gate to the forum (planned); two great avenues crossing at the centre,
    each gate's road joining them along the grid (grid); wandering from each gate to the centre (grown)."""
    if layout == "grid":
        span = 9000
        out = [LineString([(centre.x - span * math.cos(t), centre.y - span * math.sin(t)),
                           (centre.x + span * math.cos(t), centre.y + span * math.sin(t))]).intersection(fp)
               for t in (a, a + math.pi / 2)]
        for g, _ in gates:  # along the grid: first one way, then the other, onto the avenue
            dx, dy = g.x - centre.x, g.y - centre.y
            along = dx * math.cos(a) + dy * math.sin(a)
            corner = (centre.x + along * math.cos(a), centre.y + along * math.sin(a))
            out.append(LineString([(g.x, g.y), corner]))
        return [l for l in out if not l.is_empty]
    if layout == "grown":
        out = []
        for g, _ in gates:
            pts = [(g.x, g.y)]
            for t in (0.3, 0.55, 0.8):
                x, y = g.x + (centre.x - g.x) * t, g.y + (centre.y - g.y) * t
                bend = rng.normal(0, 0.09) * g.distance(centre)
                nx, ny = -(centre.y - g.y), centre.x - g.x
                n = math.hypot(nx, ny) or 1
                pts.append((x + nx / n * bend, y + ny / n * bend))
            pts.append((centre.x, centre.y))
            out.append(_smooth_line(pts))
        return out
    return [LineString([(g.x, g.y), (centre.x, centre.y)]) for g, _ in gates]


def _smooth_line(pts, rounds: int = 3) -> LineString:
    xy = np.array(pts, dtype=float)
    for _ in range(rounds):  # Chaikin, ends kept
        q = 0.75 * xy[:-1] + 0.25 * xy[1:]
        r = 0.25 * xy[:-1] + 0.75 * xy[1:]
        xy = np.vstack([xy[:1], np.column_stack([q, r]).reshape(-1, 2), xy[-1:]])
    return LineString(xy)


def _blocks(layout: str, fp: Polygon, inside, centre: Point, a: float, ward_list, clear, rng):
    """The city's blocks with the angle their houses line up on (None: follow the block's own edges)."""
    if layout == "grid":
        bw, bh = LAYOUTS["grid"]["block"]
        lines = _grid_lines(fp, centre.x, centre.y, a, (bw, bh), (bw / 2, bh / 2))
        streets = shapely.union_all(shapely.buffer(lines, STREET_W / 2 + 0.5, cap_style="flat"))
        for b in _polys(inside.difference(streets).difference(clear)):
            yield b, a
        return
    if layout == "grown":
        cell = LAYOUTS["grown"]["cell"]
        for w, _, _ in ward_list:
            pts = _scatter(w, cell, rng)
            if len(pts) < 3:
                yield from ((b, None) for b in _polys(w.intersection(inside).difference(clear)))
                continue
            cells = shapely.get_parts(shapely.voronoi_polygons(MultiPoint(pts), extend_to=w.buffer(200)))
            lanes = shapely.union_all(shapely.buffer(shapely.boundary(cells), rng.uniform(2.2, 3.2)))
            ground = w.intersection(inside).difference(w.exterior.buffer(WARD_STREET_W / 2)).difference(clear)
            for b in _polys(ground.difference(lanes)):
                yield b, None
        return
    for w, ang, core in ward_list:  # planned
        c = w.centroid
        bw, bh = LAYOUTS["planned"]["block"]
        lines = _grid_lines(w, centre.x if core else c.x, centre.y if core else c.y, ang, (bw, bh),
                            (0.0, 0.0) if core else (rng.uniform(0, bw), rng.uniform(0, bh)))
        streets = unary_union([l.buffer(STREET_W / 2) for l in lines] + [w.exterior.buffer(WARD_STREET_W / 2)])
        for b in _polys(w.intersection(inside).difference(streets).difference(clear)):
            yield b, ang


def _scatter(poly: Polygon, spacing: float, rng: np.random.Generator) -> list[Point]:
    """Points about ``spacing`` apart over a polygon, jittered (a lattice, shaken)."""
    minx, miny, maxx, maxy = poly.bounds
    xs, ys = np.meshgrid(np.arange(minx, maxx, spacing), np.arange(miny, maxy, spacing * 0.87))
    xs = xs + (np.arange(xs.shape[0])[:, None] % 2) * spacing / 2 + rng.uniform(-0.38, 0.38, xs.shape) * spacing
    ys = ys + rng.uniform(-0.38, 0.38, ys.shape) * spacing
    pts = shapely.points(xs.ravel(), ys.ravel())
    return list(pts[shapely.contains(poly, pts)])


def _lots_round(block: Polygon, rng: np.random.Generator) -> list[Polygon]:
    """Houses round an irregular block: a ring following its own edges, cut into lots by a grid on the block's
    longest side (all at once)."""
    depth = rng.uniform(*INSULA_DEPTH) * 0.85
    built = block.buffer(-1.0, join_style="mitre")
    inner = block.buffer(-depth, join_style="mitre")
    if inner.area > 200:
        built = built.difference(inner)
    if built.is_empty:
        return []
    rect = block.minimum_rotated_rectangle
    xs, ys = rect.exterior.coords.xy
    ex, ey = max(((xs[i + 1] - xs[i], ys[i + 1] - ys[i]) for i in range(2)), key=lambda e: math.hypot(*e))
    ang = math.atan2(ey, ex)
    b = affinity.rotate(built, -ang, origin=(0, 0), use_radians=True)
    minx, miny, maxx, maxy = b.bounds
    lot = rng.uniform(*LOT)
    cells = [box(x, y, x + lot - 0.8, y + lot * 1.3 - 0.8)
             for x in np.arange(minx, maxx, lot) for y in np.arange(miny, maxy, lot * 1.3)]
    if not cells:
        return []
    pieces = shapely.intersection(np.array(cells, dtype=object), b)
    keep = [h for g in pieces for h in _polys(g) if h.area > 18]
    return [affinity.rotate(h, ang, origin=(0, 0), use_radians=True) for h in keep]


def wards(fp: Polygon, centre: Point, a: float, rng: np.random.Generator) -> list[tuple[Polygon, float, bool]]:
    n = max(5, int(fp.area / 1e6 / WARD_KM2))
    pts: list[Point] = [centre]
    minx, miny, maxx, maxy = fp.bounds
    spacing = math.sqrt(fp.area / n) * 0.8
    for _ in range(n * 60):
        if len(pts) >= n:
            break
        p = Point(rng.uniform(minx, maxx), rng.uniform(miny, maxy))
        if fp.contains(p) and all(p.distance(q) > spacing for q in pts):
            pts.append(p)
    for _ in range(2):  # relax
        cells = shapely.get_parts(shapely.voronoi_polygons(MultiPoint(pts), extend_to=fp.buffer(500)))
        pts = [c.intersection(fp).centroid for c in cells if not c.intersection(fp).is_empty]
    cells = shapely.get_parts(shapely.voronoi_polygons(MultiPoint(pts), extend_to=fp.buffer(500)))
    radius = math.sqrt(fp.area / math.pi)
    out = []
    for cell in cells:
        w = _largest(cell.intersection(fp))
        if w.is_empty:
            continue
        core = w.centroid.distance(centre) < 0.5 * radius
        out.append((w, a if core else a + float(rng.normal(0, 0.16)), core))
    return out


# ------------------------------------------------------------------------------------------- 8: districts
DIRS = ["East", "Northeast", "North", "Northwest", "West", "Southwest", "South", "Southeast"]


def districts(ward_list, centre: Point, marks: list[dict[str, Any]], port: dict[str, Any], gates, spec: Spec):
    radius = max(1.0, math.sqrt(sum(w.area for w, _, _ in ward_list) / math.pi))
    groups: dict[str, list[Polygon]] = {}
    for w, _, core in ward_list:
        c = w.centroid
        if c.distance(centre) < 0.32 * radius:
            key = "core"
        else:
            ang = math.atan2(c.y - centre.y, c.x - centre.x)
            key = DIRS[int(((ang + math.pi / 8) % (2 * math.pi)) // (math.pi / 4))]
        groups.setdefault(key, []).append(w)
    out = []
    names = list(spec.district_names)
    merged = {key: unary_union(ws) for key, ws in groups.items()}
    harbour_key = None
    if port["stretch"] is not None:  # the district holding most of the quay
        quay = port["stretch"].buffer(80)
        harbour_key = max((k for k in merged if k != "core"), key=lambda k: merged[k].intersection(quay).area,
                          default=None)
    roles: dict[str, str] = {}
    for key, g in merged.items():
        inside = [m["kind"] for m in marks if g.contains(m["zone"].centroid)]
        roles[key] = ("harbour" if key == harbour_key else "core" if key == "core" else
                      next((k for k in ("palace", "amphitheatre", "baths", "circus") if k in inside), "other"))
    given = _names_by_role(names, roles, merged, centre)
    for key, g in merged.items():
        inside = [m["kind"] for m in marks if g.contains(m["zone"].centroid)]
        if key in given:
            out.append((g, given[key]))
            continue
        if key == harbour_key:
            name = "The Harbour"
        elif key == "core":
            name = "The Forum"
        elif "palace" in inside:
            name = "Palace Hill"
        elif "amphitheatre" in inside:
            name = "Arena Quarter"
        elif "baths" in inside:
            name = "Bath Quarter"
        elif "circus" in inside:
            name = "Circus Quarter"
        elif any(gp.distance(g) < 60 for gp, _ in gates):
            name = f"{key} Gate"
        else:
            name = f"{key} Quarter"
        out.append((g, name))
    return out


# a district name's words -> the part of the city it belongs to
ROLE_WORDS = {
    "harbour": r"\b(harbou?rs?|ports?|docks?|wharf|wharfs|wharves|quays?|waterfront|marina|shipyards?)\b",
    "core": r"\b(forum|agora|markets?|market ?place|old town|centre|center|squares?)\b",
    "palace": r"\b(palace|palatine|royal|noble|crown|kings?|queens?|citadel|acropolis|high town|castle)\b",
    "amphitheatre": r"\b(arena|amphithea(?:tre|ter)|colosseum|games)\b",
    "baths": r"\b(baths?|therm(?:ae|al))\b",
    "circus": r"\b(circus|hippodrome|races?)\b",
    "low": r"\b(low|slums?|gutters?|poor|shambles|rookery|warrens?|sewers?|stews|hovels)\b",
}


def _names_by_role(names: list[str], roles: dict[str, str], merged: dict[str, Any], centre: Point) -> dict[str, str]:
    """The world's district names (the DM's) on the parts of the city they describe: a harbour name on the district
    holding the quay, a forum or market one on the centre, a palace or noble one where the palace stands, a slum
    one on the outer district furthest from the palace (a forum one with no district at the centre, the one nearest
    it); names saying nothing of a place, on what's left (the outer districts, in turn). Every district keeps its generated name if there are fewer names than districts."""
    import re
    given: dict[str, str] = {}
    rest = []
    for n in names:
        role = next((r for r, pat in ROLE_WORDS.items() if re.search(pat, n, re.I)), None)
        key = next((k for k, r in roles.items() if r == role and k not in given), None) if role != "low" else None
        if key is not None:
            given[key] = n
        else:
            rest.append((n, role))
    palace = next((merged[k] for k, r in roles.items() if r == "palace"), None)
    for n, role in sorted(rest, key=lambda x: x[1] != "low"):  # the slums first: they choose by place
        free = [k for k in merged if k not in given and roles[k] not in ("harbour", "core")] \
            or [k for k in merged if k not in given]
        if not free:
            break
        if role == "low":
            far = palace.centroid if palace is not None else centre
            key = max(free, key=lambda k: (roles[k] == "other", merged[k].centroid.distance(far)))
        elif role == "core":  # no district at the centre: the one nearest it
            key = min(free, key=lambda k: merged[k].centroid.distance(centre))
        else:
            key = next((k for k in free if roles[k] == "other"), free[0])
        given[key] = n
    return given


# ------------------------------------------------------------------------------------------- 9: outside, and all of it
def generate(site: Site, spec: Spec) -> dict[str, Any]:
    if spec.layout == "citadel":
        from atlas.citygen import citadel
        return citadel.generate(site, spec)
    rng = np.random.default_rng(spec.seed)
    fp, centre = footprint(site, spec, rng)
    a, sea = axis_angle(site, centre)
    port = harbour(fp, site, centre, spec, rng)
    wall_lines, towers, gates = walls(fp, site, centre, a, port, spec)
    taken = unary_union([port["quay"]] + port["horrea"])
    marks = landmarks(fp, centre, a, sea, spec, rng, taken)
    radius = math.sqrt(fp.area / math.pi)

    layout = LAYOUTS.get(spec.layout, LAYOUTS["planned"])
    main_w = layout["main_w"]
    mains = _main_streets(spec.layout, fp, centre, a, gates, rng)
    ring = _largest(fp.buffer(-WALL_W - 22)).exterior  # a street inside the walls, of ordinary width
    main_ground = unary_union([m.buffer(main_w / 2) for m in mains] + [ring.buffer(RING_W / 2)])
    clear = unary_union([main_ground, taken.buffer(6)] + [m["zone"].buffer(6) for m in marks])

    # street names: their own random stream, so naming never changes the streets
    from atlas.citygen.streets import Namer, style_for
    namer = Namer(spec.street_style or style_for("", spec.style), site.towns, np.random.default_rng(spec.seed + 7))
    gate_names = [namer.toward(b) for _, b in gates]
    if spec.layout == "grid" and len(mains) == len(gates) + 2:  # the two great avenues, then the roads onto them
        main_names = [namer.avenue(0), namer.avenue(1)] + gate_names
    elif len(mains) == len(gates):
        main_names = gate_names
    else:
        main_names = [namer.other() for _ in mains]
    ring_name = namer.ring()

    ward_list = wards(fp, centre, a, rng)
    buildings: list[Polygon] = []
    greens: list[Polygon] = []
    inside = fp.buffer(-WALL_W - 4)
    for block, ang in _blocks(spec.layout, fp, inside, centre, a, ward_list, clear, rng):
        if block.area < 150:
            continue
        if rng.random() < 0.04 and block.area > 1500:
            greens.append(block.buffer(-2))  # a garden
            continue
        buildings += _insula(block, ang, rng) if ang is not None else _lots_round(block, rng)

    # outside: roads on into the country, tombs along them, a little sprawl at the gates
    roads, road_names, tombs = [], [], []
    outside_land = site.land.difference(fp.buffer(5))
    for k, (g, b) in enumerate(gates):
        far = LineString([(g.x, g.y), (g.x + 3500 * math.cos(b), g.y + 3500 * math.sin(b))])
        far = _longest_line(far.intersection(site.land))
        if far is None:
            continue
        roads.append(far)
        road_names.append(gate_names[k])  # the road on into the country keeps its street's name
        for d in np.arange(140, min(far.length, 650), 22.0):
            p = far.interpolate(d)
            for side in (-1, 1):
                if rng.random() < 0.55:
                    off = side * rng.uniform(14, 24)
                    t = _rect(p.x + off * math.cos(b + math.pi / 2), p.y + off * math.sin(b + math.pi / 2),
                              rng.uniform(5, 9), rng.uniform(5, 8), b)
                    if outside_land.contains(t):
                        tombs.append(t)
        for d in np.arange(30, 140, 13.0):  # houses just outside the gate
            p = far.interpolate(d)
            for side in (-1, 1):
                off = side * 17
                h = _rect(p.x + off * math.cos(b + math.pi / 2), p.y + off * math.sin(b + math.pi / 2), 11, 16, b)
                if outside_land.contains(h):
                    buildings.append(h)
    aqueducts = []
    if "aqueduct" in spec.landmarks:
        landward = (sea + math.pi) if sea is not None else (site.roads[0] if site.roads else 0.0)
        start = fp.exterior.interpolate(fp.exterior.project(Point(centre.x + 9000 * math.cos(landward),
                                                                  centre.y + 9000 * math.sin(landward))))
        bend = landward + rng.normal(0, 0.25)
        line = LineString([(start.x + 4000 * math.cos(bend), start.y + 4000 * math.sin(bend)),
                           (start.x + 1500 * math.cos(landward), start.y + 1500 * math.sin(landward)),
                           (start.x, start.y), (centre.x * 0.6 + start.x * 0.4, centre.y * 0.6 + start.y * 0.4)])
        line = _longest_line(line.intersection(site.land))
        if line is not None:
            aqueducts.append(line)
    farm = site.land.intersection(fp.buffer(FIELDS_OUT[1])).difference(fp.buffer(FIELDS_OUT[0]))
    farm = farm.difference(unary_union([r.buffer(12) for r in roads + aqueducts] or [Polygon()]))
    fields = _parcels(farm, rng)

    # what the landmarks are made of
    squares = [port["quay"]] if not port["quay"].is_empty else []
    named = []
    for m in marks:
        for layer, g in m["parts"]:
            if g.is_empty:
                continue
            if layer == "squares":
                squares.append(g)
            elif layer == "greens":
                greens.append(g)
            elif layer == "landmarks:temple":
                named.append((g, "Temple", "temple"))
            else:
                named.append((g, m["label"], m["kind"]))
    for h in port["horrea"]:
        named.append((h, "Warehouses", "horrea"))
    if port["lighthouse"] is not None:
        named.append((port["lighthouse"], "Lighthouse", "lighthouse"))

    dist = districts(ward_list, centre, marks, port, gates, spec)
    temple_name = spec.landmark_names.get("temple")
    sea_poly = Point(0, 0).buffer(9000).difference(site.land)

    def gc(id_: str, items: list[tuple[Any, dict[str, Any]]]) -> dict[str, Any]:
        """A layer of separate shapes, each with its own properties (a road's width, a district's name)."""
        return {"type": "GeometryCollection", "id": id_,
                "geometries": [{**mapping(g), **props} for g, props in items if g is not None and not g.is_empty]}

    def multi(id_: str, geoms: list) -> dict[str, Any]:
        ps = [p for g in geoms for p in _polys(g)]
        return {"type": "MultiPolygon", "id": id_, "coordinates": [mapping(p)["coordinates"] for p in ps]}

    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "id": "values", "generator": "lwe-citygen", "version": "1", "style": spec.style,
         "layout": spec.layout,
         "roadWidth": MAIN_W, "wallThickness": WALL_W, "towerRadius": TOWER_SIZE / 2, "name": spec.name,
         "population": spec.population},
        {"id": "earth", **mapping(site.land)},
        gc("roads", [(r, {"width": MAIN_W, "name": n}) for r, n in zip(roads, road_names)]
           + [(r, {"width": main_w, "name": n}) for r, n in zip(mains, main_names)]
           + [(ring, {"width": RING_W, "name": ring_name})]),
        gc("walls", [(w, {"width": WALL_W}) for w in wall_lines]),
        gc("rivers", []),
        gc("planks", [(p, {"width": 8.0}) for p in port["wharves"]] + [(m, {"width": 14.0}) for m in port["moles"]]),
        multi("buildings", buildings + tombs),
        multi("squares", squares),
        multi("greens", greens),
        multi("fields", fields),
        {"type": "MultiPoint", "id": "trees", "coordinates": []},
        gc("districts", [(_largest(g), {"name": n}) for g, n in dist]),
        multi("water", [sea_poly]),
        multi("towers", towers),
        gc("landmarks", _one_name_each(named, temple_name)),
        gc("aqueducts", [(q, {"width": 5.0}) for q in aqueducts]),
    ], "centre": [centre.x, centre.y], "axis_deg": round(math.degrees(a), 1)}


def _one_name_each(named: list[tuple[Any, str, str]], temple_name: str | None = None) -> list[tuple[Any, dict[str, Any]]]:
    """Every part of a landmark is drawn; the name goes on its biggest part only (so the key lists it once),
    except temples, each its own (Temple, Temple II, ...; the first one the world's own temple's name if it has
    one)."""
    biggest: dict[tuple[str, str], int] = {}
    for i, (g, n, k) in enumerate(named):
        j = biggest.get((n, k))
        if k != "temple" and (j is None or g.area > named[j][0].area):
            biggest[(n, k)] = i
    temples = 0
    out = []
    for i, (g, n, k) in enumerate(named):
        props: dict[str, Any] = {"kind": k}
        if k == "temple":
            temples += 1
            props["name"] = (temple_name or n) if temples == 1 else f"{n} {_roman(temples)}"
        elif biggest.get((n, k)) == i:
            props["name"] = n
        out.append((_largest(g), props))
    return out


def _roman(n: int) -> str:
    return {2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI", 7: "VII", 8: "VIII", 9: "IX", 10: "X"}.get(n, str(n))


def _longest_line(g):
    parts = [p for p in shapely.get_parts(g) if p.geom_type == "LineString"]
    return max(parts, key=lambda p: p.length) if parts else None


def _parcels(farm, rng: np.random.Generator, spacing: float = 230.0) -> list[Polygon]:
    """Farmland in parcels (Voronoi cells, clipped to the land all at once), each ploughed in strips."""
    if farm.is_empty:
        return []
    farm = farm.simplify(6)
    shapely.prepare(farm)
    minx, miny, maxx, maxy = farm.bounds
    n = int((maxx - minx) * (maxy - miny) / spacing ** 2)
    pts = MultiPoint(np.c_[rng.uniform(minx, maxx, n), rng.uniform(miny, maxy, n)])
    cells = shapely.get_parts(shapely.voronoi_polygons(pts, extend_to=farm.envelope))
    cells = cells[shapely.intersects(cells, farm)]
    out = []
    for g in shapely.intersection(cells, farm):
        for p in _polys(g):
            if p.area >= 4000 and rng.random() < 0.75:
                out += _strips(p, rng)
    return out


def _strips(field_: Polygon, rng: np.random.Generator) -> list[Polygon]:
    """A field ploughed in strips along its longest side: strip rectangles in the field's own frame, clipped to it
    in one go."""
    rect = field_.minimum_rotated_rectangle
    xs, ys = rect.exterior.coords.xy
    ex, ey = max(((xs[i + 1] - xs[i], ys[i + 1] - ys[i]) for i in range(2)), key=lambda e: math.hypot(*e))
    ang = math.atan2(ey, ex)
    f = affinity.rotate(field_.buffer(-4), -ang, origin=(0, 0), use_radians=True)
    if f.is_empty:
        return []
    minx, miny, maxx, maxy = f.bounds
    width = rng.uniform(28, 55)
    rects = [box(minx, y, maxx, y + width - 3) for y in np.arange(miny + rng.uniform(-width, 0), maxy, width)]
    strips = [p for g in shapely.intersection(np.array(rects, dtype=object), f) for p in _polys(g) if p.area > 600]
    return [affinity.rotate(p, ang, origin=(0, 0), use_radians=True) for p in strips]
