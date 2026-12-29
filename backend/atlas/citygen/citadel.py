"""A proud, secluded people's mountain citadel (Orelin's grey elves; ``volcanic_citadel`` building style), laid out
on its site in the same shape as :func:`atlas.citygen.plan.generate`'s Roman city, so the globe, the battle maps and
the renderer take it as they are.

What sets it apart from a Roman city:

1. **Rings, not a grid.** The footprint (at :data:`PEOPLE_PER_HA`, far less crowded) is cut into :func:`ring_count`
   concentric walled rings, each a step up in rank, with the citadel at the heart. A ring is a terrace: its houses
   line lanes that follow the ring (contours, on a real mountain), never a grid.
2. **Few gates, staggered.** The outer wall has one gate (two for a great city) where the main road comes in; each
   ring's gate is turned :data:`GATE_TURN` from the one below, so the way up winds round the rings.
3. **Rank climbs inward.** The lower ring is close-set houses; each ring up has fewer, larger houses with gardens;
   the citadel holds the keep (a ``palace`` landmark), a temple and its courts.
4. **Outsiders stop outside.** A small walled foreign quarter with its own market square stands by the main gate,
   outside the walls. There is no sprawl at the gates, no tombs along the roads and no aqueduct.

The plan marks each district's ``level`` (0 = the foreign quarter, then each ring, up to the citadel), for when
plans learn heights. Seeded by ``Spec.seed``: the same town always gets the same citadel.
"""
from __future__ import annotations

import dataclasses
import math
from typing import Any

import numpy as np
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, mapping
from shapely.ops import substring, unary_union
from shapely.prepared import prep
from shapely.strtree import STRtree

from atlas.citygen import plan as P
from atlas.citygen.site import Site

PEOPLE_PER_HA = 70          # spacious: gardens, courts and terraces, not insulae
WALL_W = 5.0
TOWER_EVERY = (55.0, 80.0)  # along the outer wall, along the inner ones (m)
TOWER_SIZE = 8.0
STREET_W, LANE_W = 8.0, 5.0
LANE_EVERY = 46.0           # a lane (a terrace) every this far up a ring
GATE_TURN = 2.2             # radians between one ring's gate and the next ring's: the way up winds round
FOREIGN_SHARE = 0.05        # of the city's area, the foreign quarter outside the main gate
# houses by rank: (spacing along a lane, width along it, depth, share of plots left as gardens)
RANKS = [(17.0, 11.0, 13.0, 0.04), (26.0, 15.0, 17.0, 0.15), (38.0, 20.0, 22.0, 0.3), (52.0, 26.0, 26.0, 0.45)]
RING_NAMES = ["Lower Ring", "Middle Ring", "Upper Ring", "High Ring"]


def ring_count(population: int) -> int:
    """Walled rings below the citadel: 2 for a small hold, 3 for a town, 4 for a great city."""
    return 2 if population < 3_000 else 3 if population < 15_000 else 4


def _ray_hit(poly: Polygon, c: Point, bearing: float) -> Point:
    """Where a ray from ``c`` at ``bearing`` leaves ``poly`` (its boundary point nearest that way)."""
    far = LineString([(c.x, c.y), (c.x + 20_000 * math.cos(bearing), c.y + 20_000 * math.sin(bearing))])
    hit = far.intersection(poly.exterior)
    pts = [g for g in getattr(hit, "geoms", [hit]) if not g.is_empty and g.geom_type == "Point"]
    if not pts:
        return poly.exterior.interpolate(poly.exterior.project(far.interpolate(1.0, normalized=True)))
    return min(pts, key=lambda p: p.distance(c))


