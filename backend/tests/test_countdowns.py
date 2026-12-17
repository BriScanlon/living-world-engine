"""Countdowns (graph.countdowns): things set for a coming day, known to some, woken for and reached by forecasts."""
import uuid

import pytest

from config import Settings
from graph.countdowns import listing, set_countdown, settle
from graph.seed import seed
from graph.store import GraphStore
from graph.world import WorldView

GUILD, VANE, SELA = "Faction/the-ashen-guild", "Faction/house-vane", "Character/sela-marrow"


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


def world(store, branch="main", day=None):
    docs = store.all_documents(branch)
    return WorldView(docs, day if day is not None else WorldView(docs).today())


def test_a_countdown_is_known_to_those_taking_part_and_those_told(store):
    now = world(store).today()
    out = set_countdown(store, "The Black Mass", now + 3, "The Guild opens the sealed crypt.", actors=[GUILD],
                        location="Location/greywater", visibility="secret", known_by=[VANE, GUILD])
    cid = out["id"]
    assert store.log("main", 1)[0]["message"] == f"[dm] Set countdown The Black Mass: day {now + 3}"
    got = listing(store)["coming"]
    assert [(c["name"], c["in_days"], c["status"]) for c in got] == [("The Black Mass", 3, "coming")]
    assert [k["id"] for k in got[0]["known_by"]] == [VANE]  # those taking part need no mark
    w = world(store)
    sela = w.get(SELA)
    assert sela.get("faction") == GUILD and cid in w.known_ids(SELA)  # her faction takes part
    assert [(c["name"], c["in_days"]) for c in w.agent_context(SELA)["coming_up"]] == [("The Black Mass", 3)]
    assert cid in w.known_ids(VANE)  # told
    assert cid not in w.known_ids("Character/wenna-tull")
    with pytest.raises(ValueError, match="already"):
        set_countdown(store, "the black mass", now + 5)
    with pytest.raises(ValueError, match="isn't to come"):
        set_countdown(store, "Yesterday's fair", now)
    # a change: a day later
    assert set_countdown(store, "The Black Mass", now + 4, "The Guild opens the sealed crypt.", actors=[GUILD],
                         location="Location/greywater", visibility="secret", countdown=cid)["changed"]
    assert listing(store)["coming"][0]["in_days"] == 4


def test_a_forecast_wakes_those_taking_part_and_reaches_the_day(store, tmp_path, monkeypatch):
    from simulation.engine import branch_name, run_sync
    from simulation.models import ForecastRequest
    from simulation.runs import registry
    monkeypatch.setattr(registry, "_dir", tmp_path)
    registry.reload()
    now = world(store).today()
    cid = next(c["id"] for c in listing(store)["coming"] if c["name"] == "The Black Mass")
    req = ForecastRequest(session_number=51, start_day=now, end_day=now, forecast_days=7, session_summary="Quiet.",
                          seed=3)
    run = registry.create(branch_name(51), req.model_dump())
    final = run_sync(run, store=store, settings=store.s)
    registry.reload()
    br = final["branch"]
    woke = [a for e in registry.get(run.id).events if e["step"] == "select_active_agents" and e["kind"] == "done"
            for a in (e.get("data") or {}).get("agents", [])]
    assert any("Ashen Guild" in a and "countdown" in a for a in woke), woke
    w = WorldView(store.all_documents(br))
    cd = w.all[cid]
    assert cd["status"] == "due" and cd.get("in_world_end") is None
    ev = w.all[cd["source_event"]]
    assert ev["name"] == "The Black Mass" and ev["in_world_start"] == now + 4 and ev["visibility"] == "secret"
    assert ev["actors"] == [GUILD]
    assert any(k["agent_id"] == GUILD and k["fact_or_event_id"] == ev["@id"] for k in w.of_type("EpistemicEdge"))
    # the DM settles it on the branch: it ends, and is listed among the past ones
    settle(store, cid, "failed", "The crypt held.", branch=br, day=now + 5)
    after = listing(store, br, now + 6)
    assert not after["coming"] and after["past"][0]["status"] == "failed"
    assert after["past"][0]["outcome"] == "The crypt held."
    # canon is untouched
    assert listing(store)["coming"][0]["status"] == "coming"


def test_routes(store, monkeypatch):
    from fastapi.testclient import TestClient

    import api.routes as routes
    import graph.store as gs
    from main import app
    monkeypatch.setattr(gs, "get_store", lambda: store)
    monkeypatch.setattr(routes, "get_store", lambda: store)
    api = TestClient(app)
    now = world(store).today()
    r = api.post("/api/world/countdowns", json={"name": "The Harvest Fair", "due_day": now + 20,
                                                 "actors": [VANE], "known_by": ["Character/wenna-tull"]})
    assert r.status_code == 200, r.text
    got = api.get("/api/world/countdowns").json()
    fair = next(c for c in got["coming"] if c["name"] == "The Harvest Fair")
    assert fair["in_days"] == 20 and fair["actors"][0]["name"]
    assert api.post("/api/world/countdowns", json={"name": "No day"}).status_code == 400
    assert api.post("/api/world/countdowns", json={"name": "X", "due_day": now + 2,
                                                    "actors": ["Location/greywater"]}).status_code == 400
    r = api.post("/api/world/countdowns", json={"countdown": fair["id"], "settle": "called_off", "outcome": "Rain."})
    assert r.status_code == 200, r.text
    assert fair["id"] not in [c["id"] for c in api.get("/api/world/countdowns").json()["coming"]]
