"""Dungeons in the world: what the wizard suggests for a spot, a plan from its choices, saving it, and its maps.

- :func:`suggest` reads the spot (biome, nearest town, creatures about) and the party, and ranks the kinds.
- :func:`plan` is pure and deterministic given the spec (its ``seed``): layout, stock, names and the DM's key.
- :func:`save` writes it with :func:`graph.found.found` in one ``[dm] Founded`` commit: the dungeon (``location_type``
  ``dungeon``), one Location per room (``room``, its key as the description), Monsters and Items in their rooms, and
  the entrance known by the people of the nearest town (not the rooms). The plan is kept beside the atlas
  (``<atlas>/dungeons/<uid>.json``) with the ids it made.
- :func:`to_vtt` makes a Map Studio document per level, exports each to the VTT library (table copy: no secrets) and
  lays out the denizens as hidden tokens on it, keeping the ids in the plan file.
"""
from __future__ import annotations

import json
import math
import os
import random
from pathlib import Path
from typing import Any

from dungeon import flavours, layout, maps, stock
from dungeon.kinds import (BOSS, ENTRANCE, KINDS, STAIRS_DOWN, STAIRS_UP, TREASURE, XP_BUDGET, suggest_kinds, tier)
from graph.store import GraphStore
from graph.world import WorldView

MAX_LEVELS, MAX_ROOMS = 4, 15
KNOWN_KM = 40                 # the nearest town knows of a dungeon this close
COAST_KM = 5                  # a spot this near the sea may take a seaside flavour
NEAR_KM = 30                  # creatures this close may be offered as the dungeon's master
SIZE_SQUARES = {"Tiny": 0.5, "Small": 1, "Medium": 1, "Large": 2, "Huge": 3, "Gargantuan": 4}

