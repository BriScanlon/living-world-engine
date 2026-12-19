"""Living dungeons (simulation.dungeons): raiders fall on the nearest town, a lair whose master is slain scatters,
and an emptied dungeon gets new tenants of its kind."""
import json
import os
import uuid

import pytest

from graph.world import WorldView

TOWN = "Location/greywater"


def test_who_raids_by_their_names(monkeypatch):
    from simulation import dungeons
    monkeypatch.setattr(dungeons, "kind_of", lambda m, lair: None)  # not a dungeon the builder made
    for name in ("Orcs", "Orc War Band", "Hill Giants", "Goblin Warrior", "Bandit Captain"):
        assert dungeons.raiders(None, "x", [{"name": name}]), name
    for name in ("Gray Ooze", "Crystal Drakes", "Spirits of the Drowned Dead", "Zombie"):
        assert not dungeons.raiders(None, "x", [{"name": name}]), name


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
    import_world(st, p, slug="dungeons-test")
    yield st
    st._root().delete_database(st.db, team=st.team, force=True)
    os.environ.pop("ATLAS_DIR", None)
    get_settings.cache_clear()


def _round(st, lo, hi):
    from atlas import travel
    from simulation.mutations import Mutator
    w = WorldView(st.all_documents("main"), hi)
    return w, Mutator(w, "test", ("t", lo)), travel.for_world(w)


def _apply(m, reports):
    def go(d):
        rep = m.apply_event(d, len(reports), caused_by_ok=set())
        reports.append({**rep, "day": d.day, "event_type": d.event_type})
        return rep
    return go


def _dungeon(st, name, kind, dlon, day, monsters):
    """A dungeon of ``kind`` beside Greywater with one room, and its monsters in it: [(name, challenge, count)]."""
    from atlas.travel import for_world
    from graph import builders as b
    w = WorldView(st.all_documents("main"), day)
    lon, lat = for_world(w).coords(TOWN)
    d = b.entity("Location", name, start=0, session="test", location_type="dungeon", lon=lon + dlon, lat=lat,
                 tags=["dungeon", kind])
    room = b.entity("Location", f"{name} den", start=0, session="test", location_type="room", parent=d["@id"])
    mons = [b.entity("Monster", n, uid=f"{d['uid']}-{i}", start=0, session="test", location=room["@id"],
                     challenge=cr, count=c) for i, (n, cr, c) in enumerate(monsters)]
    st.upsert([d, room, *mons], "main", f"test: {name}")
    return d["@id"], room["@id"], [x["@id"] for x in mons]


def test_raiders_fall_on_the_nearest_town_and_it_comes_to_fear_them(world, monkeypatch):
    from simulation import dungeons, quests
    from simulation.spies import _holder
    monkeypatch.setattr(dungeons, "RAID", 1.0)
    monkeypatch.setattr(quests, "SPREAD", 0.01)  # the stronger side wins
    day = WorldView(world.all_documents("main")).max_day()
    warren, _, mons = _dungeon(world, "Snagtooth Warren", "warren", 0.1, day,
                               [("Goblin Warrior", "1/4", 400), ("Hobgoblin Warrior", "1/2", 40)])
    w, m, trav = _round(world, day, day + 7)
    assert dungeons.raiders(m, warren, [m.cur(x) for x in mons])
    hosts, reports = [], []
    dungeons.raid(m, trav, w, day, day + 7, "s", 0, _apply(m, reports), hosts)
    r = next(h for h in hosts if h["kind"] == "lair_raid" and h["lair"] == warren)
    assert r["won"] and r["town"] == TOWN
    ev = m.pending[r["event"]]
    assert ev["event_type"] == "conflict" and ev["location"] == TOWN
    holder = _holder(w, TOWN)
    if holder:
        assert any(d["@type"] == "DesireEdge" and d["kind"] == "FEARS" and d["from_id"] == holder
                   and d["target_id"] == warren for d in m.pending.values())
    # the raid is a fight at the town: its fortunes take the knock
    from simulation import economy
    assert economy.shocks(m, reports).get(TOWN, 0) <= -economy.FOUGHT_OVER
    # a crypt's dead don't raid
    crypt, _, dead = _dungeon(world, "Old Barrow", "crypt", -0.1, day, [("Zombie", "1/4", 50)])
    _, m2, _ = _round(world, day, day + 7)
    assert not dungeons.raiders(m2, crypt, [m2.cur(x) for x in dead])


