"""The economy in a forecast (docs/economy.md): prosperity, taxes, upkeep, raw materials and caravans carrying them.

Each settlement (and each province, for its countryside) has a ``prosperity`` 0-100, missing meaning ``BASELINE``.
Fights at a place and a change of holder knock it down; it drifts back towards the baseline a little each day, and
caravans arriving push it up. Crossing into another band (ruined / poor / steady / thriving) is an event: locals see
it, it spreads as a rumour and the briefing lists it.

Whoever holds a place takes its taxes every day (population x ``TAX_GP_PER_HEAD_DAY`` x the band's rate x its
``tax_burden``'s rate), plus the faction's ``other_income`` (mines, tribute, tolls); companies cost their ``wage``
(default ``SOLDIER_GP_DAY``) a trooper a day (:func:`simulation.warfare.upkeep`). A heavy burden makes its places
settle below the baseline. Money is gold in ``Faction.treasury``; ``resources`` (0-100, what prompts and battles read)
is its :func:`means`, on a log scale, so a realm of millions counts for more without swamping everything. A treasury
never set is worked out from ``resources`` (:func:`treasury_of`).

A caravan (``company_kind`` caravan) with ``trade_with`` shuttles between its faction's seat and that place. Each
arrival pays its faction takings by the size of the two towns and lifts both; one caught on the road
(``warfare.intercepts``) is plundered: the takings go to the side that beat it. Caravans don't fight for musters.
A caravan with no ``trade_with`` finds its own market within ``TRADE_DAYS`` (not one held by an enemy) and comes home
between trips. Each leg carries a load (:func:`pick_cargo`): what its origin's province has plenty of and the other
end lacks, else metals or gems it doesn't make. A load keeps the place it reaches supplied for ``IMPORT_DAYS`` (scarce
counts as usual: shop prices, :func:`supplies`) and earns ``CARGO_MARGIN`` of its worth; a plundered load is the
raiders', and if the place was short of it, it runs short: an event and ``SHORT`` prosperity.
Mines and other workings (``atlas.resources.WORKINGS``) hit by a hostile action (``RAID_ACTIONS``) stop for
``resources.IDLE_DAYS``: the event is tagged ``raid`` (:func:`raids`). One held by someone else pays them its royalty.

Deterministic: rolls come from the forecast's seed. No model call.
"""
from __future__ import annotations

import math
import re
from typing import Any

from graph.world import active_at
from simulation import treasure
from simulation.models import WorldEventDraft
from simulation.warfare import _all, _locals, _set, companies, home_of, journey_at, march, stored

BASELINE = 60
BANDS = [(75, "thriving"), (45, "steady"), (20, "poor"), (0, "ruined")]  # lowest prosperity of each band
RATE = {"thriving": 1.4, "steady": 1.0, "poor": 0.6, "ruined": 0.2}    # share of a steady place's taxes
PRICES = {"thriving": -0.10, "steady": 0.0, "poor": 0.20, "ruined": 0.50}  # shop prices, more or less
SETTLEMENTS = ("capital", "city", "town", "village", "hamlet")
MEANS_DB = 20                # resources = 20 x log10(1 + gp / 100): 9,000 gp ~ 39, 100k ~ 60, 3M ~ 90
START_DAYS = 180             # a faction with neither treasury nor resources starts with this many days' income
# tax_burden: (share of the normal taxes, where its places' prosperity settles, from BASELINE)
BURDENS = {"light": (0.5, 5), "normal": (1.0, 0), "heavy": (1.5, -10), "war": (2.0, -25)}
TAX_GP_PER_HEAD_DAY = 0.003  # a steady place's yearly ~1 gp a head: one soldier (0.2 gp a day) per ~70 people
SOLDIER_GP_DAY = 0.2         # an untrained hireling's 2 sp (SRD)
RECOVER_PER_DAY = 1.0        # towards the baseline from below
FADE_PER_DAY = 0.25          # towards it from above (trade keeps a place thriving)
FOUGHT_OVER = 15             # a fight at the place
TAKEN = 20                   # it changed hands
TRADE = 2                    # each caravan arriving (and leaving)
CARAVAN_GP = 0.1             # takings a trip: this x sqrt(people at one end x the other), in gp
CARAVAN_MIN_GP, CARAVAN_MAX_GP = 20, 1000
TRADE_NOTE = "Trading to"
WITNESSES = 12               # locals told of a change of fortune (the rest hear the rumour)
LIQUIDITY_GP = 0.5           # what a place can pay for loot within LIQUIDITY_DAYS, a head
LIQUIDITY_DAYS = 30
SOLD = 5                     # prosperity a sale of loot brings (once per sale)


def band(prosperity: int | None) -> str:
    p = BASELINE if prosperity is None else prosperity
    return next(name for low, name in BANDS if p >= low)


def prosperity_of(doc: dict[str, Any] | None) -> int:
    p = (doc or {}).get("prosperity")
    return BASELINE if p is None else int(p)


def means(gp: float) -> int:
    """A treasury as ``Faction.resources`` (0-100), on a log scale."""
    return max(0, min(100, round(MEANS_DB * math.log10(1 + max(0.0, gp) / 100))))


