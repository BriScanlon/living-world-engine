"""Phase 5: world-aware maps, NPC portrait tokens and the session loop.

* :func:`map_brief` describes a place as it is on a branch and in-world day (who holds it, what has happened
  there lately), and :func:`paint_map` asks the VTT to paint it. :func:`collect` links the finished map to the
  place from that day, so a burned warehouse's map replaces the old one only from the day it burned.
* :func:`paint_tokens` asks the VTT for a portrait token for everyone at a place who hasn't got one; the
  scene then carries each person's portrait.
* :func:`from_table` turns the VTT's session log into a summary for the next forecast.
"""
from __future__ import annotations

import logging
import threading
from typing import Any

from graph.store import GraphStore
from vtt_link import client
from vtt_link.scene import _world, link_map

log = logging.getLogger(__name__)
TAG = "lwe:"  # tags on VTT assets: "lwe:<doc id>", plus "lwe-day:<n>" and "lwe-branch:<name>" on maps
RECENT_DAYS = 30


def _tag(tags: list[str], prefix: str) -> str | None:
    return next((t.removeprefix(prefix) for t in tags or [] if t.startswith(prefix)), None)


# --------------------------------------------------------------------------- world-aware maps
def map_brief(store: GraphStore, place_id: str, branch: str = "main", day: int | None = None) -> dict[str, Any]:
    """A map description for this place as it stands on ``branch`` at ``day``.

    Secret events stay out: the map goes on the players' table.
    """
    w = _world(store, branch, day)
    place = w.get(place_id)
    if not place or place["@type"] != "Location":
        raise ValueError(f"{place_id} isn't a place on {branch} at day {w.day}")
    inside = {place_id} | {l["@id"] for l in w.of_type("Location") if l.get("parent") == place_id}
    kind = place.get("location_type") or "place"
    parent = w.get(place.get("parent")) if place.get("parent") else None
    holder = w.controller_of(place_id) or (w.controller_of(place.get("parent")) if place.get("parent") else None)

    recent = sorted((e for e in w.of_type("Event")
                     if (e.get("location") in inside or set(e.get("targets", [])) & inside)
                     and e.get("visibility") != "secret"
                     and (e.get("in_world_start") or 0) >= w.day - RECENT_DAYS),
                    key=lambda e: -(e.get("in_world_start") or 0))[:3]
    creatures = [m for m in w.of_type("Monster") if m.get("location") in inside]

    parts = [f"Top-down battle map of {place['name']}, a {kind}" + (f" in {parent['name']}" if parent else "") + "."]
    if place.get("description"):
        parts.append(place["description"].strip().rstrip(".") + ".")
    if holder:
        parts.append(f"Held by {w.name(holder)}.")
    if recent:
        parts.append("As it is now, after: " + "; ".join(
            (e.get("summary") or e["name"]).strip().rstrip(".") for e in recent) + ".")
    if creatures:
        parts.append("Signs of " + ", ".join(m["name"] for m in creatures[:3]) + ".")
    description = " ".join(parts)
    if len(description) > 600:
        description = description[:597].rsplit(" ", 1)[0] + "..."
    return {
        "place": place_id, "branch": branch, "day": w.day,
        "title": f"{place['name']}, day {w.day}"[:80],
        "description": description,
        # lwe-world: which world's place it is, so the job tray links a tabletop job only into its own world
        "tags": [f"{TAG}{place_id}", f"lwe-day:{w.day}", f"lwe-branch:{branch}", f"lwe-world:{store.db}"],
        "events": [e["name"] for e in recent],
    }


def paint_map(store: GraphStore, place_id: str, branch: str = "main", day: int | None = None, *,
              style: str = "", animate: bool = False, description: str | None = None) -> dict[str, Any]:
    """Ask the VTT to paint this place as it is on ``day``. ``description`` overrides the generated brief."""
    brief = map_brief(store, place_id, branch, day)
    if description and description.strip():
        brief["description"] = description.strip()[:600]
    job = client.generate_map(brief["description"], title=brief["title"], tags=brief["tags"], style=style,
                              animate=animate)
    return {"job": job["id"], "brief": brief}


_collecting: dict[str, threading.Lock] = {}  # one at a time per VTT job: the page and the job tray both collect
_collecting_lock = threading.Lock()


def collect(store: GraphStore, job_id: str) -> dict[str, Any]:
    """Check a paint job; once done, link its map to the place from the day it was painted for (once)."""
    with _collecting_lock:
        lock = _collecting.setdefault(job_id, threading.Lock())
    with lock:
        return _collect(store, job_id)


