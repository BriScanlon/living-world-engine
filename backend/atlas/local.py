"""Zoom-in maps: paint a battle map of any spot on the globe, described from the world around it.

:func:`look` reads the world at a lon/lat: the biome underfoot, the province and who holds it, the nearest
settlement (how far, which way), a road, river or coast close by, creatures known in that province's wilds (or the
SRD's fauna for the biome), and recent public events nearby. :func:`paint_here` turns that into a place (a
``wilderness`` Location tagged ``local-map``, reused if you paint the same spot again) and asks the VTT to paint it;
the finished map is linked at true scale, so its footprint appears on the globe exactly where you zoomed in.
"""
from __future__ import annotations

import json
import logging
import math
import random
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from atlas.travel import coords, haversine_km
from graph import builders as b
from graph.schema import doc_id, stable_uid
from graph.store import GraphStore
from graph.world import WorldView
from srd import catalogue as srd

log = logging.getLogger(__name__)

NEAR_KM = {"road": 3.0, "river": 3.0, "coast": 5.0, "event": 25.0, "same_spot": 0.5, "same_map": 0.03,
           "outskirts": 2.0,
           "village": 0.4, "hamlet": 0.25}
SETTLEMENTS = ("capital", "city", "town", "village", "hamlet")
# a battle map builds a stronghold whole where a place's name says it is one (battlemap.prep.STRONGHOLDS)
STRONGHOLD_WORDS = (("keep", r"\b(keep|castle|citadel|donjon|stronghold|bastion)\b"),
                    ("fort", r"\b(fort|fortlet|stockade|palisade|outpost|garrison)\b"),
                    ("watchtower", r"\b(watch ?tower|tower|lookout|beacon)\b"))
NOT_STRONGHOLDS = (*SETTLEMENTS, "district", "tavern", "theater", "temple", "shop")  # "Fort Hollow" is a town
STRONGHOLD_KM = 0.1  # how far from a map's middle a stronghold can stand and still reach onto it


def town_reach_km(people: int | None) -> float:
    """How far from its centre a town still counts as "in town": grows with its size (9,000 people: ~1.6 km)."""
    return 0.5 + 0.35 * math.sqrt(max(people or 0, 0) / 1000)
NOUN = {"marine": "open water", "hot desert": "desert", "cold desert": "cold desert", "savanna": "savanna",
        "grassland": "grassland", "tropical seasonal forest": "forest", "temperate deciduous forest": "forest",
        "tropical rainforest": "jungle", "temperate rainforest": "rainforest", "taiga": "taiga", "tundra": "tundra",
        "glacier": "ice field", "wetland": "marsh"}
DIRS = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"]


@lru_cache(maxsize=16)
def _layer(path: str, mtime: float) -> list[tuple[dict[str, Any], Any]]:
    from shapely.geometry import shape
    from shapely.prepared import prep
    out = []
    for f in json.loads(Path(path).read_text(encoding="utf-8")).get("features", []):
        if f.get("geometry"):
            g = shape(f["geometry"])
            out.append((f.get("properties") or {}, g, prep(g)))
    return out


def _features(atlas_dir: Path, layer: str):
    p = atlas_dir / f"{layer}.geojson"
    return _layer(str(p), p.stat().st_mtime) if p.exists() else []


def _km(geom, lon: float, lat: float) -> float:
    """Approximate km from a point to a geometry (degrees scaled for latitude)."""
    from shapely.geometry import Point
    d = geom.distance(Point(lon, lat))
    return d * 111.32 * (1 + math.cos(math.radians(lat))) / 2