NAMES = {
    "lair": (["The", ""], ["Gnawbone", "Blackmaw", "Hollowfang", "Rotroot", "Shrieking", "Mossjaw"],
             ["Den", "Lair", "Hollow", "Caves", "Burrow"]),
    "warren": (["The", ""], ["Rat-tooth", "Redcap", "Mudgut", "Skullcleft", "Grimknife", "Tangle"],
               ["Warren", "Holes", "Tunnels", "Burrows"]),
    "hideout": (["The"], ["Smugglers'", "Hangman's", "Old", "Crooked", "Drowned", "Broken"],
                ["Cellars", "Hold", "Undercroft", "Vaults", "Hideout"]),
    "crypt": (["The"], ["Silent", "Forgotten", "Hollow", "Ashen", "Weeping", "Nameless"],
              ["Barrow", "Crypt", "Tombs", "Catacombs", "Ossuary"]),
    "temple": (["The"], ["Sunken", "Black", "Veiled", "Drowned", "Crimson", "Whispering"],
               ["Shrine", "Sanctum", "Temple", "Chapel", "Altar"]),
    "mine": (["The"], ["Old", "Deep", "Copper", "Silverseam", "Lost", "Flooded"],
             ["Mine", "Diggings", "Shafts", "Workings", "Delve"]),
    "tower": (["The"], ["Starless", "Sundered", "Hollow", "Glass", "Quiet", "Crooked"],
              ["Sanctum", "Tower", "Spire", "Study", "Observatory"]),
    "tomb": (["The"], ["Sealed", "Kings'", "Silent", "Gilded", "Last", "Hollow"],
             ["Tomb", "Sepulchre", "Mausoleum", "Necropolis", "Vault"]),
    "halls": (["The"], ["Deep", "Fallen", "Iron", "Echoing", "Lost", "Rune-cut"],
              ["Halls", "Delve", "Hold", "Underhalls", "Forge"]),
    "ruin": (["The"], ["Fallen", "Broken", "Lost", "Sunken", "Nameless", "Shattered"],
             ["City", "Ruins", "Stones", "Spires", "Citadel"]),
    "vault": (["The"], ["Deathless", "Hidden", "Black", "Whispering", "Eternal", "Bone"],
              ["Vault", "Sanctum", "Archive", "Reliquary", "Crypt"]),
    "dragon": (["The"], ["Burning", "Smoking", "Gilded", "Scorched", "Wyrm's", "Ashen"],
               ["Caverns", "Peak", "Lair", "Hoard", "Throne"]),
}
HOOKS = {
    "lair": ["Livestock and a shepherd have gone missing; the tracks lead here.",
             "Something big has been seen dragging a carcass into the dark.",
             "A hunter's bounty: bring back proof that the beast is dead."],
    "warren": ["Raiders have struck the roads and fled here with their plunder.",
               "Children were taken in the night; goblin tracks lead to a hole in the hill.",
               "A boss has united the tribes and is planning something larger."],
    "hideout": ["A wanted outlaw and their crew hide here between robberies.",
                "Stolen goods keep turning up in town; someone follows them here.",
                "A captive is held for ransom below."],
    "crypt": ["The dead have been walking at night since the old seals cracked.",
              "Grave robbers went in and never came out.",
              "A noble family's heirloom was buried here with its last lord."],
    "temple": ["Townsfolk vanish on moonless nights; a cult gathers here.",
               "Someone is preparing a rite that must not be finished.",
               "A relic stolen from a town temple is held here."],
    "mine": ["The miners fled when something came up from the deep workings.",
             "A rich seam was struck just before the mine fell silent.",
             "The mine's owner wants it cleared and will pay well."],
    "tower": ["The mage who lived here hasn't been seen in a year, yet the lights still burn.",
              "Apprentices fled with tales of the master's last experiment.",
              "A spellbook everyone wants is said to be kept here."],
    "tomb": ["The seals on the tomb have been broken from the inside.",
             "An heir needs the crown buried with their ancestor to be believed.",
             "Grave robbers found the way in, and their guide came back alone and changed."],
    "halls": ["The old halls under the mountain have been lit again.",
              "A delver's map shows a vault the old masters sealed and never opened.",
              "Something has been coming up out of the deep halls at night."],
    "ruin": ["Scholars want what the lost city's archive held.",
             "A traveller came out of the ruins with a coin no one can read.",
             "Lights move among the broken towers on certain nights."],
    "vault": ["Those who die near the old place don't stay dead.",
              "A cult seeks the hidden vault to wake its master.",
              "A sage says the deathless one can be ended only if its phylactery is found."],
    "dragon": ["The dragon has woken, and it is hungry; the herds go first, then the villages.",
               "A share of the hoard has been promised to whoever kills it.",
               "The dragon demands tribute, and the town can't pay this year."],
}


def _seed_of(*parts: Any) -> str:
    return "|".join(str(p) for p in parts)


def name_for(kind: str, seed: Any, town: str | None = None, style: str | None = None) -> str:
    rng = random.Random(_seed_of(seed, "name"))
    the, adj, noun = NAMES[kind]
    s = flavours.STYLES.get(style or "") or {}
    if s.get("names"):
        own = flavours.make_name(style, seed)
        if own:
            return own
        return f"{random.Random(_seed_of(seed, 'flavour')).choice(s['names'][0])} {rng.choice(noun)}"
    if town and rng.random() < 0.35:
        return f"The {rng.choice(noun)} of {town}"
    a = rng.choice(the)
    return " ".join(x for x in (a, rng.choice(adj), rng.choice(noun)) if x)


def party_of(w: WorldView) -> dict[str, Any]:
    """The party's size and level (its members' average, if they have levels), for the encounter budget."""
    p = w.party
    if not p:
        return {"level": 3, "size": 4, "name": None}
    members = [c for c in w.of_type("Character") if c.get("faction") == p["@id"]]
    levels = [int(c["level"]) for c in members if c.get("level")]
    return {"level": max(1, min(20, round(sum(levels) / len(levels)))) if levels else 3,
            "size": max(1, min(8, len(members) or 4)), "name": p.get("name")}