def test_a_raid_driven_off_costs_the_raiders_their_weakest(world, monkeypatch):
    from simulation import dungeons, quests
    monkeypatch.setattr(dungeons, "RAID", 1.0)
    monkeypatch.setattr(quests, "SPREAD", 0.01)
    day = WorldView(world.all_documents("main")).max_day() + 20
    hideout, _, mons = _dungeon(world, "Thieves' Hole", "hideout", 0.12, day,
                                [("Bandit Captain", "2", 1), ("Bandit", "1/8", 1)])
    w, m, trav = _round(world, day, day + 7)
    for x in w.of_type("Monster"):  # only this lair raids
        if x["@id"] not in mons and x.get("in_world_end") is None:
            m.put({**w.saved(x["@id"]), "in_world_end": day})
    hosts, reports = [], []
    dungeons.raid(m, trav, w, day, day + 7, "s", 0, _apply(m, reports), hosts)
    r = next(h for h in hosts if h["kind"] == "lair_raid")
    assert not r["won"]
    assert m.cur(mons[1])["in_world_end"] is not None and m.cur(mons[0]).get("in_world_end") is None


def test_a_lair_whose_master_is_slain_scatters(world):
    from simulation import dungeons
    from simulation.models import WorldEventDraft
    day = WorldView(world.all_documents("main")).max_day() + 40
    den, _, (boss, wolf, rat) = _dungeon(world, "Grimfang Den", "lair", 0.3, day,
                                         [("Owlbear", "3", 1), ("Wolf", "1/4", 3), ("Giant Rat", "1/8", 6)])
    w, m, trav = _round(world, day, day + 7)
    hosts, reports = [], []
    apply = _apply(m, reports)
    apply(WorldEventDraft(title="A hunter kills a wolf", summary="One wolf falls.", event_type="conflict",
                          day=day + 1, killed_ids=[wolf], location_id=den))
    dungeons.scatter(m, w, day, day + 7, reports, apply, hosts)
    assert not hosts  # a wolf isn't the master
    apply(WorldEventDraft(title="The owlbear slain", summary="Hunters kill the owlbear.", event_type="conflict",
                          day=day + 2, killed_ids=[boss], location_id=den))
    dungeons.scatter(m, w, day, day + 7, reports, apply, hosts)
    s = next(h for h in hosts if h["kind"] == "scattered")
    assert s["lair"] == den and s["fled"] == [rat]
    assert m.cur(rat)["in_world_end"] == day + 2 and m.cur(rat)["ended_by_event"] == s["event"]


def test_an_emptied_dungeon_gets_new_tenants_of_its_kind(world, monkeypatch):
    from dungeon.kinds import KINDS
    from simulation import dungeons
    monkeypatch.setattr(dungeons, "RESTOCK", 1.0)
    day = WorldView(world.all_documents("main")).max_day() + 60
    warren, room, mons = _dungeon(world, "Empty Warren", "warren", -0.3, day, [("Goblin Warrior", "1/4", 8)])
    w0 = WorldView(world.all_documents("main"), day)
    world.upsert([{**w0.saved(mons[0]), "in_world_end": day}], "main", "test: the goblins are cleared out")
    # too soon
    w, m, _ = _round(world, day + 5, day + 12)
    hosts = []
    dungeons.restock(m, w, day + 5, day + 12, "s", 0, _apply(m, []), hosts)
    assert not [h for h in hosts if h["lair"] == warren]
    # a month on, something moves in: creatures a warren has, in its room
    lo = day + dungeons.RESTOCK_DAYS + 1
    w, m, _ = _round(world, lo, lo + 7)
    dungeons.restock(m, w, lo, lo + 7, "s", 0, _apply(m, []), hosts)
    h = next(h for h in hosts if h["lair"] == warren)
    names = {n.lower() for n in KINDS["warren"]["denizens"] + KINDS["warren"]["bosses"]}
    new = [m.cur(x) for x in h["monsters"]]
    assert new and all(x["location"] == room and x["in_world_start"] > lo for x in new)
    assert all(any(x["name"].lower().endswith(n) for n in names) for x in new)
    assert m.pending[h["event"]]["event_type"] == "world"
    # a dungeon the DM left empty stays empty
    from graph import builders as b
    bare = b.entity("Location", "Bare Hall", start=0, session="test", location_type="dungeon", tags=["dungeon", "crypt"])
    world.upsert([bare], "main", "test: an empty dungeon")
    w, m, _ = _round(world, lo, lo + 7)
    hosts = []
    dungeons.restock(m, w, lo, lo + 7, "s", 1, _apply(m, []), hosts)
    assert not [x for x in hosts if x["lair"] == bare["@id"]]