def _arc_lots(line: LineString, band, clear, others, rank: tuple[float, float, float, float], rng) -> tuple[list, list]:
    """Houses along both sides of a ring lane, turned to it, by rank; some plots left as gardens. ``band`` and
    ``clear`` are prepared shapes; ``others`` an STRtree of the houses already placed (None for none)."""
    every, width, depth, garden = rank
    houses, greens = [], []
    if line.length < every:
        return houses, greens
    for d in np.arange(rng.uniform(0, every), line.length, every):
        p, q = line.interpolate(d), line.interpolate(min(line.length, d + 1.0))
        tangent = math.atan2(q.y - p.y, q.x - p.x)
        for side in (-1, 1):
            off = side * (LANE_W / 2 + depth / 2 + 2.0)
            cx, cy = p.x + off * math.cos(tangent + math.pi / 2), p.y + off * math.sin(tangent + math.pi / 2)
            w = width * rng.uniform(0.85, 1.15)
            lot = P._rect(cx, cy, w, depth * rng.uniform(0.85, 1.1), tangent)
            if not band.contains(lot) or clear.intersects(lot) or \
                    (others is not None and len(others.query(lot, predicate="intersects"))):
                continue
            if rng.random() < garden:
                greens.append(lot.buffer(2.0))
            else:
                houses.append(lot)
    return houses, greens


