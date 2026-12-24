"""Travel times on the campaign planet: how long it takes people, armies and news to get somewhere.

Distances are great-circle kilometres between places' lon/lat (a building shares its town's position). With the
atlas's relief, a route is the quickest way over the ground and the roads (``atlas.terrain``: meadows quick, woods and
hills half pace, marsh, mountains and ice slower), going round a range rather than through it. An atlas without
relief uses the old rule: walk off-road to the nearest road vertex, along the road network, then off-road to the
destination, or go straight across country, whichever is quicker, off-road counting as difficult terrain (half pace)
over a path 25% longer than the straight line.

Paces follow the SRD's overland travel (normal pace 24 miles a day on foot, fast 30): an army marches at half that,
and news travels with merchants and riders. Stretches over water go by ship at a sailing ship's 2 mph, around the
clock (48 miles a day), whoever is travelling, along the atlas's sea lanes (route group ``searoutes``), which the
road network sails rather than walks, or straight across from one harbour to another. Harbours are the atlas's port
towns and the world's places tagged ``port`` or ``ferry`` (or of a harbour kind: dock, wharf, ferry...); a crossing
waits ``BOARD_DAYS`` for a sailing. Where no harbour serves a shore, a boat has to be found (``STRANDED_DAYS``): a
lost bridge or a burnt fleet is a real obstacle. Without harbours (``route(harbours=None)``) any shore will do, as before.
"""
from __future__ import annotations

import heapq
import json
import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from graph.world import WorldView

EARTH_KM = 6371.0
MILE_KM = 1.609344
# km per day on a road; off-road is half pace (difficult terrain)
PACE_KM_PER_DAY = {"foot": 24 * MILE_KM, "horse": 30 * MILE_KM, "army": 12 * MILE_KM, "rumor": 30 * MILE_KM}
SHIP_KM_PER_DAY = 48 * MILE_KM
OFFROAD_SLOWDOWN = 2.0
OFFROAD_WINDING = 1.25
SNAP_KM = 5.0  # road ends this close together are one junction
SEA_WEIGHT = PACE_KM_PER_DAY["foot"] / SHIP_KM_PER_DAY  # a km sailed, in km walked on a road
BOARD_DAYS = 0.5     # waiting for a sailing at a harbour or ferry
STRANDED_DAYS = 3.0  # finding a boat where no harbour serves the shore
SAIL_WINDING = 1.15  # harbour to harbour is not quite a straight line
HARBOURS_TRIED = 3   # the nearest harbours to each end that a crossing may use
SAIL_WATER = 0.5     # harbour to harbour: at least this much of the straight line is water
AFLOAT_KM = 2.0      # this far off any shore is out on the water
HARBOUR_KINDS = {"port", "harbour", "harbor", "dock", "docks", "wharf", "wharfs", "wharves", "pier", "quay", "ferry",
                 "ferry landing", "landing"}
HARBOUR_TAGS = {"port", "harbour", "harbor", "ferry", "docks"}


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    (lon1, lat1), (lon2, lat2) = a, b
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(h)))


@dataclass
class RoadNet:
    nodes: list[tuple[float, float]] = field(default_factory=list)
    # node -> [(next node, km)] or [(next node, km, by_sea)]: sea lanes are sailed, not walked
    edges: dict[int, list[tuple]] = field(default_factory=dict)

    def leg(self, a: int, b: int) -> tuple[float, bool]:
        """km and whether by sea, for the edge a -> b (the quicker if there are two)."""
        found = [(e[1], len(e) > 2 and bool(e[2])) for e in self.edges.get(a, []) if e[0] == b]
        return min(found, key=lambda kb: kb[0] * (SEA_WEIGHT if kb[1] else 1.0)) if found else (0.0, False)

    def nearest(self, p: tuple[float, float]) -> tuple[int, float] | None:
        if not self.nodes:
            return None
        i = min(range(len(self.nodes)), key=lambda k: haversine_km(p, self.nodes[k]))
        return i, haversine_km(p, self.nodes[i])

    def shortest(self, src: int, dst: int) -> tuple[float, list[int]] | None:
        dist, prev, seen = {src: 0.0}, {}, set()
        heap = [(0.0, src)]
        while heap:
            d, u = heapq.heappop(heap)
            if u in seen:
                continue
            seen.add(u)
            if u == dst:
                path = [u]
                while path[-1] in prev:
                    path.append(prev[path[-1]])
                return d, path[::-1]
            for edge in self.edges.get(u, []):
                v, w = edge[0], edge[1]
                nd = d + (w * SEA_WEIGHT if len(edge) > 2 and edge[2] else w)  # judged at foot pace
                if nd < dist.get(v, math.inf):
                    dist[v], prev[v] = nd, u
                    heapq.heappush(heap, (nd, v))
        return None


