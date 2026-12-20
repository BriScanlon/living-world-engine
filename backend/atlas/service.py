"""World Atlas service: import a planet, build its tiles, and answer "what is the map on day D of branch B?"."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
from pathlib import Path
from typing import Any

from atlas import party
from atlas.azgaar import AzgaarWorld
from atlas.sample_world import write_demo_region
from config import get_settings
from graph import builders as b
from graph.store import MAIN, GraphStore
from graph.world import WorldView

from atlas.vector_tiles import LAYERS, build_tiles  # noqa: F401 - kept here for its callers

log = logging.getLogger(__name__)
EVENT_WINDOW_DAYS = 30


def atlas_root() -> Path:
    return Path(get_settings().atlas_dir)


def atlas_path(slug: str) -> Path:
    return atlas_root() / slug


# =========================================================================== import
def import_world(store: GraphStore, path: str | Path, *, branch: str = "main", slug: str | None = None,
                 place_greywater: bool = True) -> dict[str, Any]:
    world = AzgaarWorld.load(path, slug)
    folder = atlas_path(world.slug)
    folder.mkdir(parents=True, exist_ok=True)
    from atlas import parchment
    parchment.forget_warm(world.slug)
    from atlas import blockrun
    blockrun.forget(folder)  # its blocks go with the world round it
    shutil.rmtree(folder / "parchment", ignore_errors=True)  # parchment tiles of the old map (#57)
    shutil.rmtree(folder / "outer", ignore_errors=True)  # and the world round it (#74): made again for the new land
    layers = world.layers(detail=get_settings().atlas_coast_detail)
    for name, fc in layers.items():
        (folder / f"{name}.geojson").write_text(json.dumps(fc), encoding="utf-8")
    has_tiles = build_tiles(folder)

    docs = world.graph_docs(layers)
    placed = None
    if place_greywater:
        docs, placed = _place_greywater(store, branch, world, docs)
    centre = placed["centre"] if placed else None
    if centre is None:
        bb = world.bbox()
        centre = ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)
    docs.append(world.atlas_doc([n for n in layers if n in LAYERS], has_tiles, centre))  # relief: renderers only
    parchment.warm_in_background(world.slug)  # the regional zooms, ready before anyone zooms in
    store.upsert(docs, branch, f"[atlas] import {world.name} from Azgaar: "
                               f"{sum(d['@type'] == 'Faction' for d in docs)} realms, "
                               f"{sum(d['@type'] == 'Province' for d in docs)} provinces, "
                               f"{sum(d['@type'] == 'Location' for d in docs)} places")
    return {"slug": world.slug, "name": world.name, "documents": len(docs), "tiles": has_tiles,
            "greywater": placed}


def _place_greywater(store: GraphStore, branch: str, world: AzgaarWorld,
                     docs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Local-out: put the hand-built Greywater demo on a coastal town of the imported planet.

    Greywater takes over one port burg (its coordinates and province); House Vane becomes a
    vassal of the realm that holds that province, so the two layers of the world talk.
    """
    existing = {d["@id"]: d for d in store.all_documents(branch)}
    town = existing.get("Location/greywater")
    if not town:
        return docs, None
    by_id = {d["@id"]: d for d in docs}
    rivalrous = {d["from_id"] for d in docs if d["@type"] == "RelationshipEdge" and d["label"] in ("rival", "enemy")}
    holder = {d["target_id"]: d["from_id"] for d in docs if d["@type"] == "ControlEdge"}
    ports = [d for d in docs if d["@type"] == "Location" and "port" in d.get("tags", [])
             and d.get("location_type") != "capital" and abs(d.get("lat") or 90) < 50 and d.get("province")]
    ports.sort(key=lambda d: (holder.get(d["province"]) not in rivalrous, d["uid"]))
    if not ports:
        return docs, None
    host = ports[0]
    realm = holder.get(host["province"])
    docs = [d for d in docs if d["@id"] != host["@id"]]
    lon, lat = host["lon"], host["lat"]
    offsets = {"Location/greywater": (0, 0), "Location/greywater-docks": (0.18, -0.06),
               "Location/vane-manor": (-0.12, 0.1), "Location/the-drowned-lantern": (0.08, 0.04),
               "Location/blackfen-marsh": (0.35, -0.7)}
    for lid, (dx, dy) in offsets.items():
        if lid in existing:
            d = dict(existing[lid])
            d.update(lon=round(lon + dx, 4), lat=round(lat + dy, 4), province=host["province"])
            if lid == "Location/greywater":
                d["aliases"] = sorted(set(d.get("aliases", [])) | {host["name"]})
                d["population"] = host.get("population")
            docs.append(d)
    if realm and "Faction/house-vane" in existing:
        docs += [b.relationship("Faction/house-vane", realm, 45, "vassal"),
                 b.relationship(realm, "Faction/house-vane", 25, "liege"),
                 b.knows("Faction/house-vane", realm), b.knows(realm, "Faction/house-vane"),
                 b.knows("Character/lord-aldric-vane", realm), b.knows("Faction/house-vane", host["province"])]
    return docs, {"host_burg": host["name"], "province": host["province"], "realm": realm,
                  "realm_name": (by_id.get(realm) or {}).get("name"), "centre": (lon, lat)}


