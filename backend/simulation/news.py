"""News on the move in a forecast: rumours passed on from town to town, and letters carried by courier.

**Rumours onward.** A rumour is first heard in the few places nearest its event (``propagate_rumors``). From then on,
each round, a rumour heard by the round's last day is passed on: travellers carry it to the ``ONWARD`` nearest
settlements that haven't heard of that event yet, arriving after a rumour's journey (``trav.days(..., "rumor")``, by
road and sea lane). Each telling may grow in the telling (True -> Exaggerated -> False, seeded). It goes at most
``MAX_HOPS`` tellings from the first, to at most ``HEARD_MAX`` settlements an event, and stops once the event is
``STALE_DAYS`` old. Its locals half-believe it (the event too, less for a wilder tale), so far towns act on old news
late. No model call: the first telling's words travel on. A passed-on rumour records ``heard_from`` and ``hops``.
Rumours already in canon (from earlier forecasts) are passed on too.

**Letters.** An agent's ``send_letter`` intent (to a person or faction it knows, with a ``message`` and maybe an
``about_id``) skips the arbiter: a courier rides from the sender to the recipient (horse pace), and the letter is a
secret ``letter`` Event on arrival day at the recipient's place. The sender knows it from the round's start, the
recipient on arrival, and of ``about_id`` too. Spy rings standing in the sender's or recipient's town, of a faction
not on either side and not a firm friend of the sender's, may intercept it (``INTERCEPT``, seeded): their faction then
knows the letter (and what it tells of) a rider's journey after it passed, and with ``STOLEN`` chance it never arrives.
"""
from __future__ import annotations

from typing import Any

from graph import builders as b
from graph.world import WorldView
from llm.mock import rng_for

ONWARD = 2  # settlements a rumour is passed on to, each telling
MAX_HOPS = 3  # tellings after the first
HEARD_MAX = 12  # settlements that hear of one event, at most
STALE_DAYS = 30  # news older than this isn't passed on
CANDIDATES = 8  # nearest venues looked at (as the crow flies) before measuring the way there
GARBLE = {"True": ("Exaggerated", 0.3), "Exaggerated": ("False", 0.2)}  # a retelling may grow wilder
BELIEF = {"True": 0.6, "Exaggerated": 0.35, "False": 0.2}  # how far locals believe the event from a passed-on rumour

INTERCEPT = 0.4  # a spy ring's chance of reading a letter leaving or reaching its town
STOLEN = 0.3  # ...and of keeping it, so it never arrives
FRIENDS = 50  # a ring's faction this fond of the sender's side leaves its letters alone
MESSAGE_CHARS = 400


def _venues(world: WorldView, trav) -> list[tuple[str, tuple[float, float]]]:
    from simulation.engine import VENUE_TYPES
    out = [(l["@id"], trav.coords(l["@id"])) for l in world.of_type("Location") if l.get("location_type") in VENUE_TYPES]
    return [(i, c) for i, c in out if c]


def _locals(m, world: WorldView, place: str, day: int) -> list[str]:
    """People in the settlement of ``place`` on ``day`` (anywhere inside it)."""
    town = m.settlement(place) or place
    return sorted(c["@id"] for c in world.of_type("Character")
                  if c.get("location") and (m.settlement(c["location"]) or c["location"]) == town)


def onward(m, world: WorldView, trav, fresh: list[str], lo: int, hi: int, seed: Any, round_no: int,
           session: str) -> list[str]:
    """Pass on the rumours heard by ``hi`` (``fresh``: this round's new ones, not yet in ``world``). Travellers set
    out once it's heard, but not before the round's start ``lo`` (the forecast writes no news into the past). Returns
    the new rumours' ids."""
    from atlas.travel import haversine_km
    rumors = {d["@id"]: d for d in world.all.values() if d["@type"] == "Rumor"}
    for i in fresh:
        if m.cur(i):
            rumors[i] = m.cur(i)
    told = {d.get("heard_from") for d in rumors.values() if d.get("heard_from")}
    heard: dict[str, set[str]] = {}
    for d in rumors.values():
        if d.get("about_event") and d.get("location"):
            heard.setdefault(d["about_event"], set()).add(m.settlement(d["location"]) or d["location"])
    venues = _venues(world, trav)
    out: list[str] = []
    ready = sorted((d for d in rumors.values() if d.get("in_world_end") is None
                    and (d.get("in_world_start") or 0) <= hi and d["@id"] not in told
                    and (d.get("hops") or 0) < MAX_HOPS and d.get("about_event") and d.get("location")),
                   key=lambda d: (d.get("in_world_start") or 0, d["@id"]))
    for rm in ready:
        ev = m.cur(rm["about_event"])
        if not ev or hi - (ev.get("in_world_start") or 0) > STALE_DAYS:
            continue
        have = heard.setdefault(ev["@id"], set())
        at = trav.coords(rm["location"])
        if not at or len(have) >= HEARD_MAX:
            continue
        picks: list[tuple[str, str]] = []
        for vid, xy in sorted(venues, key=lambda v: (haversine_km(at, v[1]), v[0])):
            town = m.settlement(vid) or vid
            if town in have or any(t == town for _, t in picks):
                continue
            picks.append((vid, town))
            if len(picks) >= CANDIDATES:
                break
        ways = sorted(((max(1, trav.days(rm["location"], vid, "rumor")), vid, town) for vid, town in picks))
        for days, vid, town in ways[:min(ONWARD, HEARD_MAX - len(have))]:
            day = max(rm.get("in_world_start") or 0, lo) + days
            acc = rm.get("accuracy") or "True"
            wilder, p = GARBLE.get(acc, (acc, 0.0))
            if rng_for(seed, round_no, "onward", rm["@id"], vid).random() < p:
                acc = wilder
            doc = b.rumor(rm.get("text") or rm["name"], rm.get("dialogue") or "", location=vid, accuracy=acc, day=day,
                          about_event=ev["@id"], session=session, salt=("onward", rm["@id"]))
            doc.update(heard_from=rm["@id"], hops=(rm.get("hops") or 0) + 1, source_event=ev["@id"])
            m.put(doc)
            have.add(town)
            out.append(doc["@id"])
            for who in _locals(m, world, vid, day):
                if who in (ev.get("actors") or []):
                    continue
                m.learn(who, doc["@id"], day, ev["@id"], kind="BELIEVES", conf=0.5)
                m.learn(who, ev["@id"], day, ev["@id"], kind="BELIEVES", conf=BELIEF.get(acc, 0.3))
    return out


