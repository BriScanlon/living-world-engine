"""LangGraph state machine: fork -> apply session -> [activate -> act -> arbitrate -> rumors]* -> finalize.

Each simulated *round* covers ``ROUND_LENGTH_DAYS`` in-world days of the forecast window, so
consequences ripple: events from round 1 become knowledge that wakes and motivates agents in
round 2. Every node commits to the forecast branch, so the branch history doubles as an audit
log (transaction time) of the simulation.
"""
from __future__ import annotations

import itertools
import json
import logging
import math
import os
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import wraps
from operator import add
from typing import Annotated, Any, Callable, TypedDict

from langgraph.graph import END, START, StateGraph

import auth
from atlas import travel
from config import Settings, get_settings
from graph import builders as b
from graph.calendar import Dates
from graph.store import GraphStore, get_store, to_branch_id
from graph.world import WorldView
from llm import mock
from simulation import dungeons, economy, news, prompts, quests, spies, warfare
from simulation.models import (
    AgentIntent,
    AgentIntentLLM,
    ArbiterResult,
    ControlChange,
    ForecastRequest,
    RelationshipShift,
    RumorBatch,
    SessionDelta,
    WorldEventDraft,
)
from simulation.mutations import AGENTISH, Mutator
from simulation.runs import Run, registry

log = logging.getLogger(__name__)

STEPS = ["fork_canon", "apply_session_delta", "select_active_agents", "run_agent_turns",
         "world_arbiter", "propagate_rumors", "finalize"]

PARTY_VERBS = {"steal": "steals", "kill": "kills", "help": "helps", "harm": "crosses", "bribe": "bribes",
               "discover": "uncovers the truth about", "travel": "travels to", "other": "deals with"}


class SimState(TypedDict, total=False):
    run_id: str
    resume_at: str  # set only when resuming: the node to start from
    request: dict[str, Any]
    branch: str
    base_commit: str | None
    session_label: str
    seed: Any
    rounds: list[list[int]]
    round: int
    affected_ids: list[str]
    party_reports: list[dict[str, Any]]
    active_agents: list[dict[str, Any]]
    intents: list[dict[str, Any]]
    round_event_ids: list[str]
    activations: Annotated[list, add]
    all_intents: Annotated[list, add]
    event_reports: Annotated[list, add]
    rumor_ids: Annotated[list, add]
    violations: Annotated[list, add]


@dataclass
class Ctx:
    store: GraphStore
    settings: Settings

    @property
    def mock(self) -> bool:
        return self.settings.mock_llm

    def llm(self):
        from llm.client import get_llm
        return get_llm()


def _parallel(kind: str | None = None) -> int:
    """LLM calls of a kind at once: LLM_CONCURRENCY for each server in the pool that has its model (helper machines'
    Ollama too, #142)."""
    from config import get_settings
    from llm import pool
    return pool.parallelism(get_settings().model_for(kind))


def _ctx(config) -> Ctx:
    return config["configurable"]["ctx"]


# Keys LangGraph accumulates (Annotated[list, add]); everything else is replaced by a node's output.
ADDITIVE = ("activations", "all_intents", "event_reports", "rumor_ids", "violations")
NEXT = {"fork_canon": "apply_session_delta", "apply_session_delta": "select_active_agents",
        "select_active_agents": "run_agent_turns", "run_agent_turns": "world_arbiter",
        "world_arbiter": "propagate_rumors", "finalize": None}


def _merged(state: SimState, out: dict[str, Any]) -> dict[str, Any]:
    """The state after a node, as LangGraph will see it: additive keys appended, the rest replaced."""
    merged = {k: v for k, v in state.items() if k != "resume_at"}
    for k, v in out.items():
        merged[k] = list(state.get(k) or []) + list(v) if k in ADDITIVE else v
    return merged


def _next_node(name: str, merged: dict[str, Any]) -> str | None:
    return _more_rounds(merged) if name == "propagate_rumors" else NEXT[name]


def node(name: str) -> Callable:
    """Wrap a node with start/done progress events and a checkpoint (state + next node) once it has finished."""
    def deco(fn: Callable) -> Callable:
        @wraps(fn)
        def inner(state: SimState, config) -> dict[str, Any]:
            run_id = state["run_id"]
            rnd = state.get("round", 0)
            label = name if name in ("fork_canon", "apply_session_delta", "finalize") else f"{name} (round {rnd + 1})"
            registry.emit(run_id, name, "start", f"{label} …", {"round": rnd})
            out = fn(state, config)
            message, data = out.pop("_message", label), out.pop("_data", {})
            merged = _merged(state, out)
            registry.checkpoint(run_id, _next_node(name, merged), merged)
            registry.emit(run_id, name, "done", message, {"round": rnd, **data})
            return out
        return inner
    return deco


# =========================================================================== nodes
@node("fork_canon")
def fork_canon(state: SimState, config) -> dict[str, Any]:
    c = _ctx(config)
    base = state["request"]["base_branch"]
    base_commit = c.store.head(base)
    c.store.create_branch(state["branch"], origin=base)
    return {"base_commit": base_commit,
            "_message": f"Forked {state['branch']} from {base} @ {str(base_commit)[:8]}",
            "_data": {"base_commit": base_commit}}


