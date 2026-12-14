"""Overland travel over the ground (atlas.terrain): meadows are quick, mountains and ice slow, a march goes round a
range through its pass, takes a road when that's quicker, and an atlas without relief keeps the flat off-road rate."""
import pytest

from atlas import terrain, travel


def _grid(biome=4, h=30, wall=None, gap=None, step=0.1, size=30):
    """Relief points over a size x size grid; ``wall``: columns of mountains (a range of x indexes), open at row
    ``gap``."""
    out = []
    for i in range(size):
        for j in range(size):
            hh = 80 if wall is not None and i in wall and j != gap else h
            out.append({"lon": i * step, "lat": j * step, "h": hh, "b": biome})
    return out


def test_each_kind_of_ground_has_its_own_pace():
    s = terrain.slowdown
    meadow, wood, marsh, mountain, ice = s(30, 4), s(30, 6), s(30, 12), s(80, 4), s(30, 11)
    assert meadow < wood < marsh < mountain <= ice
    assert wood == 2.0                                   # the SRD's difficult terrain: half pace
    assert s(55, 4) == pytest.approx(meadow * terrain.HILL_SLOWDOWN)  # hills slower than the plain below


def test_meadows_are_quicker_than_mountains_or_snow():
    a, b = (0.2, 1.5), (2.7, 1.5)
    days = {}
    for name, cells in (("meadow", _grid(4)), ("mountain", _grid(4, h=80)), ("snow", _grid(11))):
        g = terrain.build(cells)
        days[name] = travel.route(a, b, ground=g).days("foot")
    assert days["meadow"] * 2.5 < days["mountain"] <= days["snow"]
    # the same trip at the flat old rate sits between them
    flat = travel.route(a, b).days("foot")
    assert days["meadow"] < flat < days["mountain"]


def test_a_march_goes_round_a_range_through_its_pass():
    a, b = (0.3, 1.0), (2.6, 1.0)
    rng = range(8, 22)                                    # a range 150 km thick, a pass at row 14
    r = travel.route(a, b, ground=terrain.build(_grid(4, wall=rng, gap=14)))
    over = [lat for lon, lat in r.path if 0.9 <= lon <= 2.1]
    assert over and all(abs(lat - 1.4) < 0.15 for lat in over)  # through the pass
    climb = travel.route(a, b, ground=terrain.build(_grid(4, wall=rng)))
    assert climb.days() > r.days() * 1.6                  # no pass: over the top, far slower
    assert r.km > travel.haversine_km(a, b)               # a longer way, but quicker than the climb


def test_a_road_is_taken_when_it_is_quicker():
    net = travel.RoadNet()
    net.nodes = [(0.3, 1.0), (2.6, 1.0)]
    km = travel.haversine_km(*net.nodes)
    net.edges = {0: [(1, km, False)], 1: [(0, km, False)]}
    g = terrain.build(_grid(12), net)                     # a marsh with a causeway
    r = travel.route((0.3, 1.1), (2.6, 1.1), net, ground=g)
    assert r.road_km == pytest.approx(km)
    no_road = travel.route((0.3, 1.1), (2.6, 1.1), ground=terrain.build(_grid(12)))
    assert r.days() * 2 < no_road.days()


def test_without_relief_the_flat_rate_stays(tmp_path):
    assert terrain.ground(tmp_path) is None
    r = travel.route((0.0, 0.0), (1.0, 0.0))
    assert r.effort_km is None and r.days("foot") == pytest.approx(
        r.km * travel.OFFROAD_SLOWDOWN / travel.PACE_KM_PER_DAY["foot"])
