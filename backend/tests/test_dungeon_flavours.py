"""Dungeon flavours (dungeon.flavours): who made a dungeon, how old it is and its flavour shape its rooms, guardians,
traps, treasure, names and map. Pure: no database."""
import pytest

from dungeon import flavours, maps, service
from dungeon.kinds import BOSS, KINDS, TREASURE


def _rooms(p):
    return [r for lv in p["levels"] for r in lv["rooms"]]


def test_every_kind_and_flavour_it_suits_makes_a_dungeon_and_a_map():
    for kind in KINDS:
        for style in flavours.styles_for(kind):
            for age in flavours.AGES:
                p = service.plan({"kind": kind, "style": style, "age": age, "seed": f"{kind}-{style}-{age}",
                                  "levels": 1, "rooms": 5})
                assert p["style"] == style and p["age"] == age and p["history"]
                doc = maps.level_document(p, p["levels"][0])
                assert doc["base"] and doc["layers"]


def test_the_same_spec_is_the_same_dungeon():
    spec = {"kind": "tomb", "style": "sun-kings", "age": "ancient", "seed": "s1", "biome": 1}
    assert service.plan(spec) == service.plan(dict(spec))


def test_the_land_picks_the_flavours_offered_first():
    assert flavours.styles_for("tomb", biome=1)[0] == "sun-kings"        # hot desert
    assert flavours.styles_for("crypt", biome=10)[0] == "frost-barrow"   # tundra
    assert flavours.styles_for("temple", biome=7)[0] == "serpent-temple" # rainforest
    assert flavours.styles_for("hideout", coast=True)[0] == "sea-caves"
    assert "plain" in flavours.styles_for("lair") and "sun-kings" not in flavours.styles_for("lair")


def test_a_sun_kings_tomb_looks_and_is_guarded_like_one():
    p = service.plan({"kind": "tomb", "style": "sun-kings", "age": "ancient", "seed": "sk", "biome": 1,
                      "levels": 2, "rooms": 9})
    assert p["maker"] == "lost" and "sun-kings of" in p["history"] and "ruined" in p["history"]
    assert p["name"].startswith(("The Tomb of", "The Pyramid of", "The Sepulchre of", "The House of Eternity of"))
    rooms = _rooms(p)
    titles = " ".join(r["title"].lower() for r in rooms)
    assert any(w in titles for w in ("canopic", "hall of the sun", "false burial", "sealed passage", "guardian hall"))
    boss = next(r for r in rooms if r["role"] == BOSS)
    assert boss["monsters"][0]["name"] in ("Mummy", "Mummy Lord", "Sphinx of Lore")
    guarded = [r for r in rooms if r.get("guardians")]
    allowed = {"Mummy", "Skeleton", "Giant Venomous Snake", "Animated Armor", "Sphinx of Wonder"}
    assert guarded and all(any(m["name"].endswith(a) for a in allowed) for r in guarded for m in r["monsters"])
    assert all(not r["trap"].get("broken") for r in rooms if r.get("trap"))  # a warded tomb's traps don't fail...
    assert any(r["trap"].get("warded") for r in rooms if r.get("trap"))      # ...they get worse
    doc = maps.level_document(p, p["levels"][0])
    assert doc["base"] == "sand" and "sun-kings" in doc["tags"]


def test_age_breaks_traps_fills_hoards_and_fells_ceilings():
    old = service.plan({"kind": "crypt", "age": "primordial", "seed": "x", "levels": 3, "rooms": 10})
    new = service.plan({"kind": "crypt", "age": "recent", "seed": "x", "levels": 3, "rooms": 10})
    assert any((r.get("trap") or {}).get("broken") for r in _rooms(old))
    assert not any((r.get("trap") or {}).get("broken") for r in _rooms(new))
    hoard = lambda p: next(r["treasure"] for r in _rooms(p) if r["role"] == TREASURE)
    assert len(hoard(old)["items"]) > len(hoard(new)["items"]) and hoard(old)["gp"] > hoard(new)["gp"]
    rubble = lambda p: sum(1 for i in maps.level_document(p, p["levels"][0])["layers"][3]["items"] if i["asset"] == "rubble")
    assert rubble(old) > rubble(new)
    # the den its denizens dug isn't "kept" like a hall
    assert "lived in" in service.plan({"kind": "lair", "age": "recent", "seed": "y"})["history"]


def test_a_lich_too_strong_for_the_party_is_away_and_its_phylactery_hidden():
    low = service.plan({"kind": "vault", "seed": "v", "party_level": 3, "levels": 2})
    boss = next(r for r in _rooms(low) if r["role"] == BOSS)
    assert all(m["name"] != "Lich" for m in boss["monsters"]) and "lich who made this vault" in boss["key"]
    assert any("phylactery" in r["key"] for r in _rooms(low) if r["role"] == TREASURE)
    high = service.plan({"kind": "vault", "seed": "v", "party_level": 17, "party_size": 5, "levels": 2})
    boss = next(r for r in _rooms(high) if r["role"] == BOSS)
    assert boss["monsters"][0]["name"] == "Lich" and "not here" not in boss["key"]
    assert low["legendary"] and "legendary" in service.description(low).lower()


@pytest.mark.parametrize("biome,colour", [(1, "Blue"), (10, "White"), (12, "Black"), (6, "Green")])
def test_a_dragon_s_colour_follows_its_land_and_its_age_the_party(biome, colour):
    low = service.plan({"kind": "dragon", "seed": "d", "biome": biome, "party_level": 2})
    boss = next(r for r in _rooms(low) if r["role"] == BOSS)
    assert boss["monsters"][0]["name"] == f"{colour} Dragon Wyrmling"
    assert boss["treasure"]["items"]  # a legend sleeps on its hoard
    high = service.plan({"kind": "dragon", "seed": "d", "biome": biome, "party_level": 12, "party_size": 5})
    lead = next(r for r in _rooms(high) if r["role"] == BOSS)["monsters"][0]["name"]
    assert lead.endswith(f"{colour} Dragon") and lead.split()[0] in ("Young", "Adult", "Ancient")


def test_the_dm_s_own_name_for_the_makers():
    p = service.plan({"kind": "ruin", "style": "fey-ruins", "age": "ancient", "seed": "f",
                      "makers_name": "the Elder Court"})
    assert "Made by the Elder Court" in p["history"]
    with pytest.raises(ValueError):
        service.plan({"kind": "ruin", "style": "no-such-thing", "seed": "f"})
