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


def _toy_town(village=False):
    """A plan on the globe in lon/lat: a square in the middle, a road in from the west through the gate, piers off the
    north, a ring of houses round the square and a few further out."""
    from shapely.geometry import LineString, MultiPolygon, box, mapping
    k = 1 / 111_000
    sq = box(-15 * k, -15 * k, 15 * k, 15 * k)
    houses = []
    for i in range(-5, 6):
        for j in range(-5, 6):
            if max(abs(i), abs(j)) < 2:
                continue  # the square
            x, y = i * 14 * k, j * 14 * k
            s = 6 if (i, j) != (2, 0) else 7.5  # one big house on the square's east side
            houses.append(box(x - s * k, y - 5 * k, x + s * k, y + 5 * k))
    road = LineString([(-200 * k, 0), (-16 * k, 0)])
    walls = LineString([(-80 * k, -80 * k), (-80 * k, 80 * k), (80 * k, 80 * k), (80 * k, -80 * k), (-80 * k, -80 * k)])
    piers = LineString([(0, 80 * k), (0, 110 * k)])
    feats = [{"type": "Feature", "properties": {"layer": "buildings"}, "geometry": mapping(MultiPolygon(houses))},
             {"type": "Feature", "properties": {"layer": "squares"}, "geometry": mapping(sq)},
             {"type": "Feature", "properties": {"layer": "roads", "width": 6}, "geometry": mapping(road)},
             {"type": "Feature", "properties": {"layer": "walls", "width": 3}, "geometry": mapping(walls)},
             {"type": "Feature", "properties": {"layer": "planks"}, "geometry": mapping(piers)}]
    return {"type": "FeatureCollection", "properties": {}, "features": feats}, houses


def test_a_towns_buildings_are_given_what_they_are():
    """Temples and guildhalls front the main square, inns stand by the gate on the road in, warehouses by the piers;
    the same town gets the same answer every time; a village has a chapel and barns instead."""
    from shapely.geometry import Point
    from atlas import buildings
    fc, houses = _toy_town()
    kinds = buildings.assign(fc, people=6000, seed="Location/toy")
    assert kinds == buildings.assign(fc, people=6000, seed="Location/toy")  # seeded by the town
    assert len(kinds) == len(houses) and set(kinds) <= set(buildings.KINDS)
    k = 1 / 111_000
    at = lambda kind: [h for h, kd in zip(houses, kinds) if kd == kind]  # noqa: E731
    sq = Point(0, 0).buffer(16 * k * 1.5)
    assert at("temple") and all(h.distance(sq) < 15 * k for h in at("temple"))
    assert at("guildhall")
    gate = Point(-80 * k, 0)
    assert at("inn") and min(h.distance(gate) for h in at("inn")) < 30 * k
    assert at("warehouse") and all(h.distance(Point(0, 80 * k)) < 80 * k for h in at("warehouse"))
    assert at("windmill") and at("smithy") and at("tavern")
    assert at("brewery") and at("granary")
    # the trades that stink and smoke stand out on the edge (there's no water here for the tannery)
    edge = lambda h: max(abs(h.centroid.x), abs(h.centroid.y)) / k  # noqa: E731
    assert at("tannery") and at("pottery") and all(edge(h) >= 56 for h in at("tannery") + at("pottery"))
    vk = buildings.assign(fc, people=300, seed="Location/hamlet")
    assert "chapel" in vk and "barn" in vk and "temple" not in vk and "guildhall" not in vk


def test_a_towns_houses_become_the_shops_on_its_shops_tab():
    """Given the town's shops, its plan has exactly that many of each (taverns, temples and smithies too), each kind
    where it likes to stand; the globe labels them, so the Shops tab's floor from the plan is the tab itself."""
    from shapely.geometry import Point
    from atlas import buildings, shops
    fc, houses = _toy_town()
    want = {"tavern": 6, "temple": 2, "smithy": 3, "inn": 2, "tailor": 9, "baker": 4, "fishmonger": 2, "stables": 2,
            "magic": 0}
    kinds = buildings.assign(fc, people=3000, seed="Location/toy", shops=want)
    n = lambda kind: kinds.count(kind)  # noqa: E731
    assert (n("tavern"), n("temple"), n("smithy"), n("inn")) == (6, 2, 3, 2)
    assert (n("tailor"), n("baker"), n("fishmonger"), n("livery")) == (9, 4, 2, 2) and n("magic") == 0
    k = 1 / 111_000
    fish = [h for h, kd in zip(houses, kinds) if kd == "fishmonger"]
    assert all(h.distance(Point(0, 80 * k)) < 40 * k for h in fish)      # by the piers
    out = buildings.grouped(fc, kinds)
    labels = {}
    for f in out["features"]:
        if f["properties"]["layer"] == "building-label":
            labels[f["properties"]["kind"]] = labels.get(f["properties"]["kind"], 0) + 1
    assert labels["tailor"] == 9 and labels["livery"] == 2 and labels["tavern"] == 6
    # more shops than the plan has houses: every house a shop, none lost or invented
    crowd = buildings.assign(fc, people=3000, seed="Location/toy", shops={"tailor": 500})
    assert len(crowd) == len(houses) and crowd.count("tailor") > len(houses) // 2


