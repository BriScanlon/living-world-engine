"""The economy, phase 1 (simulation.economy, atlas.shops): prosperity bands, shocks and recovery, taxes in and
upkeep out by the day, caravans that trade and can be plundered, shop sheets, and selling loot."""
import json
import os
import uuid

import pytest

from graph.world import WorldView

GUILD, VANE = "Faction/the-ashen-guild", "Faction/house-vane"
TOWN, DOCKS, MANOR = "Location/greywater", "Location/greywater-docks", "Location/vane-manor"


# ------------------------------------------------------------------ pure
def test_bands_drift_and_rounding():
    from simulation import economy as e
    assert [e.band(p) for p in (None, 0, 19, 20, 44, 45, 74, 75, 100)] == \
        ["steady", "ruined", "ruined", "poor", "poor", "steady", "steady", "thriving", "thriving"]
    assert e.drift(30, 3) == 33 and e.drift(59, 10) == e.BASELINE      # recovers, never past the baseline
    assert e.drift(90, 4) == 89 and e.drift(61, 40) == e.BASELINE      # fades slowly from above
    # a tax burden moves where places settle: war footing makes them poor in the end
    assert e.drift(60, 10, e.BASELINE + e.BURDENS["war"][1]) == 58 and e.drift(40, 50, 35) == 35
    # gold and means: a log scale, each way
    assert e.means(9000) == 39 and e.means(100_000) == 60 and e.means(3_000_000) == 90
    assert all(abs(e.means(e.gp_of_means(r)) - r) <= 0 for r in range(0, 101))
    assert e.treasury_of({"treasury": 1234, "resources": 90}) == 1234          # gold wins
    assert e.treasury_of({"resources": 60}) == e.gp_of_means(60)               # else from its means
    assert e.treasury_of({}, income_day=100) == 100 * e.START_DAYS              # else months of income
    # a point of a forecast's resource change is the same share of any purse
    small, big = e.shift_means({"treasury": 10_000}, 1), e.shift_means({"treasury": 1_000_000}, 1)
    assert small["treasury"] / 10_000 == pytest.approx(big["treasury"] / 1_000_000, rel=0.02)
    assert e.shift_means({"treasury": 500}, -100)["treasury"] == 0
    assert e.gp_between(1, 1) == e.CARAVAN_MIN_GP and e.gp_between(10**6, 10**6) == e.CARAVAN_MAX_GP
    # a steady realm keeps about a soldier per 70 people
    assert 60 < e.SOLDIER_GP_DAY / e.TAX_GP_PER_HEAD_DAY < 80


def test_a_shop_sheet_is_seeded_and_follows_the_towns_fortunes():
    from atlas import shops
    town = {"@id": "Location/x", "name": "Xen", "location_type": "town", "population": 3000, "province": "Province/p"}
    prov = {"@id": "Province/p", "population": 40000}
    a = shops.sheet(town, prov, 4, day=10)
    assert a == shops.sheet(town, prov, 4, day=10)                     # the same sheet every time
    assert a["catchment"] == 3000 + 3000                               # a share of the countryside, capped at 1x
    kinds = {k["kind"]: k for k in a["kinds"]}
    assert kinds["tavern"]["count"] in (7, 8) and len(kinds["tavern"]["shops"]) == shops.SHOWN  # its own people
    assert kinds["smithy"]["count"] == 4                                # and the countryside's
    assert "bookseller" not in kinds or kinds["bookseller"]["count"] == 1
    ruined = shops.sheet({**town, "prosperity": 5}, prov, 4, day=10)
    rich = shops.sheet({**town, "prosperity": 90}, prov, 4, day=10)
    lines = lambda s: sum(len(x["stock"]) for k in s["kinds"] for x in k["shops"])
    assert lines(ruined) < lines(rich)                                 # less on the shelves
    first = lambda s: s["kinds"][0]["shops"][0]
    assert first(ruined)["markup"] > first(rich)["markup"] + 0.5       # and it asks more
    hamlet = shops.sheet({**town, "population": 30, "location_type": "hamlet"}, None, 1, day=10)
    assert sum(k["count"] for k in hamlet["kinds"]) <= 2               # a hamlet buys at a market town
    spec = shops.spec_for(first(a), town)
    assert spec["place"]["parent"] == town["@id"] and spec["place"]["location_type"] == "shop"
    assert spec["ruler"]["name"] == first(a)["keeper"] and len(spec["things"]) == len(first(a)["stock"])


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
    import_world(st, p, slug="economy-test")
    yield st
    st._root().delete_database(st.db, team=st.team, force=True)
    os.environ.pop("ATLAS_DIR", None)
    get_settings.cache_clear()


