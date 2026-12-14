"""Companies in forecasts (simulation.warfare): an army marches to its faction's fight and the event waits for it,
battles cost men and rout the loser home, rivals meeting on the road fight, unpaid troops desert, recruiting fills a
company out, and towns along the road see it pass."""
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
    import_world(st, p, slug="warfare-test")
    yield st
    st._root().delete_database(st.db, team=st.team, force=True)
    os.environ.pop("ATLAS_DIR", None)
    get_settings.cache_clear()


def _far_town(w, home, at_least=3):
    from atlas.travel import for_world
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


def test_an_army_marches_to_its_factions_fight_and_routs_the_defenders(world):
    from llm import mock
    from simulation.engine import branch_name, run_sync
    from simulation.models import ArbiterResult, ControlChange, ForecastRequest, RumorBatch
    from simulation.runs import registry
    w = WorldView(world.all_documents("main"), 10)
    far = _far_town(w, DOCKS)
    lances = _company(world, "The Grey Lances", GUILD, DOCKS, 300)
    guard = _company(world, "The Manor Guard", VANE, far, 60)
    eyes = _company(world, "Vane's Eyes", VANE, far, 4, kind="spies")  # spies stay out of the fighting

    def arbiter(intents, world_view, *, day, seed, round_no):
        from simulation.models import WorldEventDraft
        if round_no:
            return ArbiterResult(events=[])
        return ArbiterResult(events=[WorldEventDraft(
            title=f"The Guild takes {world_view.name(far)}", summary="The Guild's men take the town.",
            event_type="conflict", day=day, actor_ids=[GUILD], target_ids=[far, VANE], location_id=far,
            control_changes=[ControlChange(target_id=far, new_controller_id=GUILD)], witnesses=[GUILD, VANE])])

    old = mock.arbiter, mock.rumors
    mock.arbiter, mock.rumors = arbiter, lambda events, wv, *, seed, round_no: RumorBatch(rumors=[])
    try:
        req = ForecastRequest(session_number=31, start_day=10, end_day=11, forecast_days=14, session_summary="Quiet.")
        final = run_sync(registry.create(branch_name(31), req.model_dump()), store=world, settings=world.s)
    finally:
        mock.arbiter, mock.rumors = old
    branch = final["branch"]
    docs = world.all_documents(branch)
    fw = WorldView(docs)
    take = next(e for e in fw.of_type("Event") if e["name"].startswith("The Guild takes"))
    march = next(j for j in fw.of_type("JourneyEdge") if j["who"] == lances and j["to_place"] == far)
    assert take["in_world_start"] == march["in_world_end"] > 11  # the fight waits for the army
    assert lances in take["actors"]
    assert fw.saved(lances)["troops"] < 300 and fw.saved(guard)["troops"] < 60  # both sides lost men
    assert 300 - fw.saved(lances)["troops"] < 60 - fw.saved(guard)["troops"] + 30  # the winner lost fewer
    assert fw.saved(eyes)["troops"] == 4
    routed = min((j for j in fw.of_type("JourneyEdge") if j["who"] == guard), key=lambda j: j["in_world_start"])
    assert routed["to_place"] == MANOR and routed["in_world_start"] == take["in_world_start"]
    # the briefing tells it
    from graph.briefing import build_briefing
    br = build_briefing(world, "main", branch)
    row = next(c for c in br["shifts"]["companies"] if c["id"] == lances)
    assert row["troops_before"] == 300 and row["marches"][0]["to"]["id"] == far


def test_rivals_meeting_on_the_road_fight(world):
    from graph.companies import march
    from simulation import warfare
    w = WorldView(world.all_documents("main"))
    day = w.max_day()
    far = _far_town(w, DOCKS, at_least=4)
    a = _company(world, "The Ash Riders", GUILD, DOCKS, 200)
    v = _company(world, "The Vane Lances", VANE, far, 80)
    gone = march(world, a, far, "main", day)
    march(world, v, DOCKS, "main", day)
    end = gone["arrives"]  # they meet somewhere on the way
    w2, m, trav = _round(world, "main", day, end)
    hosts = []
    warfare.intercepts(m, trav, w2, day, end, lambda d: m.apply_event(d, 0, caused_by_ok=set()), hosts)
    hit = next(h for h in hosts if h["kind"] == "intercept")
    assert hit["winner"] == a and hit["loser"] == v  # the bigger company wins
    lost = [h for h in hosts if h["kind"] == "clash"]
    assert {h["who"] for h in lost} == {a, v}
    home = [h for h in hosts if h["kind"] == "march" and h["who"] == v]
    assert home and home[0]["to"] == MANOR and home[0]["set_out"] == hit["day"]
    assert day < hit["day"] < end
    assert not warfare.hostile(w2, GUILD, GUILD)  # friends don't fight


def test_upkeep_desertion_recruits_and_sightings(world):
    from graph.companies import march
    from simulation import warfare
    from simulation.models import WorldEventDraft
    w = WorldView(world.all_documents("main"))
    day = w.max_day()
    w2, m, trav = _round(world, "main", day, day + 7)
    # a faction that can't pay loses men
    vane = dict(w2.saved(VANE))
    m.put({**vane, "resources": 0, "treasury": 0})
    hosts = []
    warfare.upkeep(m, w2, day, day + 7, hosts)
    assert any(h["kind"] == "desertion" and m.cur(h["who"])["faction"] == VANE for h in hosts)
    guild = [h for h in hosts if h["kind"] == "upkeep" and h["faction"] == GUILD][0]
    assert guild["cost"] >= 1 and m.cur(GUILD)["treasury"] == guild["left"]
    # recruiting fills out a company
    before = {c["@id"]: c["troops"] for c in warfare.companies(m, day + 7, GUILD)}
    warfare.recruit(m, w2, WorldEventDraft(title="Recruits", summary="x", day=day + 3, actor_ids=[GUILD],
                                           location_id=DOCKS), "recruit", hosts)
    r = next(h for h in hosts if h["kind"] == "recruit")
    assert r["left"] == before[r["who"]] + r["gained"] and r["gained"] >= warfare.RECRUIT_MIN
    # towns along the road see the company pass
    far = _far_town(w, DOCKS, at_least=4)
    c = _company(world, "The Salt Wagons", GUILD, DOCKS, 20, kind="caravan")
    w3, m3, trav3 = _round(world, "main", day, day + 7)
    went = warfare.march(m3, trav3, c, far, day, "foot", report=hosts)
    assert went and went["arrives"] > day
    knowers = {k["agent_id"]: k["in_world_start"] for k in m3.pending.values()
               if k["@type"] == "EpistemicEdge" and k["fact_or_event_id"] == c}
    assert knowers and all(day <= d <= went["arrives"] for d in knowers.values())
    assert not any((w3.get(a) or {}).get("faction") == GUILD or a == GUILD for a in knowers)  # not its own side
