"""A dungeon level as a Map Studio document (the VTT's ``studio.document.Document``, as plain JSON).

One document per level holds both copies: the table's is what the VTT renders without the ``dm_only`` layers (secret
ways, hidden rooms, trap marks and the key's numbers); secret doors on ordinary rooms are drawn as wall there.
Layers, in drawing order: ``secret`` (DM only: secret corridors, then hidden rooms), ``ways`` (corridors), ``rooms``,
``dressing`` (furniture by room role, stairs, chests), ``dm`` (trap marks), ``lighting``, ``key`` (room numbers).
Corridors reach half a square into the rooms they join, so a room drawn over them opens onto them at its door.
"""
from __future__ import annotations

import random
import zlib
from typing import Any

from shapely.geometry import LineString, Point, Polygon

from dungeon.kinds import BOSS, ENTRANCE, KINDS, STAIRS_DOWN, STAIRS_UP, TREASURE

PPS = 140                     # px per square, as Map Studio
REACH = 0.5                   # squares a corridor reaches into its rooms
DRESSING: dict[str, list[tuple[str, int]]] = {  # role word -> (stamp, how many)
    "barracks": [("bed", 4)], "bunk room": [("bed", 4)], "dormitory": [("bed", 4)], "guest room": [("bed", 1)],
    "mess hall": [("table", 2), ("barrel", 2)], "storeroom": [("crate", 4), ("barrel", 3)],
    "larder": [("barrel", 3), ("crate", 2)], "tool store": [("crate", 3)], "workshop": [("table", 1), ("crate", 2)],
    "laboratory": [("table", 2), ("brazier", 1)], "library": [("table", 1), ("crate", 2)],
    "counting room": [("table", 1), ("chest", 1)], "chapel": [("altar", 1), ("brazier", 2)],
    "shrine": [("altar", 1), ("brazier", 1)], "sacrifice room": [("altar", 1), ("bones", 2)],
    "vestry": [("crate", 2)], "baptistery": [("statue", 1)], "meditation chamber": [("statue", 1)],
    "summoning circle": [("brazier", 4)], "ossuary": [("bones", 5)], "burial niches": [("bones", 3)],
    "sarcophagus hall": [("sarcophagus", 3), ("pillar", 2)], "embalming room": [("table", 2)],
    "offering room": [("altar", 1)], "bone pile": [("bones", 5)], "den": [("bones", 2)], "nest": [("bones", 2)],
    "midden": [("bones", 2), ("rubble", 2)], "collapsed passage": [("rubble", 3)],
    "collapsed gallery": [("rubble", 4)], "ore cart room": [("crate", 2), ("rubble", 1)],
    "guard post": [("table", 1), ("brazier", 1)], "guard room": [("table", 1), ("brazier", 1)],
    "kennel": [("bones", 2)], "cells": [("bones", 1)], "slave pen": [("bones", 1)],
    "observatory": [("statue", 1)], "vault": [("chest", 2)], "lookout": [("crate", 1)],
    BOSS: [("pillar", 4), ("brazier", 2)], ENTRANCE: [("rubble", 1)],
    # the newer kinds and the flavours' rooms
    "antechamber": [("statue", 2)], "false tomb": [("sarcophagus", 1)], "false burial chamber": [("sarcophagus", 1)],
    "guardian hall": [("statue", 4), ("pillar", 2)], "hall of the sun": [("pillar", 4), ("altar", 1)],
    "canopic room": [("crate", 3)], "sealed passage": [("rubble", 1)], "hall of pillars": [("pillar", 6)],
    "great forge": [("brazier", 2), ("table", 2)], "ancestor gallery": [("statue", 4)], "cistern": [],
    "ore lift": [("crate", 2)], "rune-carved gate": [("pillar", 2)], "throne of the deep king": [("statue", 2)],
    "fallen plaza": [("rubble", 3), ("statue", 1)], "broken colonnade": [("pillar", 4), ("rubble", 2)],
    "overgrown court": [("rubble", 2)], "collapsed archive": [("rubble", 3), ("table", 1)], "bath house": [],
    "watchtower stump": [("rubble", 2)], "hall of bound servants": [("statue", 2), ("bones", 2)],
    "bone-strewn approach": [("bones", 4)], "hoard cavern": [("chest", 2), ("bones", 2)],
    "sleeping ledge": [("bones", 2)], "kobold warrens": [("bones", 1), ("crate", 1)],
    "frozen hall": [("pillar", 2)], "barrow chamber": [("sarcophagus", 1), ("bones", 2)],
    "mead hall": [("table", 3), ("barrel", 2)], "ship burial": [("chest", 1), ("bones", 2)],
    "hall of the jarls": [("statue", 3)], "weapon hoard": [("crate", 3)], "stepped sanctum": [("altar", 1), ("brazier", 2)],
    "serpent pit": [("bones", 2)], "priests' cells": [("bed", 2)], "obsidian altar": [("altar", 1), ("brazier", 2)],
    "calendar hall": [("pillar", 4)], "silted crypt": [("sarcophagus", 2)], "drowned altar": [("altar", 1)],
    "weed-hung hall": [("pillar", 2)], "smugglers' landing": [("crate", 3), ("barrel", 2)], "wreck": [("crate", 2)],
    "ring of stones": [("statue", 4)], "root-split hall": [("rubble", 2)], "fallen archway": [("rubble", 2)],
    "chieftain's barrow": [("sarcophagus", 1), ("bones", 2)], "palisade gate": [("crate", 1)],
    "grain pits": [("barrel", 3)], "war-hall": [("table", 2), ("brazier", 1)], "standing stone": [("statue", 1)],
}
LIT = {"brazier"}


