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

Who builds changes it again: a ``people`` (dwarves, elves, halflings, orcs...: PEOPLES) brings its own materials and
shapes, whatever the climate; a ``culture`` (the atlas's culture types: naval, highland, river, lake, nomadic, hunting:
CULTURES) shifts the climate's mix towards what it lives by; and the ``district`` (rich, ordinary, poor: DISTRICTS)
decides who can afford the best of it.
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

# every roof and wall kind there is, and which are the dear ones (dressed stone, tile, metal) and the cheap ones (straw,
# earth, hide, scrap): a rich quarter builds with the first, a poor one with the second. Flat kinds are laid behind a
# parapet.
ROOF_KINDS = {"clay", "slate", "thatch", "shingle", "turf", "flat", "reed", "stoneslate", "bark", "leaf", "copper",
              "glazed", "marble", "basalt", "lead", "hide", "felt", "scrap"}
WALL_KINDS = {"plaster", "stone", "limewash", "mudbrick", "timber", "logs", "halftimber", "weatherboard", "granite",
              "basalt", "marble", "sandstone", "bark", "hide", "felt", "scrap", "brick", "wattle"}
FLAT_ROOFS = {"flat", "basalt"}
DEAR = {"slate", "clay", "copper", "glazed", "marble", "stoneslate", "lead",
        "stone", "limewash", "granite", "basalt", "sandstone", "halftimber", "brick"}
CHEAP = {"thatch", "reed", "turf", "shingle", "flat", "bark", "leaf", "hide", "felt", "scrap",
         "timber", "mudbrick", "logs", "weatherboard", "wattle"}
SHAPES = {"house", "round", "tent", "mound", "tree"}
# what a style has when it doesn't say: ``shapes`` (house: walls and a roof; round: a round house under a cone; tent:
# a yurt or a ridge tent; mound: a burrow dug into a grassy bank, its round door and windows in a stone front, a
# fenced garden and a path before it; tree: round huts on a platform round a great tree's trunk) by weight, and the
# chances of ``stilts`` (the house
# raised on posts over a deck), ``tiers`` (a second, smaller storey stepped up on a flat roof), a ``turret`` (a round
# tower at a corner under a slender cone; ``crystal``: a glowing crystal spire), ``pipes`` (brass pipes and a tank on
# the roof) and a ``forge`` (a broad stone chimney, embers glowing at its mouth); ``bones`` (bone spikes round a
# tent or hut, trophies), ``compound`` (a low wall round a tomb, gravestones inside it); ``tent_sides`` (5: tents of
# hides on five sides round a centre pole; 0: round); whether streets are ``paved`` (else earth lanes and yards, as a
# village has) and with what (``paving``: cobbles, basalt slabs, marble); ``walkways`` (plank walks between stilt
# decks and rope bridges between tree platforms); ``pools`` (a reflecting pool in each square); ``runes`` (a glowing
# rune circle in each square); ``dome_k`` (a dome's radius, of the roof's narrow side); ``nets`` (a net rack and an
# upturned boat beside a house, as fishers keep them), ``racks`` (a drying rack hung with hides, as hunters keep them).
# Stilts under ``STILTS_ALWAYS`` raise a house only near water (a lake or river town builds out over the shallows); at
# or over it, everywhere (a lizardfolk village stands on stilts over the mud whatever is under it).
STYLE_DEFAULTS = {"shapes": {"house": 1}, "stilts": 0.0, "tiers": 0.0, "turret": 0.0, "crystal": False, "pipes": 0.0,
                  "forge": 0.0, "bones": 0.0, "compound": 0.0, "tent_sides": 0, "paved": True, "paving": "cobbles",
                  "walkways": False, "pools": False, "runes": False, "dome_k": 0.3, "nets": 0.0, "racks": 0.0}
STILTS_ALWAYS = 0.8
_PLAIN = {"chimney": 0.0, "smoke_hole": 0.0, "dormers": 0.0, "crossed": 0.0, "dome": 0.0, "dome_m2": 0,
          "terrace": 0.0}