@lru_cache(maxsize=8)
def _roads(path: str, mtime: float) -> RoadNet:  # mtime: reload when the atlas is re-imported
    net = RoadNet()
    index: dict[tuple[float, float], int] = {}
    # Points already seen, bucketed in SNAP_KM cubes of 3D space: anything within SNAP_KM along the ground is within
    # SNAP_KM in a straight line, so it is in this cube or a neighbour. Scanning every point seen instead was
    # quadratic: Faerûn's roads took 4.4 million distance sums (6-20 s for the first card after a restart).
    cubes: dict[tuple[int, int, int], list[tuple[int, tuple[float, float]]]] = {}

    def cube(p: tuple[float, float]) -> tuple[int, int, int]:
        lon, lat = math.radians(p[0]), math.radians(p[1])
        x, y, z = math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat)
        return int(math.floor(x * EARTH_KM / SNAP_KM)), int(math.floor(y * EARTH_KM / SNAP_KM)), int(math.floor(z * EARTH_KM / SNAP_KM))

    def node(c: list[float]) -> int:
        p = (round(c[0], 4), round(c[1], 4))
        if p not in index:
            k = cube(p)
            near = [(seq, q) for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
                    for seq, q in cubes.get((k[0] + dx, k[1] + dy, k[2] + dz), ())]
            for _, q in sorted(near):  # snap to a junction already there: the first seen, as the full scan did
                if haversine_km(p, q) < SNAP_KM:
                    index[p] = index[q]
                    cubes.setdefault(k, []).append((len(index), p))
                    return index[p]
            index[p] = len(net.nodes)
            net.nodes.append(p)
            cubes.setdefault(k, []).append((len(index), p))
        return index[p]

    for f in json.loads(Path(path).read_text(encoding="utf-8")).get("features", []):
        g = f.get("geometry") or {}
        by_sea = (f.get("properties") or {}).get("group") == "searoutes"
        lines = [g["coordinates"]] if g.get("type") == "LineString" else g.get("coordinates", []) if g.get("type") == "MultiLineString" else []
        for line in lines:
            ids = [node(c) for c in line]
            for a, b in zip(ids, ids[1:]):
                if a == b:
                    continue
                w = haversine_km(net.nodes[a], net.nodes[b])
                net.edges.setdefault(a, []).append((b, w, by_sea))
                net.edges.setdefault(b, []).append((a, w, by_sea))
    return net


def road_net(atlas_dir: Path | None) -> RoadNet:
    p = atlas_dir / "roads.geojson" if atlas_dir else None
    if not p or not p.exists():
        return RoadNet()
    return _roads(str(p), p.stat().st_mtime)


@lru_cache(maxsize=8)
def _land(path: str, mtime: float):
    from shapely.geometry import shape
    from shapely.ops import unary_union
    from shapely.prepared import prep
    feats = json.loads(Path(path).read_text(encoding="utf-8")).get("features", [])
    geoms = [shape(f["geometry"]) for f in feats if f.get("geometry")]
    return prep(unary_union(geoms)) if geoms else None


def land(atlas_dir: Path | None):
    p = atlas_dir / "land.geojson" if atlas_dir else None
    if not p or not p.exists():
        return None
    return _land(str(p), p.stat().st_mtime)


