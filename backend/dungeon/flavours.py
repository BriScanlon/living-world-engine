"""Who made a dungeon, how long ago, and its flavour: what turns "a crypt" into a sun-king's sealed tomb in the sand
or a frost-bound barrow of old jarls.

- ``MAKERS``: who built it. Everything but ``monsters`` may leave guardians behind (``AGES[...]["remain"]``: the
  flavour's ``guardians`` stand in some rooms instead of whatever moved in since).
- ``AGES``: how long ago, which sets its ``condition`` (map rubble and the key), traps failing with age (``broken``;
  ``warded`` kinds' traps only grow deadlier, ``WARDED_DC``), richer coin (``coins``) and more magic (``magic``).
- ``STYLES``: flavours by land (``biomes``, ``coast``) and the kinds they suit: rooms, guardians, masters, traps,
  floor and walls, names and hooks. ``plain`` is the kind as it is.

:func:`definition` merges a kind (``dungeon.kinds.KINDS``) with a flavour: the dict layout, stocking and the maps read.
"""
from __future__ import annotations

import random
from typing import Any

MAKERS: dict[str, dict[str, str]] = {
    "monsters": {"label": "Its denizens dug it", "blurb": "Burrowed, gnawed or clawed out by what lives there."},
    "lost": {"label": "A lost civilisation", "blurb": "A people gone from the world, who built better than anyone now."},
    "realm": {"label": "An old realm's people", "blurb": "Lords, kings or chieftains of a realm long past."},
    "faith": {"label": "A faith", "blurb": "Priests and the faithful: a holy place, a tomb of saints, or a cult's den."},
    "delvers": {"label": "Delvers", "blurb": "Miners and stone-cutters after ore, gems or something deeper."},
    "mage": {"label": "A mage", "blurb": "A wizard or worse, for study, power, or to cheat death."},
}

AGES: dict[str, dict[str, Any]] = {
    "recent": {"label": "Recent", "years": (5, 40), "condition": "kept", "broken": 0.0, "coins": 1.0, "magic": 0,
               "remain": 0.0, "rubble": 0},
    "old": {"label": "Old: a few centuries", "years": (80, 400), "condition": "worn", "broken": 0.2, "coins": 1.25,
            "magic": 0, "remain": 0.25, "rubble": 0},
    "ancient": {"label": "Ancient: a lost age", "years": (600, 2500), "condition": "ruined", "broken": 0.4,
                "coins": 1.5, "magic": 1, "remain": 0.45, "rubble": 1},
    "primordial": {"label": "Older than history", "years": (3000, 12000), "condition": "half-collapsed",
                   "broken": 0.55, "coins": 2.0, "magic": 2, "remain": 0.6, "rubble": 2},
}
CONDITION = {
    "kept": "It is kept: swept floors, lit ways, in use.",
    "worn": "It is worn: patched walls, dust in the corners, old doors that stick.",
    "ruined": "It is ruined: cracked walls, fallen ceilings, roots and rubble in the ways.",
    "half-collapsed": "Half of it has fallen in: whole passages choked with rubble, others open to the sky or the deep.",
}
LAIR_CONDITION = {  # a den its denizens dug themselves
    "kept": "It is lived in: fresh tracks, droppings and gnawed bones.",
    "worn": "It is long lived in: worn smooth by passing bodies, stinking of generations.",
}
WARDED_DC = 2  # an ancient warded tomb's traps are this much harder, not broken