# fantasy peoples: their own roofs, walls, shapes and words, laid over the climate's (whose wear still applies)
PEOPLES = {
    "dwarf": {"town": {"basalt": 4, "stoneslate": 4, "copper": 1}, "village": {"stoneslate": 5, "turf": 3, "basalt": 2},
              "walls": ["granite", "granite", "basalt"],
              "style": {**_PLAIN, "pitch": (16, 24), "eaves": 0.2, "height": (3.0, 4.6), "chimney": 0.5, "tiers": 0.6,
                        "forge": 0.35, "paving": "basalt",
                        "temple": {"walls": "granite", "roof": "basalt", "crown": "tiers"}},
              "say": "dwarven stronghold, massive dark granite and basalt block buildings, heavy stone slab roofs, "
                     "stepped stone halls, geometric rune carvings, glowing forge chimneys, brass fittings",
              "avoid": "thatch, timber houses, flowers"},
    "wood_elf": {"town": {"bark": 4, "leaf": 3, "thatch": 1}, "village": {"leaf": 4, "bark": 4},
                 "walls": ["timber", "bark"],
                 "style": {**_PLAIN, "pitch": (48, 62), "eaves": 0.8, "height": (3.4, 5.0),
                           "shapes": {"tree": 6, "round": 3, "house": 1}, "turret": 0.1, "paved": False,
                           "walkways": True, "temple": {"walls": "bark", "roof": "leaf", "crown": "spire"}},
                 "say": "elven forest village built among giant living trees, round houses on wooden platforms "
                        "around the trunks, rope and vine bridges between the trees, bark shingle and leaf roofs, "
                        "curving organic shapes, flowering vines, hanging lanterns, forest floor paths",
                 "avoid": "stone castle, square blocks, slate"},
    "high_elf": {"town": {"glazed": 4, "marble": 4, "copper": 1}, "village": {"glazed": 3, "marble": 3, "copper": 1},
                 "walls": ["marble", "marble", "limewash"],
                 "style": {**_PLAIN, "pitch": (52, 66), "eaves": 0.3, "height": (5.0, 8.0),
                           "shapes": {"house": 6, "round": 4}, "turret": 0.45, "paving": "marble", "pools": True,
                           "temple": {"walls": "marble", "roof": "copper", "crown": "dome"}},
                 "say": "elegant high elven city, white stone marbled with silver, slender towers, white marble roofs, "
                        "bright blue glazed roof tiles, verdigris copper domes, reflecting pools and water channels, hanging gardens, "
                        "pale marble paving",
                 "avoid": "thatch, mud, shacks"},
    # moon elves (the Realms' "grey elves"): Evereska's way, building into the land rather than over it
    "moon_elf": {"town": {"stoneslate": 3, "marble": 3, "leaf": 3, "glazed": 1}, "village": {"leaf": 4, "stoneslate": 3, "bark": 2},
                 "walls": ["marble", "stone", "bark"],
                 "style": {**_PLAIN, "pitch": (40, 56), "eaves": 0.5, "height": (3.6, 6.0),
                           "shapes": {"round": 4, "house": 4, "tree": 2}, "turret": 0.2, "paving": "marble",
                           "pools": True, "temple": {"walls": "marble", "roof": "leaf", "crown": "spire"}},
                 "say": "moon elven city hidden in a wooded vale, pale stone buildings carved like great trees grown "
                        "together, flowing curved walls, houses set into green hillsides, leaf and moss roofs, "
                        "silver-grey stone paths, still pools, drifting mist, tall old trees among the houses",
                 "avoid": "castle, square blocks, thatch, shacks, mud"},
    # a proud mountain people's citadel in volcanic peaks (Orelin's grey elves): severe cut stone, terraces, hot springs
    "volcanic_citadel": {"town": {"basalt": 5, "stoneslate": 4, "lead": 1}, "village": {"basalt": 4, "stoneslate": 5},
                         "walls": ["granite", "granite", "stone"],
                         "style": {**_PLAIN, "pitch": (14, 22), "eaves": 0.1, "height": (4.0, 7.0), "tiers": 0.5,
                                   "turret": 0.35, "forge": 0.15, "paving": "basalt", "pools": True,
                                   "temple": {"walls": "granite", "roof": "basalt", "crown": "tiers"}},
                         "say": "elven mountain citadel in volcanic peaks, severe pale grey cut stone buildings with "
                                "flat stone roofs and stepped terraces, slender watch towers, high ring walls, black "
                                "basalt paving, steaming hot spring pools, faint orange lava glow in rock fissures, "
                                "grey volcanic ash and pumice ground, a few hardy pines",
                         "avoid": "thatch, timber houses, wooden shacks, market clutter, flowers, lush green grass"},
    "halfling": {"town": {"turf": 6, "thatch": 3, "clay": 1}, "village": {"turf": 8, "thatch": 2},
                 "walls": ["plaster", "brick"],
                 "style": {**_PLAIN, "pitch": (34, 44), "eaves": 0.4, "height": (2.4, 3.2), "chimney": 0.8,
                           "shapes": {"mound": 8, "house": 2}, "paved": False,
                           "temple": {"walls": "plaster", "roof": "thatch", "crown": "none"}},
                 "say": "halfling village of burrows dug into grassy banks, round painted doors and round windows "
                        "set in stone fronts, chimney pots poking out of the turf, fenced flower and vegetable "
                        "gardens, gravel paths, earth lanes, a few long low thatched cottages",
                 "avoid": "towers, castles, cobblestones, paved streets"},
    "orc": {"town": {"hide": 4, "scrap": 3, "shingle": 2, "thatch": 1}, "village": {"hide": 6, "scrap": 2, "thatch": 2},
            "walls": ["logs", "timber", "scrap"],
            "style": {**_PLAIN, "pitch": (24, 38), "eaves": 0.3, "height": (2.6, 4.0), "smoke_hole": 0.6,
                      "crossed": 0.4, "shapes": {"tent": 6, "house": 4}, "tent_sides": 5, "bones": 0.5,
                      "paved": False,
                      "temple": {"walls": "logs", "roof": "hide", "crown": "none"}},
            "say": "crude orc war camp, five sided hide tents on centre poles, rough scrap timber shacks, rusted "
                   "iron sheet roofs, bone trophies and sharpened stakes, spiked barricades, trampled mud",
            "avoid": "neat, tidy, flowers, glass windows"},
    "lizardfolk": {"town": {"reed": 7, "thatch": 2, "bark": 1}, "village": {"reed": 8, "thatch": 2},
                   "walls": ["timber", "wattle"],
                   "style": {**_PLAIN, "pitch": (50, 62), "eaves": 0.9, "height": (2.8, 4.0), "smoke_hole": 0.3,
                             "shapes": {"round": 6, "house": 4}, "stilts": 0.9, "paved": False,
                             "walkways": True,
                             "temple": {"walls": "timber", "roof": "reed", "crown": "none"}},
                   "say": "lizardfolk swamp village, round huts of woven reed and mud on stilts, mossy reed roofs, "
                          "raised wooden walkways between the huts, bones and skulls, mangrove roots, murky water",
                   "avoid": "stone buildings, slate, tiles"},
    "gnome": {"town": {"copper": 4, "glazed": 3, "clay": 3}, "village": {"clay": 4, "copper": 3, "thatch": 2},
              "walls": ["halftimber", "plaster", "brick"],
              "style": {**_PLAIN, "pitch": (46, 60), "eaves": 0.4, "height": (3.4, 5.4), "chimney": 0.5,
                        "dormers": 0.3, "shapes": {"house": 5, "round": 3, "mound": 2}, "turret": 0.3,
                        "pipes": 0.5,
                        "temple": {"walls": "brick", "roof": "copper", "crown": "dome"}},
              "say": "whimsical gnomish town, verdigris copper roofs, colourful glazed tiles, little round tinker "
                     "towers, burrows in grassy banks, brass pipes and clockwork, gears, bright painted shutters",
              "avoid": "grim, ruins, thatch"},
    "necropolis": {"town": {"basalt": 6, "lead": 4}, "village": {"basalt": 6, "lead": 3, "stoneslate": 1},
                   "walls": ["basalt", "granite"],
                   "style": {**_PLAIN, "pitch": (30, 44), "eaves": 0.15, "height": (3.0, 5.0), "dome": 0.6,
                             "dome_m2": 25, "dome_k": 0.42, "tiers": 0.25, "compound": 0.7, "paved": False,
                             "temple": {"walls": "basalt", "roof": "lead", "crown": "spire"}},
                   "say": "grim necropolis, tombs inside walled family compounds, black basalt mausoleums under pale "
                          "stone domes, "
                          "dull lead roofs, rows of gravestones, narrow dusty lanes, obelisks, dead grass",
                   "avoid": "flowers, bright colours, gardens, market stalls"},
    "arcane": {"town": {"glazed": 3, "slate": 3, "marble": 2}, "village": {"slate": 4, "glazed": 3},
               "walls": ["marble", "limewash", "stone"],
               "style": {**_PLAIN, "pitch": (50, 64), "eaves": 0.3, "height": (5.0, 8.0), "chimney": 0.2,
                         "dormers": 0.2, "shapes": {"house": 6, "round": 4}, "turret": 0.6, "crystal": True,
                         "paving": "marble", "runes": True,
                         "temple": {"walls": "marble", "roof": "glazed", "crown": "dome"}},
               "say": "arcane wizard city of pale stone, tall pointed towers, glowing blue crystal spires, glowing "
                      "rune circles inlaid in the paving, luminous glyphs",
               "avoid": "thatch, shacks, mud"},
}