DEMO_SLUG = "thessaly-reach"
GREYWATER_PLACES = {"Location/greywater", "Location/greywater-docks", "Location/vane-manor",
                    "Location/the-drowned-lantern", "Location/blackfen-marsh"}


def bootstrap_sample(store: GraphStore, seed: int = 1795) -> dict[str, Any] | None:
    """First-run demo: generate the demo region and import it into main once (Greywater goes on one of its ports)."""
    if store.all_documents("main", doc_type="WorldAtlas"):
        return None
    path = atlas_root() / "sample" / "demo-region.full.json"
    if not path.exists():
        write_demo_region(path, seed)
    return import_world(store, path, slug=DEMO_SLUG)


def map_documents(docs: list[dict[str, Any]], slugs: list[str], keep: set[str] = GREYWATER_PLACES) -> set[str]:
    """Everything an imported map brought (its realms, provinces, towns, people, the WorldAtlas doc), and everything
    that points at those (edges, marks, a zoom-in spot and its battle-map link...), except the places in ``keep``,
    which a new map re-places."""
    drop = {d["@id"] for d in docs if d.get("source_session") in {f"import/azgaar-{s}" for s in slugs}}
    drop |= {d["@id"] for d in docs if d["@type"] == "WorldAtlas"}

    def refs(d: dict[str, Any]) -> bool:
        for k, v in d.items():
            if k in ("@id", "@type"):
                continue
            if isinstance(v, str) and v in drop:
                return True
            if isinstance(v, list) and any(isinstance(x, str) and x in drop for x in v):
                return True
        return False

    while True:
        more = {d["@id"] for d in docs if d["@id"] not in drop and d["@id"] not in keep and refs(d)}
        if not more:
            return drop
        drop |= more


def move_demo_atlas(store: GraphStore, *, branch: str = "main", seed: int = 1795, dry_run: bool = False) -> dict[str, Any]:
    """Move Greywater from whatever map it sits on to a freshly generated demo region (#44).

    The old map's documents, and whatever points at them, are removed in one commit (TerminusDB keeps them in its
    history; forecast branches made on the old map are left as they are), then the region is imported and Greywater
    placed on one of its ports. ``dry_run`` only counts what would go."""
    docs = store.all_documents(branch)
    slugs = sorted({d.get("slug") or d["@id"].split("/", 1)[1] for d in docs if d["@type"] == "WorldAtlas"})
    drop = map_documents(docs, slugs)
    counts: dict[str, int] = {}
    for d in docs:
        if d["@id"] in drop:
            counts[d["@type"]] = counts.get(d["@type"], 0) + 1
    out: dict[str, Any] = {"old_maps": slugs, "remove": len(drop), "by_type": counts}
    if dry_run:
        return out
    if drop:
        store.delete(sorted(drop), branch, f"[atlas] remove the old map ({', '.join(slugs)}): Greywater moves to a region")
    path = atlas_root() / "sample" / "demo-region.full.json"
    write_demo_region(path, seed)
    out["imported"] = import_world(store, path, branch=branch, slug=DEMO_SLUG)
    return out


# =========================================================================== live state
def _colour(fid: str) -> str:
    h = int(hashlib.sha1(fid.encode()).hexdigest()[:6], 16)
    return f"hsl({h % 360}, 45%, 52%)"


def _coords(w: WorldView, doc_id: str | None, depth: int = 0) -> tuple[float, float] | None:
    d = w.all.get(doc_id) if doc_id else None
    if not d or depth > 4:
        return None
    if d.get("lon") is not None and d.get("lat") is not None:
        return d["lon"], d["lat"]
    if d.get("on_road"):  # on a journey that day (graph.companies)
        return d["on_road"]["lon"], d["on_road"]["lat"]
    for k in ("location", "parent", "headquarters", "province"):
        c = _coords(w, d.get(k), depth + 1)
        if c:
            return c
    return None


