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
    water = shape(layer("water")[0]["geometry"])                 # cut to a ring round the buildings
    assert water.bounds[1] > LAT - 0.03


def test_the_plan_slides_so_its_shore_meets_the_atlas_shore():
    land = prep(box(LON - 1, LAT - 0.015, LON + 1, LAT + 1))  # the shore ~1.66 km south of the town's dot
    fc = townmap.build(plan(), lon=LON, lat=LAT, land=land)
    dx, dy = fc["properties"]["slide_m"]                          # the plan's shore is 300 m out: ~1.36 km more
    assert abs(dx) < 30 and -1420 < dy < -1300
    water = shape([f for f in fc["features"] if f["properties"]["layer"] == "water"][0]["geometry"])
    assert abs(water.bounds[3] - (LAT - 0.015)) < 0.0006        # its water starts where the atlas's sea does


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
