"""The codex: everything in the world as lists, without the map, for the DM's daily look over their cast.

``codex(w, kind)`` gives one row per person, faction, place or creature/thing active on the view's day, with what a DM
sorts and filters by (where, whose, what kind) and what needs attention (nobody knows of them; no motives). DM only:
it shows everything, not the party's knowledge.
"""
from __future__ import annotations

from collections import Counter
from typing import Any

from graph.world import WorldView

KINDS = ("people", "factions", "places", "things", "companies")


def _motive(w: WorldView, me: str) -> str | None:
    ds = w.desires_of(me)
    if not ds:
        return None
    d = ds[0]
    what = w.name(d["target_id"]) if d.get("target_id") else d.get("target_text")
    return f"{d['kind'].capitalize()} {what}"


def _known_by(w: WorldView) -> Counter:
    """How many people and factions may reason over each thing: as ``WorldView.known_ids`` counts it (their marks,
    ties, wants, holdings, their own faction, place and seat), from the edges at once rather than agent by agent."""
    pairs: set[tuple[str, str]] = set()
    for e in w.of_type("EpistemicEdge"):
        pairs.add((e["agent_id"], e["fact_or_event_id"]))
    for e in w.of_type("RelationshipEdge"):
        pairs.add((e["from_id"], e["to_id"]))
    for e in w.of_type("DesireEdge"):
        if e.get("target_id"):
            pairs.add((e["from_id"], e["target_id"]))
    for e in w.of_type("ControlEdge"):
        pairs.add((e["from_id"], e["target_id"]))
    for a in w.of_type("Character", "Faction"):
        for k in ("faction", "location", "headquarters"):
            if a.get(k):
                pairs.add((a["@id"], a[k]))
    return Counter(thing for agent, thing in pairs if agent != thing and w.get(agent))


PURSE = ("treasury_gp", "income_gp_day", "royalties_gp_day", "wages_gp_day", "net_gp_day", "days_left")  # simulation.economy.ledger


def codex(w: WorldView, kind: str) -> list[dict[str, Any]]:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    ref = lambda i: {"id": i, "name": w.name(i)} if i and w.get(i) else None  # noqa: E731
    known = _known_by(w)
    goals = Counter(g["owner"] for g in w.of_type("Goal") if g.get("status") == "active")
    rows: list[dict[str, Any]] = []
    if kind == "people":
        for c in w.of_type("Character"):
            me = c["@id"]
            rows.append({"id": me, "name": c["name"], "role": c.get("role"), "kind": c.get("kind"),
                         "species": c.get("species"), "class": c.get("char_class"), "level": c.get("level"),
                         "major": bool(c.get("is_major")), "where": ref(c.get("location")),
                         "faction": ref(c.get("faction")), "motive": _motive(w, me),
                         "motives": len(w.desires_of(me)), "goals": goals[me], "known_by": known[me]})
    elif kind == "factions":
        from simulation.economy import ledger
        from atlas.resources import summary
        purse = ledger(w)["factions"]
        held = Counter(e["from_id"] for e in w.of_type("ControlEdge") if e["kind"] == "CONTROLS")
        members = Counter(c.get("faction") for c in w.of_type("Character"))
        for f in w.of_type("Faction"):
            me = f["@id"]
            rows.append({"id": me, "name": f["name"], "party": bool(f.get("is_party")), "major": bool(f.get("is_major")),
                         "color": f.get("color"), "seat": ref(f.get("headquarters")), "members": members[me],
                         "holds": held[me], "motive": _motive(w, me), "motives": len(w.desires_of(me)),
                         "goals": goals[me], "known_by": known[me], **{k: v for k, v in (purse.get(me) or {}).items()
                                                                       if k in PURSE},
                         "produces": ", ".join(summary((purse.get(me) or {}).get("output") or {}, 3)) or None})
    elif kind == "places":
        from simulation.economy import ledger
        fortunes = ledger(w)["places"]
        people = Counter(c.get("location") for c in w.of_type("Character"))
        for p in w.of_type("Location"):
            if p.get("location_type") == "room":
                continue  # a dungeon's rooms: its plan lists them (hundreds of "1. Entrance" rows otherwise)
            me = p["@id"]
            rows.append({"id": me, "name": p["name"], "kind": p.get("location_type"),
                         "inside": ref(p.get("parent")) or ref(p.get("province")), "population": p.get("population"),
                         "held_by": ref(w.controller_of(me)), "people": people[me], "known_by": known[me],
                         "fortunes": (fortunes.get(me) or {}).get("band"),
                         "tax_gp_day": (fortunes.get(me) or {}).get("tax_gp_day")})
    elif kind == "companies":
        from simulation.strength import force, unit
        for c in w.of_type("Company"):
            me = c["@id"]
            band = [x for x in w.of_type("Character") if x.get("company") == me]
            road = c.get("on_road")
            rows.append({"id": me, "name": c["name"], "kind": c.get("company_kind"), "faction": ref(c.get("faction")),
                         "leader": ref(c.get("leader")), "troops": c.get("troops") or 0, "members": len(band),
                         "where": ref(c.get("location")),
                         "bound_for": ref(road["to"]) if road else None, "arrives": road["arrives"] if road else None,
                         "strength": force([unit(w, x) for x in [c, *band]])["strength"] if c.get("troops") or band else 0,
                         "known_by": known[me]})
    else:
        for t in w.of_type("Monster", "Item"):
            me = t["@id"]
            monster = t["@type"] == "Monster"
            rows.append({"id": me, "name": t["name"], "type": t["@type"],
                         "kind": (f"CR {t['challenge']}" if t.get("challenge") else None) if monster else t.get("item_type"),
                         "count": t.get("count") if monster else None, "rarity": None if monster else t.get("rarity"),
                         "where": ref(t.get("location")), "srd": t.get("srd_ref"), "known_by": known[me]})
    return sorted(rows, key=lambda r: r["name"].lower())
