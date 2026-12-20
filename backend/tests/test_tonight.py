"""The Session screen's view (graph.tonight, #245): who's where the party is, a line for the DM, rumours, maps."""
import uuid

import pytest

from config import Settings
from graph import builders as b
from graph.seed import seed
from graph.store import GraphStore
from graph.tonight import inside, secret_line, tonight
from graph.world import WorldView

GREYWATER, LANTERN, SELA = "Location/greywater", "Location/the-drowned-lantern", "Character/sela-marrow"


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


def world(store):
    docs = store.all_documents("main")
    return WorldView(docs, WorldView(docs).today())


def test_inside_a_town_holds_its_places_at_any_depth(store):
    w = world(store)
    got = inside(w, GREYWATER)
    assert GREYWATER in got and LANTERN in got
    assert inside(w, LANTERN) >= {LANTERN}


def test_the_party_place_lists_who_is_there_but_not_the_party(store):
    w = world(store)
    out = tonight(w, GREYWATER)
    assert out["place"]["id"] == GREYWATER and out["day"] == w.day
    ids = [p["id"] for p in out["here"]]
    members = {m["id"] for m in (out["party"] or {}).get("members", [])}
    assert ids and not members & set(ids)
    assert all(p["where"] is None or p["where"]["id"] in inside(w, GREYWATER) for p in out["here"])
    here_first = [p["where"] is None for p in out["here"]]
    assert here_first == sorted(here_first, reverse=True)  # those in the place itself come first


def test_nowhere_gives_an_empty_screen(store):
    out = tonight(world(store), "Location/no-such-place")
    assert out["place"] is None and out["here"] == [] and out["maps"] == []


def test_a_secret_line_prefers_a_goal_then_a_secret_then_a_want(store):
    w = world(store)
    day = w.day
    mine = lambda d: SELA in (d.get("owner"), d.get("from_id")) or SELA in (d.get("actors") or [])  # noqa: E731
    others = [d for d in w.all.values() if not (d["@type"] in ("Goal", "DesireEdge", "Event") and mine(d))]
    want = b.desire(SELA, "WANTS", priority=0.9, text="the harbourmaster's seal", start=day)
    secret = b.event("Sela fences the ledger", "She sells it on.", day=day, event_type="crime", actors=[SELA],
                     visibility="secret")
    plan = b.goal(SELA, "Run the docks", priority=0.8, segments=6, start=day)
    assert secret_line(WorldView([*others, want], day), SELA) == "Wants the harbourmaster's seal"
    assert secret_line(WorldView([*others, want, secret], day), SELA) == "Sela fences the ledger"
    assert secret_line(WorldView([*others, want, secret, plan], day), SELA) == "Run the docks"
    stale = {**secret, "in_world_start": day - 400}
    assert secret_line(WorldView([*others, stale], day), SELA) is None
