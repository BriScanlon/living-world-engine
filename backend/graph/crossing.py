"""The party crosses to another world (another campaign): through a portal, onto another plane, off the map's edge.

Each world is its own database, so a crossing is two writes. ``leave`` ends the party, its members who left and what
they carry in the world they left (as ``graph.ending`` ends things: nothing is deleted, and what others knew of them
stays), with an event saying where they were last seen; that world's forecasts then go on without them. ``arrive``
puts copies in the new world from its day: the party, the members who came through, what they own, and what they had
to do with one another (ties, knowledge of each other and their things, wants, active goals). What they knew of the old
world stays behind with it; ids stay the same, so a crossing back can find them. ``cross`` does both.
"""
from __future__ import annotations

import re
from typing import Any

from graph import builders as b
from graph.schema import NODE_TYPES, stable_uid
from graph.world import WorldView

_REF = re.compile(r"^(%s)/" % "|".join(NODE_TYPES))
_EDGES = ("RelationshipEdge", "EpistemicEdge", "DesireEdge", "ControlEdge")


def _carried(w: WorldView, people: set[str]) -> set[str]:
    """Items the people (or the party) own."""
    return {e["target_id"] for e in w.of_type("ControlEdge")
            if e.get("kind") == "OWNS" and e["from_id"] in people and (w.get(e["target_id"]) or {}).get("@type") == "Item"}


def leave(w: WorldView, party: str, members: list[str], day: int, *, place: str | None = None,
          note: str | None = None, session: str = "dm/crossing") -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Docs that end ``members`` (and the party, once nobody is left in it) on ``day`` in the world ``w`` shows, and
    what they own, plus the event at ``place``. Returns (docs, event)."""
    p = w.get(party)
    if not p or not p.get("is_party"):
        raise ValueError("That isn't the party")
    everyone = {c["@id"] for c in w.members_of(party)}
    missing = [m for m in members if m not in everyone]
    if missing:
        raise ValueError(f"Not in the party: {', '.join(missing)}")
    gone = set(members) | ({party} if everyone <= set(members) else set())
    gone |= _carried(w, gone)
    out: dict[str, dict[str, Any]] = {}
    names = " and ".join(w.name(m) for m in members) if len(members) <= 3 else p["name"]
    words = f"{names} passed beyond the world"
    ev = b.event(words, f"{words}." + (f" {note.strip()}" if note and note.strip() else ""), day=day,
                 event_type="dm_ending", actors=[party], targets=sorted(gone & (everyone | {party})),
                 location=place if place and w.get(place) else None, session=session,
                 uid=stable_uid("crossing", party, *sorted(members), day))
    out[ev["@id"]] = ev
    for i in gone:
        out[i] = b.end(w.saved(i), day, by_event=ev["@id"])
    for e in w.edges():
        if ((e["@type"] == "RelationshipEdge" and (e["from_id"] in gone or e["to_id"] in gone))
                or (e["@type"] == "DesireEdge" and e["from_id"] in gone)
                or (e["@type"] == "ControlEdge" and (e["from_id"] in gone or e["target_id"] in gone))
                or (e["@type"] == "EpistemicEdge" and e["agent_id"] in gone)):
            out[e["@id"]] = b.end(e, day)
    for j in w.of_type("JourneyEdge"):
        if j.get("who") in gone:
            out[j["@id"]] = b.end(j, day)
    for g in w.of_type("Goal"):
        if g.get("status") == "active" and g.get("owner") in gone:
            out[g["@id"]] = b.end({**g, "status": "abandoned"}, day)
    return list(out.values()), ev


def _strip(doc: dict[str, Any], keep: set[str]) -> dict[str, Any]:
    """The doc with references to things that didn't come across dropped."""
    out = {}
    for k, v in doc.items():
        if k in ("@id", "@type"):
            out[k] = v
        elif isinstance(v, str) and _REF.match(v) and v not in keep:
            continue
        elif isinstance(v, list) and any(isinstance(x, str) and _REF.match(x) for x in v):
            out[k] = [x for x in v if not (isinstance(x, str) and _REF.match(x)) or x in keep]
        else:
            out[k] = v
    return out


