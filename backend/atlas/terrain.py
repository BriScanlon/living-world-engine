"""Overland travel over the ground itself: meadows are quick, forests and hills slow, marsh, mountains and ice slower.

Each land cell of the atlas's relief (``relief.geojson``: height ``h`` and Azgaar biome ``b`` per cell) gets a
*slowdown*: how many times longer a km takes there than on a road (``SLOWDOWN`` by biome, then hills and mountains by
height). Cells are joined to their nearest neighbours, each link costing its km x the mean slowdown of its two ends;
the road network's junctions join the cells they stand in, roads cost their km and sea lanes their km sailed (in km
walked, ``travel.SEA_WEIGHT``). :func:`route` is the cheapest way through that graph, so a march goes round a range or
over a pass rather than straight through, and takes a road whenever that is quicker. Costs are judged at foot pace;
:class:`atlas.travel.Route` turns them into days at any pace.

Rates follow the SRD: difficult terrain (hills, woods, rough desert) is half pace; worse ground (marsh, thick
forest, mountains, ice) is slower again.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

# times slower than a road, by Azgaar biome (0 marine, 1 hot desert, 2 cold desert, 3 savanna, 4 grassland,
# 5 tropical seasonal forest, 6 temperate deciduous forest, 7 tropical rainforest, 8 temperate rainforest, 9 taiga,
# 10 tundra, 11 glacier, 12 wetland)
SLOWDOWN = {1: 2.0, 2: 2.0, 3: 1.35, 4: 1.35, 5: 2.0, 6: 2.0, 7: 3.0, 8: 2.5, 9: 2.5, 10: 2.0, 11: 4.0, 12: 3.0}
DEFAULT = 2.0               # a biome not listed (the old flat rate for everything off-road)
HILLS, MOUNTAINS = 50, 66   # heights (atlas.symbols draws hills and mountains from these)
HILL_SLOWDOWN = 1.5         # hills: this much slower again
MOUNTAIN_SLOWDOWN = 4.0     # mountains: at least this slow
NEIGHBOURS = 8              # links per cell
REACH = 1.8                 # a link at most this x a cell's spacing (no hopping a strait)
WINDING = 1.1               # a path between cell centres still bends a little


def slowdown(h: float, b: int) -> float:
    f = SLOWDOWN.get(int(b), DEFAULT)
    if h >= MOUNTAINS:
        return max(f, MOUNTAIN_SLOWDOWN)
    if h >= HILLS:
        return f * HILL_SLOWDOWN
    return f


def _xyz(lonlat: np.ndarray) -> np.ndarray:
    lon, lat = np.radians(lonlat[:, 0]), np.radians(lonlat[:, 1])
    return np.column_stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)])


@dataclass
class Ground:
    """The atlas's cells and roads as one graph (cells first, then road junctions)."""
    pts: np.ndarray          # (N + R, 2) lon/lat
    slow: np.ndarray         # (N,) slowdown per cell
    cells: int               # N
    tree: Any                # cKDTree over the cells' unit vectors
    graph: Any               # csr matrix of costs (road km at foot pace)
    kind: dict               # (u, v) -> "road" | "sea" for road-network links (else overland)
    spacing: float = 0.0     # median km between neighbouring cells

    def nearest(self, p: tuple[float, float]) -> tuple[int, float]:
        from atlas.travel import haversine_km
        _, i = self.tree.query(_xyz(np.array([p]))[0])
        return int(i), haversine_km(p, tuple(self.pts[i]))


def build(relief: list[dict], net=None) -> Ground | None:
    """The graph from relief points (``{"lon", "lat", "h", "b"}``) and a ``travel.RoadNet``."""
    from scipy.spatial import cKDTree
    from atlas.travel import EARTH_KM, SEA_WEIGHT, haversine_km
    if len(relief) < 2:
        return None
    cells = np.array([[r["lon"], r["lat"]] for r in relief], dtype=float)
    slow = np.array([slowdown(r.get("h", 30), r.get("b", 0)) for r in relief])
    n = len(cells)
    xyz = _xyz(cells)
    tree = cKDTree(xyz)
    k = min(NEIGHBOURS + 1, n)
    chord, idx = tree.query(xyz, k=k)
    km = 2 * EARTH_KM * np.arcsin(np.clip(chord / 2, 0, 1))
    spacing = np.median(km[:, 1])
    rows, cols, costs = [], [], []
    for j in range(1, k):
        ok = km[:, j] <= spacing * REACH
        u, v, d = np.nonzero(ok)[0], idx[ok, j], km[ok, j]
        rows += [u, v]
        cols += [v, u]
        c = d * WINDING * (slow[u] + slow[v]) / 2
        costs += [c, c]
    kind: dict[tuple[int, int], str] = {}
    road_pts = list(net.nodes) if net and net.nodes else []
    if road_pts:
        rp = np.array(road_pts, dtype=float)
        _, at = tree.query(_xyz(rp))   # the cell each junction stands in
        ru = np.arange(n, n + len(rp))
        link = np.array([haversine_km(tuple(rp[i]), tuple(cells[at[i]])) for i in range(len(rp))]) * slow[at]
        rows += [ru, at]
        cols += [at, ru]
        costs += [link, link]
        er, ec, ew = [], [], []
        for a, edges in net.edges.items():
            for e in edges:
                sea = len(e) > 2 and bool(e[2])
                er.append(n + a)
                ec.append(n + e[0])
                ew.append(e[1] * (SEA_WEIGHT if sea else 1.0))
                kind[(n + a, n + e[0])] = "sea" if sea else "road"
        rows.append(np.array(er, dtype=int))
        cols.append(np.array(ec, dtype=int))
        costs.append(np.array(ew, dtype=float))
    total = n + len(road_pts)
    r, c, w = (np.concatenate(x) if x else np.array([]) for x in (rows, cols, costs))
    w = np.maximum(w, 1e-6)  # zero would read as no link
    pts = np.vstack([cells, np.array(road_pts, dtype=float).reshape(-1, 2)]) if road_pts else cells
    return Ground(pts, slow, n, tree, _cheapest(r.astype(int), c.astype(int), w, total), kind, float(spacing))


