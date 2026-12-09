"""Battle maps from the atlas without a world: the atlas's roads and rivers round a spot (lined up with the globe's),
open country as a plan, and the soft-edged picture the globe lays down."""
import io
import json
import math

import numpy as np
import pytest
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


def test_maps_snap_to_tiles_that_meet_edge_to_edge():
    from atlas import tiles
    lon, lat = 11.5334, 42.6407
    c = tiles.snap(lon, lat)
    assert tiles.snap(*c) == pytest.approx(c)                                    # a centre snaps to itself
    assert tiles.snap(lon + 0.00001, lat - 0.00001) == pytest.approx(c)          # a step away: the same tile
    i, j = tiles.tile_of(lon, lat)
    east, north = tiles.centre(i + 1, j), tiles.centre(i, j + 1)
    assert tiles.offset_m(c, east) == pytest.approx((tiles.TILE_W, 0), rel=0.003, abs=1e-6)  # a tile's width east
    assert tiles.offset_m(c, north)[1] == pytest.approx(tiles.TILE_H, abs=1e-6)
    assert north[0] == c[0]  # the row to the north lines up column for column: no notch between them


def test_the_maps_next_door_are_the_painters_context():
    from atlas import tiles
    c = tiles.snap(11.5334, 42.6407)
    i, j = tiles.tile_of(*c)

    def made(lonlat, mid, kind="battle"):
        return {"kind": kind, "vtt_map_id": mid, "anchor_lon": lonlat[0], "anchor_lat": lonlat[1],
                "metres_per_px": 1.524 / 70, "width_px": 40 * 70, "height_px": 28 * 70}
    maps = [made(tiles.centre(i + 1, j), "east"), made(tiles.centre(i - 1, j + 1), "nw"), made(c, "same"),
            made(tiles.centre(i + 5, j), "far"), made(tiles.centre(i, j - 1), "plan", kind="town")]
    ctx = tiles.neighbours(maps, *c)
    assert [x["map_id"] for x in ctx] == ["east", "nw"]  # not this tile's old map, nor one far off, nor a town plan
    assert ctx[0]["dx"] == pytest.approx(tiles.TILE_W, rel=0.003) and ctx[0]["dy"] == pytest.approx(0, abs=0.01)


def test_open_country_has_the_same_trees_seen_from_next_door(tmp_path, monkeypatch):
    from atlas import local
    monkeypatch.setattr(local, "atlas_ways", lambda folder, lon, lat, avoid=None: [
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[lon - 0.01, lat], [lon + 0.01, lat]]},
         "properties": {"layer": "roads", "width": 4}}])
    a = local.wild_plan(tmp_path, 11.5, 42.6, 6)
    b = local.wild_plan(tmp_path, 11.5 + 0.0004, 42.6 + 0.0002, 6)

    def trees(p, box_):
        return {tuple(round(v, 7) for v in f["geometry"]["coordinates"]) for f in p["features"]
                if f["properties"]["layer"] == "trees" and box_[0] < f["geometry"]["coordinates"][0] < box_[2]
                and box_[1] < f["geometry"]["coordinates"][1] < box_[3]}
    both = (11.5 + 0.0001, 42.6 + 0.00005, 11.5 + 0.0003, 42.6 + 0.00015)
    assert trees(a, both) and trees(a, both) == trees(b, both)


def test_a_tile_on_the_globe_fills_the_gaps_with_its_margin():
    """A tile's padded picture: its middle whole, its margin fading out at the edge and stepping aside where another
    map's own picture lies (so the margin only fills gaps); with no padded picture kept, the margin is empty."""
    from atlas.footprint import with_margin
    padded = Image.new("RGB", (520, 400), (200, 30, 30))
    buf = io.BytesIO()
    padded.save(buf, "JPEG")
    out = Image.open(io.BytesIO(with_margin(buf.getvalue(), "t", 60, (400, 280), [(460, 0, 900, 400)])))
    a = np.asarray(out)[..., 3]
    assert a[200, 260] == 255 and a[200, 70] == 255          # the middle, to its edge
    assert a[200, 2] < 40                                     # the outer edge of the margin: faded out
    assert 0 < a[200, 30] < 255                               # a fade across the margin
    assert a[200, 500] < 40                                   # where the map next door lies: left to it
    core = Image.new("RGB", (400, 280), (200, 30, 30))
    buf = io.BytesIO()
    core.save(buf, "JPEG")
    out = Image.open(io.BytesIO(with_margin(buf.getvalue(), "t", 60, (400, 280), [])))
    assert out.size == (520, 400) and np.asarray(out)[200, 30, 3] == 0 and np.asarray(out)[200, 100, 3] == 255


def test_a_tiles_footprint_takes_in_its_margin():
    from graph.world import WorldView
    from vtt_link.scene import footprints
    m = {"@id": "Map/m", "@type": "Map", "name": "T", "place": "Location/x", "vtt_map_id": "v", "kind": "battle",
         "anchor_lon": 11.5, "anchor_lat": 42.6, "metres_per_px": 0.02, "width_px": 1000, "height_px": 500,
         "margin_px": 100, "in_world_start": 0}
    fp = footprints(WorldView([m], 0))[0]
    assert fp["width_m"] == pytest.approx(20.0)                 # the map itself is the same size
    corners = fp["corners"]
    w_deg = corners[1][0] - corners[0][0]
    assert w_deg * 111_320 * math.cos(math.radians(42.6)) == pytest.approx(24.0, rel=0.01)  # drawn with its margin