def generate(site: Site, spec: P.Spec) -> dict[str, Any]:
    rng = np.random.default_rng(spec.seed)
    # the footprint at a citadel's density (plan.footprint works at a Roman city's)
    fp, c = P.footprint(site, dataclasses.replace(spec, population=int(spec.population * P.PEOPLE_PER_HA
                                                                        / PEOPLE_PER_HA)), rng)
    area = fp.area
    radius = math.sqrt(area / math.pi)
    n = ring_count(spec.population)
    step = radius / (n + 0.7)  # the citadel gets a little more than a ring's width
    # each ring the outline drawn in towards the heart (shrinking it by buffering lost the narrow parts of a wobbly one)
    shells = [fp] + [P._largest(affinity.scale(fp, 1 - k * step / radius, 1 - k * step / radius, origin=c)
                                .intersection(fp)) for k in range(1, n + 1)]  # shells[n] = the citadel

    # gates: the outer one where the main road comes in, each ring's turned from the one below
    main = site.roads[0] if site.roads else float(rng.uniform(0, 2 * math.pi))
    outer = [main] + ([site.roads[1]] if len(site.roads) > 1 and spec.population >= 20_000 else [])
    turn = GATE_TURN * (1 if rng.random() < 0.5 else -1)
    gate_b = [main + k * turn for k in range(n + 1)]
    gates = [[_ray_hit(shells[0], c, b) for b in outer]] + [[_ray_hit(shells[k], c, gate_b[k])] for k in range(1, n + 1)]

    walls, towers = [], []
    for k, s in enumerate(shells):
        ring = s.exterior
        cuts = [ring.project(g) for g in gates[k]]
        gap = 7.0
        # the wall with a gap at each gate
        pieces, start = [], 0.0
        for d in sorted(cuts):
            if d - gap > start:
                pieces.append(substring(ring, start, d - gap))
            start = d + gap
        if start < ring.length:
            pieces.append(substring(ring, start, ring.length))
        walls += [p for p in pieces if p.length > 1]
        every = TOWER_EVERY[0] if k == 0 else TOWER_EVERY[1]
        for d in np.arange(every / 2, ring.length, every):
            if min(abs(d - x) for x in cuts) < gap + TOWER_SIZE:
                continue
            t = ring.interpolate(d)
            towers.append(P._rect(t.x, t.y, TOWER_SIZE, TOWER_SIZE, 0.0))
        for g in gates[k]:  # a gatehouse: a tower each side of the gap
            for side in (-1, 1):
                t = ring.interpolate(ring.project(g) + side * (gap + TOWER_SIZE / 2))
                towers.append(P._rect(t.x, t.y, TOWER_SIZE * 1.2, TOWER_SIZE * 1.2, 0.0))

    # streets: one inside each wall (the ring street), lanes up each ring (its terraces), a short way through each gate
    from atlas.citygen.streets import Namer, style_for
    namer = Namer(spec.street_style or style_for("", spec.style), site.towns, np.random.default_rng(spec.seed + 7))
    roads: list[tuple[LineString, float, str]] = []
    lanes_by_ring: list[list[LineString]] = []
    for k in range(n):
        street = P._largest(shells[k].buffer(-WALL_W - 4 - STREET_W / 2)).exterior
        roads.append((street, STREET_W, namer.ring() if k == 0 else namer.other()))
        lanes = [street]
        j = 1
        while True:
            lane_poly = P._largest(shells[k].buffer(-WALL_W - 4 - STREET_W / 2 - j * LANE_EVERY))
            if lane_poly.is_empty or not lane_poly.buffer(-LANE_EVERY / 2).difference(shells[k + 1].buffer(WALL_W + 8)).area:
                break
            lane = lane_poly.exterior
            if lane.distance(shells[k + 1].exterior) < LANE_EVERY * 0.6:
                break
            lanes.append(lane)
            roads.append((lane, LANE_W, namer.other()))
            j += 1
        # a lane under the next wall up, so a narrow ring is built on both faces
        under = P._largest(shells[k + 1].buffer(WALL_W + 4 + LANE_W / 2)).exterior
        if min(l.distance(under) for l in lanes) > LANE_EVERY * 0.6:
            lanes.append(under)
            roads.append((under, LANE_W, namer.other()))
        lanes_by_ring.append(lanes)
    for k in range(1, n + 1):  # through each inner gate, from the ring street below to the one above (or the court)
        g = gates[k][0]
        b = gate_b[k]
        a = Point(g.x + 24 * math.cos(b), g.y + 24 * math.sin(b))
        z = Point(g.x - 24 * math.cos(b), g.y - 24 * math.sin(b))
        roads.append((LineString([(a.x, a.y), (z.x, z.y)]), STREET_W, ""))

    # the citadel: the keep at the heart, a temple beside it, the rest courts and gardens
    heart = shells[n]
    hr = math.sqrt(heart.area / math.pi)
    keep = P._rect(c.x, c.y, min(70.0, hr * 0.7), min(50.0, hr * 0.5), gate_b[n])
    tb = gate_b[n] + math.pi / 2
    temple = P._rect(c.x + hr * 0.55 * math.cos(tb), c.y + hr * 0.55 * math.sin(tb), min(34.0, hr * 0.35),
                     min(22.0, hr * 0.25), tb)
    temple = temple if heart.buffer(-WALL_W).contains(temple) else Polygon()
    court = heart.buffer(-WALL_W - 3).difference(keep.buffer(6)).difference(temple.buffer(4))
    named = [(keep, spec.landmark_names.get("palace") or "Citadel", "palace")]
    if not temple.is_empty:
        named.append((temple, "Temple", "temple"))

    # houses ring by ring, by rank (the lowest ring the humblest)
    buildings: list[Polygon] = []
    greens: list[Polygon] = [P._largest(court)] if not court.is_empty else []
    clear = prep(unary_union([l.buffer(w / 2 + 1) for l, w, _ in roads] + [t.buffer(1) for t in towers]))
    for k in range(n):
        band = prep(shells[k].buffer(-WALL_W - 3).difference(shells[k + 1].buffer(WALL_W + 3)))
        rank = RANKS[min(len(RANKS) - 1, round(k * (len(RANKS) - 1) / max(1, n - 1)))]
        for lane in lanes_by_ring[k]:
            hs, gs = _arc_lots(lane, band, clear, STRtree(buildings) if buildings else None, rank, rng)
            buildings += hs
            greens += gs

    # the foreign quarter: outside the main gate, its own wall, a market square; the road runs through it
    g0 = gates[0][0]
    fq_r = math.sqrt(area * FOREIGN_SHARE / math.pi)
    fq_c = Point(g0.x + (fq_r + 30) * math.cos(main), g0.y + (fq_r + 30) * math.sin(main))
    fq = P._oval(fq_c.x, fq_c.y, fq_r * 2.2, fq_r * 1.6, main).intersection(site.land).difference(fp.buffer(20))
    fq = P._largest(fq)
    district_shapes: list[tuple[Polygon, str, int]] = []
    road_out = LineString([(g0.x, g0.y), (g0.x + 3500 * math.cos(main), g0.y + 3500 * math.sin(main))])
    road_out = P._longest_line(road_out.intersection(site.land))
    out_roads = [(road_out, P.MAIN_W, namer.toward(main))] if road_out is not None else []
    for b in outer[1:]:
        g = _ray_hit(shells[0], c, b)
        r = P._longest_line(LineString([(g.x, g.y), (g.x + 3500 * math.cos(b), g.y + 3500 * math.sin(b))])
                            .intersection(site.land))
        if r is not None:
            out_roads.append((r, P.MAIN_W, namer.toward(b)))
    squares = []
    if not fq.is_empty and fq.area > 2000:
        fr = math.sqrt(fq.area / math.pi)
        walls.append(fq.exterior)
        market = P._rect(fq_c.x, fq_c.y, fr * 0.6, fr * 0.45, main).intersection(fq.buffer(-WALL_W - 4))
        squares.append(market)
        road_clear = road_out.buffer(P.MAIN_W / 2 + 2) if road_out is not None else Polygon()
        taken = prep(market.buffer(3).union(road_clear))
        inner = prep(fq.buffer(-WALL_W - 3))
        for pt in P._scatter(fq.buffer(-WALL_W - 3), 16.0, rng):  # close-set, a little apart (spacing > size)
            h = P._rect(pt.x, pt.y, rng.uniform(8, 10.5), rng.uniform(9, 11.5), main + rng.normal(0, 0.12))
            if inner.contains(h) and not taken.intersects(h):
                buildings.append(h)
        district_shapes.append((fq, "Foreign Quarter", 0))

    # districts: the DM's own names for the rings where it has them, else rank names; the citadel last
    names = list(spec.district_names)
    ring_names = {1: ["Lower Ring"], 2: ["Lower Ring", "Upper Ring"],
                  3: ["Lower Ring", "Middle Ring", "Upper Ring"]}.get(n, RING_NAMES)
    for k in range(n):
        band = shells[k].difference(shells[k + 1])
        district_shapes.append((P._largest(band), names[k] if k < len(names) else ring_names[k], k + 1))
    district_shapes.append((heart, names[n] if n < len(names) else "Citadel", n + 1))

    farm = site.land.intersection(fp.buffer(1200)).difference(fp.buffer(200))
    if not fq.is_empty:
        farm = farm.difference(fq.buffer(60))
    farm = farm.difference(unary_union([r.buffer(12) for r, _, _ in out_roads] or [Polygon()]))
    fields = P._parcels(farm, rng)
    sea_poly = Point(0, 0).buffer(9000).difference(site.land)

    def gc(id_: str, items: list[tuple[Any, dict[str, Any]]]) -> dict[str, Any]:
        return {"type": "GeometryCollection", "id": id_,
                "geometries": [{**mapping(g), **props} for g, props in items if g is not None and not g.is_empty]}

    def multi(id_: str, geoms: list) -> dict[str, Any]:
        ps = [p for g in geoms for p in P._polys(g)]
        return {"type": "MultiPolygon", "id": id_, "coordinates": [mapping(p)["coordinates"] for p in ps]}

    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "id": "values", "generator": "lwe-citygen", "version": "1", "style": spec.style,
         "layout": "citadel", "roadWidth": STREET_W, "wallThickness": WALL_W, "towerRadius": TOWER_SIZE / 2,
         "name": spec.name, "population": spec.population, "rings": n},
        {"id": "earth", **mapping(site.land)},
        gc("roads", [(r, {"width": w, "name": nm}) for r, w, nm in out_roads + roads]),
        gc("walls", [(w, {"width": WALL_W}) for w in walls]),
        gc("rivers", []),
        gc("planks", []),
        multi("buildings", buildings),
        multi("squares", squares),
        multi("greens", greens),
        multi("fields", fields),
        {"type": "MultiPoint", "id": "trees", "coordinates": []},
        gc("districts", [(g, {"name": nm, "level": lv}) for g, nm, lv in district_shapes]),
        multi("water", [sea_poly]),
        multi("towers", towers),
        gc("landmarks", P._one_name_each(named, spec.landmark_names.get("temple"))),
        gc("aqueducts", []),
    ], "centre": [c.x, c.y], "axis_deg": round(math.degrees(main), 1)}