def bearing(a: tuple[float, float], b_: tuple[float, float]) -> str:
    """Which way b lies from a, as a compass word."""
    dx = (b_[0] - a[0]) * math.cos(math.radians((a[1] + b_[1]) / 2))
    dy = b_[1] - a[1]
    ang = (math.degrees(math.atan2(dx, dy)) + 360) % 360
    return DIRS[int((ang + 22.5) // 45) % 8]


def look(w: WorldView, atlas_dir: Path, lon: float, lat: float) -> dict[str, Any]:
    """What is at this spot, from the atlas layers and the world."""
    from shapely.geometry import Point
    pt = Point(lon, lat)
    out: dict[str, Any] = {"lon": round(lon, 6), "lat": round(lat, 6)}

    biome = next((p for p, _, pg in _features(atlas_dir, "biomes") if pg.contains(pt)), None)
    on_land = any(pg.contains(pt) for _, _, pg in _features(atlas_dir, "land"))
    out["biome"] = {"index": int(biome.get("biome") or 0), "name": biome.get("name")} if biome else None
    out["on_land"] = on_land
    pid = next((p.get("pid") for p, _, pg in _features(atlas_dir, "provinces") if pg.contains(pt)), None)
    prov = w.get(f"Province/{pid}") if pid else None
    out["province"] = {"id": prov["@id"], "name": prov["name"]} if prov else None
    holder = w.controller_of(prov["@id"]) if prov else None
    out["holder"] = {"id": holder, "name": w.name(holder)} if holder else None

    best = None
    for loc in w.of_type("Location"):
        if loc.get("location_type") not in ("capital", "city", "town", "village", "district") or loc.get("parent"):
            continue
        c = coords(w, loc["@id"])
        if c:
            km = haversine_km((lon, lat), c)
            if not best or km < best[0]:
                best = (km, loc, c)
    if best:
        out["nearest"] = {"id": best[1]["@id"], "name": best[1]["name"], "km": round(best[0], 1),
                          "direction": bearing(best[2], (lon, lat))}  # which way the spot lies from the town

    road = min((_km(g, lon, lat) for _, g, _ in _features(atlas_dir, "roads")), default=None)
    out["road_km"] = round(road, 1) if road is not None else None
    rivers = [(_km(g, lon, lat), p.get("name")) for p, g, _ in _features(atlas_dir, "rivers")]
    river = min(rivers, default=None)
    out["river"] = {"name": river[1], "km": round(river[0], 1)} if river else None
    coast = min((_km(g.boundary, lon, lat) for _, g, _ in _features(atlas_dir, "land")), default=None)
    out["coast_km"] = round(coast, 1) if coast is not None else None

    creatures = []
    if prov:
        wilds = {l["@id"] for l in w.of_type("Location") if l.get("province") == prov["@id"]}
        creatures = [m["name"] for m in w.of_type("Monster") if m.get("location") in wilds][:3]
    if not creatures and out["biome"]:
        rng = random.Random(f"{round(lon, 3)},{round(lat, 3)}")
        creatures = [m["name"] for m in srd.monsters_for_biome(out["biome"]["index"], rng, k=2, max_cr=4)]
    out["creatures"] = creatures

    events = []
    for e in w.of_type("Event"):
        if e.get("visibility") == "secret" or (e.get("in_world_start") or 0) < w.day - 30:
            continue
        c = coords(w, e.get("location")) or next((coords(w, t) for t in e.get("targets", []) if coords(w, t)), None)
        if c and haversine_km((lon, lat), c) <= NEAR_KM["event"]:
            events.append(e.get("summary") or e["name"])
    out["events"] = events[:3]
    out["settlement"] = settlement_at(w, atlas_dir, lon, lat)
    return out


def settlement_at(w: WorldView, atlas_dir: Path, lon: float, lat: float) -> dict[str, Any] | None:
    """The town, city or village under this spot, if any: a Location (towns within their reach, villages already
    saved), else a village dot from the globe's village layer. The closest wins."""
    found = []
    for loc in w.of_type("Location"):
        kind = loc.get("location_type")
        if kind not in SETTLEMENTS or loc.get("parent"):
            continue
        c = coords(w, loc["@id"])
        if not c:
            continue
        km = haversine_km((lon, lat), c)
        reach = NEAR_KM.get(kind) or town_reach_km(loc.get("population"))
        if km <= reach:
            found.append((km, {"id": loc["@id"], "name": loc["name"], "kind": kind, "lon": c[0], "lat": c[1]}))
    saved = {f["name"] for _, f in found if f["kind"] in ("village", "hamlet")}
    for props, g, _ in _features(atlas_dir, "villages"):
        kind = props.get("kind") or "village"
        if props.get("name") in saved or g.geom_type != "Point":
            continue
        km = haversine_km((lon, lat), (g.x, g.y))
        if km <= NEAR_KM.get(kind, 0.4):
            found.append((km, {"id": None, "name": props.get("name") or "Village", "kind": kind, "lon": g.x, "lat": g.y}))
    if not found:
        return None
    km, best = min(found, key=lambda f: f[0])
    return {**best, "km": round(km, 2)}


def describe(seen: dict[str, Any]) -> tuple[str, str]:
    """A name and a short description of the spot for the map brief."""
    biome = (seen.get("biome") or {}).get("name") or ("open water" if not seen.get("on_land") else "wild country")
    noun = NOUN.get(biome.lower(), biome.lower())
    near = seen.get("nearest")
    if near and near["km"] <= NEAR_KM["outskirts"]:
        name = f"Outskirts of {near['name']}"
    elif near:
        name = f"{noun.capitalize()} {near['direction']} of {near['name']}"
    else:
        name = noun.capitalize()
    bits = [f"{biome.capitalize()}" + (f", {near['km']:g} km {near['direction']} of {near['name']}" if near else "")]
    if seen.get("road_km") is not None and seen["road_km"] <= NEAR_KM["road"]:
        bits.append("beside a road")
    river = seen.get("river")
    if river and river["km"] <= NEAR_KM["river"]:
        bits.append(f"on the banks of the {river['name']}" if river.get("name") else "on a riverbank")
    if seen.get("on_land") and seen.get("coast_km") is not None and seen["coast_km"] <= NEAR_KM["coast"]:
        bits.append("near the coast")
    text = ", ".join(bits) + "."
    if seen.get("province"):
        text += f" In {seen['province']['name']}" + (f", held by {seen['holder']['name']}." if seen.get("holder") else ".")
    if seen.get("creatures"):
        text += f" Known in these wilds: {', '.join(seen['creatures'])}."
    if seen.get("events"):
        text += " Lately: " + "; ".join(x.rstrip(".") for x in seen["events"]) + "."
    return name[:80], text


def _atlas_dir(w: WorldView) -> Path:
    from atlas.service import atlas_path
    atlases = [d for d in w.all.values() if d["@type"] == "WorldAtlas"]
    if not atlases:
        raise ValueError("There's no atlas in this world yet")
    return atlas_path(max(atlases, key=lambda d: d.get("imported_at") or "")["uid"])


def brief(store: GraphStore, lon: float, lat: float, branch: str = "main", day: int | None = None,
          same_km: float = NEAR_KM["same_spot"]) -> dict[str, Any]:
    """The spot described from the world round it; ``existing``: a local-map place within ``same_km``."""
    from srd import homebrew
    docs = store.all_documents(branch)
    w = WorldView(docs, day if day is not None else WorldView(docs).today())
    with srd.homebrew(homebrew.overlay_entries(store)):  # the DM's own fauna for the biome too
        seen = look(w, _atlas_dir(w), lon, lat)
    name, text = describe(seen)
    existing = _existing_spot(w, lon, lat, same_km)
    if seen.get("settlement"):  # a town or village here: its plan, rather than a painting
        seen["settlement"]["plan"] = settlement_plan(w, seen["settlement"])
        # a battle map can be rendered from its streets once the plan is on the globe
        seen["settlement"]["on_globe"] = globe_plan(_atlas_dir(w), seen["settlement"]) is not None
    # rendered from the atlas (a town plan, or a road or river through open country), roads lined up with the globe's
    seen["renderable"] = _spot_plan(_atlas_dir(w), seen, lon, lat, strongholds_near(w, lon, lat)) is not None
    return {"name": existing["name"] if existing else name, "description": text, "day": w.day, "look": seen,
            "existing": existing["@id"] if existing else None}


def settlement_plan(w: WorldView, s: dict[str, Any]) -> dict[str, Any] | None:
    from atlas import townplan
    from atlas.service import _town_plan, plan_slug
    if s.get("id"):
        return _town_plan(w, w.get(s["id"]))
    slug = plan_slug(w) or ""
    return townplan.plan(townplan.village_doc(s["name"], s["kind"], s["lon"], s["lat"], slug), _atlas_dir(w), slug)


def plan_here(store: GraphStore, lon: float, lat: float, *, branch: str = "main", day: int | None = None,
              push: bool = True) -> dict[str, Any]:
    """Save the plan of the town or village under this spot to the VTT library (and the table): a village dot
    becomes a Location first. Poll the job with ``vtt_link.session.collect``."""
    from atlas import townplan
    from atlas.service import plan_slug
    from vtt_link.session import save_town_plan
    info = brief(store, lon, lat, branch, day)
    s = info["look"].get("settlement")
    if not s:
        raise ValueError("There's no town or village here")
    place_id = s["id"]
    if not place_id:
        docs = store.all_documents(branch)
        w = WorldView(docs, info["day"])
        v = townplan.village_doc(s["name"], s["kind"], s["lon"], s["lat"], plan_slug(w) or "")
        doc = b.entity("Location", v["name"], uid=v["@id"].split("/", 1)[1], start=info["day"], session=f"dm/{branch}",
                       location_type=v["location_type"], lon=v["lon"], lat=v["lat"], population=v["population"],
                       province=(info["look"].get("province") or {}).get("id"), tags=v["tags"])
        store.upsert([doc], branch, f"[atlas] add the {v['location_type']} '{v['name']}' for its plan")
        place_id = doc["@id"]
    return {"place": place_id, "name": s["name"], **save_town_plan(store, place_id, branch, info["day"], push=push)}


STRONGHOLD_TYPES = {"castle": "keep", "keep": "keep", "citadel": "keep", "fort": "fort", "tower": "watchtower",
                    "watchtower": "watchtower"}  # a place's kind (location_type) as a battle map's stronghold


def stronghold_kind(name: str | None) -> str | None:
    """watchtower, keep or fort, if the name says so."""
    for kind, pattern in STRONGHOLD_WORDS:
        if name and re.search(pattern, name, re.I):
            return kind
    return None


def strongholds_near(w: WorldView, lon: float, lat: float, name: str | None = None) -> list[dict[str, Any]]:
    """The strongholds round a spot, as plan landmarks: places named a watchtower, keep or fort within
    ``STRONGHOLD_KM`` (not towns, quarters, inns...), and, when a map is being made here under such a ``name`` and
    none stands here yet, the spot's own place. Each is seeded by its place's id, so every map that shows it builds it
    alike."""
    def mark(kind: str, lon_: float, lat_: float, seed: str) -> dict[str, Any]:
        return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon_, lat_]},
                "properties": {"layer": "landmarks", "kind": kind, "seed": seed}}
    out = []
    for l in w.of_type("Location"):
        kind = STRONGHOLD_TYPES.get(l.get("location_type") or "") or stronghold_kind(l.get("name"))
        if kind and l.get("lon") is not None and l.get("location_type") not in NOT_STRONGHOLDS                 and haversine_km((lon, lat), (l["lon"], l["lat"])) <= STRONGHOLD_KM:
            out.append(mark(kind, l["lon"], l["lat"], l["@id"]))
    kind = stronghold_kind(name)
    if kind and not out:  # the place _spot_place will make here
        out.append(mark(kind, lon, lat, doc_id("Location", stable_uid("spot", round(lon, 4), round(lat, 4)))))
    return out


