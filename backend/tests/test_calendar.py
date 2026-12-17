"""A world's calendar (graph.calendar): engine days as dates, setting which date today is, and the routes."""
import uuid

import pytest

from config import Settings
from graph.calendar import PRESET, Calendar, Festival, Month, anchor, date_of, load
from graph.seed import seed
from graph.store import GraphStore
from graph.world import WorldView

LONGNIGHT, FOG = 11, 10  # month indexes in the preset


def test_the_preset_is_365_days_from_the_midwinter_solstice():
    assert PRESET.length() == 365
    assert date_of(PRESET, 0)["festival"] == "Midwinter Solstice" and date_of(PRESET, 0)["text"] == "Midwinter Solstice"
    first = date_of(PRESET, 1)
    assert (first["month"], first["date"], first["text"]) == (0, 1, "1 Hearthfrost")
    assert date_of(PRESET, 91)["festival"] == "Spring Equinox"  # after three months of 30
    assert date_of(PRESET, 274)["festival"] == "Autumn Equinox"
    assert date_of(PRESET, 364)["text"] == "30 Longnight"
    assert date_of(PRESET, 365)["festival"] == "Midwinter Solstice"  # and round again, no leap years
    assert date_of(PRESET, -1)["text"] == "30 Longnight"  # days before the start count back


def test_today_is_set_by_a_date_and_the_rest_follows():
    # Orelin: day 7 is 19 Weeping Fog, six weeks before the Midwinter Solstice that opens the year
    cal = anchor(PRESET, 7, month=FOG, date=19)
    assert date_of(cal, 7)["text"] == "19 Weeping Fog"
    assert date_of(cal, 7 + 42)["festival"] == "Midwinter Solstice"
    assert date_of(cal, 48)["text"] == "30 Longnight"
    # with a year and era: the Solstice starts the next one
    cal = anchor(cal.model_copy(update={"era": "AR"}), 7, month=FOG, date=19, year=1493)
    assert date_of(cal, 7)["text"] == "19 Weeping Fog, 1493 AR"
    assert date_of(cal, 49)["text"] == "Midwinter Solstice, 1494 AR"
    assert date_of(cal, 7 - 3 * 365)["text"] == "19 Weeping Fog, 1490 AR"
    # a festival day as today
    assert date_of(anchor(PRESET, 100, festival="Midsummer"), 100)["text"] == "Midsummer"


def test_bad_calendars_and_dates_are_refused():
    with pytest.raises(ValueError):
        Calendar(months=[])
    with pytest.raises(ValueError):
        Calendar(months=[Month(name="Only", days=30)], festivals=[Festival(name="Lost", after=3)])
    with pytest.raises(ValueError, match="30 days"):
        anchor(PRESET, 0, month=0, date=31)
    with pytest.raises(ValueError):
        anchor(PRESET, 0, festival="No such day")
    two = Calendar(months=[Month(name="A", days=10)], festivals=[Festival(name="Fair", after=0, days=3)])
    assert two.length() == 13 and date_of(two, 11)["text"] == "Fair, day 2"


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


def test_the_calendar_is_saved_through_the_routes(store, monkeypatch):
    from fastapi.testclient import TestClient

    import api.routes as routes
    import graph.store as gs
    from main import app
    monkeypatch.setattr(gs, "get_store", lambda: store)
    monkeypatch.setattr(routes, "get_store", lambda: store)
    c = TestClient(app)
    r = c.get("/api/world/calendar").json()
    assert r["calendar"] is None and r["preset"]["months"][0]["name"] == "Hearthfrost"
    today = WorldView(store.all_documents("main")).max_day()
    assert r["today"] == today
    body = {"calendar": {**r["preset"], "era": "AR"}, "today": {"day": today, "month": FOG, "date": 19, "year": 1493}}
    r = c.put("/api/world/calendar", json=body)
    assert r.status_code == 200 and r.json()["date"]["text"] == "19 Weeping Fog, 1493 AR"
    assert load(store).year == 1493
    assert store.log("main", 1)[0]["message"] == f"[dm] Calendar: day {today} is 19 Weeping Fog, 1493 AR"
    # the calendar is no in-world fact: it doesn't move "now"
    assert WorldView(store.all_documents("main")).max_day() == today
    bad = {**body, "today": {"day": today, "month": FOG, "date": 40}}
    assert c.put("/api/world/calendar", json=bad).status_code == 400
    assert c.delete("/api/world/calendar").json()["calendar"] is None and load(store) is None
