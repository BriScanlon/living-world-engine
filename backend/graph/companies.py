"""Companies: bodies that move together (an army, a war band, an adventuring party, a caravan, a spy ring).

A ``Company`` has a faction, a leader, named members (Characters with ``company``), rank and file (``troops`` of
``srd_ref``, a guard by default) and a ``location``. A march is a ``JourneyEdge`` from the day it sets out until it
arrives, along the road ``atlas.travel`` finds, at the company's pace. Ordering a march writes it at once: where
the company set out from becomes a past stay (graph.presence) and its location becomes where it is bound. A view of
a day during the march (``WorldView._where_they_were``) puts the company on the road: no location, and ``on_road``
says how far along it is (``on_road``), so the map draws it there and nobody counts it as being anywhere.
"""
from __future__ import annotations

import json
import math
from typing import Any

from graph import builders as b
from graph.world import WorldView

PACE_OF = {"army": "army", "warband": "foot", "adventurers": "foot", "caravan": "foot", "spies": "horse"}
PACES = ("army", "foot", "horse")


def pace_for(doc: dict[str, Any]) -> str:
    return PACE_OF.get(doc.get("company_kind") or "", "foot") if doc["@type"] == "Company" else "foot"


def _along(path: list[list[float]], t: float) -> tuple[tuple[float, float], int]:
    """The point a fraction ``t`` of the way along ``path`` (by distance), and the index of the next vertex."""
    from atlas.travel import haversine_km
    if len(path) < 2:
        return (tuple(path[0]) if path else (0.0, 0.0)), len(path)
    legs = [haversine_km(tuple(a), tuple(c)) for a, c in zip(path, path[1:])]
    total = sum(legs) or 1.0
    want, gone = max(0.0, min(1.0, t)) * total, 0.0
    for i, km in enumerate(legs):
        if gone + km >= want and km > 0:
            f = (want - gone) / km
            a, c = path[i], path[i + 1]
            return (a[0] + (c[0] - a[0]) * f, a[1] + (c[1] - a[1]) * f), i + 1
        gone += km
    return tuple(path[-1]), len(path)


def on_road(j: dict[str, Any], day: int | None) -> dict[str, Any]:
    """Where a journey has got to on ``day``: position, what's left of the road, where it's bound and when it arrives."""
    path = json.loads(j.get("route") or "[]")
    start, end = j["in_world_start"], j["in_world_end"]
    t = 0.0 if day is None else (day - start + 0.5) / max(1, end - start)  # midday: a day's march under way
    (lon, lat), nxt = _along(path, t)
    return {"journey": j["@id"], "from": j.get("from_place"), "to": j["to_place"], "set_out": start, "arrives": end,
            "pace": j.get("pace"), "lon": round(lon, 4), "lat": round(lat, 4),
            "ahead": [[round(lon, 4), round(lat, 4)], *path[nxt:]], "behind": [*path[:nxt], [round(lon, 4), round(lat, 4)]]}


def march(store, who: str, to: str, branch: str = "main", day: int | None = None, pace: str | None = None,
          note: str | None = None) -> dict[str, Any]:
    """Order ``who`` (a company or a person) to ``to`` from ``day`` (default the branch's latest): the journey along the
    roads at its pace, written in one ``[dm] Edited <name>: marches on <place>`` commit. Redirects a march under way
    from where it has got to."""
    from atlas.travel import coords, for_world, route
    from graph.presence import plan_move, stays_of
    docs = store.all_documents(branch)
    day = day if day is not None else WorldView(docs).max_day()
    w = WorldView(docs, day)
    d, dest = w.get(who), w.get(to)
    if not d or d["@type"] not in ("Company", "Character"):
        raise ValueError("Only a company or a person can be sent on a march")
    if not dest or dest["@type"] != "Location":
        raise ValueError("March to a place")
    pace = pace or pace_for(d)
    if pace not in PACES:
        raise ValueError(f"pace is one of {', '.join(PACES)}")
    stored = w.saved(who)
    later = [s for s in stays_of(w.all, who) + [j for j in w.all.values() if j["@type"] == "JourneyEdge"
                                                 and j.get("who") == who] if s["in_world_start"] > day]
    if later:
        raise ValueError(f"{d['name']} has moved since day {day}: order marches from the latest day")
    trav = for_world(w)
    out: list[dict[str, Any]] = []
    road = d.get("on_road")
    if road:  # turned about on the road: the journey ends here, a new one starts from this spot
        out.append(b.end(w.all[road["journey"]], day))
        start, origin = (road["lon"], road["lat"]), None
    else:
        origin = d.get("location")
        if origin == to:
            raise ValueError(f"{d['name']} is already there")
        start = coords(w, origin) if origin else None
    end = coords(w, to)
    if not start or not end:
        raise ValueError("Both ends of the march need a place on the map")
    if origin and trav.settlement(origin) and trav.settlement(origin) == trav.settlement(to):
        days, r = 0, None  # across town: no journey
    else:
        r = route(start, end, trav.net, trav.land, trav.ground)
        days = max(1, math.ceil(r.days(pace) - 1e-9))
    if road:
        doc = {**stored, "location": to}
    else:
        edges, doc = plan_move(stored, stays_of(w.all, who), to, day, note=note)
        out += edges
    if doc:
        out.append({k: v for k, v in doc.items() if k != "on_road"})
    jr = None
    if r is not None:
        jr = b.journey(who, to, r.path, start=day, end=day + days, pace=pace, km=r.km, from_place=origin, note=note)
        out.append(jr)
    # its named people go with it: those with it where it set out (or on the road with it)
    for c in (members(w, who) if d["@type"] == "Company" else []):
        with_it = bool(road and c.get("on_road")) or bool(
            origin and c.get("location") and trav.settlement(c["location"]) == trav.settlement(origin))
        if not with_it:
            continue
        cs = w.saved(c["@id"])
        if c.get("on_road"):
            out.append(b.end(w.all[c["on_road"]["journey"]], day))
            out.append({**cs, "location": to})
        else:
            e2, d2 = plan_move(cs, stays_of(w.all, c["@id"]), to, day, note=note)
            out += e2 + ([d2] if d2 else [])
        if r is not None:
            out.append(b.journey(c["@id"], to, r.path, start=day, end=day + days, pace=pace, km=r.km,
                                 from_place=origin, note=note))
    store.upsert(out, branch, f"[dm] Edited {d['name']}: marches on {dest['name']}")
    return {"id": who, "to": to, "day": day, "arrives": day + days, "days": days, "pace": pace,
            "km": round(r.km) if r else 0, "journey": jr["@id"] if jr else None}


def members(w: WorldView, company: str) -> list[dict[str, Any]]:
    return [c for c in w.of_type("Character") if c.get("company") == company]
