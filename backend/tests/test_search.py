"""The atlas's search box (atlas.search): things found by name or another name, best first, with where they are."""
import uuid

import pytest

from atlas.search import search
from config import Settings
from graph.seed import seed
from graph.store import GraphStore
from graph.world import WorldView


@pytest.fixture(scope="module")
def world():
    s = Settings(terminusdb_db=f"lwe_test_{uuid.uuid4().hex[:8]}", mock_llm=True)
    st = GraphStore(s)
    try:
        st.ping()
    except Exception:
        pytest.skip("TerminusDB not reachable")
    seed(st, reset=True)
    yield WorldView(st.all_documents("main"))
    st._root().delete_database(st.db, team=st.team, force=True)


def test_the_best_match_comes_first(world):
    hits = search(world, "greywater")
    assert hits[0]["id"] == "Location/greywater" and hits[0]["kind"] == "town"
    assert set(hits[0]) == {"id", "name", "type", "kind", "where", "lon", "lat"}  # lon/lat once on an atlas
    assert any(h["id"] == "Location/greywater-docks" for h in hits)  # starts with it: after the whole name


def test_words_and_other_names_match(world):
    ids = [h["id"] for h in search(world, "vane")]
    assert {"Character/lord-aldric-vane", "Location/vane-manor"} <= set(ids)
    assert search(world, "the baron")[0]["id"] == "Character/lord-aldric-vane"  # one of his other names


def test_short_or_unknown_finds_nothing(world):
    assert search(world, "g") == [] and search(world, "zzzz-nowhere") == []
    assert len(search(world, "a", limit=3)) == 0
    assert len(search(world, "an", limit=3)) <= 3


def test_creatures_and_things_are_found_where_they_are(world):
    hag = search(world, "hag")[0]
    assert hag["id"] == "Monster/the-blackfen-hag" and hag["kind"] == "creature" and hag["where"] == "Blackfen Marsh"
    seal = search(world, "customs seal")[0]
    assert seal["type"] == "Item" and seal["kind"] == "seal" and seal["where"] == "Greywater Docks"
    sela = search(world, "sela")[0]
    assert sela["where"] == world.name(world.get("Character/sela-marrow")["location"])


def test_the_party_finds_only_places_it_knows(world):
    from atlas import party
    pv = party.view(world)
    hits = search(world, "gr", view="party") + search(world, "black", view="party") + search(world, "vane", view="party")
    assert hits and all(h["type"] == "Location" and pv.place_state(h["id"]) for h in hits)
    unknown = [l for l in world.of_type("Location") if not pv.place_state(l["@id"])]
    if unknown:  # something in the fog stays hidden
        assert not any(h["id"] == unknown[0]["@id"] for h in search(world, unknown[0]["name"], view="party"))
