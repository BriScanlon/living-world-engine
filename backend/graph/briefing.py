"""The 4-part DM briefing: a semantic diff of ``base`` (canon) vs a forecast branch.

1. Direct ripple effects   — Party action -> affected node -> NPC reaction chains
2. Off-screen events        — chronological log of autonomous moves
3. Relationship & motivation shifts — trust before/after, goals, desires, control, knowledge
4. Tavern rumors & hooks    — filterable by location / accuracy
"""
from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

from graph.store import GraphStore, to_branch_id
from graph.world import WorldView

IGNORE_FIELDS = {"@id", "@type"}


def _strip(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if k not in IGNORE_FIELDS}


def load_run(world: WorldView, branch: str) -> dict[str, Any] | None:
    doc = world.all.get(f"ForecastRun/{to_branch_id(branch)}")
    if not doc:
        return None
    out = dict(doc)
    out["report"] = json.loads(doc.get("report_json") or "{}")
    out.pop("report_json", None)
    return out


def intent_for(ev: dict[str, Any], intents: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The intent an event came of, latest round first: an actor's intent answering what the event answers
    (``caused_by``; both empty counts), else an actor's intent at one of its targets."""
    actors = ev.get("actors") or []
    for it in reversed(intents):
        if it.get("agent_id") in actors and it.get("responding_to") == ev.get("caused_by"):
            return it
    for it in reversed(intents):
        if it.get("agent_id") in actors and it.get("target_id") and it.get("target_id") in (ev.get("targets") or []):
            return it
    return None


def why_of(ev: dict[str, Any], intents: list[dict[str, Any]], docs: dict[str, dict], name) -> dict[str, Any] | None:
    """Why an event happened, as the forecast recorded it: the actor's intent (action, reasoning, the goal it served,
    what it answered) and what that actor knew that day of the things it acted on (its KNOWS/BELIEVES marks of the
    targets, the place and the event it answered, held on the event's day). None when nothing was recorded."""
    it = intent_for(ev, intents)
    agent = it["agent_id"] if it else None
    day = ev.get("in_world_start") or 0
    about = [*(ev.get("targets") or []), ev.get("location"), ev.get("caused_by"), (it or {}).get("target_id")]
    about = [a for a in dict.fromkeys(about) if a]
    knew = []
    if agent:
        for k in docs.values():
            if (k.get("@type") == "EpistemicEdge" and k.get("agent_id") == agent and k.get("fact_or_event_id") in about
                    and (k.get("in_world_start") or 0) <= day
                    and (k.get("in_world_end") is None or k["in_world_end"] > day)):
                knew.append({"id": k["fact_or_event_id"], "name": name(k["fact_or_event_id"]), "kind": k["kind"],
                             "confidence": k.get("confidence"), "since": k.get("in_world_start")})
        knew.sort(key=lambda x: (x["since"] or 0, x["name"] or ""))
    caused = ev.get("caused_by") or (it or {}).get("responding_to")
    if not it and not caused:
        return None
    goal = (it or {}).get("advances_goal_id")
    return {
        "agent": {"id": agent, "name": name(agent)} if agent else None,
        "action": (it or {}).get("action"),
        "reasoning": (it or {}).get("reasoning"),
        "round": (it or {}).get("round"),
        "goal": {"id": goal, "name": name(goal)} if goal else None,
        "answering": {"id": caused, "title": name(caused)} if caused else None,
        "knew": knew,
    }


def trail_of(rumor: dict[str, Any], docs: dict[str, dict], name) -> list[dict[str, Any]]:
    """The towns a passed-on rumour came through (``heard_from``, simulation.news), first telling first; empty for one
    heard where it began. Each: the rumour, where and on what day it was heard."""
    out, seen = [], {rumor["@id"]}
    prev = rumor.get("heard_from")
    while prev and prev not in seen and len(out) < 20:
        seen.add(prev)
        d = docs.get(prev)
        if not d:
            break
        loc = d.get("location")
        out.append({"id": prev, "place": {"id": loc, "name": name(loc)} if loc else None, "day": d.get("in_world_start")})
        prev = d.get("heard_from")
    return out[::-1]


def build_briefing(store: GraphStore, base: str, compare: str) -> dict[str, Any]:
    bw = WorldView(store.all_documents(base))
    cw = WorldView(store.all_documents(compare))
    run = load_run(cw, compare)
    report = (run or {}).get("report", {})
    name = cw.name

    added = [cw.all[i] for i in cw.all.keys() - bw.all.keys()]
    changed = [cw.all[i] for i in cw.all.keys() & bw.all.keys() if _strip(cw.all[i]) != _strip(bw.all[i])]
    removed = [bw.all[i] for i in bw.all.keys() - cw.all.keys()]

    intents = report.get("intents", [])

    def reasoning_for(ev: dict) -> str | None:
        it = intent_for(ev, intents)
        return it.get("reasoning") if it else None

    maps_at: dict[str, int] = defaultdict(int)
    for m in cw.of_type("Map"):
        if m.get("place"):
            maps_at[m["place"]] += 1

    def place_of(ev: dict) -> dict[str, Any] | None:
        """Where an event happened, for "Open in VTT": its location, else a place it targets, else where its target
        stands (a person's location, a faction's headquarters)."""
        refs = [ev.get("location"), *ev.get("targets", [])]
        refs += [(cw.all.get(t) or {}).get("location") or (cw.all.get(t) or {}).get("headquarters")
                 for t in ev.get("targets", [])]
        pid = next((r for r in refs if r and (cw.all.get(r) or {}).get("@type") == "Location"), None)
        return {"id": pid, "name": name(pid), "maps": maps_at.get(pid, 0)} if pid else None

    def ev_brief(ev: dict) -> dict[str, Any]:
        return {
            "place": place_of(ev),
            "id": ev["@id"], "title": ev["name"], "summary": ev.get("summary"), "day": ev.get("in_world_start"),
            "event_type": ev.get("event_type"), "visibility": ev.get("visibility"),
            "actors": [{"id": a, "name": name(a)} for a in ev.get("actors", [])],
            "targets": [{"id": t, "name": name(t)} for t in ev.get("targets", [])],
            "location": {"id": ev["location"], "name": name(ev["location"])} if ev.get("location") else None,
            "caused_by": {"id": ev["caused_by"], "title": name(ev["caused_by"])} if ev.get("caused_by") else None,
            "reasoning": reasoning_for(ev),
            "why": why_of(ev, intents, cw.all, name),
        }

    new_events = sorted((d for d in added if d["@type"] == "Event"),
                        key=lambda d: (d.get("in_world_start") or 0, d["name"]))
    children: dict[str, list[dict]] = defaultdict(list)
    for ev in new_events:
        if ev.get("caused_by"):
            children[ev["caused_by"]].append(ev)

    def tree(ev: dict, depth: int = 0) -> dict[str, Any]:
        node = ev_brief(ev)
        node["reactions"] = [tree(c, depth + 1) for c in children.get(ev["@id"], [])] if depth < 4 else []
        return node

    # ---------------------------------------------------------------- 1. ripples
    activations = report.get("activations", [])
    ripples = []
    for pa in [e for e in new_events if e.get("event_type") == "party_action"]:
        node = tree(pa)
        targets = set(pa.get("targets", [])) | ({pa["location"]} if pa.get("location") else set())
        woken = [a for a in activations if a.get("round") == 0 and a.get("path") and
                 any(name(t) == a["path"][0] for t in targets)]
        node["affected"] = [{"id": t, "name": name(t), "type": t.split("/")[0]} for t in sorted(targets)]
        node["woken"] = [{"id": a["id"], "name": a["name"], "distance": a["distance"], "path": a["path"]}
                         for a in woken]
        ripples.append(node)

    # ---------------------------------------------------------------- 2. off-screen log
    offscreen = [ev_brief(e) for e in new_events if e.get("event_type") != "party_action"]

    # ---------------------------------------------------------------- 3. shifts
    def active_rels(w: WorldView) -> dict[tuple[str, str], dict]:
        return {(e["from_id"], e["to_id"]): e for e in w.all.values()
                if e["@type"] == "RelationshipEdge" and e.get("in_world_end") is None}

    br, cr = active_rels(bw), active_rels(cw)
    reasons: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for e in cw.all.values():
        if e["@type"] == "RelationshipEdge" and e["@id"] not in bw.all and e.get("source_event"):
            reasons[(e["from_id"], e["to_id"])].append({
                "day": e.get("in_world_start"), "trust": e["trust_score"], "event": e["source_event"],
                "event_title": name(e["source_event"]), "note": e.get("note")})
    rel_shifts = []
    for pair in sorted(set(br) | set(cr)):
        before, after = br.get(pair), cr.get(pair)
        bt = before["trust_score"] if before else None
        at = after["trust_score"] if after else None
        if bt == at and (before or {}).get("label") == (after or {}).get("label"):
            continue
        rel_shifts.append({
            "from": {"id": pair[0], "name": name(pair[0])}, "to": {"id": pair[1], "name": name(pair[1])},
            "before": bt, "after": at, "delta": (at or 0) - (bt or 0),
            "label_before": (before or {}).get("label"), "label_after": (after or {}).get("label"),
            "history": sorted(reasons.get(pair, []), key=lambda r: r["day"] or 0),
        })
    rel_shifts.sort(key=lambda r: -abs(r["delta"]))

    goals = []
    for g in cw.of_type("Goal") + [cw.all[i] for i in cw.all if cw.all[i]["@type"] == "Goal" and i not in cw.docs]:
        old = bw.all.get(g["@id"])
        if old and _strip(old) == _strip(g):
            continue
        goals.append({
            "id": g["@id"], "name": g["name"], "owner": {"id": g["owner"], "name": name(g["owner"])},
            "is_new": old is None, "clock_before": old["clock_progress"] if old else None,
            "clock_after": g["clock_progress"], "segments": g["clock_segments"],
            "status_before": old.get("status") if old else None, "status_after": g.get("status"),
            "target": {"id": g["target"], "name": name(g["target"])} if g.get("target") else None,
            "description": g.get("description"),
        })
    goals = list({g["id"]: g for g in goals}.values())

    desires = []
    for d in cw.all.values():
        if d["@type"] != "DesireEdge":
            continue
        old = bw.all.get(d["@id"])
        if old is None or (old.get("in_world_end") is None and d.get("in_world_end") is not None):
            desires.append({"id": d["@id"], "agent": {"id": d["from_id"], "name": name(d["from_id"])},
                            "kind": d["kind"], "target": name(d.get("target_id")) if d.get("target_id") else d.get("target_text"),
                            "priority": d.get("priority"), "change": "added" if old is None else "ended",
                            "note": d.get("note")})

    controls = []
    for c in cw.all.values():
        if c["@type"] != "ControlEdge":
            continue
        old = bw.all.get(c["@id"])
        if old is None:
            controls.append({"change": "gained", "holder": name(c["from_id"]), "kind": c["kind"],
                             "target": name(c["target_id"]), "day": c.get("in_world_start"),
                             "event": name(c.get("source_event")) if c.get("source_event") else None})
        elif old.get("in_world_end") is None and c.get("in_world_end") is not None:
            controls.append({"change": "lost", "holder": name(c["from_id"]), "kind": c["kind"],
                             "target": name(c["target_id"]), "day": c.get("in_world_end"),
                             "event": name(c.get("ended_by_event")) if c.get("ended_by_event") else None})
    controls.sort(key=lambda c: (c["day"] or 0))

    knowledge: dict[str, list[dict]] = defaultdict(list)
    for k in cw.all.values():
        if k["@type"] == "EpistemicEdge" and k["@id"] not in bw.all:
            fact = cw.all.get(k["fact_or_event_id"], {})
            if fact.get("@type") == "Rumor":
                continue
            knowledge[k["agent_id"]].append({"fact": name(k["fact_or_event_id"]), "kind": k["kind"],
                                             "confidence": k.get("confidence"), "day": k.get("in_world_start")})
    knowledge_list = [{"agent": {"id": a, "name": name(a)}, "learned": sorted(v, key=lambda x: x["day"] or 0)}
                      for a, v in sorted(knowledge.items(), key=lambda kv: name(kv[0]))
                      if not (cw.get(a) or {}).get("is_party")]

    resources = []
    from simulation.economy import treasury_of
    for f in cw.of_type("Faction"):
        old = bw.all.get(f["@id"])
        if old and (old.get("resources") != f.get("resources") or old.get("treasury") != f.get("treasury")):
            resources.append({"faction": f["name"], "before": old.get("resources"), "after": f.get("resources"),
                              "gp_before": treasury_of(old), "gp_after": treasury_of(f)})

    # fortunes (simulation.economy): places whose prosperity moved, with their band before and after
    from simulation.economy import CARGO_MARGIN, TRADE_NOTE, band, cargo_of, gp_between, prosperity_of
    prosperity = []
    for d in list(cw.of_type("Location")) + list(cw.of_type("Province")):
        old = bw.all.get(d["@id"])
        if old is not None and old.get("prosperity") != d.get("prosperity"):
            a, z = prosperity_of(old), prosperity_of(d)
            prosperity.append({"id": d["@id"], "name": d["name"], "before": a, "after": z,
                               "band_before": band(a), "band_after": band(z)})
    prosperity.sort(key=lambda p: (p["band_before"] == p["band_after"], p["after"] - p["before"], p["name"]))

    def _people(place):
        while place and (cw.all.get(place) or {}).get("parent"):
            place = cw.all[place]["parent"]
        return int((cw.all.get(place) or {}).get("population") or 0)

    trade = [{"caravan": {"id": j["who"], "name": name(j["who"])},
              "from": {"id": j.get("from_place"), "name": name(j.get("from_place"))} if j.get("from_place") else None,
              "to": {"id": j["to_place"], "name": name(j["to_place"])}, "set_out": j["in_world_start"],
              "day": j.get("in_world_end"), "plundered": bool(j.get("ended_by_event")),
              "event": name(j.get("ended_by_event")) if j.get("ended_by_event") else None,
              "gp": round(gp_between(_people(j.get("from_place")), _people(j["to_place"]))
                          + ((cargo_of(j.get("note")) or ("", 0))[1] * (1 if j.get("ended_by_event") else CARGO_MARGIN))),
              **({"cargo": cargo_of(j.get("note"))[0], "load": cargo_of(j.get("note"))[1]} if cargo_of(j.get("note")) else {})}
             for j in cw.all.values() if j["@type"] == "JourneyEdge" and j["@id"] not in bw.all
             and str(j.get("note") or "").startswith(TRADE_NOTE)]
    trade.sort(key=lambda t: (t["day"] or 0, t["caravan"]["name"]))

    # who went where: people, creatures and things somewhere else at the end (graph.presence), with the day they left
    moves = []
    for i, d in cw.all.items():
        if d["@type"] not in ("Character", "Monster", "Item") or d.get("in_world_end") is not None:
            continue
        was, now = (bw.all.get(i) or {}).get("location"), d.get("location")
        if i in bw.all and was != now:
            left = max((p for p in cw.all.values() if p["@type"] == "PresenceEdge" and p.get("who") == i
                        and p["@id"] not in bw.all), key=lambda p: p["in_world_end"], default=None)
            moves.append({"id": i, "name": d["name"], "from": {"id": was, "name": name(was)} if was else None,
                          "to": {"id": now, "name": name(now)} if now else None,
                          "day": left["in_world_end"] if left else None,
                          "event": name(left.get("source_event")) if left and left.get("source_event") else None})
    moves.sort(key=lambda m: (m["day"] or 0, m["name"]))
    # companies: men lost or gained, and marches set out on the branch (graph.companies, simulation.warfare)
    companies = []
    for i, d in cw.all.items():
        if d["@type"] != "Company" or d.get("in_world_end") is not None:
            continue
        old = bw.all.get(i) or {}
        js = sorted((j for j in cw.all.values() if j["@type"] == "JourneyEdge" and j.get("who") == i
                     and j["@id"] not in bw.all), key=lambda j: (j["in_world_start"], j["@id"]))
        if not js and old.get("troops") == d.get("troops") and old.get("location") == d.get("location"):
            continue
        last = js[-1] if js else None
        companies.append({"id": i, "name": d["name"], "faction": {"id": d["faction"], "name": name(d["faction"])} if d.get("faction") else None,
                          "troops_before": old.get("troops"), "troops": d.get("troops"),
                          "marches": [{"to": {"id": j["to_place"], "name": name(j["to_place"])}, "set_out": j["in_world_start"],
                                       "arrives": j["in_world_end"], "note": j.get("note")} for j in js],
                          "to": {"id": d["location"], "name": name(d["location"])} if d.get("location") else None,
                          "arrives": last["in_world_end"] if last else None})
    companies.sort(key=lambda c: c["name"])
    deaths = [{"id": d["@id"], "name": d["name"], "day": d["in_world_end"], "event": name(d.get("ended_by_event"))}
              for d in changed if d["@type"] in ("Character", "Monster") and d.get("in_world_end") is not None
              and bw.all[d["@id"]].get("in_world_end") is None]

    # ---------------------------------------------------------------- 4. rumors
    rumors = sorted(({
        "id": r["@id"], "text": r.get("text"), "dialogue": r.get("dialogue"), "speaker": r.get("speaker"),
        "accuracy": r.get("accuracy"), "day": r.get("in_world_start"),
        "location": {"id": r["location"], "name": name(r["location"])},
        "place": {"id": r["location"], "name": name(r["location"]), "maps": maps_at.get(r["location"], 0)},
        "about_event": {"id": r["about_event"], "title": name(r["about_event"])} if r.get("about_event") else None,
        "hops": r.get("hops") or 0,  # 0: heard near the event; more: passed on town to town (simulation.news)
        "trail": trail_of(r, cw.all, name),
    } for r in added if r["@type"] == "Rumor"), key=lambda r: (r["day"] or 0, r["location"]["name"]))

    # what of this forecast is already canon (merged whole, or ticked events cherry-picked): its own events, by the
    # session label they carry, that the base now holds too
    label = (run or {}).get("session_label")
    in_canon = sum(1 for i, d in bw.all.items() if d["@type"] == "Event" and label and d.get("source_session") == label
                   and i in cw.all) if label else 0

    return {
        "base": base, "compare": compare, "run": {k: v for k, v in (run or {}).items() if k != "report"} or None,
        "in_canon": in_canon,
        "stats": {"added": len(added), "changed": len(changed), "removed": len(removed),
                  "events": len(new_events), "rumors": len(rumors),
                  "violations": len(report.get("violations", []))},
        "ripples": ripples,
        "offscreen": offscreen,
        "shifts": {"relationships": rel_shifts, "goals": goals, "desires": desires, "controls": controls,
                   "knowledge": knowledge_list, "resources": resources, "deaths": deaths, "moves": moves,
                   "companies": companies, "prosperity": prosperity, "trade": trade},
        "rumors": rumors,
        "activations": activations,
        "intents": report.get("intents", []),
        "violations": report.get("violations", []),
        "rounds": report.get("rounds", []),
    }
