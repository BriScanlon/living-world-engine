"""Treasure and magic in the economy (docs/economy.md, the treasure phase). No model call; rolls from the seed.

- **Hoards come home.** An adventuring company that clears a lair (:mod:`simulation.quests`) brings back its coin,
  sized by the strongest monster's challenge (``dungeon.kinds.HOARD_COINS`` by tier). The land's holder takes
  ``TROVE`` of it (treasure-trove law); the rest is the company's faction's, and what the nearest town can pay for
  (its liquidity) is spent there: a ``sale`` Event tagged ``hoard``, which lifts the town like the party's sales.
- **Boom towns.** Coin from loot spent in a town lately (every ``sale`` Event within ``economy.LIQUIDITY_DAYS``) puts
  its shop prices up, by up to ``BOOM_MAX`` when it has taken all it can (:func:`boom`).
- **Magic.** A holder that shuns magic (``Faction.magic``) seizes the magic items found on its land; the party can sell
  magic there only on the black market (``economy.sell(black_market=True)``): a secret sale, no lift for the town, no
  toll, and a ``CAUGHT`` chance the holder hears of it.
- **Lairs.** Living monsters outside settlements (and not a province's wilds, ``AMBIENT``) weigh on the settlements within ``LAIR_KM``: their fortunes settle ``LAIR_WEIGH`` lower
  for each (at most ``LAIR_MAX``) until the lair is cleared (:func:`menace`); a caravan whose road passes within
  ``AMBUSH_KM`` of one is set on with an ``AMBUSH`` chance and loses its load (:func:`ambushed`).
"""
from __future__ import annotations

import json
from typing import Any

from llm.mock import rng_for

TROVE = 0.2           # the land's holder's share of a hoard found on it
BOOM_MAX = 0.25       # the most a town's prices rise from loot coin spent there lately
LAIR_KM = 25          # a living lair weighs on settlements this near...
LAIR_WEIGH = 5        # ...taking this off the fortunes they settle at
LAIR_MAX = 15         # however many there are
AMBUSH_KM = 10        # a caravan's road passing this near a lair...
AMBUSH = 0.3          # ...is set on with this chance (each lair)
CAUGHT = 0.25         # a black-market sale of magic where it's shunned comes to the holder's ears
HOARD_TAG = "hoard"
SETTLED = ("capital", "city", "town", "village", "hamlet")
AMBIENT = ("wilderness",)  # a province's wilds (the wizard's "Wilds of ..."): roaming beasts, not a lair to clear


def is_magic(item: dict[str, Any] | None) -> bool:
    """A magic item: so marked, with a rarity, or a catalogue magic item."""
    if not item:
        return False
    if "magic" in str(item.get("item_type") or "").lower() or item.get("rarity"):
        return True
    ref = item.get("srd_ref")
    if ref:
        from srd import catalogue
        return any(e["id"] == ref for e in catalogue.data().get("magic_items", []))
    return False


def attitude(w, place_id: str | None) -> str:
    """open / distrusted / shunned: the holder of a place (or its province) and its ``magic``."""
    if not place_id:
        return "open"
    from simulation.spies import _holder
    try:
        side = w.get(_holder(w, place_id))
    except Exception:  # noqa: BLE001 - no holder to be worked out is no rule against magic
        side = None
    a = ((side or {}).get("magic") or "open").lower()
    return a if a in ("open", "distrusted", "shunned") else "open"


def tier_of(world, mons: list[dict[str, Any]]) -> int:
    from simulation.strength import cr_number, unit
    cr = max([cr_number(unit(world, x).get("cr")) or 0 for x in mons] or [0])
    return 1 if cr <= 4 else 2 if cr <= 10 else 3 if cr <= 16 else 4


def hoard_gp(world, mons: list[dict[str, Any]], seed: Any, round_no: int, lair: str) -> int:
    from dungeon.kinds import HOARD_COINS
    from dungeon.stock import coins
    return coins(rng_for(seed, round_no, "hoard", lair), HOARD_COINS[tier_of(world, mons)])


def nearest_town(m, trav, place: str) -> str | None:
    """The settlement a place is in, else the nearest one."""
    from atlas.travel import haversine_km
    from simulation.economy import settlements
    here = m.settlement(place)
    if here and (m.cur(here) or {}).get("location_type") in ("capital", "city", "town", "village", "hamlet"):
        return here
    at = trav.coords(place)
    if not at:
        return None
    best = None
    for s in settlements(m, m.w.day or 0):
        c = trav.coords(s["@id"])
        if c:
            d = haversine_km(at, c)
            if best is None or (d, s["@id"]) < best:
                best = (d, s["@id"])
    return best[1] if best else None


def seized(world, lair: str, side: str | None, loot: list[dict[str, Any]]) -> tuple[str | None, set[str]]:
    """Magic items found on the land of a holder that shuns magic (not the finders' own side): its to take.
    Returns (that holder, the items' ids), or (None, empty)."""
    from simulation.spies import _holder
    if not loot or attitude(world, lair) != "shunned":
        return None, set()
    holder = _holder(world, lair)
    if not holder or holder == side or (world.get(holder) or {}).get("@type") != "Faction":
        return None, set()
    return holder, {i["@id"] for i in loot if is_magic(i)}