DISTRICT_KINDS = ("district", "ward", "quarter")
BUILDING_SNAP_M = 4.0  # a tap this near a building's wall counts as on it (a finger is wider than an alley)


def spot(store: GraphStore, lon: float, lat: float, branch: str = "main", day: int | None = None) -> dict[str, Any]:
    """Where a new place dropped at this spot would be: its province, the settlement and district it falls in, the
    building under it (its kind from the town's plan on the globe), and the places it could be ``inside``, innermost
    first. Cheap: no descriptions, creatures or events (see :func:`brief` for those)."""
    from shapely.geometry import Point, shape
    docs = store.all_documents(branch)
    w = WorldView(docs, day if day is not None else WorldView(docs).today())
    folder = _atlas_dir(w)
    pt = Point(lon, lat)
    pid = next((p.get("pid") for p, _, pg in _features(folder, "provinces") if pg.contains(pt)), None)
    prov = w.get(f"Province/{pid}") if pid else None
    out: dict[str, Any] = {"lon": round(lon, 6), "lat": round(lat, 6), "day": w.day,
                           "on_land": any(pg.contains(pt) for _, _, pg in _features(folder, "land")),
                           "province": {"id": prov["@id"], "name": prov["name"]} if prov else None,
                           "holder": None, "coast_km": None,
                           "settlement": None, "district": None, "building": None, "inside": []}
    if prov and w.controller_of(prov["@id"]):
        h = w.controller_of(prov["@id"])
        out["holder"] = {"id": h, "name": w.name(h)}  # who'd hold a new town or castle here
    coast = min((_km(pg.boundary, lon, lat) for _, pg, _ in _features(folder, "land")), default=None)
    out["coast_km"] = round(coast, 2) if coast is not None else None
    s = settlement_at(w, folder, lon, lat)
    if not s:
        return out
    out["settlement"] = {k: s[k] for k in ("id", "name", "kind")}
    plan = globe_plan(folder, s)
    if plan:
        fc = json.loads(plan.read_text(encoding="utf-8"))
        snap = BUILDING_SNAP_M / 111_320.0
        best = None
        for f in fc.get("features", []):
            props = f.get("properties") or {}
            if props.get("layer") not in ("buildings", "districts", "landmarks") or not f.get("geometry"):
                continue
            g = shape(f["geometry"])
            if props["layer"] == "districts":
                if g.contains(pt):
                    out["district"] = {"name": props.get("name"), "id": None}
                continue
            d = g.distance(pt)
            if d <= snap and (best is None or d < best[0]):
                best = (d, props.get("kind") or ("landmark" if props["layer"] == "landmarks" else "building"),
                        props.get("name"))
        if best:
            out["building"] = {"kind": best[1], "name": best[2]}
    if s.get("id"):
        if out["district"]:
            name = (out["district"]["name"] or "").strip().lower()
            d = next((l for l in w.of_type("Location") if l.get("parent") == s["id"]
                      and l.get("location_type") in DISTRICT_KINDS and l["name"].strip().lower() == name), None)
            if d:
                out["district"]["id"] = d["@id"]
                out["inside"].append({"id": d["@id"], "name": d["name"], "kind": d.get("location_type")})
        out["inside"].append({"id": s["id"], "name": s["name"], "kind": s["kind"]})
    return out