def gp_of_means(r: float) -> int:
    return max(0, round(100 * (10 ** (max(0.0, r) / MEANS_DB) - 1)))


def treasury_of(f: dict[str, Any], income_day: float = 0.0) -> int:
    """A faction's gold: its ``treasury``, else what its ``resources`` stand for, else ``START_DAYS`` of income."""
    if f.get("treasury") is not None:
        return int(f["treasury"])
    if f.get("resources") is not None:
        return gp_of_means(int(f["resources"]))
    return round(START_DAYS * income_day)


def purse(gp: float) -> dict[str, int]:
    """The fields to write for a treasury of ``gp``."""
    gp = max(0, round(gp))
    return {"treasury": gp, "resources": means(gp)}


def shift_means(f: dict[str, Any], delta: float) -> dict[str, int]:
    """``resources`` moved by ``delta`` (a forecast's resource_changes, in its 0-100 terms) as a treasury: a point is
    the same share of any purse (about 12%)."""
    gp = treasury_of(f)
    exact = MEANS_DB * math.log10(1 + gp / 100)
    return purse(100 * (10 ** (max(0.0, exact + delta) / MEANS_DB) - 1))


def wage_of(c: dict[str, Any]) -> float:
    """What a company pays a trooper a day: its own ``wage``, else an untrained hireling's."""
    w = c.get("wage")
    return float(w) if w is not None else SOLDIER_GP_DAY


def burden_of(f: dict[str, Any] | None) -> str:
    b = (f or {}).get("tax_burden")
    return b if b in BURDENS else "normal"


def settlements(m, day: int) -> list[dict[str, Any]]:
    return [s for s in (stored(m, l["@id"]) for l in _all(m, "Location") if l) if s and active_at(s, day)
            and not s.get("parent") and s.get("location_type") in SETTLEMENTS]


def _holders(m, world, day: int) -> dict[str, str]:
    """Place -> the side that holds it (CONTROLS before OWNS), counting this round's changes."""
    from simulation.engine import side_of
    best: dict[str, tuple[int, str]] = {}
    for e in m._active("ControlEdge", day, lambda d: True):
        rank = 0 if e["kind"] == "CONTROLS" else 1
        if e["target_id"] not in best or rank < best[e["target_id"]][0]:
            best[e["target_id"]] = (rank, e["from_id"])
    return {t: side_of(world, f) for t, (_, f) in best.items()}


def holder_of(m, holders: dict[str, str], place: dict[str, Any]) -> str | None:
    """Who takes a place's taxes: its own holder, else its province's. Only factions (not the party) keep a purse."""
    side = holders.get(place["@id"]) or (holders.get(place["province"]) if place.get("province") else None)
    f = stored(m, side) if side else None
    return side if f and f["@type"] == "Faction" and not f.get("is_party") else None


# ------------------------------------------------------------------ caravans
def _ends(m, c: dict[str, Any]) -> tuple[str | None, str | None]:
    return home_of(m, c), c.get("trade_with") if m.exists(c.get("trade_with")) else None


def gp_between(pa: int, pb: int) -> float:
    """A caravan's takings for a trip between places of ``pa`` and ``pb`` people."""
    return min(CARAVAN_MAX_GP, max(CARAVAN_MIN_GP, CARAVAN_GP * math.sqrt(max(1, pa) * max(1, pb))))


def takings(m, a: str | None, b: str | None) -> float:
    pa, pb = (int((stored(m, m.settlement(x)) or {}).get("population") or 0) if x else 0 for x in (a, b))
    return gp_between(pa, pb)


def set_out(m, trav, lo: int, hosts: list, world=None) -> None:
    """Idle caravans leave for the other end of their trade, or a market of their own, or home (before the round's
    interceptions), carrying a load when ``world`` is given (its provinces' output; none without an atlas)."""
    sup = supplies(world, lo, _all(m, "JourneyEdge"), lambda i: stored(m, i)) if world is not None else {}
    for c in companies(m, lo):
        if c.get("company_kind") != "caravan" or not c.get("location") or journey_at(m, c["@id"], lo):
            continue
        home, other = _ends(m, c)
        here = m.settlement(c["location"])
        if not other and world is not None and home and here == m.settlement(home):
            other = market_for(m, trav, world, c, home, sup, lo)
        elif not other and home and here != m.settlement(home):
            other = here  # back from a market of its own: home next
        if not other:
            continue
        dest = home if here == m.settlement(other) else other
        if not dest or m.settlement(dest) == here:
            continue
        load = None
        if world is not None:
            a, z = (_province(lambda i: stored(m, i), x) for x in (here, dest))
            load = pick_cargo(sup.get(a), sup.get(z))
        march(m, trav, c["@id"], dest, lo, "foot", report=hosts,
              note=f"{TRADE_NOTE} {(stored(m, dest) or {}).get('name', dest)}"
                   + (f" with {load[0]} worth {load[1]} gp" if load else ""))