# Flavours. ``kinds``: the kinds it suits (and is offered for); ``biomes``: the Azgaar biome indices it belongs in
# (1 hot desert, 2 cold desert, 3 savanna, 4 grassland, 5 tropical seasonal forest, 6 temperate deciduous forest,
# 7 tropical rainforest, 8 temperate rainforest, 9 taiga, 10 tundra, 11 glacier, 12 wetland); ``coast``: by the sea.
STYLES: dict[str, dict[str, Any]] = {
    "plain": {"label": "As it is", "blurb": "The kind's own look, nothing more.", "kinds": [], "biomes": []},
    "sun-kings": {
        "label": "Sun-kings' tombs", "blurb": "Sealed pyramids and rock-cut tombs of god-kings, half buried in sand.",
        "kinds": ["tomb", "vault", "ruin", "temple", "crypt"], "biomes": [1, 3],
        "floor": "flagstone", "base": "sand", "maker": "lost",
        "rooms": ["antechamber", "hall of the sun", "canopic room", "false burial chamber", "sealed passage",
                  "guardian hall", "sarcophagus hall", "offering room"],
        "guardians": ["Mummy", "Skeleton", "Giant Venomous Snake", "Animated Armor", "Sphinx of Wonder"],
        "bosses": ["Mummy Lord", "Mummy", "Sphinx of Lore"],
        "traps": [{"name": "Sand-fall", "trigger": "a sealing stone lifted", "effect": "sand pours from the ceiling",
                   "save": "STR", "damage": ["2d10", "4d10", "10d10", "18d10"], "type": "bludgeoning"},
                  {"name": "Curse of the sealed king", "trigger": "touching the sarcophagus",
                   "effect": "a withering curse", "save": "WIS", "damage": ["2d8", "4d8", "8d8", "14d8"],
                   "type": "necrotic"}],
        "names": (["The Tomb of", "The Pyramid of", "The Sepulchre of", "The House of Eternity of"],
                  ["akh", "ne", "sut", "ra", "khe", "mer", "tep", "is", "anh", "ket", "set", "amu"]),
        "people": "the sun-kings of {name}",
        "hooks": ["A sandstorm has uncovered steps no one has seen in a thousand years.",
                  "Tomb robbers came back rich, then sickened and withered; one lives to tell where.",
                  "A scholar pays well for the name of the king sealed inside."],
    },
    "frost-barrow": {
        "label": "Frost barrows", "blurb": "Ice-bound barrows and mead halls of old jarls, ship-burials under snow.",
        "kinds": ["crypt", "tomb", "halls", "lair", "ruin"], "biomes": [2, 9, 10, 11],
        "floor": "stone", "base": "snow", "maker": "realm",
        "rooms": ["ice-choked passage", "frozen hall", "barrow chamber", "mead hall", "ship burial",
                  "hall of the jarls", "weapon hoard"],
        "guardians": ["Wight", "Skeleton", "Zombie", "Winter Wolf", "Ice Mephit"],
        "bosses": ["Wight", "Wraith", "Frost Giant"],
        "traps": [{"name": "Hanging ice", "trigger": "a loud noise or a slammed door",
                   "effect": "icicles and packed snow fall", "save": "DEX",
                   "damage": ["2d10", "4d10", "10d10", "18d10"], "type": "piercing"}],
        "names": (["The Barrow of", "The Howe of", "The Frozen Hall of", "The Ship-Grave of"],
                  ["har", "ald", "sig", "ulf", "bjor", "rik", "thor", "gar", "ey", "vald", "grim", "ottr"]),
        "people": "the jarls of {name}",
        "hooks": ["The barrow-lights burn again on the ridge, and the herds won't graze near it.",
                  "A jarl's sword, buried with him, is wanted by the jarl's living heir.",
                  "The thaw opened the howe; something walked out of it."],
    },
    "serpent-temple": {
        "label": "Serpent temples", "blurb": "Stepped temples of a serpent cult, swallowed by jungle.",
        "kinds": ["temple", "ruin", "tomb", "vault"], "biomes": [5, 7],
        "floor": "flagstone", "base": "forest_floor", "maker": "faith",
        "rooms": ["stepped sanctum", "serpent pit", "overgrown court", "priests' cells", "obsidian altar",
                  "calendar hall", "sacrifice room"],
        "guardians": ["Giant Constrictor Snake", "Giant Venomous Snake", "Cultist", "Flying Snake", "Gargoyle"],
        "bosses": ["Spirit Naga", "Guardian Naga", "Lamia"],
        "traps": [{"name": "Serpent pit", "trigger": "a tilting floor stone", "effect": "a drop into a pit of snakes",
                   "save": "DEX", "damage": ["2d10", "4d10", "10d10", "18d10"], "type": "poison"}],
        "names": (["The Temple of", "The Stepped House of", "The Coiled Sanctum of"],
                  ["xo", "tla", "qua", "itz", "mal", "tec", "ahu", "zil", "co", "pan", "yax", "chal"]),
        "people": "the serpent-priests of {name}",
        "hooks": ["Drums in the jungle at night, from a temple the maps say is empty.",
                  "A jade serpent idol has turned up in the market; its owner wants more.",
                  "Villagers are taken for a rite the old calendar says is due."],
    },
    "delvers-halls": {
        "label": "Delvers' halls", "blurb": "Deep halls, forges and rune-gates of master stone-cutters.",
        "kinds": ["halls", "mine", "vault", "tomb"], "biomes": [10, 11],
        "floor": "flagstone", "base": "stone", "maker": "delvers",
        "rooms": ["hall of pillars", "great forge", "ancestor gallery", "cistern", "ore lift", "rune-carved gate",
                  "throne of the deep king"],
        "guardians": ["Animated Armor", "Gargoyle", "Shield Guardian", "Stone Golem", "Earth Elemental"],
        "bosses": ["Stone Golem", "Clay Golem", "Iron Golem"],
        "traps": [{"name": "Rune-gate", "trigger": "passing the gate without the word",
                   "effect": "the runes flash with lightning", "save": "DEX",
                   "damage": ["2d8", "4d8", "8d8", "14d8"], "type": "lightning"}],
        "names": (["The Halls of", "The Deep-Gate of", "The Forge of", "The Delve of"],
                  ["dur", "khaz", "bar", "dun", "gor", "mor", "thrain", "bal", "kar", "un", "dor", "grun"]),
        "people": "the delvers of {name}",
        "hooks": ["The rune-gate on the mountain has opened by itself.",
                  "A delver's map shows a hall of gold beneath the old workings.",
                  "The forges below are lit again, and nobody lit them."],
    },
    "drowned": {
        "label": "Drowned and sunken", "blurb": "Temples and tombs sunk in marsh or shallows, silted and weed-hung.",
        "kinds": ["temple", "ruin", "tomb", "crypt", "lair"], "biomes": [12], "coast": True,
        "floor": "mud", "base": "mud", "maker": "realm",
        "rooms": ["flooded nave", "eel pool", "silted crypt", "tide chamber", "weed-hung hall", "drowned altar"],
        "guardians": ["Zombie", "Ghoul", "Merrow", "Giant Crab", "Sahuagin Warrior"],
        "bosses": ["Sea Hag", "Green Hag", "Hydra"],
        "traps": [{"name": "Sluice", "trigger": "a lever or a pulled grate", "effect": "the room floods",
                   "save": "STR", "damage": ["2d6", "4d6", "8d6", "14d6"], "type": "bludgeoning"}],
        "names": (["The Drowned", "The Sunken", "The Silted"], []),
        "people": "a drowned people",
        "hooks": ["At the lowest tide the bell of a drowned temple can be heard ringing.",
                  "The marsh gave up a gold crown; the rest is said to lie below.",
                  "Fishers have been dragged under near the old stones."],
    },
    "sea-caves": {
        "label": "Sea caves", "blurb": "Tidal grottos, wrecks and smugglers' landings.",
        "kinds": ["hideout", "lair", "dragon"], "biomes": [], "coast": True,
        "floor": "sand", "base": "stone", "maker": "monsters",
        "rooms": ["tidal grotto", "smugglers' landing", "wreck", "blowhole", "rock pool"],
        "guardians": ["Giant Crab", "Giant Octopus", "Merrow"],
        "bosses": ["Sea Hag", "Merrow", "Giant Octopus"],
        "traps": [],
        "names": (["The Smugglers'", "The Wreckers'", "The Tide", "The Gull"], []),
        "people": "smugglers",
        "hooks": ["Lights on the cliffs on moonless nights, and no ship in harbour.",
                  "A wreck washed into the caves still has its strongroom shut.",
                  "Swimmers vanish near the blowhole."],
    },
    "fey-ruins": {
        "label": "Fey-haunted ruins", "blurb": "Stones and halls swallowed by an old forest, where the fey still dance.",
        "kinds": ["ruin", "temple", "lair", "tower"], "biomes": [6, 8],
        "floor": "forest_floor", "base": "grass", "maker": "lost",
        "rooms": ["ring of stones", "root-split hall", "moonlit pool", "thorn maze", "hollow tree", "fallen archway"],
        "guardians": ["Sprite", "Satyr", "Dryad", "Will-o'-Wisp", "Blink Dog"],
        "bosses": ["Green Hag", "Dryad", "Treant"],
        "traps": [{"name": "Fairy ring", "trigger": "stepping into the ring", "effect": "dancing till dropping",
                   "save": "WIS", "damage": ["1d10", "3d10", "6d10", "10d10"], "type": "psychic"}],
        "names": (["The Ruins of", "The Hollow Halls of", "The Stones of"],
                  ["ael", "the", "ly", "sil", "ith", "ra", "wen", "nor", "el", "and", "ia", "fey"]),
        "people": "the old folk of {name}",
        "hooks": ["Children follow music into the wood and come back a year older in a night.",
                  "The old stones are said to answer one question at midsummer.",
                  "A woodcutter found a door in an oak that wasn't there yesterday."],
    },
    "hill-fort": {
        "label": "Hill-forts and barrows", "blurb": "Earthworks, palisades and chieftains' barrows on open hills.",
        "kinds": ["crypt", "ruin", "hideout", "warren", "tomb"], "biomes": [3, 4],
        "floor": "dirt", "base": "grass", "maker": "realm",
        "rooms": ["earthwork ditch", "chieftain's barrow", "palisade gate", "grain pits", "war-hall", "standing stone"],
        "guardians": ["Skeleton", "Wight", "Ghoul", "Warhorse Skeleton"],
        "bosses": ["Wight", "Minotaur Skeleton", "Ogre Zombie"],
        "traps": [],
        "names": (["The Fort of", "The Barrow of", "The Ring of"],
                  ["bran", "cad", "dun", "mael", "tor", "cath", "ard", "bel", "gwy", "morn", "rhu", "ec"]),
        "people": "the hill-chiefs of {name}",
        "hooks": ["Ploughmen turned up a gold torc on the hill; the next night the barrow was open.",
                  "Raiders use the old fort as a camp.",
                  "The chieftain is said to be buried with his war-band, still armed."],
    },
}

