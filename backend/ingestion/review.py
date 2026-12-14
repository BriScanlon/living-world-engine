"""The DM's review of an ingest preview, applied to what the preview planned (no second reading of the notes).

A dry run keeps the documents it would write (``Job.plans``). Before saving them the DM may:

* **skip** any of them: a skipped new thing takes with it everything that only makes sense with it (edges to or from
  it, events it acted in when it was their only actor, aliases of it) and is dropped from other new things' fields;
* **rename** a new thing;
* **retype** a new thing (the model read a tavern as a person): it gets an id of its new type, keeps the fields that
  type has, and references to it move with it (a field that must point at another type is dropped);
* **merge** a new thing into one already in the world: references move there and its name becomes an alias.

``apply`` returns the documents to write; nothing here touches the store.
"""
from __future__ import annotations

from typing import Any

from graph.schema import SCHEMA, doc_id
from graph.world import WorldView

RETYPABLE = ("Character", "Faction", "Location", "Item", "Monster")
# node fields that point at a node of one type (the schema's own constraint)
FIELD_TYPE = {"location": "Location", "parent": "Location", "headquarters": "Location", "province": "Province",
              "faction": "Faction"}
REF_FIELDS = ("from_id", "to_id", "target_id", "agent_id", "fact_or_event_id", "canonical", "owner", "target",
              "about_event", "caused_by", *FIELD_TYPE)
LIST_REFS = ("actors", "targets")


def _fields_of(t: str) -> set[str]:
    """Every property a class has, inherited ones included."""
    classes = {c["@id"]: c for c in SCHEMA if c.get("@type") == "Class"}
    out: set[str] = {"@type", "@id"}
    todo = [t]
    while todo:
        c = classes.get(todo.pop())
        if not c:
            continue
        out |= {k for k in c if not k.startswith("@")}
        todo += list(c.get("@inherits", []))
    return out


def _is_node(d: dict[str, Any]) -> bool:
    return d["@type"] in RETYPABLE


def apply(docs: list[dict[str, Any]], world: WorldView, skip: list[str] | None = None,
          rename: dict[str, str] | None = None, retype: dict[str, str] | None = None,
          merge: dict[str, str] | None = None) -> list[dict[str, Any]]:
    skip, rename, retype, merge = set(skip or []), dict(rename or {}), dict(retype or {}), dict(merge or {})
    planned = {d["@id"]: dict(d) for d in docs}
    new_nodes = {i for i, d in planned.items() if _is_node(d) and i not in world.all}
    for what, ids in (("renamed", rename), ("retyped", retype), ("merged", merge)):
        bad = set(ids) - new_nodes
        if bad:
            raise ValueError(f"Only new things can be {what}: {', '.join(sorted(bad))}")
    for i, t in retype.items():
        if t not in RETYPABLE:
            raise ValueError(f"{t} isn't a kind of thing ({', '.join(RETYPABLE)})")
    for i, target in merge.items():
        if not world.get(target) or not _is_node(world.get(target)):
            raise ValueError(f"{target} isn't someone or something in the world to merge into")

    # where each new thing ends up: gone (None), another id (retyped / merged), or itself
    moved: dict[str, str | None] = {i: None for i in skip if i in new_nodes}
    for i, target in merge.items():
        if i not in moved:
            moved[i] = target
    for i, t in retype.items():
        if i not in moved and t != planned[i]["@type"]:
            moved[i] = doc_id(t, planned[i]["uid"])

    def ref(v: Any) -> Any:
        return moved.get(v, v) if isinstance(v, str) else v

    out: dict[str, dict[str, Any]] = {}
    aliases: dict[str, set[str]] = {}
    for i, d in planned.items():
        if i in skip:
            continue
        if i in merge:
            aliases.setdefault(merge[i], set()).add(rename.get(i, d.get("name", "")))
            continue
        d = dict(d)
        if i in rename and rename[i].strip():
            d["name"] = rename[i].strip()[:200]
        if i in retype and retype[i] != d["@type"]:
            keep = _fields_of(retype[i])
            d = {k: v for k, v in d.items() if k in keep}
            d["@type"], d["@id"] = retype[i], moved[i]
        dropped = False
        for k in REF_FIELDS:
            if k in d and d[k] in moved:
                d[k] = moved[d[k]]
                if d[k] is None:
                    if k in FIELD_TYPE or k in ("target", "caused_by", "about_event", "target_id"):
                        d.pop(k)
                        if k == "target_id" and not d.get("target_text"):
                            dropped = True  # a want of nothing
                    else:
                        dropped = True      # an edge, alias or goal whose end is gone
        for k in LIST_REFS:
            if isinstance(d.get(k), list):
                d[k] = [x for x in (ref(v) for v in d[k]) if x]
        if d["@type"] == "Event" and planned[i].get("actors") and not d.get("actors") and not d.get("targets"):
            dropped = True                  # everyone in it was skipped
        for k, t in FIELD_TYPE.items():     # a field must still point at its kind of thing
            v = d.get(k)
            if v and (out.get(v) or planned.get(v) or world.all.get(v) or {}).get("@type", v.split("/")[0]) != t:
                d.pop(k)
        if not dropped:
            out[d["@id"]] = d
    for target, names in aliases.items():  # a merged thing's name is another name for what it merged into
        base = dict(out.get(target) or world.all[target])
        add = sorted({n for n in names if n and n != base.get("name")} - set(base.get("aliases") or []))
        if add:
            base["aliases"] = sorted({*(base.get("aliases") or []), *add})
            out[target] = base
    return list(out.values())