def trips(m, lo: int, hi: int, hosts: list, trav=None, seed: Any = None,
          round_no: int = 0) -> tuple[dict[str, float], dict[str, int]]:
    """Caravan legs that ended this round: arrived (takings to its faction, both ends lifted) or cut short by an
    interception (takings to whoever beat it). Returns (gp by faction, prosperity by place)."""
    gp: dict[str, float] = {}
    lift: dict[str, int] = {}
    beat = {h["loser"]: h for h in hosts if h.get("kind") == "intercept"}
    for j in _all(m, "JourneyEdge"):
        if not j or not str(j.get("note") or "").startswith(TRADE_NOTE):
            continue
        end = j.get("in_world_end")
        if end is None or not (lo < end <= hi):
            continue
        c = stored(m, j["who"]) or {}
        if c.get("company_kind") != "caravan":
            continue
        worth = takings(m, j.get("from_place"), j.get("to_place"))
        load = cargo_of(j.get("note"))
        if j.get("ended_by_event"):
            h = beat.get(c["@id"])
            winner = (stored(m, h["winner"]) or {}).get("faction") if h else None
            lost = worth + (load[1] if load else 0)  # the whole load is theirs
            if winner:
                gp[winner] = gp.get(winner, 0) + lost
            hosts.append({"kind": "plundered", "who": c["@id"], "name": c.get("name"), "by": winner,
                          "gp": round(lost), "day": end, "event": j["ended_by_event"], "to": j.get("to_place"),
                          **({"cargo": load[0], "load": load[1]} if load else {})})
            continue
        lair = treasure.ambushed(m, trav, j, end, seed, round_no) if trav is not None and seed is not None else None
        if lair:  # monsters on the road: the load and the takings are lost
            hosts.append({"kind": "plundered", "who": c["@id"], "name": c.get("name"), "by": None, "lair": lair,
                          "journey": j["@id"],
                          "gp": round(worth + (load[1] if load else 0)), "day": end, "event": None,
                          "to": j.get("to_place"), **({"cargo": load[0], "load": load[1]} if load else {})})
            continue
        if load:
            worth += CARGO_MARGIN * load[1]
        if c.get("faction"):
            gp[c["faction"]] = gp.get(c["faction"], 0) + worth
        for p in (j.get("from_place"), j.get("to_place")):
            s = m.settlement(p) if p else None
            if s:
                lift[s] = lift.get(s, 0) + TRADE
        hosts.append({"kind": "trade", "who": c["@id"], "name": c.get("name"), "to": j.get("to_place"),
                      "from": j.get("from_place"), "gp": round(worth), "day": end,
                      **({"cargo": load[0], "load": load[1]} if load else {})})
    return gp, lift


# ------------------------------------------------------------------ goods on the move (phase 2, step 2)
LOAD_GP = 600          # the most a caravan carries a leg, gp
LOAD_DAYS = 5          # ...and at most this many days of its origin's output of it
MIN_LOAD_GP = 20       # less isn't worth the trip
SURPLUS = 2.0          # a material goes where people have less than half as much of it a head
CARGO_MARGIN = 0.25    # its faction's profit on a load delivered (on top of the takings)
IMPORT_DAYS = 30       # a load keeps the province it reaches supplied this long (scarce counts as usual)
SHORT = 5              # prosperity a place loses when a load it was short of is plundered
TRADE_DAYS = 12        # a caravan with no set route trades at most this many days' walk from home
MARKETS = 6            # nearest settlements (as the crow flies) it weighs
LUXURIES = ("tin", "copper", "silver", "gold", "gems")  # sold for profit where they aren't made; dearest last
RAID_ACTIONS = ("seize", "sabotage", "attack", "steal")
RAID_TAG = "raid"
CARGO_RE = re.compile(r" with ([a-z]+) worth (\d+) gp$")


def cargo_of(note: str | None) -> tuple[str, int] | None:
    """A trade journey's load, from its note: ``"Trading to Hull with grain worth 600 gp"`` -> ("grain", 600)."""
    hit = CARGO_RE.search(str(note or ""))
    return (hit.group(1), int(hit.group(2))) if hit else None


def _province(get, place: str | None) -> str | None:
    seen = 0
    while place and seen < 8:
        d = get(place) or {}
        if d.get("@type") == "Province":
            return place
        if d.get("province"):
            return d["province"]
        place, seen = d.get("parent") or d.get("location"), seen + 1
    return None


def delivered(journeys, get, day: int) -> dict[str, set[str]]:
    """Province -> the materials caravans brought into it in the ``IMPORT_DAYS`` up to ``day`` (not plundered)."""
    out: dict[str, set[str]] = {}
    for j in journeys:
        if not j or j.get("@type") != "JourneyEdge" or j.get("ended_by_event") \
                or not str(j.get("note") or "").startswith(TRADE_NOTE):
            continue
        end, load = j.get("in_world_end"), cargo_of(j.get("note"))
        if load and end is not None and day - IMPORT_DAYS < end <= day:
            p = _province(get, j.get("to_place"))
            if p:
                out.setdefault(p, set()).add(load[0])
    return out


def people_of(w, province: dict[str, Any]) -> int:
    """A province's people, its countryside and towns together."""
    return int(province.get("population") or 0) + sum(
        int(l.get("population") or 0) for l in w.of_type("Location")
        if l.get("province") == province["@id"] and not l.get("parent") and l.get("location_type") in SETTLEMENTS)


