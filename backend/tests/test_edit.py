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


def test_a_place_at_its_own_spot_that_the_locals_know_of(store):
    from atlas.travel import coords
    from graph.edit import add
    out = add(store, "Location", {"name": "The Gilded Gull", "location_type": "tavern", "parent": TOWN,
                                  "lon": "12.3456789", "lat": -4.5}, "main", locals_know=True)
    w = WorldView(store.all_documents("main"))
    assert coords(w, out["id"]) == (12.345679, -4.5)                # its own spot, not its town's
    knowers = {e["agent_id"] for e in w.of_type("EpistemicEdge") if e["fact_or_event_id"] == out["id"]}
    assert BARON in knowers and VANE in knowers and out["known_by"] == len(knowers)  # at the docks, holds the town
    with pytest.raises(ValueError):
        add(store, "Location", {"name": "Half a spot", "lon": 1.0}, "main")
    with pytest.raises(ValueError):
        add(store, "Location", {"name": "Off the globe", "lon": 1.0, "lat": 95}, "main")
    # the same name at another spot is another place; with no parent nobody knows of it
    a = add(store, "Location", {"name": "Lone Shrine", "lon": 1.0, "lat": 2.0}, "main", locals_know=True)
    b_ = add(store, "Location", {"name": "Lone Shrine", "lon": 3.0, "lat": 2.0}, "main")
    assert a["id"] != b_["id"] and a["known_by"] == 0
    edit(store, a["id"], {"lon": 1.5, "lat": 2.5}, "main")         # moved on the map
    assert store.get(a["id"])["lon"] == 1.5


def test_people_creatures_and_things_are_put_in_a_place(store):
    from graph.edit import add
    from srd import catalogue
    lantern = "Location/the-drowned-lantern"
    gob = add(store, "Monster", {"name": "Goblin Warrior", "srd_ref": "srd:goblin-warrior", "count": 4,
                                 "location": lantern}, "main")
    assert store.get(gob["id"])["challenge"] == "1/4"           # the challenge rating comes from the catalogue
    with pytest.raises(ValueError):
        add(store, "Monster", {"name": "Snark", "srd_ref": "srd:no-such-thing", "location": lantern}, "main")
    bag = add(store, "Item", {"name": "Bag of Beans", "srd_ref": "srd:bag-of-beans", "location": lantern}, "main")
    mara = add(store, "Character", {"name": "Mara Quill", "role": "barmaid", "species": "Halfling",
                                    "location": lantern}, "main")
    card = place_detail(store, lantern, "main")
    assert {"id": gob["id"], "count": 4, "here": True}.items() <= next(m for m in card["monsters"] if m["id"] == gob["id"]).items()
    assert [i["id"] for i in card["items"]] == [bag["id"]] and card["items"][0]["here"]
    assert mara["id"] in [p["id"] for p in card["people"]]
    # someone already in the world is moved here: their card's place changes, the town's card still counts them
    edit(store, "Character/wenna-tull", {"location": lantern}, "main")
    assert "Character/wenna-tull" in [p["id"] for p in place_detail(store, lantern, "main")["people"]]
    around = place_detail(store, store.get(lantern).get("parent") or TOWN, "main")  # the place the tavern is in
    assert not next(p for p in around["people"] if p["id"] == mara["id"])["here"]  # inside it, not at it
    hits = catalogue.search("goblin", "monster")
    assert hits[0]["name"].lower().startswith("goblin") and hits[0]["cr"] and not hits[0]["homebrew"]
