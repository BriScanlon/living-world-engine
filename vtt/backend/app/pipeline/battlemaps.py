"""Battle maps rendered from a town plan by the battle-map worker (``battlemap/`` at the repo root).

The worker (Blender for the 3D scene, ComfyUI for the painted finish) usually runs on another machine with a GPU:
``BATTLEMAP_URL`` says where (and ``BATTLEMAP_KEY`` the shared key, if it has one). We send it the plan's geometry
(a saved plan's, by ``plan_id``, or one given whole), where on it to centre the map, how well kept the place is
and its climate;
poll it, fetch the picture and add it to the library at true scale (the worker's ``px_per_square``).

A map with a ``margin`` is one tile of a larger map made over time: the worker renders the margin round it and paints
it to match the maps already made next door (``context``: we send their pictures, the padded one each was painted
with where we kept it). We keep this map's padded picture too (``<id>-padded.jpg``), for the maps that come after.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from typing import Any, Awaitable, Callable

import httpx

from ..config import settings
from . import battlemap_pool, flows
from .battlemap_pool import Worker

Report = Callable[[str, float, str], Awaitable[None]]
POLL_S = 2.0
POLL_DROPS = 10  # polls in a row that may fail to connect before the job is given up
STAGES = {"queued": "Waiting for the battle-map worker", "prep": "Laying out the map", "render": "Rendering in 3D",
          "rendered": "Rendered, waiting for the painter", "paint": "Painting", "furnish": "Adding the title and compass"}


class BattlemapError(RuntimeError):
    pass


_handing_out: asyncio.Lock | None = None  # a worker is picked and given the job under it: the next pick counts it


def _lock() -> asyncio.Lock:
    global _handing_out
    if _handing_out is None:
        _handing_out = asyncio.Lock()
    return _handing_out


def _client(w: Worker) -> httpx.AsyncClient:  # tests swap this for one on a mock transport
    return httpx.AsyncClient(base_url=w.url, headers=w.headers(), timeout=60)


async def health() -> dict[str, Any]:
    """A worker's own health (Blender, assets, ComfyUI): the configured one's, or the first of the farm's (#158) that
    is ok; else why none can be used. ``workers``: how many there are."""
    ws = battlemap_pool.workers()
    if not ws:
        return {"ok": False, "configured": False, "workers": 0,
                "error": "No battle-map worker configured (BATTLEMAP_URL) and none on the helper machines"}
    first: dict[str, Any] | None = None
    for w in ws:
        try:
            async with _client(w) as cli:
                r = await cli.get("/health", timeout=10)
                r.raise_for_status()
                h = {**r.json(), "configured": True, "workers": len(ws), "worker": w.name or w.url}
        except httpx.HTTPError as e:
            h = {"ok": False, "configured": True, "workers": len(ws), "error": f"Battle-map worker unreachable: {e}"}
        if h.get("ok"):
            return h
        first = first or h
    return first or {}


def context_pictures(context: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The neighbouring maps' pictures for the worker: each one's padded picture if we kept one, else its clean one
    (no title or compass), else the map itself; maps no longer in the library are skipped."""
    out = []
    for c in context or []:
        mid = str(c.get("map_id") or "")
        if not mid.replace("-", "").replace("_", "").isalnum():
            continue
        path = next((p for p in (settings.maps_dir / f"{mid}-padded.jpg", settings.maps_dir / f"{mid}-clean.jpg",
                                 settings.maps_dir / f"{mid}.jpg") if p.exists()), None)
        if path:
            out.append({"image": base64.b64encode(path.read_bytes()).decode(), "dx": c["dx"], "dy": c["dy"]})
    return out


def plan_geometry(plan_id: str) -> dict[str, Any]:
    """A saved plan's geometry (what its generator exported). BattlemapError when it has none."""
    from . import plans
    path = plans.geometry_path(plan_id)
    if not path.exists():
        raise BattlemapError("That plan has no geometry to build a battle map from (save it again)")
    return json.loads(path.read_text("utf-8"))