def supplies(w, day: int | None = None, journeys=None, get=None) -> dict[str, dict[str, Any]]:
    """Each province's ``made`` (gp a day of each material) and ``supply`` (plentiful / usual / scarce, loads
    delivered lately counted) and ``imported``. Empty without an atlas."""
    from atlas.resources import supply
    day = w.day if day is None else day
    if day is None:
        day = w.max_day()
    provinces = w.of_type("Province")
    made = production(w, provinces, day)
    got = delivered(w.all.values() if journeys is None else journeys, get or w.get, day)
    return {p["@id"]: {"made": made[p["@id"]], "imported": sorted(got.get(p["@id"], ())), "people": people_of(w, p),
                       "supply": supply(made[p["@id"]], people_of(w, p), got.get(p["@id"], ()))}
            for p in provinces if made.get(p["@id"])}


def pick_cargo(origin: dict[str, Any] | None, dest: dict[str, Any] | None) -> tuple[str, int] | None:
    """What a leg carries from a province to another: something the origin isn't short of and makes ``SURPLUS``
    times as much of a head as the other, which hasn't plenty (scarce there first); else a metal or gems the other
    doesn't make. None with nothing worth the trip, or no atlas."""
    from atlas.resources import PER_THOUSAND
    if not origin or not dest:
        return None
    best: tuple[float, int, str] | None = None
    for k, gp in origin["made"].items():
        if k in PER_THOUSAND:
            here = gp / max(1, origin.get("people") or 1)
            there = dest["made"].get(k, 0) / max(1, dest.get("people") or 1)
            if origin["supply"].get(k) == "scarce" or dest["supply"].get(k) == "plentiful" or here < SURPLUS * there:
                continue
            score = 2.0 if dest["supply"].get(k) == "scarce" else 1.0
        elif k in LUXURIES:
            if dest["made"].get(k, 0) >= gp:
                continue
            score = 0.5 + 0.05 * LUXURIES.index(k)
        else:
            continue
        load = int(min(LOAD_GP, gp * LOAD_DAYS))
        if load >= MIN_LOAD_GP and (best is None or (score, load, k) > best):
            best = (score, load, k)
    return (best[2], best[1]) if best else None


def _hostile(world, a: str | None, b: str | None) -> bool:
    if not a or not b or a == b:
        return False
    return any(((world.relationship(x, y) or {}).get("trust_score") or 0) < 0 for x, y in ((a, b), (b, a)))


def market_for(m, trav, world, c: dict[str, Any], home: str, sup: dict[str, dict[str, Any]], day: int) -> str | None:
    """Where a caravan with no set route trades next: the settlement within ``TRADE_DAYS`` on foot, in another
    province and not held by an enemy of its faction, that pays best a day of the trip for the load it would carry
    there (and the takings)."""
    from atlas.travel import haversine_km
    get = lambda i: stored(m, i)  # noqa: E731
    me = trav.coords(home)
    prov = _province(get, home)
    if not me or not sup.get(prov):
        return None
    holders = _holders(m, world, day)
    near = []
    for s in settlements(m, day):
        p = _province(get, s["@id"])
        at = trav.coords(s["@id"]) if p and p != prov and p in sup else None
        if at and not _hostile(world, c.get("faction"), holders.get(s["@id"]) or holders.get(p)):
            near.append((haversine_km(me, at), s["@id"], p))
    best: tuple[float, str] | None = None
    for _, sid, p in sorted(near)[:MARKETS]:
        load = pick_cargo(sup[prov], sup[p])
        if not load:
            continue
        days = trav.days(home, sid, "foot")
        if not days or days > TRADE_DAYS:
            continue
        pay = (CARGO_MARGIN * load[1] + takings(m, home, sid)) / days
        if best is None or (pay, sid) > best:
            best = (pay, sid)
    return best[1] if best else None


def shortages(m, world, lo: int, hi: int, hosts: list, apply) -> dict[str, int]:
    """Loads plundered this round on their way to a place short of them: that place runs short (an event, and
    ``SHORT`` prosperity). Returns the prosperity changes."""
    from atlas.resources import LABEL, PER_THOUSAND
    lost = [h for h in hosts if h.get("kind") == "plundered" and h.get("cargo") in PER_THOUSAND and h.get("to")]
    if not lost:
        return {}
    sup = supplies(world, hi, _all(m, "JourneyEdge"), lambda i: stored(m, i))
    out: dict[str, int] = {}
    told: set[tuple[str, str]] = set()
    for h in lost:
        where = m.settlement(h["to"])
        p = _province(lambda i: stored(m, i), where)
        if not where or (sup.get(p) or {}).get("supply", {}).get(h["cargo"]) != "scarce" or (where, h["cargo"]) in told:
            continue
        told.add((where, h["cargo"]))
        out[where] = out.get(where, 0) - SHORT
        name = (stored(m, where) or {}).get("name", where)
        hosts.append({"kind": "shortage", "place": where, "name": name, "cargo": h["cargo"], "day": h["day"],
                      "caravan": h["who"]})
        apply(WorldEventDraft(
            title=f"{LABEL[h['cargo']]} runs short in {name}",
            summary=(f"The {h.get('name') or 'caravan'} bringing {h['cargo']} to {name} was plundered on the road; "
                     f"{h['cargo']} is scarce there and dear."),
            event_type="world", day=max(lo + 1, min(hi, h["day"])), location_id=where, target_ids=[where],
            visibility="public", witnesses=_locals(m, where, hi)[:WITNESSES]))
    return out