def _parchment_version() -> str:
    """The parchment tiles' drawing version: part of their URL, so browsers don't keep showing older drawings."""
    from atlas.parchment import VERSION
    return VERSION


def _outer_ready(slug: str) -> str | None:
    """The world round the region (#74): its version (when it was made: part of its file URLs, so browsers don't keep
    an older one) once it's made, else None, having started making it in the background."""
    from atlas import outer
    try:
        meta = outer.ensure(atlas_path(slug), slug, wait=False)
    except Exception:  # noqa: BLE001 - the atlas works without it
        log.exception("The world round %s", slug)
        return None
    if meta:
        try:
            from atlas import blockrun
            blockrun.start(atlas_path(slug), slug)  # and its detail, block by block (#128): a no-op once going
        except Exception:  # noqa: BLE001 - the coarse world still shows
            log.exception("World blocks for %s", slug)
    return str(int((meta["dir"] / "meta.json").stat().st_mtime)) if meta else None


def _outer_detail(slug: str) -> dict[str, Any] | None:
    """The world's detailed blocks on the globe (#132): ``v`` (part of the tiles' URL), ``tiles`` (whether
    ``outer/detail.pmtiles`` is there), ``mask`` (their squares, GeoJSON: the coarse world is hidden there) and
    ``building`` (more to come: look again in a while). None before the first block lands."""
    from atlas import blockrun
    try:
        d = blockrun.published(atlas_path(slug))
        st = blockrun.status(atlas_path(slug))
    except Exception:  # noqa: BLE001 - the coarse world still shows
        log.exception("World blocks for %s", slug)
        return None
    building = bool(st and st["running"])
    if not d:
        return {"v": None, "tiles": False, "mask": None, "building": True} if building else None
    return {"v": d["v"], "tiles": d.get("tiles", False), "mask": d["mask"], "building": building}


def _parchment_warm(slug: str) -> dict[str, Any] | None:
    from atlas.parchment import warm_status
    return warm_status(slug)