def suggest(store: GraphStore, lon: float, lat: float, branch: str = "main", day: int | None = None) -> dict[str, Any]:
    """What the wizard offers for this spot."""
    from atlas.local import _atlas_dir, look
    from atlas.travel import coords, haversine_km
    from srd import catalogue
    from srd.homebrew import overlay_entries
    docs = store.all_documents(branch)
    w = WorldView(docs, day if day is not None else WorldView(docs).today())
    seen = look(w, _atlas_dir(w), lon, lat)
    biome = (seen.get("biome") or {}).get("index")
    near = seen.get("nearest") or {}
    town = near.get("name") if near and near.get("km", 99) <= KNOWN_KM else None
    in_town = bool(seen.get("settlement"))
    party = party_of(w)
    coast = (seen.get("coast_km") if seen.get("coast_km") is not None else 99) <= COAST_KM
    kinds = suggest_kinds(biome, bool(town) or in_town, False)
    creatures = []
    for m in w.of_type("Monster"):
        c = coords(w, m["@id"])
        if c and m.get("location"):
            km = haversine_km((lon, lat), c)
            if km <= NEAR_KM:
                creatures.append({"id": m["@id"], "name": m["name"], "km": round(km, 1),
                                  "challenge": m.get("challenge"), "where": w.name(m["location"])})
    creatures.sort(key=lambda m: m["km"])
    seed = _seed_of(round(lon, 4), round(lat, 4))
    with catalogue.homebrew(overlay_entries(store)):
        options = {}
        cap = XP_BUDGET[party["level"]][2] * party["size"]
        for k in KINDS:
            pool = [m for m in stock.pool(KINDS[k]["denizens"]) if m["xp"] <= cap]
            bosses = [m for m in stock.pool(KINDS[k].get("bosses", [])) if m["xp"] <= cap * 1.3]
            options[k] = {"denizens": sorted({m["name"] for m in pool}),
                          "bosses": sorted({m["name"] for m in bosses})}
    return {
        "lon": round(lon, 6), "lat": round(lat, 6), "day": w.day, "seed": seed,
        "biome": seen.get("biome"), "nearest": near or None, "town": town, "settlement": seen.get("settlement"),
        "province": seen.get("province"),
        "party": party,
        "kinds": [_offer(k, seed, town, biome, coast, options[k]) for k in kinds],
        "makers": [{"id": m, **v} for m, v in flavours.MAKERS.items()],
        "ages": [{"id": a, "label": v["label"], "condition": v["condition"]} for a, v in flavours.AGES.items()],
        "coast": coast,
        "creatures": creatures[:8],
        "levels": 2, "rooms": 7,
    }


def _offer(k: str, seed: str, town: str | None, biome: int | None, coast: bool, opts: dict[str, Any]) -> dict[str, Any]:
    """A kind as the wizard offers it: its flavours for this spot (best first), each with its own name and hooks."""
    styles = flavours.styles_for(k, biome, coast)
    first = styles[0]
    return {"id": k, "label": KINDS[k]["label"], "blurb": KINDS[k]["blurb"], "cave": KINDS[k]["cave"],
            "legendary": bool(KINDS[k].get("legendary")),
            "name": name_for(k, seed, town, first), "hooks": _hooks(k, first), **opts,
            "maker": flavours.STYLES[first].get("maker") or flavours.DEFAULT_MAKER.get(k, "monsters"),
            "age": flavours.DEFAULT_AGE.get(k, "old"),
            "styles": [{"id": st, "label": flavours.STYLES[st]["label"], "blurb": flavours.STYLES[st]["blurb"],
                        "name": name_for(k, seed, town, st), "hooks": _hooks(k, st),
                        "maker": flavours.STYLES[st].get("maker") or flavours.DEFAULT_MAKER.get(k, "monsters")}
                       for st in styles]}


