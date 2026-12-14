"""Companies (graph.companies): bands that move together. A march follows the roads at the company's pace, the view of
a day puts it on the road part way, its people go with it, it counts in battle where it is, and it shows on the map."""
import json
import os
import uuid

import pytest

from graph.world import WorldView

GUILD, SELA, HOLLIS = "Faction/the-ashen-guild", "Character/sela-marrow", "Character/captain-hollis-brand"
DOCKS = "Location/greywater-docks"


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
    import_world(st, p, slug="companies-test")
    yield st
    st._root().delete_database(st.db, team=st.team, force=True)
    os.environ.pop("ATLAS_DIR", None)
    get_settings.cache_clear()


def _far_town(w, home):
    """The nearest imported town at least three days' march away."""
    from atlas.travel import for_world
    t = for_world(w)
    towns = [l for l in w.of_type("Location") if l.get("source_session", "").startswith("import/")
             and l.get("location_type") in ("town", "city", "capital")]
    far = [(t.days(home, l["@id"], "army"), l["@id"]) for l in towns]
    return min(x for x in far if x[0] >= 3)[1]


def _lances(w):
    return next(c["@id"] for c in w.all.values() if c["@type"] == "Company" and c["name"] == "The Grey Lances")


def test_a_company_marches_and_is_on_the_road_part_way(world):
    from atlas.service import atlas_state, place_detail
    from graph.codex import codex
    from graph.companies import march
    from graph.edit import add
    today = WorldView(world.all_documents("main")).max_day()
    made = add(world, "Company", {"name": "The Grey Lances", "company_kind": "army", "faction": GUILD,
                                  "leader": SELA, "troops": 200, "location": DOCKS}, "main", today,
               locals_know=True, members=[HOLLIS])
    lances = made["id"]
    w = WorldView(world.all_documents("main"), today)
    assert w.get(SELA)["company"] == lances and w.get(HOLLIS)["company"] == lances  # the leader is one of it
    to = _far_town(w, DOCKS)
    go = today + 2
    out = march(world, lances, to, "main", go)
    assert out["pace"] == "army" and out["days"] >= 3 and out["arrives"] == go + out["days"]
    docs = world.all_documents("main")
    assert WorldView(docs).max_day() == go  # a march due to arrive later doesn't move "now"
    mid = go + out["days"] // 2
    on = WorldView(docs, mid).get(lances)
    assert "location" not in on and on["on_road"]["to"] == to and on["on_road"]["arrives"] == out["arrives"]
    start = WorldView(docs, go).get(lances)["on_road"]
    assert (on["on_road"]["lon"], on["on_road"]["lat"]) != (start["lon"], start["lat"])  # it has got somewhere
    assert WorldView(docs, go - 1).get(lances)["location"] == DOCKS               # before it set out
    assert WorldView(docs, out["arrives"]).get(lances)["location"] == to           # arrived
    assert WorldView(docs, mid).get(SELA)["on_road"]["to"] == to                  # its people with it
    # the map draws it on the road with the way ahead, the card says where it's bound, the codex lists it
    st = atlas_state(world, "main", mid)
    pt = next(f for f in st["companies"]["features"] if f["properties"]["id"] == lances)
    assert pt["properties"]["marching"] and pt["geometry"]["coordinates"] == [on["on_road"]["lon"], on["on_road"]["lat"]]
    assert {f["properties"]["part"] for f in st["marches"]["features"]} >= {"ahead"}
    card = place_detail(world, lances, "main", mid)
    assert card["on_road"]["to"]["id"] == to and card["strength"]["strength"] > 0
    row = next(r for r in codex(WorldView(docs, mid), "companies") if r["id"] == lances)
    assert row["troops"] == 200 and row["members"] == 2 and row["bound_for"]["id"] == to
    # turned about on the road: back home from where it had got to
    back = march(world, lances, DOCKS, "main", mid)
    docs = world.all_documents("main")
    assert WorldView(docs, mid).get(lances)["on_road"]["to"] == DOCKS
    assert WorldView(docs, back["arrives"]).get(lances)["location"] == DOCKS
    assert back["days"] < out["days"] + 1


def test_a_company_counts_where_it_is_and_not_on_the_road(world):
    from simulation.strength import Forces
    w = WorldView(world.all_documents("main"))
    lances = _lances(w)
    day = max(j["in_world_end"] for j in w.all.values() if j["@type"] == "JourneyEdge" and j["who"] == lances)  # home
    here = WorldView(world.all_documents("main"), day)
    f = Forces(here)
    units = f.side(GUILD, DOCKS)
    assert any(u["id"] == lances and u["count"] == 200 for u in units)  # home again: the faction musters it
    on_road = WorldView(world.all_documents("main"), day - 1)
    assert not any(u["id"] == lances for u in Forces(on_road).side(GUILD, DOCKS))


def test_ending_a_company_stops_it_and_frees_its_people(world):
    from graph.companies import march
    from graph.ending import end_doc
    w = WorldView(world.all_documents("main"))
    lances = _lances(w)
    day = max(j["in_world_end"] for j in w.all.values() if j["@type"] == "JourneyEdge" and j["who"] == lances)
    march(world, lances, _far_town(w, DOCKS), "main", day)
    end_doc(world, lances, "disbanded", "main", day + 1)
    docs = world.all_documents("main")
    w2 = WorldView(docs, day + 1)
    assert not w2.get(lances) and "company" not in w2.get(HOLLIS)
    assert not [j for j in w2.of_type("JourneyEdge") if j["who"] == lances]
    with pytest.raises(ValueError):
        march(world, SELA, "Character/wenna-tull", "main")  # a march goes to a place
