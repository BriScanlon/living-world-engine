"""Dungeons across a world (dungeon.placing): spots on land apart from towns and each other, kinds and flavours that
suit the land, a lost civilisation's ruins, legendary lairs far from the party, all in one commit."""
import json
import os
import uuid

import pytest

from graph.world import WorldView


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    from atlas.sample_world import generate
    from config import Settings, get_settings
    from graph.seed import seed
    from graph.store import GraphStore

    atlas_dir = tmp_path_factory.mktemp("atlas")
    os.environ["ATLAS_DIR"] = str(atlas_dir)
    get_settings.cache_clear()
    st = GraphStore(Settings(terminusdb_db=f"lwe_test_{uuid.uuid4().hex[:8]}", atlas_dir=str(atlas_dir), mock_llm=True))
    try:
        st.ping()
    except Exception:
        pytest.skip("TerminusDB not reachable")
    seed(st, reset=True)
    from atlas.service import import_world
    p = atlas_dir / "w.json"
    p.write_text(json.dumps(generate(3)), encoding="utf-8")
    import_world(st, p, slug="world-dungeons-test")
    yield st
    st._root().delete_database(st.db, team=st.team, force=True)
    os.environ.pop("ATLAS_DIR", None)
    get_settings.cache_clear()


def test_a_preview_is_what_gets_made_in_one_commit(world):
    import time
    from atlas.travel import coords, haversine_km
    from dungeon import placing
    from dungeon.kinds import KINDS
    from dungeon.service import load
    t = time.time()
    pv = placing.place(world, count="many", legendary=2, lost="the Elder Kin", preview=True)
    took = time.time() - t
    specs = pv["dungeons"]
    assert len(specs) >= 4 and pv["lost"] == "the Elder Kin"
    assert [s["kind"] for s in specs[:2]] == ["dragon", "vault"] and all(s["legendary"] for s in specs[:2])
    assert not any(KINDS[s["kind"]].get("legendary") for s in specs[2:])
    assert len({s["name"] for s in specs}) == len(specs)
    for a in specs:
        for b in specs:
            if a is not b:
                assert haversine_km((a["lon"], a["lat"]), (b["lon"], b["lat"])) >= placing.MIN_APART_KM
    assert all(s["makers_name"] == "the Elder Kin" for s in specs if s["maker"] == "lost")
    head = world.log("main")[0]["commit"]
    made = placing.place(world, count="many", legendary=2, lost="the Elder Kin", seed=pv["seed"], preview=False)
    log = world.log("main")
    assert log[1]["commit"] == head and log[0]["message"].startswith(f"[dm] Placed {len(specs)} dungeons")
    assert [m["name"] for m in made["made"]] == [s["name"] for s in specs]  # the preview is what was made
    w = WorldView(world.all_documents("main"))
    for m in made["made"]:
        d = w.get(m["id"])
        assert d["location_type"] == "dungeon" and {"dungeon", m["kind"]} <= set(d["tags"])
        assert coords(w, m["id"]) and load(world, m["id"])["name"] == m["name"]
        assert any(e.get("location") == m["id"] and e["name"].endswith(" is made") for e in w.of_type("Event"))
    legend = made["made"][0]["id"]
    realms = [f["@id"] for f in w.of_type("Faction") if not f.get("is_party")]
    assert all(legend in w.known_ids(f) for f in realms)  # a legend every realm has heard
    # a second call keeps away from the first ones
    again = placing.place(world, count="few", legendary=0, preview=True)["dungeons"]
    for a in again:
        for m in made["dungeons"]:
            assert haversine_km((a["lon"], a["lat"]), (m["lon"], m["lat"])) >= placing.MIN_APART_KM
    print(f"preview of {len(specs)} took {took:.1f}s")