# a dragon's colour by the land it lairs in
DRAGON_COLOUR = {1: "Blue", 2: "White", 3: "Brass", 4: "Bronze", 5: "Green", 6: "Green", 7: "Green", 8: "Copper",
                 9: "White", 10: "White", 11: "White", 12: "Black"}
DEFAULT_MAKER = {"lair": "monsters", "warren": "monsters", "hideout": "realm", "crypt": "realm", "temple": "faith",
                 "mine": "delvers", "tower": "mage", "tomb": "realm", "halls": "delvers", "ruin": "lost",
                 "vault": "mage", "dragon": "monsters"}
DEFAULT_AGE = {"lair": "recent", "warren": "recent", "hideout": "old", "crypt": "old", "temple": "old",
               "mine": "old", "tower": "old", "tomb": "ancient", "halls": "ancient", "ruin": "ancient",
               "vault": "ancient", "dragon": "old"}


def styles_for(kind: str, biome: int | None = None, coast: bool = False) -> list[str]:
    """Flavours offered for a kind, those that suit the land first (``plain`` always offered, last unless nothing fits)."""
    offered = [s for s, d in STYLES.items() if s != "plain" and kind in d["kinds"]]

    def fit(s: str) -> int:
        d = STYLES[s]
        return (2 if biome is not None and biome in d["biomes"] else 0) + (1 if coast and d.get("coast") else 0)
    best = sorted(offered, key=lambda s: (-fit(s), s))
    fitting = [s for s in best if fit(s)]
    return fitting + ["plain"] + [s for s in best if not fit(s)]


