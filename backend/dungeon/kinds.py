"""What sorts of dungeon there are: their rooms, who lives in them, their traps and how they look on a battle map.

``denizens`` are matched loosely against catalogue names (as ``catalogue.monsters_for_biome`` does), so homebrew
creatures with those words join in. ``rooms`` are the roles a level's rooms take, besides the entrance, stairs,
treasure and the boss's room, which every dungeon places itself. ``cave`` dungeons are drawn as rough rock passages,
the rest as built rooms with walls and doors.
"""
from __future__ import annotations

from typing import Any

KINDS: dict[str, dict[str, Any]] = {
    "lair": {
        "label": "A creature's lair",
        "blurb": "A beast or monster's den, with whatever it drags home.",
        "cave": True, "floor": "dirt", "wall": "stone_wall", "base": "stone",
        "rooms": ["den", "bone pile", "pool", "nest", "narrow squeeze", "collapsed passage"],
        "denizens": ["Owlbear", "Troll", "Manticore", "Basilisk", "Giant Spider", "Ettercap", "Hag", "Wolf",
                     "Ogre", "Dragon Wyrmling", "Harpy", "Giant Bat"],
        "minions": ["Wolf", "Giant Rat", "Giant Bat", "Spider"],
        "traps": 0.1, "empty": 0.45,
        "biomes": [5, 6, 7, 8, 9, 11, 12],
    },
    "warren": {
        "label": "A goblin warren",
        "blurb": "Twisting burrows of goblins and their bigger kin.",
        "cave": True, "floor": "dirt", "wall": "stone_wall", "base": "stone",
        "rooms": ["guard post", "barracks", "kennel", "larder", "midden", "shrine", "slave pen", "workshop"],
        "denizens": ["Goblin Minion", "Goblin Warrior", "Hobgoblin Warrior", "Bugbear Warrior", "Worg"],
        "bosses": ["Goblin Boss", "Hobgoblin Captain", "Bugbear Stalker"],
        "traps": 0.3, "empty": 0.25,
        "biomes": [5, 6, 8, 9, 7],
    },
    "hideout": {
        "label": "A bandit hideout",
        "blurb": "Outlaws holed up in old cellars or a hidden fastness, with their loot.",
        "cave": False, "floor": "wood_planks", "wall": "stone_wall", "base": "stone",
        "rooms": ["guard room", "bunk room", "mess hall", "storeroom", "kennel", "lookout", "cells", "counting room"],
        "denizens": ["Bandit", "Scout", "Spy", "Mastiff", "Bandit Captain"],
        "bosses": ["Bandit Captain", "Spy"],
        "traps": 0.25, "empty": 0.3,
        "biomes": [],
    },
    "crypt": {
        "label": "A crypt or barrow",
        "blurb": "The restless dead under old stones.",
        "cave": False, "floor": "flagstone", "wall": "stone_wall", "base": "stone",
        "rooms": ["burial niches", "ossuary", "chapel", "sarcophagus hall", "embalming room", "flooded tomb",
                  "offering room"],
        "denizens": ["Skeleton", "Zombie", "Ghoul", "Ghast", "Shadow", "Specter"],
        "bosses": ["Wight", "Mummy", "Vampire Spawn"],
        "traps": 0.4, "empty": 0.35,
        "biomes": [],
    },
    "temple": {
        "label": "A cult's sunken temple",
        "blurb": "A hidden shrine where a cult worships something it shouldn't.",
        "cave": False, "floor": "flagstone", "wall": "stone_wall", "base": "stone",
        "rooms": ["vestry", "dormitory", "sacrifice room", "library", "cells", "meditation chamber", "baptistery"],
        "denizens": ["Cultist", "Priest Acolyte", "Imp", "Quasit", "Gargoyle", "Shadow"],
        "bosses": ["Cultist Fanatic", "Priest"],
        "traps": 0.35, "empty": 0.3,
        "biomes": [],
    },
    "mine": {
        "label": "An abandoned mine",
        "blurb": "Worked-out shafts where something else has moved in.",
        "cave": True, "floor": "gravel", "wall": "stone_wall", "base": "stone",
        "rooms": ["shaft head", "ore cart room", "collapsed gallery", "flooded working", "tool store", "crystal cave"],
        "denizens": ["Kobold Warrior", "Gray Ooze", "Ochre Jelly", "Rust Monster", "Darkmantle", "Giant Spider",
                     "Gelatinous Cube"],
        "bosses": ["Ogre", "Troll", "Gelatinous Cube"],
        "traps": 0.3, "empty": 0.4,
        "biomes": [10, 11],
    },
    "tower": {
        "label": "A wizard's tower or sanctum",
        "blurb": "Guarded rooms full of a mage's work, and what it made.",
        "cave": False, "floor": "wood_planks", "wall": "stone_wall", "base": "stone",
        "rooms": ["library", "laboratory", "summoning circle", "guest room", "menagerie", "observatory", "vault"],
        "denizens": ["Animated Armor", "Animated Flying Sword", "Animated Rug of Smothering", "Gargoyle", "Imp"],
        "bosses": ["Mage", "Flesh Golem", "Stone Golem"],
        "traps": 0.45, "empty": 0.3,
        "biomes": [],
    },
    "tomb": {
        "label": "A royal tomb",
        "blurb": "Where kings, priests or heroes were laid to rest with their treasures and their guards.",
        "cave": False, "floor": "flagstone", "wall": "stone_wall", "base": "stone",
        "rooms": ["antechamber", "burial niches", "sarcophagus hall", "offering room", "false tomb", "guardian hall",
                  "embalming room"],
        "denizens": ["Skeleton", "Zombie", "Ghoul", "Specter", "Mummy"],
        "bosses": ["Mummy", "Wight", "Mummy Lord"],
        "traps": 0.5, "empty": 0.4, "warded": True,
        "biomes": [1, 3],
    },
    "halls": {
        "label": "Delvers' halls",
        "blurb": "Deep halls, forges and galleries cut by master stone-cutters, long abandoned.",
        "cave": False, "floor": "flagstone", "wall": "stone_wall", "base": "stone",
        "rooms": ["hall of pillars", "great forge", "ancestor gallery", "cistern", "barracks", "mess hall", "vault"],
        "denizens": ["Animated Armor", "Gargoyle", "Grick", "Darkmantle", "Ochre Jelly", "Giant Spider"],
        "bosses": ["Stone Golem", "Clay Golem", "Earth Elemental"],
        "traps": 0.35, "empty": 0.35,
        "biomes": [10, 11],
    },
    "ruin": {
        "label": "Ruins of a lost city",
        "blurb": "Broken streets, halls and cellars of a place that was great once.",
        "cave": False, "floor": "cobbles", "wall": "stone_wall", "base": "stone",
        "rooms": ["fallen plaza", "broken colonnade", "overgrown court", "collapsed archive", "cistern", "bath house",
                  "watchtower stump"],
        "denizens": ["Giant Spider", "Ghoul", "Grick", "Gargoyle", "Specter", "Basilisk"],
        "bosses": ["Medusa", "Basilisk", "Lamia"],
        "traps": 0.2, "empty": 0.4,
        "biomes": [],
    },
    "vault": {
        "label": "A lich's vault",
        "blurb": "The hidden sanctum of one who cheated death, guarded by what it bound to serve it.",
        "cave": False, "floor": "flagstone", "wall": "stone_wall", "base": "stone",
        "rooms": ["hall of bound servants", "library", "laboratory", "summoning circle", "ossuary", "embalming room"],
        "denizens": ["Skeleton", "Zombie", "Specter", "Wight", "Wraith", "Flesh Golem"],
        "bosses": ["Lich", "Mummy Lord", "Archmage", "Wraith"],
        "traps": 0.5, "empty": 0.25, "warded": True, "legendary": True,
        "biomes": [],
    },
    "dragon": {
        "label": "A dragon's lair",
        "blurb": "Caverns round a sleeping hoard, and the lesser things that serve or feed the dragon.",
        "cave": True, "floor": "stone", "wall": "stone_wall", "base": "stone",
        "rooms": ["bone-strewn approach", "hoard cavern", "sleeping ledge", "steaming vent", "kobold warrens",
                  "drowned grotto"],
        "denizens": ["Kobold Warrior", "Giant Lizard", "Giant Bat"],
        "bosses": ["Red Dragon", "Red Dragon Wyrmling"],
        "traps": 0.15, "empty": 0.5, "legendary": True,
        "biomes": [],
    },
}