def _existing_spot(w: WorldView, lon: float, lat: float, km: float = NEAR_KM["same_spot"]) -> dict[str, Any] | None:
    for l in w.of_type("Location"):
        if "local-map" in (l.get("tags") or []) and l.get("lon") is not None \
                and haversine_km((lon, lat), (l["lon"], l["lat"])) <= km:
            return l
    return None


def paint_here(store: GraphStore, lon: float, lat: float, *, branch: str = "main", day: int | None = None,
               name: str | None = None, description: str | None = None, style: str = "",
               animate: bool = False) -> dict[str, Any]:
    """Make (or reuse) a place at this spot and have the VTT paint it; poll the job with ``vtt_link.session.collect``."""
    from vtt_link.session import paint_map
    info = brief(store, lon, lat, branch, day)
    place_id = _spot_place(store, info, lon, lat, branch, name, description)
    out = paint_map(store, place_id, branch, info["day"], style=style, animate=animate)
    return {"place": place_id, "name": name or info["name"], **out}


def _spot_place(store: GraphStore, info: dict[str, Any], lon: float, lat: float, branch: str, name: str | None,
                description: str | None) -> str:
    """The place a local map of this spot is linked to: the one already there, or a new one."""
    if info["existing"]:
        return info["existing"]
    seen = info["look"]
    uid = stable_uid("spot", round(lon, 4), round(lat, 4))
    doc = b.entity("Location", (name or info["name"]).strip()[:80], uid=uid, start=info["day"], session=f"dm/{branch}",
                   location_type="wilderness", lon=round(lon, 6), lat=round(lat, 6),
                   province=(seen.get("province") or {}).get("id"), tags=["local-map"],
                   description=(description or info["description"]).strip()[:600])
    store.upsert([doc], branch, f"[atlas] mark '{doc['name']}' for a local map from day {info['day']}")
    return doc["@id"]