def _corridor(way: dict[str, Any], rooms: dict[str, dict[str, Any]]) -> list[list[float]] | None:
    pts = [tuple(p) for p in way["pts"]]
    if len(pts) < 2:
        return None
    line = LineString(pts)
    if line.length < 0.05:
        return None
    # reach into both rooms
    def stretch(a, b):
        dx, dy = a[0] - b[0], a[1] - b[1]
        n = max(1e-6, (dx * dx + dy * dy) ** 0.5)
        return (a[0] + dx / n * REACH, a[1] + dy / n * REACH)
    pts = [stretch(pts[0], pts[1]), *pts[1:-1], stretch(pts[-1], pts[-2])]
    body = LineString(pts).buffer(way["width"] / 2, cap_style=2, join_style=2, mitre_limit=2)
    if way["width"] > 1.5:  # cave passages: rounder
        body = body.buffer(0.3).buffer(-0.3)
    body = body.simplify(0.05)
    if not isinstance(body, Polygon) or body.is_empty:
        return None
    return [[round(x, 2), round(y, 2)] for x, y in list(body.exterior.coords)[:-1]][:400]


def _room(pts, floor: str, wall: str, doors: list[dict], thickness: float, name: str | None = None) -> dict[str, Any]:
    out = {"pts": pts, "floor": floor, "wall": wall, "thickness": thickness, "doors": doors}
    if name:  # rooms are named, corridors aren't: the tabletop lists named rooms to reveal in one click (#251)
        out["name"] = name
    return out


def room_name(r: dict[str, Any]) -> str:
    """The key's number and the room's role: "3. Guard post"."""
    role = (r.get("role") or "").strip()
    return f"{r['n']}. {role[:1].upper()}{role[1:]}" if role else str(r["n"])


