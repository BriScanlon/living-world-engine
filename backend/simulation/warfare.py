"""Companies in a forecast: armies march to the fights their faction picks, clash with enemies they meet on the road,
lose men in battle, cost their faction upkeep (unpaid, they desert), grow when their faction recruits, and are seen by
the towns they pass. Everything here is deterministic (no model call): the arbiter decides *what* happens, this
decides which company goes, when it arrives, and what it costs.

Works on a round's :class:`~simulation.mutations.Mutator` (its pending docs over the world as of the round's end), with
the round's ``travel.for_world`` network.
"""
from __future__ import annotations

import math
from typing import Any

from graph import builders as b
from graph.companies import members as _members_view, on_road
from graph.world import active_at
from simulation.models import WorldEventDraft

FIGHTERS = ("army", "warband", "adventurers")   # kinds that answer a faction's call to arms
INTERCEPT_KM = 15        # two hostile companies this close on the same day meet
STEPS = 4                # looked for this many times a day
HOSTILE_TRUST = -30      # factions this far apart (either way) fight when they meet
LOSS = {"won": 0.10, "lost": 0.30}  # share of troops lost in a battle
DESERT = 0.15            # share that deserts when a faction can't pay
RECRUIT = 0.20           # share a recruiting faction adds (at least RECRUIT_MIN)
RECRUIT_MIN = 10
SIGHT_KM = 25            # towns this near the road see a company pass
SIGHT_PLACES = ("capital", "city", "town", "village", "fort", "castle", "keep")
HOSTILE_ACTIONS = ("seize", "attack", "sabotage", "steal")


# ------------------------------------------------------------------ state through the mutator
def _all(m, doc_type: str) -> list[dict[str, Any]]:
    ids = {i for i, d in m.w.all.items() if d["@type"] == doc_type} | {i for i, d in m.pending.items() if d["@type"] == doc_type}
    return [m.cur(i) for i in sorted(ids)]


def stored(m, doc_id: str) -> dict[str, Any] | None:
    """The doc as stored (pending first): never a day's view of it."""
    return m.pending.get(doc_id) or m.w.saved(doc_id)


def journey_at(m, who: str, day: float) -> dict[str, Any] | None:
    return next((j for j in _all(m, "JourneyEdge") if j["who"] == who and active_at(j, day)), None)


def companies(m, day: int, faction: str | None = None) -> list[dict[str, Any]]:
    out = []
    for c in _all(m, "Company"):
        s = stored(m, c["@id"]) or c
        if active_at(s, day) and (faction is None or s.get("faction") == faction):
            out.append(s)
    return out


def position(m, trav, who: str, day: float) -> tuple[float, float] | None:
    j = journey_at(m, who, day)
    if j:
        r = on_road(j, day)
        return r["lon"], r["lat"]
    s = stored(m, who) or {}
    return trav.coords(s["location"]) if s.get("location") else None


def _set(m, doc: dict[str, Any], **fields) -> dict[str, Any]:
    new = {**doc, **fields}
    new.pop("on_road", None)
    m.put(new)
    return new


# ------------------------------------------------------------------ marching
def march(m, trav, who: str, dest: str, day: int, pace: str = "army", evt: str | None = None,
          note: str | None = None, report: list | None = None) -> dict[str, Any] | None:
    """Send ``who`` (and its people in the same settlement) to ``dest`` from ``day``. None if it's already there."""
    from atlas.travel import route
    from graph.presence import plan_move, stays_of
    me = stored(m, who)
    if not me or not m.exists(dest):
        return None
    j = journey_at(m, who, day)
    origin = None if j else me.get("location")
    if not j and origin and m.settlement(origin) == m.settlement(dest):
        return None
    start = (lambda r: (r["lon"], r["lat"]))(on_road(j, day)) if j else (trav.coords(origin) if origin else None)
    end = trav.coords(dest)
    if not start or not end:
        return None
    r = route(start, end, trav.net, trav.land, trav.ground)
    days = max(1, math.ceil(r.days(pace) - 1e-9))
    band = [who] + [c["@id"] for c in _all(m, "Character") if c and active_at(c, day) and c.get("company") == who
                    and ((j and journey_at(m, c["@id"], day)) or (origin and (stored(m, c["@id"]) or {}).get("location")
                         and m.settlement(stored(m, c["@id"])["location"]) == m.settlement(origin)))]
    stays = {i: d for i, d in {**{k: v for k, v in m.w.all.items() if v["@type"] == "PresenceEdge"},
                                **{k: v for k, v in m.pending.items() if v["@type"] == "PresenceEdge"}}.items()}
    for x in band:
        s = stored(m, x)
        cur = journey_at(m, x, day)
        if cur:
            m.put(b.end(cur, day, by_event=evt))
            _set(m, s, location=dest)
        else:
            edges, doc = plan_move(s, stays_of(stays, x), dest, day, by_event=evt, session=m.session)
            for e in edges + ([doc] if doc else []):
                m.put(e)
        jr = b.journey(x, dest, r.path, start=day, end=day + days, pace=pace, km=r.km, from_place=origin,
                       session=m.session, note=note)
        if evt:
            jr["source_event"] = evt
        m.put(jr)
    out = {"who": who, "name": me["name"], "to": dest, "set_out": day, "arrives": day + days, "days": days,
           "km": round(r.km), "pace": pace}
    seen(m, trav, who, r.path, day, days)
    if report is not None:
        report.append({"kind": "march", **out})
    return out


