"""Battle maps from the atlas without a world: the atlas's roads and rivers round a spot (lined up with the globe's),
open country as a plan, and the soft-edged picture the globe lays down."""
import io
import json
import math

import numpy as np
from PIL import Image

LON, LAT = 10.0, 45.0
K = 111_320 * math.cos(math.radians(LAT))


def _at(x: float, y: float) -> list[float]:
    return [LON + x / K, LAT + y / 110_574]


def _atlas(tmp_path):
    fc = lambda feats: {"type": "FeatureCollection", "features": feats}  # noqa: E731
    line = lambda group, a, b: {"type": "Feature", "properties": {"group": group},  # noqa: E731
                                "geometry": {"type": "LineString", "coordinates": [_at(*a), _at(*b)]}}
    (tmp_path / "roads.geojson").write_text(json.dumps(fc([
        line("highways", (-500, -10), (500, 10)), line("trails", (0, 0), (0, 400)),
        line("searoutes", (-500, 5), (500, 5)), line("roads", (5000, 0), (6000, 0))])))
    (tmp_path / "rivers.geojson").write_text(json.dumps(fc([
        {"type": "Feature", "properties": {"name": "Brook"},
         "geometry": {"type": "LineString", "coordinates": [_at(-300, 200), _at(300, -200)]}}])))
    return tmp_path


def test_roads_and_rivers_round_the_spot_become_plan_features(tmp_path):
    from atlas.local import atlas_ways
    ways = atlas_ways(_atlas(tmp_path), LON, LAT)
    kinds = sorted((f["properties"]["layer"], f["properties"]["atlas"], f["properties"]["width"]) for f in ways)
    assert kinds == [("rivers", "rivers", 10.0), ("roads", "highways", 8.0), ("roads", "trails", 3.0)]  # no sea route,
    # nothing from 5 km away


def test_a_town_keeps_its_own_streets_where_it_is_built_up(tmp_path):
    from shapely.geometry import box

    from atlas.local import atlas_ways
    town = box(*_at(-100, -100), *_at(100, 100))
    ways = atlas_ways(_atlas(tmp_path), LON, LAT, avoid=town)
    from shapely.geometry import shape
    assert all(not shape(f["geometry"]).intersects(town.buffer(-1e-6)) for f in ways)
    assert any(f["properties"]["atlas"] == "highways" for f in ways)  # still there outside the town


def test_open_country_is_planned_with_trees_by_biome(tmp_path):
    from atlas.local import wild_plan
    folder = _atlas(tmp_path)
    forest, grass = wild_plan(folder, LON, LAT, 6), wild_plan(folder, LON, LAT, 4)
    trees = lambda p: [f for f in p["features"] if f["properties"]["layer"] == "trees"]  # noqa: E731
    assert forest["properties"]["anchor"] == [LON, LAT]
    assert len(trees(forest)) > 10 * len(trees(grass)) > 0
    assert wild_plan(folder, LON, LAT, 1) is None            # desert: the renderer can't draw its ground yet
    assert wild_plan(folder, LON + 1, LAT, 6) is None        # nothing runs through to line up with


def test_the_globe_picture_fades_out_raggedly_at_its_edges():
    from atlas.footprint import feathered
    src = io.BytesIO()
    Image.new("RGB", (2800, 1960), (90, 120, 60)).save(src, "JPEG")
    out = Image.open(io.BytesIO(feathered(src.getvalue(), "m1")))
    assert out.mode == "RGBA" and max(out.size) == 1280
    a = np.asarray(out)[..., 3]
    h, w = a.shape
    assert a[h // 2, w // 2] == 255 and a[0, 0] == 0 and a[h // 2, 0] == 0
    ring = a[:, int(w * 0.08)]                                 # inside the band the fade's edge wanders
    assert ring.std() > 5
    assert feathered(src.getvalue(), "m1") == feathered(src.getvalue(), "m1")


def test_the_climate_comes_from_the_biome():
    from atlas.local import climate_of
    assert climate_of({"biome": {"index": 2, "name": "Cold desert"}}) == "dry"
    assert climate_of({"biome": {"index": 1, "name": "Hot desert"}}) == "dry"
    assert climate_of({"biome": {"index": 4, "name": "Grassland"}}) == "warm"
    assert climate_of({"biome": {"index": 8, "name": "Temperate rainforest"}}) == "wet"
    assert climate_of({"biome": {"index": 6, "name": "Temperate deciduous forest"}, "lat": 52.0}) == "temperate"
    assert climate_of({"biome": {"index": 6}, "lat": -30.0}) == climate_of({"biome": {"index": 6}, "lat": 0.0}) == "warm"
    assert climate_of({"biome": {"index": 6}}) == "temperate"  # no latitude known
    assert climate_of({"biome": {"index": 9, "name": "Taiga"}}) == climate_of({"biome": {"index": 10}}) == "cold"
    assert climate_of({}) == "temperate"  # out at sea, or no biome known


def test_the_culture_comes_from_the_town():
    from atlas.local import culture_of
    assert culture_of({"tags": ["port"]}, "") == "naval"
    assert culture_of({"tags": ["port"]}, "A lake town of fishers") == "lake"  # what the DM wrote comes first
    assert culture_of({}, "Stone houses high in the mountains") == "highland"
    assert culture_of({}, "Tents and yurts of the horse tribes") == "nomadic"
    assert culture_of({}, "A market town") is None
