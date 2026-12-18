"""Prompt builders for the real-LLM path (OpenAI-compatible).

Payloads are compact JSON (no indentation: about a fifth fewer tokens), and the arbiter is fed one group of related
intents at a time (``arbiter_groups``), so its prompt and reply stay well inside a 16K context.
"""
from __future__ import annotations

import json
import re
from typing import Any

from graph.world import WorldView

SESSION_DELTA_SYSTEM = """You are the record-keeper for a tabletop RPG campaign.
Turn the DM's session summary into a list of discrete PARTY ACTIONS.
Give each distinct thing the party did its own action (a fight, a rescue, closing a portal, an alliance, a
journey), usually one per sentence of the summary; never fold a whole session into one action.
Allies who fought or worked alongside the party are targets of a "help" action with a positive trust_delta;
enemies they beat are targets of "harm" or "kill"; killed_ids only people or creatures who died, never a
faction or a place. Put the place it happened in location_id.
Only use node ids from the provided catalogue; never invent ids. If an entity is not in the catalogue, omit it.
action_type: steal | kill | help | harm | bribe | discover | travel | other.
trust_delta: how the affected NPCs/factions now feel about the party (-100..100).
visibility: "secret" if the party acted unseen, else "public"."""

AGENT_SYSTEM = """You are role-playing ONE non-player agent in a living fantasy world, deciding what it does
off-screen during the next few in-world days.
STRICT EPISTEMIC RULE: you may only reference ids that appear in your context (self, desires, goals,
controls, relationships, known_world). You do not know anything else exists.
Choose the single most in-character action that serves your strongest desires/goals or reacts to recent
events you know about. Be concrete. resources_spent is drawn from your faction's treasury (0-100).
Valid actions: seize, sabotage, negotiate, threaten, bribe, ally, investigate, fortify, steal, attack,
recruit, spread_rumor, hide, flee, observe, trade, travel (go to the target place, e.g. home),
send_letter (to a person or faction you know, as target_id: write the letter in message, and give about_id if it tells
of something you know; a courier takes days to carry it, and spies may read or steal it on the way).
You are where your context's location says; acting on a far place means going there first.
A place that produces something (a mine, quarry...) pays whoever holds it; seizing or sabotaging one stops it
for a month, which hurts its holder.
coming_up lists things set for a coming day that you know of, with the days left (in_days): make ready for them,
or work against them.
Days are counted in numbers; a "date" beside one is that day as your own people name it. In your reasoning, speak
of dates, never of day numbers."""

ARBITER_SYSTEM = """You are the impartial World Arbiter of a living fantasy world.
You receive every agent's simultaneous intent for this round plus the relevant world state.
Resolve clashes (two agents targeting the same thing, an intent against a controlled asset) using faction
resources, influence, resources_spent, and relationships. Not every plan succeeds. Produce concrete
WorldEvents with their consequences: relationship_shifts (trust deltas), control_changes, killed_ids
(rarely), goal_progress (goal id -> segments), resource_changes (faction id -> delta), witnesses (agent ids
who learn of it), new_goals / new_desires (motivation shifts), knowledge_gained.
Use ONLY ids that appear in the input. Use the round's day for every event. Keep summaries to 1-2 sentences.
Give each event the agent ids whose intents produced it (from_intents); one event per intent is usually enough.
Contested intents come with "forces": each side's fighting strength from the challenge ratings of the people and
creatures it can field there (a lair's creatures always defend it). Weigh strength heavily for attack, seize, steal and
sabotage: a weak band does not overrun a troll's den, though cunning, spending and surprise can still turn a close one.
visibility: public (everyone nearby sees), secret (only participants), leaked (secret but got out).
"date" is the round's day in the world's calendar: in summaries write dates, never day numbers.
People who act at an event's location end up there. Use moves for anyone else who ends up elsewhere (a flight, a
return home, a prisoner taken away, a stolen thing carried off)."""

REASONING_CHARS = 200  # an intent's reasoning as the arbiter sees it
MAX_GROUP = 6  # intents resolved in one arbiter call


def _dump(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False, default=str)

RUMOR_SYSTEM = """You write tavern rumors for a tabletop RPG game master.
For each public or leaked event, write 1 rumor heard at one of that event's "heard_at" venues (the places nearest
where it happened: news spreads outward from there, it doesn't jump to a distant town). Mix accuracy: roughly half
"True", some "Exaggerated" (embellished), some "False" (wrong culprit or wrong outcome).
`dialogue` is a ready-to-read line in an NPC's voice (in quotes); `speaker` is who says it.
An event's "date" is when it happened as the locals name the day: speak of dates or how long ago, never day numbers."""