def _collect(store: GraphStore, job_id: str) -> dict[str, Any]:
    job = client.job(job_id)
    out = {"job": job_id, "status": job["status"], "progress": job.get("progress"),
           "message": job.get("message"), "error": job.get("error"), "linked": None}
    if job["status"] != "done" or not job.get("result_asset_id"):
        return out
    tags = (job.get("input") or {}).get("tags") or []
    place_id = _tag(tags, TAG)
    if not place_id:
        return out  # not one of ours
    day = int(_tag(tags, "lwe-day:") or 0)
    branch = _tag(tags, "lwe-branch:") or "main"
    w = _world(store, branch, None)
    existing = next((m for m in w.of_type("Map") if m.get("vtt_map_id") == job["result_asset_id"]
                     and m.get("place") == place_id), None)
    if existing:
        out["linked"] = {"map": existing["@id"], "place": place_id, "day": existing.get("in_world_start")}
        return out
    kind = _tag(tags, "lwe-kind:") or "battle"
    at = _tag(tags, "lwe-at:")  # a map rendered from the atlas: centred exactly here, not on its place's point
    try:
        anchor = tuple(float(v) for v in at.split(",")) if at else None
    except ValueError:
        anchor = None
    linked = link_map(store, place_id, job["result_asset_id"], branch=branch, day=day, kind=kind,
                      anchor=anchor if anchor and len(anchor) == 2 else None,
                      margin_squares=int((job.get("input") or {}).get("margin") or 0))
    out["linked"] = {**linked, "day": day}
    if kind == "town":
        out["globe"] = plan_on_globe(store, place_id, branch)
    return out


def plan_on_globe(store: GraphStore, place_id: str, branch: str = "main") -> dict[str, Any] | None:
    """Draw the town's saved plan on the globe at true scale from the geometry the VTT exported with it (none for
    village plans, or a plan saved before geometry was kept). Returns how it was placed, or None."""
    from atlas import townmap
    from atlas.service import atlas_path, plan_slug
    w = _world(store, branch, None)
    saved = _saved_plan(w, place_id)
    slug = plan_slug(w)
    place = w.get(place_id)
    if not saved or not slug or not place:
        return None
    try:
        geometry = client.media(f"maps/plans/{saved['vtt_map_id']}.json").json()
    except (client.VTTError, ValueError):
        return None
    from atlas.shops import counts_for
    try:
        shops = counts_for(w, place)
    except Exception:  # never in the way of the plan: its houses get the usual trades
        log.exception("Couldn't count the shops of %s for its plan", place.get("name"))
        shops = None
    return townmap.place_on_globe(atlas_path(slug), place, geometry, shops=shops)


# --------------------------------------------------------------------------- town plans
def save_town_plan(store: GraphStore, place_id: str, branch: str = "main", day: int | None = None,
                   push: bool = False) -> dict[str, Any]:
    """Have the VTT render this settlement's town plan into its library (optionally onto the table); poll
    :func:`collect` to link it to the place as its town map from that day."""
    from atlas.service import place_detail
    w = _world(store, branch, day)
    detail = place_detail(store, place_id, branch, w.day)
    plan = (detail or {}).get("town_plan")
    if not plan:
        raise ValueError(f"{place_id} has no town plan")
    what = "Village plan" if plan["generator"] == "village" else "Town plan"
    from atlas.service import plan_key
    tags = [f"{TAG}{place_id}", f"lwe-day:{w.day}", f"lwe-branch:{branch}", "lwe-kind:town"]
    job = client.save_plan(plan["link"], title=f"{detail['name']}: {what.lower()}", tags=tags, push=push,
                           legend={"title": detail["name"], "places": plan_key(w, place_id, link=plan["link"])})
    return {"job": job["id"], "plan": plan, "name": detail["name"]}


_own_jobs: dict[str, dict[str, Any]] = {}  # our own plans being drawn (in this process): id -> status


