"""Adventuring parties (simulation.quests): an idle party picks a lair it can beat (sooner one somebody fears),
marches there and fights: won, the monsters die and the loot is its leader's; lost, it loses men, maybe one of its
own, and falls back home."""
import json
import os
import uuid

import pytest

from graph.world import WorldView

VANE, HAG, MARSH = "Faction/house-vane", "Monster/the-blackfen-hag", "Location/blackfen-marsh"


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
    import_world(st, p, slug="quests-test")
    yield st
    st._root().delete_database(st.db, team=st.team, force=True)
    os.environ.pop("ATLAS_DIR", None)
    get_settings.cache_clear()


def _round(st, lo, hi):
    from atlas import travel
    from simulation.mutations import Mutator
    w = WorldView(st.all_documents("main"), hi)
    return w, Mutator(w, "test", ("t", lo)), travel.for_world(w)


def _party(st, name, where, troops, **more):
    from graph.edit import add
    return add(st, "Company", {"name": name, "company_kind": "adventurers", "troops": troops, "location": where,
                               **more}, "main")["id"]


def test_a_party_goes_after_a_lair_and_clears_it(world, monkeypatch):
    from graph import builders as b
    from simulation import quests
    monkeypatch.setattr(quests, "SPREAD", 0.01)  # the stronger side wins
    w = WorldView(world.all_documents("main"))
    day = w.max_day()
    loot = b.entity("Item", "The Hag's Lantern", start=0, location=MARSH, session="test")
    world.upsert([loot], "main", "test: loot in the marsh")
    lead = world_add_person(world, "Ser Odo", "Location/greywater", 5)
    party = _party(world, "The Red Hand", "Location/greywater", 150, leader=lead)
    w2, m, trav = _round(world, day, day + 14)  # the Blackfen is marsh: a slow week's walk (atlas.terrain)
    hosts = []
    quests.adventure(m, trav, w2, day, day + 14, "s", 0, lambda d: m.apply_event(d, 0, caused_by_ok=set()), hosts)
    went = next(h for h in hosts if h["kind"] == "march")
    assert went["who"] == party and went["to"] == MARSH
    q = next(h for h in hosts if h["kind"] == "quest")
    assert q["won"] and q["slain"] == [HAG] and q["day"] == went["arrives"]
    assert m.pending[HAG]["in_world_end"] == q["day"]  # the hag is dead
    owns = [e for e in m.pending.values() if e["@type"] == "ControlEdge" and e["target_id"] == loot["@id"]]
    assert owns and owns[0]["from_id"] == lead and owns[0]["kind"] == "OWNS"
    assert m.pending[party]["troops"] < 150


def world_add_person(st, name, where, level):
    from graph.edit import add
    return add(st, "Character", {"name": name, "location": where, "level": level, "role": "adventurer"}, "main")["id"]


def test_a_beaten_party_loses_one_of_its_own_and_goes_home(world, monkeypatch):
    from graph.edit import add
    from simulation import quests
    monkeypatch.setattr(quests, "SPREAD", 0.01)
    monkeypatch.setattr(quests, "DEATH", 1.0)
    w = WorldView(world.all_documents("main"))
    day = w.max_day()
    ogre = add(world, "Monster", {"name": "The Mill Ogre", "location": "Location/blackfen-marsh", "challenge": "2"}, "main")["id"]
    kid = world_add_person(world, "Pip", MARSH, 1)
    party = _party(world, "The Green Boys", MARSH, 2, faction=VANE, leader=kid)
    w2, m, trav = _round(world, day, day + 7)
    hosts = []
    quests.adventure(m, trav, w2, day, day + 7, "s", 0, lambda d: m.apply_event(d, 0, caused_by_ok=set()), hosts)
    q = next(h for h in hosts if h["kind"] == "quest" and h["who"] == party)
    assert not q["won"] and q["day"] == day + 1
    assert m.pending[kid]["in_world_end"] == day + 1          # Pip didn't come back
    assert q["slain"] == [] and ogre not in m.pending or m.pending[ogre].get("in_world_end") != day + 1  # it lives
    home = next(h for h in hosts if h["kind"] == "march" and h["who"] == party)
    assert home["to"] == "Location/vane-manor"


def test_a_bounty_draws_a_party_past_a_nearer_lair(world):
    from graph import builders as b
    from simulation import quests
    w = WorldView(world.all_documents("main"))
    day = w.max_day()
    w2, m, trav = _round(world, day, day + 7)
    c = {"@id": "Company/x", "@type": "Company", "name": "X", "troops": 500, "location": "Location/greywater"}
    m.put({**c, "in_world_start": 0})
    dens = {"Location/near": [{"@id": "Monster/a", "@type": "Monster", "name": "A", "challenge": "1"}],
            "Location/far": [{"@id": "Monster/b", "@type": "Monster", "name": "B", "challenge": "1"}]}
    days = {"Location/near": 2, "Location/far": 3}
    trav.days = lambda a, l, pace: days[l]
    w2.known_ids = lambda who: {"Location/near", "Location/far"}  # both talked of in town
    assert quests.choose(m, trav, w2, c, dens, set(), day) == "Location/near"
    assert quests.choose(m, trav, w2, c, dens, {"Monster/b"}, day) == "Location/far"  # 3 x 0.5 < 2
