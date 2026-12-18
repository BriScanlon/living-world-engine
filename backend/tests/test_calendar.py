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


# ------------------------------------------------------------------ realms' own names, and dates in the prompts
def _realm_world():
    import json

    from graph import builders as b
    from graph.calendar import RealmNames
    cal = anchor(PRESET.model_copy(update={"era": "AR", "realms": [
        RealmNames(realm="Faction/eldoria", months=["Novis"] + [""] * 9 + ["Nebulis"], festivals={"Midwinter Solstice": "Yule"}),
        RealmNames(realm="Faction/the-clans", months=[], era="of the Mammoth")]}), 7, month=FOG, date=19, year=1493)
    docs = [
        b.entity("Faction", "Eldoria"), b.entity("Faction", "The Clans"), b.entity("Faction", "The Cult"),
        b.entity("Location", "Azure City", location_type="city"),
        b.entity("Location", "Harbour Tavern", location_type="tavern", parent="Location/azure-city"),
        b.control("Faction/eldoria", "CONTROLS", "Location/azure-city"),
        b.entity("Character", "Sable", location="Location/harbour-tavern"),  # no faction: Eldoria holds where she is
        b.entity("Character", "Tharok", faction="Faction/the-clans", location="Location/azure-city"),
        b.entity("Character", "Silas", faction="Faction/the-cult"),  # no names of its own, nowhere held
        {"@type": "Calendar", "@id": "Calendar/main", "uid": "main", "data": json.dumps(cal.model_dump())},
    ]
    return WorldView(docs, 7)


def test_each_realm_names_the_days_its_own_way():
    from graph.calendar import Dates
    w = _realm_world()
    d = Dates.of(w)
    assert d.text(7) == "19 Weeping Fog, 1493 AR"  # the calendar's own names
    assert d.text(7, "Character/sable") == "19 Nebulis, 1493 AR"  # Eldoria holds the tavern's city
    assert d.text(7, "Faction/eldoria") == "19 Nebulis, 1493 AR"
    assert d.text(7, "Character/tharok") == "19 Weeping Fog, 1493 of the Mammoth"  # own faction first; no month names
    assert d.text(7, "Character/silas") == "19 Weeping Fog, 1493 AR"
    assert d.text(49, "Character/sable") == "Yule, 1494 AR" and d.text(50, "Character/sable") == "1 Novis, 1494 AR"
    assert d.text(None) is None
    assert Dates.of(WorldView([], 0)) is None
    with pytest.raises(ValueError, match="two sets"):
        Calendar.model_validate({**PRESET.model_dump(), "realms": [{"realm": "Faction/a"}, {"realm": "Faction/a"}]})
    with pytest.raises(ValueError, match="names 13 months"):
        Calendar.model_validate({**PRESET.model_dump(), "realms": [{"realm": "Faction/a", "months": ["x"] * 13}]})


def test_the_prompts_carry_dates_and_keep_the_day_numbers():
    import json

    from graph.calendar import Dates
    from simulation import prompts
    w = _realm_world()
    dates = Dates.of(w)
    ctx = {"self": {"@id": "Character/sable"}, "coming_up": [{"id": "Countdown/x", "day": 49, "in_days": 42}],
           "known_world": [{"id": "Event/e", "type": "Event", "day": 5}, {"id": "Faction/eldoria", "type": "Faction"}]}
    a = json.loads(prompts.agent_user(ctx, 8, (7, 8), dates))
    assert a["today"] == 8 and a["today_date"] == "20 Nebulis, 1493 AR"
    assert a["you"]["coming_up"][0] == {"id": "Countdown/x", "day": 49, "in_days": 42, "date": "Yule, 1494 AR"}
    assert a["you"]["known_world"][0]["date"] == "17 Nebulis, 1493 AR" and "date" not in a["you"]["known_world"][1]
    assert "date" not in ctx["coming_up"][0]  # the agent's context itself is left alone
    assert "today_date" not in json.loads(prompts.agent_user(ctx, 8, (7, 8)))  # no calendar: numbers only
    assert json.loads(prompts.arbiter_user([], w, 8, dates))["date"] == "20 Weeping Fog, 1493 AR"
    assert "date" not in json.loads(prompts.arbiter_user([], w, 8))
    ev = {"@id": "Event/e", "name": "A fight", "in_world_start": 8, "location": "Location/harbour-tavern"}
    r = json.loads(prompts.rumor_user([ev], w, {"Event/e": ["Location/harbour-tavern"]}, dates))
    assert r["events"][0]["date"] == "20 Nebulis, 1493 AR"
    for system in (prompts.AGENT_SYSTEM, prompts.ARBITER_SYSTEM, prompts.RUMOR_SYSTEM):
        assert "never" in system and "day number" in system
