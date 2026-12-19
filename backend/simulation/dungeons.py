"""Living dungeons: what lairs do between sessions. No model call; rolls from the forecast's seed.

- **Raids.** A lair of raiders (a goblin warren, a bandit hideout, a beast's den: ``RAIDERS``, or creatures of
  those kinds, or ``RAIDER_WORDS`` like orcs, wherever they lair) may fall on the nearest settlement within ``RAID_KM``, ``RAID`` a round. The town
  is defended by the companies standing in it and its own people (``MILITIA``, a guard each so many heads). Won: a
  ``conflict`` Event at the town (so its fortunes take the knock, ``economy.shocks``) and the town's holder comes to
  FEAR the lair (adventurers go sooner for a feared lair, ``quests.BOUNTY``). Lost: the raiders are driven off and
  their weakest band is cut down.
- **The master falls, the lair breaks.** When a lair's strongest creature is slain (by anyone, in any event of the
  round) and weaker ones are left, they scatter: a ``world`` Event, and they are gone from the lair.
- **Restocking.** A dungeon (``location_type`` dungeon) emptied ``RESTOCK_DAYS`` ago or more may get new tenants,
  ``RESTOCK`` a round: creatures of its kind (``dungeon.kinds``), worth ``RESTOCK_SHARE`` of the XP of those it lost,
  in its rooms. Nobody sees them move in; the DM sees it in the briefing, and the land feels it (``treasure.menace``).
"""
from __future__ import annotations

import math
import re
from typing import Any

from graph import builders as b
from graph.schema import stable_uid
from llm.mock import rng_for
from simulation.models import NewDesire, WorldEventDraft
from simulation.warfare import _all, _locals, journey_at, stored

RAID_KM = 25          # a lair raids settlements this near
RAID = 0.25           # a round, each lair of raiders with a settlement in reach
MILITIA = 50          # a town turns out one guard for this many people
MILITIA_CR = 0.125    # a guard's challenge
RESTOCK_DAYS = 30     # an emptied dungeon lies empty at least this long
RESTOCK = 0.3         # then, a round, the chance something moves in
RESTOCK_SHARE = 0.75  # worth this much of what it lost (XP)
RAIDERS = ("warren", "hideout", "lair", "dragon")
# creatures named in the DM's own words that raid too (matched as words, plurals included)
RAIDER_WORDS = ("orc", "goblin", "hobgoblin", "bugbear", "gnoll", "bandit", "brigand", "outlaw", "raider", "pirate",
                "reaver", "ogre", "troll", "giant", "worg", "barbarian", "dragon")
ROOMISH = ("room", "chamber", "building")


def _inside(m, place: str) -> set[str]:
    return {place} | {l["@id"] for l in _all(m, "Location") if l and l.get("parent") == place}


def _lair_of(m, place: str | None) -> str | None:
    p = stored(m, place) if place else None
    if not p:
        return None
    return p.get("parent") if p.get("location_type") in ROOMISH and p.get("parent") else p["@id"]


def _cr(world, mon: dict[str, Any]) -> float:
    from simulation.strength import cr_number, unit
    return cr_number(unit(world, mon).get("cr")) or 0.0


def kind_of(m, lair: str) -> str | None:
    """A dungeon's kind (its ``tags``), if it was made as one."""
    tags = (stored(m, lair) or {}).get("tags") or []
    from dungeon.kinds import KINDS
    return next((t for t in tags if t in KINDS), None)


def _raider_names() -> set[str]:
    from dungeon.kinds import KINDS
    return {n.lower() for k in RAIDERS for n in KINDS[k]["denizens"] + KINDS[k].get("bosses", [])}


def raiders(m, lair: str, mons: list[dict[str, Any]]) -> bool:
    k = kind_of(m, lair)
    if k:
        return k in RAIDERS
    names = _raider_names()

    def raider(name: str) -> bool:
        name = name.lower()
        words = {w.rstrip("s") for w in re.findall(r"[a-z]+", name)} | set(re.findall(r"[a-z]+", name))
        return name in names or any(name.endswith(" " + n) for n in names) or bool(words & set(RAIDER_WORDS))
    return any(raider(x.get("name") or "") for x in mons)