def globe_plan(atlas_dir: Path, settlement: dict[str, Any] | None) -> Path | None:
    """The town's plan as laid on the globe (``towns/<uid>.geojson``), if it has been saved there."""
    from atlas.townmap import town_dir
    if not settlement or not settlement.get("id"):
        return None
    p = town_dir(atlas_dir) / f"{settlement['id'].split('/', 1)[1]}.geojson"
    return p if p.exists() else None


# atlas roads by kind as the battle map draws them (metres wide), and rivers; sea routes aren't drawn
ROAD_WIDTH_M = {"highways": 8.0, "roads": 6.0, "trails": 3.0}
RIVER_WIDTH_M = 10.0
# trees a hectare on a map of open country, by Azgaar biome; biomes not listed (deserts, tundra, glacier, sea) have
# ground the renderer can't draw yet (it lays grass), so their spots are painted from words instead
TREES_PER_HA = {3: 12, 4: 5, 5: 120, 6: 220, 7: 300, 8: 260, 9: 220, 12: 18}
REACH_DEG = 0.004  # how far round the spot atlas roads and rivers are taken (~400 m: well past a map's edge)
# the battle map's climate by Azgaar biome: what neglect looks like and what houses are built of (dry: deserts, steppe,
# savanna, whitewash under flat roofs; warm: grassland and seasonal forest, Mediterranean whitewash under terracotta;
# wet: rainforests and fens; cold: taiga, tundra, glacier); anything else is temperate, or warm nearer the equator
CLIMATE_OF_BIOME = {1: "dry", 2: "dry", 3: "dry", 4: "warm", 5: "warm", 7: "wet", 8: "wet", 12: "wet", 9: "cold",
                    10: "cold", 11: "cold"}