# the atlas's culture types: what a people lives by shifts the climate's mix (``add`` roof weights, ``scale`` them,
# more ``walls``, more of some ``shapes``, a ``style`` change) and adds its words
CULTURES = {
    "generic": {},
    "naval": {"add": {"shingle": 2}, "walls": ["weatherboard", "weatherboard"], "style": {"nets": 0.55},
              "say": "harbour town, tarred weatherboard houses, fishing nets hung to dry on racks, rowing boats "
                     "pulled up and upturned, lobster pots"},
    "highland": {"add": {"stoneslate": 5}, "scale": {"thatch": 0.3, "clay": 0.5}, "walls": ["stone", "granite"],
                 "style": {"height": (3.2, 5.0)}, "say": "highland stone houses under heavy stone slab roofs"},
    "river": {"add": {"reed": 3}, "walls": ["timber", "wattle"], "style": {"stilts": 0.25},
              "say": "riverside town, reed thatch, timber houses, some on stilts"},
    "lake": {"add": {"reed": 4}, "walls": ["timber"], "style": {"stilts": 0.4},
             "say": "lakeside town, reed thatched houses on stilts over the shallows, jetties"},
    "nomadic": {"add": {"felt": 6, "hide": 3}, "shapes": {"tent": 8}, "walls": ["felt"], "style": {"paved": False},
                "say": "nomad camp, round felt yurts and hide tents round a few mud brick buildings, horse lines"},
    "hunting": {"add": {"bark": 3, "shingle": 2}, "scale": {"clay": 0.4, "slate": 0.4}, "walls": ["logs", "logs"],
                "style": {"racks": 0.55},
                "say": "hunters' settlement, log cabins under bark and shingle roofs, hides stretched on drying "
                       "racks, antlers over doors, woodpiles"},
}