def seen(m, trav, who: str, path: list, day: int, days: int) -> None:
    """Towns near the road see the company go by: their people and holders know of it from the day it passes."""
    from atlas.travel import haversine_km
    if len(path) < 2:
        return
    places = [l for l in _all(m, "Location") if l and active_at(l, day) and not l.get("parent")
              and l.get("location_type") in SIGHT_PLACES]
    step = max(1, len(path) // 200)
    pts = path[::step] + [path[-1]]
    for p in places:
        xy = trav.coords(p["@id"])
        if not xy:
            continue
        near = min(range(len(pts)), key=lambda i: haversine_km(tuple(pts[i]), xy))
        if haversine_km(tuple(pts[near]), xy) > SIGHT_KM:
            continue
        when = day + int(days * near / max(1, len(pts) - 1))
        side = (stored(m, who) or {}).get("faction")
        for agent in _locals(m, p["@id"], when):
            if agent not in (who, side) and not (side and (stored(m, agent) or {}).get("faction") == side):
                m.learn(agent, who, when, None)  # its own side knew already


def _locals(m, place: str, day: int) -> list[str]:
    here = {place} | {l["@id"] for l in _all(m, "Location") if l and l.get("parent") == place}
    out = [c["@id"] for c in _all(m, "Character") if c and active_at(c, day) and (stored(m, c["@id"]) or {}).get("location") in here]
    out += [f["@id"] for f in _all(m, "Faction") if f and active_at(f, day) and f.get("headquarters") in here]
    out += [e["from_id"] for e in _all(m, "ControlEdge") if e and active_at(e, day) and e["target_id"] in here]
    return sorted(set(out))


def home_of(m, company: dict[str, Any]) -> str | None:
    fac = stored(m, company.get("faction")) if company.get("faction") else None
    return (fac or {}).get("headquarters")


# ------------------------------------------------------------------ the round's steps
def send_armies(m, trav, world, drafts, journeys: dict[int, dict], lo: int, action_of: dict[str, str | None],
                report: list) -> None:
    """A faction marching on a far place sends its nearest idle fighting company: it sets out at the round's start
    and the event waits for it to arrive. A company already there joins in."""
    busy: set[str] = set()
    for i, d in enumerate(drafts):
        if d.event_type in ("goal_progress", "goal_achieved") or not d.actor_ids \
                or (world.get(d.actor_ids[0]) or {}).get("@type") != "Faction":
            continue  # off-screen goal ticks call up no army
        fac = d.actor_ids[0]
        action = next((action_of[a] for a in [*d.from_intents, fac] if a in action_of), None)
        if action not in HOSTILE_ACTIONS and (journeys.get(i) or {}).get("pace") != "army":
            continue
        dest = d.location_id if m.exists(d.location_id) else next((t for t in d.target_ids if m.exists(t)
                                                                    and t.startswith("Location/")), None)
        if not dest:
            continue
        idle = [c for c in companies(m, lo, fac) if c.get("company_kind") in FIGHTERS and (c.get("troops") or 0) > 0
                and c["@id"] not in busy and not journey_at(m, c["@id"], lo) and c.get("location")]
        if not idle:
            continue
        there = [c for c in idle if m.settlement(c["location"]) == m.settlement(dest)]
        pick = there[0] if there else min(idle, key=lambda c: (trav.days(c["@id"], dest, "army"), c["@id"]))
        busy.add(pick["@id"])
        if not there:
            went = march(m, trav, pick["@id"], dest, lo, "army", note=f"Marching on {world.name(dest)}", report=report)
            if not went:
                continue
            if went["arrives"] > d.day:
                d.day = went["arrives"]
                journeys[i] = {"days": went["days"], "pace": "army", "company": pick["@id"]}
        if pick["@id"] not in d.actor_ids:
            d.actor_ids.append(pick["@id"])


def _troops(m, c: str) -> int:
    return int((stored(m, c) or {}).get("troops") or 0)


def lose(m, c: str, share: float, day: int, evt: str | None, why: str, report: list) -> int:
    s = stored(m, c)
    t = int(s.get("troops") or 0)
    if t <= 0:
        return 0
    lost = max(1, round(t * share))
    _set(m, s, troops=t - lost)
    report.append({"kind": why, "who": c, "name": s["name"], "lost": lost, "left": t - lost, "day": day, "event": evt})
    return lost


def battle(m, trav, world, draft: WorldEventDraft, rep: dict[str, Any], action: str | None, report: list) -> None:
    """After a fight at a place: both sides' companies there lose men, the loser's march home."""
    from simulation.engine import side_of
    if not draft.actor_ids or (draft.event_type != "conflict" and action not in HOSTILE_ACTIONS):
        return
    where = draft.location_id if m.exists(draft.location_id) else next((t for t in draft.target_ids
                                                                         if t.startswith("Location/") and m.exists(t)), None)
    att = side_of(world, draft.actor_ids[0])
    day = draft.day
    attackers = [a for a in draft.actor_ids if a.startswith("Company/") and m.exists(a)]
    # the side attacked: whoever was targeted, and whoever holds the place
    sides = {side_of(world, t) for t in draft.target_ids} | {side_of(world, world.controller_of(where)) if where else None}
    sides -= {None, att}
    defenders = [c["@id"] for c in companies(m, day) if where and c.get("location")
                 and m.settlement(c["location"]) == m.settlement(where) and not journey_at(m, c["@id"], day)
                 and c.get("faction") in sides and c["@id"] not in attackers and c.get("company_kind") != "spies"
                 and (c.get("troops") or 0) > 0]
    if not attackers and not defenders:
        return
    won = any(side_of(world, cc.new_controller_id) == att for cc in draft.control_changes if cc.new_controller_id)
    if not defenders and not won:
        won = False  # beaten by the place's people
    for c in attackers:
        lose(m, c, LOSS["won" if won else "lost"], day, rep["event"], "battle", report)
    for c in defenders:
        lose(m, c, LOSS["lost" if won else "won"], day, rep["event"], "battle", report)
    for c in (defenders if won else attackers):
        home = home_of(m, stored(m, c))
        if home:
            march(m, trav, c, home, day, "army", evt=rep["event"], note="Routed", report=report)


def hostile(world, f1: str | None, f2: str | None) -> bool:
    if not f1 or not f2 or f1 == f2:
        return False
    return any(e["trust_score"] <= HOSTILE_TRUST for e in world.of_type("RelationshipEdge")
               if (e["from_id"], e["to_id"]) in ((f1, f2), (f2, f1)))


def intercepts(m, trav, world, lo: int, hi: int, apply, report: list) -> None:
    """Hostile companies that come within INTERCEPT_KM of each other on a day of the round, one of them on the road,
    fight there: the stronger wins (strength from troops and named members), the loser is routed home."""
    from atlas.travel import haversine_km
    from simulation.strength import force, unit
    fought: set[str] = set()
    for step in range(lo * STEPS + 1, hi * STEPS + 1):  # a few times a day: closing at speed, they'd pass between days
        t = step / STEPS
        day = math.floor(t)
        cs = [c for c in companies(m, day) if (c.get("troops") or 0) > 0 and c["@id"] not in fought
              and c.get("company_kind") != "spies"]  # spies slip past
        moving = {c["@id"] for c in cs if journey_at(m, c["@id"], t)}
        if not moving:
            continue
        pos = {c["@id"]: position(m, trav, c["@id"], t) for c in cs}
        for i, a in enumerate(cs):
            for c in cs[i + 1:]:
                if a["@id"] in fought or c["@id"] in fought or not ({a["@id"], c["@id"]} & moving):
                    continue
                if not hostile(world, a.get("faction"), c.get("faction")):
                    continue
                pa, pc = pos[a["@id"]], pos[c["@id"]]
                if not pa or not pc or haversine_km(pa, pc) > INTERCEPT_KM:
                    continue
                strength = {x["@id"]: force([unit(world, x)] + [
                    unit(world, p) for p in _members_view(world, x["@id"])])["strength"] for x in (a, c)}
                win, lost = sorted((a, c), key=lambda x: (-strength[x["@id"]], x["@id"]))
                where = (stored(m, win["@id"]) or {}).get("location")
                draft = WorldEventDraft(
                    title=f"{win['name']} falls on {lost['name']}",
                    summary=(f"{win['name']} ({world.name(win.get('faction'))}) met {lost['name']} "
                             f"({world.name(lost.get('faction'))}) on the road and routed them."),
                    event_type="conflict", day=day, actor_ids=[win["@id"], lost["@id"]],
                    witnesses=[f for f in (win.get("faction"), lost.get("faction")) if f],
                    relationship_shifts=[])
                rep = apply(draft)
                lose(m, win["@id"], LOSS["won"], day, rep["event"], "clash", report)
                lose(m, lost["@id"], LOSS["lost"], day, rep["event"], "clash", report)
                home = home_of(m, lost)
                if home:
                    march(m, trav, lost["@id"], home, day, "army", evt=rep["event"], note="Routed on the road",
                          report=report)
                elif journey_at(m, lost["@id"], day):  # nowhere to fall back to: it stops where it is beaten
                    m.put(b.end(journey_at(m, lost["@id"], day), day, by_event=rep["event"]))
                report.append({"kind": "intercept", "winner": win["@id"], "loser": lost["@id"], "day": day,
                               "event": rep["event"], "where": where})
                fought |= {a["@id"], c["@id"]}


def upkeep(m, world, lo: int, hi: int, report: list, income: dict[str, float] | None = None, seed: Any = 0,
           round_no: int = 0) -> None:
    """Each faction takes its ``income`` (gold, simulation.economy) into its treasury and pays its companies their
    ``wage`` a trooper a day (an untrained hireling's 0.2 gp unless set); if it can't, men desert. Caravans pay their
    guards from their takings. ``seed``/``round_no`` are kept for callers; gold needs no rolls."""
    from simulation.economy import purse, treasury_of, wage_of
    days = max(1, hi - lo)
    by_faction: dict[str, list[dict[str, Any]]] = {f: [] for f in (income or {})}
    for c in companies(m, hi):
        if c.get("faction") and (c.get("troops") or 0) > 0 and c.get("company_kind") != "caravan":
            by_faction.setdefault(c["faction"], []).append(c)
    for fac, cs in sorted(by_faction.items()):
        f = stored(m, fac)
        if not f or f.get("is_party") or f["@type"] != "Faction":
            continue
        cost = round(sum(c["troops"] * wage_of(c) for c in cs) * days)
        gain = round((income or {}).get(fac, 0))
        if not cost and not gain:
            continue
        have = treasury_of(f, gain / days) + gain
        left = max(0, have - cost)
        _set(m, f, **purse(left))
        report.append({"kind": "upkeep", "faction": fac, "cost": cost, "income": gain, "left": left})
        if have < cost:
            for c in cs:
                lose(m, c["@id"], DESERT, hi, None, "desertion", report)


def recruit(m, world, draft: WorldEventDraft, action: str | None, report: list) -> None:
    """A recruiting faction (or one of its people) fills out its company nearest the event."""
    if action != "recruit" or not draft.actor_ids:
        return
    from simulation.engine import side_of
    fac = side_of(world, draft.actor_ids[0])
    cs = [c for c in companies(m, draft.day, fac)] if fac else []
    if not cs:
        return
    where = m.settlement(draft.location_id) if draft.location_id else None
    pick = next((c for c in cs if where and c.get("location") and m.settlement(c["location"]) == where), None) \
        or max(cs, key=lambda c: (c.get("troops") or 0, c["@id"]))
    t = int(pick.get("troops") or 0)
    more = max(RECRUIT_MIN, round(t * RECRUIT))
    _set(m, pick, troops=t + more)
    report.append({"kind": "recruit", "who": pick["@id"], "name": pick["name"], "gained": more, "left": t + more,
                   "day": draft.day})
