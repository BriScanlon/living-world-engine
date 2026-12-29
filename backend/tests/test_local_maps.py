"""Zoom-in maps: a spot on the globe described from the world, painted, and linked where it is."""
import json
import uuid

import pytest


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    import os

    from atlas.sample_world import generate
    from config import Settings, get_settings
    from graph.seed import seed
    from graph.store import GraphStore

    atlas_dir = tmp_path_factory.mktemp("atlas")
    os.environ["ATLAS_DIR"] = str(atlas_dir)
    get_settings.cache_clear()
    st = GraphStore(Settings(terminusdb_db=f"lwe_test_{uuid.uuid4().hex[:8]}", atlas_dir=str(atlas_dir)))
    try:
        st.ping()
    except Exception:
        pytest.skip("TerminusDB not reachable")
    seed(st, reset=True)
    from atlas.service import import_world
    p = atlas_dir / "w.json"
    p.write_text(json.dumps(generate(3)), encoding="utf-8")
    import_world(st, p, slug="local-test")
    yield st
    st._root().delete_database(st.db, team=st.team, force=True)
    os.environ.pop("ATLAS_DIR", None)
    get_settings.cache_clear()


@pytest.fixture
def vtt(monkeypatch):
    from vtt_link import client
    jobs = {}

    def generate_map(description, *, title=None, tags=None, style="", animate=False):
        jid = f"job{len(jobs)}"
        jobs[jid] = {"id": jid, "status": "done", "result_asset_id": f"map-{jid}",
                     "input": {"description": description, "title": title, "tags": tags or []}}
        return jobs[jid]

    monkeypatch.setattr(client, "generate_map", generate_map)
    monkeypatch.setattr(client, "job", lambda j: jobs[j])
    monkeypatch.setattr(client, "get_map", lambda m: {"id": m, "title": "Painted", "width": 3840, "height": 2160,
                                                     "media_type": "image", "thumb_url": f"/media/thumbs/{m}.webp"})
    monkeypatch.setattr(client, "map_view", lambda m: {"metresPerPx": 1.524 / (3840 / 28)})
    return jobs


def _greywater(world):
    from graph.world import WorldView
    w = WorldView(world.all_documents("main"), 10)
    g = w.get("Location/greywater")
    return w, g["lon"], g["lat"]


def test_a_spot_is_described_from_the_world_around_it(world):
    from atlas.local import bearing, brief
    _, lon, lat = _greywater(world)
    near = brief(world, lon, lat - 0.3)  # about 33 km south of Greywater
    assert near["name"] == f"{near['name'].split()[0]} south of Greywater"
    assert "km south of Greywater" in near["description"]
    assert f"In {near['look']['province']['name']}" in near["description"]
    assert near["look"]["on_land"] and near["look"]["province"]
    outskirts = brief(world, lon + 0.005, lat)
    assert outskirts["name"] == "Outskirts of Greywater"
    assert "Lately:" in outskirts["description"]  # the demo's recent events in town
    assert bearing((0, 0), (1, 1)) == "north-east" and bearing((0, 0), (0, -1)) == "south"


def test_painting_a_spot_makes_a_place_and_links_the_map_there(world, vtt):
    from atlas.local import paint_here
    from atlas.service import atlas_state
    from graph.world import WorldView
    from vtt_link.session import collect
    _, lon, lat = _greywater(world)
    spot = (lon + 0.4, lat + 0.2)
    first = paint_here(world, *spot, day=10, name="The Old Watchtower")
    assert "The Old Watchtower" in vtt[first["job"]]["input"]["title"]
    assert "Top-down battle map of The Old Watchtower, a wilderness" in vtt[first["job"]]["input"]["description"]
    linked = collect(world, first["job"])["linked"]
    w = WorldView(world.all_documents("main"), 10)
    place = w.get(first["place"])
    assert place["location_type"] == "wilderness" and "local-map" in place["tags"] and place["province"]
    st = atlas_state(world, day=10)
    fp = next(m for m in st["maps"] if m["place"] == first["place"])
    # no dot for the spot on the globe (a batch of maps made a grid of them): the footprint marks it
    assert first["place"] not in {f["properties"]["id"] for f in st["places"]["features"]}
    cx = sum(c[0] for c in fp["corners"]) / 4
    assert abs(cx - spot[0]) < 1e-3 and 42 < fp["width_m"] < 43.5  # a 140 ft map, right where we zoomed in
    assert linked["day"] == 10

    again = paint_here(world, spot[0] + 0.001, spot[1], day=12)  # the same spot, a few days later: same place
    assert again["place"] == first["place"]
    collect(world, again["job"])
    w12 = WorldView(world.all_documents("main"), 12)
    assert [m["vtt_map_id"] for m in w12.of_type("Map") if m["place"] == first["place"]] == [f"map-{again['job']}"]