def atlas_state(store: GraphStore, branch: str = "main", day: int | None = None,
                compare: str | None = None, view: str = "dm") -> dict[str, Any]:
    """Live map state. ``view="party"`` shows only what the party knows (see :mod:`atlas.party`)."""
    docs = store.all_documents(branch)
    full = WorldView(docs)
    atlases = [d for d in full.all.values() if d["@type"] == "WorldAtlas"]
    if not atlases:
        return {"atlas": None}
    a = max(atlases, key=lambda d: d.get("imported_at") or "")  # the most recently imported world
    # "No day" means "now on this branch": canon's today (the party's day, graph.clock), a forecast's last day
    the_day = day if day is not None else (full.today() if branch == MAIN else full.max_day())
    w = WorldView(docs, the_day)
    cw = WorldView(store.all_documents(compare), the_day) if compare and compare != branch else None

    pv = party.view(w) if view == "party" else None
    if pv:
        cw = None  # the party can't compare timelines

    factions = {f["@id"]: f for f in w.of_type("Faction") if not pv or f["@id"] in pv.factions}
    from simulation.economy import ledger
    fortunes = {} if pv else ledger(w)["places"]  # the party doesn't see a realm's books
    provinces = {}
    for p in w.of_type("Province"):
        ctl = w.controller_of(p["@id"])
        before = cw.controller_of(p["@id"]) if cw else None
        known = pv.provinces.get(p["@id"]) if pv else party.VISITED
        if known != party.VISITED:
            ctl = None  # heard of, or unknown: who holds it isn't something the party can see
        provinces[p["uid"]] = {
            "id": p["@id"], "name": p["name"] if known else None, "lon": p.get("lon"), "lat": p.get("lat"),
            "controller": ctl, "controller_name": w.name(ctl) if ctl else None,
            "color": (factions.get(ctl) or {}).get("color") or (_colour(ctl) if ctl else "#9aa3ad"),
            "changed": bool(cw) and before != ctl, "previous": w.name(before) if cw and before != ctl else None,
            "known": known, "fortunes": (fortunes.get(p["@id"]) or {}).get("band"),
            "known_for": (fortunes.get(p["@id"]) or {}).get("known_for"),
        }
    held: dict[str, int] = {}
    for p in provinces.values():
        if p["controller"]:
            held[p["controller"]] = held.get(p["controller"], 0) + 1

    people: dict[str, list[str]] = {}
    for c in w.of_type("Character"):
        if c.get("location"):
            people.setdefault(c["location"], []).append(c["name"])
    places = []
    for loc in w.of_type("Location"):
        if pv and loc["@id"] not in pv.places and loc.get("location_type") != "continent":
            continue
        if "local-map" in (loc.get("tags") or []) and not (pv and pv.where == loc["@id"]):
            continue  # a battle map's spot: its footprint marks it (a dot per map made grids of them), unless the party is there
        if loc.get("location_type") == "room":
            continue  # a dungeon's rooms: its card shows them, the globe the dungeon
        xy = _coords(w, loc["@id"])
        if not xy:
            continue
        places.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": list(xy)},
                       "properties": {"id": loc["@id"], "name": loc["name"], "kind": loc.get("location_type") or "place",
                                      "people": [] if pv else people.get(loc["@id"], []),
                                      "known": pv.places.get(loc["@id"]) if pv else None,
                                      "here": bool(pv) and pv.where == loc["@id"],
                                      "campaign": not loc.get("source_session", "").startswith("import/"),
                                      "port": "port" in loc.get("tags", []),
                                      "fortunes": (fortunes.get(loc["@id"]) or {}).get("band"),
                                      # stands at its own spot (not drawn on its town's point): it gets a kind icon
                                      "spot": loc.get("lon") is not None,
                                      # where play begins: the wizard's start town, or the hand-built demo's town
                                      "start": "campaign-start" in loc.get("tags", [])
                                      or (loc.get("location_type") == "town"
                                          and loc.get("source_session", "").startswith("session-"))}})

    base_events = {e["@id"] for e in cw.of_type("Event")} if cw else set()
    events = []
    for e in w.of_type("Event"):
        start = e.get("in_world_start") or 0
        if start < the_day - EVENT_WINDOW_DAYS or (pv and e["@id"] not in pv.events):
            continue
        xy = _coords(w, e.get("location"))
        for t in e.get("targets", []) + e.get("actors", []):
            xy = xy or _coords(w, t)
        if not xy:
            continue
        events.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": list(xy)},
                       "properties": {"id": e["@id"], "title": e["name"], "summary": e.get("summary"), "day": start,
                                      "event_type": e.get("event_type"), "visibility": e.get("visibility"),
                                      "age": the_day - start, "new": bool(cw) and e["@id"] not in base_events}})
    rumors = []
    for r in w.of_type("Rumor"):
        if pv and r["@id"] not in pv.rumors:
            continue
        xy = _coords(w, r.get("location"))
        if xy:
            rumors.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": list(xy)},
                           "properties": {"id": r["@id"], "dialogue": r.get("dialogue"),
                                          "accuracy": None if pv else r.get("accuracy"),
                                          "speaker": r.get("speaker"), "day": r.get("in_world_start")}})
    companies, marches = _companies(w, factions, pv)
    fc = lambda feats: {"type": "FeatureCollection", "features": feats}  # noqa: E731
    return {
        "atlas": {"slug": a["uid"], "name": a["name"], "bbox": json.loads(a["bbox"]),
                  "centre": json.loads(a["centre"]) if a.get("centre") else None,
                  "layers": json.loads(a["layers"]), "has_tiles": a["has_tiles"],
                  "parchment": _parchment_version(), "parchment_warm": _parchment_warm(a["uid"]),
                  "outer": _outer_ready(a["uid"]), "outer_detail": _outer_detail(a["uid"])},
        "branch": branch, "compare": None if pv else compare, "day": the_day, "max_day": full.max_day(),
        "today": full.today() if branch == MAIN else full.max_day(),
        "view": "party" if pv else "dm",
        "party": _party_summary(w, pv) if view == "party" else None,
        "factions": sorted(({"id": fid, "name": f["name"], "color": f.get("color") or _colour(fid),
                             "provinces": held.get(fid, 0), "party": bool(f.get("is_party"))}
                            for fid, f in factions.items()), key=lambda f: (-f["provinces"], f["name"])),
        "provinces": provinces,
        "places": fc(places), "events": fc(events), "rumors": fc(rumors),
        "companies": fc(companies), "marches": fc(marches),
        "changed_provinces": sum(p["changed"] for p in provinces.values()),
        "maps": [m for m in _footprints(w) if not pv or pv.places.get(m["place"]) == party.VISITED],
        "towns": _town_plans(w, a["uid"], pv),
    }


def _town_plans(w: WorldView, slug: str, pv: party.PartyView | None) -> list[dict[str, Any]]:
    """Towns whose saved plan is drawn on the globe (atlas.townmap); in the party view only those it has been to."""
    from atlas.townmap import town_dir
    folder = town_dir(atlas_path(slug))
    if not folder.exists():
        return []
    out = []
    for f in sorted(folder.glob("*.geojson")):
        place_id = f"Location/{f.stem}"
        d = w.get(place_id)
        if not d or (pv and pv.places.get(place_id) != party.VISITED):
            continue
        out.append({"place": place_id, "name": d["name"], "lon": d.get("lon"), "lat": d.get("lat"),
                    "url": f"/api/atlas/files/{slug}/towns/{f.name}?v={int(f.stat().st_mtime)}"})
    return out


