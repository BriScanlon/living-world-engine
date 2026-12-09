"""How well kept a place is: one of LEVELS, read from its description, and its CLIMATES, from its biome (with what
its houses are built of: BUILDINGS); shared by prep, build and paint.

A well kept castle has clean grey stone; a tired market town has grime in the joints and moss on its roofs; a
forgotten keep is green with ivy and weeds. Each level sets how much grime the materials carry and how green it is,
how much ivy climbs the walls, how thick the weeds grow, and what the painter is told (and told to avoid).

The climate decides what neglect looks like: moss and ivy need rain. In dry country (deserts, steppe, savanna, the
frozen wastes) a neglected place is dusty, sun-bleached and cracked with dry scrub in its joints, never green; in a
rainforest or a fen everything greens faster; in the cold north lichen and a little moss, never ivy.

What people build with follows the climate too: in dry country whitewashed and mud-brick houses under flat earth
roofs or terracotta tiles (little straw, little timber); in temperate lands the familiar mix of thatch, slate and tile
over plaster and stone; where it pours, timber houses under steep thatch and wooden shingle; in the cold north log
houses under turf and shingle.
"""
import re

LEVELS = {
    "pristine": {"grime": 0.35, "moss": 0.0, "ivy": 0.0, "weeds": 0.6,
                 "say": "well kept, clean dressed grey stone, crisp neat masonry",
                 "avoid": "moss, ivy, weeds, grass on walls, grass on stone, ruins, cracked stone"},
    "kept": {"grime": 0.8, "moss": 0.2, "ivy": 0.05, "weeds": 1.0, "say": "", "avoid": ""},
    "worn": {"grime": 1.3, "moss": 0.55, "ivy": 0.3, "weeds": 1.5,
             "say": "weathered old grey stone, dark moss in the cracks, grime, a few weeds at the wall feet",
             "avoid": "clean new stone, bright green, grass on walls, leaves on cobblestones",
             "dry_say": "weathered sun-bleached stone, dust and grit in the cracks, a few dry weeds at the wall feet"},
    "overgrown": {"grime": 1.8, "moss": 1.0, "ivy": 1.0, "weeds": 5.0,
                  "say": "overgrown, ivy climbing the walls, thick moss on stone and roofs, weeds and long grass "
                         "between the stones, neglected",
                  "avoid": "clean stone, neat, tidy",
                  "dry_say": "neglected, cracked weathered stone, drifted sand and dust against the walls, "
                             "sparse dry thorn scrub between the stones"},
}

# what the climate does to a level: moss, ivy and weeds scaled; ``dust`` (0..1) turns grime pale and dusty
CLIMATES = {
    "dry": {"moss": 0.0, "ivy": 0.0, "weeds": 0.5, "dust": 1.0,
            "say": "dry dusty ground, pale sun-bleached stone",
            "avoid": "moss, ivy, green moss on stone, lush green grass, green roofs, hay, straw on roofs, "
                     "orange straw roofs"},
    "temperate": {"moss": 1.0, "ivy": 1.0, "weeds": 1.0, "dust": 0.0, "say": "", "avoid": ""},
    "wet": {"moss": 1.4, "ivy": 1.3, "weeds": 1.2, "dust": 0.0, "say": "", "avoid": "dust, sand, dry ground"},
    "cold": {"moss": 0.5, "ivy": 0.0, "weeds": 0.6, "dust": 0.0, "say": "", "avoid": "ivy, palm trees, sand"},
}

# what houses are built of, by climate: roof kinds by weight (a town's and a village's), wall kinds (picked evenly)
# and what the painter is told. Roof kinds: clay (tiles), slate, thatch, shingle (wood), turf, flat (earth behind a
# parapet); wall kinds: plaster, stone, limewash, mudbrick, timber, logs
BUILDINGS = {
    "dry": {"town": {"clay": 6, "flat": 5}, "village": {"flat": 6, "clay": 2, "thatch": 1},
            "walls": ["limewash", "limewash", "mudbrick", "stone"],
            "say": "whitewashed and mud brick houses, flat earthen roofs, terracotta clay tile roofs"},
    "temperate": {"town": {"clay": 5, "slate": 3, "thatch": 2}, "village": {"clay": 2, "slate": 1, "thatch": 7},
                  "walls": ["plaster", "stone"], "say": ""},
    "wet": {"town": {"thatch": 4, "shingle": 4, "clay": 2}, "village": {"thatch": 7, "shingle": 3},
            "walls": ["timber", "timber", "plaster"],
            "say": "timber houses, steep thatched roofs, wooden shingle roofs"},
    "cold": {"town": {"slate": 4, "shingle": 4, "turf": 2}, "village": {"turf": 5, "shingle": 4, "slate": 1},
             "walls": ["logs", "logs", "stone"],
             "say": "log houses, grass covered turf roofs, wooden shingle roofs, grey slate roofs"},
}

# words in a description that point to a level (first match from the ends inwards wins; "kept" when nothing matches)
WORDS = {
    "overgrown": r"overgrown|abandon|ruin|forgotten|derelict|crumbl|\bivy\b|\bwild\b|neglect|deserted|decay|"
                 r"haunt",
    "pristine": r"pristine|immaculate|gleaming|well[- ]kept|well[- ]maintained|royal|palace|new[- ]?built|"
                r"spotless|polished|grand|wealthy|rich",
    "worn": r"\bold\b|weather|\bworn\b|shabby|\bpoor\b|tired|faded|damp|moss|slum|run[- ]down|fishing|rough",
}


def from_text(text: str | None) -> str:
    """The level a place's description suggests ("kept" for none)."""
    t = (text or "").lower()
    for level in ("overgrown", "pristine", "worn"):
        if re.search(WORDS[level], t):
            return level
    return "kept"


def buildings(climate: str | None) -> dict:
    """What houses are built of in this climate (temperate when it isn't given or known)."""
    return BUILDINGS.get(climate or "temperate", BUILDINGS["temperate"])


def get(level: str | None, climate: str | None = None) -> dict:
    """The level's settings as the climate makes them (temperate when it isn't given or known)."""
    lv = LEVELS.get(level or "kept", LEVELS["kept"])
    cl = CLIMATES.get(climate or "temperate", CLIMATES["temperate"])
    if cl is CLIMATES["temperate"]:
        return {**lv, "dust": 0.0}
    dry = cl["dust"] > 0
    say = lv.get("dry_say", lv["say"]) if dry else lv["say"]
    if dry and level == "pristine":
        say = "well kept, clean dressed pale stone, crisp neat masonry"
    if cl["ivy"] == 0:  # no ivy grows here: none in the words either
        say = ", ".join(p for p in say.split(", ") if "ivy" not in p)
    return {**lv, "moss": min(1.0, lv["moss"] * cl["moss"]), "ivy": min(1.0, lv["ivy"] * cl["ivy"]),
            "weeds": lv["weeds"] * cl["weeds"], "dust": cl["dust"],
            "say": ", ".join(s for s in (say, cl["say"]) if s),
            "avoid": ", ".join(s for s in (lv["avoid"], cl["avoid"]) if s)}