def raids(m, reports: list[dict[str, Any]]) -> list[str]:
    """Workings hit by a hostile action this round: their events are tagged ``raid`` (the working then stands idle
    for ``resources.IDLE_DAYS``, :func:`atlas.resources.workings`). Returns the workings' ids."""
    from atlas.resources import WORKINGS
    hit = []
    for r in reports:
        if r.get("action") not in RAID_ACTIONS:
            continue
        ev = m.cur(r.get("event"))
        if not ev:
            continue
        for t in [*(r.get("targets") or []), ev.get("location")]:
            d = stored(m, t) if t else None
            if d and d.get("@type") == "Location" and d.get("location_type") in WORKINGS and d.get("produces"):
                m.put({**ev, "tags": sorted(set(ev.get("tags") or []) | {RAID_TAG})})
                hit.append(t)
                break
    return hit


# ------------------------------------------------------------------ prosperity
def shocks(m, reports: list[dict[str, Any]]) -> dict[str, int]:
    """What the round's events did to places: fought over, or taken."""
    out: dict[str, int] = {}
    for r in reports:
        ev = m.cur(r.get("event")) or {}
        where = m.settlement(ev.get("location")) if ev.get("location") else None
        if where and r.get("event_type") == "conflict":
            out[where] = out.get(where, 0) - FOUGHT_OVER
        for cc in r.get("controls") or []:
            t = cc.get("target_id") or ""
            if t.startswith(("Location/", "Province/")):
                k = m.settlement(t) if t.startswith("Location/") else t
                out[k] = out.get(k, 0) - TAKEN
    return out


def drift(p: int, days: int, target: int = BASELINE) -> int:
    """Towards ``target`` (the baseline, moved by the holder's tax burden): up quickly, down slowly."""
    if p < target:
        return min(target, p + math.floor(RECOVER_PER_DAY * days))
    if p > target:
        return max(target, p - math.floor(FADE_PER_DAY * days))
    return p


def fortunes(m, world, lo: int, hi: int, delta: dict[str, int], apply, hosts: list,
             menace: dict[str, int] | None = None) -> None:
    """Move each place's prosperity (drift, then the round's shocks and trade); a change of band is an event.
    ``menace``: how far living lairs nearby pull down what a place settles at (``treasure.menace``)."""
    menace = menace or {}
    places = {d["@id"]: d for d in settlements(m, hi)}
    places.update({p["@id"]: stored(m, p["@id"]) for p in _all(m, "Province") if p and stored(m, p["@id"])})
    holders = _holders(m, world, hi)
    target = {}
    for i, d in places.items():
        side = holder_of(m, holders, d)
        target[i] = BASELINE + BURDENS[burden_of(stored(m, side) if side else None)][1] + menace.get(i, 0)
    for pid in sorted(set(delta) | {i for i, d in places.items()
                                    if d.get("prosperity") is not None or target[i] != BASELINE}):
        d = places.get(pid)
        if not d:
            continue
        old = prosperity_of(d)
        new = max(0, min(100, drift(old, hi - lo, target[pid]) + delta.get(pid, 0)))
        if new == old:
            continue
        _set(m, d, prosperity=new)
        was, now = band(old), band(new)
        hosts.append({"kind": "prosperity", "place": pid, "name": d.get("name"), "before": old, "after": new,
                      "band_before": was, "band_after": now})
        if was != now:
            better = new > old
            draft = WorldEventDraft(
                title=f"{d.get('name')} {'prospers' if better else 'falls on hard times'}: now {now}",
                summary=(f"Trade and coin {'return to' if better else 'drain from'} {d.get('name')}; "
                         f"it is {now} now, {was} before."),
                event_type="world", day=hi, location_id=pid if pid.startswith("Location/") else None,
                target_ids=[pid], visibility="public",
                witnesses=_locals(m, pid, hi)[:WITNESSES] if pid.startswith("Location/") else [])
            apply(draft)


# ------------------------------------------------------------------ raw materials (atlas.resources)
def production(w, provinces: list[dict[str, Any]] | None = None, day: int | None = None) -> dict[str, dict[str, float]]:
    """Each province's output a day, gp of each material: its land's yields as worked by its people at its
    fortunes' rate, plus the places marked as workings in it (not those idle after a raid on ``day``, default the
    view's). Empty without an atlas (or if it can't be read)."""
    from atlas import resources
    try:
        table = resources.of_atlas(resources.atlas_dir_of(w))
    except Exception:  # noqa: BLE001 - a world whose atlas is missing or broken still runs, without production
        table = {}
    marked = resources.workings(w, day)
    out: dict[str, dict[str, float]] = {}
    for p in provinces if provinces is not None else w.of_type("Province"):
        rate = RATE[band(p.get("prosperity"))]
        made = resources.output(table.get(p["@id"].split("/", 1)[1]), int(p.get("population") or 0), rate)
        for k, gp in marked.get(p["@id"], {}).items():
            made[k] = round(made.get(k, 0) + gp * rate, 1)
        if made:
            out[p["@id"]] = made
    return out


