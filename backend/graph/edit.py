"""The DM's own edits to the world: a name, a description, who leads what, where someone is, who holds a province.

Fields of a doc are corrected in place (the commit keeps what they were). Who holds a place is a bi-temporal
ControlEdge, so a new holder ends the old one's hold on the given day and starts its own: the map's borders over time
stay right. Commits are prefixed ``[dm]``.
"""
from __future__ import annotations

from typing import Any

from graph import builders as b
from graph.store import GraphStore
from graph.world import WorldView

TEXT, INT, BOOL, LIST = "text", "int", "bool", "list"
COMMON = {"name": TEXT, "description": TEXT, "aliases": LIST, "tags": LIST}
# field -> kind, or the doc type(s) a reference must point at
EDITABLE: dict[str, dict[str, Any]] = {
    "Character": {**COMMON, "role": TEXT, "kind": TEXT, "species": TEXT, "char_class": TEXT, "background": TEXT,
                  "level": INT, "personality": TEXT, "is_major": BOOL, "location": ("Location",),
                  "faction": ("Faction",)},
    "Faction": {**COMMON, "resources": INT, "influence": INT, "is_major": BOOL, "color": TEXT,
                "headquarters": ("Location",)},
    "Location": {**COMMON, "location_type": TEXT, "population": INT, "parent": ("Location",),
                 "province": ("Province",)},
    "Province": {**COMMON, "population": INT},
    "Monster": {**COMMON, "challenge": TEXT, "count": INT, "threat": INT, "location": ("Location",)},
    "Item": {**COMMON, "item_type": TEXT, "rarity": TEXT, "value": INT, "location": ("Location",)},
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
        return str(value).strip()
    if kind == INT:
        return int(value)
    if kind == BOOL:
        return bool(value)
    if kind == LIST:
        items = value if isinstance(value, list) else str(value).split(",")
        return sorted({str(v).strip() for v in items if str(v).strip()})
    target = w.get(value)  # a reference
    if not target or target["@type"] not in kind:
        raise ValueError(f"{field} must be a {' or '.join(kind)} in this world: {value} isn't")
    return value


PLACE_KINDS = ["district", "ward", "quarter", "street", "market", "building", "tavern", "inn", "shop", "temple",
               "guildhall", "manor", "palace", "barracks", "docks", "warehouse", "hideout", "park", "landmark"]


def add(store: GraphStore, doc_type: str, fields: dict[str, Any], branch: str = "main",
        day: int | None = None) -> dict[str, Any]:
    """A new doc from the DM, existing from ``day`` (default: the branch's latest day). A place inside another
    (``parent``) needs no position of its own: it is where its parent is (``atlas.travel.coords``), in its province."""
    from graph.schema import slugify, stable_uid
    if doc_type not in EDITABLE:
        raise ValueError(f"Can't add a {doc_type} here")
    docs = store.all_documents(branch)
    day = day if day is not None else WorldView(docs).max_day()
    w = WorldView(docs, day)
    kinds = EDITABLE[doc_type]
    unknown = set(fields) - set(kinds)
    if unknown:
        raise ValueError(f"Can't set {', '.join(sorted(unknown))} on a {doc_type}")
    values = {k: _value(k, kinds[k], v, w) for k, v in fields.items()}
    name = values.pop("name", None)
    if not name:
        raise ValueError("A name can't be empty")
    values = {k: v for k, v in values.items() if v not in (None, [])}
    parent = w.get(values.get("parent"))
    if doc_type == "Location" and parent and parent.get("province") and "province" not in values:
        values["province"] = parent["province"]
    within = parent["@id"] if parent else values.get("location") or ""
    uid = stable_uid(slugify(name), within)  # the same name in another town is another place
    if f"{doc_type}/{uid}" in w.all:
        raise ValueError(f"There's already a {doc_type.lower()} called {name} there")
    doc = b.entity(doc_type, name, uid=uid, start=day, **values)
    where = f" in {parent['name']}" if parent else ""
    store.upsert([doc], branch, f"[dm] Added {name}{where}")
    return {"id": doc["@id"], "day": day}


def edit(store: GraphStore, doc_id: str, changes: dict[str, Any], branch: str = "main",
         day: int | None = None) -> dict[str, Any]:
    """Apply the DM's ``changes`` to a doc active on ``day`` (default: the branch's latest day). Returns what changed."""
    docs = store.all_documents(branch)
    day = day if day is not None else WorldView(docs).max_day()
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
    new = dict(doc)
    for field, kind in fields.items():
        if field in changes:
            v = _value(field, kind, changes[field], w)
            if v is None:
                new.pop(field, None)
            else:
                new[field] = v
    out = [new] if new != doc else []
    changed = sorted(k for k in set(new) | set(doc) if new.get(k) != doc.get(k))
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
