"""Adventuring parties in a forecast: a company of kind ``adventurers`` with nothing to do picks a lair it knows of
(what its people and faction know, and the talk of the town where it stands), one it can likely
beat, sooner one somebody fears (a bounty), and marches there. Arrived, it fights whatever lairs there: won, the
monsters are slain and the loot there is its leader's (but magic is seized where the land's holder shuns it), and
the lair's coin comes home (``simulation.treasure.bring_home``); lost, it loses men, maybe one of its own, and falls back home.
Deterministic: strengths from ``simulation.strength``, rolls from the forecast's seed.
"""
from __future__ import annotations

import math
from typing import Any

from llm.mock import rng_for
from simulation.models import ControlChange, WorldEventDraft
from simulation.strength import force, unit
from simulation.treasure import bring_home, seized
from simulation.warfare import LOSS, _all, companies, home_of, journey_at, lose, march, stored

QUEST_DAYS = 12      # the furthest a party goes for a lair, in days on foot
BRAVE = 1.2          # it takes on lairs up to this much stronger than itself
BOUNTY = 0.5         # how much nearer a feared lair looks (a reward on its head)
SPREAD = 8.0         # strength difference that makes a fight about 3 to 1
DEATH = 0.4          # chance one of a beaten party dies


def lairs(m, day: int) -> dict[str, list[dict[str, Any]]]:
    """Places with living monsters, each with its monsters (those at a place inside count for it)."""
    out: dict[str, list[dict[str, Any]]] = {}
    for mon in _all(m, "Monster"):
        s = stored(m, mon["@id"]) if mon else None
        if not s or s.get("in_world_end") is not None or not s.get("location"):
            continue
        place = stored(m, s["location"]) or {}
        lair = place.get("parent") if place.get("location_type") in ("room", "chamber", "building") else s["location"]
        out.setdefault(lair or s["location"], []).append(s)
    return out


def band(m, c: dict[str, Any], day: int) -> list[dict[str, Any]]:
    return [stored(m, x["@id"]) for x in _all(m, "Character") if x and x.get("company") == c["@id"]
            and (stored(m, x["@id"]) or {}).get("in_world_end") is None]


def strength(world, m, c: dict[str, Any], day: int) -> float:
    return force([unit(world, c)] + [unit(world, x) for x in band(m, c, day)])["strength"]


def _feared(world) -> set[str]:
    return {d["target_id"] for d in world.of_type("DesireEdge") if d.get("kind") == "FEARS" and d.get("target_id")}


def adventure(m, trav, world, lo: int, hi: int, seed: Any, round_no: int, apply, hosts: list) -> None:
    feared = _feared(world)
    for c in companies(m, lo):
        if c.get("company_kind") != "adventurers" or journey_at(m, c["@id"], lo) or not c.get("location"):
            continue
        dens = lairs(m, lo)
        here = next((l for l in dens if m.settlement(l) == m.settlement(c["location"])), None)
        if here:
            fight(m, world, c, here, dens[here], lo + 1, seed, round_no, apply, hosts, trav)
            continue
        target = choose(m, trav, world, c, dens, feared, lo)
        if not target:
            continue
        went = march(m, trav, c["@id"], target, lo, "foot", note=f"Off to {world.name(target)}", report=hosts)
        if went and went["arrives"] <= hi:
            fight(m, world, stored(m, c["@id"]), target, lairs(m, went["arrives"]).get(target, []), went["arrives"],
                  seed, round_no, apply, hosts, trav)


def choose(m, trav, world, c: dict[str, Any], dens: dict[str, list], feared: set[str], day: int) -> str | None:
    """The lair to go for: known of, beatable, near; feared ones first."""
    people = band(m, c, day)
    known: set[str] = set()
    town = trav.settlement(c["location"])
    talk = [x["@id"] for x in world.of_type("Character") if town and x.get("location")
            and trav.settlement(x["location"]) == town]  # the talk of the town where they stand
    for who in [c.get("faction")] + [p["@id"] for p in people] + talk:
        if who:
            known |= world.known_ids(who)
    mine = strength(world, m, c, day)
    best = None
    for lair, mons in sorted(dens.items()):
        if known and lair not in known and not any(x["@id"] in known for x in mons):
            continue  # nobody in it has heard of this one
        theirs = force([unit(world, x) for x in mons])["strength"]
        if theirs <= 0 or theirs > mine * BRAVE:
            continue
        days = trav.days(c["location"], lair, "foot")
        if days > QUEST_DAYS:
            continue
        score = days * (BOUNTY if any(x["@id"] in feared for x in mons) else 1.0)
        if best is None or (score, lair) < best[0]:
            best = ((score, lair), lair)
    return best[1] if best else None


