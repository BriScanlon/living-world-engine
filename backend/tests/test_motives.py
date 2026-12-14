"""The DM's say over motives (graph.motives): wants, needs and fears from a day, goals with clocks, and the card."""
import uuid

import pytest

from atlas.service import place_detail
from config import Settings
from graph.motives import end_desire, end_goal, set_desire, set_goal
from graph.seed import seed
from graph.store import GraphStore
from graph.world import WorldView

BARON, SELA, HOLLIS = "Character/lord-aldric-vane", "Character/sela-marrow", "Character/captain-hollis-brand"
GUILD, DOCKS = "Faction/the-ashen-guild", "Location/greywater-docks"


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


def fears(w, who, target):
    return [e for e in w.desires_of(who) if e["kind"] == "FEARS" and e.get("target_id") == target]


def test_a_fear_from_a_day_is_known_and_kept_in_the_past(store):
    day = world(store).max_day()
    out = set_desire(store, HOLLIS, "FEARS", target=SELA, text="her knives", priority=0.7)
    assert out["changed"] and out["day"] == day
    w = world(store)
    assert fears(w, HOLLIS, SELA)[0]["priority"] == 0.7 and SELA in w.known_ids(HOLLIS)
    assert not fears(world(store, day - 1), HOLLIS, SELA)  # not before
    assert set_desire(store, HOLLIS, "FEARS", target=SELA, text="her knives", priority=0.7)["changed"] is False
    # the same fear at another strength replaces it rather than doubling it
    set_desire(store, HOLLIS, "FEARS", target=SELA, text="her knives", priority=0.9)
    assert [e["priority"] for e in fears(world(store), HOLLIS, SELA)] == [0.9]
    # changed into a want; then ended
    rid = fears(world(store), HOLLIS, SELA)[0]["@id"]
    new = set_desire(store, HOLLIS, "WANTS", text="a quiet posting inland", replace=rid)["id"]
    w = world(store)
    assert not fears(w, HOLLIS, SELA) and w.get(new)["target_text"] == "a quiet posting inland"
    end_desire(store, new)
    assert not world(store).get(new)
    assert "Edited Captain Hollis Brand: no longer wants" in store.log("main", 1)[0]["message"]


def test_bad_motives_are_refused(store):
    with pytest.raises(ValueError):
        set_desire(store, HOLLIS, "LOVES", target=SELA)
    with pytest.raises(ValueError):
        set_desire(store, HOLLIS, "WANTS")                      # wants nothing
    with pytest.raises(ValueError):
        set_desire(store, HOLLIS, "WANTS", target=HOLLIS)       # wants themselves
    with pytest.raises(ValueError):
        set_desire(store, DOCKS, "WANTS", text="ships")         # a place has no motives
    with pytest.raises(ValueError):
        set_goal(store, HOLLIS, "  ")


def test_a_goal_is_made_changed_and_ended(store):
    gid = set_goal(store, GUILD, "Buy out the harbour master", target=DOCKS, segments=4, progress=1, every=2,
                   priority=0.8)["id"]
    g = world(store).get(gid)
    assert (g["owner"], g["target"], g["clock_segments"], g["clock_progress"], g["ticks_every_days"], g["status"]) \
        == (GUILD, DOCKS, 4, 1, 2, "active")
    with pytest.raises(ValueError):
        set_goal(store, GUILD, "buy out the harbour master")    # the same goal twice
    out = set_goal(store, GUILD, "Buy out the harbour master", target=DOCKS, segments=6, progress=9, every=2,
                   priority=0.8, goal=gid)
    g = world(store).get(gid)
    assert out["changed"] and g["clock_segments"] == 6 and g["clock_progress"] == 5  # a full clock: end it instead
    end_goal(store, gid, "achieved")
    w = world(store)
    assert not w.get(gid) and gid not in {x["@id"] for x in w.goals_of(GUILD)}
    assert store.get(gid)["status"] == "achieved" and store.get(gid)["clock_progress"] == 6
    with pytest.raises(ValueError):
        end_goal(store, gid, "failed")                          # already over


