"""The DM ends things (graph.ending): deaths, departures, disbanded factions, destroyed places; undone like an edit."""
import uuid

import pytest

from atlas.service import place_detail
from config import Settings
from graph.ending import end_doc
from graph.seed import seed
from graph.store import GraphStore
from graph.world import WorldView

BARON, SELA, HOLLIS = "Character/lord-aldric-vane", "Character/sela-marrow", "Character/captain-hollis-brand"
GUILD, VANE, TOWN, DOCKS = "Faction/the-ashen-guild", "Faction/house-vane", "Location/greywater", "Location/greywater-docks"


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


def world(store, day=None):
    docs = store.all_documents("main")
    return WorldView(docs, day if day is not None else WorldView(docs).max_day())


def test_a_death_ends_the_person_and_their_ties_and_is_recorded(store):
    w0 = world(store)
    day = w0.max_day()
    assert w0.desires_of(SELA) and any(e["to_id"] == SELA for e in w0.of_type("RelationshipEdge"))
    assert "died" in place_detail(store, SELA, branch="main")["endings"]
    out = end_doc(store, SELA, "died", note="Knifed on the docks.")
    w = world(store)
    assert not w.get(SELA) and world(store, day - 1).get(SELA)          # gone from the day, there before
    assert not w.desires_of(SELA) and not any(SELA in (e["from_id"], e["to_id"]) for e in w.of_type("RelationshipEdge"))
    assert not [g for g in w.of_type("Goal") if g.get("owner") == SELA]
    ev = w.get(out["event"])
    assert ev["summary"] == "Sela Marrow died. Knifed on the docks." and ev["in_world_start"] == day
    assert store.log("main", 1)[0]["message"] == "[dm] Edited Sela Marrow: died"
    with pytest.raises(ValueError):
        end_doc(store, SELA, "died")                                     # already gone


def test_an_ending_is_undone_like_an_edit(store):
    out = end_doc(store, BARON, "left", record=False)
    assert not world(store).get(BARON)
    store.revert(out["commit"], "main", message="[dm] Undid: Edited Lord Aldric Vane: left")
    assert world(store).get(BARON)


def test_a_disbanded_faction_lets_its_members_go_and_its_holdings(store):
    members = [c["@id"] for c in world(store).members_of(VANE)]
    assert members
    end_doc(store, VANE, "disbanded")
    w = world(store)
    assert not w.get(VANE) and all(not w.get(m).get("faction") for m in members if w.get(m))
    assert not w.controls_of(VANE)


def test_a_destroyed_place_takes_its_buildings_and_moves_people_out(store):
    w = world(store)
    inside = [l["@id"] for l in w.of_type("Location") if l.get("parent") == DOCKS]
    here = [c["@id"] for c in w.of_type("Character", "Monster", "Item") if c.get("location") == DOCKS]
    out = end_doc(store, DOCKS, "destroyed")
    w = world(store)
    assert not w.get(DOCKS) and all(not w.get(i) for i in inside)
    assert set(out["ended"]) == {DOCKS, *inside}
    assert all(w.get(i)["location"] == TOWN for i in here)               # out to the town it was part of
    with pytest.raises(ValueError):
        end_doc(store, TOWN, "slain")                                    # not how a place ends
