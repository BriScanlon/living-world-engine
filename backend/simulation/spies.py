"""Spies in a forecast: a company of kind ``spies`` standing in a town watches it. Every event there (secret ones too)
reaches its faction (and its own people) as soon as a rider could carry the news to the faction's seat, so agents can
act on what their spies saw (the epistemic rule). Each round the town's holder may catch them: more likely the busier
the town was, and far more likely if the holder already knows of them. Caught, the ring is broken up (the company
ends, its people go free of it), the holder learns who sent them, and trust between the two sours.
"""
from __future__ import annotations

from typing import Any

from graph import builders as b
from llm.mock import rng_for
from simulation.models import RelationshipShift, WorldEventDraft
from simulation.warfare import _all, companies, journey_at, stored

CATCH = 0.08            # a round's chance of being caught in a quiet town
CATCH_PER_EVENT = 0.02  # more for each event there this round (a busy town has its guard up)...
CATCH_BUSY_MAX = 0.2    # ...up to this much more
CATCH_KNOWN = 0.5       # the holder knows of them already
CATCH_MAX = 0.8
SOURED = -20            # the holder's trust in the faction that sent them, once caught


def watching(m, trav, day: int) -> list[tuple[dict[str, Any], str]]:
    """Spy rings in a town on ``day`` (not on the road), with the town they watch."""
    out = []
    for c in companies(m, day):
        if c.get("company_kind") != "spies" or not c.get("faction") or journey_at(m, c["@id"], day):
            continue
        town = m.settlement(c.get("location"))
        if town:
            out.append((c, town))
    return out


def _holder(world, town: str) -> str | None:
    from simulation.engine import side_of
    t = world.get(town) or {}
    return side_of(world, world.controller_of(town) or (world.controller_of(t["province"]) if t.get("province") else None))


def report(m, trav, world, lo: int, hi: int, events: list[dict[str, Any]], hosts: list) -> None:
    """What the round's events in watched towns tell the spies' factions, arriving a rider's journey later."""
    rings = watching(m, trav, lo)
    if not rings:
        return
    for c, town in rings:
        fac = c["faction"]
        seat = (stored(m, fac) or {}).get("headquarters")
        late = trav.days(town, seat, "horse") if seat else 0
        band = [fac] + [x["@id"] for x in _all(m, "Character") if x and x.get("company") == c["@id"]]
        told = 0
        for e in events:
            ev = m.cur(e["event"]) or {}
            if not ev.get("location") or m.settlement(ev["location"]) != town or fac in (ev.get("actors") or []):
                continue
            day = ev["in_world_start"]
            for who in band:
                m.learn(who, ev["@id"], day if who != fac else day + late, ev["@id"])
            told += 1
        if told:
            hosts.append({"kind": "spied", "who": c["@id"], "name": c["name"], "faction": fac, "town": town,
                          "events": told, "late": late})


def hunt(m, trav, world, lo: int, hi: int, events: list[dict[str, Any]], seed: Any, round_no: int, apply,
         hosts: list) -> None:
    """The holders of watched towns look for spies: caught, the ring ends and the holder knows who sent it."""
    for c, town in watching(m, trav, hi):
        fac = c["faction"]
        holder = _holder(world, town)
        if not holder or holder == fac:
            continue  # spying on your own town: nobody hunts you
        busy = sum(1 for e in events if (m.cur(e["event"]) or {}).get("location")
                   and m.settlement(m.cur(e["event"])["location"]) == town)
        knows = c["@id"] in world.known_ids(holder)
        p = min(CATCH_MAX, CATCH_KNOWN if knows else CATCH + min(CATCH_BUSY_MAX, CATCH_PER_EVENT * busy))
        roll = rng_for(seed, round_no, "spies", c["@id"]).random()
        if roll >= p:
            continue
        day = hi
        draft = WorldEventDraft(
            title=f"{c['name']} caught in {world.name(town)}",
            summary=f"{world.name(holder)} uncovered {c['name']}, spies of {world.name(fac)}, in {world.name(town)}.",
            event_type="npc_action", day=day, actor_ids=[holder], target_ids=[c["@id"], fac], location_id=town,
            witnesses=[holder, fac],
            relationship_shifts=[RelationshipShift(from_id=holder, to_id=fac, delta=SOURED, reason="caught spying")])
        rep = apply(draft)
        m.learn(holder, c["@id"], day, rep["event"])
        m.learn(holder, fac, day, rep["event"])
        m.put(b.end(stored(m, c["@id"]), day, by_event=rep["event"]))
        for x in _all(m, "Character"):
            if x and x.get("company") == c["@id"]:
                s = dict(stored(m, x["@id"]))
                s.pop("company", None)
                s.pop("on_road", None)
                m.put(s)
        hosts.append({"kind": "caught", "who": c["@id"], "name": c["name"], "faction": fac, "by": holder,
                      "town": town, "day": day, "event": rep["event"], "chance": round(p, 2)})