# rooms every dungeon has, and their name on a key
ENTRANCE, STAIRS_DOWN, STAIRS_UP, TREASURE, BOSS = "entrance", "stairs down", "stairs up", "treasure", "boss"

# 2024 DMG encounter budgets: XP per character for a low / moderate / high difficulty fight, by character level
XP_BUDGET = {
    1: (50, 75, 100), 2: (100, 150, 200), 3: (150, 225, 400), 4: (250, 375, 500), 5: (500, 750, 1100),
    6: (600, 1000, 1400), 7: (750, 1300, 1700), 8: (1000, 1700, 2100), 9: (1300, 2000, 2600), 10: (1600, 2300, 3100),
    11: (1900, 2900, 4100), 12: (2200, 3700, 4700), 13: (2600, 4200, 5400), 14: (2900, 4900, 6200),
    15: (3300, 5400, 7800), 16: (3800, 6100, 9800), 17: (4500, 7200, 11700), 18: (5000, 8700, 14200),
    19: (5500, 10700, 17200), 20: (6400, 13200, 22000),
}


def tier(level: int) -> int:
    return 1 if level <= 4 else 2 if level <= 10 else 3 if level <= 16 else 4


# Traps, in our own words: what sets them off, what they do, the save, and damage by tier (setback-to-dangerous).
TRAPS = [
    {"name": "Pit trap", "trigger": "a false flagstone", "effect": "the floor drops into a spiked pit",
     "save": "DEX", "damage": ["2d10", "4d10", "10d10", "18d10"], "type": "piercing"},
    {"name": "Poison needle", "trigger": "a lock or latch", "effect": "a needle jabs the hand that works it",
     "save": "CON", "damage": ["1d10", "3d10", "6d10", "10d10"], "type": "poison"},
    {"name": "Collapsing ceiling", "trigger": "a tripwire across the way", "effect": "stones rain from above",
     "save": "DEX", "damage": ["2d10", "4d10", "10d10", "18d10"], "type": "bludgeoning"},
    {"name": "Fire glyph", "trigger": "crossing a faint carved sigil", "effect": "flame bursts in a 10-foot radius",
     "save": "DEX", "damage": ["2d8", "4d8", "8d8", "14d8"], "type": "fire"},
    {"name": "Dart wall", "trigger": "a pressure plate", "effect": "darts fire from holes in the wall",
     "save": "DEX", "damage": ["1d10", "3d10", "6d10", "10d10"], "type": "piercing"},
    {"name": "Swinging blade", "trigger": "opening the door", "effect": "a scythe-blade sweeps the doorway",
     "save": "DEX", "damage": ["2d8", "4d8", "8d8", "14d8"], "type": "slashing"},
    {"name": "Gas vent", "trigger": "lifting a lid or a loose stone", "effect": "choking gas fills the room",
     "save": "CON", "damage": ["2d6", "4d6", "8d6", "14d6"], "type": "poison"},
    {"name": "Rolling stone", "trigger": "a lever disguised as a sconce", "effect": "a boulder rolls down the passage",
     "save": "STR", "damage": ["2d10", "4d10", "10d10", "18d10"], "type": "bludgeoning"},
]
TRAP_DC = {1: 12, 2: 14, 3: 16, 4: 18}   # save DC by tier; spotting it is the same DC with Wisdom (Perception)

