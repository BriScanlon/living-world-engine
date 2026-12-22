"""SRD catalogue + new-world wizard + campaigns."""
import random

import pytest

from srd import catalogue
from wizard import spec as S
from wizard.builder import merge_answers


def test_srd_catalogue_is_complete_and_attributed():
    c = catalogue.load()
    assert "Creative Commons Attribution 4.0" in c["attribution"]
    assert len(c["monsters"]) >= 320 and len(c["magic_items"]) >= 250
    assert len(c["species"]) == 9 and len(c["classes"]) == 12 and len(c["backgrounds"]) == 4
    ghoul = catalogue.monster("Ghoul")
    assert ghoul["cr"] == "1" and ghoul["hp"] == 22 and ghoul["abilities"]["dex"] == 15
    assert catalogue.by_id("srd:ghoul") == ghoul


def test_every_npc_role_template_exists_in_the_srd():
    for role, name in catalogue.ROLE_TEMPLATES.items():
        assert catalogue.monster(name), f"{role} -> {name} missing from SRD"


def test_biome_bestiary_respects_challenge_window():
    rng = random.Random(1)
    for biome in range(1, 13):
        for m in catalogue.monsters_for_biome(biome, rng, k=3, max_cr=4):
            assert m["cr_value"] <= 4


def test_answers_merge_with_focus_defaults():
    a = merge_answers({"focus": "seafaring", "kingdoms": {"n_states": 5}})
    assert a["continents"]["land"] == "archipelago" and a["kingdoms"]["n_states"] == 5
    assert a["kingdoms"]["hostility"] == S.FOCUSES["seafaring"]["defaults"]["hostility"]
    assert set(S.spec()["steps"]) == set(S.STEP_IDS)
    for ap in S.APPROACHES.values():
        assert sorted(ap["order"]) == sorted(S.STEP_IDS)


# ---------------------------------------------------------------------------- needs TerminusDB
@pytest.fixture
def built(tmp_path, monkeypatch):
    from config import get_settings
    from graph import store as store_mod

    monkeypatch.setenv("ATLAS_DIR", str(tmp_path / "atlas"))
    get_settings.cache_clear()
    store_mod._store = None
    root = store_mod.get_store()
    try:
        root.ping()
    except Exception:
        pytest.skip("TerminusDB not reachable")
    from wizard.builder import build_world
    seed = random.randrange(10**6, 10**7)
    events = []
    res = build_world({"focus": "dying-world", "world": {"name": "Pytest Realm", "seed": seed, "size": "small"},
                       "local": {"town_name": "Testholm"}}, lambda *a, **k: events.append(a))
    yield res, store_mod.GraphStore(root.s, res["campaign"]), events
    root.delete_campaign(res["campaign"])
    store_mod._store = None
    get_settings.cache_clear()


def test_wizard_builds_a_separate_campaign_one_commit_per_step(built):
    res, store, events = built
    assert res["campaign"].startswith("campaign_pytest_realm_")
    setup = [c["message"] for c in store.log("main") if c["message"].startswith("[setup]")]
    assert len(setup) == 6 and setup[-1].startswith("[setup] 1/5 World")
    assert setup[0].startswith("[setup] Dungeons")  # the dungeons step, after history
    assert [e[0] for e in events if e[1] == "done"] == S.STEP_IDS
    docs = store.all_documents("main")
    by = {}
    for d in docs:
        by.setdefault(d["@type"], []).append(d)
    town = next(d for d in by["Location"] if "campaign-start" in d.get("tags", []))
    assert town["name"] == "Testholm" and town.get("lon") is not None
    assert any(d.get("is_party") for d in by["Faction"])
    assert any(d.get("kind") == "deity" for d in by["Character"])
    # SRD references resolve
    refs = [d["srd_ref"] for d in by["Character"] + by.get("Monster", []) + by["Item"] if d.get("srd_ref")]
    assert refs and all(catalogue.by_id(r) for r in refs)
    # history lies in the past; the catastrophe of a dying world happened
    assert any((e.get("in_world_start") or 0) < 0 for e in by["Event"])
    assert any(e["name"] == "The Hollow Winter" for e in by["Event"])
    # dungeons across the world, each suited to its land; a legendary lair; the lost civilisation named
    dungeons = [d for d in by["Location"] if d.get("location_type") == "dungeon"]
    assert dungeons and len(dungeons) == res["dungeons"]["made"] and res["dungeons"]["lost"].startswith("the ")
    assert any("legendary" in d.get("tags", []) for d in dungeons)
    assert all(d.get("lon") is not None and "dungeon" in d.get("tags", []) for d in dungeons)
    assert any(e["name"].endswith(" is made") and e["in_world_start"] < 0 for e in by["Event"])
    # the new campaign is listed, and the default campaign is untouched
    ids = [c["id"] for c in store.list_campaigns()]
    assert res["campaign"] in ids


def _picture_world():
    """A small world drawn from a made-up picture: sea to the west, a range, a wood, two realms."""
    import numpy as np

    from atlas.picture import FOREST, GRASS, MOUNTAINS, WATER, Picture
    from atlas.sample_world import generate
    k = np.full((120, 200), GRASS, np.uint8)
    k[:, :60] = WATER
    k[20:100, 120:130] = MOUNTAINS
    k[60:90, 80:110] = FOREST
    realms = [{"name": "Westmarch", "capital": "Saltgate", "reach_km": 600},
              {"name": "Eastholt", "capital": "Highfold", "reach_km": 500}]
    places = [{"name": "Saltgate", "at": [58, 60], "pop": 20, "realm": "Westmarch"},
              {"name": "Briar", "at": [95, 40], "pop": 2, "realm": "Westmarch"},
              {"name": "Highfold", "at": [170, 60], "pop": 10, "realm": "Eastholt"},
              {"name": "Lone Inn", "at": [100, 110], "pop": 0.2}]
    pic = Picture(k, 10.0, realms=realms, places=places)
    return pic, generate(5, name="Picture Land", n_cultures=2, max_towns=4, **pic.generate_args(cell_km=40))