def definition(kind: str, style: str | None = None, biome: int | None = None) -> dict[str, Any]:
    """The kind as this flavour makes it: rooms, denizens, masters, traps, floor and walls."""
    from dungeon.kinds import KINDS
    d = {**KINDS[kind]}
    s = STYLES.get(style or "plain") or STYLES["plain"]
    if style and style != "plain":
        d["rooms"] = list(s.get("rooms") or []) + [r for r in d["rooms"] if r not in (s.get("rooms") or [])][:3]
        for k in ("floor", "base"):
            if s.get(k):
                d[k] = s[k]
        d["guardians"] = list(s.get("guardians") or [])
        if s.get("bosses") and kind not in ("vault", "dragon"):  # a lich's vault and a dragon keep their own masters
            d["bosses"] = list(s["bosses"]) + list(d.get("bosses") or [])
        d["style_traps"] = list(s.get("traps") or [])
    if kind == "dragon":
        c = DRAGON_COLOUR.get(biome if biome is not None else -1, "Red")
        d["bosses"] = [f"{c} Dragon", f"{c} Dragon Wyrmling"]
        d["denizens"] = list(d["denizens"]) + [f"{c} Dragon Wyrmling"]
    return d


def make_name(style: str | None, seed: Any) -> str | None:
    """A name in the flavour's tongue ("The Tomb of Akhnemer"), or None for the kind's own names."""
    s = STYLES.get(style or "")
    if not s or not s.get("names") or not s["names"][1]:
        return None
    rng = random.Random(f"{seed}|flavour-name")
    lead, syl = s["names"]
    return f"{rng.choice(lead)} {people_name(style, seed)}"