def _party_summary(w: WorldView, pv: party.PartyView | None) -> dict[str, Any]:
    if not pv or not pv.party:
        return {"name": None, "where": None, "visited": 0, "heard": 0, "provinces": 0}
    return {"name": pv.party["name"], "where": w.name(pv.where) if pv.where else None, "where_id": pv.where,
            "visited": sum(v == party.VISITED for v in pv.places.values()),
            "heard": sum(v == party.HEARD for v in pv.places.values()),
            "provinces": len(pv.provinces)}


def place_detail(store: GraphStore, doc_id: str, branch: str = "main", day: int | None = None,
                 view: str = "dm") -> dict[str, Any]:
    """Everything the engine knows about one place: who holds it, who's there, what happened, what's said.

    With ``view="party"`` only what the party knows; an unknown place returns ``{}``.
    """
    docs = store.all_documents(branch)
    w = WorldView(docs, day if day is not None else WorldView(docs).today())
    d = w.get(doc_id)
    if not d:
        return {}
    pv = party.view(w) if view == "party" else None
    known_state = pv.place_state(doc_id) if pv else None
    if pv and not known_state:
        return {}
    from atlas.travel import coords
    xy = coords(w, doc_id)
    at = [xy[0], xy[1]] if xy else None  # where it is on the map, to fly there
    if pv:  # the players get the plan of a place they have been to
        return {**_party_place(w, d, pv, known_state), "at": at, "travel": _travel(w, pv, doc_id),
                "town_plan": _town_plan(w, d) if known_state == party.VISITED else None}
    marks = party.view(w)
    inside = {doc_id} | {l["@id"] for l in w.of_type("Location") if l.get("parent") == doc_id or l.get("province") == doc_id}
    ctl = w.controller_of(doc_id) or (w.controller_of(d["province"]) if d.get("province") else None)
    return {**_about(w, d), "last_edit": last_edit(store, branch, d["name"]), **{
        "id": doc_id, "type": d["@type"], "name": d["name"], "description": d.get("description"), "at": at,
        "kind": d.get("location_type"), "population": d.get("population"),
        "controller": {"id": ctl, "name": w.name(ctl)} if ctl else None,
        "province": {"id": d["province"], "name": w.name(d["province"])} if d.get("province") else None,
        "people": [{"id": c["@id"], "name": c["name"], "role": c.get("role"), "species": c.get("species"),
                    "char_class": c.get("char_class"), "srd_ref": c.get("srd_ref"),
                    "here": c.get("location") == doc_id} for c in w.of_type("Character")
                   if c.get("location") in inside],
        "monsters": [{"id": m["@id"], "name": m["name"], "challenge": m.get("challenge"), "srd_ref": m.get("srd_ref"),
                      "count": m.get("count"), "here": m.get("location") == doc_id}
                     for m in w.of_type("Monster") if m.get("location") in inside],
        "items": [{"id": i["@id"], "name": i["name"], "item_type": i.get("item_type"), "rarity": i.get("rarity"),
                   "srd_ref": i.get("srd_ref"), "here": i.get("location") == doc_id}
                  for i in w.of_type("Item") if i.get("location") in inside],
        "events": sorted(({"id": e["@id"], "title": e["name"], "day": e.get("in_world_start"), "summary": e.get("summary")}
                          for e in w.of_type("Event") if e.get("location") in inside or set(e.get("targets", [])) & inside),
                         key=lambda e: -(e["day"] or 0))[:12],
        "rumors": [{"dialogue": r.get("dialogue"), "accuracy": r.get("accuracy"), "speaker": r.get("speaker")}
                   for r in w.of_type("Rumor") if r.get("location") in inside][:8],
        "places": [{"id": l["@id"], "name": l["name"], "kind": l.get("location_type")} for l in w.of_type("Location")
                   if l["@id"] in inside and l["@id"] != doc_id][:20],
        "maps": [{"id": m["@id"], "name": m["name"], "kind": m.get("kind"), "vtt_map_id": m["vtt_map_id"],
                  "from_day": m.get("in_world_start"), "painted": m.get("source") in ("generated", "battlemap"),
                  "thumb": f"/api/vtt/media/{m['thumb_path']}" if m.get("thumb_path") else None}
                 for m in w.of_type("Map") if m.get("place") == doc_id],
        "travel": _travel(w, marks, doc_id),
        "town_plan": _town_plan(w, d),
        "party": {"state": marks.place_state(doc_id), "here": marks.where == doc_id,
                  "marked": next((e["kind"] for e in w.of_type("EpistemicEdge") if marks.party
                                  and e["agent_id"] == marks.party["@id"] and e["fact_or_event_id"] == doc_id), None)}
        if marks.party else None,
    }}


