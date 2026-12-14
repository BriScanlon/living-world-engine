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
    from atlas.travel import coords
    w = WorldView(store.all_documents("main"))
    assert baron["at"] == (list(coords(w, BARON)) if coords(w, BARON) else None)  # where the map flies to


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


def test_ties_and_knowledge_change_from_a_day_and_keep_the_past(store):
    from graph.ties import end_tie, set_knows, set_tie
    sela, brand = "Character/sela-marrow", "Character/captain-hollis-brand"
    day = WorldView(store.all_documents("main")).max_day()
    before = [e for e in WorldView(store.all_documents("main"), day).of_type("RelationshipEdge")
              if e["from_id"] == sela and e["to_id"] == brand]
    set_tie(store, sela, brand, -70, "Enemy", "main", day, both=True)
    w = WorldView(store.all_documents("main"), day)
    now = {(e["from_id"], e["to_id"]): e for e in w.of_type("RelationshipEdge") if {e["from_id"], e["to_id"]} == {sela, brand}}
    assert now[(sela, brand)]["trust_score"] == -70 and now[(sela, brand)]["label"] == "enemy"
    assert now[(brand, sela)]["trust_score"] == -70 and len(now) == 2
    if before and (before[0].get("in_world_start") or 0) < day:   # the day before keeps the old feeling
        old = WorldView(store.all_documents("main"), day - 1)
        assert any(e["trust_score"] == before[0]["trust_score"] for e in old.of_type("RelationshipEdge")
                   if e["from_id"] == sela and e["to_id"] == brand)
    assert not set_tie(store, sela, brand, -70, "enemy", "main", day)["changed"]   # already so: no save
    with pytest.raises(ValueError):
        set_tie(store, sela, TOWN, 10, "friend", "main", day)                     # a town has no feelings
    end_tie(store, sela, brand, "main", day)
    w = WorldView(store.all_documents("main"), day)
    assert not [e for e in w.of_type("RelationshipEdge") if e["from_id"] == sela and e["to_id"] == brand]

    set_knows(store, sela, "Location/vane-manor", "BELIEVES", "main", day)
    card = place_detail(store, sela, "main", day)
    assert {"id": "Location/vane-manor", "name": "Vane Manor", "type": "Location", "kind": "BELIEVES"} in card["knows"]
    assert sela in [k["id"] for k in place_detail(store, "Location/vane-manor", "main", day)["known_by"]]
    set_knows(store, sela, "Location/vane-manor", None, "main", day)
    assert "Location/vane-manor" not in [k["id"] for k in place_detail(store, sela, "main", day)["knows"]]
    with pytest.raises(ValueError):
        set_knows(store, TOWN, sela, "KNOWS", "main", day)                        # a town knows nothing


def test_a_tie_set_through_the_route_is_undone_like_any_edit(store, monkeypatch):
    from fastapi.testclient import TestClient

    import api.routes as routes
    import graph.store as gs
    from main import app
    monkeypatch.setattr(gs, "get_store", lambda: store)
    monkeypatch.setattr(routes, "get_store", lambda: store)
    c = TestClient(app)
    callum, wenna = "Character/brother-callum-ashby", "Character/wenna-tull"
    r = c.post("/api/world/tie", json={"a": callum, "b": wenna, "trust": 55, "label": "friend"})
    assert r.status_code == 200 and r.json()["changed"]
    assert c.post("/api/world/tie", json={"a": callum, "b": TOWN, "trust": 5}).status_code == 400
    assert c.post("/api/world/knows", json={"agent": callum, "fact": DOCKS, "kind": "MAYBE"}).status_code == 422
    assert c.post("/api/world/knows", json={"agent": callum, "fact": DOCKS, "kind": None}).status_code == 200
    card = place_detail(store, callum, "main")
    assert ("out", wenna, 55) in {(x["way"], x["id"], x["trust"]) for x in card["relationships"]}
    assert card["last_edit"]["fields"] == "feelings for Wenna Tull"
    assert c.post("/api/world/undo-edit", json={"commit": card["last_edit"]["commit"]}).status_code == 200
    assert wenna not in {x["id"] for x in place_detail(store, callum, "main")["relationships"] if x["way"] == "out"} \
        or all(x["trust"] != 55 for x in place_detail(store, callum, "main")["relationships"] if x["id"] == wenna)