def _hooks(kind: str, style: str | None) -> list[str]:
    own = (flavours.STYLES.get(style or "") or {}).get("hooks") or []
    return list(own) + [h for h in HOOKS[kind] if h not in own]


def _plural(name: str, n: int) -> str:
    if n == 1:
        return name
    if name.endswith(("s", "x")):
        return name + "es"
    if name.endswith("y") and not name.endswith(("ay", "ey", "oy")):
        return name[:-1] + "ies"
    if name.endswith("Wolf"):
        return name[:-1] + "ves"
    return name + "s"


def room_title(r: dict[str, Any]) -> str:
    role = r["role"]
    nice = {ENTRANCE: "Entrance", STAIRS_DOWN: "Stairs down", STAIRS_UP: "Stairs up", TREASURE: "Treasure vault",
            BOSS: "Lair of the master"}.get(role, role[:1].upper() + role[1:])
    return f"{r['n']}. {nice}"


def room_key(r: dict[str, Any], lv: dict[str, Any], by_id: dict[str, dict[str, Any]], levels: int) -> str:
    """The DM's key for a room: what is here, the trap, treasure and secret, and the ways on."""
    lines = []
    if r.get("hidden"):
        lines.append("Hidden: reached only by a secret way.")
    if r["monsters"]:
        lines.append(("Guardians left by its makers: " if r.get("guardians") else "Denizens: ")
                     + ", ".join(f"{m['count']} {_plural(m['name'], m['count'])} (CR {m['cr']})"
                                 for m in r["monsters"]) + ".")
    if r.get("absent_master"):
        lines.append(r["absent_master"])
    t = r.get("trap")
    if t and t.get("broken"):
        lines.append(f"Trap (broken by age): {t['name']}, set off by {t['trigger']}; it no longer works, though the "
                     "signs of it are plain to see.")
    elif t:
        lines.append(f"Trap{' (warded: as deadly as the day it was set)' if t.get('warded') else ''}: {t['name']}. "
                     f"Set off by {t['trigger']}: {t['effect']} (DC {t['dc']} {t['save']} save, "
                     f"{t['damage']}; spotted with DC {t['dc']} Wisdom (Perception), disarmed with DC {t['dc']} "
                     "Dexterity (Sleight of Hand).")
    tr = r.get("treasure")
    if tr:
        bits = [f"{tr['gp']} gp"] + [f"{i['name']} ({i['rarity'].lower()})" for i in tr.get("items") or []] \
            + (["the lich's phylactery, hidden (destroy it and the lich can't return)"] if tr.get("phylactery") else [])
        lines.append("Treasure: " + ", ".join(bits) + ".")
    if r.get("secret"):
        lines.append(f"Secret: {r['secret']} (DC {10 + 2 * levels} Wisdom (Perception) or Intelligence "
                     "(Investigation)).")
    ways = []
    for w in lv["ways"]:
        if r["id"] in (w["a"], w["b"]):
            other = by_id[w["b"] if w["a"] == r["id"] else w["a"]]
            ways.append(f"{other['n']}" + (" (secret)" if w["secret"] else ""))
    if ways:
        lines.append("Ways to " + ", ".join(sorted(ways, key=lambda s: int(s.split()[0]))) + ".")
    if lv["stairs"].get("down") == r["id"]:
        lines.append(f"Stairs down to level {lv['index'] + 2}.")
    if lv["stairs"].get("up") == r["id"]:
        lines.append(f"Stairs up to level {lv['index']}.")
    if r["role"] == ENTRANCE:
        lines.append("The way in.")
    if not (r["monsters"] or t or tr):
        lines.append("Empty, for now.")
    return "\n".join(lines)


