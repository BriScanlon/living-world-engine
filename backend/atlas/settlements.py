"""Settlement sizes: how many people live in a hamlet, a village, a town, a city or a capital.

The ranges are the Dungeon Master's Guide's (hamlet 21-60, village 61-200, small and large town 201-5,000, small
and large city 5,001-25,000, metropolis above). A new world's settlements get their populations from them
(:func:`population_for`), and a place's type follows from its population (:func:`kind_for`). The population then
sizes everything drawn of the place: Watabou's plans (``atlas.townplan``) and our own (``atlas.citygen``).
"""
from __future__ import annotations

SIZES = {  # kind: (fewest, most) people
    "hamlet": (20, 60),
    "village": (61, 200),
    "town": (201, 5_000),
    "city": (5_001, 25_000),
    "capital": (25_001, 60_000),
}
ORDER = ["hamlet", "village", "town", "city", "capital"]


def kind_for(people: int, capital: bool = False, floor: str = "hamlet") -> str:
    """The type of a place of ``people``: a capital is a capital; otherwise the largest size it reaches, but never
    below ``floor`` (an atlas's towns stay towns: villages and hamlets are the globe's own dots)."""
    if capital:
        return "capital"
    kind = next((k for k in reversed(ORDER[:-1]) if people >= SIZES[k][0]), "hamlet")
    return kind if ORDER.index(kind) >= ORDER.index(floor) else floor


def population_for(kind: str, share: float) -> int:
    """A population within ``kind``'s range: ``share`` 0 the fewest, 1 the most, spread geometrically (most places
    of a kind are small; a few are large)."""
    lo, hi = SIZES[kind]
    share = min(1.0, max(0.0, share))
    return int(round(lo * (hi / lo) ** share))
