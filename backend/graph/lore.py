"""Replace what the New World wizard invented for a place with the DM's own lore.

The wizard (``wizard/builder.py``, commits ``[setup] ...``, ``source_session`` ``setup/...``) fills a starting town
with made-up districts, notables, factions, their goals and rumors. When the DM brings their own setting for that town
(ingested notes), :func:`generated_at` finds what the wizard made there and :func:`replace_generated` ends it on a day:
facts are never deleted, so the history still shows what was there before.

Kept: the place itself, the party and its members, anything not made by the wizard (ingested lore, the DM's own
marks and maps, forecasts), and events (they happened).
"""
from __future__ import annotations

from typing import Any

from graph import builders as b
from graph.store import GraphStore
from graph.world import WorldView

WIZARD = "setup/"
EDGES = {"DesireEdge": ("from_id", "target_id"), "ControlEdge": ("from_id", "target_id"),
         "RelationshipEdge": ("from_id", "target_id"), "EpistemicEdge": ("agent_id", "fact_or_event_id")}


def _wizard(d: dict[str, Any]) -> bool:
    return str(d.get("source_session") or "").startswith(WIZARD)


def generated_at(w: WorldView, place_id: str) -> dict[str, list[dict[str, Any]]]:
    """What the wizard made in and around this place, active on the view's day, by kind."""
    party = next((f for f in w.of_type("Faction") if f.get("is_party")), None)
    keep = {place_id} | ({party["@id"]} if party else set())
    keep |= {c["@id"] for c in w.of_type("Character") if party and c.get("faction") == party["@id"]}

    places = {place_id}
    grew = True
    while grew:  # districts, and buildings in them
        grew = False
        for l in w.of_type("Location"):
            if l.get("parent") in places and l["@id"] not in places:
                places.add(l["@id"])
                grew = True
    inside = {p for p in places if p != place_id}

    out: dict[str, list[dict[str, Any]]] = {"places": [], "people": [], "factions": [], "goals": [], "rumors": [],
                                            "links": []}
    out["places"] = [w.get(p) for p in sorted(inside) if _wizard(w.get(p))]
    out["people"] = [c for c in w.of_type("Character") if c.get("location") in places and _wizard(c)
                     and c["@id"] not in keep]
    out["factions"] = [f for f in w.of_type("Faction") if f.get("headquarters") in places and _wizard(f)
                       and f["@id"] not in keep]
    gone = {d["@id"] for k in ("places", "people", "factions") for d in out[k]}
    out["goals"] = [g for g in w.of_type("Goal") if _wizard(g) and (g.get("owner") in gone or g.get("target") in gone)]
    gone |= {g["@id"] for g in out["goals"]}
    out["rumors"] = [r for r in w.of_type("Rumor") if _wizard(r) and r.get("location") in places]
    gone |= {r["@id"] for r in out["rumors"]}
    out["links"] = [e for t, (a, z) in EDGES.items() for e in w.of_type(t) if e.get(a) in gone or e.get(z) in gone]
    return out


def summary(found: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    return {k: [{"id": d["@id"], "name": d.get("name") or d.get("text") or d["@id"]} for d in v]
            for k, v in found.items() if k != "links"} | {"links": len(found["links"])}


def replace_generated(store: GraphStore, place_id: str, *, branch: str = "main", day: int | None = None,
                      dry_run: bool = True) -> dict[str, Any]:
    """End everything the wizard invented at this place from ``day`` (default: the branch's current day). With
    ``dry_run`` only say what would end."""
    docs = store.all_documents(branch)
    w = WorldView(docs, day if day is not None else WorldView(docs).max_day())
    place = w.get(place_id)
    if not place or place["@type"] != "Location":
        raise ValueError(f"{place_id} is not a place")
    found = generated_at(w, place_id)
    out = {"place": place_id, "name": place["name"], "day": w.day, "dry_run": dry_run, **summary(found)}
    ending = [d for v in found.values() for d in v]
    if not dry_run and ending:
        store.upsert([b.end(d, w.day) for d in ending], branch,
                     f"[lore] {place['name']}: end the wizard's invented version ({len(ending)} facts) from day {w.day}")
    out["ended"] = 0 if dry_run else len(ending)
    return out