WARM_LAT = 38.0  # a temperate forest this near the equator is Mediterranean country


# a town's culture type from what it is and what the DM wrote of it: what it lives by shifts what it builds with
CULTURE_WORDS = [("nomadic", r"nomad|yurt|tent|caravan|horse ?lords?|tribe"), ("hunting", r"hunter|trapper|lodge|fur"),
                 ("highland", r"highland|mountain|\bhills?\b|crag|\bpeak"), ("lake", r"\blake|\bmere\b|loch"),
                 ("river", r"\briver|ford\b|\bbridge")]


def culture_of(town: dict[str, Any], words: str) -> str | None:
    """The town's culture type (naval, highland, river, lake, nomadic, hunting), None for an ordinary one."""
    t = (words or "").lower()
    found = next((c for c, w in CULTURE_WORDS if re.search(w, t)), None)
    return found or ("naval" if "port" in (town.get("tags") or []) else None)


def people_of(w: WorldView, *places: dict[str, Any] | None) -> str | None:
    """Who builds here, as the battle-map worker's people: the ``building_style`` of the faction holding the place
    (the spot's own place, then its town, then the province), else of a faction seated there. None: the worker reads
    it from the description, as before."""
    def style(fid: str | None) -> str | None:
        f = w.get(fid) if fid else None
        return (f or {}).get("building_style") or None
    docs = [p for p in places if p and p.get("@id")]
    for p in docs:
        if s := style(w.controller_of(p["@id"])):
            return s
    for p in docs:
        prov = p.get("province")
        if prov and (s := style(w.controller_of(prov))):
            return s
    seats = {p["@id"] for p in docs}
    return next((f["building_style"] for f in w.of_type("Faction")
                 if f.get("building_style") and f.get("headquarters") in seats), None)


def climate_of(look_: dict[str, Any]) -> str:
    """The battle map's climate (dry, warm, temperate, wet or cold) from the biome underfoot and the latitude."""
    c = CLIMATE_OF_BIOME.get((look_.get("biome") or {}).get("index"), "temperate")
    lat = look_.get("lat")
    return "warm" if c == "temperate" and lat is not None and abs(lat) < WARM_LAT else c


def atlas_ways(folder: Path, lon: float, lat: float, avoid=None) -> list[dict[str, Any]]:
    """The atlas's roads and rivers round the spot, as plan features (``layer``, ``width``) in lon/lat, so the battle
    map's roads run where the globe's do and meet them at its edges. ``avoid`` (lon/lat): a town's built-up area,
    where its own streets take over."""
    from shapely.geometry import box, mapping
    near = box(lon - REACH_DEG * 1.5, lat - REACH_DEG, lon + REACH_DEG * 1.5, lat + REACH_DEG)
    out = []
    for layer, width in (("roads", None), ("rivers", RIVER_WIDTH_M)):
        for props, g, _ in _features(folder, layer):
            group = props.get("group")
            if layer == "roads" and group not in ROAD_WIDTH_M:
                continue  # sea routes
            if not g.intersects(near):
                continue
            part = g.intersection(near)
            if avoid is not None:
                part = part.difference(avoid)
            if part.is_empty or part.geom_type not in ("LineString", "MultiLineString"):
                continue
            out.append({"type": "Feature", "geometry": mapping(part), "properties": {
                "layer": layer, "width": width or ROAD_WIDTH_M[group], "atlas": group or layer}})
    return out