def test_a_town_under_the_crosshair_gets_its_plan_not_a_painting(world):
    from atlas.local import brief
    _, lon, lat = _greywater(world)
    here = brief(world, lon + 0.005, lat)["look"]["settlement"]
    assert here["id"] == "Location/greywater" and here["plan"]["generator"] == "city"
    assert here["plan"]["link"].startswith("https://watabou.github.io/city-generator/")
    assert brief(world, lon, lat - 0.3)["look"]["settlement"] is None  # 33 km out: open country, painted as before


def test_a_village_dot_becomes_a_place_with_the_same_plan(world, vtt, monkeypatch):
    from atlas.local import _atlas_dir, brief, plan_here
    from atlas.local import _features
    from atlas.villages import ensure_villages
    from graph.world import WorldView
    from vtt_link import client
    from vtt_link.session import collect

    def save_plan(url, *, title, tags=None, push=False, legend=None):
        jid = f"job{len(vtt)}"
        vtt[jid] = {"id": jid, "status": "done", "result_asset_id": f"plan-{jid}", "input": {"url": url, "tags": tags or []}}
        return vtt[jid]

    monkeypatch.setattr(client, "save_plan", save_plan)
    w = WorldView(world.all_documents("main"))
    folder = _atlas_dir(w)
    ensure_villages(folder, folder.name)
    props, g, _ = next(f for f in _features(folder, "villages") if f[0].get("kind") == "village")
    seen = brief(world, g.x, g.y)["look"]["settlement"]
    assert seen["id"] is None and seen["name"] == props["name"]
    assert seen["plan"]["generator"] == "city"  # a town's generator: its saved plan goes on the globe
    out = plan_here(world, g.x, g.y, push=True)
    assert out["place"].startswith("Location/") and out["name"] == props["name"]
    linked = collect(world, out["job"])["linked"]
    assert linked["place"] == out["place"]
    again = brief(world, g.x, g.y)["look"]["settlement"]
    assert again["id"] == out["place"]
    assert again["plan"]["link"] == seen["plan"]["link"]  # the saved village keeps the plan its dot showed