# a hoard's magic item rarities by tier, and coins (gp) per encounter-room / hoard by tier
HOARD_RARITY = {1: ("Common", "Uncommon"), 2: ("Uncommon", "Rare"), 3: ("Rare", "Very Rare"),
                4: ("Very Rare", "Legendary")}
COINS = {1: (10, 60), 2: (60, 400), 3: (400, 2500), 4: (2500, 12000)}
HOARD_COINS = {1: (150, 600), 2: (800, 4000), 3: (5000, 25000), 4: (30000, 120000)}

SECRETS = [
    "a loose stone hides a small cache", "a false bottom in a chest or drawer", "a hollow statue or pillar",
    "a message scratched under a table", "a hidden lever that opens the way on", "a map of the deeper levels",
]


def suggest_kinds(biome: int | None, near_town: bool, mountains: bool) -> list[str]:
    """Kinds that suit the spot, best first (the wizard's first choices)."""
    def score(k: str) -> float:
        d = KINDS[k]
        s = 1.0
        if biome is not None and biome in d["biomes"]:
            s += 1.5
        if near_town and k in ("hideout", "crypt", "temple"):
            s += 1.0
        if mountains and k in ("mine", "lair", "warren"):
            s += 1.2
        return -s
    return sorted(KINDS, key=lambda k: (score(k), k))