def sea_fraction(a: tuple[float, float], b: tuple[float, float], land_geom, samples: int = 48) -> float:
    """How much of the straight line from a to b is over water (by sampling points along it)."""
    if land_geom is None:
        return 0.0
    from shapely.geometry import Point
    dlon = b[0] - a[0]
    if abs(dlon) > 180:  # the short way round crosses the antimeridian
        dlon -= math.copysign(360, dlon)

    def at(t: float) -> Point:
        lon = (a[0] + dlon * t + 180) % 360 - 180
        return Point(lon, a[1] + (b[1] - a[1]) * t)

    wet = sum(not land_geom.contains(at(t / samples)) for t in range(1, samples))
    return wet / max(1, samples - 1)


@dataclass
class Route:
    km: float  # as travelled
    road_km: float  # of which on roads
    straight_km: float
    path: list[tuple[float, float]]
    sea_km: float = 0.0  # of which by ship
    effort_km: float | None = None  # the off-road km as road km (atlas.terrain: by the ground); None = flat rate
    wait_days: float = 0.0  # waiting for a boat

    def effort(self) -> float:
        """The off-road km as road km."""
        overland = self.km - self.road_km - self.sea_km
        return overland * OFFROAD_SLOWDOWN if self.effort_km is None else self.effort_km

    def days(self, pace: str = "foot") -> float:
        v = PACE_KM_PER_DAY[pace]
        return self.road_km / v + self.effort() / v + self.sea_km / SHIP_KM_PER_DAY + self.wait_days

    def summary(self) -> dict[str, Any]:
        return {"km": round(self.km), "road_km": round(self.road_km), "sea_km": round(self.sea_km),
                "straight_km": round(self.straight_km), "wait_days": round(self.wait_days, 1),
                "days": {p: round(self.days(p), 1) for p in PACE_KM_PER_DAY},
                "path": [[round(x, 4), round(y, 4)] for x, y in self.path]}


def route(a: tuple[float, float], b: tuple[float, float], net: RoadNet | None = None, land_geom=None,
          ground=None, harbours: list[tuple[float, float]] | None = None) -> Route:
    """The quickest way, judged at foot pace. With the atlas's ``ground`` (atlas.terrain): over the land cells and
    roads, each km of ground as slow as it is. Without it: the quicker of straight across country or via the roads,
    off-road at a flat rate. Water is crossed along sea lanes or from harbour to harbour (``harbours``); with
    ``harbours=None`` straight across from any shore."""
    straight = haversine_km(a, b)
    sea = straight * sea_fraction(a, b, land_geom) if straight > 1 else 0.0
    if harbours is None:  # any shore will do: the straight line is a candidate, water and all
        return _overland(a, b, straight, sea, net, ground, sail=True)
    wet = (afloat(a, land_geom, ground), afloat(b, land_geom, ground))  # a ship turned about at sea sails on
    best = None if any(wet) else _overland(a, b, straight, sea, net, ground, sail=False)
    if sea > 0 or best is None:
        boat = _by_boat(a, b, net, land_geom, ground, harbours, wet)
        if boat is not None and (best is None or boat.days() < best.days()):
            best = boat
    if best is None:  # no harbour and no way round: a boat has to be found
        best = _overland(a, b, straight, sea, net, ground, sail=True)
        best.wait_days += 0.0 if wet[0] else STRANDED_DAYS
    return best


def afloat(p: tuple[float, float], land_geom, ground) -> bool:
    """Whether a point is out on the water (a ship part way along a crossing), not just a place by the shore: no land
    within ``AFLOAT_KM`` either way."""
    if land_geom is not None:
        from shapely.geometry import Point
        d = AFLOAT_KM / 111.0
        dl = d / max(0.05, math.cos(math.radians(p[1])))
        return not any(land_geom.contains(Point(p[0] + x, p[1] + y))
                       for x, y in ((0, 0), (dl, 0), (-dl, 0), (0, d), (0, -d)))
    if ground is not None and getattr(ground, "spacing", 0):
        from atlas import terrain
        return ground.nearest(p)[1] > ground.spacing * terrain.REACH
    return False