@node("apply_session_delta")
def apply_session_delta(state: SimState, config) -> dict[str, Any]:
    c = _ctx(config)
    req = ForecastRequest(**state["request"])
    world = WorldView.load(c.store, state["branch"], day=req.end_day)
    party = world.party
    if party is None:
        raise RuntimeError("World has no party faction (a Faction with is_party=true)")
    pid = party["@id"]

    if c.mock:
        delta = mock.session_delta(req.session_summary, world)
    else:
        delta = c.llm().structured(prompts.SESSION_DELTA_SYSTEM,
                                   prompts.session_delta_user(req.session_summary, world, req.start_day, req.end_day,
                                                               Dates.of(world)),
                                   SessionDelta, temperature=0.1, kind="session")

    m = Mutator(world, state["session_label"], (state["seed"], "delta"))
    n = len(delta.party_actions)
    affected: set[str] = set()
    reports = []
    for i, act in enumerate(delta.party_actions):
        targets = [t for t in act.target_ids if t in world.docs and t != pid]
        if not targets:
            continue
        day = req.start_day + ((req.end_day - req.start_day) * i // (n - 1) if n > 1 else req.end_day - req.start_day)
        loc = m.place(act.location_id) if act.location_id in world.docs else None  # a Location, never a Province
        item = act.item_transferred_id if act.item_transferred_id in world.docs else None
        prev_owner = world.controller_of(item) if item else None
        if item:
            title = f"{party['name']} steals {world.name(item)}" + (f" from {world.name(prev_owner)}" if prev_owner else "")
        else:
            people = [t for t in targets if t.startswith(AGENTISH)] or targets
            title = f"{party['name']} {PARTY_VERBS.get(act.action_type, 'deals with')} " + \
                    " and ".join(world.name(t) for t in people[:3])
        ev = b.event(title, act.summary,
                     day=day, event_type="party_action", actors=[pid], targets=targets, location=loc,
                     visibility=act.visibility, session=state["session_label"], salt=(state["seed"], i))
        evt = ev["@id"]
        m.put(ev)
        rep = {"event": evt, "title": ev["name"], "summary": act.summary, "day": day, "targets": targets,
               "visibility": act.visibility, "action_type": act.action_type, "shifts": []}

        m.learn(pid, evt, day, evt)
        participants = [t for t in targets if t.startswith(AGENTISH)
                        and act.action_type in ("help", "bribe", "harm", "kill", "other", "discover")]
        victims: list[str] = []
        if item:
            if prev_owner and prev_owner != pid:
                victims.append(prev_owner)
            m.set_control(item, pid, "OWNS", day, evt)
            affected.add(item)
        for k in act.killed_ids:
            if not k.startswith(("Character/", "Monster/")):  # a beaten faction or place isn't ended by a kill
                continue
            d = m.cur(k)
            if d and d.get("in_world_end") is None:
                m.put(b.end(d, day, by_event=evt))

        for who in dict.fromkeys(participants + victims):
            knows_it = act.visibility == "public" or who in participants
            if knows_it:
                m.learn(who, evt, day, evt)
                if act.trust_delta:
                    r = m.shift_trust(who, pid, act.trust_delta, day, evt, note=act.summary)
                    if r:
                        rep["shifts"].append(r)
                    fac = (world.get(who) or {}).get("faction")
                    if fac and act.visibility == "public":
                        r = m.shift_trust(fac, pid, act.trust_delta // 2, day, evt, note=f"Via {world.name(who)}")
                        if r:
                            rep["shifts"].append(r)
            else:
                # Secret act against you: you notice the loss, but only *suspect* who did it.
                m.learn(who, evt, day, evt, kind="BELIEVES", conf=0.5)
            fac = (world.get(who) or {}).get("faction")
            if fac:
                m.learn(fac, evt, day, evt, kind="KNOWS" if knows_it else "BELIEVES", conf=1.0 if knows_it else 0.5)
        if act.visibility == "public" and loc:
            for ch in world.of_type("Character"):
                if ch.get("location") == loc:
                    m.learn(ch["@id"], evt, day, evt)
        if loc:  # the party was there: its members end the action there (and set out from there next)
            rep["moves"] = [{"who": c["@id"], "to": loc} for c in world.members_of(pid)
                            if c.get("kind") != "deity" and m.move(c["@id"], loc, day, evt)]
        affected |= set(targets) | set(victims) | ({loc} if loc else set())
        reports.append(rep)

    c.store.upsert(m.docs(), state["branch"],
                   f"[forecast] apply_session_delta: {len(reports)} party actions from {state['session_label']}")
    return {"affected_ids": sorted(affected), "party_reports": reports, "round": 0,
            "_message": f"Applied {len(reports)} party actions; {len(affected)} nodes directly affected",
            "_data": {"party_actions": [r["title"] for r in reports]}}


@node("select_active_agents")
def select_active_agents(state: SimState, config) -> dict[str, Any]:
    c = _ctx(config)
    r = state.get("round", 0)
    lo, hi = state["rounds"][r]
    world = WorldView.load(c.store, state["branch"], day=hi)
    seeds = set(state.get("affected_ids", []))
    if r > 0:
        for rep in state.get("event_reports", []):
            if rep.get("round") == r - 1:
                ev = world.get(rep["event"]) or {}
                seeds |= set(ev.get("actors", [])) | set(ev.get("targets", []))
    reach = world.within_hops(seeds, c.settings.activation_hops)
    chosen: dict[str, dict[str, Any]] = {}
    for a in world.agents():
        if a["@id"] in reach:
            dist, path = reach[a["@id"]]
            chosen[a["@id"]] = {"id": a["@id"], "name": a["name"], "reason": "radius", "distance": dist,
                                "path": [world.name(p) for p in path], "goal_ticks": {}}
    for g in world.of_type("Goal"):
        owner = world.get(g["owner"])
        if g.get("status") != "active" or not owner or owner.get("is_party"):
            continue
        if g["priority"] < c.settings.goal_priority_threshold:
            continue
        every = max(1, g["ticks_every_days"])
        ticks = hi // every - lo // every
        if ticks <= 0:
            continue
        entry = chosen.setdefault(owner["@id"], {"id": owner["@id"], "name": owner["name"], "reason": "goal",
                                                 "distance": None, "path": [], "goal_ticks": {}})
        if entry["reason"] == "radius":
            entry["reason"] = "radius+goal"
        entry["goal_ticks"][g["@id"]] = ticks
    from graph.countdowns import waking  # those taking part in something due soon get ready for it
    for aid, cds in waking(world, lo, hi).items():
        a = world.get(aid)
        if not a or a["@id"] not in {x["@id"] for x in world.agents()}:
            continue
        entry = chosen.setdefault(aid, {"id": aid, "name": a["name"], "reason": "countdown", "distance": None,
                                        "path": [], "goal_ticks": {}})
        entry["countdowns"] = cds
        if entry["reason"] != "countdown" and "countdown" not in entry["reason"]:
            entry["reason"] += "+countdown"
    agents = sorted(chosen.values(), key=lambda a: (a["distance"] is None, a["distance"] or 0, a["name"]))
    for a in agents:
        a["round"] = r
    return {"active_agents": agents, "activations": agents,
            "_message": f"Woke {len(agents)} agents for days {lo}–{hi}",
            "_data": {"agents": [f"{a['name']} ({a['reason']})" for a in agents]}}


def _validate_intent(raw: AgentIntentLLM, agent_id: str, world: WorldView, resources: int) -> tuple[AgentIntent, str | None]:
    known = world.known_ids(agent_id)
    violation = None
    data = raw.model_dump()
    if data.get("target_id") and data["target_id"] not in known:
        violation = f"{world.name(agent_id)} targeted unknown node {data['target_id']}"
        data.update(action="observe", target_id=None, resources_spent=0,
                    reasoning=data["reasoning"] + " [arbiter: target outside agent's knowledge — downgraded to observe]")
    if data.get("responding_to") and data["responding_to"] not in known:
        data["responding_to"] = None
    if data.get("about_id") and data["about_id"] not in known:
        data["about_id"] = None
    if data["action"] == "send_letter" and (not data.get("target_id") or data["target_id"] == agent_id
                                            or (world.get(data["target_id"]) or {}).get("@type") not in ("Character", "Faction")):
        violation = violation or f"{world.name(agent_id)} wrote a letter to no one it could send one to"
        data.update(action="observe", target_id=None, resources_spent=0)
    if data["action"] != "send_letter":
        data.update(message=None, about_id=None)
    if data.get("advances_goal_id") and data["advances_goal_id"] not in {g["@id"] for g in world.goals_of(agent_id)}:
        data["advances_goal_id"] = None
    data["resources_spent"] = max(0, min(int(data.get("resources_spent") or 0), resources))
    return AgentIntent(agent_id=agent_id, **data), violation


@node("run_agent_turns")
def run_agent_turns(state: SimState, config) -> dict[str, Any]:
    c = _ctx(config)
    r = state["round"]
    lo, hi = state["rounds"][r]
    req = state["request"]
    # React to anything that happened (or was learned) since the previous round began
    since = req["start_day"] if r == 0 else state["rounds"][r - 1][0] + 1
    world = WorldView.load(c.store, state["branch"], day=hi)

    def resources_of(aid: str) -> int:
        a = world.get(aid) or {}
        fac = world.get(a.get("faction")) if a.get("@type") == "Character" else a
        return int((fac or {}).get("resources") or 0)

    def turn(agent: dict[str, Any]) -> tuple[AgentIntent, str | None]:
        aid = agent["id"]
        ctx = world.agent_context(aid)
        if c.mock:
            history = [(i["action"], i.get("target_id")) for i in state.get("all_intents", []) if i["agent_id"] == aid]
            raw = mock.agent_intent(aid, world, ctx, day=hi, since_day=since, seed=state["seed"], round_no=r,
                                    history=history)
        else:
            raw = c.llm().structured(prompts.AGENT_SYSTEM, prompts.agent_user(ctx, hi, (lo, hi), dates), AgentIntentLLM,
                                     kind="agent")
        return _validate_intent(raw, aid, world, resources_of(aid))

    dates = Dates.of(world)
    agents = [a for a in state.get("active_agents", []) if a["id"] in world.docs]
    if c.mock:
        results = [turn(a) for a in agents]
    else:
        with ThreadPoolExecutor(max_workers=_parallel("agent")) as pool:
            results = list(pool.map(turn, agents))
    intents = [{**i.model_dump(), "round": r, "agent_name": world.name(i.agent_id),
                "target_name": world.name(i.target_id) if i.target_id else None} for i, _ in results]
    violations = [{"round": r, "message": v} for _, v in results if v]
    return {"intents": intents, "all_intents": intents, "violations": violations,
            "_message": f"{len(intents)} agents declared intents" + (f" ({len(violations)} epistemic violations blocked)" if violations else ""),
            "_data": {"intents": [f"{i['agent_name']}: {i['action']} → {i['target_name'] or '—'}" for i in intents]}}


# ---------------------------------------------------------------- arbiter consequences: who holds what, who travels how
# Faction actions that move an army; at home a faction needs no journey; everything else a faction does far away
# (envoys, ultimatums, agents and spies) goes by rider.
ARMY_ACTIONS = {"attack", "seize"}
HOME_ACTIONS = {"fortify", "recruit", "trade", "observe", "investigate", "negotiate", "ally", "threaten", "bribe"}


def side_of(world: WorldView, agent_id: str | None) -> str | None:
    """The side an agent fights and holds for: a character's faction, a faction itself, else the agent."""
    d = world.get(agent_id) or {}
    return (d.get("faction") or agent_id) if d.get("@type") == "Character" else agent_id


def holder(m: Mutator, target: str, day: int) -> str | None:
    """Who controls (else owns) ``target`` on ``day``, counting changes made earlier in this round."""
    edges = m._active("ControlEdge", day, lambda d: d["target_id"] == target)
    best = next((e for e in edges if e["kind"] == "CONTROLS"), None) or next(iter(edges), None)
    return best["from_id"] if best else None


def takes_control(goal: dict[str, Any]) -> bool:
    """A goal whose completion hands its owner a place or an item (conquest, seizure, theft)."""
    return str(goal.get("target") or "").startswith(("Location/", "Province/", "Item/"))


def wins_target(world: WorldView, draft: WorldEventDraft, owner: str, target: str) -> bool:
    """Does this event itself hand ``target`` to ``owner``'s side?"""
    return any(cc.target_id == target and side_of(world, cc.new_controller_id) == side_of(world, owner)
               for cc in draft.control_changes)


def capped_goal_progress(world: WorldView, m: Mutator, draft: WorldEventDraft) -> dict[str, int]:
    """The goal progress an event may really add (#30). A goal that takes a place or item can only be *finished* by
    an event that wins its owner the target, or once the owner's side already holds it. Off-screen ticks and
    progress from events that didn't win stop one segment short, so a clock never hands over a conquest the
    arbiter ruled lost, or one whose army has not yet arrived."""
    out: dict[str, int] = {}
    for gid, amount in draft.goal_progress.items():
        g = m.cur(gid)
        if g and amount > 0 and g.get("status") == "active" and takes_control(g):
            tgt = g["target"]
            owned = side_of(world, holder(m, tgt, draft.day)) == side_of(world, g["owner"])
            if not owned and not wins_target(world, draft, g["owner"], tgt):
                amount = min(amount, max(0, g["clock_segments"] - 1 - g["clock_progress"]))
        if amount > 0:
            out[gid] = amount
    return out


def journey_pace(world: WorldView, draft: WorldEventDraft, action: str | None, dest: str | None) -> str | None:
    """How an event's actor gets to ``dest`` (#31): ``army``, ``horse``, ``foot``, or None for no journey.

    Chosen from the intent's **action**, not the event type (a real model labels a negotiation ``faction_move`` as
    happily as a march). People walk. A faction marches only to attack or seize, or to fortify away from home; at
    home it needs no journey; otherwise its envoys, agents and spies ride."""
    actor = world.get(draft.actor_ids[0]) or {}
    if actor.get("@type") != "Faction":
        return "foot"
    if action is None:  # no intent behind it (or the model didn't say): judge by the event type
        return "army" if draft.event_type == "conflict" else "horse"
    at_home = bool(dest) and side_of(world, world.controller_of(dest)) == actor["@id"]
    if action in ARMY_ACTIONS:
        return "army"
    if at_home and action in HOME_ACTIONS:
        return None
    return "army" if action == "fortify" else "horse"


@node("world_arbiter")
def world_arbiter(state: SimState, config) -> dict[str, Any]:
    c = _ctx(config)
    r = state["round"]
    lo, hi = state["rounds"][r]
    world = WorldView.load(c.store, state["branch"], day=hi)
    intents = state.get("intents", [])
    letters = [i for i in intents if i.get("action") == "send_letter"]  # carried by courier, not resolved (news.py)
    intents = [i for i in intents if i.get("action") != "send_letter"]
    from srd import catalogue, homebrew
    layer = catalogue.homebrew(homebrew.overlay_entries(c.store))  # homebrew creatures' CR counts in clashes
    if not intents:
        result = ArbiterResult(events=[])
    elif c.mock:
        with layer:
            result = mock.arbiter(intents, world, day=hi, seed=state["seed"], round_no=r)
    else:
        # Related intents are resolved together, unrelated ones separately: smaller prompts and replies, and groups
        # run side by side when LLM_CONCURRENCY allows.
        groups = prompts.arbiter_groups(intents, world)
        with layer:  # built here: the homebrew layer is a ContextVar, which worker threads don't inherit
            dates = Dates.of(world)
            users = [prompts.arbiter_user(g, world, hi, dates) for g in groups]

        def resolve(user: str) -> list[WorldEventDraft]:
            return c.llm().structured(prompts.ARBITER_SYSTEM, user, ArbiterResult, temperature=0.4, kind="arbiter").events

        with ThreadPoolExecutor(max_workers=max(1, min(len(groups), _parallel("arbiter")))) as pool:
            result = ArbiterResult(events=[d for evs in pool.map(resolve, users) for d in evs])

    drafts = list(result.events)
    # Time-driven goal clocks (the faction keeps working off-screen)
    for a in state.get("active_agents", []):
        for gid, ticks in a.get("goal_ticks", {}).items():
            g = world.get(gid)
            if not g:
                continue
            drafts.append(WorldEventDraft(
                title=f"{world.name(g['owner'])} advances '{g['name']}'",
                summary=f"Off-screen, {world.name(g['owner'])} quietly moves {g['name'].lower()} forward.",
                event_type="goal_progress", day=hi, actor_ids=[g["owner"]],
                target_ids=[g["target"]] if g.get("target") else [], visibility="secret",
                goal_progress={gid: ticks}, witnesses=[g["owner"]]))

    span = max(1, hi - lo)
    for i, d in enumerate(drafts):
        d.day = min(hi, max(lo + 1, lo + 1 + (i * span) // max(1, len(drafts))))
    # Nobody acts on a far-off place before they could get there: set out at the round's start, arrive, then act.
    # The pace comes from what the actor set out to do (journey_pace). Late arrivals land after this round.
    trav = travel.for_world(world)
    action_of = {i["agent_id"]: i.get("action") for i in intents}
    journeys: dict[int, dict[str, Any]] = {}
    for i, d in enumerate(drafts):
        if d.event_type in ("goal_progress", "goal_achieved") or not d.actor_ids:
            continue
        dest = d.location_id if world.get(d.location_id) else next((t for t in d.target_ids if world.get(t)), None)
        action = next((action_of[a] for a in [*d.from_intents, d.actor_ids[0]] if a in action_of), None)
        pace = journey_pace(world, d, action, dest)
        days = trav.days(d.actor_ids[0], dest, pace) if dest and pace else 0
        if days and lo + days > d.day:
            d.day = lo + days
            what = {"army": "A march", "horse": "A ride"}.get(pace, "A journey")
            d.summary = f"{d.summary.rstrip()} ({what} of {days} day{'s' if days != 1 else ''}.)"
            journeys[i] = {"days": days, "pace": pace}
    m = Mutator(world, state["session_label"], (state["seed"], "round", r))
    hosts: list[dict[str, Any]] = []  # what companies did this round (simulation.warfare)
    warfare.send_armies(m, trav, world, drafts, journeys, lo, action_of, hosts)
    reports = []
    known_events = {e["@id"] for e in world.of_type("Event")}
    for i, d in enumerate(drafts):
        d.goal_progress = capped_goal_progress(world, m, d)
        if d.event_type == "goal_progress" and not d.goal_progress and i >= len(result.events):
            continue  # an off-screen tick with nothing left to add: the last step needs a victory
        rep = m.apply_event(d, i, caused_by_ok=known_events)
        action = next((action_of[a] for a in [*d.from_intents, *d.actor_ids[:1]] if a in action_of), None)
        warfare.battle(m, trav, world, d, rep, action, hosts)
        warfare.recruit(m, world, d, action, hosts)
        reports.append({**rep, "round": r, "day": d.day, "summary": d.summary, "event_type": d.event_type,
                        "visibility": d.visibility, "caused_by": d.caused_by, "actors": d.actor_ids,
                        "targets": d.target_ids, "travel": journeys.get(i), "action": action})
    # Completed clocks trigger concrete consequences
    for rep in list(reports):
        for gr in rep["goals"]:
            if gr["status"] != "achieved":
                continue
            g = m.cur(gr["goal"])
            tgt = g.get("target")
            cc = []
            shifts = []
            if takes_control(g):
                # Finished only by a win or with the target already held (capped_goal_progress): hand it over
                # unless the winning event already did
                if side_of(world, holder(m, tgt, rep["day"])) != side_of(world, g["owner"]):
                    cc = [ControlChange(target_id=tgt, new_controller_id=g["owner"],
                                        kind="OWNS" if tgt.startswith("Item/") else "CONTROLS")]
            elif tgt and tgt.startswith(AGENTISH):
                shifts = [RelationshipShift(from_id=tgt, to_id=g["owner"], delta=-25, reason=g["name"])]
            fin = WorldEventDraft(
                title=f"{world.name(g['owner'])} achieves '{g['name']}'",
                summary=g.get("description") or g["name"], event_type="goal_achieved", day=rep["day"],
                actor_ids=[g["owner"]], target_ids=[tgt] if tgt else [], visibility="public",
                caused_by=rep["event"], control_changes=cc, relationship_shifts=shifts,
                witnesses=[g["owner"]] + ([tgt] if tgt and tgt.startswith(AGENTISH) else []))
            frep = m.apply_event(fin, 1000 + len(reports), caused_by_ok=known_events | {rep["event"]})
            reports.append({**frep, "round": r, "day": fin.day, "summary": fin.summary, "event_type": fin.event_type,
                            "visibility": "public", "caused_by": rep["event"], "actors": fin.actor_ids,
                            "targets": fin.target_ids})

    # Countdowns whose day came this round: the day is recorded, and it is the DM's to say how it went
    from graph.countdowns import due_in
    for cd in due_in(world, lo, hi):
        actors = [a for a in cd.get("actors", []) if m.exists(a)]
        d = WorldEventDraft(title=cd["name"], summary=cd.get("description") or f"The day of {cd['name']} has come.",
                            event_type="world", day=cd["due_day"], actor_ids=actors, location_id=cd.get("location"),
                            visibility=cd.get("visibility") or "public",
                            witnesses=[a for a in actors if a.startswith(AGENTISH)])
        crep = m.apply_event(d, 3000 + len(reports), caused_by_ok=known_events)
        m.put({**(m.cur(cd["@id"]) or cd), "status": "due", "source_event": crep["event"]})
        reports.append({**crep, "round": r, "day": d.day, "summary": d.summary, "event_type": d.event_type,
                        "visibility": d.visibility, "caused_by": None, "actors": d.actor_ids, "targets": [],
                        "countdown": cd["@id"]})

    def clash(d: WorldEventDraft) -> dict[str, Any]:
        crep = m.apply_event(d, 2000 + len(reports), caused_by_ok=known_events)
        reports.append({**crep, "round": r, "day": d.day, "summary": d.summary, "event_type": d.event_type,
                        "visibility": d.visibility, "caused_by": None, "actors": d.actor_ids, "targets": d.target_ids})
        return crep

    economy.set_out(m, trav, lo, hosts, world)  # caravans set out with a load for a market or home
    quests.adventure(m, trav, world, lo, hi, state["seed"], r, clash, hosts)  # adventuring parties go after lairs
    warfare.intercepts(m, trav, world, lo, hi, clash, hosts)
    spies.report(m, trav, world, lo, hi, reports, hosts)  # what spy rings saw of the round's events
    spies.hunt(m, trav, world, lo, hi, reports, state["seed"], r, clash, hosts)
    with catalogue.homebrew(homebrew.overlay_entries(c.store)):  # new tenants may be homebrew creatures
        dungeons.live(m, trav, world, lo, hi, state["seed"], r, reports, clash, hosts)  # raids, scattering, restocking
    economy.step(m, trav, world, lo, hi, state["seed"], r, reports, clash, hosts)  # trade, fortunes, taxes, upkeep
    reports += news.send_letters(m, world, trav, letters, lo, state["seed"], r)  # after spies: they read them apart
    c.store.upsert(m.docs(), state["branch"],
                   f"[forecast] world_arbiter round {r + 1} (days {lo}–{hi}): {len(intents)} intents → {len(reports)} events"
                   + (f", {len(letters)} letters" if letters else ""))
    return {"event_reports": reports, "round_event_ids": [x["event"] for x in reports],
            "_message": f"Resolved {len(intents)} intents into {len(reports)} world events",
            "_data": {"events": [x["title"] for x in reports], "companies": hosts}}


def _norm(x: str | None) -> str:
    return " ".join((x or "").lower().replace("_", " ").replace("-", " ").split())


def _rumor_event(world: WorldView, ref: str | None, events: list[dict]) -> dict | None:
    """The event a rumor is about: its id, else an id or title close to one of this round's rumoured events (a model
    sometimes gives the title, or drops the ``Event/`` prefix)."""
    ev = world.get(ref) if ref else None
    if ev and ev.get("@type") == "Event":
        return ev
    want = _norm(ref)
    for e in events:
        if want and want in (_norm(e["@id"]), _norm(e["@id"].split("/", 1)[-1]), _norm(e.get("name"))):
            return e
    return events[0] if len(events) == 1 else None


def _rumor_venue(world: WorldView, ref: str | None, ev: dict | None) -> dict | None:
    """Where a rumor is heard: a Location by id, else by name (or id without its prefix), else the event's own place."""
    venue = world.get(ref) if ref else None
    if venue and venue.get("@type") == "Location":
        return venue
    want = _norm(ref)
    if want:
        for loc in world.of_type("Location"):
            if want in (_norm(loc["@id"].split("/", 1)[-1]), _norm(loc.get("name"))):
                return loc
    place = world.get((ev or {}).get("location"))
    return place if place and place.get("@type") == "Location" else None


RUMOR_NEAR = 4  # an event's news is first heard in this many of the nearest settlements (and taverns) to it
VENUE_TYPES = ("tavern", "inn", "hamlet", "village", "town", "city", "capital", "district")


def rumor_venues(world: WorldView, trav, events: list[dict], k: int = RUMOR_NEAR) -> dict[str, list[str]]:
    """Where each event's rumor may be heard: the ``k`` places that hear news nearest to where it happened (news
    spreads outward from there, not to a far town). An event with no place to measure from gets none (any venue)."""
    from atlas.travel import haversine_km
    venues = [(l["@id"], trav.coords(l["@id"])) for l in world.of_type("Location") if l.get("location_type") in VENUE_TYPES]
    venues = [(i, c) for i, c in venues if c]
    out: dict[str, list[str]] = {}
    for e in events:
        origin = e.get("location") or next(iter(e.get("targets") or []), None) or next(iter(e.get("actors") or []), None)
        at = trav.coords(origin) if origin else None
        out[e["@id"]] = [i for i, c in sorted(venues, key=lambda v: (haversine_km(at, v[1]), v[0]))[:k]] if at else []
    return out


@node("propagate_rumors")
def propagate_rumors(state: SimState, config) -> dict[str, Any]:
    c = _ctx(config)
    r = state["round"]
    lo, hi = state["rounds"][r]
    world = WorldView.load(c.store, state["branch"], day=hi)
    ids = list(state.get("round_event_ids", []))
    if r == 0:
        ids = [p["event"] for p in state.get("party_reports", [])] + ids
    events = [world.get(i) for i in ids if world.get(i)]
    events = [e for e in events if e.get("visibility") in ("public", "leaked")]
    trav = travel.for_world(world)
    near = rumor_venues(world, trav, events)
    if not events:
        batch = RumorBatch(rumors=[])
    elif c.mock:
        batch = mock.rumors(events, world, seed=state["seed"], round_no=r)
    else:
        batch = c.llm().structured(prompts.RUMOR_SYSTEM, prompts.rumor_user(events, world, near, Dates.of(world)),
                                   RumorBatch, kind="rumors")

    m = Mutator(world, state["session_label"], (state["seed"], "rumor", r))
    out = []
    dropped = []
    for i, rd in enumerate(batch.rumors):
        ev = _rumor_event(world, rd.about_event, events)
        venue = _rumor_venue(world, rd.location_id, ev)
        if ev and near.get(ev["@id"]) and (not venue or venue["@id"] not in near[ev["@id"]]):
            venue = world.get(near[ev["@id"]][0])  # heard far off: it's heard nearest the event first
        if not ev or not venue:
            dropped.append(f"{rd.about_event} @ {rd.location_id}")
            continue
        # News travels with merchants and riders: a far tavern hears of it days later (maybe after this round)
        origin = ev.get("location") or next(iter(ev.get("targets") or ev.get("actors") or []), None)
        day = (ev.get("in_world_start") or lo) + max(1, trav.days(origin, venue["@id"], "rumor"))
        doc = b.rumor(rd.text, rd.dialogue, location=venue["@id"], accuracy=rd.accuracy, day=day,
                      about_event=ev["@id"], speaker=rd.speaker, session=state["session_label"],
                      salt=(state["seed"], r, i))
        doc["source_event"] = ev["@id"]
        m.put(doc)
        out.append(doc["@id"])
        # Locals now believe the rumor — and therefore believe the event happened (for next round)
        for ch in world.of_type("Character"):
            if ch.get("location") == venue["@id"] and ch["@id"] not in ev.get("actors", []):
                m.learn(ch["@id"], doc["@id"], day, ev["@id"], kind="BELIEVES", conf=0.6)
                m.learn(ch["@id"], ev["@id"], day, ev["@id"], kind="BELIEVES",
                        conf=0.7 if rd.accuracy == "True" else 0.4)
    onward = news.onward(m, world, trav, out, lo, hi, state["seed"], r, state["session_label"])
    if dropped:
        log.warning("propagate_rumors round %s dropped %s of %s rumors (no such event or place): %s",
                    r + 1, len(dropped), len(batch.rumors), "; ".join(dropped[:10]))
    c.store.upsert(m.docs(), state["branch"], f"[forecast] propagate_rumors round {r + 1}: {len(out)} rumors"
                   + (f", {len(onward)} passed on" if onward else ""))
    return {"rumor_ids": out + onward, "round": r + 1,
            "_message": f"{len(out)} rumors spread to taverns and settlements"
                        + (f", {len(onward)} passed on to further towns" if onward else "")
                        + (f" ({len(dropped)} dropped: no such event or place)" if dropped else ""),
            "_data": {"rumors": len(out), "onward": len(onward), "dropped": dropped}}


def _more_rounds(state: SimState) -> str:
    return "select_active_agents" if state.get("round", 0) < len(state["rounds"]) else "finalize"


@node("finalize")
def finalize(state: SimState, config) -> dict[str, Any]:
    c = _ctx(config)
    req = state["request"]
    report = {
        "request": req,
        "party_actions": state.get("party_reports", []),
        "activations": state.get("activations", []),
        "intents": state.get("all_intents", []),
        "events": state.get("event_reports", []),
        "rumors": state.get("rumor_ids", []),
        "violations": state.get("violations", []),
        "rounds": state["rounds"],
    }
    run_doc = {
        "@type": "ForecastRun", "@id": f"ForecastRun/{to_branch_id(state['branch'])}",
        "uid": to_branch_id(state["branch"]), "branch": state["branch"], "base_branch": req["base_branch"],
        "base_commit": state.get("base_commit"), "session_label": state["session_label"],
        "session_number": req["session_number"], "start_day": req["start_day"],
        "end_day": req["end_day"] + req.get("forecast_days", 7), "summary": req["session_summary"],
        "created_at": datetime.now(timezone.utc).isoformat(), "status": "complete",
        "mock_llm": c.mock, "report_json": json.dumps(report, default=str),
    }
    c.store.upsert([run_doc], state["branch"], "[forecast] finalize: forecast report")
    return {"_message": f"Forecast complete: {len(report['events'])} off-screen events, {len(report['rumors'])} rumors",
            "_data": {"events": len(report["events"]), "rumors": len(report["rumors"])}}


# =========================================================================== graph
def build_graph():
    g = StateGraph(SimState)
    for fn in (fork_canon, apply_session_delta, select_active_agents, run_agent_turns, world_arbiter,
               propagate_rumors, finalize):
        g.add_node(fn.__name__, fn)
    # A fresh run starts at fork_canon; a resumed one at the node after its last checkpoint.
    g.add_conditional_edges(START, lambda s: s.get("resume_at") or "fork_canon",
                            [fn.__name__ for fn in (fork_canon, apply_session_delta, select_active_agents,
                                                    run_agent_turns, world_arbiter, propagate_rumors, finalize)])
    g.add_edge("fork_canon", "apply_session_delta")
    g.add_edge("apply_session_delta", "select_active_agents")
    g.add_edge("select_active_agents", "run_agent_turns")
    g.add_edge("run_agent_turns", "world_arbiter")
    g.add_edge("world_arbiter", "propagate_rumors")
    g.add_conditional_edges("propagate_rumors", _more_rounds, ["select_active_agents", "finalize"])
    g.add_edge("finalize", END)
    return g.compile()


GRAPH = build_graph()


def plan_rounds(end_day: int, forecast_days: int, s: Settings) -> list[list[int]]:
    n = max(1, min(s.max_rounds, math.ceil(forecast_days / max(1, s.round_length_days))))
    step = forecast_days / n
    bounds = [end_day + round(step * i) for i in range(n + 1)]
    return [[bounds[i], bounds[i + 1]] for i in range(n)]


def branch_name(session_number: int, now: datetime | None = None) -> str:
    """``forecast/session-14-20261127t134925-3f9a``: readable, sorts by time, and the random tail keeps two forecasts
    started in the same second (a double-clicked Run, a re-run, a test) from asking for the same branch."""
    now = now or datetime.now(timezone.utc)
    return f"forecast/session-{session_number}-{now.strftime('%Y%m%dt%H%M%S')}-{next(_BRANCH_TAIL) % 0x10000:04x}"


# A counter from a random start: never repeats within a process (a double-clicked Run, a test loop), and two processes
# only collide if they also land on the same second and the same 1-in-65536 value.
_BRANCH_TAIL = itertools.count(int.from_bytes(os.urandom(2), "big"))


def run_sync(run: Run, store: GraphStore | None = None, settings: Settings | None = None, *,
             resume: bool = False) -> dict[str, Any]:
    s = settings or get_settings()
    store = store or get_store()
    req = ForecastRequest(**run.request)
    if resume:
        if not (run.mine and run.status == "queued"):  # not already claimed by resume_forecast()
            run = registry.claim(run.id)
        if not run.next_step:
            raise RuntimeError(f"Run {run.id} has no checkpoint to resume from")
        state: SimState = {**run.checkpoint["state"], "resume_at": run.next_step}  # type: ignore[index]
        registry.emit(run.id, "resume", "resume", f"Resuming from {run.next_step}", {"next": run.next_step})
    else:
        state = {
            "run_id": run.id, "request": req.model_dump(), "branch": run.branch,
            "session_label": f"forecast/session-{req.session_number}",
            "seed": req.seed if req.seed is not None else req.session_number,
            "rounds": plan_rounds(req.end_day, req.forecast_days, s), "round": 0,
        }
    registry.set_status(run, "running")
    beating = registry.heartbeat(run)  # tells other processes this run is alive, even during long model calls
    try:
        final = GRAPH.invoke(state, {"configurable": {"ctx": Ctx(store, s)}, "recursion_limit": 200})
        result = {"branch": run.branch, "events": len(final.get("event_reports", [])),
                  "rumors": len(final.get("rumor_ids", []))}
        registry.set_status(run, "complete", result=result)
        registry.emit(run.id, "complete", "complete", "Forecast ready", result)
        return final
    except Exception as e:  # surface to UI, keep branch (and checkpoint) for inspection or a resume
        log.exception("Forecast %s failed", run.id)
        registry.set_status(run, "failed", error=f"{type(e).__name__}: {e}")
        registry.emit(run.id, "error", "error", run.error, {"trace": traceback.format_exc()[-2000:],
                                                          "next": run.next_step})
        raise
    finally:
        beating.set()


def start_forecast(req: ForecastRequest) -> Run:
    store = get_store().bound()  # keep writing to this campaign even if the user switches
    run = registry.create(branch_name(req.session_number), req.model_dump(), campaign=store.db)
    auth.spawn(lambda: _safe(run, store), f"forecast-{run.id}")  # as whoever started it
    return run


def resume_forecast(run_id: str) -> Run:
    """Continue an interrupted or failed run from the node after its last checkpoint, on its own campaign."""
    run = registry.claim(run_id)  # RunBusy if another live process has it; KeyError / ValueError otherwise
    base = get_store()
    store = GraphStore(base.s, run.campaign) if run.campaign else base.bound()
    auth.spawn(lambda: _safe(run, store, resume=True), f"forecast-{run.id}")
    return run


def _safe(run: Run, store: GraphStore | None = None, resume: bool = False) -> None:
    try:
        run_sync(run, store, resume=resume)
    except Exception as e:  # noqa: BLE001 - run_sync records failures; this catches ones before it could start
        if run.status in ("queued", "running"):
            log.exception("Forecast %s could not start", run.id)
            registry.set_status(run, "failed", error=f"{type(e).__name__}: {e}")
            registry.emit(run.id, "error", "error", run.error, {"next": run.next_step})
