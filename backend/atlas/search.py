"""Find things in the world by name for the atlas's search box: places, provinces, realms, people, creatures and
things, each with where it is (to fly there). The party's view finds only places the party knows."""
from __future__ import annotations

import re
from typing import Any

from atlas.travel import coords
from graph.world import WorldView

ORDER = {"Location": 0, "Province": 1, "Faction": 2, "Character": 3, "Company": 4, "Monster": 5, "Item": 6}  # places first
PARTY_TYPES = ("Location",)


def _score(q: str, names: list[str]) -> int | None:
    """0 the whole name, 1 its start, 2 the start of a word in it, 3 anywhere in it; None no match."""
    best = None
    for n in names:
        n = n.lower()
        s = 0 if n == q else 1 if n.startswith(q) else 2 if any(w.startswith(q) for w in re.split(r"[\s'’-]+", n)) \
            else 3 if q in n else None
        if s is not None and (best is None or s < best):
            best = s
    return best


def _kind(d: dict[str, Any]) -> str | None:
    t = d["@type"]
    if t == "Location":
        return d.get("location_type")
    if t == "Monster":
        return "creature"
    if t == "Item":
        return d.get("item_type") or "thing"
    if t == "Company":
        return d.get("company_kind") or "company"
    return {"Province": "province", "Faction": "realm"}.get(t) or d.get("role") or "person"


def _where(w: WorldView, d: dict[str, Any]) -> str | None:
    """What it's in, in words: a person's or thing's place, a place's parent or province, a realm's seat."""
    if d.get("on_road"):
        return f"on the road to {w.name(d['on_road']['to'])}"
    for k in ("location", "parent", "headquarters", "province"):
        if d.get(k) and w.get(d[k]):
            return w.name(d[k])
    return None


def search(w: WorldView, q: str, limit: int = 12, view: str = "dm") -> list[dict[str, Any]]:
    q = q.strip().lower()
    if len(q) < 2:
        return []
    pv = None
    if view == "party":
        from atlas import party
        pv = party.view(w)
    hits = []
    for d in w.of_type(*(PARTY_TYPES if pv else ORDER)):
        if pv and not pv.place_state(d["@id"]):
            continue  # fog: the players can't find what they don't know
        s = _score(q, [d.get("name") or ""] + list(d.get("aliases") or []))
        if s is None:
            continue
        xy = coords(w, d["@id"])
        hits.append((s, ORDER[d["@type"]], (d.get("name") or "").lower(),
                     {"id": d["@id"], "name": d.get("name") or d["@id"], "type": d["@type"], "kind": _kind(d),
                      "where": _where(w, d), "lon": xy[0] if xy else None, "lat": xy[1] if xy else None}))
    hits.sort(key=lambda h: h[:3])
    return [h[3] for h in hits[:limit]]