async def render(db, payload: dict[str, Any], report: Report) -> dict[str, Any]:
    """Have the worker render and paint the map; returns the new library asset."""
    land = payload.get("land")
    if payload.get("geometry_path"):  # given whole, kept on disk by the route
        from pathlib import Path
        given = json.loads(Path(payload["geometry_path"]).read_text("utf-8"))
        plan, land = given.get("plan") or plan_geometry(payload["plan_id"]), given.get("land")
    else:
        plan = payload.get("plan") or plan_geometry(payload["plan_id"])
    req = {"plan": plan, "land": land, **{k: payload[k] for k in ("at", "size", "condition", "climate", "people", "culture", "district",
                                                     "description", "title",
                                                     "subtitle", "mode", "paint", "margin") if payload.get(k) is not None}}
    if payload.get("context"):
        req["context"] = context_pictures(payload["context"])
    from . import comfy_pool
    if pool := comfy_pool.servers():  # helper machines' ComfyUI: the worker may paint there (#143)
        req["comfy"] = pool
    async with _lock():  # the farm's least busy worker (#158), given the job before the next map picks
        w = await battlemap_pool.pick()
        if w is None:
            raise BattlemapError("No battle-map worker configured (set BATTLEMAP_URL, or add a helper machine with one)")
        await report("queued", 0.0, STAGES["queued"] + (f" ({w.name})" if w.name else ""))
        async with _client(w) as cli:
            r = await cli.post("/jobs", json=req)
            if r.status_code >= 400:
                raise BattlemapError(f"Battle-map worker refused the job: {r.text[:300]}")
            jid = r.json()["id"]
    deadline = time.monotonic() + settings.comfy_timeout_s + 1800
    async with _client(w) as cli:
        dropped = 0
        while True:
            await asyncio.sleep(POLL_S)
            try:
                job = (await cli.get(f"/jobs/{jid}")).raise_for_status().json()
                dropped = 0
            except httpx.TransportError:  # a dropped connection (the worker closing an idle one as we reuse it, or
                dropped += 1              # busy a moment): the job is still running there, so ask again
                if dropped > POLL_DROPS:
                    raise
                continue
            if job["status"] == "error":
                raise BattlemapError(f"Battle map failed: {(job.get('error') or '')[:500]}")
            if job["status"] == "done":
                break
            if time.monotonic() > deadline:
                raise BattlemapError("Battle map took too long")
            stage = job.get("stage") or "queued"
            await report("battlemap", job.get("progress") or 0.0, STAGES.get(stage, stage))
        await report("saving", 0.99, "Saving")
        img = (await cli.get(f"/jobs/{jid}/image", timeout=120)).raise_for_status().content
        # the same map without title, compass and scale: the still (and so the thumbnail) the atlas lays on its globe
        clean = (await cli.get(f"/jobs/{jid}/image", params={"clean": "true"}, timeout=120)).content             if job.get("clean", True) else None
        padded = (await cli.get(f"/jobs/{jid}/image", params={"padded": "true"}, timeout=120)).content \
            if job.get("margin") else None

    if payload.get("geometry_path"):
        from pathlib import Path
        Path(payload["geometry_path"]).unlink(missing_ok=True)
    asset_id = flows.new_id()
    dest = settings.maps_dir / f"{asset_id}.jpg"
    dest.write_bytes(img)
    still = dest
    if clean and clean.startswith(bytes([0xFF, 0xD8])):  # a JPEG (an older worker answers the furnished map or an error)
        still = settings.maps_dir / f"{asset_id}-clean.jpg"
        still.write_bytes(clean)
    if padded and padded.startswith(bytes([0xFF, 0xD8])):  # kept for the maps made next door later
        (settings.maps_dir / f"{asset_id}-padded.jpg").write_bytes(padded)
    cond = job.get("condition") or "kept"
    sq = job.get("squares") or []
    size = f"{sq[0]} x {sq[1]} squares, " if len(sq) == 2 else ""
    tags = list(dict.fromkeys([*(payload.get("tags") or []), "lwe-battlemap", f"condition:{cond}"]))
    asset = flows.register_asset(
        db, asset_id=asset_id, still=still, media_file=dest, source="battlemap",
        title=(payload.get("title") or "Battle map")[:80],
        description=f"Battle map rendered from the atlas ({size}{cond}"
                    + (f", {job['climate']} climate" if job.get("climate") not in (None, "temperate") else "") + ")"
                    + ("" if job.get("painted") else "; not painted: the painter (ComfyUI) was unreachable"),
        tags=tags)
    db.set_view(asset_id, {"mode": "scale", "pxPerSquare": float(job.get("px_per_square") or 70), "cx": 0.5,
                           "cy": 0.5})
    if not job.get("painted"):
        asset["_notes"] = [f"Added '{asset['title']}' unpainted: the painter (ComfyUI) was unreachable"]
    return asset
