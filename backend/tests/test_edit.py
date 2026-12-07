"""The DM's edits (graph.edit): fields corrected in place, a new holder from a day, and the detail card that shows
what anything is tied to."""
import uuid

import pytest

from atlas.service import place_detail
from config import Settings
from graph.edit import edit, editable
from graph.seed import seed
from graph.store import GraphStore
from graph.world import WorldView

TOWN, DOCKS, VANE, GUILD = "Location/greywater", "Location/greywater-docks", "Faction/house-vane", "Faction/the-ashen-guild"
BARON = "Character/lord-aldric-vane"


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


def test_fields_are_corrected_in_place(store):
    out = edit(store, BARON, {"role": "Lord of the Harbour", "aliases": "the Baron, Old Vane", "level": "7",
                              "location": DOCKS}, "main")
    assert set(out["changed"]) == {"role", "aliases", "level", "location"}
    baron = store.get(BARON)
    assert baron["role"] == "Lord of the Harbour" and baron["aliases"] == ["Old Vane", "the Baron"]
    assert baron["level"] == 7 and baron["location"] == DOCKS
    assert edit(store, BARON, {"role": "Lord of the Harbour"}, "main")["changed"] == []  # nothing new, no commit


def test_bad_edits_are_refused(store):
    with pytest.raises(ValueError):
        edit(store, BARON, {"location": GUILD}, "main")           # a realm isn't a place
    with pytest.raises(ValueError):
        edit(store, BARON, {"name": ""}, "main")
    with pytest.raises(ValueError):
        edit(store, BARON, {"in_world_start": 3}, "main")         # not the DM's to edit here
    with pytest.raises(LookupError):
        edit(store, "Character/nobody", {"role": "x"}, "main")


def test_a_new_holder_ends_the_old_hold_on_that_day(store):
    day = WorldView(store.all_documents("main")).max_day()
    assert WorldView(store.all_documents("main"), day).controller_of(TOWN) == VANE
    out = edit(store, TOWN, {"controller": GUILD}, "main", day)
    assert out["changed"] == ["controller"]
    docs = store.all_documents("main")
    assert WorldView(docs, day).controller_of(TOWN) == GUILD
    assert WorldView(docs, day - 1).controller_of(TOWN) == VANE   # the past keeps its holder
    assert "controller" in editable("Province") and "controller" not in editable("Character")


def test_the_card_shows_ties_and_editable_fields(store):
    card = place_detail(store, GUILD, "main")
    assert card["fields"]["name"] == "The Ashen Guild" and card["editable"]["headquarters"] == "ref:Location"
    labels = {(l["label"], l["id"]) for l in card["links"]}
    assert ("Seat", DOCKS) in labels and ("Holds", TOWN) in labels
    baron = place_detail(store, BARON, "main")
    assert ("At", DOCKS) in {(l["label"], l["id"]) for l in baron["links"]}
    assert place_detail(store, TOWN, "main")["fields"]["controller"] == GUILD


def test_a_district_is_added_and_a_tavern_moved_into_it(store):
    from atlas.travel import coords
    from graph.edit import add
    out = add(store, "Location", {"name": "Silk Row", "location_type": "district", "parent": TOWN,
                                  "description": "Where the money lives."}, "main")
    row = store.get(out["id"])
    assert row["parent"] == TOWN and row["location_type"] == "district" and row["in_world_start"] == out["day"]
    with pytest.raises(ValueError):                               # the same name in the same town is the same place
        add(store, "Location", {"name": "Silk Row", "parent": TOWN}, "main")
    with pytest.raises(ValueError):
        add(store, "Location", {"name": "Nowhere", "parent": GUILD}, "main")  # a realm isn't a place
    w = WorldView(store.all_documents("main"))
    assert coords(w, out["id"]) == coords(w, TOWN)                # it's where its town is
    edit(store, "Location/the-drowned-lantern", {"parent": out["id"]}, "main")
    card = place_detail(store, out["id"], "main")
    assert [p["name"] for p in card["places"]] == ["The Drowned Lantern"]
    assert "Silk Row" in [p["name"] for p in place_detail(store, TOWN, "main")["places"]]
