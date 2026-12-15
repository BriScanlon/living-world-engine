"""Native world generation, phase 5 (#43): roads, trails and sea lanes, and travel that sails the lanes."""
from collections import defaultdict, deque

import pytest

from atlas.sample_world import generate
from atlas.travel import BOARD_DAYS, PACE_KM_PER_DAY, SHIP_KM_PER_DAY, RoadNet, haversine_km, route
from wizard.builder import REGION_SIZES

MEDIUM = REGION_SIZES["medium"]
CASES = [("continents", 3), ("pangea", 5), ("archipelago", 11), ("islands", 7)]


def _world(shape, seed):
    return generate(seed, land=shape, climate="temperate", n_states=7, **MEDIUM)


def _network(pk):
    g = defaultdict(set)
    for r in pk["routes"]:
        cs = [p[2] for p in r["points"]]
        for u, v in zip(cs, cs[1:]):
            g[u].add(v)
            g[v].add(u)
    return g


@pytest.mark.parametrize("shape,seed", CASES)
def test_every_town_is_reachable_by_road_or_sea(shape, seed):
    pk = _world(shape, seed)["pack"]
    g = _network(pk)
    towns = [b["cell"] for b in pk["burgs"][1:]]
    seen, q = {towns[0]}, deque([towns[0]])
    while q:
        u = q.popleft()
        for v in g[u]:
            if v not in seen:
                seen.add(v)
                q.append(v)
    assert all(t in seen for t in towns)


@pytest.mark.parametrize("shape,seed", CASES)
def test_roads_keep_to_valleys_and_lanes_to_the_sea(shape, seed):
    pk = _world(shape, seed)["pack"]
    cells = pk["cells"]
    road = {p[2] for r in pk["routes"] if r["group"] != "searoutes" for p in r["points"]}
    land = [c["h"] for c in cells if c["h"] >= 20]
    assert all(cells[c]["h"] >= 20 for c in road)  # roads stay on land
    assert sum(cells[c]["h"] for c in road) / len(road) < sum(land) / len(land)  # lower than the land around them
    assert sum(cells[c]["h"] >= 67 for c in road) / len(road) <= 0.03  # and off the peaks
    groups = {r["group"] for r in pk["routes"]}
    assert {"roads", "trails"} <= groups
    for r in pk["routes"]:
        if r["group"] == "searoutes":
            cs = [p[2] for p in r["points"]]
            assert cells[cs[0]]["h"] >= 20 and cells[cs[-1]]["h"] >= 20  # from port...
            assert all(cells[c]["h"] < 20 for c in cs[1:-1])  # ...over water...
            assert pk["burgs"][cells[cs[0]]["burg"]]["port"] and pk["burgs"][cells[cs[-1]]["burg"]]["port"]  # ...to port


def test_island_worlds_are_tied_together_by_sea():
    pk = _world("archipelago", 11)["pack"]
    cells = pk["cells"]
    lanes = [r for r in pk["routes"] if r["group"] == "searoutes"]
    masses = {cells[b["cell"]]["f"] for b in pk["burgs"][1:]}
    linked = {cells[r["points"][0][2]]["f"] for r in lanes} | {cells[r["points"][-1][2]]["f"] for r in lanes}
    assert len(masses) > 1 and masses <= linked  # every inhabited island has a sea lane


def test_travel_sails_sea_lanes_at_ship_speed():
    # a port, 300 km of sea lane, another port; and a 900 km road round the bay
    net = RoadNet()
    net.nodes = [(0.0, 0.0), (2.7, 0.0), (1.35, 4.0)]
    sea = haversine_km(net.nodes[0], net.nodes[1])
    by_land = haversine_km(net.nodes[0], net.nodes[2]) + haversine_km(net.nodes[2], net.nodes[1])
    net.edges = {0: [(1, sea, True), (2, by_land / 2, False)], 1: [(0, sea, True), (2, by_land / 2, False)],
                 2: [(0, by_land / 2, False), (1, by_land / 2, False)]}
    r = route((0.0, 0.0), (2.7, 0.0), net)
    assert r.sea_km == pytest.approx(sea) and r.road_km == 0
    assert r.days("foot") == pytest.approx(sea / SHIP_KM_PER_DAY + BOARD_DAYS, rel=0.01)  # sailing, not walking
    assert r.days("foot") < by_land / PACE_KM_PER_DAY["foot"]
    plain = RoadNet()  # older two-element edges still work (all land)
    plain.nodes, plain.edges = net.nodes, {0: [(1, sea)], 1: [(0, sea)]}
    assert route((0.0, 0.0), (2.7, 0.0), plain).road_km == pytest.approx(sea)


def _two_shores():
    """Two lands with a 0.2 degree (22 km) channel between them."""
    from shapely.geometry import box
    from shapely.prepared import prep
    return prep(box(0, 0, 1, 1).union(box(1.2, 0, 2.2, 1)))


def test_water_is_crossed_from_harbour_to_harbour():
    from atlas.travel import SAIL_WINDING, STRANDED_DAYS
    land = _two_shores()
    a, b = (0.5, 0.5), (1.7, 0.5)
    anywhere = route(a, b, land_geom=land)  # no harbours given: straight across from any shore, as before
    assert anywhere.wait_days == 0 and anywhere.sea_km > 0
    stranded = route(a, b, land_geom=land, harbours=[])
    assert stranded.wait_days == STRANDED_DAYS and stranded.days() > anywhere.days() + 2
    north = [(0.95, 0.9), (1.25, 0.9)]
    r = route(a, b, land_geom=land, harbours=north)
    assert r.wait_days == BOARD_DAYS
    assert r.sea_km == pytest.approx(haversine_km(*north) * SAIL_WINDING, rel=0.01)
    assert north[0] in r.path and north[1] in r.path
    assert anywhere.days() < r.days() < stranded.days()
    # the nearest harbours are tried, so a ferry nearer the way is taken
    ferry = [(0.95, 0.5), (1.25, 0.5)]
    assert route(a, b, land_geom=land, harbours=north + ferry).days() < r.days()


def test_a_bridge_needs_no_boat():
    land = _two_shores()
    a, b = (0.5, 0.5), (1.7, 0.5)
    net = RoadNet()
    net.nodes = [(0.5, 0.5), (1.7, 0.5)]
    km = haversine_km(*net.nodes)
    net.edges = {0: [(1, km, False)], 1: [(0, km, False)]}
    r = route(a, b, net, land_geom=land, harbours=[])
    assert r.wait_days == 0 and r.road_km == pytest.approx(km) and r.sea_km == 0


def test_harbours_are_ports_ferries_and_docks():
    from atlas.travel import is_harbour
    assert is_harbour({"@type": "Location", "tags": ["ferry"]})
    assert is_harbour({"@type": "Location", "tags": ["Port"]})
    assert is_harbour({"@type": "Location", "location_type": "docks"})
    assert not is_harbour({"@type": "Location", "location_type": "town", "tags": ["walled"]})
    assert not is_harbour({"@type": "Character", "tags": ["port"]})


def test_a_ship_at_sea_sails_on_without_a_harbour():
    land = _two_shores()
    mid = (1.1, 0.5)  # out in the channel
    r = route(mid, (1.7, 0.5), land_geom=land, harbours=[(0.95, 0.9), (1.25, 0.9)])
    assert r.wait_days == 0 and r.sea_km > 0 and r.path[0] == mid
    stranded = route(mid, (1.7, 0.5), land_geom=land, harbours=[])
    assert stranded.wait_days == 0  # already aboard
