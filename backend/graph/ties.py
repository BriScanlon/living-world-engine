"""The DM's ties between people and factions, and who knows what.

A tie is a bi-temporal ``RelationshipEdge`` (one way: how ``a`` feels about ``b``); knowledge is an ``EpistemicEdge``
(KNOWS, or BELIEVES for a hunch). Changing either ends what was there on the day and starts the new fact that day, so
the past keeps its feelings and forecasts read what is true now. Agents only reason over what they know
(``WorldView.known_ids``), so telling someone of a place is how it enters their plans.

Saves are ``[dm] Edited <name>: ...`` commits, so the card's Undo takes them back like any other edit.
"""
from __future__ import annotations

from typing import Any

from graph import builders as b
from graph.store import GraphStore
from graph.world import WorldView

AGENTS = ("Character", "Faction")
LABELS = ["ally", "friend", "family", "lover", "liege", "vassal", "employer", "servant", "mentor", "student",
          "patron", "informant", "debtor", "creditor", "rival", "enemy"]
KNOWING = ("KNOWS", "BELIEVES")
CONFIDENCE = {"KNOWS": 1.0, "BELIEVES": 0.6}


def _world(store: GraphStore, branch: str, day: int | None) -> WorldView:
    docs = store.all_documents(branch)
    return WorldView(docs, day if day is not None else WorldView(docs).max_day())


def _agent(w: WorldView, i: str) -> dict[str, Any]:
    d = w.get(i)
    if not d or d["@type"] not in AGENTS:
        raise ValueError(f"{i} isn't a person or a faction in this world")
    return d


def _ties(w: WorldView, a: str, b_: str) -> list[dict[str, Any]]:
    return [e for e in w.of_type("RelationshipEdge") if e["from_id"] == a and e["to_id"] == b_]


def set_tie(store: GraphStore, a: str, b_: str, trust: int, label: str, branch: str = "main",
            day: int | None = None, both: bool = False) -> dict[str, Any]:
    """How ``a`` feels about ``b`` from ``day`` (trust -100..100, a label); ``both``: and ``b`` the same of ``a``."""
    w = _world(store, branch, day)
    da, db = _agent(w, a), _agent(w, b_)
    if a == b_:
        raise ValueError("Someone's feelings about themselves aren't a tie")
    label = (label or "").strip().lower()[:40] or ("friend" if trust >= 0 else "rival")
    trust = max(-100, min(100, int(trust)))
    out = []
    for x, y in [(a, b_)] + ([(b_, a)] if both else []):
        held = _ties(w, x, y)
        if len(held) == 1 and held[0].get("trust_score") == trust and held[0].get("label") == label:
            continue  # already so
        out += [b.end(e, w.day) for e in held]
        out.append(b.relationship(x, y, trust, label, start=w.day, session=f"dm/{branch}", note="Set by the DM."))
    if out:
        store.upsert(out, branch, f"[dm] Edited {da['name']}: feelings for {db['name']}"
                                  + (" (and back)" if both else ""))
    return {"changed": bool(out), "day": w.day}


def end_tie(store: GraphStore, a: str, b_: str, branch: str = "main", day: int | None = None,
            both: bool = False) -> dict[str, Any]:
    """``a`` no longer has any particular feeling for ``b`` from ``day`` (and ``b`` for ``a``, with ``both``)."""
    w = _world(store, branch, day)
    da, db = _agent(w, a), _agent(w, b_)
    out = [b.end(e, w.day) for x, y in [(a, b_)] + ([(b_, a)] if both else []) for e in _ties(w, x, y)]
    if out:
        store.upsert(out, branch, f"[dm] Edited {da['name']}: no tie with {db['name']}")
    return {"changed": bool(out), "day": w.day}


def set_knows(store: GraphStore, agent: str, fact: str, kind: str | None, branch: str = "main",
              day: int | None = None) -> dict[str, Any]:
    """``agent`` KNOWS or BELIEVES ``fact`` (anything in the world) from ``day``; ``kind`` None: forgets it then."""
    if kind is not None and kind not in KNOWING:
        raise ValueError(f"kind must be one of {', '.join(KNOWING)}, or none to forget")
    w = _world(store, branch, day)
    da = _agent(w, agent)
    df = w.get(fact)
    if not df or agent == fact:
        raise ValueError(f"{fact} isn't something {da['name']} can know of")
    held = [e for e in w.of_type("EpistemicEdge") if e["agent_id"] == agent and e["fact_or_event_id"] == fact]
    if kind and len(held) == 1 and held[0]["kind"] == kind:
        return {"changed": False, "day": w.day}
    out = [b.end(e, w.day) for e in held]
    if kind:
        out.append(b.knows(agent, fact, kind=kind, confidence=CONFIDENCE[kind], start=w.day, session=f"dm/{branch}",
                           note="Set by the DM."))
    if out:
        what = df.get("name") or df.get("title") or fact
        verb = {"KNOWS": "knows of", "BELIEVES": "believes in", None: "forgot"}[kind]
        store.upsert(out, branch, f"[dm] Edited {da['name']}: {verb} {what}")
    return {"changed": bool(out), "day": w.day}


KNOWN_SHOWN = 40


def knowledge(w: WorldView, d: dict[str, Any]) -> dict[str, Any]:
    """For the DM's card: what a person or faction is told of (their KNOWS/BELIEVES of things in the world, not of
    events), and who knows of anything (people and factions). The DM's own marks, not everything an agent can see."""
    me = d["@id"]
    edges = w.of_type("EpistemicEdge")
    out: dict[str, Any] = {}
    if d["@type"] in AGENTS:
        knows = []
        for e in edges:
            f = w.get(e["fact_or_event_id"]) if e["agent_id"] == me else None
            if f and f["@type"] not in ("Event", "Rumor") and f.get("name"):
                knows.append({"id": f["@id"], "name": f["name"], "type": f["@type"], "kind": e["kind"]})
        knows.sort(key=lambda k: (k["type"], k["name"].lower()))
        out["knows"] = knows[:KNOWN_SHOWN]
        out["knows_total"] = len(knows)
    known_by = [{"id": e["agent_id"], "name": w.name(e["agent_id"]), "kind": e["kind"],
                 "type": (w.get(e["agent_id"]) or {}).get("@type")}
                for e in edges if e["fact_or_event_id"] == me and w.get(e["agent_id"])]
    known_by.sort(key=lambda k: (k["type"] != "Faction", k["name"].lower()))
    out["known_by"] = known_by[:KNOWN_SHOWN]
    out["known_by_total"] = len(known_by)
    return out
