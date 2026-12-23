"""Saving an ingest preview as the DM reviewed it (ingestion.review, pipeline.commit_reviewed): what was shown, less
what was unticked; new things renamed, retyped or merged; refused when the world moved since."""
import time
import uuid

import pytest

from config import Settings
from graph.seed import seed
from graph.store import GraphStore
from graph.world import WorldView
from ingestion.pipeline import Source, commit_reviewed, start_job

NOTE = """---
type: npc
faction: "[[The Ashen Guild]]"
location: "[[Greywater Docks]]"
---
Mother Hesk runs a soup kitchen by the water. She owes [[Ma Grubb]] money and meets her at [[Old Harbour Steps]].
"""
WENNA = "Character/wenna-tull"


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


def preview(store, text=NOTE, name="Mother Hesk.md"):
    job = start_job([Source(name=name, kind="markdown", text=text)], "main", None, store=store, dry_run=True)
    for _ in range(200):
        if job.status in ("complete", "failed"):
            break
        time.sleep(0.05)
    assert job.status == "complete", job.error
    rows = job.results[0]["preview"]
    new = {r["name"]: r for r in rows if r.get("name") and r["change"] == "new"}
    return job, rows, new


def test_a_reviewed_preview_saves_what_it_showed(store):
    before = len(store.all_documents("main"))
    job, rows, new = preview(store)
    assert len(store.all_documents("main")) == before          # a preview writes nothing
    assert {"Mother Hesk", "Ma Grubb", "Old Harbour Steps"} <= set(new)
    assert "_docs" not in job.results[0] and "plans" not in job.dump()
    hesk, grubb, steps = new["Mother Hesk"]["id"], new["Ma Grubb"]["id"], new["Old Harbour Steps"]["id"]
    assert new["Ma Grubb"]["lines"][0]["n"] == 6  # the note line naming her (#248)
    out = commit_reviewed(store, job, {"rename": {hesk: "Mother Hesk Varrow"}, "retype": {steps: "Location"},
                                       "merge": {grubb: WENNA}})
    w = WorldView.load(store, "main")
    me = w.get(hesk)
    assert out["written"] and me["name"] == "Mother Hesk Varrow" and me["faction"] == "Faction/the-ashen-guild"
    assert "Mother Hesk" in me["aliases"]  # the name as read finds her next time
    assert not w.all.get(steps) and w.get("Location/" + steps.split("/", 1)[1])["@type"] == "Location"
    assert not w.all.get(grubb) and "Ma Grubb" in w.get(WENNA).get("aliases", [])
    for e in w.edges():                                          # nothing points at what moved
        assert grubb not in e.values() and steps not in e.values()
    with pytest.raises(ValueError):
        commit_reviewed(store, job, {})                          # saved once only


def test_skipping_a_new_thing_takes_its_edges_and_a_moved_world_is_refused(store):
    note = NOTE.replace("Mother Hesk", "Brin Tallow").replace("Ma Grubb", "Old Pell").replace("Old Harbour Steps", "Gull Stair")
    job, rows, new = preview(store, note, "Brin Tallow.md")
    brin = new["Brin Tallow"]["id"]
    goes_with = [r["id"] for r in rows if brin in r["needs"]]
    assert goes_with                                             # her faction, place, debts...
    store.upsert([{**WorldView.load(store, "main").get(WENNA), "role": "Keeper, retired"}], "main", "[dm] Edited Wenna Tull: role")
    with pytest.raises(LookupError):
        commit_reviewed(store, job, {"skip": [brin]})            # the world moved since the preview
    commit_reviewed(store, job, {"skip": [brin]}, force=True)
    w = WorldView.load(store, "main")
    assert not w.all.get(brin) and w.get(new["Old Pell"]["id"])  # skipped; the rest saved
    for d in w.all.values():
        assert brin not in [v for v in d.values() if isinstance(v, str)]
    with pytest.raises(ValueError):
        commit_reviewed(store, job, {})


def test_bad_reviews_are_refused(store):
    from ingestion.review import apply
    w = WorldView.load(store, "main")
    with pytest.raises(ValueError):
        apply([], w, retype={WENNA: "Location"})                 # only new things
    doc = {"@type": "Character", "@id": "Character/zed", "uid": "zed", "name": "Zed"}
    with pytest.raises(ValueError):
        apply([doc], w, retype={"Character/zed": "Event"})
    with pytest.raises(ValueError):
        apply([doc], w, merge={"Character/zed": "Location/nowhere"})
    assert apply([doc], w, retype={"Character/zed": "Faction"})[0]["@id"] == "Faction/zed"


def test_skipping_a_new_event_takes_the_knowledge_of_it():
    """Knowledge of a skipped event pointed at nothing, and the save failed the schema check (The North, Faerûn)."""
    from ingestion.review import apply
    ev = {"@type": "Event", "@id": "Event/e1", "uid": "e1", "name": "The fall", "in_world_start": 0}
    later = {"@type": "Event", "@id": "Event/e2", "uid": "e2", "name": "After", "in_world_start": 1, "caused_by": "Event/e1"}
    knows = {"@type": "EpistemicEdge", "@id": "EpistemicEdge/k1", "uid": "k1", "agent_id": "Character/wenna-tull",
             "fact_or_event_id": "Event/e1", "mode": "KNOWS", "in_world_start": 0}
    wenna = {"@type": "Character", "@id": "Character/wenna-tull", "uid": "wenna-tull", "name": "Wenna Tull", "in_world_start": 0}
    out = {d["@id"]: d for d in apply([ev, later, knows], WorldView([wenna], 0), skip=["Event/e1"])}
    assert set(out) == {"Event/e2"} and "caused_by" not in out["Event/e2"]