def test_the_card_lists_motives_to_edit(store):
    set_desire(store, BARON, "WANTS", text="a son to inherit", priority=0.4)
    d = place_detail(store, BARON, branch="main")
    wants = [x for x in d["desires"] if x["text"] == "a son to inherit"]
    assert wants and wants[0]["id"].startswith("DesireEdge/") and wants[0]["kind"] == "WANTS"
    assert all({"id", "segments", "progress", "every", "priority"} <= set(g) for g in d["goals"])
    assert d["goals"] == sorted(d["goals"], key=lambda g: -(g["priority"] or 0))


def test_a_new_person_is_known_locally_and_starts_with_a_motive(store):
    from graph.edit import add
    out = add(store, "Character", {"name": "Odo Brask", "role": "blacksmith", "location": DOCKS, "faction": GUILD},
              "main", locals_know=True, motive={"kind": "WANTS", "target": SELA, "text": "revenge for his brother",
                                                "priority": 0.9})
    w = world(store)
    odo = out["id"]
    knowers = {e["agent_id"] for e in w.of_type("EpistemicEdge") if e["fact_or_event_id"] == odo}
    assert GUILD in knowers and out["known_by"] == len(knowers)
    wants = w.desires_of(odo)
    assert [(d["kind"], d["target_id"], d["target_text"], d["priority"]) for d in wants] \
        == [("WANTS", SELA, "revenge for his brother", 0.9)]
    assert store.log("main", 1)[0]["message"] == "[dm] Added Odo Brask in Greywater Docks"
    with pytest.raises(ValueError):
        add(store, "Item", {"name": "A cursed anvil", "location": DOCKS}, "main", motive={"text": "blood"})


def test_a_new_faction_with_members_a_motive_and_known_round_its_seat(store):
    from graph.edit import add
    out = add(store, "Faction", {"name": "The Salt Brothers", "description": "Smugglers.", "headquarters": DOCKS,
                                 "is_major": True, "color": "#336699"},
              "main", locals_know=True, members=[HOLLIS], motive={"kind": "NEEDS", "target": DOCKS})
    w = world(store)
    fid = out["id"]
    assert w.get(fid)["headquarters"] == DOCKS and w.get(HOLLIS)["faction"] == fid
    assert fid in w.known_ids(HOLLIS)                    # a member knows his faction
    knowers = {e["agent_id"] for e in w.of_type("EpistemicEdge") if e["fact_or_event_id"] == fid}
    assert knowers and out["known_by"] == len(knowers)
    assert [(d["kind"], d["target_id"]) for d in w.desires_of(fid)] == [("NEEDS", DOCKS)]
    with pytest.raises(ValueError):
        add(store, "Faction", {"name": "the salt brothers"}, "main")   # the same name twice
    with pytest.raises(ValueError):
        add(store, "Faction", {"name": "The Tide Choir"}, "main", members=[DOCKS])  # a place can't join


def test_the_codex_lists_everyone_with_what_needs_attention(store):
    from graph.codex import codex
    w = world(store)
    people = {r["id"]: r for r in codex(w, "people")}
    sela = people[SELA]
    assert sela["faction"]["id"] == GUILD and sela["motive"] and sela["motives"] >= 2
    assert all(r["name"] for r in people.values()) and list(people) == sorted(people, key=lambda i: people[i]["name"].lower())
    factions = {r["id"]: r for r in codex(w, "factions")}
    assert factions[GUILD]["members"] >= 1
    places = {r["id"]: r for r in codex(w, "places")}
    assert places[DOCKS]["inside"]["id"] == "Location/greywater"
    assert codex(w, "things") and all(r["type"] in ("Item", "Monster") for r in codex(w, "things"))
    with pytest.raises(ValueError):
        codex(w, "gods")
