"""Spies (simulation.spies): a ring in a town tells its faction what happens there (a rider's journey later), the
town's holder may catch it, and caught it ends, the holder learns who sent it and trusts them less."""
import json
import os
import uuid

import pytest

from graph.world import WorldView

GUILD, VANE = "Faction/the-ashen-guild", "Faction/house-vane"
DOCKS, MANOR = "Location/greywater-docks", "Location/vane-manor"


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    from atlas.sample_world import generate
    from config import Settings, get_settings
    from graph.seed import seed
    from graph.store import GraphStore

    atlas_dir = tmp_path_factory.mktemp("atlas")
    os.environ["ATLAS_DIR"] = str(atlas_dir)
    get_settings.cache_clear()
    st = GraphStore(Settings(terminusdb_db=f"lwe_test_{uuid.uuid4().hex[:8]}", atlas_dir=str(atlas_dir), mock_llm=True))
    try:
        st.ping()
    except Exception:
        pytest.skip("TerminusDB not reachable")
    seed(st, reset=True)
    from atlas.service import import_world
    p = atlas_dir / "w.json"
    p.write_text(json.dumps(generate(3)), encoding="utf-8")
    import_world(st, p, slug="spies-test")
    yield st
    st._root().delete_database(st.db, team=st.team, force=True)
    os.environ.pop("ATLAS_DIR", None)
    get_settings.cache_clear()


def _far_town(w, home, at_least=3):
    from atlas.travel import for_world
    from simulation.spies import _holder
    t = for_world(w)
    towns = [l for l in w.of_type("Location") if l.get("source_session", "").startswith("import/")
             and l.get("location_type") in ("town", "city", "capital")]
    return min((t.days(home, l["@id"], "army"), l["@id"]) for l in towns
               if t.days(home, l["@id"], "army") >= at_least)[1]


def _company(st, name, faction, where, troops, branch="main", kind="army"):
    from graph.edit import add
    return add(st, "Company", {"name": name, "company_kind": kind, "faction": faction, "troops": troops,
                               "location": where}, branch)["id"]


def _round(st, branch, lo, hi):
    from atlas import travel
    from simulation.mutations import Mutator
    w = WorldView(st.all_documents(branch), hi)
    return w, Mutator(w, "test", ("t", lo)), travel.for_world(w)


def _far_town(w, home, at_least=3):
    from atlas.travel import for_world
    from simulation.spies import _holder
    t = for_world(w)
    towns = [l for l in w.of_type("Location") if l.get("source_session", "").startswith("import/")
             and l.get("location_type") in ("town", "city", "capital") and _holder(w, l["@id"]) not in (None, GUILD)]
    return min((t.days(home, l["@id"], "horse"), l["@id"]) for l in towns
               if t.days(home, l["@id"], "horse") >= at_least)[1]


def _ring(st, name, faction, where):
    from graph.edit import add
    return add(st, "Company", {"name": name, "company_kind": "spies", "faction": faction, "troops": 3,
                               "location": where}, "main")["id"]


def _round(st, lo, hi):
    from atlas import travel
    from simulation.mutations import Mutator
    w = WorldView(st.all_documents("main"), hi)
    return w, Mutator(w, "test", ("t", lo)), travel.for_world(w)