# ------------------------------------------------------------------------------------------------ letters
def _place_of(m, who: str) -> str | None:
    d = m.cur(who) or {}
    return d.get("location") if d.get("@type") == "Character" else d.get("headquarters")


def send_letters(m, world: WorldView, trav, intents: list[dict[str, Any]], lo: int, seed: Any,
                 round_no: int) -> list[dict[str, Any]]:
    """Each ``send_letter`` intent as a letter carried to its recipient: the round's reports of them."""
    from simulation import spies
    from simulation.engine import side_of
    reports = []
    rings = spies.watching(m, trav, lo)
    for n, it in enumerate(intents):
        sender, to = it["agent_id"], it.get("target_id")
        s, r = m.cur(sender), m.cur(to) if to else None
        if not s or not r or r["@type"] not in ("Character", "Faction") or to == sender \
                or r.get("in_world_end") is not None:
            continue
        message = " ".join((it.get("message") or it.get("reasoning") or "").split())[:MESSAGE_CHARS]
        about = it.get("about_id") if m.exists(it.get("about_id")) else None
        src, dst = _place_of(m, sender), _place_of(m, to)
        days = max(1, trav.days(src, dst, "horse")) if src and dst else 1
        arrives = lo + days
        title = f"Letter from {world.name(sender)} to {world.name(to)}"
        summary = f'{world.name(sender)} writes to {world.name(to)}: "{message}"'
        caught: list[tuple[str, str, int]] = []  # (faction, town, day it passed)
        sides = {side_of(world, sender), side_of(world, to)}
        for c, town in rings:
            fac = c["faction"]
            if fac in sides or town not in {m.settlement(src) if src else None, m.settlement(dst) if dst else None}:
                continue
            if ((world.relationship(fac, side_of(world, sender)) or {}).get("trust_score") or 0) >= FRIENDS:
                continue
            if rng_for(seed, round_no, "letter", sender, to, c["@id"]).random() < INTERCEPT:
                caught.append((fac, town, lo if src and town == m.settlement(src) else arrives))
        stolen = bool(caught) and rng_for(seed, round_no, "letter-kept", sender, to).random() < STOLEN
        if caught:
            who = ", ".join(sorted({world.name(f) for f, _, _ in caught}))
            summary += f" (Taken by {who}'s spies: it never arrived.)" if stolen else f" (Read on the way by {who}'s spies.)"
        ev = b.event(title, summary, day=arrives, event_type="letter", actors=[sender], targets=[to],
                     location=m.place(dst) if dst else None, visibility="secret", session=m.session,
                     salt=(m.salt, "letter", n, sender, to))
        if about:
            ev["consequences"] = f"Tells of {world.name(about)}."
        m.put(ev)
        m.learn(sender, ev["@id"], lo, ev["@id"])
        if not stolen:
            m.learn(to, ev["@id"], arrives, ev["@id"])
            if about:
                m.learn(to, about, arrives, ev["@id"])
        for fac, town, passed in caught:
            seat = (m.cur(fac) or {}).get("headquarters")
            late = passed + (trav.days(town, seat, "horse") if seat else 0)
            m.learn(fac, ev["@id"], late, ev["@id"])
            if about:
                m.learn(fac, about, late, ev["@id"])
        reports.append({"event": ev["@id"], "title": title, "shifts": [], "goals": [], "controls": [], "deaths": [],
                        "new_goals": [], "new_desires": [], "moves": [], "round": round_no, "day": arrives,
                        "summary": summary, "event_type": "letter", "visibility": "secret", "caused_by": None,
                        "actors": [sender], "targets": [to], "travel": {"days": days, "pace": "horse"},
                        "letter": {"intercepted_by": sorted({f for f, _, _ in caught}), "stolen": stolen,
                                   "about": about}})
    return reports
