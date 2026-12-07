"""Town plans on the globe (atlas.townmap): a generator's plan in metres placed round its town, turned so its sea
faces the atlas's sea, at true scale."""
from __future__ import annotations

import math

from shapely.geometry import Point, box, shape
from shapely.prepared import prep

from atlas import townmap

LON, LAT = 9.75, 36.76


def plan() -> dict:
    """A city exported the generator's way: metres, x east, y north, its sea to the east (x > 300)."""
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "id": "values", "generator": "mfcg"},
        {"type": "Polygon", "id": "earth", "coordinates": [[[-6000, -6000], [6000, -6000], [6000, 6000], [-6000, 6000], [-6000, -6000]]]},
        {"type": "MultiPolygon", "id": "water", "coordinates": [[[[300, -6000], [6000, -6000], [6000, 6000], [300, 6000], [300, -6000]]]]},
        {"type": "MultiPolygon", "id": "buildings", "coordinates": [[[[-200, 90], [-100, 90], [-100, 110], [-200, 110], [-200, 90]]]]},
        {"type": "GeometryCollection", "id": "walls", "geometries": [
            {"type": "Polygon", "width": 7.6, "coordinates": [[[-250, -250], [250, -250], [250, 250], [-250, 250], [-250, -250]]]}]},
        {"type": "GeometryCollection", "id": "roads", "geometries": [
            {"type": "LineString", "width": 8, "coordinates": [[-250, 0], [-1500, 0]]}]},
        {"type": "GeometryCollection", "id": "rivers", "geometries": []},
        {"type": "GeometryCollection", "id": "districts", "geometries": [
            {"type": "Polygon", "name": "The Docks", "coordinates": [[[0, -200], [250, -200], [250, 200], [0, 200], [0, -200]]]}]},
    ]}


def test_the_plan_turns_its_sea_to_face_the_atlas_sea_and_keeps_its_size():
    land = prep(box(LON - 1, LAT - 0.003, LON + 1, LAT + 1))  # the atlas's coast runs east-west: sea to the south
    fc = townmap.build(plan(), lon=LON, lat=LAT, land=land)
    assert round(fc["properties"]["turn_deg"]) == -90          # east turned to face south
    layer = lambda n: [f for f in fc["features"] if f["properties"]["layer"] == n]  # noqa: E731
    docks = shape(layer("districts")[0]["geometry"]).centroid
    assert docks.y < LAT and abs(docks.x - LON) < 0.001          # the docks went south, to the water
    wall = shape(layer("walls")[0]["geometry"])                  # a 500 m square, still 500 m a side
    w_km = (wall.bounds[2] - wall.bounds[0]) * 111.32 * math.cos(math.radians(LAT))
    h_km = (wall.bounds[3] - wall.bounds[1]) * 110.574
    assert abs(w_km - 0.5) < 0.005 and abs(h_km - 0.5) < 0.005
    assert layer("district-label")[0]["properties"]["name"] == "The Docks"
    assert layer("roads")[0]["properties"]["width"] == 8
    assert not layer("water")                                     # the atlas's sea is the sea


def test_the_plan_slides_so_its_shore_meets_the_atlas_shore():
    land = prep(box(LON - 1, LAT - 0.015, LON + 1, LAT + 1))  # the shore ~1.66 km south of the town's dot
    fc = townmap.build(plan(), lon=LON, lat=LAT, land=land)
    dx, dy = fc["properties"]["slide_m"]                          # the plan's shore is 300 m out: ~1.36 km more
    assert abs(dx) < 30 and -1420 < dy < -1300
    walls = shape([f for f in fc["features"] if f["properties"]["layer"] == "walls"][0]["geometry"])
    assert walls.bounds[1] > LAT - 0.015                          # the town stops at the shore


def test_a_town_on_a_small_headland_stays_on_its_land():
    """A town bigger than the knob of land it stands on: laid to put most of it on land, and nothing in the sea."""
    town = plan()
    blocks = [[[[x, y], [x + 40, y], [x + 40, y + 40], [x, y + 40], [x, y]]]
              for x in range(-500, 300, 60) for y in range(-400, 400, 60)]  # 800 x 800 m of buildings
    town["features"][3] = {"type": "MultiPolygon", "id": "buildings", "coordinates": blocks}
    town["features"].append({"type": "MultiPolygon", "id": "fields", "coordinates": [
        [[[-2000, -2000], [-600, -2000], [-600, 2000], [-2000, 2000], [-2000, -2000]]]]})
    knob = Point(LON + 0.004, LAT).buffer(0.006)                 # ~1.1 km across, 350 m east of the dot; sea round it
    fc = townmap.build(town, lon=LON, lat=LAT, land=prep(knob))
    assert fc["properties"]["on_land"] > 0.6                     # the search found a better lie than the coast fit
    edge = knob.buffer(2e-6)  # coordinates are kept to 1e-6 degrees
    for f in fc["features"]:
        if f["properties"]["layer"] in ("buildings", "fields", "greens", "squares", "districts", "walls", "roads"):
            assert edge.contains(shape(f["geometry"])), f["properties"]["layer"]  # nothing off the land


def with_piers(town: dict) -> dict:
    """Piers from the plan's shore (x = 300) 40 m out into its sea."""
    town["features"].append({"type": "GeometryCollection", "id": "planks", "geometries": [
        {"type": "LineString", "width": 4, "coordinates": [[300, y], [340, y]]} for y in (-100, 0, 100)]})
    return town


def test_the_piers_meet_the_atlas_coast():
    land = prep(box(LON - 1, LAT - 0.015, LON + 1, LAT + 1))  # the shore ~1.66 km south of the town's dot
    fc = townmap.build(with_piers(plan()), lon=LON, lat=LAT, land=land)
    assert fc["properties"]["docks_at_sea"] == 1
    piers = [shape(f["geometry"]) for f in fc["features"] if f["properties"]["layer"] == "planks"]
    assert len(piers) == 3 and all(p.bounds[1] < LAT - 0.015 for p in piers)  # each reaches into the sea


def test_piers_left_on_dry_land_are_checked_and_dropped():
    land = prep(box(LON - 1, LAT - 1, LON + 1, LAT + 1))          # all land: no sea for the piers
    town = with_piers(plan())
    assert townmap.docks_at_sea(town, land, LON, LAT, 0, 0, 0) == 0
    assert townmap.docks_at_sea(plan(), land, LON, LAT, 0, 0, 0) is None  # no piers, nothing to check
    fc = townmap.build(town, lon=LON, lat=LAT, land=land)
    assert fc["properties"]["docks_at_sea"] == 0
    assert not [f for f in fc["features"] if f["properties"]["layer"] == "planks"]


def test_inland_or_without_a_sea_it_stays_north_up():
    land = prep(box(LON - 1, LAT - 1, LON + 1, LAT + 1))          # no sea anywhere near
    assert townmap.build(plan(), lon=LON, lat=LAT, land=land)["properties"]["turn_deg"] == 0
    assert townmap.turn_for(plan(), None, LON, LAT) == 0
    assert townmap._sea_heading(lambda x, y: False) is None
    assert round(math.degrees(townmap._sea_heading(lambda x, y: y > 1))) == 90  # sea to the north


def test_written_whole_for_the_globe(tmp_path):
    fc = townmap.build(plan(), lon=LON, lat=LAT, turn=0.0)
    out = townmap.write(tmp_path, "saltmere", fc)
    assert out == tmp_path / "towns" / "saltmere.geojson" and not list(tmp_path.glob("towns/*.part"))
    assert Point(LON, LAT).distance(shape(fc["features"][-1]["geometry"])) < 0.01