def test_a_spot_in_a_town_on_the_globe_is_rendered_from_its_plan(world, vtt, monkeypatch):
    from atlas.local import _atlas_dir, brief, climate_of, plan_renderable, render_here
    from atlas.townmap import town_dir
    from graph.world import WorldView
    from vtt_link import client
    from vtt_link.session import collect
    _, lon, lat = _greywater(world)
    spot = (lon + 0.002, lat + 0.001)
    folder = _atlas_dir(WorldView(world.all_documents("main")))
    assert not brief(world, *spot)["look"]["settlement"]["on_globe"]
    monkeypatch.setattr(client, "battlemap_health", lambda: {"ok": True})

    plan = {"type": "FeatureCollection", "properties": {"anchor": [lon, lat]}, "features": [
        {"type": "Feature", "properties": {"layer": "buildings"},
         "geometry": {"type": "Polygon", "coordinates": [[[lon, lat], [lon + 1e-4, lat], [lon, lat + 1e-4], [lon, lat]]]}}]}
    town_dir(folder).mkdir(parents=True, exist_ok=True)
    (town_dir(folder) / "greywater.geojson").write_text(json.dumps(plan), encoding="utf-8")
    sent = {}

    def render_battlemap(plan_, **kw):
        sent.update(plan=plan_, **kw)
        vtt["bm"] = {"id": "bm", "status": "done", "result_asset_id": "map-bm", "input": {"tags": kw["tags"]}}
        return vtt["bm"]

    monkeypatch.setattr(client, "render_battlemap", render_battlemap)
    assert brief(world, *spot)["look"]["settlement"]["on_globe"]
    assert plan_renderable(world, *spot)
    monkeypatch.setattr(client, "battlemap_health", lambda: {"ok": False})
    assert not plan_renderable(world, *spot)  # the worker is down: painted instead

    out = render_here(world, *spot, day=10, name="Market Corner", condition="worn")
    assert out["renderer"] == "plan"
    # the town's own plan (its buildings given kinds the first time: atlas.buildings), then the atlas's
    saved = json.loads((town_dir(folder) / "greywater.geojson").read_text(encoding="utf-8"))
    assert saved["properties"]["building_kinds"] and saved["features"][0]["properties"].get("kind")
    assert sent["plan"]["features"][:len(saved["features"])] == saved["features"]
    assert all(f["properties"]["layer"] in ("roads", "rivers") for f in sent["plan"]["features"][len(saved["features"]):])
    from atlas import tiles
    tile = tiles.snap(*spot)  # centred on the tile the spot is in, rendered with a margin to blend with neighbours
    assert sent["at"] == f"lonlat:{tile[0]},{tile[1]}" and sent["condition"] == "worn"
    assert sent["margin"] == tiles.MARGIN and sent["context"] == []  # nothing made next door yet
    assert sent["climate"] == climate_of(brief(world, *spot)["look"])
    assert "culture" in sent  # the town's culture type (None for an ordinary one)
    assert "people" in sent  # who builds: its holder's building style (None: the worker reads the words)
    # only what the DM wrote picks the condition: the spot's generated brief ("these wilds") is left out
    assert brief(world, *spot)["description"] not in sent["description"]
    assert sent["subtitle"] == "Greywater" and sent["title"] == "Market Corner"
    assert f"lwe:{out['place']}" in sent["tags"]
    linked = collect(world, out["job"])["linked"]
    assert linked["place"] == out["place"]

    # the map lies on the globe exactly where it was rendered (not on its place's point)
    from graph.world import WorldView
    m = next(d for d in WorldView(world.all_documents("main"), 10).of_type("Map") if d["vtt_map_id"] == "map-bm")
    assert (m["anchor_lon"], m["anchor_lat"]) == pytest.approx(tile)
    # a street or two away (~200 m) is another place, so the first map isn't replaced
    other = render_here(world, spot[0], spot[1] + 0.0018, day=10)
    assert other["place"] != out["place"]
    again = render_here(world, tile[0] + 0.0001, tile[1], day=10)  # ~8 m off: the same tile, the same spot again
    assert again["place"] == out["place"]


def test_a_whole_town_is_mapped_in_waves_that_paint_up_to_each_other(world, vtt, monkeypatch):
    """#160: every tile of a town's plan, sent in waves; each map after the first wave is given the maps already
    made next door as its painter's context, and is linked where it belongs."""
    from atlas import batch, tiles
    from atlas.local import _atlas_dir
    from atlas.townmap import town_dir
    from graph.world import WorldView
    from vtt_link import client
    _, lon, lat = _greywater(world)
    folder = _atlas_dir(WorldView(world.all_documents("main")))
    c = tiles.centre(*tiles.tile_of(lon, lat))
    dlon, dlat = 1.2 * tiles.TILE_W / tiles._m_per_deg_lon(c[1]), 1.2 * tiles.TILE_H / tiles.M_PER_DEG_LAT
    ring = [[c[0], c[1]], [c[0] + dlon, c[1]], [c[0] + dlon, c[1] + dlat], [c[0], c[1] + dlat], [c[0], c[1]]]
    town_dir(folder).mkdir(parents=True, exist_ok=True)
    (town_dir(folder) / "greywater.geojson").write_text(json.dumps({
        "type": "FeatureCollection", "properties": {"anchor": [lon, lat]},
        "features": [{"type": "Feature", "properties": {"layer": "districts"},
                      "geometry": {"type": "Polygon", "coordinates": [ring]}}]}), encoding="utf-8")
    monkeypatch.setattr(client, "battlemap_health", lambda: {"ok": True})
    sent = []

    def render_battlemap(plan_, **kw):
        jid = f"bm{len(sent)}"
        sent.append({"at": kw["at"], "context": kw["context"]})
        vtt[jid] = {"id": jid, "status": "done", "result_asset_id": f"map-{jid}", "input": {"tags": kw["tags"]}}
        return vtt[jid]
    monkeypatch.setattr(client, "render_battlemap", render_battlemap)

    p = batch.plan(world, c[0] + 1e-5, c[1] + 1e-5, area="town", redo=True)
    assert p["name"] == "Greywater" and len(p["tiles"]) >= 4 and len(p["waves"]) >= 3  # 1.2 tiles each way: 2 x 2+
    b = batch.Batch(world, p, day=10)
    for _ in range(10):
        r = b.poll()
        if r["status"] != "running":
            break
    assert r["status"] == "done" and len(b.made) == len(p["tiles"]), r
    assert sent[0]["context"] == [] or len(p["waves"][0]) == len(sent)  # the first wave has nothing new next door
    later = sent[len(p["waves"][0]):]
    assert later and all(s["context"] for s in later)  # every later map paints up to maps already made
    made_ids = {f"map-bm{k}" for k in range(len(sent))}
    assert all(cx["map_id"] in made_ids or cx["map_id"].startswith("map-") for s in later for cx in s["context"])
    assert batch.made(world, day=None) >= set(p["tiles"])  # all linked, each at its tile
    again = batch.plan(world, c[0], c[1], area="town")
    assert again["tiles"] == [] and again["existing"] == len(p["tiles"])  # made: left alone next time


