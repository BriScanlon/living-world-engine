"""Our own city plans (atlas.citygen): a Roman city laid out on its real site, in the shape the globe draws."""
from __future__ import annotations

import math

import pytest
from shapely.geometry import Point, Polygon, shape
from shapely.prepared import prep

from atlas import townmap
from atlas.citygen.plan import PEOPLE_PER_HA, Spec, generate
from atlas.citygen.site import Site

# a stretch of coast: land to the north of a wavy shore 400 m south of the town, sea beyond; roads north and west
SHORE = [(x, -400 + 60 * math.sin(x / 700)) for x in range(-9000, 9001, 250)]
LAND = Polygon(SHORE + [(9000, 9000), (-9000, 9000)])
SITE = Site(land=LAND, roads=[math.pi / 2, math.pi], lon=9.75, lat=36.76)
SPEC = Spec(population=20_000, wharves=12, seed=3, name="Saltmere",
            landmarks=["forum", "baths", "amphitheatre", "aqueduct", "temple"])


@pytest.fixture(scope="module")
def city():
    return generate(SITE, SPEC)


def layer(plan, fid):
    f = next(f for f in plan["features"] if f.get("id") == fid)
    if "geometries" in f:
        return [(shape(g), g) for g in f["geometries"]]
    return [(shape(f), {})] if f.get("coordinates") else []


def test_the_city_fits_its_people_and_stands_on_its_land(city):
    walls = [g for g, _ in layer(city, "walls")]
    assert walls and sum(w.length for w in walls) > 1500
    target = SPEC.population / PEOPLE_PER_HA * 10_000
    hull = Polygon(townmap.unary_union(walls).convex_hull.exterior)
    assert 0.6 * target < hull.area < 1.4 * target                   # walls round about the right ground
    buildings = layer(city, "buildings")[0][0]
    assert len(buildings.geoms) > 1000
    assert LAND.buffer(1).contains(buildings)                         # not a house in the sea
    assert len(layer(city, "towers")[0][0].geoms) > 40               # a tower every 30 m or so


def test_a_port_with_its_wharves_out_in_the_water(city):
    piers = [(g, p) for g, p in layer(city, "planks") if p.get("width") == 8.0]
    assert len(piers) >= 6
    for g, _ in piers:
        assert g.difference(LAND).length > 0.6 * g.length               # mostly over the water
    names = [p.get("name") for _, p in layer(city, "landmarks") if p.get("name")]
    assert {"Forum", "Baths", "Amphitheatre", "Lighthouse"} <= set(names)
    assert names.count("Forum") == 1 and names.count("Warehouses") == 1  # each named once for the key
    assert layer(city, "aqueducts")
    districts = [p["name"] for _, p in layer(city, "districts")]
    assert "The Harbour" in districts and "The Forum" in districts


def test_the_same_seed_the_same_city_and_the_dm_names_its_districts(city):
    again = generate(SITE, SPEC)
    assert len(layer(again, "buildings")[0][0].geoms) == len(layer(city, "buildings")[0][0].geoms)
    named = generate(SITE, Spec(**{**SPEC.__dict__, "district_names": ["Old Town", "Salt Quay"]}))
    assert {"Old Town", "Salt Quay"} <= {p["name"] for _, p in layer(named, "districts")}


@pytest.mark.parametrize("layout", ["grown", "planned", "grid"])
def test_every_street_layout_builds_a_city_on_its_land(layout):
    plan = generate(SITE, Spec(**{**SPEC.__dict__, "layout": layout, "population": 12_000}))
    houses = layer(plan, "buildings")[0][0]
    assert len(houses.geoms) > 500 and LAND.buffer(1).contains(houses)
    widths = sorted({p.get("width") for _, p in layer(plan, "roads")})
    if layout == "grid":
        assert 24.0 in widths            # the great avenues
    assert 10.0 in widths                # the street inside the walls, whatever the layout
    values = next(f for f in plan["features"] if f.get("id") == "values")
    assert values["layout"] == layout


def test_no_walls_no_port_inland():
    inland = Site(land=Point(0, 0).buffer(9000), roads=[0.0])
    plan = generate(inland, Spec(population=8000, walls="none", wharves=0, seed=1))
    assert not layer(plan, "walls") and not layer(plan, "planks")
    assert len(layer(plan, "buildings")[0][0].geoms) > 300


def test_it_goes_on_the_globe_as_it_is(city):
    land_ll = prep(Polygon([SITE.to_lonlat(x, y) for x, y in LAND.exterior.coords]))
    fc = townmap.build(city, lon=SITE.lon, lat=SITE.lat, land=land_ll, turn=0.0)
    assert fc["properties"]["on_land"] >= 0.99 and fc["properties"]["turn_deg"] == 0
    assert any(f["properties"]["layer"] == "buildings" for f in fc["features"])