def _companies(w: WorldView, factions: dict[str, Any], pv) -> tuple[list[dict], list[dict]]:
    """Companies where they are on the day (on the road: how far along it), and the roads of marches under way:
    ``ahead`` still to go, ``behind`` come. The party sees only those it knows of."""
    points, lines = [], []
    for c in w.of_type("Company"):
        if pv and c["@id"] not in pv.known:
            continue
        xy = _coords(w, c["@id"])
        if not xy:
            continue
        road, fac = c.get("on_road"), c.get("faction")
        colour = (factions.get(fac) or {}).get("color") or (_colour(fac) if fac else "#c8a46a")
        props = {"id": c["@id"], "name": c["name"], "kind": c.get("company_kind") or "company",
                 "troops": c.get("troops") or 0, "faction": w.name(fac) if fac else None, "color": colour,
                 "marching": bool(road), "to": w.name(road["to"]) if road else None,
                 "arrives": road["arrives"] if road else None}
        points.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": list(xy)}, "properties": props})
        if road:
            for part in ("ahead", "behind"):
                if len(road[part]) > 1:
                    lines.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": road[part]},
                                  "properties": {"id": c["@id"], "part": part, "color": colour}})
    return points, lines


def _about(w: WorldView, d: dict[str, Any]) -> dict[str, Any]:
    """For the DM's detail card on anything, not only places: the doc's editable fields as they are, and who and what
    it is tied to (a character's place, realm, ties and goals; a realm's seat, lands and members; an event's people)."""
    from graph.edit import editable
    ref = lambda i: {"id": i, "name": w.name(i)} if i and w.get(i) else None  # noqa: E731
    fields = editable(d["@type"])
    from graph.ending import endings
    out: dict[str, Any] = {"endings": [] if d.get("is_party") else endings(d["@type"]), "editable": fields,
                           "fields": {k: d.get(k) for k in fields if k != "controller"}}
    if "controller" in fields:
        out["fields"]["controller"] = w.controller_of(d["@id"])
    links: list[dict[str, Any]] = []
    add = lambda label, i, note=None: links.append({"label": label, **ref(i), "note": note}) if ref(i) else None  # noqa: E731
    me = d["@id"]
    if d["@type"] == "Character":
        add("At", d.get("location"))
        add("Member of", d.get("faction"))
    if d["@type"] == "Province":
        from simulation.economy import output_of
        made = output_of(w, d)
        if made["made"] or made["deposits"]:
            out["output"] = made
    if d["@type"] == "Faction":
        from simulation.economy import ledger
        purse = ledger(w)["factions"].get(me)
        if purse:
            out["purse"] = purse
        add("Seat", d.get("headquarters"))
        for e in w.controls_of(me):
            add("Holds", e["target_id"])
        for c in w.members_of(me):
            add("Member", c["@id"], c.get("role"))
    if d["@type"] in ("Monster", "Item", "Event"):
        add("At", d.get("location"))
    if d["@type"] == "Character":
        add("With", d.get("company"))
    if d["@type"] == "Company":
        add("Serves", d.get("faction"))
        add("Led by", d.get("leader"))
        add("At", d.get("location"))
        for c in w.of_type("Character"):
            if c.get("company") == me and c["@id"] != d.get("leader"):
                add("Member", c["@id"], c.get("role"))
        from simulation.strength import force, unit
        band = [d, *[c for c in w.of_type("Character") if c.get("company") == me]]
        out["strength"] = force([unit(w, x) for x in band])
        if d.get("company_kind") == "spies" and d.get("location") and d.get("faction"):
            from atlas.travel import for_world
            t = for_world(w)
            town = t.settlement(d["location"])
            seat = (w.get(d["faction"]) or {}).get("headquarters")
            out["watching"] = {"town": ref(town), "faction": ref(d["faction"]),
                               "late": t.days(town, seat, "horse") if seat else 0}
    if d.get("on_road"):
        r = d["on_road"]
        out["on_road"] = {"to": ref(r["to"]), "from": ref(r["from"]), "set_out": r["set_out"], "arrives": r["arrives"],
                          "pace": r["pace"]}
    if d["@type"] in ("Character", "Monster", "Item", "Company"):
        from graph.presence import whereabouts
        been = whereabouts(w, me)
        out["whereabouts"] = been if len(been) > 1 else []  # where it has been, oldest first; only once it has moved
    if d["@type"] == "Event":
        for i in d.get("actors") or []:
            add("Who", i)
        for i in d.get("targets") or []:
            add("To", i)
        out["summary"], out["day"] = d.get("summary"), d.get("in_world_start")
    if d["@type"] in ("Character", "Faction"):
        # how it feels about others, and how others feel about it: strongest feelings first
        rel = []
        for e in w.of_type("RelationshipEdge"):
            other, way = (e["to_id"], "out") if e["from_id"] == me else (e["from_id"], "in") if e["to_id"] == me else (None, None)
            if other and ref(other):
                rel.append({**ref(other), "way": way, "label": e.get("label"), "trust": e.get("trust_score")})
        out["relationships"] = sorted(rel, key=lambda r: -abs(r["trust"] or 0))
        from graph.motives import motives
        out.update(motives(w, d))  # wants, needs, fears (with ids) and active goals, for the Motives editor
    out["links"] = links
    from graph.ties import knowledge
    out.update(knowledge(w, d))  # what a person or faction is told of; who knows of it
    return out


