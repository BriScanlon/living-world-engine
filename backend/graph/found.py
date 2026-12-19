"""Founding a settlement or stronghold whole: the place, who holds and rules it, the places inside it, its people and
creatures, and who knows of it, in one save (the Atlas's "More details" wizard).

Everything is built with :func:`graph.edit.build`, the same checks as adding one thing at a time, against a world that
already holds what this founding made so far (so a tavern can be inside the new town and its keeper in the tavern).
"""
from __future__ import annotations

from typing import Any

from graph import builders as b
from graph.edit import EDITABLE, _locals, _value, build
from graph.store import GraphStore
from graph.world import WorldView

MOVABLE = ("Character", "Monster", "Item")


def _put(w: WorldView, docs: list[dict[str, Any]]) -> None:
    """Let the rest of the founding see ``docs`` (they're active from its day)."""
    for d in docs:
        w.all[d["@id"]] = d
        w.docs[d["@id"]] = d
    w._adj = None


def found(store: GraphStore, spec: dict[str, Any], branch: str = "main", day: int | None = None,
          w: WorldView | None = None, write: bool = True) -> dict[str, Any]:
    """Found the place in ``spec`` with all its details. ``spec``:

    - ``place``: the Location's fields (name, location_type, lon, lat, population, tags, description, controller...)
    - ``ruler``: ``{"id": <Character>}`` or ``{"name", "role", "description"}`` for a new one (lives there; serves the
      holder if that's a faction, and holds it if nobody else does), or nothing
    - ``places``: ``[{"name", "location_type", "description"}]`` inside it
    - ``people``: ``[{"name", "role", "description", "at": <index into places>|None, "faction"}]``, new characters
    - ``creatures``: ``[{"name", "srd_ref", "count", "at"}]``, new monsters
    - ``things``: ``[{"name", "srd_ref", "item_type", "rarity", "value", "description", "at"}]``, new items
    - ``move``: ids of characters, monsters and items already in the world that are here from the day
    - ``locals_know``: everyone here (and the holder) knows of the place and the places inside it (only of the place
      itself with ``known_inside: false``); ``known_from``: a place whose people know of it too (a dungeon's nearby town)
    - ``party``: ``"visited"`` | ``"heard"`` | None, what the players know of it

    ``w``: a world view to build against (several foundings in one save share one, each seeing the last's docs);
    ``write=False``: don't save, the docs are returned as ``docs``.
    """
    if w is None:
        docs = store.all_documents(branch)
        day = day if day is not None else WorldView(docs).today()
        w = WorldView(docs, day)
    else:
        day = day if day is not None else w.day
    out: list[dict[str, Any]] = []

    def add(doc_type: str, fields: dict[str, Any]) -> dict[str, Any]:
        doc, edges, _ = build(store, w, doc_type, fields, branch)
        _put(w, [doc])
        out.extend([doc, *edges])
        return doc

    fields = dict(spec.get("place") or {})
    holder = fields.get("controller")
    ruler_spec = spec.get("ruler") or {}
    ruler = None
    if ruler_spec.get("id"):
        ruler = _value("ruler", ("Character",), ruler_spec["id"], w)
    if not holder and ruler:
        fields["controller"] = ruler  # nobody else holds it: its ruler does
    place = add("Location", fields)
    holder = next((e["from_id"] for e in out if e["@type"] == "ControlEdge"), None)
    if ruler_spec.get("name"):
        rf = {"name": ruler_spec["name"], "role": ruler_spec.get("role") or "ruler", "location": place["@id"],
              "is_major": True}
        if ruler_spec.get("description"):
            rf["description"] = ruler_spec["description"]
        if holder and holder.startswith("Faction/"):
            rf["faction"] = holder
        ruler = add("Character", rf)["@id"]
        if not holder:
            out.append(b.control(ruler, "CONTROLS", place["@id"], start=day, note="Set by the DM."))
            holder = ruler

    inside = []
    for p in spec.get("places") or []:
        if not (p.get("name") or "").strip():
            continue
        pf = {"name": p["name"], "location_type": p.get("location_type") or "place", "parent": place["@id"]}
        if p.get("description"):
            pf["description"] = p["description"]
        inside.append(add("Location", pf)["@id"])

    def where(at: Any) -> str:
        return inside[at] if isinstance(at, int) and 0 <= at < len(inside) else place["@id"]

    for p in spec.get("people") or []:
        if not (p.get("name") or "").strip():
            continue
        cf = {"name": p["name"], "location": where(p.get("at"))}
        for k in ("role", "description", "faction", "species"):
            if p.get(k):
                cf[k] = p[k]
        add("Character", cf)
    for c in spec.get("creatures") or []:
        if not (c.get("name") or "").strip():
            continue
        mf = {"name": c["name"], "location": where(c.get("at"))}
        for k in ("srd_ref", "count", "description", "challenge"):
            if c.get(k):
                mf[k] = c[k]
        add("Monster", mf)
    for t in spec.get("things") or []:
        if not (t.get("name") or "").strip():
            continue
        tf = {"name": t["name"], "location": where(t.get("at"))}
        for k in ("srd_ref", "item_type", "rarity", "value", "description"):
            if t.get(k) not in (None, ""):
                tf[k] = t[k]
        add("Item", tf)

    moved = 0
    for i in spec.get("move") or []:
        d = w.get(i)
        if not d or d["@type"] not in MOVABLE or "location" not in EDITABLE[d["@type"]]:
            raise ValueError(f"{i} can't be moved here")
        new = {**d, "location": place["@id"]}
        if new != d:
            _put(w, [new])
            out.append(new)
            moved += 1

    knowers: list[str] = []
    if spec.get("locals_know", True):
        knowers = _locals(w, place["@id"])
        if spec.get("known_from") and w.get(spec["known_from"]):
            knowers += [k for k in _locals(w, spec["known_from"]) if k not in knowers]
        if holder and holder not in knowers:
            knowers.append(holder)
        made = [place["@id"], *inside] if spec.get("known_inside", True) else [place["@id"]]
        out += [b.knows(a, f, start=day, note="A local: knows the places of their own town.")
                for a in knowers for f in made]
    party = spec.get("party")
    if party in ("visited", "heard") and w.party:
        out.append(b.knows(w.party["@id"], place["@id"], kind="KNOWS" if party == "visited" else "BELIEVES",
                           confidence=1.0 if party == "visited" else 0.6, start=day, session=f"dm/{branch}",
                           note="The party has been here" if party == "visited" else "The DM marked this on the atlas"))
    people = sum(1 for d in out if d["@type"] in ("Character", "Monster") and d["@id"] not in (spec.get("move") or []))
    things = sum(1 for d in out if d["@type"] == "Item")
    parts = [f"{len(inside)} places" if inside else "", f"{people} people and creatures" if people else "",
             f"{things} things" if things else "", f"{moved} moved in" if moved else ""]
    detail = ", ".join(p for p in parts if p)
    if write:
        store.upsert(out, branch, f"[dm] Founded {place['name']}" + (f" ({detail})" if detail else ""))
    return {"id": place["@id"], "day": day, "places": inside, "known_by": len(knowers), "moved": moved,
            "ruler": ruler, "holder": holder, "docs": out,
            "made": [d["@id"] for d in out if d["@type"] in ("Monster", "Item")]}