def draw_own_plan(store: GraphStore, place_id: str, branch: str = "main", day: int | None = None,
                  layout: str | None = None, push: bool = False) -> dict[str, Any]:
    """Lay out this town with our own city generator (atlas.citygen) where it is on the atlas, from what the world
    says about it, draw it, add it to the VTT library as the town's plan from ``day`` and lay it on the globe.
    Runs in the background: poll :func:`own_plan_job`."""
    import uuid

    import auth
    from atlas.service import atlas_path, plan_slug
    w = _world(store, branch, day)
    place = w.get(place_id)
    if not place or place["@type"] != "Location" or place.get("lon") is None:
        raise ValueError(f"{place_id} isn't a place on the map")
    slug = plan_slug(w)
    if not slug:
        raise ValueError("This world has no atlas to lay the town out on")
    job_id = uuid.uuid4().hex[:12]
    job = _own_jobs[job_id] = {"job": job_id, "status": "running", "message": "Laying out the streets…",
                               "error": None, "linked": None, "globe": None, "spec": None}

    def run() -> None:
        try:
            from atlas.citygen.plan import generate
            from atlas.citygen.render import render
            from atlas.citygen.site import from_atlas
            from atlas.citygen.world import spec_for
            from atlas.service import plan_key
            site = from_atlas(atlas_path(slug), place["lon"], place["lat"])
            from atlas.citygen.site import REACH_M
            coastal = site.land.area < 0.995 * (2 * REACH_M) ** 2  # sea somewhere in its surroundings
            spec = spec_for(w, place_id, layout=layout, world_seed=slug, coastal=coastal)
            job["spec"] = {"population": spec.population, "layout": spec.layout, "walls": spec.walls,
                           "wharves": spec.wharves, "landmarks": spec.landmarks, "districts": spec.district_names,
                           "streets": spec.street_style}
            plan = generate(site, spec)
            job["message"] = "Drawing the plan…"
            png = render(plan, title=place["name"])
            job["message"] = "Saving it to the tabletop…"
            tags = [f"{TAG}{place_id}", f"lwe-day:{w.day}", f"lwe-branch:{branch}", "lwe-kind:town",
                    f"lwe-layout:{spec.layout}"]
            asset = client.upload_plan(png, plan, title=f"{place['name']}: town plan", tags=tags, push=push,
                                       legend={"title": place["name"], "places": plan_key(w, place_id)},
                                       description=f"{place['name']}, drawn by the world engine ({spec.layout} streets)")
            job["linked"] = link_map(store, place_id, asset["id"], branch=branch, day=w.day, kind="town")
            job["message"] = "Laying it on the globe…"
            job["globe"] = plan_on_globe(store, place_id, branch)
            job.update(status="done", message="Done")
        except Exception as e:  # noqa: BLE001 - reported to the DM through the job
            log.exception("Own town plan of %s failed", place_id)
            job.update(status="failed", error=str(e), message=None)

    auth.spawn(run, f"own-plan-{job_id}")
    return {"job": job_id, "name": place["name"]}


def own_plan_job(job_id: str) -> dict[str, Any] | None:
    return _own_jobs.get(job_id)


def _saved_plan(w, place_id: str) -> dict[str, Any] | None:
    """The place's current town plan in the VTT library (the newest linked map of kind "town")."""
    maps = [m for m in w.of_type("Map") if m.get("place") == place_id and m.get("kind") == "town"]
    return max(maps, key=lambda m: m.get("in_world_start") or 0) if maps else None


def plan_pins(store: GraphStore, place_id: str, branch: str = "main", day: int | None = None) -> dict[str, Any]:
    """What the pin editor needs: the saved plan's bare picture (no pins, no key) and the town's places with their
    pins on this plan. ``bare`` is None until the plan is saved (or if it was saved before bare plans were kept)."""
    from atlas.service import place_detail, plan_key
    w = _world(store, branch, day)
    detail = place_detail(store, place_id, branch, w.day)
    plan = (detail or {}).get("town_plan")
    if not plan:
        raise ValueError(f"{place_id} has no town plan")
    saved = _saved_plan(w, place_id)
    return {"place": place_id, "name": detail["name"], "link": plan["link"],
            "map": saved["vtt_map_id"] if saved else None,
            "bare": f"/api/vtt/media/maps/plans/{saved['vtt_map_id']}.png" if saved else None,
            "places": plan_key(w, place_id, link=plan["link"])}


