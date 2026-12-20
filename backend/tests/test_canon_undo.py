"""Undo to here on canon's history (GraphStore.restore, POST /api/canon/undo): canon put back as it was after an
earlier save, as one new save, which can itself be undone."""
import uuid

import pytest

from config import Settings
from graph.edit import edit
from graph.seed import seed
from graph.store import GraphStore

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


def test_restore_puts_canon_back_and_can_be_undone(store):
    before = store.get(BARON)["role"]
    good = store.head("main")
    edit(store, BARON, {"role": "Usurper of the Harbour"}, "main")
    edit(store, BARON, {"level": "9"}, "main")
    changed = store.head("main")
    assert store.get(BARON)["role"] == "Usurper of the Harbour"

    out = store.restore(good, "main", message="[dm] Undo to: before the usurper")
    assert out["restored"]
    assert store.get(BARON)["role"] == before and store.get(BARON).get("level") != 9
    log = store.log("main", 5)
    assert log[0]["message"] == "[dm] Undo to: before the usurper"
    assert any(c["commit"] == changed for c in log)  # the undone saves stay in the history

    store.restore(changed, "main")  # undo the undo
    assert store.get(BARON)["role"] == "Usurper of the Harbour"
    assert store.restore(store.head("main"), "main") == {"restored": False, "head": store.head("main")}


def test_undo_route_previews_then_restores(store, monkeypatch):
    from fastapi.testclient import TestClient

    import graph.store as gs
    from main import app
    monkeypatch.setattr(gs, "get_store", lambda: store)
    import api.routes as routes
    monkeypatch.setattr(routes, "get_store", lambda: store)
    target = store.head("main")
    edit(store, BARON, {"role": "Harbour-master"}, "main")
    c = TestClient(app)
    dry = c.post("/api/canon/undo", json={"commit": target, "dry_run": True}).json()
    assert dry["documents"] >= 1 and "Lord Aldric Vane" in dry["names"]
    assert {"id": BARON, "name": "Lord Aldric Vane"} in dry["docs"]  # linkable to its card
    assert any("Harbour-master" in m or "Edited" in m for m in dry["undoes"])
    assert store.get(BARON)["role"] == "Harbour-master"  # a dry run changes nothing
    done = c.post("/api/canon/undo", json={"commit": target, "dry_run": False}).json()
    assert done["restored"] and store.get(BARON)["role"] != "Harbour-master"
    assert c.post("/api/canon/undo", json={"commit": "nope", "dry_run": True}).status_code == 404


def test_one_edit_is_taken_back_and_shown_on_the_card(store):
    from atlas.service import place_detail
    edit(store, BARON, {"role": "Master of the Mint"}, "main")
    card = place_detail(store, BARON, "main")
    assert card["last_edit"] and card["last_edit"]["fields"] == "role"
    edit(store, "Location/greywater", {"description": "A town of fog."}, "main")  # a later, unrelated edit stays
    store.revert(card["last_edit"]["commit"], "main", message=f"[dm] Undid: Edited {store.get(BARON)['name']}: role")
    assert store.get(BARON)["role"] != "Master of the Mint"
    assert store.get("Location/greywater")["description"] == "A town of fog."


def test_an_edit_changed_again_since_is_refused(store):
    from graph.store import GraphStoreError
    edit(store, BARON, {"role": "Warden"}, "main")
    first = store.log("main", 1)[0]["commit"]
    edit(store, BARON, {"role": "High Warden"}, "main")
    with pytest.raises(GraphStoreError):
        store.revert(first, "main")


def test_cards_show_feelings_and_desires(store):
    from atlas.service import place_detail
    card = place_detail(store, BARON, "main")
    rel = card["relationships"]
    assert rel and all(r["way"] in ("out", "in") for r in rel)
    assert [abs(r["trust"] or 0) for r in rel] == sorted((abs(r["trust"] or 0) for r in rel), reverse=True)
    assert all(d["kind"] in ("WANTS", "NEEDS", "FEARS") for d in card["desires"])
