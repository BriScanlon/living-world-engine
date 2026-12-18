"""Treasure and magic (simulation.treasure): hoards brought home and spent, the trove share, magic seized where it's
shunned, boom prices, lairs weighing on towns and setting on caravans, and the black market for magic."""
import json
import os
import uuid

import pytest

from graph.world import WorldView

VANE, GUILD = "Faction/house-vane", "Faction/the-ashen-guild"
MARSH, TOWN = "Location/blackfen-marsh", "Location/greywater"


# ------------------------------------------------------------------ pure
def test_magic_items_tiers_and_roads():
    from simulation import treasure
    assert treasure.is_magic({"item_type": "magic item"}) and treasure.is_magic({"rarity": "Rare"})
    assert treasure.is_magic({"srd_ref": "srd:adamantine-armor"})
    assert not treasure.is_magic({"item_type": "coins"}) and not treasure.is_magic(None)
    w = WorldView([{"@id": "Monster/a", "@type": "Monster", "name": "A", "challenge": "2"},
                   {"@id": "Monster/b", "@type": "Monster", "name": "B", "challenge": "12"}], 0)
    assert treasure.tier_of(w, [w.get("Monster/a")]) == 1
    assert treasure.tier_of(w, [w.get("Monster/a"), w.get("Monster/b")]) == 3
    road = [[0.0, 0.0], [1.0, 0.0]]  # ~111 km along the equator
    assert treasure._near_road(road, (0.5, 0.05), 10)        # ~5.5 km off its middle
    assert not treasure._near_road(road, (0.5, 0.5), 10)     # ~55 km off


# ------------------------------------------------------------------ in a world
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
    import_world(st, p, slug="treasure-test")
    yield st
    st._root().delete_database(st.db, team=st.team, force=True)
    os.environ.pop("ATLAS_DIR", None)
    get_settings.cache_clear()


def _round(st, lo, hi):
    from atlas import travel
    from simulation.mutations import Mutator
    w = WorldView(st.all_documents("main"), hi)
    return w, Mutator(w, "test", ("t", lo)), travel.for_world(w)


def test_a_cleared_lair_s_coin_comes_home_the_holder_takes_its_share_and_magic_where_shunned(world, monkeypatch):
    from graph import builders as b
    from graph.edit import add
    from simulation import economy, quests, treasure
    from simulation.spies import _holder
    monkeypatch.setattr(quests, "SPREAD", 0.01)  # the stronger side wins
    w = WorldView(world.all_documents("main"))
    day = w.max_day()
    holder = _holder(WorldView(world.all_documents("main"), day), MARSH)
    assert holder, "the marsh should have a holder (its province's)"
    f = WorldView(world.all_documents("main"), day).saved(holder)
    world.upsert([{**f, "magic": "shunned"}], "main", "test: the marsh's holder shuns magic")
    wand = b.entity("Item", "Wand of the Fen", start=0, location=MARSH, session="test", rarity="Uncommon")
    pot = b.entity("Item", "Iron Pot", start=0, location=MARSH, session="test")
    world.upsert([wand, pot], "main", "test: loot in the marsh")
    lead = add(world, "Character", {"name": "Ser Odo", "location": TOWN, "level": 5, "role": "adventurer"}, "main")["id"]
    party = add(world, "Company", {"name": "The Red Hand", "company_kind": "adventurers", "troops": 150,
                                   "location": TOWN, "leader": lead, "faction": GUILD}, "main")["id"]
    w2, m, trav = _round(world, day, day + 14)
    hosts = []
    quests.adventure(m, trav, w2, day, day + 14, "s", 0, lambda d: m.apply_event(d, 0, caused_by_ok=set()), hosts)
    q = next(h for h in hosts if h["kind"] == "quest")
    assert q["won"]
    owner = {e["target_id"]: e["from_id"] for e in m.pending.values() if e["@type"] == "ControlEdge"}
    assert owner[pot["@id"]] == lead and owner[wand["@id"]] == holder  # the crown took the wand
    h = next(x for x in hosts if x["kind"] == "hoard")
    assert h["who"] == party and h["gp"] > 0
    if holder != GUILD:
        assert h["trove"] == round(h["gp"] * treasure.TROVE) and h["holder"] == holder
    if h["spent"]:
        sale = m.pending[h["event"]]
        assert sale["event_type"] == "sale" and "hoard" in sale["tags"] and economy.paid(sale) == h["spent"]
        assert sale["location"] == h["town"]
    # the round pays it: the hoard less the share to the guild, the share to the holder
    from simulation import warfare
    seen = {}
    monkeypatch.setattr(warfare, "upkeep", lambda *a, income=None, **k: seen.update(income or {}))
    base = {}
    economy.step(m, trav, w2, day, day + 14, "s", 0, [], lambda d: m.apply_event(d, 9, caused_by_ok=set()), [])
    base.update(seen)
    seen.clear()
    economy.step(m, trav, w2, day, day + 14, "s", 0, [], lambda d: m.apply_event(d, 9, caused_by_ok=set()), [h])
    assert seen[GUILD] == pytest.approx(base.get(GUILD, 0) + h["gp"] - h["trove"])
    if h["trove"]:
        assert seen[holder] == pytest.approx(base.get(holder, 0) + h["trove"])