def defence(m, world, town: str, day: int) -> float:
    """A settlement's strength against raiders: companies standing in it and its people turned out."""
    from simulation.strength import force, unit, xp_for
    units = [unit(world, c) for c in _all(m, "Company") if c and c.get("location") and c.get("troops")
             and (stored(m, c["@id"]) or {}).get("in_world_end") is None
             and c.get("company_kind") not in ("spies", "caravan") and not journey_at(m, c["@id"], day)
             and m.settlement(c["location"]) == town]
    n = int((stored(m, town) or {}).get("population") or 0) // MILITIA
    if n:
        units.append({"id": "militia", "name": "Townsfolk", "cr": "1/8", "count": n, "xp": xp_for(MILITIA_CR) * n})
    return force(units)["strength"]


def _nearest(m, trav, at: tuple[float, float], own: str | None, day: int) -> tuple[float, str] | None:
    from atlas.travel import haversine_km
    from simulation.economy import settlements
    best = None
    for s in settlements(m, day):
        if s["@id"] == own:
            continue
        c = trav.coords(s["@id"])
        if c:
            d = haversine_km(at, c)
            if d <= RAID_KM and (best is None or (d, s["@id"]) < best):
                best = (d, s["@id"])
    return best


def scatter(m, world, lo: int, hi: int, reports: list[dict[str, Any]], apply, hosts: list) -> None:
    """Lairs whose master was slain this round: the rest flee."""
    from simulation.quests import lairs
    living = lairs(m, hi)
    done: set[str] = set()
    for r in list(reports):
        for k in r.get("deaths") or []:
            if not k.startswith("Monster/"):
                continue
            dead = stored(m, k) or {}
            lair = _lair_of(m, dead.get("location"))
            rest = living.get(lair) if lair else None
            if not rest or lair in done:
                continue
            # the master is the strongest of those there when the round began (some may have fallen with it)
            there = [x for x in (stored(m, y["@id"]) for y in _all(m, "Monster") if y)
                     if x and x["@id"] != k and _lair_of(m, x.get("location")) == lair
                     and (x.get("in_world_end") is None or x["in_world_end"] >= lo)]
            if _cr(world, dead) <= max([_cr(world, x) for x in there] or [0]):
                continue  # not the master, or one of equals
            done.add(lair)
            day = max(lo, min(hi, int(r.get("day") or hi)))
            rep = apply(WorldEventDraft(
                title=f"The creatures of {world.name(lair)} scatter",
                summary=f"With {dead.get('name')} slain, the rest of {world.name(lair)}'s creatures ("
                        + ", ".join(x["name"] for x in rest[:3]) + (" and more" if len(rest) > 3 else "")
                        + ") scatter into the wilds.",
                event_type="world", day=day, target_ids=[x["@id"] for x in rest], location_id=lair,
                caused_by=r.get("event")))
            for x in rest:
                d = stored(m, x["@id"])
                if d and d.get("in_world_end") is None:
                    m.put(b.end(d, day, by_event=rep["event"]))
            hosts.append({"kind": "scattered", "lair": lair, "name": world.name(lair), "day": day,
                          "fled": [x["@id"] for x in rest], "event": rep["event"]})


def raid(m, trav, world, lo: int, hi: int, seed: Any, round_no: int, apply, hosts: list) -> None:
    """Lairs of raiders fall on the nearest town in reach."""
    from simulation.quests import SPREAD, lairs
    from simulation.spies import _holder
    from simulation.strength import force, unit
    from simulation.treasure import _lair_spots
    dens = lairs(m, lo)
    feared = {(d["from_id"], d.get("target_id")) for d in world.of_type("DesireEdge") if d.get("kind") == "FEARS"}
    for lair, at in sorted(_lair_spots(m, trav, lo).items()):
        mons = [x for x in dens.get(lair, []) if (stored(m, x["@id"]) or {}).get("in_world_end") is None]
        if not mons or not raiders(m, lair, mons):
            continue
        rng = rng_for(seed, round_no, "raid", lair)
        if rng.random() >= RAID:
            continue
        near = _nearest(m, trav, at, m.settlement(lair), lo)
        if not near:
            continue
        town = near[1]
        day = lo + rng.randint(1, max(1, hi - lo))
        theirs = force([unit(world, x) for x in mons])["strength"]
        ours = defence(m, world, town, day)
        p = 1 / (1 + math.exp(max(-50.0, min(50.0, -(theirs - ours) / SPREAD))))
        won = rng.random() < p
        names = ", ".join(x["name"] for x in mons[:3]) + (" and more" if len(mons) > 3 else "")
        tname, lname = world.name(town), world.name(lair)
        holder = _holder(world, town)
        hf = stored(m, holder) if holder else None
        fears = [NewDesire(from_id=holder, kind="FEARS", target_id=lair, priority=0.6,
                           reason=f"Raided from {lname}")] \
            if won and hf and hf["@type"] in ("Faction", "Character") and (holder, lair) not in feared else []
        weakest = min(mons, key=lambda x: (unit(world, x)["xp"], x["@id"])) if not won and len(mons) > 1 else None
        rep = apply(WorldEventDraft(
            title=(f"Raiders from {lname} fall on {tname}" if won else f"{tname} drives off raiders from {lname}"),
            summary=(f"{names} came out of {lname} and raided {tname}, carrying off stores and livestock."
                     if won else f"{names} came out of {lname} to raid {tname} and were driven off"
                     + (f"; {weakest['name']} were cut down." if weakest else ".")),
            event_type="conflict", day=day, target_ids=[x["@id"] for x in mons], location_id=town,
            killed_ids=[weakest["@id"]] if weakest else [], new_desires=fears,
            witnesses=_locals(m, town, day)[:12]))
        if fears:
            feared.add((holder, lair))
        hosts.append({"kind": "lair_raid", "lair": lair, "name": lname, "town": town, "won": won, "day": day,
                      "chance": round(p, 2), "event": rep["event"]})


