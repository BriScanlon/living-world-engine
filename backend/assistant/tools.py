"""The assistant's tools: looking things up, and changes to the world that wait for the DM.

Changes run the very functions the DM's own cards use (``graph.edit``, ``ties``, ``motives``, ``ending``), but against a
:class:`Draft`: a copy of the world in memory that takes their writes instead of TerminusDB. So each change is checked
as the card would check it, later changes see earlier ones (a smithy, then its smith inside it), and canon is
untouched until the DM saves. Saving runs the same calls again on the real store (:func:`apply`), one ``[dm]`` commit
each, so the card's Undo and canon's history treat them like any of the DM's edits. Ids are deterministic, so a new
place proposed in the draft has the same id when it is saved.
"""
from __future__ import annotations

import copy
from typing import Any, Callable

from graph.store import MAIN, GraphStore
from graph.world import WorldView

FOUND = 8  # search hits a find gives back
LISTED = 20  # entries per list on a look


class Draft:
    """A stand-in for :class:`GraphStore` over ``main``: reads the world once, keeps writes in memory."""

    def __init__(self, store: GraphStore) -> None:
        self._store = store
        self._docs: dict[str, dict[str, Any]] | None = None
        self.messages: list[str] = []  # commit messages of the writes so far

    def __getattr__(self, name: str) -> Any:  # db, s, team...: the real store's
        return getattr(self._store, name)

    def _all(self) -> dict[str, dict[str, Any]]:
        if self._docs is None:
            self._docs = {d["@id"]: d for d in self._store.all_documents(MAIN)}
        return self._docs

    def all_documents(self, branch: str = MAIN, commit: str | None = None,
                      doc_type: str | None = None) -> list[dict[str, Any]]:
        return [copy.deepcopy(d) for d in self._all().values() if not doc_type or d["@type"] == doc_type]

    def get(self, doc_id: str, branch: str = MAIN) -> dict[str, Any] | None:
        d = self._all().get(doc_id)
        return copy.deepcopy(d) if d else None

    def upsert(self, docs, branch: str, message: str) -> int:
        docs = list(docs)
        for d in docs:
            self._all()[d["@id"]] = copy.deepcopy(d)
        if docs:
            self.messages.append(message)
        return len(docs)

    def delete(self, ids, branch: str, message: str) -> None:
        raise ValueError("The assistant never deletes: things end instead")

    def world(self, day: int | None = None) -> WorldView:
        docs = self.all_documents()
        return WorldView(docs, day if day is not None else WorldView(docs).today())


# ------------------------------------------------------------------------------------------------ changes
def _add(store, day, type: str, fields: dict | None = None, name: str | None = None, motive: dict | None = None,
         members: list | None = None):
    from graph import edit
    fields = dict(fields or {})
    if name and not fields.get("name"):
        fields["name"] = name
    return edit.add(store, type, fields, day=day, locals_know=True, motive=motive or None, members=members or None)


def _edit(store, day, id: str, changes: dict):
    from graph import edit
    if not changes:
        raise ValueError("Say what to change: changes is empty")
    return edit.edit(store, id, changes, day=day)


def _tie(store, day, a: str, b: str, trust: int, label: str = "", both: bool = False):
    from graph import ties
    return ties.set_tie(store, a, b, int(trust), label, day=day, both=bool(both))


def _untie(store, day, a: str, b: str, both: bool = False):
    from graph import ties
    return ties.end_tie(store, a, b, day=day, both=bool(both))


def _knows(store, day, agent: str, fact: str, kind: str | None = "KNOWS"):
    from graph import ties
    kind = (kind or "").upper() or None
    return ties.set_knows(store, agent, fact, None if kind in (None, "FORGET", "NONE") else kind, day=day)


def _motive(store, day, agent: str, kind: str, target: str | None = None, text: str | None = None,
            priority: float | None = None, replace: str | None = None):
    from graph import motives
    return motives.set_desire(store, agent, kind, target=target or None, text=text, priority=priority, day=day,
                              replace=replace or None)


def _drop_motive(store, day, id: str):
    from graph import motives
    return motives.end_desire(store, id, day=day)


def _goal(store, day, owner: str, name: str, target: str | None = None, segments: int = 6, progress: int = 0,
          every: int = 3, priority: float | None = None, description: str | None = None, goal: str | None = None):
    from graph import motives
    return motives.set_goal(store, owner, name, target=target or None, segments=segments, progress=progress,
                            every=every, priority=priority, description=description, day=day, goal=goal or None)


def _end_goal(store, day, goal: str, status: str = "abandoned"):
    from graph import motives
    return motives.end_goal(store, goal, status, day=day)


def _end(store, day, id: str, how: str, note: str | None = None):
    from graph import ending
    return ending.end_doc(store, id, how, day=day, note=note)