def set_plan_pins(store: GraphStore, place_id: str, pins: dict[str, list[float] | None], branch: str = "main",
                  day: int | None = None) -> dict[str, Any]:
    """Pin places on their town's plan (``{place id: [x, y] fractions, or None to unpin}``) and redraw the saved
    plan's pins and key. A plan saved before bare plans were kept is rendered again (returns a ``job``)."""
    from atlas.service import plan_tag
    info = plan_pins(store, place_id, branch, day)
    w = _world(store, branch, day)
    allowed = {p["id"] for p in info["places"]}
    tag, docs = plan_tag(info["link"]), []
    for pid, xy in pins.items():
        if pid not in allowed:
            raise ValueError(f"{pid} isn't in {info['name']}")
        d = dict(w.all[pid])
        if xy is None:
            d.pop("plan_pin", None)
        else:
            x, y = (min(1.0, max(0.0, float(v))) for v in xy)
            d["plan_pin"] = f"{tag}:{x:.4f},{y:.4f}"
        docs.append(d)
    if docs:  # where a place is drawn isn't an in-world change: the docs are updated as they are
        store.upsert(docs, branch, f"[atlas] {info['name']}: places pinned on its town plan")
    info = plan_pins(store, place_id, branch, day)
    if not info["map"]:
        return {**info, "asset": None, "job": None}
    try:
        asset = client.rekey_plan(info["map"], {"title": info["name"], "places": info["places"]})["asset"]
        return {**info, "asset": asset, "job": None}
    except client.VTTError as e:
        if "409" not in str(e):
            raise
    job = save_town_plan(store, place_id, branch, day)  # an older plan without its bare copy: draw it afresh
    return {**info, "asset": None, "job": job["job"]}


# --------------------------------------------------------------------------- portrait tokens
def _portrait_brief(w, c: dict[str, Any]) -> str:
    who = " ".join(x for x in (c.get("species"), c.get("char_class")) if x) or "person"
    bits = [f"{c['name']}, a {who}"]
    if c.get("role"):
        bits.append(c["role"])
    if c.get("faction"):
        bits.append(f"of {w.name(c['faction'])}")
    text = ", ".join(bits)
    if c.get("personality"):
        text += f"; {c['personality']}"
    elif c.get("description"):
        text += f"; {c['description']}"
    return text[:600]


def portraits() -> dict[str, dict[str, str]]:
    """Character id -> its newest portrait token on the VTT: ``{"id": asset id, "url": thumbnail URL}``."""
    out: dict[str, dict[str, str]] = {}
    for t in sorted(client.tokens(), key=lambda t: t.get("created_at") or 0):
        cid = _tag(t.get("tags") or [], TAG)
        if cid and (t.get("thumb_url") or t.get("media_url")):
            out[cid] = {"id": t["id"], "url": t.get("thumb_url") or t["media_url"]}
    return out


def paint_tokens(store: GraphStore, place_id: str, branch: str = "main", day: int | None = None,
                 redo: bool = False) -> dict[str, Any]:
    """Queue a portrait token for each person at the place who hasn't got one yet."""
    w = _world(store, branch, day)
    if not w.get(place_id):
        raise ValueError(f"{place_id} doesn't exist on {branch} at day {w.day}")
    inside = {place_id} | {l["@id"] for l in w.of_type("Location") if l.get("parent") == place_id}
    people = [c for c in w.of_type("Character") if c.get("location") in inside and c.get("kind") != "deity"]
    have = {} if redo else portraits()
    jobs, skipped = [], []
    for c in people:
        if c["@id"] in have:
            skipped.append(c["name"])
            continue
        jobs.append({"name": c["name"], "job": client.make_token(c["name"], _portrait_brief(w, c), [f"{TAG}{c['@id']}"])["id"]})
    return {"queued": jobs, "already": skipped, "name": w.get(place_id)["name"]}


# --------------------------------------------------------------------------- session loop
def from_table() -> dict[str, Any]:
    """The VTT's session log as a forecast summary: DM notes in order, with the places visited."""
    entries = client.session_log()
    lines, days, places = [], [], []
    for e in entries:
        meta = e.get("meta") or {}
        if e["kind"] == "note":
            lines.append(f"- {e['text'].strip()}")
        elif e["kind"] == "scene":
            name = e["text"].removeprefix("Scene: ").split(" (")[0]
            if meta.get("day") is not None:
                days.append(int(meta["day"]))
            if name and name not in places:
                places.append(name)
            lines.append(f"- The party went to {name}.")
    notes = sum(1 for e in entries if e["kind"] == "note")
    summary = ""
    if lines:
        summary = "From the table's session log:\n" + "\n".join(lines)
    return {"summary": summary, "entries": len(entries), "notes": notes, "places": places,
            "start_day": min(days) if days else None, "end_day": max(days) if days else None}
