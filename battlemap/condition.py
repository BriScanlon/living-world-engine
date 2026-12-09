"""How well kept a place is: one of LEVELS, read from its description, shared by prep, build and paint.

A well kept castle has clean grey stone; a tired market town has grime in the joints and moss on its roofs; a
forgotten keep is green with ivy and weeds. Each level sets how much grime the materials carry and how green it is,
how much ivy climbs the walls, how thick the weeds grow, and what the painter is told (and told to avoid).
"""
import re

LEVELS = {
    "pristine": {"grime": 0.35, "moss": 0.0, "ivy": 0.0, "weeds": 0.6,
                 "say": "well kept, clean dressed grey stone, crisp neat masonry",
                 "avoid": "moss, ivy, weeds, grass on walls, grass on stone, ruins, cracked stone"},
    "kept": {"grime": 0.8, "moss": 0.2, "ivy": 0.05, "weeds": 1.0, "say": "", "avoid": ""},
    "worn": {"grime": 1.3, "moss": 0.55, "ivy": 0.3, "weeds": 1.5,
             "say": "weathered old grey stone, dark moss in the cracks, grime, a few weeds at the wall feet",
             "avoid": "clean new stone, bright green, grass on walls, leaves on cobblestones"},
    "overgrown": {"grime": 1.8, "moss": 1.0, "ivy": 1.0, "weeds": 5.0,
                  "say": "overgrown, ivy climbing the walls, thick moss on stone and roofs, weeds and long grass "
                         "between the stones, neglected",
                  "avoid": "clean stone, neat, tidy"},
}

# words in a description that point to a level (first match from the ends inwards wins; "kept" when nothing matches)
WORDS = {
    "overgrown": r"overgrown|abandon|ruin|forgotten|derelict|crumbl|ivy|wild|neglect|desert(ed)?|decay|haunt",
    "pristine": r"pristine|immaculate|gleaming|well[- ]kept|well[- ]maintained|royal|palace|new[- ]?built|"
                r"spotless|polished|grand|wealthy|rich",
    "worn": r"old|weather|worn|shabby|poor|tired|faded|damp|moss|slum|run[- ]down|fishing|rough",
}


def from_text(text: str | None) -> str:
    """The level a place's description suggests ("kept" for none)."""
    t = (text or "").lower()
    for level in ("overgrown", "pristine", "worn"):
        if re.search(WORDS[level], t):
            return level
    return "kept"


def get(level: str | None) -> dict:
    return LEVELS.get(level or "kept", LEVELS["kept"])