CHANGES: dict[str, Callable[..., dict[str, Any]]] = {
    "add": _add, "edit": _edit, "tie": _tie, "untie": _untie, "knows": _knows, "motive": _motive,
    "drop_motive": _drop_motive, "goal": _goal, "end_goal": _end_goal, "end": _end,
}


def apply(store, tool: str, args: dict[str, Any], day: int) -> dict[str, Any]:
    """Make one change (a draft's or the real store's) on ``day``. ValueError/LookupError for what can't be done."""
    fn = CHANGES.get(tool)
    if not fn:
        raise ValueError(f"No such change: {tool}")
    try:
        return fn(store, day, **args) or {}
    except TypeError as e:  # wrong or missing arguments, in the model's words
        raise ValueError(f"Wrong arguments for {tool}: {e}") from e


# ------------------------------------------------------------------------------------------------ look-ups
def find(w: WorldView, query: str, type: str | None = None) -> list[dict[str, Any]]:
    from atlas.search import search
    hits = search(w, str(query), limit=FOUND * 3)
    if type:
        hits = [h for h in hits if h["type"].lower() == str(type).lower()]
    return [{k: h[k] for k in ("id", "name", "type", "kind", "where") if h.get(k)} for h in hits[:FOUND]]


def _ref(w: WorldView, i: str | None) -> dict[str, str] | None:
    return {"id": i, "name": w.name(i)} if i and w.get(i) else None


def look(w: WorldView, id: str) -> dict[str, Any]:
    """Everything the DM's card would show of ``id``, compactly: its fields, holdings, ties, knowledge, motives, and
    who and what is there."""
    from graph import edit
    from graph.ending import endings
    from graph.motives import motives
    from graph.ties import knowledge
    d = w.get(id)
    if not d:
        raise LookupError(f"{id} isn't in the world today: find it by name first")
    t = d["@type"]
    out: dict[str, Any] = {"id": id, "type": t, "name": d.get("name") or d.get("title") or id}
    for k, kind in edit.EDITABLE.get(t, {}).items():
        v = d.get(k)
        if v in (None, "", []) or k == "name":
            continue
        out[k] = _ref(w, v) if isinstance(kind, tuple) else v
    for k in ("summary", "event_type", "status", "clock_segments", "clock_progress", "is_party"):
        if d.get(k) not in (None, "", []) and k not in out:
            out[k] = d[k]
    if d.get("in_world_start") is not None:
        out["since_day"] = d["in_world_start"]
    held = [e["from_id"] for e in w.of_type("ControlEdge") if e["target_id"] == id and e["kind"] == "CONTROLS"]
    if held:
        out["held_by"] = [_ref(w, h) for h in held if w.get(h)]
    holds = [e["target_id"] for e in w.of_type("ControlEdge") if e["from_id"] == id and e["kind"] == "CONTROLS"]
    if holds:
        out["holds"] = [_ref(w, h) for h in holds[:LISTED] if w.get(h)]
    if t in ("Character", "Faction"):
        out["feels"] = [{"about": _ref(w, e["to_id"]), "trust": e.get("trust_score"), "label": e.get("label")}
                        for e in w.relationships_of(id)[:LISTED] if w.get(e["to_id"])]
        out["felt_by"] = [{"who": _ref(w, e["from_id"]), "trust": e.get("trust_score"), "label": e.get("label")}
                          for e in w.of_type("RelationshipEdge") if e["to_id"] == id and w.get(e["from_id"])][:LISTED]
        m = motives(w, d)
        out["desires"] = [{k: x.get(k) for k in ("id", "kind", "target", "text", "priority") if
                           x.get(k) is not None} for x in m.get("desires", [])]
        out["goals"] = [{k: x.get(k) for k in ("id", "name", "target", "progress", "segments", "priority") if
                         x.get(k) is not None} for x in m.get("goals", [])]
    if t == "Faction":
        out["members"] = [_ref(w, c["@id"]) for c in w.members_of(id)[:LISTED]]
    k = knowledge(w, d)
    if "knows" in k:
        out["knows_of"] = [{"id": x["id"], "name": x["name"], "kind": x["kind"]} for x in k["knows"][:LISTED]]
    out["known_by"] = [{"id": x["id"], "name": x["name"], "kind": x["kind"]} for x in k["known_by"][:LISTED]]
    if t == "Location":
        out["places_inside"] = [_ref(w, l["@id"]) for l in w.of_type("Location") if l.get("parent") == id][:LISTED]
        out["here"] = [{**_ref(w, x["@id"]), "type": x["@type"]} for x in w.of_type("Character", "Monster", "Item")
                       if x.get("location") == id][:LISTED]
    ways = endings(t)
    if ways:
        out["can_end_as"] = ways
    return out


READS = {"find": find, "look": look}