def _built_up(plan: dict[str, Any]):
    """A town plan's built-up area (lon/lat), with a street's width round it. A plan's shapes may be drawn crossing
    themselves (as in #117): each is mended first, and if the union still fails ("side location conflict"), it is
    taken again on shapes snapped to a ~1 cm grid."""
    import shapely
    from shapely.errors import GEOSException
    from shapely.geometry import shape
    from shapely.ops import unary_union
    parts = [shape(f["geometry"]) for f in plan.get("features", [])
             if (f.get("properties") or {}).get("layer") in ("buildings", "districts", "walls", "squares")
             and f.get("geometry")]
    parts = [g if g.is_valid else shapely.make_valid(g) for g in parts]
    if not parts:
        return None
    try:
        return unary_union(parts).buffer(0.00015)
    except GEOSException:
        snapped = [shapely.make_valid(shapely.set_precision(g, 1e-7)) for g in parts]
        return unary_union(snapped).buffer(0.00015)


def wild_plan(folder: Path, lon: float, lat: float, biome: int | None, bare_ok: bool = False) -> dict[str, Any] | None:
    """A plan of open country round the spot, from the atlas: its roads and rivers, and trees as thick as the
    biome's. None where the renderer can't draw the ground (deserts, snow) or nothing passes through to line up
    (unless ``bare_ok``: a stronghold stands there, which is enough to make a map of)."""
    from shapely.geometry import Point, shape
    from shapely.ops import unary_union
    if biome not in TREES_PER_HA:
        return None
    ways = atlas_ways(folder, lon, lat)
    if not ways and not bare_ok:
        return None
    k = 111_320 * math.cos(math.radians(lat))
    span = 120.0  # metres either side of the spot: trees well past the map's edge
    busy = unary_union([shape(f["geometry"]).buffer((f["properties"]["width"] / 2 + 2.5) / k) for f in ways])
    # one tree to a cell of a grid laid on the world (in degrees, its width fixed for the whole degree of latitude),
    # each cell's tree from its own seed: the same wood whichever spot it is seen from, so neighbouring maps agree
    cell = math.sqrt(10_000 / TREES_PER_HA[biome])
    d_lat, d_lon = cell / 110_574, cell / (111_320 * math.cos(math.radians(round(lat))))
    trees = []
    for i in range(math.floor((lon - span / k) / d_lon), math.floor((lon + span / k) / d_lon) + 1):
        for j in range(math.floor((lat - span / 110_574) / d_lat), math.floor((lat + span / 110_574) / d_lat) + 1):
            rng = random.Random(f"wildtree:{i},{j}:{cell:.2f}")
            p = Point((i + rng.random()) * d_lon, (j + rng.random()) * d_lat)
            if not busy.contains(p):
                trees.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [p.x, p.y]},
                              "properties": {"layer": "trees"}})
    return {"type": "FeatureCollection", "properties": {"anchor": [lon, lat]}, "features": ways + trees}


def _land_near(folder: Path, lon: float, lat: float) -> dict[str, Any] | None:
    """The atlas's land round the spot (GeoJSON Feature, lon/lat), so its sea is sea on the map."""
    from shapely.geometry import box, mapping

    from atlas.travel import land
    ground = land(folder)
    ground = getattr(ground, "context", ground)  # travel.land is prepared (for fast tests); clip the shape itself
    if ground is None:
        return None
    near = ground.intersection(box(lon - 0.02, lat - 0.015, lon + 0.02, lat + 0.015))
    return None if near.is_empty else {"type": "Feature", "geometry": mapping(near)}


def _spot_plan(folder: Path, look_: dict[str, Any], lon: float, lat: float,
               strongholds: list[dict[str, Any]] = ()) -> dict[str, Any] | None:
    """What the renderer builds a map of this spot from: the town's plan on the globe with the atlas's roads up to
    it, or open country from the atlas; plus the ``strongholds`` standing there (:func:`strongholds_near`); None if
    neither can be had here."""
    path = globe_plan(folder, look_.get("settlement"))
    if path:
        plan = json.loads(path.read_text("utf-8"))
        plan["features"] = plan.get("features", []) + atlas_ways(folder, lon, lat, avoid=_built_up(plan))
    elif look_.get("on_land"):
        plan = wild_plan(folder, lon, lat, (look_.get("biome") or {}).get("index"), bare_ok=bool(strongholds))
    else:
        plan = None
    if plan and strongholds:
        plan["features"] = plan["features"] + list(strongholds)
    return plan


