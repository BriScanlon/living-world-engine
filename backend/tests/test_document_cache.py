"""GraphStore.all_documents keeps what it read at a commit (graph/store.py `_DOCS`): a branch read asks for its head,
so a save shows at once, each caller gets its own copy, and reads as at an earlier commit still work."""
import uuid

import pytest

from config import Settings
from graph import store as store_mod
from graph.edit import edit
from graph.seed import seed
from graph.store import GraphStore

BARON = "Character/lord-aldric-vane"


@pytest.fixture(scope="module")
def store():
    st = GraphStore(Settings(terminusdb_db=f"lwe_test_{uuid.uuid4().hex[:8]}", mock_llm=True))
    try:
        st.ping()
    except Exception:
        pytest.skip("TerminusDB not reachable")
    seed(st, reset=True)
    yield st
    st._root().delete_database(st.db, team=st.team, force=True)


def _baron(docs):
    return next(d for d in docs if d["@id"] == BARON)


def test_reads_come_from_memory_until_something_is_saved(store, monkeypatch):
    first = store.all_documents("main")
    fetched = []
    real = GraphStore._fetch
    monkeypatch.setattr(GraphStore, "_fetch", lambda self, *a: fetched.append(a) or real(self, *a))
    again = GraphStore(store.s).all_documents("main")  # another store (another request) shares what was read
    assert again == first and not fetched
    _baron(again)["role"] = "Scribbled on"  # a caller's copy is its own
    assert _baron(store.all_documents("main"))["role"] != "Scribbled on" and not fetched
    old = store.head("main")
    edit(store, BARON, {"role": "Harbourmaster"}, "main")
    assert _baron(store.all_documents("main"))["role"] == "Harbourmaster" and len(fetched) == 1  # the save shows
    assert _baron(store.all_documents("main", commit=old))["role"] != "Harbourmaster"  # as it was then
    factions = store.all_documents("main", doc_type="Faction")
    assert factions and all(d["@type"] == "Faction" for d in factions)


def test_what_is_kept_is_bounded(store, monkeypatch):
    monkeypatch.setattr(store_mod, "DOCS_KEPT", 2)
    for t in ("Faction", "Character", "Location"):
        store.all_documents("main", doc_type=t)
    assert len(store_mod._DOCS) <= 2
