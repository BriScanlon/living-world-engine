"""The DM's own edits to the world: a name, a description, who leads what, where someone is, who holds a province.

Fields of a doc are corrected in place (the commit keeps what they were). Who holds a place is a bi-temporal
ControlEdge, so a new holder ends the old one's hold on the given day and starts its own: the map's borders over time
stay right. Commits are prefixed ``[dm]``.
"""
from __future__ import annotations

from typing import Any

from graph import builders as b
from graph.schema import COMPANY_KINDS

from graph.store import GraphStore
from graph.world import WorldView

BURDENS = ("light", "normal", "heavy", "war")  # Faction.tax_burden: simulation.economy.BURDENS
MAGIC = ("open", "distrusted", "shunned")  # Faction.magic: atlas.shops.MAGIC
# Faction.building_style: how the places it holds are built on battle maps (the worker's battlemap.condition.PEOPLES)
BUILDING_STYLES = ("dwarf", "wood_elf", "high_elf", "moon_elf", "volcanic_citadel", "halfling", "orc", "lizardfolk",
                   "gnome", "necropolis", "arcane")

TEXT, INT, FLOAT, BOOL, LIST = "text", "int", "float", "bool", "list"
CATALOGUE = "catalogue"  # an SRD or homebrew entry id (``srd:goblin``, ``home:...``)
COMMON = {"name": TEXT, "description": TEXT, "aliases": LIST, "tags": LIST}
# field -> kind, or the doc type(s) a reference must point at
EDITABLE: dict[str, dict[str, Any]] = {
    "Character": {**COMMON, "role": TEXT, "kind": TEXT, "species": TEXT, "char_class": TEXT, "background": TEXT,
                  "level": INT, "personality": TEXT, "is_major": BOOL, "location": ("Location",),
                  "faction": ("Faction",), "srd_ref": CATALOGUE, "company": ("Company",)},
    "Company": {**COMMON, "company_kind": TEXT, "faction": ("Faction",), "leader": ("Character",), "troops": INT,
                "srd_ref": CATALOGUE, "location": ("Location",), "trade_with": ("Location",),
                "wage": FLOAT},
    "Faction": {**COMMON, "resources": INT, "treasury": INT, "tax_burden": TEXT, "magic": TEXT, "building_style": TEXT, "other_income": INT, "influence": INT,
                "is_major": BOOL, "color": TEXT,
                "headquarters": ("Location",)},
    "Location": {**COMMON, "location_type": TEXT, "population": INT, "prosperity": INT, "produces": TEXT, "parent": ("Location",),
                 "province": ("Province",), "lon": FLOAT, "lat": FLOAT},  # lon/lat: its own spot on the globe
    "Province": {**COMMON, "population": INT, "prosperity": INT},
    "Monster": {**COMMON, "challenge": TEXT, "count": INT, "threat": INT, "location": ("Location",),
                "srd_ref": CATALOGUE},
    "Item": {**COMMON, "item_type": TEXT, "rarity": TEXT, "value": INT, "location": ("Location",),
             "srd_ref": CATALOGUE},
    "Event": {**COMMON, "summary": TEXT, "consequences": TEXT, "location": ("Location",)},
}
HOLDABLE = ("Province", "Location")  # who holds it: a ControlEdge, set with the ``controller`` change


def editable(doc_type: str) -> dict[str, str]:
    """The fields the DM may edit on a doc type, as kinds (``ref:<Type>`` for references), for the edit form."""
    out = {k: (f"ref:{'|'.join(v)}" if isinstance(v, tuple) else v) for k, v in EDITABLE.get(doc_type, {}).items()}
    if doc_type in HOLDABLE:
        out["controller"] = "ref:Faction|Character"
    return out