def test_loot_coin_spent_in_a_town_puts_its_prices_up(world):
    from atlas import shops
    from simulation import economy, treasure
    w = WorldView(world.all_documents("main"))
    day = w.max_day()
    w = WorldView(world.all_documents("main"), day)
    town = w.get(TOWN)
    assert treasure.boom(w, town, day) == 0
    before = shops.for_place(world, TOWN, "main", day)
    can = economy.liquidity(w, town, day)
    economy.sell(world, TOWN, int(can), "a dragon's teeth", day=day)
    w2 = WorldView(world.all_documents("main"), day)
    up = treasure.boom(w2, w2.get(TOWN), day)
    assert up == pytest.approx(treasure.BOOM_MAX, abs=0.01)
    after = shops.for_place(world, TOWN, "main", day)
    assert after["boom"] == up and after["price_change"] > before["price_change"]


def test_magic_is_sold_only_on_the_black_market_where_it_is_shunned(world):
    from simulation import economy
    from simulation.spies import _holder
    w = WorldView(world.all_documents("main"))
    day = w.max_day()
    w = WorldView(world.all_documents("main"), day)
    town = next(l["@id"] for l in sorted(w.of_type("Location"), key=lambda l: l["@id"])
                if l["@id"] != TOWN and not l.get("parent") and l.get("location_type") in ("town", "city")
                and (l.get("population") or 0) > 500 and _holder(w, l["@id"]))
    holder = _holder(w, town)
    world.upsert([{**w.saved(holder), "magic": "shunned"}], "main", "test: the town's holder shuns magic")
    with pytest.raises(ValueError, match="black market"):
        economy.sell(world, town, 10, "a wand", day=day, magic=True)
    got = economy.sell(world, town, 10, "a wand", day=day, magic=True, black_market=True)
    assert got["black_market"] and got["prosperity"] is None and got["toll"] is None
    ev = WorldView(world.all_documents("main")).get(got["event"])
    assert ev["visibility"] == "secret" and "black market" in ev["tags"]
    if got["caught"]:
        assert got["event"] in WorldView(world.all_documents("main"), day).known_ids(holder)
    world.upsert([{**WorldView(world.all_documents("main"), day).saved(holder), "magic": "open"}], "main", "test: open")
    assert economy.sell(world, town, 10, "a wand", day=day, magic=True)["attitude"] == "open"


def test_a_lair_weighs_on_towns_near_it_and_sets_on_caravans_passing(world):
    from atlas.travel import for_world
    from graph.edit import add
    from simulation import economy, treasure
    w = WorldView(world.all_documents("main"))
    day = w.max_day()
    w = WorldView(world.all_documents("main"), day)
    lon, lat = for_world(w).coords(TOWN)
    den = add(world, "Location", {"name": "Wolf Barrow", "location_type": "cave", "lon": lon + 0.1, "lat": lat},
              "main")["id"]
    add(world, "Monster", {"name": "Dire Wolves", "location": den, "challenge": "1"}, "main")
    _, m, trav = _round(world, day, day + 5)
    pull = treasure.menace(m, trav, day)
    assert pull.get(TOWN, 0) <= -treasure.LAIR_WEIGH
    # a province's wilds are roaming beasts, not a lair: they weigh on nobody
    wild = add(world, "Location", {"name": "Wilds of Test", "location_type": "wilderness", "lon": lon - 0.1,
                                   "lat": lat}, "main")["id"]
    add(world, "Monster", {"name": "Wild Boars", "location": wild, "challenge": "1"}, "main")
    sewer = add(world, "Location", {"name": "Under-Greywater", "location_type": "sewer", "parent": TOWN}, "main")["id"]
    add(world, "Monster", {"name": "Sewer Rats", "location": sewer, "challenge": "1"}, "main")
    spots = treasure._lair_spots(_round(world, day, day + 5)[1], trav, day)
    assert den in spots and wild not in spots and sewer not in spots  # nor a town's own vermin
    # a caravan leg whose road passes the barrow: set on for some seed, its load lost
    j = {"@id": "JourneyEdge/test-leg", "@type": "JourneyEdge", "who": "Company/x", "from_place": TOWN,
         "to_place": "Location/somewhere", "route": json.dumps([[lon - 0.5, lat], [lon + 0.6, lat]])}
    hits = [s for s in range(40) if treasure.ambushed(m, trav, j, day + 3, s, 0) == den]
    assert hits and len(hits) < 40
    far = {**j, "route": json.dumps([[lon - 0.5, lat + 2], [lon + 0.6, lat + 2]])}
    assert not any(treasure.ambushed(m, trav, far, day + 3, s, 0) for s in range(40))
    # fortunes settle lower beside it
    hosts = []
    d = m.cur(TOWN)
    m.put({**d, "prosperity": economy.BASELINE})
    economy.fortunes(m, w, day, day + 5, {}, lambda x: m.apply_event(x, 0, caused_by_ok=set()), hosts, pull)
    assert m.cur(TOWN)["prosperity"] < economy.BASELINE