def output_of(w, province: dict[str, Any]) -> dict[str, Any]:
    """A province's card: what it makes a day, the holder's royalty, its deposits and what it's known for."""
    from atlas import resources
    made = production(w, [province]).get(province["@id"], {})
    try:
        rec = resources.of_atlas(resources.atlas_dir_of(w)).get(province["@id"].split("/", 1)[1]) or {}
    except Exception:  # noqa: BLE001
        rec = {}
    return {"made": made, "gp_day": round(sum(made.values()), 1), "royalty_gp_day": round(resources.royalty(made), 1),
            "deposits": rec.get("deposits") or {}, "known_for": resources.known_for(made)}


def royalties(m, world, lo: int, hi: int) -> dict[str, float]:
    """Gold each faction takes this round as its share of its provinces' output (metals a fifth). A working held by
    someone other than its province's holder (seized, say) pays its share to them."""
    from atlas.resources import ROYALTY, WORKING_GP, royalty, workings_in
    holders = _holders(m, world, hi)
    days = max(1, hi - lo)
    provinces = [s for s in (stored(m, p["@id"]) for p in _all(m, "Province") if p) if s and active_at(s, hi)]
    out: dict[str, float] = {}
    for pid, made in production(world, provinces, hi).items():
        prov = stored(m, pid)
        side = holder_of(m, holders, prov)
        if side:
            out[side] = out.get(side, 0) + royalty(made) * days
        for wk in workings_in(world, pid, hi):
            own = holders.get(wk["@id"])
            f = stored(m, own) if own else None
            if not f or own == side or f["@type"] != "Faction" or f.get("is_party"):
                continue
            share = WORKING_GP * RATE[band(prov.get("prosperity"))] * ROYALTY.get(wk["produces"], 0) * days
            out[own] = out.get(own, 0) + share
            if side:
                out[side] = out.get(side, 0) - share
    return out


# ------------------------------------------------------------------ taxes
def taxes(m, world, lo: int, hi: int) -> dict[str, float]:
    """Gold each faction takes this round from the places it holds (towns, and provinces for their countryside)."""
    holders = _holders(m, world, hi)
    days = max(1, hi - lo)
    out: dict[str, float] = {}
    places = settlements(m, hi) + [s for s in (stored(m, p["@id"]) for p in _all(m, "Province") if p)
                                   if s and active_at(s, hi)]
    for p in places:
        people = int(p.get("population") or 0)
        side = holder_of(m, holders, p) if people else None
        if side:
            rate = BURDENS[burden_of(stored(m, side))][0]
            out[side] = out.get(side, 0) + people * TAX_GP_PER_HEAD_DAY * RATE[band(p.get("prosperity"))] * rate * days
    return out


def step(m, trav, world, lo: int, hi: int, seed: Any, round_no: int, reports: list, apply, hosts: list) -> None:
    """The round's economy, after its fights: caravan trips, fortunes, then taxes and royalties in, upkeep out."""
    from simulation import warfare
    for wk in raids(m, reports):
        hosts.append({"kind": "raid", "place": wk, "name": (stored(m, wk) or {}).get("name"), "day": hi})
    trade_gp, lift = trips(m, lo, hi, hosts, trav, seed, round_no)
    for h in hosts:
        if h.get("kind") == "plundered" and h.get("lair") and lo < h["day"] <= hi:
            to = (stored(m, h["to"]) or {}).get("name", "the road") if h.get("to") else "the road"
            rep = apply(WorldEventDraft(
                title=f"Monsters fall on {h.get('name') or 'a caravan'}",
                summary=f"Creatures out of {world.name(h['lair'])} fell on {h.get('name') or 'a caravan'} on its way "
                        f"to {to}" + (f" and the {h['cargo']} it carried was lost." if h.get("cargo") else "."),
                event_type="conflict", day=h["day"], actor_ids=[h["who"]], location_id=h["lair"], visibility="public",
                witnesses=[x for x in [(stored(m, h["who"]) or {}).get("faction")] if x]))
            h["event"] = rep["event"]
            j = m.cur(h["journey"])
            if j:  # the load never got there (``delivered`` leaves it out; the briefing shows it lost)
                m.put({**j, "ended_by_event": rep["event"]})
    delta = shocks(m, reports)
    spent = {}
    for h in hosts:
        if h.get("kind") == "hoard" and h.get("spent") and h.get("town"):
            spent[h["town"]] = spent.get(h["town"], 0) + SOLD  # coin from a hoard spent there
    for part in (lift, shortages(m, world, lo, hi, hosts, apply), spent):
        for k, v in part.items():
            delta[k] = delta.get(k, 0) + v
    fortunes(m, world, lo, hi, delta, apply, hosts, treasure.menace(m, trav, hi) if trav is not None else None)
    income = taxes(m, world, lo, hi)
    hoards = [(h["faction"], h["gp"] - h["trove"]) for h in hosts if h.get("kind") == "hoard" and h.get("faction")] \
        + [(h["holder"], h["trove"]) for h in hosts if h.get("kind") == "hoard" and h.get("holder")]
    for f, gp in list(trade_gp.items()) + list(royalties(m, world, lo, hi).items()) + hoards:
        income[f] = income.get(f, 0) + gp
    for f in _all(m, "Faction"):
        s = stored(m, f["@id"]) if f else None
        if s and active_at(s, hi) and (s.get("other_income") or 0) > 0:
            income[s["@id"]] = income.get(s["@id"], 0) + int(s["other_income"]) * max(1, hi - lo)
    warfare.upkeep(m, world, lo, hi, hosts, income=income, seed=seed, round_no=round_no)