def catalogue(world: WorldView) -> list[dict[str, Any]]:
    return [{"id": d["@id"], "type": d["@type"], "name": d["name"], "aliases": d.get("aliases", [])}
            for d in world.nodes() if d["@type"] not in ("Rumor", "Event")]


CATALOGUE_ALL = 250  # a world with at most this many nodes is sent whole to the session-delta call
CATALOGUE_MAX = 200  # else at most this many, the most relevant to the session summary
_STOP = {"the", "and", "with", "from", "into", "that", "this", "their", "they", "were", "been", "before", "after",
         "against", "city", "town", "company", "members", "people", "house", "province", "outskirts"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", text.lower()) if len(w) >= 4 and w not in _STOP}


def catalogue_for(world: WorldView, summary: str) -> list[dict[str, Any]]:
    """The catalogue the session-delta call needs: the whole world when it is small; otherwise what the summary names
    (whole names first, then words of names, so "Velvet Mask members" still finds The Velvet Masks), the party and its
    members, where they are (and what holds those places), and who and what is at the places named. A big world's
    whole catalogue (Orelin: 766 nodes, ~22K tokens) overran the model's context before it could answer."""
    full = catalogue(world)
    if len(full) <= CATALOGUE_ALL:
        return full
    from ingestion.resolution import EntityResolver
    docs = world.docs
    score: dict[str, float] = {}

    def add(i: str | None, s: float) -> None:
        if i and i in docs and docs[i]["@type"] not in ("Rumor", "Event"):
            score[i] = max(score.get(i, 0.0), s)

    for m in EntityResolver(world.all.values()).find_mentions(summary):
        add(m.doc_id, 10)
    said = _words(summary)
    stems = {w[:5] for w in said}  # mask/masks, cultist/cultists
    for d in world.nodes():
        names = [d.get("name") or ""] + list(d.get("aliases") or [])
        ws = set().union(*(_words(n) for n in names))
        hit = sum(1 for w in ws if w in said or w[:5] in stems)
        if hit:
            add(d["@id"], 2 + 3 * hit / len(ws))
    party = world.party
    if party:
        add(party["@id"], 20)
        for c in world.of_type("Character", "Company"):
            if c.get("faction") == party["@id"]:
                add(c["@id"], 9)
    # places: where the party and the people named are, their parents, and who/what is there
    places = {i for i in score if i.startswith("Location/")}
    for i in list(score):
        loc = docs[i].get("location") or docs[i].get("headquarters")
        if loc in docs:
            places.add(loc)
            add(loc, 6)
    for p in list(places):
        q = docs[p].get("parent")
        while q in docs:
            add(q, 5)
            q = docs[q].get("parent")
    for d in world.nodes():
        if d.get("location") in places or d.get("parent") in places:
            add(d["@id"], 4)
        if d["@id"] in score and d.get("faction"):
            add(d["faction"], 5)
    keep = sorted(score, key=lambda i: -score[i])[:CATALOGUE_MAX]
    keep_set = set(keep)
    return [c for c in full if c["id"] in keep_set]


def session_delta_user(summary: str, world: WorldView, start_day: int, end_day: int, dates=None) -> str:
    party = (world.party or {}).get("@id")
    return _dump({
        "session_days": [start_day, end_day],
        **({"session_dates": [dates.text(start_day, party), dates.text(end_day, party)]} if dates else {}),
        "party_id": (world.party or {}).get("@id"),
        "catalogue": catalogue_for(world, summary),
        "session_summary": summary,
    })


def agent_user(ctx: dict[str, Any], day: int, round_days: tuple[int, int], dates=None) -> str:
    """``dates`` (graph.calendar.Dates, None without a calendar): today, events and what's coming up also get a
    ``date``, in the names of the agent's own realm."""
    if not dates:
        return _dump({"today": day, "round_covers_days": list(round_days), "you": ctx})
    who = (ctx.get("self") or {}).get("@id")
    ctx = {**ctx,
           "coming_up": [{**c, "date": dates.text(c["day"], who)} for c in ctx.get("coming_up") or []],
           "known_world": [{**k, "date": dates.text(k["day"], who)} if k.get("day") is not None else k
                           for k in ctx.get("known_world") or []]}
    return _dump({"today": day, "today_date": dates.text(day, who), "round_covers_days": list(round_days),
                  "you": ctx})


def brief_intent(intent: dict[str, Any]) -> dict[str, Any]:
    """An intent as the arbiter needs it: no empty fields, reasoning capped."""
    out = {k: v for k, v in intent.items() if v not in (None, "", [], {}) and k != "round"}
    if len(out.get("reasoning") or "") > REASONING_CHARS:
        out["reasoning"] = out["reasoning"][:REASONING_CHARS - 1].rstrip() + "…"
    return out


def arbiter_groups(intents: list[dict], world: WorldView, max_group: int | None = None) -> list[list[dict]]:
    """Split intents into groups that must be resolved together: two intents belong together if they share an agent,
    a target, or the target's controller (two factions grabbing the same docks, a thief and the vault's owner).
    Each returned list is one arbiter call of at most ``max_group`` intents: a related group always shares a call,
    and small unrelated groups are packed together. A related group bigger than ``max_group`` is cut into chunks
    (joint resolution is lost only between chunks of one very crowded clash)."""
    max_group = max_group or MAX_GROUP
    parent = list(range(len(intents)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    owner: dict[str, int] = {}
    for idx, it in enumerate(intents):
        keys = {it.get("agent_id"), it.get("target_id")}
        if it.get("target_id"):
            keys.add(world.controller_of(it["target_id"]))
        for k in keys - {None}:
            if k in owner:
                parent[find(idx)] = find(owner[k])
            else:
                owner[k] = idx
    groups: dict[int, list[dict]] = {}
    for idx, it in enumerate(intents):
        groups.setdefault(find(idx), []).append(it)
    chunks: list[list[dict]] = []
    for g in groups.values():
        chunks += [g[i:i + max_group] for i in range(0, len(g), max_group)]
    # Pack small unrelated groups into shared calls (first fit, biggest first): a related group is never split
    # across calls, and each call holds at most max_group intents, so a round needs a few calls, not one per NPC.
    calls: list[list[dict]] = []
    for chunk in sorted(chunks, key=len, reverse=True):
        slot = next((c for c in calls if len(c) + len(chunk) <= max_group), None)
        if slot is None:
            calls.append(list(chunk))
        else:
            slot.extend(chunk)
    return calls


def arbiter_user(intents: list[dict], world: WorldView, day: int, dates=None) -> str:
    involved: set[str] = set()
    for it in intents:
        involved |= {it["agent_id"], it.get("target_id")} - {None}
    for i in list(involved):
        ctl = world.controller_of(i)
        if ctl:
            involved.add(ctl)
    state = {
        "entities": [{k: v for k, v in world.docs[i].items() if v is not None and k in
                      ("@id", "name", "resources", "influence", "faction", "location", "role")}
                     for i in sorted(involved) if i in world.docs],
        "controls": [{"from": e["from_id"], "kind": e["kind"], "target": e["target_id"]}
                     for e in world.of_type("ControlEdge") if e["target_id"] in involved or e["from_id"] in involved],
        "relationships": [{"from": e["from_id"], "to": e["to_id"], "trust": e["trust_score"], "label": e["label"]}
                          for e in world.of_type("RelationshipEdge")
                          if e["from_id"] in involved and e["to_id"] in involved],
        "active_goals": [{"id": g["@id"], "owner": g["owner"], "name": g["name"], "target": g.get("target"),
                          "clock": f"{g['clock_progress']}/{g['clock_segments']}"}
                         for g in world.of_type("Goal") if g.get("status") == "active" and g["owner"] in involved],
    }
    from simulation.strength import Forces
    forces = Forces(world)
    contests = [c for c in (forces.contest(i, intents) for i in intents) if c]
    for c in contests:  # the arbiter needs strengths and who fought, not XP sums
        for side in ("attacker", "defender"):
            c[side].pop("xp", None)
    payload = {"day": day, **({"date": dates.text(day)} if dates else {}),
               "intents": [brief_intent(i) for i in intents], "world": state}
    if contests:
        payload["forces"] = contests
    return _dump(payload)


def rumor_user(events: list[dict], world: WorldView, near: dict[str, list[str]] | None = None, dates=None) -> str:
    """``near``: each event's nearest venues (engine.rumor_venues); only those are offered for it. Without it (or for
    an event with no place to measure from), the world's taverns, towns and districts. ``dates``: each event's
    ``date`` as the realm where it happened names it."""
    near = near or {}
    fallback = [l["@id"] for l in world.of_type("Location") if l.get("location_type") in ("tavern", "town", "district")]
    evs, used = [], set()
    for e in events:
        at = near.get(e["@id"]) or fallback
        used |= set(at)
        evs.append({"id": e["@id"], "title": e["name"], "summary": e.get("summary"), "visibility": e.get("visibility"),
                    "location": e.get("location"), "actors": [world.name(a) for a in e.get("actors", [])],
                    "heard_at": at,
                    **({"date": dates.text(e.get("in_world_start"), e.get("location"))} if dates else {})})
    venues = [{"id": i, "name": world.name(i), "type": (world.get(i) or {}).get("location_type")} for i in sorted(used)]
    locals_ = [{"name": c["name"], "location": c.get("location")} for c in world.of_type("Character")
               if c.get("location") in used]
    return _dump({"events": evs, "venues": venues, "locals": locals_})