def plan(spec: dict[str, Any], party: dict[str, Any] | None = None, homebrew: list | None = None) -> dict[str, Any]:
    """A whole dungeon from the wizard's spec (kind, name, levels, rooms, party_level, party_size, denizens, boss,
    lair_of, story, seed). Pure: the same spec is the same dungeon."""
    from srd import catalogue
    kind = spec.get("kind") or "lair"
    if kind not in KINDS:
        raise ValueError(f"Unknown kind of dungeon: {kind}")
    seed = str(spec.get("seed") or "dungeon")
    levels = max(1, min(MAX_LEVELS, int(spec.get("levels") or 2)))
    rooms = max(3, min(MAX_ROOMS, int(spec.get("rooms") or 7)))
    party = party or {}
    lvl = max(1, min(20, int(spec.get("party_level") or party.get("level") or 3)))
    size = max(1, min(8, int(spec.get("party_size") or party.get("size") or 4)))
    biome = spec.get("biome")
    biome = int(biome) if biome not in (None, "") else None
    style = spec.get("style") or "plain"
    if style not in flavours.STYLES:
        raise ValueError(f"Unknown flavour: {style}")
    maker = spec.get("maker") or flavours.STYLES[style].get("maker") or flavours.DEFAULT_MAKER.get(kind, "monsters")
    age = spec.get("age") or flavours.DEFAULT_AGE.get(kind, "old")
    if maker not in flavours.MAKERS or age not in flavours.AGES:
        raise ValueError("Unknown maker or age")
    d = flavours.definition(kind, style, biome)
    lv = layout.make(seed + "|" + kind, kind, levels, rooms, d)
    with catalogue.homebrew(homebrew):
        stock.stock(seed + "|" + kind, kind, lv, party_level=lvl, party_size=size,
                    denizens=spec.get("denizens") or None, boss=spec.get("boss") or None, d=d, age=age, maker=maker)
    if kind == "vault":  # a lich too strong for the party is away; its phylactery is the way to end it
        for level in lv:
            for r in level["rooms"]:
                if r["role"] == BOSS and not any(m["name"] == "Lich" for m in r["monsters"]):
                    r["absent_master"] = ("The lich who made this vault is not here: it sleeps elsewhere, or walks "
                                          "the world. Its servant rules in its place.")
                if r["role"] == TREASURE and r.get("treasure") is not None and level["index"] == len(lv) - 1:
                    r["treasure"]["phylactery"] = True
    master = spec.get("lair_of")
    if master:  # a creature of the world rules here: it takes the master's room instead of a made-up boss
        for level in lv:
            for r in level["rooms"]:
                if r["role"] == BOSS:
                    r["monsters"] = [m for m in r["monsters"][1:]]
                    r["master"] = master
    by_id = {r["id"]: r for level in lv for r in level["rooms"]}
    for level in lv:
        for r in level["rooms"]:
            r["title"] = room_title(r)
            r["key"] = room_key(r, level, by_id, levels)
    name = (spec.get("name") or "").strip() or name_for(kind, seed, spec.get("town"), style)
    xp = stock.xp_total(lv)
    years = int(spec.get("years") or flavours.years_of(age, seed))
    makers_name = (spec.get("makers_name") or "").strip()[:80] or None
    return {"kind": kind, "name": name[:80], "seed": seed, "story": (spec.get("story") or "").strip()[:2000],
            "style": style, "maker": maker, "age": age, "years": years, "makers_name": makers_name,
            "history": flavours.history(maker, age, style, years, seed, makers_name),
            "condition": flavours.AGES[age]["condition"], "legendary": bool(KINDS[kind].get("legendary")),
            "party_level": lvl, "party_size": size, "tier": tier(lvl), "xp": xp, "levels": lv,
            "rooms": sum(len(level["rooms"]) for level in lv)}