_RECENT: dict[tuple, list[dict[str, Any]]] = {}  # (database, branch, head commit) -> its last EDIT_LOG commits
EDIT_LOG = 150


def recent_log(store, branch: str) -> list[dict[str, Any]]:
    """The branch's last ``EDIT_LOG`` commits, fetched again only when its head moves: TerminusDB's log costs ~13 ms a
    commit (150 took 2 s, two thirds of opening a card), its head alone ~0.1 s."""
    head = (store.log(branch, 1) or [{}])[0].get("commit")
    key = (getattr(store, "db", None), branch, head)
    if key not in _RECENT:
        if len(_RECENT) > 64:
            _RECENT.clear()
        _RECENT[key] = store.log(branch, EDIT_LOG)
    return _RECENT[key]


def last_edit(store, branch: str, name: str) -> dict[str, Any] | None:
    """The newest of the DM's edits to something called ``name`` on ``branch``, if it is among the recent saves."""
    try:
        log = recent_log(store, branch)
    except Exception:  # noqa: BLE001 - only a hint on the card
        return None
    prefix = f"[dm] Edited {name}: "
    undone = {c["message"][len("[dm] Undid: "):] for c in log if c["message"].startswith("[dm] Undid: ")}
    for c in log:
        if c["message"].startswith(prefix) and c["message"][5:][:150] not in undone:
            return {"commit": c["commit"], "fields": c["message"][len(prefix):], "timestamp": c["timestamp"]}
    return None


def places_inside(w: WorldView, place_id: str) -> list[dict[str, Any]]:
    """Districts in a place, and the buildings and spots in them (active on the view's day)."""
    found, frontier = [], {place_id}
    while frontier:
        nxt = [l for l in w.of_type("Location") if l.get("parent") in frontier and l["@id"] not in {f["@id"] for f in found}]
        found += nxt
        frontier = {l["@id"] for l in nxt}
    return found


def place_lore(w: WorldView, place_id: str) -> str:
    """Everything the world says about a place: its description, what is in it, who is based there."""
    d = w.get(place_id) or {}
    inside = places_inside(w, place_id)
    ids = {place_id} | {l["@id"] for l in inside}
    parts = [d.get("description") or ""]
    parts += [f"{l['name']}. {l.get('description') or ''}" for l in inside]
    parts += [f"{f['name']}. {f.get('description') or ''}" for f in w.of_type("Faction") if f.get("headquarters") in ids]
    parts += [f"{c['name']}, {c.get('role') or ''}. {c.get('description') or ''}" for c in w.of_type("Character")
              if c.get("location") in ids]
    return "\n".join(p for p in parts if p.strip())


def plan_tag(link: str) -> str:
    """Which plan a pin was set on: the same link always draws the same plan, another link (a new population, a
    new seed) a different one, where old pins would be in the wrong streets."""
    return hashlib.sha1(link.encode()).hexdigest()[:10]


def read_pin(d: dict[str, Any], link: str | None) -> list[float] | None:
    tag, _, xy = (d.get("plan_pin") or "").partition(":")
    if not link or tag != plan_tag(link):
        return None
    try:
        x, y = (float(v) for v in xy.split(","))
    except ValueError:
        return None
    return [x, y] if 0 <= x <= 1 and 0 <= y <= 1 else None