def test_a_spot_says_which_town_district_and_building_a_new_place_would_be_in(world):
    from atlas.local import _atlas_dir, spot
    from atlas.townmap import town_dir
    from graph.edit import add
    from graph.world import WorldView
    _, lon, lat = _greywater(world)
    folder = _atlas_dir(WorldView(world.all_documents("main")))
    sq = lambda x, y, d: [[[x, y], [x + d, y], [x + d, y + d], [x, y + d], [x, y]]]  # noqa: E731
    plan = {"type": "FeatureCollection", "properties": {"anchor": [lon, lat], "building_kinds": 3}, "features": [
        {"type": "Feature", "properties": {"layer": "districts", "name": "Lantern Ward"},
         "geometry": {"type": "Polygon", "coordinates": sq(lon - 0.01, lat - 0.01, 0.02)}},
        {"type": "Feature", "properties": {"layer": "buildings", "kind": "tavern"},
         "geometry": {"type": "MultiPolygon", "coordinates": [sq(lon, lat, 1e-4)]}}]}
    town_dir(folder).mkdir(parents=True, exist_ok=True)
    (town_dir(folder) / "greywater.geojson").write_text(json.dumps(plan), encoding="utf-8")
    ward = add(world, "Location", {"name": "Lantern Ward", "location_type": "ward", "parent": "Location/greywater"},
               "main")["id"]

    on = spot(world, lon + 5e-5, lat + 5e-5)
    assert on["settlement"]["id"] == "Location/greywater" and on["building"]["kind"] == "tavern"
    assert on["district"] == {"name": "Lantern Ward", "id": ward}
    assert [p["id"] for p in on["inside"]] == [ward, "Location/greywater"]  # innermost first
    assert on["province"] and on["on_land"] is not None
    assert spot(world, lon + 0.002, lat + 0.002)["building"] is None   # in the ward, between buildings
    far = spot(world, lon + 3, lat + 3)
    assert far["settlement"] is None and far["inside"] == []