def description(p: dict[str, Any]) -> str:
    k = KINDS[p["kind"]]
    s = flavours.STYLES.get(p.get("style") or "plain")
    lines = [k["blurb"] if not s or p.get("style") in (None, "plain") else f"{k['blurb']} {s['blurb']}"]
    if p.get("history"):
        lines.append(p["history"])
    if p.get("legendary"):
        lines.append("A legendary lair: its name is known far and wide.")
    if p.get("story"):
        lines.append(p["story"])
    lines.append(f"{len(p['levels'])} level{'s' if len(p['levels']) > 1 else ''}, {p['rooms']} rooms; made for "
                 f"{p['party_size']} adventurers of level {p['party_level']} ({p['xp']:,} XP of denizens).")
    return "\n".join(lines)


def plan_dir(w: WorldView) -> Path:
    from atlas.local import _atlas_dir
    return _atlas_dir(w) / "dungeons"


def plan_path(w: WorldView, uid: str) -> Path:
    if not uid.replace("-", "").replace("_", "").isalnum():
        raise ValueError("Not a dungeon id")
    return plan_dir(w) / f"{uid}.json"


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(f".{os.getpid()}.part")
    part.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    os.replace(part, path)


def save(store: GraphStore, spec: dict[str, Any], branch: str = "main", day: int | None = None) -> dict[str, Any]:
    """Plan the dungeon from ``spec`` (with ``lon``/``lat``) and write it into the world."""
    from graph.found import found
    from srd.homebrew import overlay_entries
    lon, lat = float(spec["lon"]), float(spec["lat"])
    docs = store.all_documents(branch)
    w = WorldView(docs, day if day is not None else WorldView(docs).today())
    master = spec.get("lair_of")
    if master:
        m = w.get(master)
        if not m or m["@type"] != "Monster":
            raise ValueError("The dungeon's master must be a creature in the world")
    p = plan(spec, party_of(w), overlay_entries(store))
    rooms = [r for level in p["levels"] for r in level["rooms"]]
    creatures, things = _contents(rooms)
    near_town = None
    from atlas.local import _atlas_dir, look
    seen = look(w, _atlas_dir(w), lon, lat)
    if seen.get("settlement"):
        near_town = seen["settlement"].get("id")
    elif (seen.get("nearest") or {}).get("km", 999) <= KNOWN_KM:
        near_town = seen["nearest"]["id"]
    master_room = next((i for i, r in enumerate(rooms) if r.get("master")), None)
    result = found(store, {
        "place": {"name": p["name"], "location_type": "dungeon", "lon": lon, "lat": lat,
                  "description": description(p),
                  "tags": ["dungeon", p["kind"]] + [t for t in (p.get("style"), p.get("age")) if t and t != "plain"]},
        "places": [{"name": r["title"], "location_type": "room", "description": r["key"]} for r in rooms],
        "creatures": creatures, "things": things,
        "move": [master] if master else [],
        "locals_know": spec.get("locals_know", True), "known_inside": False, "known_from": near_town,
        "party": spec.get("party"),
    }, branch, w.day)
    if master and master_room is not None:  # the master goes to its own room, not the door
        from graph.edit import edit
        edit(store, master, {"location": result["places"][master_room]}, branch, w.day)
    uid = result["id"].split("/", 1)[1]
    for r, pid in zip(rooms, result["places"]):
        r["place_id"] = pid
    p.update(id=result["id"], lon=lon, lat=lat, made=result["made"], maps=[])
    _write(plan_path(w, uid), p)
    return {"id": result["id"], "name": p["name"], "rooms": len(rooms), "levels": len(p["levels"]),
            "known_by": result["known_by"], "xp": p["xp"]}