def _value(field: str, kind: Any, value: Any, w: WorldView) -> Any:
    if value in ("", None):
        if field == "name":
            raise ValueError("A name can't be empty")
        return [] if kind == LIST else None
    if kind == TEXT:
        v = str(value).strip()
        if field == "tax_burden" and v not in BURDENS:
            raise ValueError(f"A tax burden is one of: {', '.join(BURDENS)}")
        if field == "magic" and v not in MAGIC:
            raise ValueError(f"An attitude to magic is one of: {', '.join(MAGIC)}")
        if field == "building_style" and v not in BUILDING_STYLES:
            raise ValueError(f"A building style is one of: {', '.join(BUILDING_STYLES)}")
        if field == "produces" and v:
            from atlas.resources import MATERIALS
            v = v.lower()
            if v not in MATERIALS:
                raise ValueError(f"A place produces one of: {', '.join(MATERIALS)}")
        return v
    if kind == INT:
        v = int(value)
        if field in ("treasury", "other_income", "troops") and v < 0:
            raise ValueError(f"{field} can't be below 0")
        return v
    if kind == FLOAT and field == "wage":
        v = float(value)
        if not 0 <= v <= 1000:
            raise ValueError("A wage is gp a trooper a day, 0 to 1000")
        return round(v, 2)
    if kind == FLOAT:
        v = float(value)
        if not -(90 if field == "lat" else 180) <= v <= (90 if field == "lat" else 180):
            raise ValueError(f"{field} {v} is off the globe")
        return round(v, 6)
    if kind == BOOL:
        return bool(value)
    if kind == CATALOGUE:
        from srd import catalogue
        if not catalogue.by_id(str(value)):  # inside catalogue.homebrew(...): see _catalogue
            raise ValueError(f"{value} isn't in the SRD or your homebrew")
        return str(value)
    if kind == LIST:
        items = value if isinstance(value, list) else str(value).split(",")
        return sorted({str(v).strip() for v in items if str(v).strip()})
    target = w.get(value)  # a reference
    if not target or target["@type"] not in kind:
        raise ValueError(f"{field} must be a {' or '.join(kind)} in this world: {value} isn't")
    return value


# a new settlement or stronghold without a population: about this many people (the town plan and its reach use it)
POPULATION = {"hamlet": 60, "village": 300, "town": 3000, "city": 15000, "capital": 40000, "castle": 150, "keep": 80,
              "fort": 120, "tower": 10}

PLACE_KINDS = ["district", "ward", "quarter", "street", "market", "building", "tavern", "inn", "shop", "temple",
               "guildhall", "manor", "palace", "barracks", "docks", "warehouse", "hideout", "park", "landmark"]


def add(store: GraphStore, doc_type: str, fields: dict[str, Any], branch: str = "main",
        day: int | None = None, locals_know: bool = False, motive: dict[str, Any] | None = None,
        members: list[str] | None = None) -> dict[str, Any]:
    """A new doc from the DM, existing from ``day`` (default: the branch's latest day). A place inside another
    (``parent``) needs no position of its own: it is where its parent is (``atlas.travel.coords``), in its province;
    given ``lon``/``lat`` it stands at its own spot. ``locals_know``: the people and factions of the place it is
    inside know of it from that day (agents reason only over what they know, so otherwise no forecast would use it)."""
    if doc_type not in EDITABLE:
        raise ValueError(f"Can't add a {doc_type} here")
    docs = store.all_documents(branch)
    day = day if day is not None else WorldView(docs).today()
    w = WorldView(docs, day)
    doc, edges, knowers = build(store, w, doc_type, fields, branch, locals_know)
    if motive:
        edges.append(first_motive(w, doc, motive, branch))
    joined = []
    field = {"Faction": "faction", "Company": "company"}.get(doc_type)
    for m in members or []:  # people who join a new faction or company from its first day
        person = w.saved(m) if w.get(m) else None
        if not field or not person or person["@type"] != "Character":
            raise ValueError(f"Only people can join a faction or company: {m} isn't someone in the world")
        joined.append({**person, field: doc["@id"]})
    if doc_type == "Company" and doc.get("leader") and doc["leader"] not in (members or []):
        lead = w.saved(doc["leader"])
        joined.append({**lead, "company": doc["@id"]})  # its leader is one of it
    edges += joined
    parent = w.get(doc.get("parent")) or w.get(doc.get("location"))
    where = f" in {parent['name']}" if parent else ""
    store.upsert([doc, *edges], branch, f"[dm] Added {doc['name']}{where}")
    return {"id": doc["@id"], "day": w.day, "known_by": len(knowers)}


