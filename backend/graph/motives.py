"""The DM's say over what people and factions want: their wants, needs and fears, and their goals.

A desire is a bi-temporal ``DesireEdge`` (WANTS / NEEDS / FEARS someone or something in the world, or a thing in
words, with a priority 0..1): changing one ends it on the day and starts the new one, so the past keeps what they
wanted then. A goal is a ``Goal`` node with a progress clock (segments, progress, ticks every N days): the forecast
moves its clock (``simulation.mutations``) and the DM edits it in place like any other field; ending one sets its
status (achieved, failed, abandoned) and closes it on the day.

These are what agents plan from (``WorldView.agent_context``), and a desire's target counts as known to them
(``WorldView.known_ids``). Saves are ``[dm] Edited <name>: ...`` commits, so the card's Undo takes them back.
"""
from __future__ import annotations

from typing import Any

from graph import builders as b
from graph.schema import DESIRE_KINDS, stable_uid
from graph.store import GraphStore
from graph.ties import AGENTS, _agent, _world
from graph.world import WorldView

GOAL_ENDS = ("achieved", "failed", "abandoned")
VERB = {"WANTS": "wants", "NEEDS": "needs", "FEARS": "fears"}


def _priority(p: float | None) -> float:
    return round(max(0.0, min(1.0, float(0.5 if p is None else p))), 2)


def _target(w: WorldView, target: str | None, me: str) -> str | None:
    if not target:
        return None
    if target == me:
        raise ValueError("Wanting or fearing yourself isn't a motive")
    if not w.get(target):
        raise ValueError(f"{target} isn't in the world on day {w.day}")
    return target


def _text(text: str | None) -> str | None:
    return (text or "").strip()[:200] or None


def set_desire(store: GraphStore, agent: str, kind: str, target: str | None = None, text: str | None = None,
               priority: float | None = None, branch: str = "main", day: int | None = None,
               replace: str | None = None) -> dict[str, Any]:
    """``agent`` WANTS / NEEDS / FEARS ``target`` (anything in the world) and/or ``text`` from ``day``; ``replace``:
    the id of one of their desires this takes the place of (ended that day)."""
    kind = (kind or "").upper()
    if kind not in DESIRE_KINDS:
        raise ValueError(f"kind must be one of {', '.join(DESIRE_KINDS)}")
    w = _world(store, branch, day)
    me = _agent(w, agent)
    target, text = _target(w, target, agent), _text(text)
    if not target and not text:
        raise ValueError("Say what they want, need or fear: someone or something in the world, or a few words")
    old = None
    if replace:
        old = w.get(replace)
        if not old or old["@type"] != "DesireEdge" or old["from_id"] != agent:
            raise ValueError(f"{replace} isn't one of {me['name']}'s motives on day {w.day}")
    new = b.desire(agent, kind, priority=_priority(priority), target=target, text=text, start=w.day,
                   session=f"dm/{branch}", note="Set by the DM.")
    key = lambda e: (e["kind"], e.get("target_id"), e.get("target_text"), e.get("priority"))  # noqa: E731
    if old and key(old) == key(new):
        return {"changed": False, "day": w.day, "id": replace}
    same = [e for e in w.desires_of(agent) if key(e)[:3] == key(new)[:3] and e is not old]
    if not old and same and key(same[0]) == key(new):
        return {"changed": False, "day": w.day, "id": same[0]["@id"]}
    # end what this replaces (and the same motive at another strength); one made today is overwritten instead
    out = [b.end(e, w.day) for e in ([old] if old else []) + same if e["@id"] != new["@id"]]
    out.append(new)
    what = w.name(target) if target else text
    store.upsert(out, branch, f"[dm] Edited {me['name']}: {VERB[kind]} {what}")
    return {"changed": True, "day": w.day, "id": new["@id"]}


def end_desire(store: GraphStore, desire: str, branch: str = "main", day: int | None = None) -> dict[str, Any]:
    """A want, need or fear no longer holds from ``day``."""
    w = _world(store, branch, day)
    d = w.get(desire)
    if not d or d["@type"] != "DesireEdge":
        raise ValueError(f"{desire} isn't a motive on day {w.day}")
    who = w.get(d["from_id"]) or {"name": d["from_id"]}
    what = w.name(d["target_id"]) if d.get("target_id") else d.get("target_text")
    store.upsert([b.end(d, w.day)], branch, f"[dm] Edited {who['name']}: no longer {VERB[d['kind']]} {what}")
    return {"changed": True, "day": w.day}