# who can afford what: how much likelier (or less) the dear and the cheap kinds are, and the painter's words
DISTRICTS = {
    "rich": {"dear": 3.0, "cheap": 0.25, "say": "wealthy quarter, fine dressed stone townhouses, large houses, "
                                                "walled gardens with trees and hedges, clean swept streets"},
    "ordinary": {"dear": 1.0, "cheap": 1.0, "say": ""},
    "poor": {"dear": 0.2, "cheap": 3.0, "say": "poor quarter, cramped houses, lean-to shacks against the walls, "
                                                "patched roofs, mud and puddles in the street, rubbish"},
}
# district names (from the plan) that point to a rich or a poor quarter; the rest are ordinary
DISTRICT_WORDS = {
    "rich": r"castle|citadel|palace|noble|\bhigh|king|queen|crown|temple|cathedral|upper|garden|gold|merchant",
    "poor": r"slum|shant|mire|marsh|\bmud|\brat|\blow|poor|beggar|tanner|warren|outer|ditch|\brag",
}

# words in a description that point to a people (the first that matches wins; none: the climate's own folk)
# elves come before "arcane": "the elven mages' tower" is an elven place. Which elves: the Realms' "grey elf" is a moon
# elf; sun (gold) elves are its high elves; a faction's own ``building_style`` overrides all of this
PEOPLE_WORDS = {
    "necropolis": r"necropol|city of the dead|tomb city|mausole|undead",
    "volcanic_citadel": r"volcanic citadel",
    "moon_elf": r"(grey|gray|silver|moon)[- ]el(f|v)|eladrin",
    "high_elf": r"(high|sun|gold)[- ]el(f|v)",
    "wood_elf": r"wood[- ]elf|wood[- ]elv|sylvan|\belf|\belv",
    "arcane": r"arcane|wizard|mage|magus|sorcer|academy of magic",
    "dwarf": r"dwar(f|v)",
    "halfling": r"halfling|hobbit|burrow",
    "gnome": r"gnom",
    "orc": r"\borc|goblin|hobgoblin|\bogre|war ?camp",
    "lizardfolk": r"lizard|bullywug|kobold|swamp folk",
}