def save_many(store: GraphStore, specs: list[dict[str, Any]], branch: str = "main", day: int | None = None,
              message: str = "[dm] Placed dungeons") -> list[dict[str, Any]]:
    """Plan and write many dungeons in one commit (the world wizard's step, *Add dungeons to this world*): each as
    :func:`save` makes one, plus a founding event in the world's past; a legendary one is known (as a legend) to
    every realm."""
    from graph import builders as b
    from graph.found import found
    from srd.homebrew import overlay_entries
    docs = store.all_documents(branch)
    w = WorldView(docs, day if day is not None else WorldView(docs).today())
    homebrew = overlay_entries(store)
    realms = [f["@id"] for f in w.of_type("Faction") if not f.get("is_party")]
    out: list[dict[str, Any]] = []
    made, files = [], []
    for spec in specs:
        p = plan(spec, {"level": spec.get("party_level"), "size": spec.get("party_size")}, homebrew)
        rooms = [r for level in p["levels"] for r in level["rooms"]]
        creatures, things = _contents(rooms)
        result = found(store, {
            "place": {"name": p["name"], "location_type": "dungeon", "lon": float(spec["lon"]),
                      "lat": float(spec["lat"]), "description": description(p),
                      "tags": ["dungeon", p["kind"]] + [t for t in (p.get("style"), p.get("age")) if t and t != "plain"]
                      + (["legendary"] if p.get("legendary") else [])},
            "places": [{"name": r["title"], "location_type": "room", "description": r["key"]} for r in rooms],
            "creatures": creatures, "things": things,
            "locals_know": True, "known_inside": False, "known_from": spec.get("known_from"),
        }, branch, w.day, w=w, write=False)
        out += result["docs"]
        when = w.day - int(p.get("years") or 0) * 365
        ev = b.event(f"{p['name']} is made", p.get("history") or f"{p['name']} is made.", day=when,
                     event_type="world", location=result["id"], session="dm/dungeons", salt=(p["seed"],))
        out.append(ev)
        if p.get("legendary"):
            out += [b.knows(f, result["id"], kind="BELIEVES", confidence=0.6, start=w.day,
                            note="A legend everyone has heard") for f in realms]
        uid = result["id"].split("/", 1)[1]
        for r, pid in zip(rooms, result["places"]):
            r["place_id"] = pid
        p.update(id=result["id"], lon=float(spec["lon"]), lat=float(spec["lat"]), made=result["made"], maps=[])
        files.append((plan_path(w, uid), p))
        made.append({"id": result["id"], "name": p["name"], "kind": p["kind"], "style": p["style"], "age": p["age"],
                     "legendary": p["legendary"], "rooms": p["rooms"], "xp": p["xp"]})
    if out:
        store.upsert(out, branch, message)
    for path, p in files:  # the plans once the world holds what they made
        _write(path, p)
    return made


