"""Town plans: Watabou links built as Azgaar builds them (atlas.townplan)."""
from __future__ import annotations

import json
from urllib.parse import parse_qs, urlparse

from atlas import townplan


def town(uid: str, kind: str, people: int, **kw) -> dict:
    return {"@id": f"Location/{uid}", "@type": "Location", "name": uid.title(), "location_type": kind,
            "population": people, "lon": 10.0, "lat": 45.0, **kw}


def q(link: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlparse(link).query).items()}


def test_every_settlement_gets_the_city_generator_villages_too():
    city = townplan.plan(town("brinstead", "city", 24000), None, "w")
    assert city["generator"] == "city" and city["link"].startswith(townplan.CITY)
    p = q(city["link"])
    assert p["name"] == "Brinstead" and p["population"] == "24000" and p["style"] == "natural"
    assert 6 <= int(p["size"]) <= 100
    assert city["preview"] == city["link"] + "&preview=1"
    # villages and hamlets too: only the City Generator exports geometry, which puts a saved plan on the globe
    for kind, people in (("town", 900), ("village", 150), ("hamlet", 30)):
        small = townplan.plan(town("eastmere", kind, people), None, "w")
        assert small["generator"] == "city" and small["link"].startswith(townplan.CITY)
        assert q(small["link"])["population"] == str(people) and int(q(small["link"])["size"]) >= 6
    # a capital is always a city plan, walled with a citadel, however small
    cap = q(townplan.plan(town("ioneli", "capital", 800), None, "w")["link"])
    assert cap["citadel"] == "1" and cap["walls"] == "1" and cap["hub"] == "1"


def test_the_same_place_always_gets_the_same_plan():
    a = townplan.plan(town("kasha", "town", 9000), None, "world-1")
    assert a == townplan.plan(town("kasha", "town", 9000), None, "world-1")
    assert q(a["link"])["seed"] != q(townplan.plan(town("kasha", "town", 9000), None, "world-2")["link"])["seed"]


def test_not_a_settlement_no_plan():
    assert townplan.plan(town("the-drowned-lantern", "tavern", 0), None, "w") is None
    assert townplan.plan({"@id": "Province/x", "@type": "Province", "name": "X"}, None, "w") is None


def test_an_azgaar_import_keeps_its_own_features_seed_and_link(tmp_path):
    feats = {"citadel": 0, "walls": 1, "plaza": 1, "temple": 1, "shanty": 0}
    burgs = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [10, 45]},
         "properties": {"uid": "brinstead", "people": 24000, "port": True, "river": True, "biome": 6, "MFCG": 4242,
                        **feats}},
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [11, 45]},
         "properties": {"uid": "custom", "people": 5000, "link": "https://example.com/my-city"}}]}
    (tmp_path / "burgs.geojson").write_text(json.dumps(burgs), encoding="utf-8")
    p = q(townplan.plan(town("brinstead", "city", 24000), tmp_path, "w")["link"])
    assert p["seed"] == "4242" and p["coast"] == "1" and p["river"] == "1"
    assert {k: p[k] for k in ("citadel", "walls", "plaza", "temple", "shantytown")} == \
        {"citadel": "0", "walls": "1", "plaza": "1", "temple": "1", "shantytown": "0"}
    custom = townplan.plan(town("custom", "town", 5000), tmp_path, "w")
    assert custom == {"generator": "custom", "link": "https://example.com/my-city", "preview": "https://example.com/my-city"}
    # the DM made it a great city: its own figure wins, and features are decided again for that size
    grown = q(townplan.plan(town("brinstead", "city", 80000), tmp_path, "w")["link"])
    assert grown["population"] == "80000" and grown["seed"] == "4242"
    assert grown["walls"] == "1" and grown["shantytown"] == "1" and grown["temple"] == "1"  # sure from 30/60/50k


def test_a_river_through_town_is_found_from_the_rivers_layer(tmp_path):
    rivers = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[10.0, 44.9], [10.0, 45.1]]},
         "properties": {"name": "Wend"}}]}
    (tmp_path / "rivers.geojson").write_text(json.dumps(rivers), encoding="utf-8")
    assert q(townplan.plan(town("on-river", "city", 20000), tmp_path, "w")["link"])["river"] == "1"
    far = town("dry", "city", 20000, lon=12.0)
    assert q(townplan.plan(far, tmp_path, "w")["link"])["river"] == "0"


def test_a_plan_is_big_enough_for_its_people():
    """Watabou's size from the population, fitted to what it draws: ~6-7 people a building (Azgaar's drew 26)."""
    from atlas.townplan import city_link
    from urllib.parse import parse_qs, urlparse
    feats = {"citadel": 0, "plaza": 1, "walls": 0, "temple": 0, "shanty": 0}
    size = lambda people: int(parse_qs(urlparse(city_link("X", people, 1, river=False, coast=False, farms=True,  # noqa: E731
                                                                     feats=feats)).query)["size"][0])
    assert size(9000) == 40 and size(30_000) == 68 and size(300) >= 6 and size(200_000) == 100