def test_a_new_town_and_castle_are_held_drawn_and_built_on_battle_maps(world):
    import json as _json

    from atlas import added, parchment
    from atlas.local import _atlas_dir, spot, strongholds_near
    from atlas.service import plan_slug, place_detail
    from graph.edit import add
    from graph.world import WorldView
    w0 = WorldView(world.all_documents("main"), 10)
    town = w0.get("Location/greywater")
    lon, lat = town["lon"] + 0.6, town["lat"] + 0.4               # open country, away from Greywater
    here = spot(world, lon, lat)
    assert here["settlement"] is None and "coast_km" in here
    holder = here["holder"]["id"] if here["holder"] else "Faction/house-vane"
    out = add(world, "Location", {"name": "Thornwick", "location_type": "village", "lon": lon, "lat": lat,
                                  "controller": holder, "tags": ["port"]}, "main", 10, locals_know=True)
    w = WorldView(world.all_documents("main"), 10)
    doc = w.get(out["id"])
    assert doc["population"] == 300 and w.controller_of(out["id"]) == holder   # a village's people; who holds it
    assert out["known_by"] == 1 and out["id"] in w.known_ids(holder)
    assert place_detail(world, out["id"], "main", 10)["town_plan"]            # a village gets its plan link
    assert spot(world, lon + 0.0005, lat)["settlement"]["id"] == out["id"]    # and a pin there is now in it

    keep = add(world, "Location", {"name": "Old Grey", "location_type": "castle", "lon": lon + 0.05, "lat": lat},
               "main", 10)
    marks = strongholds_near(WorldView(world.all_documents("main"), 10), lon + 0.05, lat)
    assert [m["properties"]["kind"] for m in marks] == ["keep"]               # a castle by its kind, not its name

    folder = _atlas_dir(w)
    assert added.sync(world) >= 2
    drawn = {f["properties"]["name"]: f["properties"] for f in
             _json.loads((folder / "added.geojson").read_text(encoding="utf-8"))["features"]}
    assert drawn["Thornwick"]["kind"] == "village" and drawn["Thornwick"]["port"] and drawn["Old Grey"]["kind"] == "castle"
    slug = plan_slug(w)
    stamp = (folder / "land.geojson").stat().st_mtime + (folder / "added.geojson").stat().st_mtime
    reg = parchment._region(slug, stamp)
    near = lambda c, x: abs(c[0] - x) < 1e-4 and abs(c[1] - lat) < 1e-4  # noqa: E731
    kinds = [k for c, k in reg["villages"] if near(c, lon) or near(c, lon + 0.05)]
    assert sorted(kinds) == ["castle", "village"]
    assert keep["id"]


def test_a_town_founded_whole_in_one_save(world, monkeypatch):
    from fastapi.testclient import TestClient

    import api.routes as routes
    import graph.store as gs
    from graph.world import WorldView
    from main import app
    monkeypatch.setattr(gs, "get_store", lambda: world)
    monkeypatch.setattr(routes, "get_store", lambda: world)
    w0 = WorldView(world.all_documents("main"), 10)
    town = w0.get("Location/greywater")
    party = w0.party["@id"]
    wenna = next(c["@id"] for c in w0.of_type("Character") if c["name"] == "Wenna Tull")
    before = len(world.log("main", 5))
    r = TestClient(app).post("/api/world/found", json={
        "place": {"name": "Kestrel Ford", "location_type": "town", "lon": town["lon"] + 0.7, "lat": town["lat"] - 0.3,
                  "controller": "Faction/house-vane", "description": "A ford town."},
        "ruler": {"name": "Mayor Odo Penk", "role": "mayor"},
        "places": [{"name": "The Merry Goose", "location_type": "tavern"}, {"name": "", "location_type": "temple"},
                   {"name": "Ford Shrine", "location_type": "shrine"}],
        "people": [{"name": "Hild", "role": "innkeeper", "at": 0}, {"name": "Brother Amis", "role": "priest", "at": 1},
                   {"name": "", "role": "smith"}],
        "creatures": [{"name": "Wolves", "srd_ref": "srd:wolf", "count": 3}],
        "move": [wenna], "locals_know": True, "party": "heard", "day": 10})
    assert r.status_code == 200, r.text
    out = r.json()
    w = WorldView(world.all_documents("main"), 10)
    town_id = out["id"]
    from atlas.local import spot
    doc = w.get(town_id)
    prov = spot(world, doc["lon"], doc["lat"])["province"]
    assert doc["population"] == 3000 and doc.get("province") == (prov and prov["id"])  # a town's people; its province
    assert w.controller_of(town_id) == "Faction/house-vane"
    goose, shrine = out["places"]                                                       # the nameless temple left out
    assert w.get(goose)["parent"] == town_id and w.get(shrine)["name"] == "Ford Shrine"
    by = {c["name"]: c for c in w.of_type("Character")}
    assert by["Hild"]["location"] == goose and by["Brother Amis"]["location"] == shrine  # "at" counts named places
    assert by["Mayor Odo Penk"]["faction"] == "Faction/house-vane" and out["ruler"] == by["Mayor Odo Penk"]["@id"]
    assert by["Wenna Tull"]["location"] == town_id and out["moved"] == 1
    wolves = next(m for m in w.of_type("Monster") if m["name"] == "Wolves")
    assert wolves["location"] == town_id and wolves["count"] == 3 and wolves.get("challenge")
    for agent in ("Faction/house-vane", by["Hild"]["@id"], by["Wenna Tull"]["@id"]):
        assert {town_id, goose, shrine} <= w.known_ids(agent)                          # locals and the holder know
    assert town_id in w.known_ids(party)
    log = world.log("main", 5)
    assert log[0]["message"].startswith("[dm] Founded Kestrel Ford (2 places, 4 people and creatures, 1 moved in)")
    assert len(log) >= before