def people_from(text: str | None) -> str | None:
    """The people a place's description points to (None for none)."""
    t = (text or "").lower()
    return next((p for p, w in PEOPLE_WORDS.items() if re.search(w, t)), None)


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


def buildings(climate: str | None, people: str | None = None, culture: str | None = None) -> dict:
    """What houses are built of in this climate (temperate when it isn't given or known), by this people (their own
    materials and shapes, over the climate's) and culture type (shifting the mix)."""
    base = BUILDINGS.get(climate or "temperate", BUILDINGS["temperate"])
    pe, cu = PEOPLES.get(people or ""), CULTURES.get(culture or "")
    if not pe and not cu:
        return base
    b = {**base, **({k: pe[k] for k in ("town", "village", "walls", "say", "avoid") if k in pe} if pe else {})}
    b["style"] = {**STYLE_DEFAULTS, **base["style"], **(pe["style"] if pe else {})}
    if cu:
        for mix in ("town", "village"):
            m = {k: w * cu.get("scale", {}).get(k, 1.0) for k, w in b[mix].items()}
            for k, w in cu.get("add", {}).items():
                m[k] = m.get(k, 0) + w
            b[mix] = m
        b["walls"] = b["walls"] + cu.get("walls", [])
        shapes = dict(b["style"]["shapes"])
        for k, w in cu.get("shapes", {}).items():
            shapes[k] = shapes.get(k, 0) + w
        b["style"] = {**b["style"], **cu.get("style", {}), "shapes": shapes}
        b["say"] = ", ".join(t for t in (cu.get("say"), b.get("say")) if t)
    return b


def style(b: dict) -> dict:
    """A buildings' style with every key there (STYLE_DEFAULTS for what it doesn't say)."""
    return {**STYLE_DEFAULTS, **b["style"]}


def district_of(name: str | None) -> str:
    """The quarter a plan's district name points to: rich, poor, else ordinary."""
    t = (name or "").lower()
    for d in ("rich", "poor"):
        if t and re.search(DISTRICT_WORDS[d], t):
            return d
    return "ordinary"


def afford(weights: dict, district: str | None) -> dict:
    """Roof or wall weights as a district can afford them: dear kinds likelier in a rich one, cheap in a poor one."""
    d = DISTRICTS.get(district or "ordinary", DISTRICTS["ordinary"])
    return {k: w * (d["dear"] if k in DEAR else d["cheap"] if k in CHEAP else 1.0) for k, w in weights.items()}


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
