"""End-to-end against a live TerminusDB (skipped if unreachable).

Uses a throwaway database so it never touches your campaign.
"""
import uuid

import pytest

from config import Settings
from graph.briefing import build_briefing
from graph.seed import DEMO_SESSION_SUMMARY, seed
from graph.store import GraphStore
from graph.world import WorldView
from ingestion.pipeline import Source, ingest_source
from simulation.engine import branch_name, run_sync
from simulation.models import ForecastRequest
from simulation.runs import registry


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


def _forecast(store, session=14):
    req = ForecastRequest(session_number=session, start_day=10, end_day=11, forecast_days=7,
                          session_summary=DEMO_SESSION_SUMMARY)
    run = registry.create(branch_name(session), req.model_dump(), campaign=store.db)  # as start_forecast does
    final = run_sync(run, store=store, settings=store.s)
    return run, final


def test_forecast_branch_diff_cherry_pick_merge(store):
    run, final = _forecast(store)
    assert run.status == "complete"
    assert store.branch_exists(run.branch)
    # main untouched by the simulation
    main_before = {d["@id"] for d in store.all_documents("main")}
    b = build_briefing(store, "main", run.branch)
    assert len(b["ripples"]) == 4  # the four sentences of the demo summary
    assert b["in_canon"] == 0
    assert b["offscreen"] and b["rumors"]
    # why it happened (#248): an off-screen event carries its actor's intent; a rumour its trail (empty if heard where it began)
    assert any(e["why"] and e["why"]["agent"] and e["why"]["reasoning"] for e in b["offscreen"])
    assert all(isinstance(r["trail"], list) for r in b["rumors"])
    vane = next(r for r in b["shifts"]["relationships"]
                if r["from"]["id"] == "Character/lord-aldric-vane" and r["to"]["id"] == "Faction/the-lantern-company")
    assert vane["after"] < vane["before"]
    # bi-temporal: superseded edges are ended, not deleted
    fw = WorldView(store.all_documents(run.branch))
    ended = [d for d in fw.all.values() if d["@type"] == "RelationshipEdge" and d.get("in_world_end") is not None]
    assert ended and all(d.get("ended_by_event") for d in ended)
    # time travel: day 10 on the forecast branch has no forecast events
    early = WorldView(store.all_documents(run.branch), day=9)
    assert not [e for e in early.of_type("Event") if e.get("source_session", "").startswith("forecast/")]

    # cherry-pick one event
    ev = b["offscreen"][0]["id"]
    res = store.cherry_pick(run.branch, [ev])
    assert ev in res["picked"]
    assert ev in {d["@id"] for d in store.all_documents("main")}
    assert build_briefing(store, "main", run.branch)["in_canon"] == 1  # Play moves on to "Merge into canon"

    # merge the rest (main has diverged -> 3-way apply)
    out = store.merge(run.branch, "main", base_commit=b["run"]["base_commit"])
    assert out["strategy"] == "document-3way"
    after = build_briefing(store, "main", run.branch)
    assert after["stats"]["added"] == 0 and after["stats"]["changed"] == 0
    assert after["in_canon"] > 1
    assert main_before < {d["@id"] for d in store.all_documents("main")}

    # pressed again after the branch closed (a phone lost the long merge's reply): plain words, not "Unknown branch"
    from fastapi import HTTPException

    from api.routes import _closing
    store.delete_branch(run.branch)
    for name, words in ((run.branch, "already merged"), ("forecast/never-made", "is gone")):
        with pytest.raises(HTTPException) as gone:
            with _closing(store, name, "merge"):
                pass
        assert gone.value.status_code == 410 and words in gone.value.detail


def test_forecast_is_deterministic_in_mock_mode(store):
    _, a = _forecast(store, session=20)
    _, b = _forecast(store, session=20)
    assert [e["title"] for e in a["event_reports"]] == [e["title"] for e in b["event_reports"]]


def test_markdown_ingestion_with_entity_resolution(store):
    store.create_branch("ingest-test")
    note = ("---\ntype: npc\nfaction: \"[[The Ashen Guild]]\"\nwants: [\"[[Customs Seal of Greywater]]\"]\n---\n"
            "Tamsin Reed fears The Baron. Tamsin Reed knows about [[The Sunken Ledger]].")
    r = ingest_source(store, Source(name="Tamsin Reed.md", kind="markdown", text=note), "ingest-test", None)
    assert any(c["id"] == "Character/tamsin-reed" for c in r["created"])
    w = WorldView(store.all_documents("ingest-test"))
    fears = [d for d in w.of_type("DesireEdge") if d["from_id"] == "Character/tamsin-reed" and d["kind"] == "FEARS"]
    assert fears and fears[0]["target_id"] == "Character/lord-aldric-vane"  # "The Baron" resolved
    assert w.get("Character/tamsin-reed")["faction"] == "Faction/the-ashen-guild"


def test_merge_ticked_can_close_the_forecast(store, monkeypatch):
    """Merge ticked with discard_rest: the ticked events become canon and the forecast branch (the rest) is gone."""
    from fastapi.testclient import TestClient

    import api.routes as routes
    import graph.store as gs
    from main import app
    monkeypatch.setattr(gs, "get_store", lambda: store)
    monkeypatch.setattr(routes, "get_store", lambda: store)
    run, _ = _forecast(store, session=31)
    b = build_briefing(store, "main", run.branch)
    ev = b["offscreen"][0]["id"]
    r = TestClient(app).post(f"/api/branches/{run.branch}/cherry-pick", json={"event_ids": [ev], "discard_rest": True})
    assert r.status_code == 200 and r.json()["discarded"] is True
    assert ev in {d["@id"] for d in store.all_documents("main")}
    assert not store.branch_exists(run.branch)


def test_a_discarded_forecast_is_not_offered_for_resume(store, monkeypatch):
    from fastapi.testclient import TestClient

    import api.routes as routes
    import graph.store as gs
    from main import app
    monkeypatch.setattr(gs, "get_store", lambda: store)
    monkeypatch.setattr(routes, "get_store", lambda: store)
    monkeypatch.setattr(routes, "store_for", lambda db: store)
    run, _ = _forecast(store, session=32)
    registry.set_status(run, "failed", error="BadRequestError: the prompt is longer than the context")
    run.checkpoint = {**(run.checkpoint or {}), "next": "apply_session_delta"}
    store.delete_branch(run.branch)
    c = TestClient(app)
    mine = next(r for r in c.get("/api/forecasts").json() if r["id"] == run.id)
    assert mine["resumable"] is False and mine["branch_gone"] is True
    r = c.post(f"/api/forecasts/{run.id}/resume")
    assert r.status_code == 409 and "nothing to resume" in r.json()["detail"]