def _round(st, lo, hi, branch="main"):
    from atlas import travel
    from simulation.mutations import Mutator
    w = WorldView(st.all_documents(branch), hi)
    return w, Mutator(w, "test", ("t", lo)), travel.for_world(w)


def _apply(m, out):
    def apply(d):
        rep = m.apply_event(d, 3000 + len(out), caused_by_ok=set())
        out.append({**rep, "event_type": d.event_type, "day": d.day})
        return rep
    return apply


def _company(st, name, faction, where, troops, kind="army", **more):
    from graph.edit import add
    return add(st, "Company", {"name": name, "company_kind": kind, "faction": faction, "troops": troops,
                               "location": where, **more}, "main")["id"]


def _far_town(w, home, at_least=3):
    from atlas.travel import for_world
    t = for_world(w)
    towns = [l for l in w.of_type("Location") if l.get("source_session", "").startswith("import/")
             and l.get("location_type") in ("town", "city", "capital")]
    return min((t.days(home, l["@id"], "foot"), l["@id"]) for l in towns if t.days(home, l["@id"], "foot") >= at_least)[1]


def test_holders_take_taxes_and_pay_their_troops_by_the_day(world):
    from simulation import economy, warfare
    w0 = WorldView(world.all_documents("main"))
    day = w0.max_day()
    w, m, _ = _round(world, day, day + 6)
    income = economy.taxes(m, w, day, day + 6)
    assert income and all(gp > 0 for gp in income.values())
    rich = max(income, key=income.get)
    # twice as long a round: twice the taxes
    assert economy.taxes(m, w, day, day + 12)[rich] == pytest.approx(2 * income[rich])
    # a ruined place pays a fifth of what it did
    town = next(p for p in economy.settlements(m, day + 6) if p.get("population"))
    side = economy.holder_of(m, economy._holders(m, w, day + 6), town)
    if side:
        before = economy.taxes(m, w, day, day + 6)[side]
        warfare._set(m, warfare.stored(m, town["@id"]), prosperity=5)
        after = economy.taxes(m, w, day, day + 6)[side]
        share = town["population"] * economy.TAX_GP_PER_HEAD_DAY * 6
        assert before - after == pytest.approx(share * (1 - economy.RATE["ruined"]))
        # a heavier burden: half as much again
        f = warfare.stored(m, side)
        warfare._set(m, f, tax_burden="heavy")
        assert economy.taxes(m, w, day, day + 6)[side] == pytest.approx(after * 1.5)
        warfare._set(m, warfare.stored(m, side), tax_burden=None)
    # upkeep: per day, with the income in; caravans pay no soldiers' wages
    hosts = []
    _company(world, "Iron Hundred", GUILD, DOCKS, 500)
    _company(world, "Guild Wagons", GUILD, DOCKS, 400, kind="caravan")
    w, m, _ = _round(world, day, day + 5)
    have = economy.treasury_of(m.cur(GUILD))
    warfare.upkeep(m, w, day, day + 5, hosts, income={GUILD: 1000}, seed="s", round_no=0)
    up = next(h for h in hosts if h["kind"] == "upkeep" and h["faction"] == GUILD)
    assert up["income"] == 1000 and up["cost"] == 500                   # 500 x 0.2 gp x 5 days, in gold
    g = m.cur(GUILD)
    assert g["treasury"] == have + 500 == up["left"] and g["resources"] == economy.means(g["treasury"])
    # an elite guard costs its own wage
    hosts = []
    _company(world, "Gilded Guard", GUILD, DOCKS, 100, wage=2.0)
    w, m, _ = _round(world, day, day + 5)
    warfare.upkeep(m, w, day, day + 5, hosts)
    assert next(h for h in hosts if h["kind"] == "upkeep" and h["faction"] == GUILD)["cost"] == 500 + 1000


