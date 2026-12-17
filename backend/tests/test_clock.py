"""Today in a world (graph.clock): the party's day, apart from canon's last day; where writes and the atlas start."""
import uuid

import pytest

from config import Settings
from graph import builders as b
from graph.clock import after_session, set_today
from graph.edit import add
from graph.seed import seed
from graph.store import GraphStore
from graph.world import WorldView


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
    return WorldView(store.all_documents("main"))


def test_today_stays_put_when_canon_holds_what_is_still_to_come(store, monkeypatch):
    now = world(store).max_day()
    assert world(store).today() == now  # no clock: canon's last day, as before
    # a forecast's envoy arriving in eight days, taken into canon
    store.upsert([b.event("An envoy arrives", "Still on the road.", day=now + 8, event_type="npc_action")], "main",
                 "[cherry-pick] an envoy")
    assert world(store).max_day() == now + 8 and world(store).today() == now + 8
    assert after_session(store, {"report": {"request": {"end_day": now}}}) == now  # the session ended today
    w = world(store)
    assert w.today() == now and w.max_day() == now + 8
    # the DM's writes are dated today, not on the envoy's day
    out = add(store, "Location", {"name": "Hidden Shrine", "location_type": "temple", "parent": "Location/greywater"})
    assert world(store).get(out["id"])["in_world_start"] == now
    # the next session moves it on, never back
    assert after_session(store, {"report": {"request": {"end_day": now + 3}}}) == now + 3
    assert after_session(store, {"report": {"request": {"end_day": now + 1}}}) == now + 3
    assert after_session(store, None) is None and world(store).today() == now + 3
    set_today(store, now)
    assert world(store).today() == now and store.log("main", 1)[0]["message"] == f"[dm] Today is day {now}"


def test_the_atlas_and_routes_open_on_today(store, monkeypatch):
    from fastapi.testclient import TestClient

    import api.routes as routes
    import graph.store as gs
    from main import app
    monkeypatch.setattr(gs, "get_store", lambda: store)
    monkeypatch.setattr(routes, "get_store", lambda: store)
    c = TestClient(app)
    w = world(store)
    today, last = w.today(), w.max_day()
    assert today < last
    meta = c.get("/api/meta").json()
    assert (meta["current_day"], meta["max_day"]) == (today, last)
    assert c.put("/api/world/today", json={"day": today + 1}).json() == {"today": today + 1}
    assert world(store).today() == today + 1 and c.get("/api/meta").json()["current_day"] == today + 1
    # the calendar's "today" sets the clock too
    preset = c.get("/api/world/calendar").json()["preset"]
    r = c.put("/api/world/calendar", json={"calendar": preset, "today": {"day": today, "month": 10, "date": 19}})
    assert r.json()["today"] == today and world(store).today() == today
