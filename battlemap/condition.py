"""How well kept a place is: one of LEVELS, read from its description, and its CLIMATES, from its biome (with what
its houses are built of: BUILDINGS); shared by prep, build and paint.

A well kept castle has clean grey stone; a tired market town has grime in the joints and moss on its roofs; a
forgotten keep is green with ivy and weeds. Each level sets how much grime the materials carry and how green it is,
how much ivy climbs the walls, how thick the weeds grow, and what the painter is told (and told to avoid).

The climate decides what neglect looks like: moss and ivy need rain. In dry country (deserts, steppe, savanna) a neglected place is dusty, sun-bleached and cracked with dry scrub in its joints, never green; in a
rainforest or a fen everything greens faster; in warm Mediterranean country it is mostly dust with a little green; in the cold north lichen and a little moss, never ivy.

What people build with follows the climate too: in hot dry country whitewashed houses (white throws back the sun)
under flat roofs and domes; in warm Mediterranean lands whitewash under terracotta tiles; in temperate lands the familiar mix of thatch, slate and tile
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
    "warm": {"moss": 0.15, "ivy": 0.4, "weeds": 0.8, "dust": 0.5,
             "say": "sunny warm ground, pale stone",
             "avoid": "thick moss, lush green roofs, hay, straw on roofs"},
    "temperate": {"moss": 1.0, "ivy": 1.0, "weeds": 1.0, "dust": 0.0, "say": "", "avoid": ""},
    "wet": {"moss": 1.4, "ivy": 1.3, "weeds": 1.2, "dust": 0.0, "say": "", "avoid": "dust, sand, dry ground"},
    "cold": {"moss": 0.5, "ivy": 0.0, "weeds": 0.6, "dust": 0.0, "say": "", "avoid": "ivy, palm trees, sand"},
}

# what houses are built of, by climate: roof kinds by weight (a town's and a village's), wall kinds (picked evenly)
# and what the painter is told. Roof kinds: clay (tiles), slate, thatch, shingle (wood), turf, flat (earth behind a
# parapet); wall kinds: plaster, stone, limewash, mudbrick, timber, logs. ``style``: how they are shaped, after the
# regions fantasy maps draw from (southern desert cities, the familiar temperate town, fen and jungle villages, the
# Norse-like north): roof ``pitch`` (degrees), ``eaves`` (m), wall ``height`` (m), chances of a ``chimney``, a
# ``smoke_hole`` (a dark hole at the ridge where there is no chimney), ``dormers``, ``crossed`` gable boards, a
# ``dome`` on a big flat-roofed house (over ``dome_m2``), a ``terrace`` (rugs, pots, an awning, a stair hut on a flat
# roof), and the ``temple``: its walls, roof and ``crown`` (dome, spire or none); ``avoid``: what the painter must not
# make of them
BUILDINGS = {
    "dry": {"town": {"flat": 8, "clay": 2}, "village": {"flat": 8, "clay": 1},
            "walls": ["limewash", "limewash", "limewash", "mudbrick"],
            "style": {"pitch": (18, 26), "eaves": 0.25, "height": (3.6, 6.0), "chimney": 0.1, "smoke_hole": 0.0,
                      "dormers": 0.0, "crossed": 0.0, "dome": 0.4, "dome_m2": 60, "terrace": 0.7,
                      "temple": {"walls": "limewash", "roof": "flat", "crown": "dome"}},
            "say": "brilliant white whitewashed houses, flat white roofs, white domes, rooftop terraces with rugs and "
                   "striped awnings"},
    "warm": {"town": {"clay": 9, "flat": 2}, "village": {"clay": 8, "flat": 2},
             "walls": ["limewash", "limewash", "limewash", "plaster", "stone"],
             "style": {"pitch": (20, 28), "eaves": 0.35, "height": (4.2, 7.0), "chimney": 0.25, "smoke_hole": 0.0,
                       "dormers": 0.0, "crossed": 0.0, "dome": 0.15, "dome_m2": 90, "terrace": 0.6,
                       "temple": {"walls": "limewash", "roof": "clay", "crown": "spire"}},
             "say": "whitewashed houses, terracotta clay tile roofs, low pitched orange tiled roofs, Mediterranean town"},
    "temperate": {"town": {"clay": 5, "slate": 3, "thatch": 2}, "village": {"clay": 2, "slate": 1, "thatch": 7},
                  "walls": ["plaster", "stone"],
                  "style": {"pitch": (33, 42), "eaves": 0.4, "height": (4.8, 7.5), "chimney": 0.7, "smoke_hole": 0.0,
                            "dormers": 0.3, "crossed": 0.0, "dome": 0.0, "dome_m2": 0, "terrace": 0.0,
                            "temple": {"walls": "stone", "roof": "slate", "crown": "spire"}},
                  "say": ""},
    "wet": {"town": {"thatch": 4, "shingle": 4, "clay": 2}, "village": {"thatch": 7, "shingle": 3},
            "walls": ["timber", "timber", "plaster"],
            "style": {"pitch": (48, 58), "eaves": 1.0, "height": (4.0, 6.0), "chimney": 0.0, "smoke_hole": 0.0,
                      "dormers": 0.0, "crossed": 0.0, "dome": 0.0, "dome_m2": 0, "terrace": 0.0,
                      "temple": {"walls": "timber", "roof": "thatch", "crown": "none"}},
            "say": "timber houses, steep dark brown reed thatched roofs with deep overhanging eaves, wooden shingle roofs",
            "avoid": "grass on roofs, grass covered roofs, green roofs, meadow on roofs"},
    "cold": {"town": {"slate": 4, "shingle": 4, "turf": 2}, "village": {"turf": 5, "shingle": 4, "slate": 1},
             "walls": ["logs", "logs", "stone"],
             "style": {"pitch": (38, 50), "eaves": 0.5, "height": (3.2, 4.6), "chimney": 0.15, "smoke_hole": 0.8,
                       "dormers": 0.0, "crossed": 0.6, "dome": 0.0, "dome_m2": 0, "terrace": 0.0,
                       "temple": {"walls": "logs", "roof": "shingle", "crown": "spire"}},
             "say": "log longhouses, grass covered turf roofs, wooden shingle roofs, smoke holes, grey slate roofs"},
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