def _cheapest(r, c, w, total):
    """A csr matrix keeping the cheapest of duplicate links."""
    from scipy.sparse import csr_matrix
    order = np.lexsort((w, c, r))
    r, c, w = r[order], c[order], w[order]
    first = np.ones(len(r), dtype=bool)
    first[1:] = (r[1:] != r[:-1]) | (c[1:] != c[:-1])
    return csr_matrix((w[first], (r[first], c[first])), shape=(total, total))


@lru_cache(maxsize=8)
def _ground(relief_path: str, mtime: float, roads_key: Any) -> Ground | None:
    from atlas.travel import road_net
    feats = json.loads(Path(relief_path).read_text(encoding="utf-8")).get("features", [])
    relief = [{"lon": f["geometry"]["coordinates"][0], "lat": f["geometry"]["coordinates"][1],
               "h": (f.get("properties") or {}).get("h", 30), "b": (f.get("properties") or {}).get("b", 0)}
              for f in feats if (f.get("geometry") or {}).get("type") == "Point"]
    return build(relief, road_net(Path(relief_path).parent))


def ground(atlas_dir: Path | None) -> Ground | None:
    """The atlas's ground graph (None for an atlas without relief: travel then uses the flat off-road rate)."""
    p = atlas_dir / "relief.geojson" if atlas_dir else None
    if not p or not p.exists():
        return None
    roads = atlas_dir / "roads.geojson"
    return _ground(str(p), p.stat().st_mtime, roads.stat().st_mtime if roads.exists() else None)


@lru_cache(maxsize=512)
def _from(g_id: int, src: int):
    from scipy.sparse.csgraph import dijkstra
    g = _GROUNDS[g_id]
    return dijkstra(g.graph, directed=True, indices=src, return_predecessors=True)


_GROUNDS: dict[int, Ground] = {}


def _search(g: Ground, src: int):
    _GROUNDS[id(g)] = g
    return _from(id(g), src)


def route(g: Ground, a: tuple[float, float], b: tuple[float, float]):
    """The cheapest way from a to b over the ground and roads, as a ``travel.Route``; None if there is none (another
    island: ``travel.route`` then sails straight across)."""
    from atlas.travel import Route, haversine_km
    ia, ka = g.nearest(a)
    ib, kb = g.nearest(b)
    dist, prev = _search(g, ia)
    if not math.isfinite(dist[ib]):
        return None
    ids = [ib]
    while ids[-1] != ia:
        ids.append(int(prev[ids[-1]]))
        if ids[-1] < 0:
            return None
    ids.reverse()
    road_km = sea_km = land_km = effort = 0.0
    for u, v in zip(ids, ids[1:]):
        km = haversine_km(tuple(g.pts[u]), tuple(g.pts[v]))
        k = g.kind.get((u, v))
        if k == "road":
            road_km += km
        elif k == "sea":
            sea_km += km
        else:
            land_km += km * WINDING
            effort += km * WINDING * (_slow(g, u) + _slow(g, v)) / 2
    land_km += (ka + kb) * WINDING  # to the first cell and from the last
    effort += ka * WINDING * g.slow[ia] + kb * WINDING * g.slow[ib]
    path = [a, *[tuple(g.pts[i]) for i in ids], b]
    return Route(road_km + sea_km + land_km, road_km, haversine_km(a, b), path, sea_km=sea_km, effort_km=effort)


def _slow(g: Ground, i: int) -> float:
    """A cell's slowdown; a road junction counts as the cell it stands in."""
    if i < g.cells:
        return float(g.slow[i])
    _, c = g.tree.query(_xyz(g.pts[i:i + 1])[0])
    return float(g.slow[c])


def along(g: Ground, a: tuple[float, float], b: tuple[float, float], samples: int = 24) -> float:
    """The mean slowdown of the ground under the straight line a-b (for a crossing that sails part of the way)."""
    t = np.linspace(0, 1, samples)
    dlon = b[0] - a[0]
    if abs(dlon) > 180:
        dlon -= math.copysign(360, dlon)
    pts = np.column_stack([a[0] + dlon * t, a[1] + (b[1] - a[1]) * t])
    _, i = g.tree.query(_xyz(pts))
    return float(np.mean(g.slow[i]))