def _overland(a, b, straight: float, sea: float, net: RoadNet | None, ground, sail: bool) -> Route | None:
    """Over the ground and the roads (and their sea lanes). The straight line is a candidate when it stays on land,
    or with ``sail`` taking ship where it crosses water. None: no way without crossing water."""
    best = None
    if sail or sea <= 0:
        land_km = (straight - sea) * OFFROAD_WINDING
        effort = None
        if ground is not None and straight > 1:
            from atlas import terrain
            effort = land_km * terrain.along(ground, a, b)
        best = Route(land_km + sea, 0.0, straight, [a, b], sea_km=sea, effort_km=effort)
    if straight <= 1:
        return best
    if ground is not None:
        from atlas import terrain
        over = terrain.route(ground, a, b)  # straight across is a candidate too: short trips, coarse cells
    else:
        over = _via_roads(a, b, straight, net)
    if over is not None:
        if over.sea_km > 0:
            over.wait_days += BOARD_DAYS
        if best is None or over.days() < best.days():
            best = over
    return best


def _via_roads(a, b, straight: float, net: RoadNet | None) -> Route | None:
    """Off-road to the nearest road vertex, along the road network, off-road to the destination."""
    if not net or not net.nodes:
        return None
    na, nb = net.nearest(a), net.nearest(b)
    if not na or not nb:
        return None
    found = net.shortest(na[0], nb[0])
    if not found:
        return None
    _, ids = found
    road_km = sea_km = 0.0
    for u, v in zip(ids, ids[1:]):
        km, by_sea = net.leg(u, v)
        if by_sea:
            sea_km += km
        else:
            road_km += km
    off = (na[1] + nb[1]) * OFFROAD_WINDING
    return Route(road_km + sea_km + off, road_km, straight, [a, *[net.nodes[i] for i in ids], b], sea_km=sea_km)


def _by_boat(a, b, net, land_geom, ground, harbours: list[tuple[float, float]],
            wet: tuple[bool, bool] = (False, False)) -> Route | None:
    """Overland to one of the harbours nearest a, sail to one of those nearest b, overland from there. An end
    already out on the water (``wet``) is its own harbour, and a ship at sea needs no sailing to wait for."""
    near_a = [a] if wet[0] else sorted(harbours, key=lambda h: haversine_km(a, h))[:HARBOURS_TRIED]
    near_b = [b] if wet[1] else sorted(harbours, key=lambda h: haversine_km(b, h))[:HARBOURS_TRIED]
    if not near_a or not near_b:
        return None
    board = 0.0 if wet[0] else BOARD_DAYS

    def leg(p, q) -> Route | None:
        km = haversine_km(p, q)
        if km <= 1:
            return Route(km, 0.0, km, [p, q])
        sea = km * sea_fraction(p, q, land_geom)
        return _overland(p, q, km, sea, net, ground, sail=False)

    to = {h: leg(a, h) for h in near_a}
    on = {h: leg(h, b) for h in near_b}
    best = None
    for ha, first in to.items():
        for hb, last in on.items():
            sail = haversine_km(ha, hb) * SAIL_WINDING
            if first is None or last is None or sail <= 1 or sea_fraction(ha, hb, land_geom) < SAIL_WATER:
                continue  # no sailing over a headland
            r = Route(first.km + sail + last.km, first.road_km + last.road_km, haversine_km(a, b),
                      [*first.path, *last.path], sea_km=first.sea_km + sail + last.sea_km,
                      effort_km=first.effort() + last.effort(),
                      wait_days=first.wait_days + board + last.wait_days)
            if best is None or r.days() < best.days():
                best = r
    return best


@lru_cache(maxsize=8)
def _ports(path: str, mtime: float) -> tuple[tuple[float, float], ...]:
    feats = json.loads(Path(path).read_text(encoding="utf-8")).get("features", [])
    return tuple(tuple(f["geometry"]["coordinates"][:2]) for f in feats
                 if (f.get("properties") or {}).get("port") and (f.get("geometry") or {}).get("type") == "Point")


def atlas_ports(atlas_dir: Path | None) -> list[tuple[float, float]]:
    """The atlas's port towns."""
    p = atlas_dir / "burgs.geojson" if atlas_dir else None
    if not p or not p.exists():
        return []
    return list(_ports(str(p), p.stat().st_mtime))


def is_harbour(d: dict[str, Any]) -> bool:
    """A place ships or ferries sail from: tagged port/ferry, or of a harbour kind."""
    return (d.get("@type") == "Location"
            and ((d.get("location_type") or "").lower() in HARBOUR_KINDS
                 or bool(HARBOUR_TAGS & {str(t).lower() for t in d.get("tags") or []})))


