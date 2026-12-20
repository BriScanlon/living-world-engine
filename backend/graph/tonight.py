"""The Session screen's view of the world (#245): where the party is today, who's there with a line the DM keeps to
themselves, what's said there, and the maps made of it.

Pure reads of one ``WorldView`` on canon's today. "Inside" a place is the place and every place within it (any
depth), so the party in a town sees the town's people; the party in a tavern sees the tavern's.
"""
from __future__ import annotations

from typing import Any

from graph.world import WorldView

SECRET_DAYS = 30  # a secret event older than this is no longer what's on their mind
VERB = {"WANTS": "Wants", "NEEDS": "Needs", "FEARS": "Fears"}
MAX_PEOPLE = 40
MAX_RUMOURS = 6


def inside(w: WorldView, place: str) -> set[str]:
    """``place`` and every Location within it."""
    kids: dict[str, list[str]] = {}
    for loc in w.of_type("Location"):
        if loc.get("parent"):
            kids.setdefault(loc["parent"], []).append(loc["@id"])
    out, todo = set(), [place]
    while todo:
        p = todo.pop()
        if p not in out:
            out.add(p)
            todo.extend(kids.get(p, []))
    return out


def ancestors(w: WorldView, place: str) -> list[str]:
    """The places holding ``place``, nearest first."""
    out: list[str] = []
    cur = (w.get(place) or {}).get("parent")
    while cur and cur not in out and w.get(cur):
        out.append(cur)
        cur = w.get(cur).get("parent")
    return out


def secret_line(w: WorldView, who: str) -> str | None:
    """One line for the DM about someone: what they're up to (their top goal), else a secret they were part of lately,
    else what they most want or fear."""
    goals = sorted(w.goals_of(who), key=lambda g: -(g.get("priority") or 0))
    if goals:
        return goals[0]["name"]
    recent = [e for e in w.of_type("Event") if e.get("visibility") == "secret" and who in (e.get("actors") or [])
              and (e.get("in_world_start") or 0) >= w.day - SECRET_DAYS]
    if recent:
        e = max(recent, key=lambda e: e.get("in_world_start") or 0)
        return e.get("name") or e.get("summary")
    for d in w.desires_of(who):
        what = w.name(d["target_id"]) if d.get("target_id") and w.get(d["target_id"]) else d.get("target_text")
        if what:
            return f"{VERB.get(d['kind'], d['kind'].title())} {what}"
    return None


def tonight(w: WorldView, place: str | None) -> dict[str, Any]:
    """What the Session screen shows for the party at ``place`` (None: the party is nowhere the world knows)."""
    from atlas import party as party_mod
    marks = party_mod.view(w)
    place = place or marks.where
    if not place or not w.get(place):
        return {"day": w.day, "place": None, "here": [], "creatures": [], "rumours": [], "maps": []}
    d = w.get(place)
    inner = inside(w, place)
    members = {c["@id"] for c in w.of_type("Character") if marks.party and c.get("faction") == marks.party["@id"]}
    ctl = w.controller_of(place) or next((w.controller_of(a) for a in ancestors(w, place) if w.controller_of(a)), None)
    ref = lambda i: {"id": i, "name": w.name(i)} if i and w.get(i) else None  # noqa: E731
    people = [c for c in w.of_type("Character") if c.get("location") in inner and c["@id"] not in members]
    people.sort(key=lambda c: (c.get("location") != place, c["name"]))
    held = [place, *ancestors(w, place)]
    return {
        "day": w.day,
        "place": {"id": place, "name": d["name"], "kind": d.get("location_type"), "controller": ref(ctl),
                  "within": [ref(a) for a in held[1:]]},
        "party": {"id": marks.party["@id"], "name": marks.party["name"],
                  "members": [ref(m) for m in sorted(members, key=w.name)]} if marks.party else None,
        "here": [{"id": c["@id"], "name": c["name"], "role": c.get("role"), "faction": ref(c.get("faction")),
                  "where": None if c.get("location") == place else ref(c.get("location")),
                  "secret": secret_line(w, c["@id"])} for c in people[:MAX_PEOPLE]],
        "creatures": [{"id": m["@id"], "name": m["name"], "count": m.get("count"), "challenge": m.get("challenge"),
                       "where": None if m.get("location") == place else ref(m.get("location"))}
                      for m in w.of_type("Monster") if m.get("location") in inner],
        "rumours": [{"id": r["@id"], "dialogue": r.get("dialogue") or r.get("text"), "accuracy": r.get("accuracy"),
                     "speaker": ref(r.get("speaker"))}
                    for r in sorted((r for r in w.of_type("Rumor") if r.get("location") in inner),
                                    key=lambda r: -(r.get("in_world_start") or 0))[:MAX_RUMOURS]],
        # this place's maps first, then the maps of the places holding it (the town's, the district's)
        "maps": [{"id": m["@id"], "name": m["name"], "kind": m.get("kind"), "vtt_map_id": m["vtt_map_id"],
                  "place": ref(m.get("place")),
                  "thumb": f"/api/vtt/media/{m['thumb_path']}" if m.get("thumb_path") else None}
                 for p in held for m in w.of_type("Map") if m.get("place") == p],
    }
