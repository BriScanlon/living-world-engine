"""What the world says about a town, as a :class:`~atlas.citygen.plan.Spec`: its people, whether it is walled or a
port, its great buildings and its districts' names, from its population, tags and the DM's lore about it."""
from __future__ import annotations

import hashlib
import re
from typing import Any

from atlas.citygen.plan import LAYOUTS, Spec

DISTRICT_KINDS = {"district", "ward", "quarter"}
PORT_WORDS = r"\b(port|harbou?r|wharf|wharves|docks?|quays?|anchorage|shipyards?|fleet)\b"
BIG_PORT_WORDS = r"\b(big|great|large|busy|bustling|vast|major|grand) (port|harbou?r)|\bplenty of wharves|\bmany wharves"
WALL_WORDS = r"\b(city walls?|town walls?|the walls|walled|ramparts|gatehouses?|city gates?)\b"
LANDMARK_WORDS = {
    "palace": r"\b(palace|royal court|imperial court|the court|throne room)\b",
    "baths": r"\b(baths|bathhouse|thermae)\b",
    "amphitheatre": r"\b(amphitheatre|amphitheater|arena|colosseum|gladiators?)\b",
    "circus": r"\b(circus|hippodrome|chariot races?)\b",
}


def _seed(*parts: Any) -> int:
    return int(hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:8], 16)


def spec_for(w, place_id: str, *, layout: str | None = None, world_seed: str = "", coastal: bool = False) -> Spec:
    """The plan's spec for a town on the world's view ``w``. ``coastal``: the atlas has sea by it."""
    from atlas.service import place_lore, places_inside
    d = w.get(place_id) or {}
    lore = place_lore(w, place_id)
    people = int(d.get("population") or 0) or 2000
    capital = d.get("location_type") == "capital"
    said = lambda pat: re.search(pat, lore, re.I) is not None  # noqa: E731
    port = coastal and ("port" in (d.get("tags") or []) or said(PORT_WORDS))
    wharves = 0
    if port:
        wharves = max(3, min(18, round(people / 5000)))
        if said(BIG_PORT_WORDS):
            wharves = max(wharves, min(24, round(people / 3500)))
    walled = capital or people >= 20_000 or said(WALL_WORDS)
    marks = ["forum", "temple"]
    marks += [k for k, pat in LANDMARK_WORDS.items() if said(pat)]
    if capital and "palace" not in marks:
        marks.append("palace")
    for k, need in (("baths", 8_000), ("amphitheatre", 25_000), ("circus", 60_000)):
        if people >= need and k not in marks:
            marks.append(k)
    districts = sorted(l["name"] for l in places_inside(w, place_id)
                       if (l.get("location_type") or "").lower() in DISTRICT_KINDS)
    # the tongue its streets are named in: what the DM says of the town, its realm and the realm's seat
    realm = w.controller_of(place_id) or (w.controller_of(d["province"]) if d.get("province") else None)
    r = w.get(realm) or {}
    setting = " ".join([lore, r.get("name") or "", r.get("description") or "",
                        place_lore(w, r["headquarters"]) if r.get("headquarters") else ""])
    from atlas.citygen.streets import style_for
    return Spec(street_style=style_for(setting, "roman"), population=people, layout=layout if layout in LAYOUTS else "planned",
                walls="boundary" if walled else "none", wharves=wharves, landmarks=marks,
                district_names=districts, seed=_seed(world_seed, place_id, "citygen") % 2 ** 31, name=d.get("name") or "")