# --------------------------------------------------------------------------- places and people
def coords(w: WorldView, doc_id: str | None, depth: int = 0) -> tuple[float, float] | None:
    """Where something is: its own lon/lat, else its parent's, location's or province's."""
    d = w.all.get(doc_id) if doc_id else None
    if not d or depth > 5:
        return None
    if d.get("lon") is not None and d.get("lat") is not None:
        return d["lon"], d["lat"]
    if d.get("on_road"):  # on a journey that day: where along the road (graph.companies)
        return d["on_road"]["lon"], d["on_road"]["lat"]
    for k in ("parent", "location", "headquarters", "province"):
        c = coords(w, d.get(k), depth + 1)
        if c:
            return c
    if d.get("@type") == "Faction":  # no seat recorded: where it holds land, else where its people are
        for e in w.of_type("ControlEdge"):
            if e["from_id"] == d["@id"]:
                c = coords(w, e["target_id"], depth + 1)
                if c:
                    return c
        for c_ in w.members_of(d["@id"]):
            c = coords(w, c_["@id"], depth + 1)
            if c:
                return c
    return None


class Travel:
    """Routes between things in one world view, with the atlas's roads."""

    def __init__(self, w: WorldView, atlas_dir: Path | None = None):
        self.w = w
        from atlas.terrain import ground
        self.net = road_net(atlas_dir) if atlas_dir else RoadNet()
        self.land = land(atlas_dir)
        self.ground = ground(atlas_dir) if atlas_dir else None
        self._harbours: list[tuple[float, float]] | None = None
        self._atlas_dir = atlas_dir

    @property
    def harbours(self) -> list[tuple[float, float]] | None:
        """The atlas's ports and the world's harbours and ferries (None without an atlas: any shore will do)."""
        if self._harbours is None and self._atlas_dir is not None:
            own = [coords(self.w, d["@id"]) for d in self.w.of_type("Location") if is_harbour(d)]
            self._harbours = atlas_ports(self._atlas_dir) + [c for c in own if c]
        return self._harbours

    def route(self, a: tuple[float, float], b: tuple[float, float]) -> Route:
        return route(a, b, self.net, self.land, self.ground, self.harbours)

    def settlement(self, doc_id: str | None) -> str | None:
        """The outermost place containing this one (a tavern -> its town). Within one, everything is close by:
        buildings are spread a little on the atlas only so their markers don't overlap."""
        d = self.w.get(doc_id) if doc_id else None
        if d and d.get("@type") != "Location":
            d = self.w.get(d.get("location") or d.get("headquarters"))
        seen = set()
        while d and d.get("parent") and d["parent"] not in seen and self.w.get(d["parent"]):
            seen.add(d["parent"])
            d = self.w.get(d["parent"])
        return d["@id"] if d and d.get("@type") == "Location" else None

    def coords(self, doc_id: str | None) -> tuple[float, float] | None:
        return coords(self.w, doc_id) if doc_id else None

    def between(self, a_id: str | None, b_id: str | None) -> Route | None:
        a, b = coords(self.w, a_id), coords(self.w, b_id)
        if not a or not b:
            return None
        sa = self.settlement(a_id)
        if sa and sa == self.settlement(b_id):
            return Route(0.0, 0.0, 0.0, [a, b])  # across town: no journey
        return self.route(a, b)

    def days(self, a_id: str | None, b_id: str | None, pace: str) -> int:
        """Whole days to get from a to b (0 if the same place or unknown)."""
        r = self.between(a_id, b_id)
        return math.ceil(r.days(pace) - 1e-9) if r and r.km > 0.5 else 0


def for_world(w: WorldView) -> Travel:
    """A Travel for this world, using the most recently imported atlas's roads."""
    from atlas.service import atlas_path
    atlases = [d for d in w.all.values() if d["@type"] == "WorldAtlas"]
    if not atlases:
        return Travel(w)
    a = max(atlases, key=lambda d: d.get("imported_at") or "")
    return Travel(w, atlas_path(a["uid"]))