def build(store: GraphStore, w: WorldView, doc_type: str, fields: dict[str, Any], branch: str = "main",
          locals_know: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
    """What :func:`add` saves, unsaved: the new doc, its edges (who knows of it, who holds it) and who knows of it.
    ``w`` is the world on the day it starts (it may hold docs not saved yet, as :mod:`graph.found` builds a town)."""
    from graph.schema import slugify, stable_uid
    if doc_type not in EDITABLE:
        raise ValueError(f"Can't add a {doc_type} here")
    day = w.day
    kinds = EDITABLE[doc_type]
    fields = dict(fields)
    holder_ref = fields.pop("controller", None) if doc_type in HOLDABLE else None
    unknown = set(fields) - set(kinds)
    if unknown:
        raise ValueError(f"Can't set {', '.join(sorted(unknown))} on a {doc_type}")
    holder = _value("controller", ("Faction", "Character"), holder_ref, w) if holder_ref else None
    with _catalogue(store, fields):
        values = {k: _value(k, kinds[k], v, w) for k, v in fields.items()}
    if doc_type == "Location" and values.get("location_type") in POPULATION and not values.get("population"):
        values["population"] = POPULATION[values["location_type"]]
    if doc_type == "Monster" and values.get("srd_ref") and not values.get("challenge"):
        from srd import catalogue
        with _catalogue(store, fields):
            values["challenge"] = (catalogue.by_id(values["srd_ref"]) or {}).get("cr")
    name = values.pop("name", None)
    if not name:
        raise ValueError("A name can't be empty")
    values = {k: v for k, v in values.items() if v not in (None, [])}
    parent = w.get(values.get("parent"))
    if doc_type == "Location" and parent and parent.get("province") and "province" not in values:
        values["province"] = parent["province"]
    if ("lon" in values) != ("lat" in values):
        raise ValueError("A spot needs both lon and lat")
    within = parent["@id"] if parent else values.get("location") or (
        f"{values['lon']:.3f},{values['lat']:.3f}" if "lon" in values else "")
    if doc_type == "Faction" and any(f["name"].lower() == name.lower() for f in w.of_type("Faction")):
        raise ValueError(f"There's already a faction called {name}")
    uid = stable_uid(slugify(name), within)  # the same name in another town is another place
    if f"{doc_type}/{uid}" in w.all:
        raise ValueError(f"There's already a {doc_type.lower()} called {name} there")
    doc = b.entity(doc_type, name, uid=uid, start=day, session=f"dm/{branch}", **values)
    knowers = _locals(w, parent["@id"]) if parent and locals_know else []
    if holder and locals_know and holder not in knowers:
        knowers.append(holder)  # whoever holds a new town or castle knows of it
    if doc_type == "Faction" and locals_know and values.get("headquarters"):
        knowers = _locals(w, values["headquarters"])  # known round its seat
    if doc_type == "Company" and values.get("company_kind") and values["company_kind"] not in COMPANY_KINDS:
        raise ValueError(f"A company is one of: {', '.join(COMPANY_KINDS)}")
    if doc_type in ("Character", "Monster", "Item", "Company") and locals_know:
        # someone new is known where they are (its people and the factions based there or holding it) and by their
        # own faction: agents reason only over what they know, so otherwise no forecast would notice them
        knowers = _locals(w, values["location"]) if values.get("location") else []
        if values.get("faction") and values["faction"] not in knowers:
            knowers.append(values["faction"])
    note = {"Location": "A local: knows the places of their own town.",
            "Faction": "Known round its seat."}.get(doc_type, "Known where they are.")
    edges = [b.knows(a, doc["@id"], start=day, note=note) for a in knowers]
    if holder:
        edges.append(b.control(holder, "CONTROLS", doc["@id"], start=day, note="Set by the DM."))
    return doc, edges, knowers


def first_motive(w: WorldView, doc: dict[str, Any], motive: dict[str, Any], branch: str) -> dict[str, Any]:
    """A new person's or faction's first want, need or fear (``{kind, target, text, priority}``), from its first day."""
    from graph.motives import _priority, _target, _text
    from graph.schema import DESIRE_KINDS
    if doc["@type"] not in ("Character", "Faction"):
        raise ValueError(f"A {doc['@type'].lower()} has no motives")
    kind = str(motive.get("kind") or "WANTS").upper()
    if kind not in DESIRE_KINDS:
        raise ValueError(f"kind must be one of {', '.join(DESIRE_KINDS)}")
    target, text = _target(w, motive.get("target"), doc["@id"]), _text(motive.get("text"))
    if not target and not text:
        raise ValueError("Say what they want, need or fear")
    return b.desire(doc["@id"], kind, priority=_priority(motive.get("priority")), target=target, text=text,
                    start=w.day, session=f"dm/{branch}", note="Set by the DM.")


def _catalogue(store: GraphStore, fields: dict[str, Any]):
    """The campaign's homebrew over the SRD, while a catalogue reference is checked (only read when one is set)."""
    from contextlib import nullcontext

    from srd import catalogue, homebrew
    if not fields.get("srd_ref") or catalogue.layered():
        return nullcontext()  # nothing to check, or the caller already holds the campaign's layer (many docs at once)
    return catalogue.homebrew(homebrew.overlay_entries(store))


def _locals(w: WorldView, place: str) -> list[str]:
    """Who lives in or holds ``place``: characters there or in a place inside it (any depth), factions based there
    or holding it."""
    inside, grew = {place}, True
    while grew:
        more = {l["@id"] for l in w.of_type("Location") if l.get("parent") in inside} - inside
        inside |= more
        grew = bool(more)
    out = {c["@id"] for c in w.of_type("Character") if c.get("location") in inside}
    out |= {f["@id"] for f in w.of_type("Faction") if f.get("headquarters") in inside}
    out |= {e["from_id"] for e in w.of_type("ControlEdge") if e["target_id"] in inside and e["kind"] == "CONTROLS"}
    return sorted(i for i in out if w.get(i))


def edit(store: GraphStore, doc_id: str, changes: dict[str, Any], branch: str = "main",
         day: int | None = None) -> dict[str, Any]:
    """Apply the DM's ``changes`` to a doc active on ``day`` (default: the branch's latest day). Returns what changed."""
    docs = store.all_documents(branch)
    day = day if day is not None else WorldView(docs).today()
    w = WorldView(docs, day)
    doc = w.get(doc_id)
    if not doc:
        raise LookupError(f"{doc_id} isn't in the world on day {day}")
    fields = EDITABLE.get(doc["@type"])
    if fields is None:
        raise ValueError(f"{doc['@type']} can't be edited here")
    unknown = set(changes) - set(fields) - ({"controller"} if doc["@type"] in HOLDABLE else set())
    if unknown:
        raise ValueError(f"Can't edit {', '.join(sorted(unknown))} on a {doc['@type']}")
    if doc_id in (changes.get("parent"), changes.get("location")):
        raise ValueError("A place can't be inside itself")
    new = dict(w.saved(doc_id) or doc)  # as stored: a past day's view shows it where it was then
    with _catalogue(store, changes):
        for field, kind in fields.items():
            if field in changes:
                v = _value(field, kind, changes[field], w)
                if v is None:
                    new.pop(field, None)
                else:
                    new[field] = v
    old = w.saved(doc_id) or doc
    moves: list[dict[str, Any]] = []
    if "location" in changes and doc["@type"] in ("Character", "Monster", "Item") \
            and new.get("location") != doc.get("location"):
        from graph.presence import plan_move, stays_of
        moves, moved = plan_move(old, stays_of(w.all, doc_id), new.get("location"), day, note="Moved by the DM.")
        # where it is now: the move's answer, or unchanged when only an earlier stay changed
        now = (moved or old).get("location")
        new = {k: v for k, v in new.items() if k != "location"}
        if now:
            new["location"] = now
    out = ([new] if new != old else []) + moves
    changed = sorted(k for k in set(new) | set(old) if new.get(k) != old.get(k))
    if moves and "location" not in changed:
        changed.append("location")  # an earlier stay changed, not where they are now
    if "controller" in changes:
        holder = _value("controller", ("Faction", "Character"), changes["controller"], w)
        held = [e for e in w.of_type("ControlEdge") if e["target_id"] == doc_id and e["kind"] == "CONTROLS"]
        if holder not in {e["from_id"] for e in held} or len(held) > 1:
            out += [b.end(e, day) for e in held if e["from_id"] != holder]
            if holder and holder not in {e["from_id"] for e in held}:
                out.append(b.control(holder, "CONTROLS", doc_id, start=day, note="Set by the DM."))
            changed.append("controller")
    if out:
        store.upsert(out, branch, f"[dm] Edited {new['name']}: {', '.join(changed)}")
    return {"id": doc_id, "changed": changed, "day": day}
