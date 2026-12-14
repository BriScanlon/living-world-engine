"""Dungeons: layouts that hang together, rooms stocked to the party, the world docs, and maps for the VTT."""
import json
import uuid

import pytest
from shapely.geometry import Polygon

from dungeon.kinds import BOSS, ENTRANCE, KINDS, STAIRS_DOWN, STAIRS_UP, TREASURE, XP_BUDGET
from dungeon.layout import make
from dungeon.maps import level_document
from dungeon.stock import _mult, stock


def _reach(lv, secret=True):
    g = {r["id"]: set() for r in lv["rooms"]}
    for w in lv["ways"]:
        if secret or not w["secret"]:
            g[w["a"]].add(w["b"])
            g[w["b"]].add(w["a"])
    start = lv["rooms"][0]["id"]
    seen, todo = {start}, [start]
    while todo:
        for o in g[todo.pop()]:
            if o not in seen:
                seen.add(o)
                todo.append(o)
    return seen


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_levels_hang_together_and_line_up(kind):
    levels = make("t1", kind, 3, 8)
    assert json.dumps(levels) == json.dumps(make("t1", kind, 3, 8))  # the same seed, the same dungeon
    for lv in levels:
        ids = {r["id"] for r in lv["rooms"]}
        assert _reach(lv) == ids                                        # every room can be reached
        hidden = {r["id"] for r in lv["rooms"] if r["hidden"]}
        assert _reach(lv, secret=False) == ids - hidden                 # but hidden ones only by a secret way
        polys = [Polygon(r["pts"]) for r in lv["rooms"]]
        assert all(a.distance(b) >= 2.9 for i, a in enumerate(polys) for b in polys[i + 1:])  # rooms apart
        roles = [r["role"] for r in lv["rooms"]]
        assert roles[0] == (ENTRANCE if lv["index"] == 0 else STAIRS_UP)
    assert BOSS in [r["role"] for r in levels[-1]["rooms"]]
    assert TREASURE in [r["role"] for r in levels[-1]["rooms"]]
    for a, b in zip(levels, levels[1:]):                                 # stairs down sit over the stairs up
        down = next(r for r in a["rooms"] if r["id"] == a["stairs"]["down"])
        up = next(r for r in b["rooms"] if r["id"] == b["stairs"]["up"])
        assert down["role"] == STAIRS_DOWN
        assert abs(down["cx"] - up["cx"]) < 3 and abs(down["cy"] - up["cy"]) < 3


def test_rooms_are_stocked_to_the_party():
    levels = make("t2", "warren", 2, 9)
    stock("t2", "warren", levels, party_level=2, party_size=4)
    hard = XP_BUDGET[2][2] * 4
    for lv in levels:
        for r in lv["rooms"]:
            if r["role"] in (BOSS,):
                assert r["monsters"] and r["treasure"]
                continue
            n = sum(m["count"] for m in r["monsters"])
            xp = sum(m["xp"] * m["count"] for m in r["monsters"]) * _mult(n) if n else 0
            assert xp <= hard or n == 1, (r["role"], r["monsters"])  # never over a hard fight (one cheapest aside)
    treasure = next(r for r in levels[-1]["rooms"] if r["role"] == TREASURE)
    assert treasure["treasure"]["gp"] > 0 and treasure["treasure"]["items"]
    assert treasure["treasure"]["items"][0]["rarity"] in ("Common", "Uncommon")  # tier 1


def test_the_table_copy_keeps_the_secrets_in_dm_layers():
    levels = make("t3", "crypt", 1, 10)
    stock("t3", "crypt", levels)
    plan = {"kind": "crypt", "name": "The Crypt", "seed": "t3", "levels": levels}
    doc = level_document(plan, levels[0])
    layers = {l["id"]: l for l in doc["layers"]}
    assert layers["key"]["dm_only"] and layers["dm"]["dm_only"] and layers["secret"]["dm_only"]
    public = [l for l in doc["layers"] if not l.get("dm_only")]
    assert not any(i.get("asset") == "decal.trap" for l in public for i in l["items"] if isinstance(i, dict))
    secret_ways = sum(1 for w in levels[0]["ways"] if w["secret"])
    if secret_ways:  # their doors on ordinary rooms are secret doors (drawn as wall for the table)
        assert any(d["kind"] == "secret" for room in layers["rooms"]["items"] for d in room["doors"])
    assert {i["asset"] for i in layers["dressing"]["items"]} >= {"stairs.down"} or len(levels) == 1
    try:  # the VTT's own model accepts it, when the VTT's code is beside us
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "vtt" / "backend"))
        from app.studio.document import Document
    except Exception:  # noqa: BLE001
        return
    Document.model_validate(doc)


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
    import_world(st, p, slug="dungeon-test")
    yield st
    st._root().delete_database(st.db, team=st.team, force=True)
    os.environ.pop("ATLAS_DIR", None)
    get_settings.cache_clear()