def fight(m, world, c: dict[str, Any], lair: str, mons: list[dict[str, Any]], day: int, seed: Any, round_no: int,
          apply, hosts: list, trav) -> None:
    if not mons:
        return
    people = [p for p in band(m, c, day) if p.get("location") and m.settlement(p["location"]) == m.settlement(lair)]
    mine = strength(world, m, c, day)
    theirs = force([unit(world, x) for x in mons])["strength"]
    p = 1 / (1 + math.exp(max(-50.0, min(50.0, -(mine - theirs) / SPREAD))))
    rng = rng_for(seed, round_no, "quest", c["@id"], lair)
    won = rng.random() < p
    who = [c["@id"]] + [x["@id"] for x in people]
    names = ", ".join(x["name"] for x in mons[:3]) + (" and more" if len(mons) > 3 else "")
    if won:
        loot = [i for i in _all(m, "Item") if i and (stored(m, i["@id"]) or {}).get("location") in
                ({lair} | {l["@id"] for l in _all(m, "Location") if l and l.get("parent") == lair})
                and (stored(m, i["@id"]) or {}).get("in_world_end") is None]
        taker = c.get("leader") or (people[0]["@id"] if people else c.get("faction"))
        crown, magic = seized(world, lair, c.get("faction"), loot)  # a land that shuns magic takes it
        kept = [i for i in loot if i["@id"] not in magic]
        draft = WorldEventDraft(
            title=f"{c['name']} clear {world.name(lair)}", event_type="conflict", day=day, actor_ids=who,
            summary=f"{c['name']} fought {names} at {world.name(lair)} and won"
                    + (f", carrying off {', '.join(world.name(i['@id']) for i in kept[:3])}" if kept and taker else "")
                    + (f"; {world.name(crown)}, which shuns magic, seized "
                       f"{', '.join(world.name(i) for i in sorted(magic)[:3])}" if magic else "") + ".",
            target_ids=[x["@id"] for x in mons], location_id=lair, killed_ids=[x["@id"] for x in mons],
            control_changes=([ControlChange(target_id=i["@id"], new_controller_id=taker, kind="OWNS") for i in kept]
                             if taker else [])
                            + [ControlChange(target_id=i, new_controller_id=crown, kind="OWNS") for i in sorted(magic)],
            witnesses=[x for x in [c.get("faction"), *who[1:], crown] if x])
    else:
        fallen = min(people, key=lambda x: (x.get("level") or 0, x["@id"])) if people and rng.random() < DEATH else None
        draft = WorldEventDraft(
            title=f"{c['name']} driven off from {world.name(lair)}", event_type="conflict", day=day, actor_ids=who,
            summary=f"{c['name']} fought {names} at {world.name(lair)} and were beaten back"
                    + (f"; {fallen['name']} did not come back." if fallen else "."),
            target_ids=[x["@id"] for x in mons], location_id=lair,
            killed_ids=[fallen["@id"]] if fallen else [], witnesses=[x for x in [c.get("faction"), *who[1:]] if x])
    rep = apply(draft)
    lose(m, c["@id"], LOSS["won" if won else "lost"], day, rep["event"], "battle", hosts)
    if won:
        bring_home(m, trav, world, c, lair, mons, day, seed, round_no, hosts)  # the coin, spent in the nearest town
    hosts.append({"kind": "quest", "who": c["@id"], "name": c["name"], "lair": lair, "won": won,
                  "chance": round(p, 2), "day": day, "event": rep["event"],
                  "slain": [x["@id"] for x in mons] if won else [], "loot": [cc.target_id for cc in draft.control_changes]})
    if not won:
        home = home_of(m, c) or (stored(m, c.get("leader")) or {}).get("location")
        if home and m.settlement(home) != m.settlement(lair):
            march(m, trav, c["@id"], home, day, "foot", evt=rep["event"], note="Beaten back", report=hosts)