def bring_home(m, trav, world, c: dict[str, Any], lair: str, mons: list[dict[str, Any]], day: int, seed: Any,
               round_no: int, hosts: list) -> dict[str, Any] | None:
    """A cleared lair's coin: the holder's trove share, the rest to the company's faction, spent in the nearest
    town as far as it can pay (a ``sale`` Event tagged ``hoard``). The gold itself moves in ``economy.step``."""
    from graph import builders as b
    from simulation.economy import SALE_TAG, liquidity
    from simulation.spies import _holder
    from simulation.warfare import stored
    gp = hoard_gp(world, mons, seed, round_no, lair)
    if gp <= 0:
        return None
    holder = _holder(world, lair)
    hf = stored(m, holder) if holder else None
    side = c.get("faction")
    trove = round(gp * TROVE) if hf and hf["@type"] == "Faction" and not hf.get("is_party") and holder != side else 0
    town = nearest_town(m, trav, lair)
    spent = 0
    if town:
        place = stored(m, town) or {}
        spent = int(min(gp - trove, liquidity(world, {**place, "@id": town}, day)))
    out = {"kind": "hoard", "who": c["@id"], "name": c.get("name"), "faction": side, "lair": lair, "gp": gp,
           "trove": trove, "holder": holder if trove else None, "town": town, "spent": spent, "day": day}
    if spent > 0:
        name = (stored(m, town) or {}).get("name", town)
        ev = b.event(f"{c.get('name')} spend their spoils in {name}",
                     f"Back from {world.name(lair)}, {c.get('name')} spend {spent} gp of their spoils in {name}.",
                     day=day, event_type="sale", actors=[c["@id"]], location=town, session=m.session,
                     salt=(seed, round_no, lair))
        ev["tags"] = ["sale", HOARD_TAG, f"{SALE_TAG}{spent}"]
        m.put(ev)
        out["event"] = ev["@id"]
    hosts.append(out)
    return out


def boom(w, place: dict[str, Any], day: int) -> float:
    """How much a town's prices are up from loot coin spent there lately: 0 to ``BOOM_MAX``."""
    from simulation.economy import LIQUIDITY_GP, RATE, band, sold_lately
    cap = int(place.get("population") or 0) * LIQUIDITY_GP * RATE[band(place.get("prosperity"))]
    if cap <= 0:
        return 0.0
    return round(BOOM_MAX * min(1.0, sold_lately(w, place["@id"], day) / cap), 3)


def _lair_spots(m, trav, day: int) -> dict[str, tuple[float, float]]:
    from simulation.quests import lairs
    out = {}
    for lair in lairs(m, day):
        if (m.cur(lair) or {}).get("location_type") in AMBIENT:
            continue
        if (m.cur(m.settlement(lair)) or {}).get("location_type") in SETTLED:
            continue  # sewers, catacombs, a city's own vermin: the town's trouble, not the road's
        at = trav.coords(lair)
        if at:
            out[lair] = at
    return out


def menace(m, trav, day: int) -> dict[str, int]:
    """Settlement -> how far living lairs near it pull down the fortunes it settles at (negative)."""
    from atlas.travel import haversine_km
    from simulation.economy import settlements
    spots = _lair_spots(m, trav, day)
    if not spots:
        return {}
    out = {}
    for s in settlements(m, day):
        at = trav.coords(s["@id"])
        if not at:
            continue
        n = sum(1 for lair, p in spots.items() if m.settlement(lair) != s["@id"] and haversine_km(at, p) <= LAIR_KM)
        if n:
            out[s["@id"]] = -min(LAIR_MAX, n * LAIR_WEIGH)
    return out


def _near_road(route: list, at: tuple[float, float], km: float) -> bool:
    from atlas.travel import haversine_km
    pts = [tuple(p) for p in route]
    for a, z in zip(pts, pts[1:] or pts):
        steps = max(1, int(haversine_km(a, z) / (km / 2)))
        for i in range(steps + 1):
            t = i / steps
            if haversine_km((a[0] + (z[0] - a[0]) * t, a[1] + (z[1] - a[1]) * t), at) <= km:
                return True
    return len(pts) == 1 and haversine_km(pts[0], at) <= km


def ambushed(m, trav, j: dict[str, Any], day: int, seed: Any, round_no: int) -> str | None:
    """The lair whose monsters fell on a caravan leg, if any (seeded, ``AMBUSH`` a lair within ``AMBUSH_KM``)."""
    try:
        route = json.loads(j.get("route") or "[]")
    except ValueError:
        return None
    if not route:
        return None
    for lair, at in sorted(_lair_spots(m, trav, day).items()):
        if _near_road(route, at, AMBUSH_KM) and rng_for(seed, round_no, "ambush", j["@id"], lair).random() < AMBUSH:
            return lair
    return None