def test_its_great_buildings_towers_and_aqueducts_go_on_the_globe_and_it_isnt_turned(city, tmp_path, monkeypatch):
    land_ll = Polygon([SITE.to_lonlat(x, y) for x, y in LAND.exterior.coords])
    fc = townmap.build(city, lon=SITE.lon, lat=SITE.lat, land=prep(land_ll), turn=0.0)
    layers = {f["properties"]["layer"] for f in fc["features"]}
    assert {"landmarks", "landmark-label", "towers", "aqueducts"} <= layers
    names = {f["properties"]["name"] for f in fc["features"] if f["properties"]["layer"] == "landmark-label"}
    assert {"Baths", "Amphitheatre"} <= names
    # placing it on the globe keeps it where the generator laid it: no turn, no slide to "fit" the coast
    import atlas.travel
    monkeypatch.setattr(atlas.travel, "land", lambda folder: prep(land_ll))
    out = townmap.place_on_globe(tmp_path, {"@id": "Location/saltmere", "name": "Saltmere", "lon": SITE.lon,
                                            "lat": SITE.lat}, city)
    assert out["turn_deg"] == 0 and out["slide_m"] == [0, 0]


def test_a_towns_spec_comes_from_the_world():
    from atlas.citygen.world import spec_for
    from graph.world import WorldView
    town = {"@id": "Location/saltmere", "@type": "Location", "name": "Saltmere", "location_type": "capital",
            "population": 60_000, "tags": [], "description": "A great port behind its city walls; the royal court "
            "meets in the palace above the harbour, and the arena is full on feast days.", "in_world_start": 0}
    wards = [{"@id": f"Location/{n.lower()}", "@type": "Location", "name": n, "location_type": "district",
              "parent": "Location/saltmere", "in_world_start": 0} for n in ("Tidegate", "Hillward")]
    w = WorldView([town] + wards, 0)
    spec = spec_for(w, "Location/saltmere", layout="grown", world_seed="x", coastal=True)
    assert spec.population == 60_000 and spec.layout == "grown" and spec.walls == "boundary"
    assert spec.wharves >= 12                                     # "a great port"
    assert {"forum", "temple", "palace", "amphitheatre", "baths", "circus"} <= set(spec.landmarks)
    assert spec.district_names == ["Hillward", "Tidegate"]
    assert spec.seed == spec_for(w, "Location/saltmere", world_seed="x", coastal=True).seed  # the same city each time
    inland = spec_for(w, "Location/saltmere", layout="nonsense", world_seed="x", coastal=False)
    assert inland.wharves == 0 and inland.layout == "planned"


def test_streets_are_named_in_the_towns_tongue():
    from atlas.citygen.streets import _latin_adj, style_for
    assert style_for("A kingdom modelled on Rome around 300 AD", "roman") == "latin"
    assert style_for("Jarls and their skalds rule here") == "norse"
    assert style_for("", "medieval") == "english" and style_for("", "roman") == "latin"
    assert [_latin_adj(n) for n in ("Ostia", "Athgal", "Azure City")] == ["Ostiensis", "Athgalensis", "Azurensis"]
    # a town to the north: the road out of the north gate is named after it
    site = Site(land=LAND, roads=[math.pi / 2, math.pi], lon=9.75, lat=36.76,
                towns=[(math.pi / 2 + 0.1, 30_000, "Varenna"), (math.pi, 60_000, "Holmby")])
    for style, north in (("latin", "Via Varennensis"), ("english", "Varenna Road")):
        plan = generate(site, Spec(population=20_000, wharves=4, seed=3, street_style=style))
        roads = layer(plan, "roads")
        names = [p.get("name") for _, p in roads]
        assert all(names) and north in names, names
        assert ("Vicus Murorum" if style == "latin" else "Wall Street") in names  # the street inside the walls
        # the road on into the country and the street inside the gate share the name
        assert sum(n == north for n in names) == 2


def test_naming_streets_leaves_the_streets_as_they_were(city):
    again = generate(Site(land=LAND, roads=SITE.roads, lon=SITE.lon, lat=SITE.lat,
                          towns=[(0.0, 20_000, "Elsewhere")]), SPEC)
    assert layer(again, "buildings")[0][0].equals(layer(city, "buildings")[0][0])


def test_street_names_go_on_the_globe(city):
    land_ll = prep(Polygon([SITE.to_lonlat(x, y) for x, y in LAND.exterior.coords]))
    fc = townmap.build(city, lon=SITE.lon, lat=SITE.lat, land=land_ll, turn=0.0)
    assert any(f["properties"].get("name") for f in fc["features"] if f["properties"]["layer"] == "roads")