def _spots(rng: random.Random, room: dict[str, Any], n: int, used: list[tuple[float, float]],
           clear: float = 1.2) -> list[tuple[float, float]]:
    """Up to ``n`` places in a room for furniture, off its middle line of doors and apart from each other."""
    poly = Polygon(room["pts"]).buffer(-1.0)
    if poly.is_empty:
        return []
    x0, y0, x1, y1 = poly.bounds
    out = []
    for _ in range(n * 30):
        if len(out) >= n:
            break
        p = (round(rng.uniform(x0, x1) * 2) / 2, round(rng.uniform(y0, y1) * 2) / 2)
        if not poly.contains(Point(p)):
            continue
        if all((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 >= clear * clear for q in used + out):
            out.append(p)
    used += out
    return out


def level_document(plan: dict[str, Any], lv: dict[str, Any]) -> dict[str, Any]:
    """The Map Studio document for one level of a planned dungeon."""
    from dungeon.flavours import AGES, definition
    kind = definition(plan["kind"], plan.get("style"))
    floor, wall = kind["floor"], kind["wall"]
    rubble = AGES[plan["age"]]["rubble"] if plan.get("age") in AGES else 0  # older is more fallen in
    cave = lv["cave"]
    thick = 0.5 if cave else 0.35
    rooms = {r["id"]: r for r in lv["rooms"]}
    hidden = {r["id"] for r in lv["rooms"] if r.get("hidden")}
    doors: dict[str, list[dict]] = {r["id"]: [] for r in lv["rooms"]}
    public_ways, secret_ways = [], []
    for w in lv["ways"]:
        body = _corridor(w, rooms)
        secret = w["secret"] or w["a"] in hidden or w["b"] in hidden
        for d in w["doors"]:
            doors[d["room"]].append({"at": d["at"], "width": w["width"], "kind": d["kind"]})
        if body:
            (secret_ways if secret else public_ways).append(_room(body, floor, wall, [], thick))
    if lv["index"] == 0:  # the way in: from the entrance to the map's bottom edge
        ent = next(r for r in lv["rooms"] if r["role"] == ENTRANCE)
        size = lv["size"][1]
        bottom = max(y for _, y in ent["pts"])
        w = 2.0 if cave else 1.0
        body = _corridor({"pts": [[ent["cx"], bottom - 0.3], [ent["cx"], size + 1]], "width": w}, rooms)
        if body:
            public_ways.append(_room(body, floor, wall, [], thick))
            doors[ent["id"]].append({"at": [ent["cx"], bottom], "width": w, "kind": "arch" if cave else "double"})
    rooms_pub, rooms_dm = [], []
    for r in lv["rooms"]:
        (rooms_dm if r["id"] in hidden else rooms_pub).append(
            _room(r["pts"], floor, wall, doors[r["id"]], thick, room_name(r)))

    rng = random.Random(f"{plan['seed']}|dress|{lv['index']}")
    dressing, dm_marks, lights, notes = [], [], [], []
    for r in lv["rooms"]:
        used: list[tuple[float, float]] = [(r["cx"], r["cy"])]
        put = dm_marks if r["id"] in hidden else dressing
        if r["role"] in (STAIRS_DOWN, STAIRS_UP) or r["id"] in (lv["stairs"].get("up"), lv["stairs"].get("down")):
            for way in ("down", "up"):
                if lv["stairs"].get(way) == r["id"]:
                    put.append({"asset": f"stairs.{way}", "x": r["cx"], "y": r["cy"], "rot": 0, "seed": 1,
                                "shadow": False})
        role = r["role"]
        for stamp, n in DRESSING.get(role, []):
            for x, y in _spots(rng, r, n, used):
                put.append({"asset": stamp, "x": x, "y": y, "rot": rng.choice([0, 90, 180, 270]),
                            "seed": rng.randrange(1, 10**6)})
                if stamp in LIT:
                    lights.append({"x": x, "y": y, "radius": 5, "colour": "#ffb060", "intensity": 0.9})
        if rubble and role not in (ENTRANCE, STAIRS_DOWN, STAIRS_UP):
            for x, y in _spots(rng, r, rubble, used):
                put.append({"asset": "rubble", "x": x, "y": y, "rot": rng.choice([0, 90, 180, 270]),
                            "seed": rng.randrange(1, 10**6)})
        if r.get("treasure") and (r["treasure"].get("items") or role == TREASURE):
            for x, y in _spots(rng, r, 1, used):
                put.append({"asset": "chest", "x": x, "y": y, "rot": rng.choice([0, 90, 180, 270]),
                            "seed": rng.randrange(1, 10**6)})
        if r.get("trap"):
            for x, y in _spots(rng, r, 1, used, 0.8) or [(r["cx"] + 0.5, r["cy"] + 0.5)]:
                dm_marks.append({"asset": "decal.trap", "x": x, "y": y, "shadow": False, "seed": 1})
        notes.append({"x": r["x"] + 0.6, "y": r["y"] + 0.6, "text": str(r["n"])})

    layers = [
        {"id": "secret", "name": "Secret ways and rooms", "kind": "structures", "dm_only": True,
         "items": secret_ways + rooms_dm},
        {"id": "ways", "name": "Passages" if cave else "Corridors", "kind": "structures", "items": public_ways},
        {"id": "rooms", "name": "Caves" if cave else "Rooms", "kind": "structures", "items": rooms_pub},
        {"id": "dressing", "name": "Furniture", "kind": "objects", "items": dressing},
        {"id": "dm", "name": "Traps and hidden things", "kind": "objects", "dm_only": True, "items": dm_marks},
        {"id": "light", "name": "Light", "kind": "lighting",
         "items": [{"ambient": "dusk", "lights": lights[:200]}]},
        {"id": "key", "name": "Room numbers", "kind": "notes", "dm_only": True, "items": notes},
    ]
    w, h = lv["size"]
    title = f"{plan['name']}, level {lv['index'] + 1}" if len(plan["levels"]) > 1 else plan["name"]
    return {"version": 1, "title": title[:80], "squares_w": w, "squares_h": h, "px_per_square": PPS,
            "seed": zlib.crc32(str(plan["seed"]).encode()) % 10**6,
            "base": kind["base"], "layers": layers, "tags": ["dungeon", plan["kind"]] + [t for t in (plan.get("style"), plan.get("age")) if t and t != "plain"]}