def test_fights_and_conquest_knock_a_town_down_it_recovers_and_a_new_band_is_news(world):
    from simulation import economy
    from simulation.models import WorldEventDraft
    day = WorldView(world.all_documents("main")).max_day()
    w, m, _ = _round(world, day, day + 3)
    reports = []
    apply = _apply(m, reports)
    rep = apply(WorldEventDraft(title="Riot on the docks", summary="x", event_type="conflict", day=day + 1,
                                location_id=DOCKS, actor_ids=[GUILD]))
    shocks = economy.shocks(m, reports)
    assert shocks[m.settlement(DOCKS)] == -economy.FOUGHT_OVER
    hosts = []
    economy.fortunes(m, w, day, day + 3, {TOWN: -economy.FOUGHT_OVER - economy.TAKEN}, apply, hosts)
    p = m.cur(TOWN)["prosperity"]
    assert p == economy.BASELINE - 35                                  # steady -> poor
    news = [r for r in reports if r["event"] != rep["event"]]
    assert len(news) == 1 and "hard times" in m.cur(news[0]["event"])["name"]
    # it recovers a day at a time, without news inside a band
    w2 = w
    hosts = []
    economy.fortunes(m, w2, day + 3, day + 6, {}, apply, hosts)
    assert m.cur(TOWN)["prosperity"] == p + 3 and len(reports) == 2


def test_caravans_trade_between_their_seat_and_a_town_and_can_be_plundered(world):
    from simulation import economy, warfare
    w0 = WorldView(world.all_documents("main"))
    day = w0.max_day()
    far = _far_town(w0, DOCKS)
    wagons = _company(world, "Salt Wagons", GUILD, DOCKS, 12, kind="caravan", trade_with=far)
    w, m, trav = _round(world, day, day + 30)
    hosts = []
    economy.set_out(m, trav, day, hosts)
    c = warfare.stored(m, wagons)
    assert c.get("trade_with") == far, c
    assert any(x["@id"] == wagons for x in warfare.companies(m, day)), (c, day)
    went = next(h for h in hosts if h["kind"] == "march" and h["who"] == wagons)
    assert went["to"] == far
    # the leg ends inside a later round: takings to the guild, both ends lifted
    gp, lift = economy.trips(m, went["arrives"] - 1, went["arrives"], hosts)
    assert gp[GUILD] == pytest.approx(economy.takings(m, DOCKS, far))
    assert lift[far] == economy.TRADE and lift[m.settlement(DOCKS)] == economy.TRADE
    # back at the far end and idle: it heads home
    m.put({**warfare.stored(m, wagons), "location": far})
    hosts2 = []
    economy.set_out(m, trav, went["arrives"], hosts2)
    back = next(h for h in hosts2 if h["kind"] == "march")
    assert m.settlement(back["to"]) == m.settlement(DOCKS)
    # caught on the road: the trip's takings go to whoever beat it
    j = next(x for x in m.pending.values() if x["@type"] == "JourneyEdge" and x["who"] == wagons
             and x["in_world_start"] == went["arrives"])
    m.put({**j, "in_world_end": went["arrives"] + 1, "ended_by_event": "Event/ambush"})
    raiders = _company(world, "Reavers", VANE, MANOR, 30, kind="warband")
    hosts3 = [{"kind": "intercept", "winner": raiders, "loser": wagons, "day": went["arrives"] + 1}]
    m.put(WorldView(world.all_documents("main")).saved(raiders))
    gp, lift = economy.trips(m, went["arrives"], went["arrives"] + 1, hosts3)
    assert gp == {VANE: pytest.approx(economy.takings(m, far, DOCKS))} and not lift
    assert any(h["kind"] == "plundered" and h["by"] == VANE for h in hosts3)


def test_a_mock_forecast_runs_the_economy_and_the_briefing_shows_it(world):
    from graph.briefing import build_briefing
    from simulation.engine import branch_name, run_sync
    from simulation.models import ForecastRequest
    from simulation.runs import registry
    day = WorldView(world.all_documents("main")).max_day()
    req = ForecastRequest(session_number=41, start_day=day, end_day=day + 1, forecast_days=12,
                          session_summary="The party rests in Greywater.")
    final = run_sync(registry.create(branch_name(41), req.model_dump()), store=world, settings=world.s)
    br = build_briefing(world, "main", final["branch"])
    assert "prosperity" in br["shifts"]
    trade = [t for t in br["shifts"]["trade"] if t["caravan"]["name"] == "Salt Wagons"]
    assert trade and trade[0]["gp"] >= economy_min()        # the guild's caravan set out on its trade
    after = WorldView(world.all_documents(final["branch"])).saved(GUILD)
    assert after.get("treasury") is not None and after["resources"] == economy_means(after["treasury"])
    money = next((r for r in br["shifts"]["resources"] if r["faction"] == after["name"]), None)
    assert money and money["gp_after"] == after["treasury"]