def test_shops_stand_inside_the_walls_not_down_the_road_outside_the_gate():
    """The road in runs on through a suburb outside the gate: houses there are on the road and near the gate, yet the
    town's trades and shops all stand inside the walls while there's room; only the stinking trades go out."""
    from shapely.geometry import MultiPolygon, box, mapping
    from atlas import buildings
    fc, houses = _toy_town()
    k = 1 / 111_000
    suburb = [box((x - 6) * k, (y - 5) * k, (x + 6) * k, (y + 5) * k) for x in range(-95, -200, -14) for y in (-12, 12)]
    fc["features"].append({"type": "Feature", "properties": {"layer": "buildings"},
                           "geometry": mapping(MultiPolygon(suburb))})
    want = {"tavern": 8, "temple": 2, "smithy": 4, "inn": 3, "tailor": 12, "butcher": 4, "stables": 4, "general": 6}
    kinds = buildings.assign(fc, people=6000, seed="Location/toy", shops=want)
    outside = {kd for kd in kinds[len(houses):] if kd not in ("house", "stables")}
    assert outside <= {"tannery", "pottery", "windmill", "brewery", "playhouse", "fightpit", "granary"}, outside
    assert kinds.count("tailor") == 12 and kinds.count("inn") == 3                 # all of them, inside
    crowd = buildings.assign(fc, people=6000, seed="Location/toy", shops={"tailor": 400})
    assert crowd[:len(houses)].count("house") == 0 or "tailor" not in crowd[len(houses):]  # out only once it's full


def test_temples_are_few_and_magic_shops_follow_the_holders_attitude():
    import random
    from atlas import shops
    c = lambda magic: shops.counts(18_000, {}, random.Random(1), 9000, magic)  # noqa: E731
    open_, distrusted, shunned = c(1.0), c(0.25), c(0.0)
    assert open_["temple"] == 6 and open_["tavern"] in (22, 23)          # a temple a 1,500, a tavern a 400
    assert open_["magic"] in (6, 7) and distrusted["magic"] in (1, 2) and "magic" not in shunned
    assert {k: v for k, v in open_.items() if k != "magic"} == {k: v for k, v in shunned.items() if k != "magic"}
    assert shops.MAGIC == {"open": 1.0, "distrusted": 0.25, "shunned": 0.0}


def test_a_big_town_has_a_playhouse_and_a_fighting_pit_on_broad_footprints():
    """A playhouse wants a broad footprint, out on the edge; a fighting pit a smaller one; a small town has neither
    unless its lore says so."""
    from shapely.geometry import MultiPolygon, box, mapping
    from atlas import buildings
    fc, houses = _toy_town()
    k = 1 / 111_000
    # broad footprints out past the walls (24 m and 16 m across): more than the temple and the tannery would take
    big = [box(90 * k, -12 * k, 114 * k, 12 * k), box(-114 * k, -12 * k, -90 * k, 12 * k),
           box(-112 * k, 40 * k, -96 * k, 56 * k), box(96 * k, -56 * k, 112 * k, -40 * k)]
    fc["features"].append({"type": "Feature", "properties": {"layer": "buildings"},
                           "geometry": mapping(MultiPolygon(big))})
    kinds = buildings.assign(fc, people=8000, seed="Location/toy")
    assert kinds.count("playhouse") == kinds.count("fightpit") == 1
    # each on a broad footprint (the toy town's own houses are 10 m across), the playhouse on a 24 m one
    assert kinds[-4:].index("playhouse") in (0, 1) and "fightpit" in kinds[-4:]
    small = buildings.assign(fc, people=1500, seed="Location/toy")
    assert "playhouse" not in small and "fightpit" not in small
    told = buildings.assign(fc, people=1500, seed="Location/toy", shows=frozenset({"playhouse"}))
    assert told.count("playhouse") == 1 and "fightpit" not in told
    lore = {"@id": "Location/toy", "population": 1500, "description": "Famed for its bear-baiting."}
    assert "fightpit" in [f["properties"]["kind"] for f in buildings.given(fc, lore)["features"]
                          if f["properties"].get("layer") == "buildings"]


