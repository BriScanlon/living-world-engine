"""Where people, creatures and things are over time (graph.presence): a move keeps where they were as a dated stay,
a past day shows them there, DM edits and forecasts move them, and an earlier move leaves later history alone."""
import uuid

import pytest

from config import Settings
from graph.presence import plan_move, whereabouts
from graph.seed import seed
from graph.store import GraphStore
from graph.world import WorldView

SELA, HAG = "Character/sela-marrow", "Monster/the-blackfen-hag"
DOCKS, MANOR, LANTERN, MARSH = ("Location/greywater-docks", "Location/vane-manor", "Location/the-drowned-lantern",
                                "Location/blackfen-marsh")


def test_moves_keep_where_they_were():
    me = {"@type": "Character", "@id": "Character/x", "uid": "x", "name": "X", "location": "Location/a",
          "in_world_start": 0}
    edges, doc = plan_move(me, [], "Location/b", 5)
    assert doc["location"] == "Location/b"
    assert [(e["place"], e["in_world_start"], e["in_world_end"]) for e in edges] == [("Location/a", 0, 5)]
    # earlier, inside that stay: split it, and where X is now stays as it was
    edges2, doc2 = plan_move(doc, edges, "Location/c", 3)
    assert doc2 is None
    assert sorted((e["place"], e["in_world_start"], e["in_world_end"]) for e in edges2) == \
        [("Location/a", 0, 3), ("Location/c", 3, 5)]
    # the view of each day puts X where it was
    docs = [doc] + [e for e in edges if e["@id"] not in {x["@id"] for x in edges2}] + edges2
    assert [WorldView(docs, d).get("Character/x")["location"] for d in (1, 4, 6)] == \
        ["Location/a", "Location/c", "Location/b"]
    assert WorldView(docs, 1).saved("Character/x")["location"] == "Location/b"
    with pytest.raises(ValueError):
        plan_move({"@type": "Location", "@id": "Location/a"}, [], "Location/b", 1)


@pytest.fixture(scope="module")
def store():
    s = Settings(terminusdb_db=f"lwe_test_{uuid.uuid4().hex[:8]}", mock_llm=True)
    st = GraphStore(s)
    try:
        st.ping()
    except Exception:
        pytest.skip("TerminusDB not reachable")
    seed(st, reset=True)
    yield st
    st._root().delete_database(st.db, team=st.team, force=True)


def test_a_dm_move_is_dated_and_an_earlier_one_keeps_the_present(store):
    from atlas.service import place_detail
    from graph.edit import edit
    w = WorldView(store.all_documents("main"))
    today = w.max_day()
    edit(store, SELA, {"location": MARSH}, "main", today)
    w = WorldView(store.all_documents("main"), today)
    assert w.get(SELA)["location"] == MARSH
    assert WorldView(store.all_documents("main"), today - 1).get(SELA)["location"] == DOCKS   # the day before
    card = place_detail(store, SELA, "main")
    assert [(p["id"], p["to"]) for p in card["whereabouts"]][-2:] == [(DOCKS, today), (MARSH, None)]
    # on an earlier day: she was at the Lantern from then until she left for the marsh; today is unchanged
    edit(store, SELA, {"location": LANTERN}, "main", today - 3)
    docs = store.all_documents("main")
    assert WorldView(docs, today - 2).get(SELA)["location"] == LANTERN
    assert WorldView(docs, today - 4).get(SELA)["location"] == DOCKS
    assert WorldView(docs, today).get(SELA)["location"] == MARSH
    # another field edited on a past day doesn't drag her back there
    edit(store, SELA, {"role": "Guildmistress, in hiding"}, "main", today - 2)
    assert WorldView(store.all_documents("main"), today).get(SELA)["location"] == MARSH
    assert [p["name"] for p in whereabouts(WorldView(store.all_documents("main")), SELA)][-3:] == \
        ["Greywater Docks", "The Drowned Lantern", "Blackfen Marsh"]


def test_a_forecast_event_takes_its_actors_there_and_moves_others(store):
    from simulation.models import Move, WorldEventDraft
    from simulation.mutations import Mutator
    w = WorldView(store.all_documents("main"))
    day = w.max_day() + 1
    wenna = "Character/wenna-tull"
    m = Mutator(WorldView(store.all_documents("main"), day), "test", 1)
    rep = m.apply_event(WorldEventDraft(title="Wenna hunts the hag", summary="She goes into the marsh.", day=day,
                                        actor_ids=[wenna], target_ids=[HAG], location_id=MARSH,
                                        moves=[Move(who_id=HAG, to_id=MANOR)]), 0, caused_by_ok=set())
    assert {(x["who"], x["to"]) for x in rep["moves"]} == {(wenna, MARSH), (HAG, MANOR)}
    # acting in her own town is no move
    rep2 = m.apply_event(WorldEventDraft(title="Callum preaches", summary=".", day=day, actor_ids=["Character/brother-callum-ashby"],
                                         location_id=DOCKS), 1, caused_by_ok=set())
    assert rep2["moves"] == []
    store.upsert(m.docs(), "main", "[forecast] test moves")
    docs = store.all_documents("main")
    assert WorldView(docs, day).get(wenna)["location"] == MARSH
    assert WorldView(docs, day - 1).get(wenna)["location"] == LANTERN
    assert WorldView(docs, day).get(HAG)["location"] == MANOR


def test_the_briefing_says_who_went_where(store):
    from graph.briefing import build_briefing
    from graph.presence import move
    store.create_branch("forecast--moves", "main")
    w = WorldView(store.all_documents("forecast--moves"))
    store.upsert(move(w, "Character/captain-hollis-brand", MARSH), "forecast--moves", "[forecast] Hollis rides out")
    b = build_briefing(store, "main", "forecast/moves")
    moved = {m["id"]: m for m in b["shifts"]["moves"]}
    hollis = moved["Character/captain-hollis-brand"]
    assert hollis["from"]["id"] == DOCKS and hollis["to"]["id"] == MARSH and hollis["day"] == w.max_day()
    assert len(moved) == 1