def economy_means(gp):
    from simulation.economy import means
    return means(gp)


def economy_min():
    from simulation.economy import CARAVAN_MIN_GP
    return CARAVAN_MIN_GP


def test_shops_of_a_town_and_one_made_real(world):
    from atlas import shops
    s = shops.for_place(world, TOWN)
    assert s["kinds"] and s == shops.for_place(world, TOWN)
    first = s["kinds"][0]["shops"][0]
    made = shops.real(world, TOWN, first["kind"], first["index"])
    w = WorldView(world.all_documents("main"))
    shop = next(l for l in w.of_type("Location") if l.get("parent") == TOWN and l["name"] == first["name"])
    assert shop["location_type"] == "shop"
    keeper = next(c for c in w.of_type("Character") if c["name"] == first["keeper"])
    assert keeper["location"] == shop["@id"]
    assert len([i for i in w.of_type("Item") if i.get("location") == shop["@id"]]) == len(first["stock"])
    assert made["day"] == s["day"]
    with pytest.raises(ValueError):
        shops.for_place(world, shop["@id"])                            # a shop has no shops


def test_the_party_sells_loot_until_the_town_runs_out_of_coin(world):
    from simulation import economy
    w = WorldView(world.all_documents("main"))
    town = w.saved(TOWN)
    can = economy.liquidity(w, w.get(TOWN), w.max_day())
    assert can > 0
    first = economy.sell(world, TOWN, int(can // 2), "a silver chalice")
    w2 = WorldView(world.all_documents("main"))
    assert economy.prosperity_of(w2.saved(TOWN)) == min(100, economy.prosperity_of(town) + economy.SOLD)
    assert economy.sold_lately(w2, TOWN, w2.max_day()) == int(can // 2)
    assert first["left"] == int(can - can // 2)
    with pytest.raises(ValueError, match="can pay"):
        economy.sell(world, TOWN, int(can), "a dragon's hoard")


def test_the_ledger_shows_fortunes_taxes_and_each_factions_purse(world):
    from graph.codex import codex
    from simulation import economy
    from atlas.service import atlas_state, place_detail
    w = WorldView(world.all_documents("main"), None)
    w = WorldView(world.all_documents("main"), w.max_day())
    led = economy.ledger(w)
    town = led["places"][TOWN]
    assert town["band"] == economy.band(w.get(TOWN).get("prosperity")) and town["tax_gp_day"] >= 0
    # a faction's income is the taxes of the places it holds, royalties on their output and other income; wages
    # are its troops' (caravans excluded)
    for fid, f in led["factions"].items():
        taxed = sum(p.get("tax_gp_day", 0) for p in led["places"].values() if p.get("holder") == fid)
        assert f["taxes_gp_day"] == pytest.approx(taxed, abs=0.2 * max(1, f["taxed_places"]))
        assert f["income_gp_day"] == pytest.approx(f["taxes_gp_day"] + f["royalties_gp_day"] + f["other_gp_day"], abs=0.2)
        pay = sum(c["troops"] * economy.wage_of(c) for c in w.of_type("Company")
                  if c.get("faction") == fid and c.get("company_kind") != "caravan" and c.get("troops"))
        assert f["wages_gp_day"] == pytest.approx(pay, abs=0.1)
        assert (f["days_left"] is None) == (f["net_gp_day"] >= 0)
    g = led["factions"][GUILD]
    assert g["troops"] >= 600 and g["caravans"] >= 1        # the Iron Hundred, the Gilded Guard, the Guild Wagons
    assert g["wages_gp_day"] >= 500 * 0.2 + 100 * 2.0
    # the same numbers in the Codex, on the faction's card and on the map
    row = next(r for r in codex(w, "factions") if r["id"] == GUILD)
    assert row["net_gp_day"] == g["net_gp_day"] and row["treasury_gp"] == g["treasury_gp"]
    assert next(r for r in codex(w, "places") if r["id"] == TOWN)["fortunes"] == town["band"]
    assert place_detail(world, GUILD)["purse"]["wages_gp_day"] == g["wages_gp_day"]
    st = atlas_state(world)
    assert next(f for f in st["places"]["features"] if f["properties"]["id"] == TOWN)["properties"]["fortunes"] == town["band"]
    assert all("fortunes" in p for p in st["provinces"].values())
    party = atlas_state(world, view="party")                # the party doesn't see the books
    assert all(f["properties"].get("fortunes") is None for f in party["places"]["features"])



def test_provinces_produce_from_their_land_and_holders_take_royalties(world):
    from atlas import resources
    from atlas.service import place_detail
    from graph.edit import add
    from simulation import economy
    w = WorldView(world.all_documents("main"))
    w = WorldView(world.all_documents("main"), w.max_day())
    made = economy.production(w)
    assert made, "the sample atlas's provinces should produce something"
    pid, out = max(made.items(), key=lambda kv: sum(kv[1].values()))
    led = economy.ledger(w)
    holder = led["places"][pid]["holder"]
    assert led["places"][pid]["output"] == out and led["places"][pid]["known_for"] in resources.MATERIALS
    if holder:
        assert led["factions"][holder]["royalties_gp_day"] >= resources.royalty(out) - 0.1
        assert led["factions"][holder]["income_gp_day"] >= led["factions"][holder]["royalties_gp_day"]
    card = place_detail(world, pid)
    assert card["output"]["made"] == out
    # a mine the DM marks adds its metal to the province, and the round pays its holder a fifth of it
    prov = w.get(pid)
    add(world, "Location", {"name": "The Deepdelve", "location_type": "mine", "produces": "silver",
                            "province": pid, "lon": prov.get("lon"), "lat": prov.get("lat")}, "main")
    w2 = WorldView(world.all_documents("main"), w.max_day())
    assert economy.production(w2)[pid]["silver"] >= out.get("silver", 0) + resources.WORKING_GP * 0.2 - 0.1
    _, m, _ = _round(world, w.max_day(), w.max_day() + 2)
    paid = economy.royalties(m, w2, w.max_day(), w.max_day() + 2)
    if holder:
        assert paid[holder] >= 2 * resources.royalty(economy.production(w2)[pid]) - 0.5
    # agents see what the provinces they hold produce
    if holder:
        held = [c for c in w2.agent_context(holder)["controls"] if c["target_id"] == pid]
        assert held and held[0]["produces"]


# ------------------------------------------------------------------ goods on the move (phase 2, step 2)
def test_loads_are_read_back_picked_by_need_and_keep_a_place_supplied():
    from atlas.resources import supply
    from simulation import economy
    assert economy.cargo_of("Trading to Hull with grain worth 600 gp") == ("grain", 600)
    assert economy.cargo_of("Trading to Hull") is None
    rich = {"made": {"grain": 900, "silver": 150, "stone": 300}, "supply": {"grain": "usual"}, "people": 30000}
    hungry = {"made": {"fish": 50, "grain": 100}, "supply": {"grain": "scarce"}, "people": 30000}
    fed = {"made": {"grain": 900}, "supply": {"grain": "plentiful"}, "people": 10000}
    alike = {"made": {"grain": 700, "silver": 200}, "supply": {"grain": "usual"}, "people": 30000}
    assert economy.pick_cargo(rich, hungry) == ("grain", economy.LOAD_GP)      # what they lack, first
    assert economy.pick_cargo(rich, fed) == ("silver", economy.LOAD_GP)        # plenty of grain: silver instead
    assert economy.pick_cargo({**rich, "made": {"grain": 900}}, alike) is None  # not twice as much a head
    assert economy.pick_cargo(alike, hungry) == ("grain", economy.LOAD_GP)
    assert economy.pick_cargo(rich, {**alike, "made": {"grain": 300}}) == ("grain", economy.LOAD_GP)
    assert economy.pick_cargo({**rich, "made": {"silver": 150}}, hungry) == ("silver", economy.LOAD_GP)
    assert economy.pick_cargo(hungry, rich) == ("fish", 50 * economy.LOAD_DAYS)  # their fish; never their grain
    assert economy.pick_cargo(None, rich) is None
    # a load delivered lately: scarce counts as usual for IMPORT_DAYS
    assert supply({"grain": 1}, 10000)["grain"] == "scarce"
    assert supply({"grain": 1}, 10000, {"grain"})["grain"] == "usual"
    docs = {"Location/hull": {"@id": "Location/hull", "@type": "Location", "province": "Province/p"}}
    j = {"@type": "JourneyEdge", "note": "Trading to Hull with grain worth 600 gp", "to_place": "Location/hull",
         "in_world_end": 20}
    assert economy.delivered([j], docs.get, 25) == {"Province/p": {"grain"}}
    assert economy.delivered([j], docs.get, 20 + economy.IMPORT_DAYS) == {}
    assert economy.delivered([{**j, "ended_by_event": "Event/x"}], docs.get, 25) == {}


def test_a_caravan_finds_its_own_market_carries_a_load_and_comes_home(world):
    from simulation import economy, warfare
    w0 = WorldView(world.all_documents("main"))
    day = w0.max_day()
    from graph.edit import add
    # the test planet's provinces are vast: a market town in a neighbouring one, a few days off
    w = WorldView(world.all_documents("main"), day)
    sup = economy.supplies(w)
    home = economy._province(w.get, DOCKS)
    other = next(p for p in sorted(sup) if p != home and economy.pick_cargo(sup[home], sup[p]))
    from atlas.travel import for_world
    lon, lat = for_world(w).coords(DOCKS)
    add(world, "Location", {"name": "Saltmarket", "location_type": "town", "population": 3000, "province": other,
                            "lon": lon + 0.6, "lat": lat}, "main")
    pedlars = _company(world, "Fishwives' Carts", GUILD, DOCKS, 6, kind="caravan")
    w, m, trav = _round(world, day, day + 30)
    hosts = []
    economy.set_out(m, trav, day, hosts, w)
    went = next(h for h in hosts if h["kind"] == "march" and h["who"] == pedlars)
    j = next(x for x in m.pending.values() if x["@type"] == "JourneyEdge" and x["who"] == pedlars)
    load = economy.cargo_of(j["note"])
    assert load and load[1] >= economy.MIN_LOAD_GP, j["note"]
    assert went["days"] <= economy.TRADE_DAYS
    assert economy._province(w.get, went["to"]) != economy._province(w.get, DOCKS)
    economy.trips(m, went["arrives"] - 1, went["arrives"], hosts)  # (the Salt Wagons may arrive that day too)
    trade = next(h for h in hosts if h["kind"] == "trade" and h["who"] == pedlars)
    assert trade["cargo"] == load[0] and trade["load"] == load[1]
    assert trade["gp"] == round(economy.takings(m, DOCKS, went["to"]) + economy.CARGO_MARGIN * load[1])
    # at the market and idle: home next, with a load of the market's own if it has one to spare
    m.put({**warfare.stored(m, pedlars), "location": went["to"]})
    back = []
    economy.set_out(m, trav, went["arrives"], back, w)
    assert m.settlement(next(h for h in back if h["kind"] == "march")["to"]) == m.settlement(DOCKS)


def test_a_plundered_load_a_place_was_short_of_is_a_shortage(world):
    from simulation import economy
    w0 = WorldView(world.all_documents("main"))
    day = w0.max_day()
    w, m, trav = _round(world, day, day + 10)
    sup = economy.supplies(w)
    short = next(((p, k) for p, x in sup.items() for k, v in x["supply"].items() if v == "scarce"), None)
    assert short, "the sample world should be short of something somewhere"
    town = next(s for s in economy.settlements(m, day) if economy._province(w.get, s["@id"]) == short[0])
    hosts = [{"kind": "plundered", "who": "Company/x", "name": "Grain Wagons", "by": VANE, "gp": 700, "day": day + 3,
              "event": "Event/ambush", "to": town["@id"], "cargo": short[1], "load": 600}]
    out = []
    delta = economy.shortages(m, w, day, day + 10, hosts, _apply(m, out))
    assert delta == {town["@id"]: -economy.SHORT}
    ev = m.cur(out[0]["event"])
    assert "runs short" in ev["name"] and ev["location"] == town["@id"]
    assert any(h["kind"] == "shortage" and h["cargo"] == short[1] for h in hosts)
    # not short of it (a load arrived lately): no shortage
    m2 = _round(world, day, day + 10)[1]
    m2.put({"@id": "JourneyEdge/fed", "@type": "JourneyEdge", "who": "Company/y", "to_place": town["@id"],
            "note": f"{economy.TRADE_NOTE} {town['name']} with {short[1]} worth 600 gp", "in_world_start": day,
            "in_world_end": day + 1, "pace": "foot", "route": "[]"})
    assert economy.shortages(m2, w, day, day + 10, [dict(hosts[0])], _apply(m2, [])) == {}


def test_a_raided_mine_stands_idle_and_a_seized_one_pays_its_new_holder(world):
    from atlas import resources
    from graph import builders as b
    from graph.edit import add
    from simulation import economy
    w = WorldView(world.all_documents("main"))
    day = w.max_day()
    w = WorldView(world.all_documents("main"), day)
    made = economy.production(w)
    led = economy.ledger(w)
    pid = next(p for p in made if led["places"][p].get("holder") and led["places"][p]["holder"] != VANE)
    prov = w.get(pid)
    mine = add(world, "Location", {"name": "Hollow Crown Mine", "location_type": "mine", "produces": "gold",
                                   "province": pid, "lon": prov.get("lon"), "lat": prov.get("lat")}, "main")["id"]
    w = WorldView(world.all_documents("main"), day)
    working = economy.production(w)[pid]["gold"]
    # a sabotage by Vane's people at the mine: the event is tagged a raid, and the mine stops for IDLE_DAYS
    _, m, _ = _round(world, day, day + 5)
    ev = b.event("Saboteurs flood the Hollow Crown", "Vane's men flood the lower galleries.", day=day + 2,
                 event_type="npc_action", actors=[VANE], targets=[mine], location=mine)
    m.put(ev)
    assert economy.raids(m, [{"event": ev["@id"], "action": "sabotage", "targets": [mine]}]) == [mine]
    assert economy.raids(m, [{"event": ev["@id"], "action": "trade", "targets": [mine]}]) == []
    docs = list(world.all_documents("main")) + [m.cur(ev["@id"])]
    assert "raid" in m.cur(ev["@id"])["tags"]
    idle = economy.production(WorldView(docs, day + 5))[pid]
    assert idle.get("gold", 0) == pytest.approx(working - resources.WORKING_GP * economy.RATE[
        economy.band(prov.get("prosperity"))], abs=0.2)
    back = economy.production(WorldView(docs, day + 2 + resources.IDLE_DAYS))[pid]
    assert back["gold"] == pytest.approx(working, abs=0.2)
    # Vane seizes it: the mine's royalty is Vane's now, not the province holder's
    holder = led["places"][pid]["holder"]
    before = economy.royalties(_round(world, day, day + 2)[1], w, day, day + 2)
    world.upsert([b.control(VANE, "CONTROLS", mine, start=day)], "main", "[dm] test: Vane holds the mine")
    w2 = WorldView(world.all_documents("main"), day)
    _, m3, _ = _round(world, day, day + 2)
    paid = economy.royalties(m3, w2, day, day + 2)
    share = resources.WORKING_GP * economy.RATE[economy.band(prov.get("prosperity"))] * resources.ROYALTY["gold"] * 2
    assert paid[VANE] >= share - 0.1
    assert paid[holder] == pytest.approx(before.get(holder, 0) - share, abs=0.5)


def test_the_mock_agent_raids_an_enemys_mine_it_knows():
    from graph import builders as b
    from llm import mock
    docs = [
        {"@id": "Faction/a", "@type": "Faction", "name": "Raiders", "resources": 10, "uid": "a"},
        {"@id": "Faction/b", "@type": "Faction", "name": "Miners", "resources": 50, "uid": "b"},
        {"@id": "Location/m", "@type": "Location", "name": "Deep Mine", "location_type": "mine", "produces": "silver",
         "uid": "m"},
        b.control("Faction/b", "CONTROLS", "Location/m", start=0),
        b.relationship("Faction/a", "Faction/b", -60, "rival", start=0),
        b.knows("Faction/a", "Location/m", start=0),
    ]
    w = WorldView(docs, 5)
    ctx = w.agent_context("Faction/a")
    assert any(k["id"] == "Location/m" and k.get("produces") == "silver" for k in ctx["known_world"])
    intent = mock.agent_intent("Faction/a", w, ctx, day=5, since_day=0, seed=1, round_no=0)
    assert (intent.action, intent.target_id) == ("sabotage", "Location/m"), intent