def test_a_ring_reports_what_happens_in_its_town_a_ride_later(world):
    from simulation import spies
    from simulation.models import WorldEventDraft
    w = WorldView(world.all_documents("main"))
    day = w.max_day()
    far = _far_town(w, DOCKS)
    from simulation.spies import _holder
    holder = _holder(w, far)
    ring = _ring(world, "The Grey Ears", GUILD, far)
    w2, m, trav = _round(world, day, day + 7)
    ev = m.apply_event(WorldEventDraft(title="A secret council", summary="The lords meet in secret.", day=day + 2,
                                       actor_ids=[holder], location_id=far, visibility="secret", witnesses=[holder]),
                       0, caused_by_ok=set())
    elsewhere = m.apply_event(WorldEventDraft(title="A fair at the docks", summary="x", day=day + 2, actor_ids=[VANE],
                                              location_id=DOCKS), 1, caused_by_ok=set())
    hosts = []
    spies.report(m, trav, w2, day, day + 7, [ev, elsewhere], hosts)
    late = trav.days(far, DOCKS, "horse")
    told = {k["agent_id"]: k["in_world_start"] for k in m.pending.values()
            if k["@type"] == "EpistemicEdge" and k["fact_or_event_id"] == ev["event"]}
    assert told[GUILD] == day + 2 + late and late > 0
    assert not any(k["@type"] == "EpistemicEdge" and k["fact_or_event_id"] == elsewhere["event"] and k["agent_id"] == GUILD
                   for k in m.pending.values())  # only its own town
    assert hosts == [{"kind": "spied", "who": ring, "name": "The Grey Ears", "faction": GUILD, "town": far,
                      "events": 1, "late": late}]


def test_caught_spies_end_and_sour_trust(world, monkeypatch):
    from simulation import spies
    monkeypatch.setattr(spies, "CATCH_KNOWN", 1.0)
    monkeypatch.setattr(spies, "CATCH_MAX", 1.0)
    w = WorldView(world.all_documents("main"))
    day = w.max_day()
    far = _far_town(w, DOCKS)
    holder = spies._holder(w, far)
    ring = next(c["@id"] for c in w.of_type("Company") if c["name"] == "The Grey Ears")
    from graph import builders as b
    world.upsert([b.knows(holder, ring, start=day)], "main", "test: the holder has heard of them")
    w2, m, trav = _round(world, day, day + 7)
    hosts = []
    spies.hunt(m, trav, w2, day, day + 7, [], "seed", 0, lambda d: m.apply_event(d, 0, caused_by_ok=set()), hosts)
    caught = next(h for h in hosts if h["kind"] == "caught")
    assert caught["by"] == holder and caught["chance"] == 1.0
    assert m.pending[ring]["in_world_end"] == day + 7
    rel = [d for d in m.pending.values() if d["@type"] == "RelationshipEdge" and d["from_id"] == holder
           and d["to_id"] == GUILD and d.get("in_world_end") is None]
    assert rel and rel[0]["trust_score"] < 0
    assert any(d["@type"] == "EpistemicEdge" and d["agent_id"] == holder and d["fact_or_event_id"] == GUILD
               for d in m.pending.values()) or GUILD in w2.known_ids(holder)
    # a quiet town with nobody wise to them: rarely caught
    assert spies.CATCH < 0.2


def test_a_forecast_feeds_the_guild_what_its_ring_in_greywater_saw(world):
    from simulation.engine import branch_name, run_sync
    from simulation.models import ForecastRequest
    from simulation.runs import registry
    ring = _ring(world, "The Manor Rats", GUILD, MANOR)
    req = ForecastRequest(session_number=41, start_day=10, end_day=11, forecast_days=14, session_summary="Quiet.")
    final = run_sync(registry.create(branch_name(41), req.model_dump()), store=world, settings=world.s)
    fw = WorldView(world.all_documents(final["branch"]))
    from atlas.travel import for_world
    t = for_world(fw)
    ended = (WorldView(world.all_documents(final["branch"])).all[ring].get("in_world_end")) or 10_000  # caught then
    there = [e for e in fw.of_type("Event") if e.get("location") and t.settlement(e["location"]) == "Location/greywater"
             and 11 < e["in_world_start"] < ended and GUILD not in (e.get("actors") or [])]
    assert there
    known = {k["fact_or_event_id"] for k in fw.of_type("EpistemicEdge") if k["agent_id"] == GUILD}
    assert all(e["@id"] in known for e in there)
    assert fw.get(ring) or any(e["name"].startswith("The Manor Rats caught") for e in fw.of_type("Event"))