def plan_key(w: WorldView, place_id: str, limit: int = 24, link: str | None = None) -> list[dict[str, Any]]:
    """The places in a town for the key beside its saved plan: districts first, each with who is based there and,
    if the DM pinned it on this plan (``link``), where."""
    inside = places_inside(w, place_id)
    hq = {f.get("headquarters"): f["name"] for f in w.of_type("Faction") if f.get("headquarters")}
    order = {"district": 0, "ward": 0, "quarter": 0}
    rows = sorted(inside, key=lambda l: (order.get((l.get("location_type") or "").lower(), 1), l["name"].lower()))
    return [{"id": l["@id"], "name": l["name"], "kind": l.get("location_type") or "", "faction": hq.get(l["@id"]),
             "pin": read_pin(l, link)} for l in rows[:limit]]


def plan_slug(w: WorldView) -> str | None:
    """The atlas a world's town plans are seeded from (and whose layers they read)."""
    atlases = w.of_type("WorldAtlas")
    return (atlases[0].get("slug") or atlases[0]["@id"].split("/", 1)[1]) if atlases else None


def _town_plan(w: WorldView, d: dict[str, Any]) -> dict[str, Any] | None:
    """A settlement's plan from Watabou's generators, as Azgaar links it (see atlas.townplan)."""
    from atlas import townplan
    slug = plan_slug(w)
    # a hand-made town (the demo's) isn't in the atlas's burgs layer: its docks or harbour make it coastal
    harbour = any(re.search(r"\b(docks?|harbou?r|port|quay|wharf)\b", l["name"], re.I) for l in w.of_type("Location")
                  if l.get("parent") == d["@id"])
    try:
        return townplan.plan(d, atlas_path(slug) if slug else None, slug or "", coastal=harbour,
                             lore=place_lore(w, d["@id"]))
    except Exception:  # noqa: BLE001 - a missing or odd layer file just means no plan
        log.warning("No town plan for %s", d.get("@id"), exc_info=True)
        return None


def _travel(w: WorldView, pv: party.PartyView, doc_id: str) -> dict[str, Any] | None:
    """How far this place is from where the party is now, by the quickest route."""
    if not pv.where or pv.where == doc_id:
        return None
    from atlas.travel import for_world
    r = for_world(w).between(pv.where, doc_id)
    if not r or r.km < 0.5:
        return None
    return {"from": w.name(pv.where), "from_id": pv.where, **r.summary()}


def _party_place(w: WorldView, d: dict[str, Any], pv: party.PartyView, state: str) -> dict[str, Any]:
    """A place as the party knows it: first-hand if visited, by name and hearsay if not."""
    doc_id = d["@id"]
    inside = {doc_id} | {l["@id"] for l in w.of_type("Location") if l.get("parent") == doc_id or l.get("province") == doc_id}
    seen = state == party.VISITED
    ctl = (w.controller_of(doc_id) or (w.controller_of(d["province"]) if d.get("province") else None)) if seen else None
    return {
        "id": doc_id, "type": d["@type"], "name": d["name"], "description": d.get("description") if seen else None,
        "kind": d.get("location_type"), "population": d.get("population") if seen else None,
        "controller": {"id": ctl, "name": w.name(ctl)} if ctl else None,
        "province": {"id": d["province"], "name": w.name(d["province"])}
        if d.get("province") and d["province"] in pv.provinces else None,
        "people": [{"id": c["@id"], "name": c["name"], "role": c.get("role"), "species": c.get("species"),
                    "char_class": None, "srd_ref": None} for c in w.of_type("Character")
                   if c.get("location") in inside and c["@id"] in pv.known and c["@id"] not in pv.agents],
        "monsters": [],
        "events": sorted(({"id": e["@id"], "title": e["name"], "day": e.get("in_world_start"), "summary": e.get("summary")}
                          for e in w.of_type("Event") if e["@id"] in pv.events
                          and (e.get("location") in inside or set(e.get("targets", [])) & inside)),
                         key=lambda e: -(e["day"] or 0))[:12],
        "rumors": [{"dialogue": r.get("dialogue"), "accuracy": None, "speaker": r.get("speaker")}
                   for r in w.of_type("Rumor") if r["@id"] in pv.rumors and r.get("location") in inside][:8],
        "places": [{"id": l["@id"], "name": l["name"], "kind": l.get("location_type")} for l in w.of_type("Location")
                   if l["@id"] in inside and l["@id"] != doc_id and l["@id"] in pv.places][:20],
        "maps": [],
        "party": {"state": state, "here": pv.where == doc_id, "marked": None},
        "view": "party",
    }


def _footprints(w: WorldView) -> list[dict[str, Any]]:
    from vtt_link.scene import footprints
    return footprints(w)
