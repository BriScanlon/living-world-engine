"""Find things in the world by name for the atlas's search box: places, provinces, realms and people."""
from __future__ import annotations

import re
from typing import Any

from atlas.travel import coords
from graph.world import WorldView

ORDER = {"Location": 0, "Province": 1, "Faction": 2, "Character": 3}  # places first on a tie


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


def search(w: WorldView, q: str, limit: int = 12) -> list[dict[str, Any]]:
    q = q.strip().lower()
    if len(q) < 2:
        return []
    hits = []
    for d in w.of_type(*ORDER):
        s = _score(q, [d.get("name") or ""] + list(d.get("aliases") or []))
        if s is None:
            continue
        xy = coords(w, d["@id"])
        kind = d.get("location_type") if d["@type"] == "Location" else {"Province": "province", "Faction": "realm"}.get(
            d["@type"]) or d.get("role") or "person"
        hits.append((s, ORDER[d["@type"]], (d.get("name") or "").lower(),
                     {"id": d["@id"], "name": d.get("name") or d["@id"], "type": d["@type"], "kind": kind,
                      "lon": xy[0] if xy else None, "lat": xy[1] if xy else None}))
    hits.sort(key=lambda h: h[:3])
    return [h[3] for h in hits[:limit]]