def restock(m, world, lo: int, hi: int, seed: Any, round_no: int, apply, hosts: list) -> None:
    """Dungeons empty long enough get new tenants of their kind."""
    from dungeon.kinds import KINDS
    from dungeon.stock import group, pool
    from simulation.quests import lairs
    from simulation.strength import unit
    living = lairs(m, lo)
    for d in _all(m, "Location"):
        place = stored(m, d["@id"]) if d else None
        if not place or place.get("location_type") != "dungeon" or place.get("in_world_end") is not None:
            continue
        if place["@id"] in living:
            continue
        inside = _inside(m, place["@id"])
        gone = [x for x in (stored(m, y["@id"]) for y in _all(m, "Monster") if y)
                if x and x.get("location") in inside and x.get("in_world_end") is not None]
        if not gone:
            continue  # never stocked: the DM left it empty
        last = max(int(x["in_world_end"]) for x in gone)
        if lo - last < RESTOCK_DAYS:
            continue
        rng = rng_for(seed, round_no, "restock", place["@id"])
        if rng.random() >= RESTOCK:
            continue
        lost = [x for x in gone if int(x["in_world_end"]) >= last - RESTOCK_DAYS]
        budget = int(sum(unit(world, x)["xp"] for x in lost) * RESTOCK_SHARE)
        kind = kind_of(m, place["@id"]) or "lair"
        k = KINDS[kind]
        rows = group(rng, pool(k["denizens"] + k.get("bosses", [])), max(budget, 25))
        if not rows:
            continue
        rooms = sorted(r for r in inside if r != place["@id"]) or [place["@id"]]
        day = lo + rng.randint(1, max(1, hi - lo))
        made = []
        for i, row in enumerate(rows):
            extra = {"challenge": str(row["cr"])} if row.get("cr") is not None else {}
            mon = b.entity("Monster", row["name"], uid=stable_uid("monster", place["@id"], row["ref"], day, i),
                           start=day, session=m.session, location=rng.choice(rooms), srd_ref=row["ref"],
                           count=row["count"], **extra)
            m.put(mon)
            made.append(mon)
        what = ", ".join(f"{r['count']} {r['name']}" if r["count"] > 1 else r["name"] for r in rows)
        rep = apply(WorldEventDraft(
            title=f"Something moves into {place.get('name')}",
            summary=f"{place.get('name')}, empty since day {last}, has new tenants: {what}.",
            event_type="world", day=day, target_ids=[x["@id"] for x in made], location_id=place["@id"]))
        hosts.append({"kind": "restocked", "lair": place["@id"], "name": place.get("name"), "day": day,
                      "monsters": [x["@id"] for x in made], "event": rep["event"]})


def live(m, trav, world, lo: int, hi: int, seed: Any, round_no: int, reports: list, apply, hosts: list) -> None:
    """The round's dungeons, after its fights: masterless lairs scatter, raiders raid, empty dungeons fill."""
    scatter(m, world, lo, hi, reports, apply, hosts)
    if trav is not None:
        raid(m, trav, world, lo, hi, seed, round_no, apply, hosts)
    restock(m, world, lo, hi, seed, round_no, apply, hosts)