def _contents(rooms: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    creatures, things = [], []
    for i, r in enumerate(rooms):
        for m in r["monsters"]:
            creatures.append({"name": m["name"], "srd_ref": m["ref"], "count": m["count"], "at": i,
                              "challenge": m["cr"]})
        tr = r.get("treasure")
        if tr:
            things.append({"name": "Coins", "item_type": "coins", "value": tr["gp"], "at": i,
                           "description": f"{tr['gp']} gp in coin and trinkets."})
            for it in tr.get("items") or []:
                things.append({"name": it["name"], "srd_ref": it["ref"], "rarity": it["rarity"], "at": i,
                               "item_type": "magic item"})
    return creatures, things


def load(store: GraphStore, place_id: str, branch: str = "main") -> dict[str, Any]:
    w = WorldView(store.all_documents(branch))
    path = plan_path(w, place_id.split("/", 1)[-1])
    if not path.exists():
        raise KeyError(place_id)
    return json.loads(path.read_text(encoding="utf-8"))


def tokens_for(lv: dict[str, Any], w: WorldView | None = None) -> list[dict[str, Any]]:
    """The level's denizens as hidden tokens, spread over free squares round each room's middle (0..1 of the map).
    With the world (``w``) and a saved plan, they're whoever is in each room now: the plan only says where rooms are."""
    from shapely.geometry import Point, Polygon
    from srd import catalogue
    W, H = lv["size"]
    out = []
    for r in lv["rooms"]:
        poly = Polygon(r["pts"]).buffer(-0.5)
        free = []
        for ring in range(0, 12):
            for dx in range(-ring, ring + 1):
                for dy in range(-ring, ring + 1):
                    if max(abs(dx), abs(dy)) != ring:
                        continue
                    x, y = math.floor(r["cx"]) + dx + 0.5, math.floor(r["cy"]) + dy + 0.5
                    if poly.contains(Point(x, y)):
                        free.append((x, y))
        names = []
        if w is not None and r.get("place_id"):  # who is in the room in the world now (the slain are gone)
            here = sorted((m for m in w.of_type("Monster") if m.get("location") == r["place_id"]),
                          key=lambda m: (m.get("srd_ref") is not None, m["name"]))
            for m in here:
                entry = (catalogue.by_id(m["srd_ref"]) if m.get("srd_ref") else None) or {}
                n = max(1, int(m.get("count") or 1))
                sq = SIZE_SQUARES.get(entry.get("size"), 2 if not m.get("srd_ref") else 1)
                names += [(m["name"] if n == 1 else f"{m['name']} {k + 1}", sq) for k in range(n)]
        else:
            for m in r["monsters"]:
                entry = catalogue.by_id(m["ref"]) or {}
                names += [(m["name"] if m["count"] == 1 else f"{m['name']} {k + 1}",
                           SIZE_SQUARES.get(entry.get("size"), 1)) for k in range(m["count"])]
            if r.get("master") and w is not None and w.get(r["master"]):
                names.insert(0, (w.get(r["master"])["name"], 2))
        for k, (name, sq) in enumerate(names):
            x, y = free[k] if k < len(free) else (r["cx"], r["cy"])
            out.append({"name": name[:60], "x": round(x / W, 5), "y": round(y / H, 5), "size": sq, "hidden": True,
                        "color": "#b91c1c"})
    return out[:200]


def to_vtt(store: GraphStore, place_id: str, branch: str = "main", push: int | None = None,
           progress=None) -> dict[str, Any]:
    """Every level to the VTT: a Map Studio document (made, or updated if it was before), exported at true scale, its
    denizens laid out as hidden tokens. ``push``: put that level (0-based) on the table at the end."""
    from srd import catalogue
    from srd.homebrew import overlay_entries
    from vtt_link import client
    homebrew = overlay_entries(store)
    w = WorldView(store.all_documents(branch))
    p = load(store, place_id, branch)
    path = plan_path(w, place_id.split("/", 1)[-1])
    old = {m["level"]: m for m in p.get("maps") or []}
    out = []
    for i, lv in enumerate(p["levels"]):
        if progress:
            progress(i / len(p["levels"]), f"Drawing level {i + 1} of {len(p['levels'])}")
        doc = maps.level_document(p, lv)
        sid = (old.get(i) or {}).get("studio_id")
        if sid:
            try:
                client.studio_put(sid, doc)
            except client.VTTError:
                sid = None
        if not sid:
            sid = client.studio_create(doc)["id"]
        got = client.studio_export(sid)
        asset = got["asset"]["id"]
        with catalogue.homebrew(homebrew):  # token sizes of the DM's own creatures too
            client.set_map_tokens(asset, tokens_for(lv, w))
        out.append({"level": i, "studio_id": sid, "asset_id": asset, "title": doc["title"]})
    p["maps"] = out
    _write(path, p)
    if push is not None and 0 <= push < len(out):
        client.push_map(out[push]["asset_id"])
    return {"id": place_id, "maps": out}


def table_level(store: GraphStore, place_id: str, level: int, branch: str = "main") -> dict[str, Any]:
    from vtt_link import client
    p = load(store, place_id, branch)
    got = next((m for m in p.get("maps") or [] if m["level"] == level), None)
    if not got:
        raise KeyError("That level hasn't been sent to the VTT yet")
    client.push_map(got["asset_id"])
    return got