def set_goal(store: GraphStore, owner: str, name: str, target: str | None = None, segments: int = 6,
             progress: int = 0, every: int = 3, priority: float | None = None, description: str | None = None,
             branch: str = "main", day: int | None = None, goal: str | None = None) -> dict[str, Any]:
    """A new goal for ``owner`` from ``day``, or (``goal``) a change to one of theirs: its name, target, clock
    (``segments``, ``progress``; it ticks every ``every`` days off-screen), priority 0..1 and description."""
    w = _world(store, branch, day)
    me = _agent(w, owner)
    name = (name or "").strip()[:120]
    if not name:
        raise ValueError("A goal needs a name: what they are trying to do")
    segments = max(1, min(12, int(segments)))
    progress = max(0, min(segments - 1, int(progress)))  # a full clock is achieved: end it instead
    every = max(1, min(60, int(every)))
    target = _target(w, target, owner)
    fields = {"name": name, "target": target, "clock_segments": segments, "clock_progress": progress,
              "ticks_every_days": every, "priority": _priority(priority), "description": _text(description)}
    if goal:
        old = w.get(goal)
        if not old or old["@type"] != "Goal" or old.get("owner") != owner:
            raise ValueError(f"{goal} isn't one of {me['name']}'s goals on day {w.day}")
        new = {**old, **fields}
        if new == old:
            return {"changed": False, "day": w.day, "id": goal}
        changed = sorted(k for k in fields if new.get(k) != old.get(k))
        store.upsert([new], branch, f"[dm] Edited {me['name']}: goal {name} ({', '.join(changed)})")
        return {"changed": True, "day": w.day, "id": goal}
    uid = stable_uid("goal", owner, name, w.day)
    if w.get(f"Goal/{uid}") or any(g["name"].lower() == name.lower() for g in w.goals_of(owner)):
        raise ValueError(f"{me['name']} already has the goal “{name}”")
    new = b.goal(owner, name, priority=fields["priority"], segments=segments, progress=progress, every=every,
                 target=target, start=w.day, session=f"dm/{branch}", description=fields["description"], uid=uid)
    store.upsert([new], branch, f"[dm] Edited {me['name']}: new goal {name}")
    return {"changed": True, "day": w.day, "id": new["@id"]}


def end_goal(store: GraphStore, goal: str, status: str = "abandoned", branch: str = "main",
             day: int | None = None) -> dict[str, Any]:
    """A goal is over on ``day``: achieved, failed or abandoned. It stays in the history, off the agent's mind."""
    if status not in GOAL_ENDS:
        raise ValueError(f"status must be one of {', '.join(GOAL_ENDS)}")
    w = _world(store, branch, day)
    g = w.get(goal)
    if not g or g["@type"] != "Goal" or g.get("status") != "active":
        raise ValueError(f"{goal} isn't an active goal on day {w.day}")
    new = b.end({**g, "status": status}, w.day)
    if status == "achieved":
        new["clock_progress"] = new["clock_segments"]
    who = w.get(g["owner"]) or {"name": g["owner"]}
    store.upsert([new], branch, f"[dm] Edited {who['name']}: goal {g['name']} {status}")
    return {"changed": True, "day": w.day}


def motives(w: WorldView, d: dict[str, Any]) -> dict[str, Any]:
    """For the DM's card on a person or faction: their desires (with ids, to change or end them) and active goals."""
    if d["@type"] not in AGENTS:
        return {}
    me = d["@id"]
    ref = lambda i: {"id": i, "name": w.name(i)} if i and w.get(i) else None  # noqa: E731
    return {
        "desires": [{"id": e["@id"], "kind": e["kind"], "priority": e.get("priority"), "target": ref(e.get("target_id")),
                     "text": e.get("target_text")} for e in w.desires_of(me)],
        "goals": [{"id": g["@id"], "name": g["name"], "progress": g.get("clock_progress"),
                   "segments": g.get("clock_segments"), "every": g.get("ticks_every_days"),
                   "priority": g.get("priority"), "description": g.get("description"), "target": ref(g.get("target"))}
                  for g in sorted(w.goals_of(me), key=lambda g: -(g.get("priority") or 0))],
    }
