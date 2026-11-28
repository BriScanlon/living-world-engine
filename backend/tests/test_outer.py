"""The rest of the world around a region (#74): map only, from noise on the sphere."""
import json
import math

import numpy as np
import pytest
from shapely.geometry import Point, shape

from atlas import outer
from atlas.azgaar import AzgaarWorld
from atlas.cartography import value_noise3
from atlas.sample_world import generate
from wizard.builder import REGION_SIZES


@pytest.fixture(scope="module")
def region(tmp_path_factory):
    root = tmp_path_factory.mktemp("outer")
    raw = generate(11, land="continents", climate="temperate", n_states=3, **REGION_SIZES["small"])
    p = root / "w.json"
    p.write_text(json.dumps(raw), encoding="utf-8")
    land = AzgaarWorld.load(p, "outer-test").layers(detail=False)["land"]
    fc = outer.build(land, "outer-test")
    return land, fc, root


def test_noise_on_the_sphere_is_smooth_and_repeatable():
    lon = np.linspace(-180, 180, 3601)
    x, y, z = outer._xyz(lon, np.zeros_like(lon))
    a = value_noise3(x, y, z, 5, ((800, 1.0),))
    assert 0 <= a.min() and a.max() <= 1 and np.abs(np.diff(a)).max() < 0.05
    assert abs(a[0] - a[-1]) < 1e-9  # the same at -180 and 180: no seam at the dateline
    assert np.array_equal(a, value_noise3(x, y, z, 5, ((800, 1.0),)))


def test_a_planet_of_lands_and_oceans_round_the_region(region):
    land, fc, _ = region
    kinds = {f["properties"]["kind"] for f in fc["features"]}
    assert {"land", "biome", "label"} <= kinds
    ow = outer.OuterWorld(fc["outer"]["seed"], shape(fc["outer"]["region"]), fc["outer"]["threshold"],
                         fc["outer"]["boost"])
    k = 20000  # an even sample of the sphere
    i = np.arange(k) + 0.5
    lat = np.degrees(np.arcsin(1 - 2 * i / k))
    lon = (np.degrees(np.pi * (1 + 5 ** 0.5) * i) % 360) - 180
    h, b = ow.field(lon, lat)
    assert 0.2 < (h >= 20).mean() < 0.4  # about a third land
    assert set(np.unique(b[h >= 20])) >= {6, 9, 10}  # forests, taiga, tundra at least
    reg = shape(land["features"][0]["geometry"])
    pts = [reg.representative_point()] + [Point(c) for c in list(reg.exterior.coords)[::50]] \
        if reg.geom_type == "Polygon" else [reg.representative_point()]
    hh, _ = ow.field([p.x for p in pts], [p.y for p in pts])
    assert (hh < 20).all()  # the region's own land is left to the region: the outer world is sea there
    ring = ow._ring_km(lon, lat)
    near = (ring > outer.RING_KM) & (ring < 3500)
    assert (h[near] >= 20).mean() >= outer.NEAR_LAND_SHARE - 0.03  # but there is land across the water


def test_names_for_lands_and_oceans(region):
    _, fc, _ = region
    labels = [f for f in fc["features"] if f["properties"]["kind"] == "label"]
    names = [f["properties"]["name"] for f in labels]
    assert len(set(names)) == len(names) and len(names) >= 4
    land = shape(next(f for f in fc["features"] if f["properties"]["kind"] == "land")["geometry"])
    for f in labels:
        on_land = land.buffer(0.3).contains(Point(f["geometry"]["coordinates"]))
        assert on_land == (f["properties"]["label"] == "land")
    assert any(f["properties"]["label"] == "ocean" for f in labels)


def test_terrain_cells_agree_wherever_they_are_asked_for(region):
    _, fc, _ = region
    ow = outer.OuterWorld(fc["outer"]["seed"], shape(fc["outer"]["region"]), fc["outer"]["threshold"],
                         fc["outer"]["boost"])
    land = shape(next(f for f in fc["features"] if f["properties"]["kind"] == "land")["geometry"])
    c = max(getattr(land, "geoms", [land]), key=lambda g: g.area).representative_point()
    a = ow.cells((c.x - 3, c.y - 3, c.x + 3, c.y + 3), 20.0)
    b = ow.cells((c.x - 1, c.y - 2, c.x + 5, c.y + 4), 20.0)
    assert len(a) > 50 and (a[:, 2] >= 20).all()
    key = lambda arr: {(round(r[0], 6), round(r[1], 6)) for r in arr if c.x - 1 <= r[0] <= c.x + 3 and c.y - 2 <= r[1] <= c.y + 3}  # noqa: E731
    assert key(a) == key(b)  # two tiles asking for overlapping boxes get the same points there
    xy = a[:, :2] * [111.32 * math.cos(math.radians(c.y)), 111.32]
    d = np.hypot(xy[:, None, 0] - xy[None, :, 0], xy[:, None, 1] - xy[None, :, 1])
    np.fill_diagonal(d, np.inf)
    assert 8 < np.median(d.min(axis=1)) < 30  # about the cell size apart


def test_made_once_and_not_for_a_planet(region, tmp_path):
    land, fc, _ = region
    (tmp_path / "land.geojson").write_text(json.dumps(land), encoding="utf-8")
    out = outer.ensure_outer(tmp_path, "outer-test")
    assert json.loads(out.read_text(encoding="utf-8")) == json.loads(json.dumps(fc))  # the same world every time
    planet = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [
            [[-150, -50], [150, -50], [150, 50], [-150, 50], [-150, -50]]]}}]}
    assert outer.build(planet, "planet") is None
