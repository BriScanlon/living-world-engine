"""Countdowns: things set for a coming day (a ritual at the solstice, a wedding, a fleet's sailing, a siege's last
food), as `Countdown` docs.

A countdown is known from its ``in_world_start`` and due on ``due_day``. Those taking part (``actors``) know of it
and the forecast wakes them as it nears; others know of it only through a KNOWS mark (``known_by``), and agents see
known ones as ``coming_up`` with the days left (`WorldView.agent_context`). When a forecast round reaches the day,
the world arbiter records an event for it and the countdown is ``due``: whether it worked is the DM's to settle
(`settle`: happened, failed or called off, with what came of it), which ends it.
"""
from __future__ import annotations

from typing import Any

from graph import builders as b
from graph.schema import stable_uid
from graph.store import GraphStore
from graph.ties import _world
from graph.world import WorldView

STATUSES = ("coming", "due", "happened", "failed", "called_off")
SETTLED = ("happened", "failed", "called_off")
SOON_DAYS = 14  # those taking part wake for a forecast round this close to the day
WHO = ("Character/", "Faction/", "Company/")


def _known_by(w: WorldView, cd_id: str) -> list[str]:
    return sorted({e["agent_id"] for e in w.of_type("EpistemicEdge") if e["fact_or_event_id"] == cd_id})


def row(w: WorldView, d: dict[str, Any]) -> dict[str, Any]:
    """A countdown as the DM's list shows it."""
    return {"id": d["@id"], "name": d["name"], "description": d.get("description"), "due_day": d["due_day"],
            "in_days": d["due_day"] - w.day if w.day is not None else None, "status": d.get("status", "coming"),
            "outcome": d.get("outcome"), "visibility": d.get("visibility", "public"),
            "since": d.get("in_world_start"), "ended": d.get("in_world_end"),
            "actors": [{"id": a, "name": w.name(a)} for a in d.get("actors", [])],
            "location": {"id": d["location"], "name": w.name(d["location"])} if d.get("location") else None,
            "known_by": [{"id": a, "name": w.name(a)} for a in _known_by(w, d["@id"])]}


def listing(store: GraphStore, branch: str = "main", day: int | None = None, past: int = 10) -> dict[str, Any]:
    """Countdowns open on ``day`` (soonest first) and the last ``past`` settled ones."""
    w = _world(store, branch, day)
    open_ = sorted((d for d in w.of_type("Countdown")), key=lambda d: (d["due_day"], d["name"]))
    done = sorted((d for d in w.all.values() if d["@type"] == "Countdown" and d["@id"] not in w.docs
                   and d.get("in_world_end") is not None and d["in_world_end"] <= w.day),
                  key=lambda d: -d["in_world_end"])[:past]
    return {"day": w.day, "coming": [row(w, d) for d in open_], "past": [row(w, d) for d in done]}


def _refs(w: WorldView, ids: list[str] | None, what: str) -> list[str]:
    out = []
    for i in ids or []:
        if not i.startswith(WHO) or not w.get(i):
            raise ValueError(f"{i} isn't a person, faction or company in this world on day {w.day} ({what})")
        if i not in out:
            out.append(i)
    return out