def plan_renderable(store: GraphStore, lon: float, lat: float, branch: str = "main") -> bool:
    """Can a battle map of this spot be rendered from the atlas (a town plan on the globe here, or open country a
    road or river runs through), and is the worker up?"""
    from vtt_link import client
    docs = store.all_documents(branch)
    w = WorldView(docs, WorldView(docs).today())  # look() needs a day (recent events)
    folder = _atlas_dir(w)
    if not _spot_plan(folder, look(w, folder, lon, lat), lon, lat, strongholds_near(w, lon, lat)):
        return False
    try:
        return bool(client.battlemap_health().get("ok"))
    except client.VTTError:
        return False


def render_here(store: GraphStore, lon: float, lat: float, *, branch: str = "main", day: int | None = None,
                name: str | None = None, description: str | None = None, condition: str | None = None,
                size: str = "40x28", push: bool = False) -> dict[str, Any]:
    """A battle map of this spot rendered from the atlas by the VTT's battle-map worker: the town's own plan
    (streets, houses, walls where they are on the globe) or open country, with the atlas's roads and rivers where
    the globe has them, so they carry on across the map's edges. Poll the job with ``vtt_link.session.collect``.
    How worn the place looks comes from ``condition``, else from what the DM wrote (the town's and the place's own
    descriptions, never the generated brief: its "these wilds" read as overgrown), and what wear looks like from the
    biome's climate. A map of the usual size is the map of the tile there (``atlas.tiles``): centred on the tile,
    rendered with a margin painted to match the maps already made next door, so they join up. ValueError: nothing
    to build."""
    from atlas import tiles
    from vtt_link import client
    from vtt_link.session import map_brief
    tiled = size == f"{tiles.CORE[0]}x{tiles.CORE[1]}"
    if tiled:  # the tile here: maps made near each other line up, edge to edge
        lon, lat = tiles.snap(lon, lat)
    # street-level maps are ~60 m across: one a street away is another place, not this one again
    info = brief(store, lon, lat, branch, day, same_km=NEAR_KM["same_map"])
    s = info["look"].get("settlement")
    w = WorldView(store.all_documents(branch), info["day"])
    folder = _atlas_dir(w)
    saved = globe_plan(folder, s)
    if saved:  # a plan saved before buildings had kinds is given them now, once (atlas.buildings)
        from atlas.buildings import ensure
        from atlas.shops import counts_for
        try:
            ensure(saved, w.get(s["id"]), shops=counts_for(w, w.get(s["id"])))
        except Exception:  # never in the way of the map: its houses are built as houses
            log.exception("Couldn't give the buildings of %s's plan their kinds", s.get("name"))
    # a watchtower, keep or fort standing here (or the place being made here is one) is built whole
    held = strongholds_near(w, lon, lat, None if info["existing"] else name)
    plan = _spot_plan(folder, info["look"], lon, lat, held)
    if not plan:
        raise ValueError("Nothing here to build a battle map from: no town plan on the globe, and no road or river "
                         "through open country")
    place_id = _spot_place(store, info, lon, lat, branch, name, description)
    mb = map_brief(store, place_id, branch, info["day"])
    town = (w.get(s["id"]) if s and s.get("id") else None) or {}
    place = w.get(place_id) or {}
    own = None if "local-map" in (place.get("tags") or []) else place.get("description")  # a spot's is generated
    words = " ".join(t for t in (town.get("description"), own, description) if t)
    sub = s["name"] if s else (info["look"].get("province") or {}).get("name")
    context = tiles.neighbours(w.of_type("Map"), lon, lat) if tiled else []  # the maps next door, to paint up to
    job = client.render_battlemap(
        plan, at=f"lonlat:{lon},{lat}", land=_land_near(folder, lon, lat), description=words, condition=condition,
        climate=climate_of(info["look"]), culture=culture_of(town, words), people=people_of(w, place, town),
        title=name or info["name"], subtitle=sub, tags=[*mb["tags"], f"lwe-at:{lon:.6f},{lat:.6f}"], size=size,
        margin=tiles.MARGIN if tiled else 0, context=context, push=push)
    return {"place": place_id, "name": name or info["name"], "job": job["id"], "brief": mb, "renderer": "plan",
            "tile": list(tiles.tile_of(lon, lat)) if tiled else None, "context": len(context)}