def arrive(w: WorldView, party: str, members: list[str], at: str, day: int, *,
           items: list[dict[str, Any]] | None = None, note: str | None = None,
           session: str = "dm/crossing") -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Docs for the new world: copies of the party and ``members`` (from the old world ``w``) at ``at`` from ``day``,
    what they own, their dealings with one another, ``items`` (``{"name", "holder", "description", ...}``: things
    they bring that the old world never had) and an arrival event. Returns (docs, event)."""
    p = w.get(party)
    if not p or not p.get("is_party"):
        raise ValueError("That isn't the party")
    people = set(members)
    things = _carried(w, people | {party})
    keep = people | {party} | things | {at}
    fresh = {"in_world_start": day, "in_world_end": None, "ended_by_event": None, "source_event": None,
             "source_session": session}
    out: list[dict[str, Any]] = []
    for i in sorted(keep - {at}):
        d = _strip(w.saved(i), keep)
        d.update(fresh)
        if i in people:
            d["location"] = at
        elif d["@type"] == "Item":
            d.pop("location", None)
        if i == party:
            d.pop("headquarters", None)
        out.append(d)
    for e in w.edges():
        ends = [e.get(k) for k in ("from_id", "to_id", "target_id", "agent_id", "fact_or_event_id") if e.get(k)]
        if e["@type"] in _EDGES and ends and all(x in keep - {at} for x in ends):
            out.append({**_strip(e, keep), **fresh})
    for g in w.of_type("Goal"):
        if g.get("status") == "active" and g.get("owner") in people | {party} and (not g.get("target") or g["target"] in keep):
            out.append({**_strip(g, keep), **fresh})
    for it in items or []:
        holder = it.get("holder") or party
        if holder not in keep:
            raise ValueError(f"{it.get('name')}: its holder {holder} isn't coming across")
        fields = {k: v for k, v in it.items() if k not in ("name", "holder")}
        doc = b.entity("Item", it["name"], uid=stable_uid("item", it["name"], holder), start=day, session=session,
                       **fields)
        out += [doc, b.control(holder, "OWNS", doc["@id"], start=day, session=session),
                b.knows(party, doc["@id"], start=day, session=session)]
    names = p["name"] if people >= {c["@id"] for c in w.members_of(party)} else \
        " and ".join(w.name(m) for m in members) if len(members) <= 3 else p["name"]
    ev = b.event(f"{names} arrive from beyond the world", f"{names} arrive from beyond the world." +
                 (f" {note.strip()}" if note and note.strip() else ""), day=day, event_type="party_action",
                 actors=[party], targets=sorted(people), location=at, session=session,
                 uid=stable_uid("arrival", party, *sorted(members), day))
    out += [ev, b.knows(party, ev["@id"], start=day, session=session), b.knows(party, at, start=day, session=session)]
    out += [b.knows(m, at, start=day, session=session) for m in sorted(people)]
    return out, ev


def cross(src, dst, party: str, *, going: list[str], arriving: list[str], at: str, src_day: int | None = None,
          dst_day: int | None = None, place: str | None = None, items: list[dict[str, Any]] | None = None,
          note: str | None = None, branch: str = "main") -> dict[str, Any]:
    """``going`` leave ``src`` (a GraphStore) on ``src_day`` (default: its today) from ``place``; ``arriving`` (some
    of them) reach ``at`` in ``dst`` on ``dst_day`` (default: its today). ``dst`` is written first, so a failure
    there leaves the old world as it was."""
    if not set(arriving) <= set(going):
        raise ValueError("Only those who leave can arrive")
    w = WorldView.load(src, branch)
    src_day = w.today() if src_day is None else src_day
    w = WorldView.load(src, branch, day=src_day)
    dw = WorldView.load(dst, branch)
    dst_day = dw.today() if dst_day is None else dst_day
    if not (WorldView.load(dst, branch, day=dst_day).get(at) or {}).get("@type") == "Location":
        raise ValueError(f"{at} isn't a place in the new world")
    if dw.party is not None and dw.party["@id"] != party:
        raise ValueError(f"The new world has a party already: {dw.party['name']}")
    new, arrival = arrive(w, party, arriving, at, dst_day, items=items, note=note)
    old, left = leave(w, party, going, src_day, place=place, note=note)  # both checked before either is written
    dst.upsert(new, branch, f"[dm] {arrival['name']}")
    src.upsert(old, branch, f"[dm] {left['name']}")
    return {"arrived": len(new), "ended": len(old), "arrival": arrival["@id"], "left": left["@id"],
            "src_day": src_day, "dst_day": dst_day}
