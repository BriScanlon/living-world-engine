"""Where people, creatures and things are over time.

An entity's ``location`` is where it is *now*. Each earlier stay is a closed ``PresenceEdge`` (who, place, from day,
until day), written when it moves; ``WorldView`` on a past day shows it where that edge says. So the time slider,
travel, knowledge and battle strength all see where someone was on the day they look at.

``plan_move`` is pure (the stored doc and its stays in, docs to write out) so the DM's edits and the forecast's
Mutator share it: moving on day ``d`` changes the stay that covers ``d`` from ``d`` to that stay's end. Moving on
the latest stay closes it (an edge for where they were) and sets ``location``; moving inside an earlier stay splits
that edge and leaves the later history alone.
"""
from __future__ import annotations

from typing import Any

from graph import builders as b
from graph.world import WorldView

MOVABLE = ("Character", "Monster", "Item", "Company")


def stays_of(docs: dict[str, dict[str, Any]] | list[dict[str, Any]], who: str) -> list[dict[str, Any]]:
    vals = docs.values() if isinstance(docs, dict) else docs
    return sorted((d for d in vals if d["@type"] == "PresenceEdge" and d.get("who") == who),
                  key=lambda d: (d["in_world_start"], d["in_world_end"]))


def plan_move(stored: dict[str, Any], stays: list[dict[str, Any]], place: str | None, day: int, *,
              by_event: str | None = None, session: str | None = None,
              note: str | None = None) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """What to write to put ``stored`` (as saved) at ``place`` from ``day``: (edges, the doc if its location changes).
    ``place`` None = nowhere in particular (no location)."""
    if stored["@type"] not in MOVABLE:
        raise ValueError(f"A {stored['@type'].lower()} doesn't move")
    covering = next((s for s in stays if s["in_world_start"] <= day < s["in_world_end"]), None)
    if covering:  # an earlier stay: from day until it ended, they were at place instead
        if covering["place"] == place:
            return [], None
        out = [b.end(covering, day, by_event=by_event)]  # from its start (empty if it began that day) to day
        if place:
            out.append(b.presence(stored["@id"], place, start=day, end=covering["in_world_end"], session=session,
                                  source_event=by_event, note=note))
        return out, None
    here = stored.get("location")
    if here == place:
        return [], None
    since = max([s["in_world_end"] for s in stays if s["in_world_end"] <= day]
                + [stored.get("in_world_start") or 0])
    out = []
    if here and since < day:  # where they were until now becomes history
        out.append(b.presence(stored["@id"], here, start=since, end=day, session=session, source_event=by_event,
                              note=note))
    doc = {k: v for k, v in stored.items() if k != "location"}
    if place:
        doc["location"] = place
    return out, doc


def move(w: WorldView, who: str, place: str | None, *, by_event: str | None = None, session: str | None = None,
         note: str | None = None) -> list[dict[str, Any]]:
    """Docs to write to move ``who`` to ``place`` from the view's day (``w.day``, or its latest day)."""
    stored = w.saved(who)
    if not stored:
        raise LookupError(f"{who} isn't in the world")
    day = w.day if w.day is not None else w.max_day()
    edges, doc = plan_move(stored, stays_of(w.all, who), place, day, by_event=by_event, session=session, note=note)
    return edges + ([doc] if doc else [])


def whereabouts(w: WorldView, who: str) -> list[dict[str, Any]]:
    """Where it has been, oldest first, and where it is now (``to`` None): for its card."""
    stored = w.saved(who) or {}
    stays = [s for s in stays_of(w.all, who) if s["in_world_end"] > s["in_world_start"]]
    out = [{"id": s["place"], "name": w.name(s["place"]), "from": s["in_world_start"], "to": s["in_world_end"]}
           for s in stays]
    if stored.get("location"):
        since = max([s["in_world_end"] for s in stays] + [stored.get("in_world_start") or 0])
        out.append({"id": stored["location"], "name": w.name(stored["location"]), "from": since, "to": None})
    return out