def test_a_plan_on_the_globe_keeps_its_buildings_kinds(tmp_path):
    """The plan's buildings regrouped by kind, the same buildings in the same place; given once, then kept."""
    import json
    import shapely
    from shapely.geometry import shape
    from atlas import buildings
    fc, houses = _toy_town()
    out = buildings.given(fc, {"@id": "Location/toy", "population": 6000, "location_type": "city"})
    groups = [f for f in out["features"] if f["properties"]["layer"] == "buildings"]
    assert {f["properties"]["kind"] for f in groups} >= {"house", "temple", "inn"}
    total = shapely.unary_union([shape(f["geometry"]) for f in groups])
    assert total.symmetric_difference(shapely.unary_union(houses)).area < 1e-12
    labels = [f for f in out["features"] if f["properties"]["layer"] == "building-label"]
    assert labels and {f["properties"]["kind"] for f in labels} & {"temple", "inn"}
    assert not {f["properties"]["kind"] for f in labels} & buildings.UNLABELLED
    assert len([f for f in out["features"] if f["properties"]["layer"] not in ("buildings", "building-label")]) == 4
    p = tmp_path / "toy.geojson"
    p.write_text(json.dumps(fc), "utf-8")
    town = {"@id": "Location/toy", "population": 6000, "location_type": "city"}
    assert buildings.ensure(p, town) is True and buildings.ensure(p, town) is False  # given once, then kept
    assert json.loads(p.read_text("utf-8"))["properties"]["building_kinds"] == buildings.VERSION
    # given again when the rules change: the old tags go, not doubled
    old = json.loads(p.read_text("utf-8"))
    old["properties"]["building_kinds"] = buildings.VERSION - 1
    p.write_text(json.dumps(old), "utf-8")
    assert buildings.ensure(p, town) is True
    again = json.loads(p.read_text("utf-8"))
    tags = [f for f in again["features"] if f["properties"]["layer"] == "building-label"]
    named = sum(len(f["geometry"]["coordinates"]) for f in again["features"]
                if f["properties"]["layer"] == "buildings" and f["properties"]["kind"] not in buildings.UNLABELLED)
    assert len(tags) == named  # one tag a named building


def test_a_plan_with_a_house_drawn_crossing_itself_is_still_given_kinds():
    """A generator's outline can cross itself (a bow tie): it is mended, not a reason to fail the whole town."""
    from shapely.geometry import MultiPolygon, Polygon, mapping
    from atlas import buildings
    fc, houses = _toy_town()
    k = 1 / 111_000
    bow = Polygon([(100 * k, 100 * k), (110 * k, 110 * k), (110 * k, 100 * k), (100 * k, 110 * k)])
    assert not bow.is_valid
    fc["features"][0]["geometry"] = mapping(MultiPolygon(houses + [bow]))
    kinds = buildings.assign(fc, people=6000, seed="Location/toy")
    assert len(kinds) == len(houses) + 1 and "temple" in kinds


def test_a_place_named_a_stronghold_is_built_on_its_map(tmp_path, monkeypatch):
    """A place named a watchtower, keep or fort near the spot goes on the plan as a landmark of that kind, seeded by
    the place (so every map showing it builds it alike); a town or an inn with such a name doesn't; a map made here
    under such a name builds one; and open country with no road through can be mapped when one stands there."""
    from graph import builders as b
    from graph.world import WorldView

    from atlas import local
    docs = [b.entity("Location", "The Old Watchtower", location_type="building", lon=LON + 30 / K, lat=LAT),
            b.entity("Location", "Fort Hollow", location_type="town", lon=LON, lat=LAT),
            b.entity("Location", "The Tower Inn", location_type="tavern", lon=LON, lat=LAT),
            b.entity("Location", "Castle Grey", location_type="building", lon=LON + 0.01, lat=LAT)]
    w = WorldView(docs, 0)
    near = local.strongholds_near(w, LON, LAT)
    assert [(f["properties"]["kind"], f["properties"]["seed"]) for f in near] == \
        [("watchtower", "Location/the-old-watchtower")]
    assert near[0]["properties"]["layer"] == "landmarks"
    assert local.strongholds_near(w, LON + 0.01, LAT)[0]["properties"]["kind"] == "keep"
    named = local.strongholds_near(WorldView([], 0), LON, LAT, "Stockade on the Ford")
    assert named[0]["properties"]["kind"] == "fort" and named[0]["properties"]["seed"].startswith("Location/")
    assert local.stronghold_kind("Mill Lane") is None
    monkeypatch.setattr(local, "atlas_ways", lambda folder, lon, lat, avoid=None: [])
    assert local.wild_plan(tmp_path, LON, LAT, 6) is None
    plan = local._spot_plan(tmp_path, {"on_land": True, "biome": {"index": 6}}, LON, LAT, near)
    assert plan and near[0] in plan["features"]