# ------------------------------------------------------------------ for the DM: who earns what, a day
def ledger(w) -> dict[str, Any]:
    """The economy as it stands in a ``WorldView`` (the DM's Codex, faction cards, the fortunes map): each
    settlement's and province's fortunes and taxes a day, and each faction's purse, income, wages and how long it
    lasts. The same rules as a forecast round (``taxes``, ``warfare.upkeep``); caravans' takings aren't counted,
    since they come by the trip. Provinces carry their ``output`` (atlas.resources) and the royalty their holder takes."""
    from simulation.engine import side_of
    best: dict[str, tuple[int, str]] = {}
    for e in w.of_type("ControlEdge"):
        rank = 0 if e["kind"] == "CONTROLS" else 1
        if e["target_id"] not in best or rank < best[e["target_id"]][0]:
            best[e["target_id"]] = (rank, e["from_id"])
    holders = {t: side_of(w, f) for t, (_, f) in best.items()}

    def purse_holder(p: dict[str, Any]) -> str | None:
        side = holders.get(p["@id"]) or (holders.get(p["province"]) if p.get("province") else None)
        f = w.get(side) if side else None
        return side if f and f["@type"] == "Faction" and not f.get("is_party") else None

    def burden(side: str | None) -> str:
        return burden_of(w.get(side) if side else None)

    places: dict[str, dict[str, Any]] = {}
    income: dict[str, float] = {}
    spots = [l for l in w.of_type("Location") if not l.get("parent") and l.get("location_type") in SETTLEMENTS]
    for p in spots + list(w.of_type("Province")):
        people = int(p.get("population") or 0)
        b = band(p.get("prosperity"))
        side = purse_holder(p)
        tax = people * TAX_GP_PER_HEAD_DAY * RATE[b] * BURDENS[burden(side)][0] if side else 0.0
        if side:
            income[side] = income.get(side, 0.0) + tax
        places[p["@id"]] = {"prosperity": prosperity_of(p), "band": b, "prices": PRICES[b],
                            "tax_gp_day": round(tax, 1), "holder": side,
                            "settles_at": BASELINE + BURDENS[burden(side)][1]}
    from atlas.resources import known_for, royalty
    made_in = production(w)
    royal: dict[str, float] = {}
    goods: dict[str, dict[str, float]] = {}
    for pid, made in made_in.items():
        side = places.get(pid, {}).get("holder")
        r = royalty(made)
        places.setdefault(pid, {})["output"] = made
        places[pid]["output_gp_day"] = round(sum(made.values()), 1)
        places[pid]["royalty_gp_day"] = round(r, 1)
        places[pid]["known_for"] = known_for(made)
        if side:
            royal[side] = royal.get(side, 0.0) + r
            g = goods.setdefault(side, {})
            for k, v in made.items():
                g[k] = round(g.get(k, 0) + v, 1)
    troops: dict[str, int] = {}
    wages: dict[str, float] = {}
    caravans: dict[str, int] = {}
    for c in w.of_type("Company"):
        f = c.get("faction")
        if not f or not (c.get("troops") or 0):
            continue
        if c.get("company_kind") == "caravan":
            caravans[f] = caravans.get(f, 0) + 1
        else:
            troops[f] = troops.get(f, 0) + int(c["troops"])
            wages[f] = wages.get(f, 0.0) + int(c["troops"]) * wage_of(c)
    factions: dict[str, dict[str, Any]] = {}
    for f in w.of_type("Faction"):
        if f.get("is_party"):
            continue
        me = f["@id"]
        taxes_ = income.get(me, 0.0)
        other = int(f.get("other_income") or 0)
        roy = royal.get(me, 0.0)
        inc, pay = taxes_ + roy + other, wages.get(me, 0.0)
        gp = treasury_of(f, inc)
        net = inc - pay
        factions[me] = {"treasury_gp": gp, "means": means(gp), "set": f.get("treasury") is not None,
                        "burden": burden_of(f), "taxes_gp_day": round(taxes_, 1), "other_gp_day": other,
                        "royalties_gp_day": round(roy, 1), "output": goods.get(me, {}),
                        "income_gp_day": round(inc, 1), "wages_gp_day": round(pay, 1), "net_gp_day": round(net, 1),
                        "troops": troops.get(me, 0), "caravans": caravans.get(me, 0),
                        "taxed_places": sum(1 for v in places.values() if v.get("holder") == me),
                        "days_left": int(gp / -net) if net < 0 else None}
    return {"places": places, "factions": factions}