def people_name(style: str | None, seed: Any) -> str:
    s = STYLES.get(style or "") or {}
    syl = (s.get("names") or ([], []))[1]
    if not syl:
        return ""
    rng = random.Random(f"{seed}|people")
    word = "".join(rng.choice(syl) for _ in range(rng.choice([2, 2, 3])))
    return word[:1].upper() + word[1:]


def years_of(age: str, seed: Any) -> int:
    lo, hi = AGES.get(age, AGES["old"])["years"]
    rng = random.Random(f"{seed}|years")
    y = rng.randint(lo, hi)
    step = 5 if y < 60 else 10 if y < 200 else 50 if y < 2000 else 100
    return max(lo, int(round(y / step) * step))


def history(maker: str, age: str, style: str | None, years: int, seed: Any, makers_name: str | None = None) -> str:
    """One line on who made it, when, and what it is like now."""
    a = AGES.get(age, AGES["old"])
    who = (makers_name or "").strip()
    if not who:
        s = STYLES.get(style or "") or {}
        if s.get("people") and maker != "monsters":
            who = s["people"].format(name=people_name(style, seed) or "old")
        else:
            who = {"monsters": "", "lost": "a people now lost", "realm": "the people of an old realm",
                   "faith": "the faithful of an old creed", "delvers": "delvers", "mage": "a mage"}.get(maker, "")
    when = "within living memory" if years < 60 else f"some {years:,} years ago"
    if maker == "monsters" or not who:
        made = f"Dug out by its denizens {when}."
        state = LAIR_CONDITION.get(a["condition"], CONDITION[a["condition"]])
    else:
        made, state = f"Made by {who} {when}.", CONDITION[a["condition"]]
    return f"{made} {state}"