def test_a_town_canon_ends_or_turns_into_a_landmark_leaves_the_parchment(world):
    import json as _json

    from atlas import added, parchment
    from atlas.local import _atlas_dir
    from atlas.service import plan_slug
    from graph.edit import edit
    from graph.ending import end_doc
    from graph.world import WorldView
    w = WorldView(world.all_documents("main"), 10)
    folder, slug = _atlas_dir(w), plan_slug(w)
    burgs = _json.loads((folder / "burgs.geojson").read_text(encoding="utf-8"))["features"]
    towns = [f["properties"]["uid"] for f in burgs
             if f"Location/{f['properties'].get('uid')}" in w.docs and f["properties"]["uid"] != "greywater"]
    ruin, tree, kept = towns[-1], towns[-2], towns[-3]
    end_doc(world, f"Location/{ruin}", "destroyed", "main", 10)
    edit(world, f"Location/{tree}", {"location_type": "landmark"}, "main", 10)
    added.sync(world)
    feats = _json.loads((folder / "added.geojson").read_text(encoding="utf-8"))["features"]
    assert {f["properties"]["uid"] for f in feats if f["properties"].get("gone")} == {ruin, tree}
    stamp = (folder / "land.geojson").stat().st_mtime + (folder / "added.geojson").stat().st_mtime
    drawn = {p.get("uid") for _, p in parchment._region(slug, stamp)["burgs"]}
    assert ruin not in drawn and tree not in drawn and kept in drawn            # the rest are drawn as before
    assert not any(k is None for _, k in parchment._region(slug, stamp)["villages"])  # gone ones aren't villages

    edit(world, f"Location/{tree}", {"location_type": "town"}, "main", 10)        # a town again: drawn again
    added.sync(world)
    feats = _json.loads((folder / "added.geojson").read_text(encoding="utf-8"))["features"]
    assert {f["properties"]["uid"] for f in feats if f["properties"].get("gone")} == {ruin}


def test_who_builds_a_place_follows_its_holder_s_building_style(world):
    from atlas.local import people_of
    from graph.edit import BUILDING_STYLES, edit
    from graph.world import WorldView
    w = WorldView(world.all_documents("main"), 10)
    town = w.get("Location/greywater")
    holder = w.controller_of("Location/greywater") or w.controller_of(town.get("province") or "")
    assert people_of(w, town) is None                                   # no style anywhere: words decide, as before
    with pytest.raises(ValueError):
        edit(world, holder, {"building_style": "elvish"}, "main", 10)
    edit(world, holder, {"building_style": "volcanic_citadel"}, "main", 10)
    w = WorldView(world.all_documents("main"), 10)
    assert people_of(w, None, w.get("Location/greywater")) == "volcanic_citadel"
    edit(world, holder, {"building_style": ""}, "main", 10)               # cleared: back to the words
    assert people_of(WorldView(world.all_documents("main"), 10), town) is None
    assert "volcanic_citadel" in BUILDING_STYLES


def test_the_engine_s_building_styles_are_the_worker_s_peoples():
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    if not (root / "battlemap" / "condition.py").exists():
        pytest.skip("the battle-map worker's code isn't beside the backend here")
    sys.path.insert(0, str(root))
    from battlemap import condition

    from graph.edit import BUILDING_STYLES
    assert set(BUILDING_STYLES) == set(condition.PEOPLES)