@pytest.fixture
def app_client(world, monkeypatch):
    from fastapi.testclient import TestClient

    import api.routes as routes
    import graph.store as gs
    from main import app
    monkeypatch.setattr(gs, "get_store", lambda: world)
    monkeypatch.setattr(routes, "get_store", lambda: world)
    return TestClient(app)


def test_a_dungeon_is_made_in_the_world_and_drawn_for_the_vtt(world, app_client, monkeypatch):
    from graph.world import WorldView
    from vtt_link import client
    w0 = WorldView(world.all_documents("main"), 10)
    g = w0.get("Location/greywater")
    lon, lat = g["lon"] + 0.12, g["lat"] + 0.05
    sug = app_client.get("/api/dungeons/suggest", params={"lon": lon, "lat": lat}).json()
    assert sug["town"] == "Greywater" and len(sug["kinds"]) == len(KINDS)
    assert all(k["name"] and k["hooks"] and k["denizens"] for k in sug["kinds"])
    hag = next(m for m in w0.of_type("Monster") if "Hag" in m["name"])
    spec = {"lon": lon, "lat": lat, "kind": "lair", "levels": 2, "rooms": 6, "seed": "s", "to_vtt": False,
            "lair_of": hag["@id"], "story": "The hag's hidden larder."}
    preview = app_client.post("/api/dungeons/plan", json=spec).json()
    n = preview["rooms"]
    assert n >= 10 and preview["name"]
    r = app_client.post("/api/dungeons", json=spec)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["name"] == preview["name"] and out["rooms"] == n        # the preview is what was saved
    w = WorldView(world.all_documents("main"))
    d = w.get(out["id"])
    assert d["location_type"] == "dungeon" and "The hag's hidden larder." in d["description"]
    rooms = [l for l in w.of_type("Location") if l.get("parent") == out["id"]]
    assert len(rooms) == n and all(l["location_type"] == "room" for l in rooms)
    master = next(l for l in rooms if "master" in l["name"])
    assert w.get(hag["@id"])["location"] == master["@id"]               # the hag rules from her own room
    plan = app_client.get(f"/api/dungeons/{out['id'].split('/')[1]}").json()
    made = {m["@id"]: m for m in w.of_type("Monster") if m.get("location") in {l["@id"] for l in rooms}}
    planned = sum(1 for lv in plan["levels"] for rr in lv["rooms"] for _ in rr["monsters"])
    assert len(made) == planned + 1                                     # every group, and the hag
    assert all(m.get("srd_ref") for i, m in made.items() if i != hag["@id"])
    things = [i for i in w.of_type("Item") if i.get("location") in {l["@id"] for l in rooms}]
    assert any(i["name"] == "Coins" for i in things) and any(i.get("rarity") for i in things)
    known = {e["agent_id"] for e in w.of_type("EpistemicEdge") if e["fact_or_event_id"] == out["id"]}
    assert known                                                        # Greywater's people know the way in
    assert not any(e["fact_or_event_id"] in {l["@id"] for l in rooms} for e in w.of_type("EpistemicEdge"))

    calls = {"docs": [], "tokens": {}, "pushed": []}
    monkeypatch.setattr(client, "configured", lambda: True)
    monkeypatch.setattr(client, "studio_create", lambda doc: calls["docs"].append(doc) or {"id": f"s{len(calls['docs'])}"})
    monkeypatch.setattr(client, "studio_put", lambda sid, doc: {"id": sid})
    monkeypatch.setattr(client, "studio_export", lambda sid, push=False: {"asset": {"id": f"map-{sid}"}})
    monkeypatch.setattr(client, "set_map_tokens", lambda mid, t: calls["tokens"].__setitem__(mid, t) or len(t))
    monkeypatch.setattr(client, "push_map", lambda mid: calls["pushed"].append(mid))
    from dungeon.service import to_vtt
    got = to_vtt(world, out["id"], push=0)
    assert [m["asset_id"] for m in got["maps"]] == ["map-s1", "map-s2"] and calls["pushed"] == ["map-s1"]
    tokens = [t for ts in calls["tokens"].values() for t in ts]
    count = sum(m["count"] for lv in plan["levels"] for rr in lv["rooms"] for m in rr["monsters"])
    assert len(tokens) == count + 1 and all(t["hidden"] for t in tokens)
    assert all(0 <= t["x"] <= 1 and 0 <= t["y"] <= 1 for t in tokens)
    r = app_client.post(f"/api/dungeons/{out['id'].split('/')[1]}/table", json={"level": 1})
    assert r.status_code == 200 and calls["pushed"][-1] == "map-s2"
    to_vtt(world, out["id"])                                            # drawn again: the same documents updated
    assert len(calls["docs"]) == 2
