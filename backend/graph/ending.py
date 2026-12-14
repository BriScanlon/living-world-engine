"""The DM ends something: a person dies or leaves for good, a faction disbands, a place is destroyed, a thing is lost.

Nothing is deleted (the bi-temporal rule): the doc gets ``in_world_end`` on the day, and so does what only makes sense
while it exists: its ties both ways, its wants, needs and fears, what it holds (CONTROLS / OWNS), its active goals
(abandoned) and its own knowledge. People of a disbanded faction lose their membership from the day (edited in place,
as the edit sheet does); people, creatures and things in a destroyed place move out to the place it was part of; places
inside it end with it. What others knew of it stays: they remember the dead.

The DM may record it as an event on the day (at its place), so cards' histories, forecasts and rumours can use it.
One ``[dm] Edited <name>: <how>`` commit, so the card's Undo and canon's history take it back like any edit.
"""
from __future__ import annotations

from typing import Any

from graph import builders as b
from graph.schema import stable_uid
from graph.store import GraphStore
from graph.ties import _world

# what can end, and how (the first is the usual one); the past-tense words name the event
ENDINGS: dict[str, dict[str, str]] = {
    "Character": {"died": "died", "left": "left for good", "vanished": "vanished"},
    "Faction": {"disbanded": "disbanded", "destroyed": "was destroyed"},
    "Location": {"destroyed": "was destroyed", "abandoned": "was abandoned"},
    "Monster": {"slain": "was slain", "gone": "moved on"},
    "Company": {"disbanded": "disbanded", "destroyed": "was destroyed"},
    "Item": {"destroyed": "was destroyed", "lost": "was lost"},
}


def endings(doc_type: str) -> list[str]:
    return list(ENDINGS.get(doc_type, {}))


def _inside(w, place: str) -> list[str]:
    out, frontier = [], {place}
    while frontier:
        nxt = [l["@id"] for l in w.of_type("Location") if l.get("parent") in frontier and l["@id"] not in out]
        out += nxt
        frontier = set(nxt)
    return out


def end_doc(store: GraphStore, doc_id: str, how: str, branch: str = "main", day: int | None = None,
            note: str | None = None, record: bool = True) -> dict[str, Any]:
    """End ``doc_id`` on ``day`` in the way ``how`` (one of :data:`ENDINGS` for its type); ``record``: as an event."""
    w = _world(store, branch, day)
    d = w.get(doc_id)
    if not d:
        raise ValueError(f"{doc_id} isn't in the world on day {w.day}")
    ways = ENDINGS.get(d["@type"])
    if not ways:
        raise ValueError(f"A {d['@type'].lower()} can't be ended here")
    if how not in ways:
        raise ValueError(f"A {d['@type'].lower()} ends as one of: {', '.join(ways)}")
    if d.get("is_party"):
        raise ValueError("The party can't be ended here")
    day = w.day
    ended = {doc_id}
    if d["@type"] == "Location":
        ended |= set(_inside(w, doc_id))  # its districts and buildings go with it
    out: dict[str, dict[str, Any]] = {}
    for i in ended:
        out[i] = b.end(w.saved(i), day)  # as stored, not as a past day shows it
    for j in w.of_type("JourneyEdge"):  # a march under way stops with it
        if j.get("who") in ended:
            out[j["@id"]] = b.end(j, day)
    for e in w.edges():
        ends_it = (
            (e["@type"] == "RelationshipEdge" and (e["from_id"] in ended or e["to_id"] in ended))
            or (e["@type"] == "DesireEdge" and e["from_id"] in ended)
            or (e["@type"] == "ControlEdge" and (e["from_id"] in ended or e["target_id"] in ended))
            or (e["@type"] == "EpistemicEdge" and e["agent_id"] in ended)
        )
        if ends_it:
            out[e["@id"]] = b.end(e, day)
    for g in w.of_type("Goal"):
        if g.get("status") == "active" and g.get("owner") in ended:
            out[g["@id"]] = b.end({**g, "status": "abandoned"}, day)
    moved = 0
    if d["@type"] == "Faction":
        for c in w.members_of(doc_id):
            out[c["@id"]] = {k: v for k, v in w.saved(c["@id"]).items() if k != "faction"}
    if d["@type"] == "Company":  # its people go their own ways; a march under way stops
        for c in w.of_type("Character"):
            if c.get("company") == doc_id:
                out[c["@id"]] = {k: v for k, v in w.saved(c["@id"]).items() if k != "company"}

    if d["@type"] == "Location":
        to = d.get("parent")
        from graph.presence import move
        for x in w.of_type("Character", "Monster", "Item", "Company"):
            if x.get("location") in ended and x["@id"] not in out:
                moved += 1  # out to the place around it, from today (their stay here becomes history)
                for m in move(w, x["@id"], to, note=f"{d['name']} was {how}"):
                    out[m["@id"]] = m
    event = None
    if record:
        words = ways[how]
        where = d.get("location") if d["@type"] in ("Character", "Monster", "Item") else \
            d.get("headquarters") if d["@type"] == "Faction" else d.get("parent") or doc_id
        if where in ended:
            where = d.get("parent")
        summary = f"{d['name']} {words}." + (f" {note.strip()}" if note and note.strip() else "")
        event = b.event(f"{d['name']} {words}", summary, day=day, event_type="dm_ending",
                        actors=[], targets=[doc_id], location=where if where and w.get(where) else None,
                        session=f"dm/{branch}", uid=stable_uid("end", doc_id, how, day))
        out[event["@id"]] = event
    store.upsert(list(out.values()), branch, f"[dm] Edited {d['name']}: {how}")
    commit = (store.log(branch, 1) or [{}])[0].get("commit")
    return {"ended": sorted(ended), "edges": sum(1 for v in out.values() if v["@type"].endswith("Edge")),
            "moved": moved, "event": event["@id"] if event else None, "day": day, "commit": commit}