# ------------------------------------------------------------------ the party sells loot
SALE_TAG = "gp:"  # a sale Event's tags carry what was paid: ["sale", "gp:450"]


def paid(e: dict[str, Any]) -> float:
    return sum(float(t[len(SALE_TAG):]) for t in e.get("tags") or [] if t.startswith(SALE_TAG))


def sold_lately(w, place: str, day: int) -> float:
    return sum(paid(e) for e in w.of_type("Event") if e.get("event_type") == "sale" and e.get("location") == place
               and day - LIQUIDITY_DAYS < (e.get("in_world_start") or 0) <= day)


def liquidity(w, place: dict[str, Any], day: int) -> float:
    """Gold a place can still pay for loot: LIQUIDITY_GP a head (by its fortunes) less what it paid lately."""
    people = int(place.get("population") or 0)
    return max(0.0, people * LIQUIDITY_GP * RATE[band(place.get("prosperity"))] - sold_lately(w, place["@id"], day))


TOLL = 0.10  # the holder's cut of a sale, in its treasury


def sell(store, place_id: str, gp: int, what: str = "", branch: str = "main", day: int | None = None,
         magic: bool = False, black_market: bool = False) -> dict[str, Any]:
    """The party sells loot for ``gp`` in a settlement: refused past what the place can pay lately (``liquidity``);
    else an Event (tags carry the gold), the place's prosperity up ``SOLD``, the holder's toll in its treasury.
    ``magic`` where the holder shuns magic is refused unless ``black_market``: then a secret sale, no lift, no toll,
    and a ``treasure.CAUGHT`` chance the holder hears of it (it then KNOWS the event)."""
    import uuid
    from graph import builders as b
    from graph.world import WorldView
    docs = store.all_documents(branch)
    day = day if day is not None else WorldView(docs).max_day()
    w = WorldView(docs, day)
    place = w.get(place_id)
    if not place or place["@type"] != "Location" or place.get("parent") or place.get("location_type") not in SETTLEMENTS:
        raise ValueError("Loot is sold in a settlement: a village, a town or a city")
    if gp <= 0:
        raise ValueError("Sell for some gold")
    stance = treasure.attitude(w, place_id) if magic else "open"
    if stance == "shunned" and not black_market:
        raise ValueError(f"Magic can't be sold openly in {place['name']}: its holder shuns magic. "
                         f"Try the black market, or another realm")
    can = liquidity(w, place, day)
    if gp > can:
        raise ValueError(f"Nobody in {place['name']} can pay {gp} gp just now: {int(can)} gp at most "
                         f"(it is {band(place.get('prosperity'))}, and paid out {int(sold_lately(w, place_id, day))} gp "
                         f"in the last {LIQUIDITY_DAYS} days)")
    hidden = magic and black_market and stance == "shunned"
    party = w.party
    title = (f"{party['name'] if party else 'The party'} sells {what or 'loot'} in {place['name']}"
             + (" on the black market" if hidden else ""))
    salt = uuid.uuid4().hex
    ev = b.event(title, f"{title} for {gp} gp.", day=day, event_type="sale",
                 actors=[party["@id"]] if party else [], location=place_id, session="dm/economy",
                 salt=salt, visibility="secret" if hidden else "public")
    ev["tags"] = ["sale", f"{SALE_TAG}{gp}"] + (["magic"] if magic else []) + (["black market"] if hidden else [])
    out = [ev]
    if hidden:
        from llm.mock import rng_for
        from simulation.spies import _holder
        holder = _holder(w, place_id)
        caught = bool(holder) and rng_for(salt, 0, "caught").random() < treasure.CAUGHT
        if caught:
            out.append(b.knows(holder, ev["@id"], start=day, session="dm/economy", note="a black-market sale found out"))
        store.upsert(out, branch, f"[dm] {title} for {gp} gp")
        return {"event": ev["@id"], "day": day, "gp": gp, "prosperity": None, "toll": None,
                "left": int(can - gp), "black_market": True, "caught": caught,
                "caught_by": holder if caught else None}
    saved = dict(w.saved(place_id))
    before = prosperity_of(saved)
    saved["prosperity"] = min(100, before + SOLD)
    out.append(saved)
    holder = w.controller_of(place_id) or (w.controller_of(place["province"]) if place.get("province") else None)
    from simulation.engine import side_of
    side = side_of(w, holder) if holder else None
    toll = round(gp * TOLL)
    f = w.saved(side) if side else None
    if f and f["@type"] == "Faction" and not f.get("is_party") and toll:
        out.append({**f, **purse(treasury_of(f) + toll)})
    store.upsert(out, branch, f"[dm] {title} for {gp} gp")
    return {"event": ev["@id"], "day": day, "gp": gp, "prosperity": {"before": before, "after": saved["prosperity"]},
            "toll": {"faction": side, "gp": toll} if toll and f else None, "left": int(can - gp),
            "attitude": stance if magic else None}