def test_a_picture_puts_sea_mountains_and_named_towns_where_it_has_them():
    pic, raw = _picture_world()
    pack = raw["pack"]
    towns = {b["name"]: b for b in pack["burgs"] if isinstance(b, dict)}
    assert set(towns) == {"Saltgate", "Briar", "Highfold", "Lone Inn"}
    states = {s["name"]: s for s in pack["states"] if isinstance(s, dict) and s.get("i")}
    assert set(states) == {"Westmarch", "Eastholt"}
    assert towns["Saltgate"]["capital"] and towns["Saltgate"]["state"] == states["Westmarch"]["i"]
    assert towns["Highfold"]["state"] == states["Eastholt"]["i"] and towns["Saltgate"]["port"]
    W = raw["info"]["width"]
    cells = pack["cells"]
    west = [c for c in cells if c["p"][0] < W * 0.25]
    assert all(c["h"] < 20 for c in west)  # the picture's sea
    ridge = [c["h"] for c in cells if abs(c["p"][0] / W - 0.625) < 0.02 and c["h"] >= 20]
    plain = [c["h"] for c in cells if 0.85 < c["p"][0] / W < 0.95 and c["h"] >= 20]
    assert sum(ridge) / len(ridge) > sum(plain) / len(plain) + 15
    assert not any(isinstance(f, dict) and f.get("type") == "lake" for f in pack["features"])  # no made-up lakes
    names = {p["name"] for p in pack["provinces"] if isinstance(p, dict)}
    assert {"Saltgate", "Highfold"} <= names


def test_a_picture_has_its_swamps_jungles_tundra_and_rivers():
    import numpy as np

    from atlas.picture import GRASS, HILLS, JUNGLE, SWAMP, TUNDRA, WATER, Picture
    from atlas.sample_world import generate
    k = np.full((120, 200), HILLS, np.uint8)
    k[:, :40] = WATER
    k[90:, 40:120] = SWAMP
    k[90:, 120:] = JUNGLE
    k[40:80, 40:200] = GRASS
    k[:30, 60:200] = TUNDRA
    ch = np.zeros(k.shape, bool)
    ch[58:61, 40:190] = True  # a river along the middle, into the sea in the west
    pic = Picture(k, 10.0, rivers=[{"name": "The Long", "at": [150, 60]}], channels=ch)
    raw = generate(7, name="Rivers", n_cultures=1, max_towns=3, **pic.generate_args(cell_km=40))
    pack, W, H = raw["pack"], raw["info"]["width"], raw["info"]["height"]
    cells = pack["cells"]
    def inside(x0, x1, y0):
        return [c.get("biome") for c in cells if c["h"] >= 20 and x0 < c["p"][0] / W < x1 and c["p"][1] / H > y0]
    swamp, jungle = inside(0.22, 0.58, 0.8), inside(0.62, 1.0, 0.8)
    tundra = [c.get("biome") for c in cells if c["h"] >= 20 and 0.35 < c["p"][0] / W and c["p"][1] / H < 0.2]
    assert tundra and all(b == 10 for b in tundra)  # tundra where the picture has it, whatever the climate
    hills = [c.get("biome") for c in cells if c["h"] >= 20 and 0.2 < c["p"][0] / W and 0.27 < c["p"][1] / H < 0.31]
    assert hills and not any(b in (5, 6, 7, 8, 9) for b in hills)  # no woods on the bare hills
    assert swamp and all(b == 12 for b in swamp)  # wetland where the swamp is
    assert jungle and all(b == 7 for b in jungle)  # rainforest in the jungle
    long = [r for r in pack["rivers"] if isinstance(r, dict) and r.get("name") == "The Long"]
    assert len(long) == 1 and long[0]["named"]
    ys = [cells[c]["p"][1] / H for c in long[0]["cells"] if 0 <= c < len(cells)]
    assert abs(sum(ys) / len(ys) - 0.5) < 0.12  # it runs down the valley the picture drew


def test_own_setting_keeps_the_map_and_makes_nothing_up(tmp_path, monkeypatch):
    import json
    import uuid

    from config import get_settings
    from graph import calendar as calmod
    from graph import store as store_mod
    monkeypatch.setenv("ATLAS_DIR", str(tmp_path / "atlas"))
    get_settings.cache_clear()
    store_mod._store = None
    root = store_mod.get_store()
    try:
        root.ping()
    except Exception:
        pytest.skip("TerminusDB not reachable")
    from wizard.builder import build_world, upload_dir
    _, raw = _picture_world()
    up = uuid.uuid4().hex
    (upload_dir() / f"{up}.json").write_text(json.dumps(raw), encoding="utf-8")
    res = build_world({"world": {"name": "Pytest Own", "seed": random.randrange(10**6), "source": "azgaar",
                                 "upload_id": up, "own_setting": True, "calendar": "harptos", "year": 1492}})
    store = store_mod.GraphStore(root.s, res["campaign"])
    try:
        types = {}
        for d in store.all_documents("main"):
            types[d["@type"]] = types.get(d["@type"], 0) + 1
        assert types.get("Faction") == 2 and types.get("Location") == 4 and types.get("Province")
        assert not types.get("Character") and not types.get("Event") and not types.get("Monster")
        assert calmod.date_of(calmod.load(store), 0)["text"] == "1 Hammer, 1492 DR"
    finally:
        root.delete_campaign(res["campaign"])
        store_mod._store = None
        get_settings.cache_clear()
