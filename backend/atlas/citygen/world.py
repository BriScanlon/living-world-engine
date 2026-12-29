"""What the world says about a town, as a :class:`~atlas.citygen.plan.Spec`: its people, whether it is walled or a
port, its great buildings and its districts' names, from its population, tags and the DM's lore about it."""
from __future__ import annotations

import hashlib
import re
from typing import Any

from atlas.citygen.plan import LAYOUTS, Spec

DISTRICT_KINDS = {"district", "ward", "quarter"}
CITADEL_LAYOUT = {"volcanic_citadel": "citadel"}  # a faction's building style -> the layout its towns get by default
PORT_WORDS = r"\b(port|harbou?r|wharf|wharves|docks?|quays?|anchorage|shipyards?|fleet)\b"
BIG_PORT_WORDS = r"\b(big|great|large|busy|bustling|vast|major|grand) (port|harbou?r)|\bplenty of wharves|\bmany wharves"
WALL_WORDS = r"\b(city walls?|town walls?|the walls|walled|ramparts|gatehouses?|city gates?)\b"
LANDMARK_WORDS = {
    "palace": r"\b(palace|royal court|imperial court|the court|throne room)\b",
    "baths": r"\b(baths|bathhouse|thermae)\b",
    "amphitheatre": r"\b(amphitheatre|amphitheater|arena|colosseum|gladiators?)\b",
    "circus": r"\b(circus|hippodrome|chariot races?)\b",
}


LANDMARK_NAMES = {  # a plan's great building -> what to look for in a place of the town, best first
    "palace": [r"\bpalace\b", r"\broyal court\b"],
    "amphitheatre": [r"\bamphithea(?:tre|ter)\b", r"\b(arena|colosseum)\b"],
    "baths": [r"\b(baths|bathhouse|thermae)\b"],
    "circus": [r"\b(circus|hippodrome)\b"],
    "temple": [r"\btemple\b", r"\b(shrine|sanctuary)\b"],
    "forum": [r"\bforum\b"],
}
LOOSE = {"temple", "forum"}  # named only by a place's name or kind: a description mentioning one is too loose


def landmark_names(inside: list[dict[str, Any]]) -> dict[str, str]:
    """The world's own names for a plan's great buildings: a place in the town whose name says it ("Palace of the
    Sun"), else whose kind does (a ``palace``), else whose description does ("a massive amphitheater"), each word
    in turn, best first. Districts and streets don't count (a "Forum Quarter" isn't the forum's square)."""
    out: dict[str, str] = {}
    places = [l for l in inside if (l.get("location_type") or "").lower() not in DISTRICT_KINDS | {"street", "room"}]
    for kind, pats in LANDMARK_NAMES.items():
        fields = ("name", "location_type") if kind in LOOSE else ("name", "location_type", "description")
        hit = next((l for pat in pats for f in fields for l in places if re.search(pat, str(l.get(f) or ""), re.I)),
                   None)
        if hit:
            out[kind] = hit["name"]
    return out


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
    inside = places_inside(w, place_id)
    # the town's own districts (one under another, like an undercity below the slums, isn't a part of the plan)
    districts = sorted(l["name"] for l in inside
                       if (l.get("location_type") or "").lower() in DISTRICT_KINDS and l.get("parent") == place_id)
    # the tongue its streets are named in: what the DM says of the town, its realm and the realm's seat
    realm = w.controller_of(place_id) or (w.controller_of(d["province"]) if d.get("province") else None)
    r = w.get(realm) or {}
    setting = " ".join([lore, r.get("name") or "", r.get("description") or "",
                        place_lore(w, r["headquarters"]) if r.get("headquarters") else ""])
    from atlas.citygen.streets import style_for
    if layout not in LAYOUTS:  # none asked for: its people's own (a volcanic citadel's holder builds in rings)
        from atlas.local import people_of
        layout = CITADEL_LAYOUT.get(people_of(w, d) or "", "planned")
    return Spec(street_style=style_for(setting, "roman"), population=people, landmark_names=landmark_names(inside), layout=layout,
                walls="boundary" if walled else "none", wharves=wharves, landmarks=marks,
                district_names=districts, seed=_seed(world_seed, place_id, "citygen") % 2 ** 31, name=d.get("name") or "")