def test_a_place_typed_city_in_capitals_is_still_the_city_under_the_spot(tmp_path):
    """A note may store a place's type as "City": the spot is still in that city (so its saved plan is built, not
    open country), and notes read in store the type in lower case."""
    from atlas.local import settlement_at
    from graph.world import WorldView
    from ingestion.pipeline import GraphBuilder
    city = {"@type": "Location", "@id": "Location/brackwater", "uid": "brackwater", "name": "Brackwater",
            "location_type": " City", "population": 40000, "lon": LON, "lat": LAT, "in_world_start": 0}
    w = WorldView([city], 5)
    found = settlement_at(w, tmp_path, *_at(150, 80))
    assert found and found["id"] == "Location/brackwater" and found["kind"] == "city"
    assert city["location_type"] == " City"  # the stored document isn't changed by reading it

    gb = GraphBuilder(WorldView([], 5), 5, None)
    made = gb.node("Saltmere", "Location", props={"location_type": "Town"})
    assert gb.pending[made]["location_type"] == "town"


def test_a_plan_with_a_shape_crossing_itself_still_has_a_built_up_area():
    """A town plan with a district drawn crossing itself (a bow tie) made the battle-map brief fail with a GEOS
    "side location conflict"; its shapes are mended before they are joined."""
    from atlas.local import _built_up
    bow = [_at(0, 0), _at(100, 100), _at(100, 0), _at(0, 100), _at(0, 0)]
    house = [_at(20, 20), _at(30, 20), _at(30, 30), _at(20, 30), _at(20, 20)]
    plan = {"features": [
        {"type": "Feature", "properties": {"layer": "districts"}, "geometry": {"type": "Polygon", "coordinates": [bow]}},
        {"type": "Feature", "properties": {"layer": "buildings"}, "geometry": {"type": "Polygon", "coordinates": [house]}},
        {"type": "Feature", "properties": {"layer": "roads"}, "geometry": {"type": "LineString", "coordinates": [_at(0, 0), _at(1, 1)]}}]}
    from shapely.geometry import Point
    area = _built_up(plan)
    # both halves of the bow tie (left and right of where it crosses) are built up
    assert area is not None and area.is_valid and area.contains(Point(_at(10, 50))) and area.contains(Point(_at(90, 50)))
    assert _built_up({"features": []}) is None


def test_a_phone_gets_a_smaller_picture_of_a_map(tmp_path, monkeypatch):
    """``px=512`` gives a copy at most 512 px across (a phone runs out of memory holding many full-size ones), cached
    beside the full one; other sizes are refused."""
    from fastapi import HTTPException

    from api import routes
    from vtt_link import client
    src = io.BytesIO()
    Image.new("RGB", (2800, 1960), (90, 120, 60)).save(src, "JPEG")

    class Media:
        content = src.getvalue()
    monkeypatch.setattr(routes, "get_settings", lambda: type("S", (), {"atlas_dir": str(tmp_path / "atlas")})())
    monkeypatch.setattr(routes, "_tile_cover", lambda mid: (None, []))
    monkeypatch.setattr(client, "get_map", lambda mid: {"still_path": "maps/m1.jpg", "media_type": "image"})
    monkeypatch.setattr(client, "media", lambda path: Media())
    full = Image.open(io.BytesIO(routes.atlas_footprint("m1").body))
    small = Image.open(io.BytesIO(routes.atlas_footprint("m1", px=512).body))
    assert max(full.size) == 1280 and max(small.size) == 512 and small.mode == "RGBA"
    assert len(list((tmp_path / "footprints").rglob("m1-*512px.webp"))) == 1
    with pytest.raises(HTTPException):
        routes.atlas_footprint("m1", px=4000)