def set_countdown(store: GraphStore, name: str, due_day: int, description: str | None = None,
                  actors: list[str] | None = None, location: str | None = None, visibility: str = "public",
                  known_by: list[str] | None = None, branch: str = "main", day: int | None = None,
                  countdown: str | None = None) -> dict[str, Any]:
    """A new countdown known from ``day``, or (``countdown``) a change to an open one. ``known_by`` are the others
    who know of it besides those taking part (a KNOWS mark each, from ``day``); on a change, marks of agents left
    out are kept (ending knowledge is `ties.set_knows`'s job)."""
    w = _world(store, branch, day)
    name = (name or "").strip()[:120]
    if not name:
        raise ValueError("A countdown needs a name: what is coming")
    due_day = int(due_day)
    if due_day <= w.day:
        raise ValueError(f"Day {due_day} isn't to come: today is day {w.day}")
    if visibility not in ("public", "secret", "leaked"):
        raise ValueError("visibility is public, secret or leaked")
    if location and (not w.get(location) or not location.startswith("Location/")):
        raise ValueError(f"{location} isn't a place in this world on day {w.day}")
    actors = _refs(w, actors, "taking part")
    knowers = [k for k in _refs(w, known_by, "knows of it") if k not in actors]
    fields = {"name": name, "due_day": due_day, "description": (description or "").strip()[:2000] or None,
              "actors": actors, "location": location or None, "visibility": visibility}
    docs: list[dict[str, Any]] = []
    if countdown:
        old = w.get(countdown)
        if not old or old["@type"] != "Countdown":
            raise ValueError(f"{countdown} isn't an open countdown on day {w.day}")
        new = {**old, **fields}
        if new != old:
            docs.append(new)
        cid, verb = countdown, "Edited"
    else:
        uid = stable_uid("countdown", name, due_day)
        if w.all.get(f"Countdown/{uid}") or any(d["name"].lower() == name.lower() for d in w.of_type("Countdown")):
            raise ValueError(f"There is already a countdown “{name}”")
        new = b.entity("Countdown", name, uid=uid, start=w.day, session=f"dm/{branch}", status="coming",
                       **{k: v for k, v in fields.items() if k != "name"})
        docs.append(new)
        cid, verb = new["@id"], "Set"
    have = set(_known_by(w, cid))
    docs += [b.knows(k, cid, start=w.day, session=f"dm/{branch}") for k in knowers if k not in have]
    if not docs:
        return {"changed": False, "day": w.day, "id": cid}
    store.upsert(docs, branch, f"[dm] {verb} countdown {name}: day {due_day}")
    return {"changed": True, "day": w.day, "id": cid}


def settle(store: GraphStore, countdown: str, status: str, outcome: str | None = None, branch: str = "main",
           day: int | None = None) -> dict[str, Any]:
    """The DM says how it went: happened, failed or called off (with what came of it). It ends on ``day``."""
    if status not in SETTLED:
        raise ValueError(f"status must be one of {', '.join(SETTLED)}")
    w = _world(store, branch, day)
    d = w.get(countdown)
    if not d or d["@type"] != "Countdown":
        raise ValueError(f"{countdown} isn't an open countdown on day {w.day}")
    new = b.end({**d, "status": status, "outcome": (outcome or "").strip()[:2000] or None}, w.day)
    store.upsert([new], branch, f"[dm] Countdown {d['name']}: {status.replace('_', ' ')}")
    return {"changed": True, "day": w.day, "id": countdown}


def coming_up(w: WorldView, known: set[str]) -> list[dict[str, Any]]:
    """What an agent knows is coming, soonest first, with the days left (the agent's prompt)."""
    out = []
    for d in sorted(w.of_type("Countdown"), key=lambda d: d["due_day"]):
        if d["@id"] in known and d.get("status", "coming") == "coming":
            out.append({"id": d["@id"], "name": d["name"], "description": d.get("description"),
                        "day": d["due_day"], "in_days": d["due_day"] - (w.day or 0),
                        "place": w.name(d["location"]) if d.get("location") else None})
    return out


def waking(w: WorldView, lo: int, hi: int) -> dict[str, list[str]]:
    """Agents taking part in countdowns due within `SOON_DAYS` of a round (lo, hi]: agent id -> countdown ids."""
    out: dict[str, list[str]] = {}
    for d in w.of_type("Countdown"):
        if d.get("status", "coming") == "coming" and lo < d["due_day"] <= hi + SOON_DAYS:
            for a in d.get("actors", []):
                out.setdefault(a, []).append(d["@id"])
    return out


def due_in(w: WorldView, lo: int, hi: int) -> list[dict[str, Any]]:
    """Countdowns whose day falls in a round (lo, hi], still coming."""
    return sorted((d for d in w.of_type("Countdown")
                   if d.get("status", "coming") == "coming" and lo < d["due_day"] <= hi),
                  key=lambda d: (d["due_day"], d["@id"]))
