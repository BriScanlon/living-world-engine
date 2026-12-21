"""FastAPI entrypoint: REST API, WebSocket hub, media files and the built React SPA."""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import logging
import shutil
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .config import settings
from .db import Database
from .hub import Hub
from .pipeline import flows
from .pipeline.comfy import IMAGE_EXTS, VIDEO_EXTS
from .pipeline.jobs import JobManager
from .state import TableService
from .watcher import InboxWatcher

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("vtt")

STYLES = [
    "Painterly fantasy",
    "Hand-drawn ink & watercolor",
    "Gritty dark fantasy",
    "Photoreal",
    "Bright storybook",
    "Pixel art",
]

settings.ensure_dirs()


class Services:
    db: Database
    hub: Hub
    table: TableService
    jobs: JobManager
    watcher: InboxWatcher | None = None


svc = Services()


async def _after_asset(asset: dict[str, Any], job_input: dict[str, Any]) -> None:
    if job_input.get("push") and asset.get("asset_type") == "map":
        await svc.table.push_map(asset)


async def _inbox_file(path: Path) -> None:
    dest = settings.uploads_dir / f"{flows.new_id()}{path.suffix.lower()}"
    shutil.move(str(path), str(dest))
    log.info("Inbox: queued %s for animation", path.name)
    await svc.jobs.submit("animate", {"path": str(dest), "source": "inbox", "title": flows.nice_title(path.stem)})


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    svc.db = Database(settings.db_path)
    svc.db.fail_stale_jobs()
    svc.hub = Hub()
    svc.table = TableService(svc.db, svc.hub, settings.default_hex_px)
    svc.jobs = JobManager(svc.db, svc.hub, on_asset=_after_asset)
    svc.jobs.start()
    if settings.watch_inbox:
        svc.watcher = InboxWatcher(settings.inbox_dir, _inbox_file, polling=settings.inbox_polling)
        svc.watcher.start(asyncio.get_running_loop())
    log.info("VTT ready. Data dir: %s  mock pipeline: %s", settings.data_dir, settings.mock)
    yield
    if svc.watcher:
        svc.watcher.stop()
    await svc.jobs.stop()
    svc.table.flush()
    svc.db.close()


app = FastAPI(title="Living World Engine · Tabletop", version=__version__, lifespan=lifespan)


# --------------------------------------------------------------------------- REST
class GenerateRequest(BaseModel):
    description: str = Field(min_length=3, max_length=600)
    style: str = Field(default="", max_length=80)
    animate: bool = True
    push: bool = False
    title: str | None = Field(default=None, max_length=80)
    # e.g. "lwe:Location/the-docks", so the world engine can find what it asked for
    tags: list[str] = Field(default_factory=list, max_length=8)


class TokenRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=3, max_length=600)
    tags: list[str] = Field(default_factory=list, max_length=8)


class TokenPlace(BaseModel):
    asset_id: str | None = None
    name: str | None = Field(default=None, max_length=60)
    x: float | None = None
    y: float | None = None
    size: float | None = None
    hidden: bool = False
    color: str | None = None


class LogNote(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class AssetPatch(BaseModel):
    title: str = Field(min_length=1, max_length=80)


@app.get("/api/health")
async def health() -> dict:
    return {"ok": True, "version": __version__}


@app.get("/api/config")
async def config() -> dict:
    return {
        "version": __version__,
        "mock": settings.mock,
        "styles": STYLES,
        "animationEnabled": settings.mock or bool(settings.comfy_video_url),
        "watchInbox": settings.watch_inbox,
        "defaultHexPx": settings.default_hex_px,
        "engineUrl": settings.engine_public_url or None,
    }


@app.get("/api/state")
async def get_state() -> dict:
    return svc.table.snapshot()


@app.get("/api/maps")
async def list_maps(type: str = "map") -> list[dict]:
    if type not in ("map", "token"):
        raise HTTPException(400, "type must be map or token")
    return svc.db.list_assets(type)


def _asset_or_404(asset_id: str) -> dict:
    asset = svc.db.get_asset(asset_id)
    if not asset:
        raise HTTPException(404, "Asset not found")
    return asset


@app.get("/api/maps/{asset_id}")
async def get_map(asset_id: str) -> dict:
    return _asset_or_404(asset_id)


@app.patch("/api/maps/{asset_id}")
async def rename_map(asset_id: str, patch: AssetPatch) -> dict:
    asset = _asset_or_404(asset_id)
    asset["title"] = patch.title.strip()
    saved = svc.db.insert_asset(asset)
    await svc.hub.broadcast({"type": "library_changed"}, role="dm")
    return saved


@app.delete("/api/maps/{asset_id}")
async def delete_map(asset_id: str) -> dict:
    asset = _asset_or_404(asset_id)
    svc.db.delete_asset(asset_id)
    for key in ("media_path", "still_path", "thumb_path"):
        rel = asset.get(key)
        if not rel:
            continue
        p = (settings.data_dir / rel).resolve()
        if settings.data_dir in p.parents and p.is_file():
            p.unlink(missing_ok=True)
    if asset.get("source") == "plan":
        from .pipeline.plans import bare_path, geometry_path
        bare_path(asset_id).unlink(missing_ok=True)
        geometry_path(asset_id).unlink(missing_ok=True)
    await svc.table.asset_deleted(asset_id)
    await svc.hub.broadcast({"type": "library_changed"}, role="dm")
    return {"ok": True}


@app.post("/api/maps/{asset_id}/push")
async def push_map(asset_id: str) -> dict:
    asset = _asset_or_404(asset_id)
    if asset["asset_type"] != "map":
        raise HTTPException(400, "Only maps can be pushed to the table")
    await svc.table.push_map(asset)
    return {"ok": True}


@app.post("/api/table/clear")
async def clear_table() -> dict:
    await svc.table.push_map(None)
    return {"ok": True}


@app.get("/api/table/tokens")
async def table_tokens() -> dict:
    """Every token on the current map, hidden ones included (DM view)."""
    return {"tokens": svc.table.tokens_for("dm")}


@app.post("/api/table/tokens")
async def place_token(body: TokenPlace) -> dict:
    """Put a token on the current map (at the centre of the view unless x/y are given)."""
    token = await svc.table.add_token(body.model_dump(exclude_none=True))
    if not token:
        raise HTTPException(400, "Not a token in the library, or the map has too many tokens")
    return token


@app.put("/api/maps/{map_id}/tokens")
async def set_map_tokens(map_id: str, body: list[TokenPlace]) -> dict:
    """Lay out a library map's tokens (replacing them), whether or not it is on the table."""
    asset = svc.db.get_asset(map_id)
    if not asset or asset.get("asset_type") != "map":
        raise HTTPException(404, "No such map")
    if len(body) > 200:
        raise HTTPException(400, "Too many tokens")
    tokens = await svc.table.set_map_tokens(map_id, [t.model_dump(exclude_none=True) for t in body])
    return {"tokens": len(tokens)}


@app.delete("/api/table/tokens")
async def clear_tokens() -> dict:
    await svc.table.clear_tokens()
    return {"ok": True}


@app.get("/api/maps/{asset_id}/view")
async def map_view(asset_id: str) -> dict:
    """How a map sits on the table: mode, pxPerSquare (image px per 5 ft square), centre.
    The world engine uses pxPerSquare to place battle maps on its globe at true scale."""
    asset = _asset_or_404(asset_id)
    view = svc.table.view_for(asset)
    return {**view, "width": asset.get("width"), "height": asset.get("height"),
            "metresPerPx": round(1.524 / view["pxPerSquare"], 6) if view.get("pxPerSquare") else None}


@app.get("/api/maps/{asset_id}/rooms")
async def map_rooms(asset_id: str) -> dict:
    """A Map Studio map's rooms as fog shapes (fractions of the picture), for revealing a room in one click. Maps
    not drawn in the Studio have none."""
    from .studio.document import Document
    from .studio.rooms import rooms_of

    asset = _asset_or_404(asset_id)
    doc_id = next((t.removeprefix("studio:") for t in asset.get("tags") or [] if str(t).startswith("studio:")), None)
    row = svc.db.get_studio(doc_id) if doc_id else None
    if not row:
        return {"rooms": []}
    return {"rooms": rooms_of(Document.model_validate(row["doc"]))}


# ------------------------------------------------------------------ world scene
MAX_SCENE_BYTES = 200_000


@app.get("/api/scene")
async def get_scene() -> dict:
    return {"scene": svc.table.scene}


@app.post("/api/scene")
async def set_scene(scene: dict[str, Any]) -> dict:
    """World context for the place on the table, pushed by the Living World Engine:
    who is here, who holds it, rumors to read aloud, creatures with SRD stats. Shown on /dm only."""
    import json as _json

    if len(_json.dumps(scene)) > MAX_SCENE_BYTES:
        raise HTTPException(413, "Scene too large")
    if not isinstance(scene.get("place"), dict) or not scene["place"].get("name"):
        raise HTTPException(400, "A scene needs place.name")
    await svc.table.set_scene(scene)
    return {"ok": True}


@app.delete("/api/scene")
async def clear_scene() -> dict:
    await svc.table.set_scene(None)
    return {"ok": True}


def _check_tags(tags: list[str]) -> None:
    if any(len(t) > 120 for t in tags):
        raise HTTPException(400, "Tags must be at most 120 characters")


@app.post("/api/generate")
async def generate(req: GenerateRequest) -> dict:
    _check_tags(req.tags)
    return await svc.jobs.submit("generate", req.model_dump())


@app.post("/api/tokens")
async def generate_token(req: TokenRequest) -> dict:
    """Paint a round top-down token (portrait) for a character or creature."""
    _check_tags(req.tags)
    return await svc.jobs.submit("token", req.model_dump())


@app.post("/api/upload")
async def upload(
    file: UploadFile = File(...),
    mode: str = Form("display"),      # display | animate
    push: bool = Form(False),
    title: str = Form(""),
    tags: str = Form(""),             # comma-separated, e.g. "lwe-overland:living_world" from the world engine
) -> dict:
    name = Path(file.filename or "upload.png").name
    ext = Path(name).suffix.lower()
    if ext not in IMAGE_EXTS + VIDEO_EXTS:
        raise HTTPException(400, f"Unsupported file type {ext!r}")
    if mode == "animate" and ext not in IMAGE_EXTS:
        raise HTTPException(400, "Only images can be queued for animation")
    dest = settings.uploads_dir / f"{flows.new_id()}{ext}"
    with dest.open("wb") as fh:
        await asyncio.to_thread(shutil.copyfileobj, file.file, fh, 1024 * 1024)
    stem_title = title.strip() or flows.nice_title(Path(name).stem)

    if mode == "animate":
        job = await svc.jobs.submit("animate", {"path": str(dest), "source": "imported", "title": stem_title, "push": push})
        return {"queued": True, "job": job}

    tag_list = [t.strip()[:120] for t in tags.split(",") if t.strip()][:8]
    asset = await asyncio.to_thread(flows.import_static, svc.db, file_path=dest, title=stem_title, tags=tag_list)
    await svc.hub.broadcast({"type": "asset_added", "asset": asset}, role="dm")
    if push:
        await svc.table.push_map(asset)
    return {"queued": False, "asset": asset}


class PlanRequest(BaseModel):
    url: str = Field(min_length=10, max_length=2000)
    title: str = Field(default="Town plan", max_length=80)
    tags: list[str] = Field(default_factory=list, max_length=8)
    push: bool = False
    legend: dict[str, Any] | None = None  # {"title", "places": [{"name", "kind", "faction"}]}: a key beside the plan


@app.post("/api/plans")
async def save_plan(body: PlanRequest) -> dict:
    """Queue saving a town plan (a Watabou generator link) to the library; poll the job like a painting."""
    from .pipeline import plans
    try:
        plans.check_url(body.url)
    except plans.PlanError as e:
        raise HTTPException(400, str(e)) from e
    return await svc.jobs.submit("plan", body.model_dump())


@app.post("/api/plans/upload")
async def upload_plan(file: UploadFile = File(...), geometry: UploadFile | None = File(None),
                      meta: str = Form("{}")) -> dict:
    """A plan the engine drew itself (its own city generator): kept like a rendered one (bare picture, geometry,
    key and pins). ``meta``: JSON ``{"title", "tags", "legend", "push", "description"}``."""
    from PIL import Image

    from .pipeline import plans
    try:
        m = json.loads(meta)
        png = await file.read()
        Image.open(io.BytesIO(png)).verify()
        geo = json.loads(await geometry.read()) if geometry else None
    except Exception as e:  # noqa: BLE001 - a bad upload is the caller's mistake
        raise HTTPException(400, f"Not a plan: {e}") from e
    asset = await asyncio.to_thread(
        plans.store_plan, svc.db, png=png, geometry=geo, title=(m.get("title") or "Town plan")[:80],
        tags=m.get("tags") or [], legend=m.get("legend"),
        description=m.get("description") or "Town plan drawn by the world engine")
    if m.get("push"):
        await svc.table.push_map(asset)
    await svc.hub.broadcast({"type": "library_changed"}, role="dm")
    return asset


class BattlemapContext(BaseModel):
    """A map already made next door, to paint up to: its library id and its centre's offset from this map's."""
    map_id: str = Field(max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    dx: float = Field(ge=-2000, le=2000)  # metres east
    dy: float = Field(ge=-2000, le=2000)  # metres north


class BattlemapRequest(BaseModel):
    """A battle map rendered from a town plan by the battle-map worker: a saved plan's (``plan_id``) or a plan given
    whole (``plan``: GeoJSON, a generator's export or a plan laid on the globe, with its ``land``)."""
    plan_id: str | None = Field(default=None, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    plan: dict[str, Any] | None = None
    land: dict[str, Any] | None = None
    at: str = Field(default="market", max_length=80)    # market, gate, docks, green..., "X,Y" metres, "lonlat:LON,LAT"
    size: str = Field(default="40x28", pattern=r"^\d{1,3}x\d{1,3}$")
    condition: str | None = Field(default=None, pattern="^(pristine|kept|worn|overgrown)$")
    description: str | None = Field(default=None, max_length=4000)  # picks the condition when none is given
    climate: str | None = Field(default=None, pattern="^(dry|warm|temperate|wet|cold)$")  # what neglect looks like there
    people: str | None = Field(default=None, pattern="^(dwarf|wood_elf|high_elf|halfling|orc|lizardfolk|gnome|necropolis|arcane)$")  # who builds (none: from the description)
    culture: str | None = Field(default=None, pattern="^(generic|naval|highland|river|lake|nomadic|hunting)$")  # what they live by
    district: str | None = Field(default=None, pattern="^(rich|ordinary|poor)$")  # none: from the plan
    title: str | None = Field(default=None, max_length=80)
    subtitle: str | None = Field(default=None, max_length=120)
    paint: bool = True
    tags: list[str] = Field(default_factory=list, max_length=8)
    margin: int = Field(default=0, ge=0, le=8)  # squares rendered round the map, painted to match ``context``
    context: list[BattlemapContext] = Field(default_factory=list, max_length=8)
    push: bool = False


@app.put("/api/comfy-pool")
async def put_comfy_pool(body: dict) -> dict:
    """The engine's list of helper machines' ComfyUI (#143); in multi-user mode the gateway takes this instead."""
    from .pipeline import comfy_pool
    return {"servers": comfy_pool.save(body.get("servers") or [])}


@app.put("/api/battlemap-pool")
async def put_battlemap_pool(body: dict) -> dict:
    """The engine's list of helper machines' battle-map workers (#158); in multi-user mode the gateway takes this."""
    from .pipeline import battlemap_pool
    return {"workers": battlemap_pool.save(body.get("workers") or [])}


@app.get("/api/battlemap-pool")
async def get_battlemap_pool() -> dict:
    """The farm as this table sees it (no keys), with each worker's load (jobs waiting a lane; null: not usable)."""
    from .pipeline import battlemap_pool
    return {"workers": [{"url": w.url, "name": w.name, "configured": i == 0 and bool(settings.battlemap_url),
                         "load": n} for i, (w, n) in enumerate(await battlemap_pool.loads())]}


@app.get("/api/comfy-pool")
async def get_comfy_pool() -> dict:
    from .pipeline import comfy_pool
    return {"servers": comfy_pool.servers()}


@app.get("/api/battlemaps/health")
async def battlemap_health() -> dict:
    """Is the battle-map worker there (and its Blender, textures and ComfyUI)?"""
    from .pipeline import battlemaps
    return await battlemaps.health()


@app.post("/api/battlemaps")
async def make_battlemap(body: BattlemapRequest) -> dict:
    """Queue a battle map rendered (and painted) from a town plan; poll the job like a painting."""
    from .pipeline import battlemaps
    if not (body.plan_id or body.plan):
        raise HTTPException(400, "Give plan_id (a saved plan) or plan (its GeoJSON)")
    from .pipeline import battlemap_pool
    if not battlemap_pool.workers():
        raise HTTPException(503, "No battle-map worker configured (BATTLEMAP_URL) and none on the helper machines")
    if body.plan_id and not body.plan:
        try:
            battlemaps.plan_geometry(body.plan_id)
        except battlemaps.BattlemapError as e:
            raise HTTPException(409, str(e)) from e
    _check_tags(body.tags)
    job = body.model_dump()
    if body.plan or body.land:  # kept on disk, not in the job's row (a plan on the globe can be megabytes)
        path = settings.uploads_dir / f"{flows.new_id()}.battlemap.json"
        path.write_text(json.dumps({"plan": body.plan, "land": body.land}), "utf-8")
        job.update(plan=None, land=None, geometry_path=str(path))
    return await svc.jobs.submit("battlemap", job)


class PlanKey(BaseModel):
    legend: dict[str, Any] | None = None


@app.post("/api/plans/{asset_id}/key")
async def rekey_plan(asset_id: str, body: PlanKey) -> dict:
    """Redraw a saved plan's key and pins (no new render); the table follows if the plan is on it."""
    from .pipeline import plans
    try:
        asset = await asyncio.to_thread(plans.rekey, svc.db, asset_id, body.legend)
    except KeyError as e:
        raise HTTPException(404, "No such town plan") from e
    except plans.PlanError as e:
        raise HTTPException(409, str(e)) from e
    if (svc.table.state.get("map") or {}).get("id") == asset_id:
        await svc.table.push_map(asset)
    await svc.hub.broadcast({"type": "library_changed"}, role="dm")
    return {"asset": asset, "bare": f"/media/maps/plans/{asset_id}.png"}


@app.get("/api/jobs")
async def list_jobs() -> list[dict]:
    return svc.db.list_jobs()


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str) -> dict:
    job = svc.db.get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job


# ------------------------------------------------------------------ session log
@app.get("/api/session-log")
async def get_session_log() -> dict:
    """What happened at the table this session: DM notes, maps shown, world scenes visited.
    The world engine reads it to pre-fill the next forecast's session summary."""
    return {"entries": svc.db.list_log()}


@app.post("/api/session-log")
async def add_session_note(note: LogNote) -> dict:
    return await svc.table.log("note", note.text.strip())


@app.delete("/api/session-log/{entry_id}")
async def delete_session_entry(entry_id: int) -> dict:
    svc.db.delete_log(entry_id)
    await svc.hub.broadcast({"type": "log_full", "entries": svc.db.list_log()}, role="dm")
    return {"ok": True}


@app.delete("/api/session-log")
async def clear_session_log() -> dict:
    """Start a new session."""
    svc.db.clear_log()
    await svc.hub.broadcast({"type": "log_full", "entries": []}, role="dm")
    return {"ok": True}


@app.post("/api/library/changed")
async def library_changed() -> dict:
    """Lets out-of-process tools (the seeder CLI) tell open /dm panels to refresh."""
    await svc.hub.broadcast({"type": "library_changed"}, role="dm")
    return {"ok": True}


# ------------------------------------------------------------------------ WebSocket
@app.websocket("/ws")
async def websocket(ws: WebSocket) -> None:
    role = ws.query_params.get("role", "dm")
    if role not in ("table", "dm"):
        await ws.close(code=1008)
        return
    await ws.accept()
    svc.hub.add(ws, role)
    try:
        await svc.hub.send(ws, {"type": "state", "state": svc.table.snapshot()})
        await svc.hub.send(ws, {"type": "tokens", "tokens": svc.table.tokens_for(role)})
        if role == "dm":
            await svc.hub.send(ws, {"type": "jobs", "jobs": svc.db.list_jobs()})
            await svc.hub.send(ws, {"type": "scene", "scene": svc.table.scene})
            await svc.hub.send(ws, {"type": "log_full", "entries": svc.db.list_log()})
        await svc.table.broadcast_clients()
        while True:
            msg = await ws.receive_json()
            if isinstance(msg, dict):
                await svc.table.handle(ws, role, msg)
    except (WebSocketDisconnect, RuntimeError):
        pass
    except Exception:  # noqa: BLE001
        log.exception("websocket error")
    finally:
        svc.hub.remove(ws)
        await svc.table.broadcast_clients()


# ------------------------------------------------------------------ Map Studio (epic #76)
class StudioBody(BaseModel):
    doc: dict[str, Any]


class StudioExport(BaseModel):
    push: bool = False


def _studio_doc(body: dict[str, Any]):
    from pydantic import ValidationError

    from .studio.document import Document
    try:
        return Document.model_validate(body)
    except ValidationError as e:
        raise HTTPException(422, e.errors(include_url=False)) from e


def _studio_row(doc_id: str) -> dict[str, Any]:
    row = svc.db.get_studio(doc_id)
    if not row:
        raise HTTPException(404, "No such Studio map")
    return row


class PackCreate(BaseModel):
    title: str = Field(min_length=1, max_length=60)
    theme: str = "temperate"
    variants: dict[str, int] = Field(default_factory=dict)  # material / object / decal -> how many of each
    only: list[str] = Field(default_factory=list, max_length=200)  # just these assets of the theme
    paint: bool = True


class PackStatus(BaseModel):
    status: str


def _pack_or_404(pack_id: str) -> dict[str, Any]:
    from .studio import packs
    try:
        m = packs.load(pack_id)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    if not m:
        raise HTTPException(404, "No such pack")
    return m


@app.get("/api/studio/themes")
async def studio_themes() -> list[dict]:
    """The themes a pack can be made from (#78), with how many materials, objects and decals each has."""
    from .studio import packs
    return packs.themes()


@app.get("/api/studio/packs")
async def studio_packs() -> list[dict]:
    from .studio import packs
    return packs.list_packs()


@app.post("/api/studio/packs")
async def studio_pack_create(body: PackCreate) -> dict:
    """A new asset pack from a theme; ``paint`` queues the GPU job that paints it (one picture per variant)."""
    from .studio import packs
    try:
        m = packs.create(body.title, body.theme, body.variants, body.only or None)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    job = await svc.jobs.submit("studio_pack", {"pack": m["id"]}) if body.paint else None
    return {"pack": packs.summary(m), "job": job}


@app.get("/api/studio/packs/{pack_id}")
async def studio_pack_get(pack_id: str) -> dict:
    return _pack_or_404(pack_id)


@app.post("/api/studio/packs/{pack_id}/paint")
async def studio_pack_paint(pack_id: str) -> dict:
    """Paint whatever the pack has no picture for yet (after re-rolls, or a stopped job)."""
    _pack_or_404(pack_id)
    return {"job": await svc.jobs.submit("studio_pack", {"pack": pack_id})}


@app.put("/api/studio/packs/{pack_id}/assets/{name}/{index}")
async def studio_pack_status(pack_id: str, name: str, index: int, body: PackStatus) -> dict:
    """Keep or reject a variant (rejected ones are never drawn), or put it back to pending."""
    from .studio import packs
    _pack_or_404(pack_id)
    try:
        packs.set_status(pack_id, name, index, body.status)
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e)) from e
    return {"ok": True}


@app.post("/api/studio/packs/{pack_id}/assets/{name}/{index}/reroll")
async def studio_pack_reroll(pack_id: str, name: str, index: int) -> dict:
    """Throw a variant away and paint a new one."""
    from .studio import packs
    _pack_or_404(pack_id)
    try:
        packs.reroll(pack_id, name, index)
    except KeyError as e:
        raise HTTPException(400, str(e)) from e
    return {"job": await svc.jobs.submit("studio_pack", {"pack": pack_id, "only": [[name, index]]})}


MAX_PACK_ZIP = 4 * 1024 ** 3


@app.post("/api/studio/packs/import")
async def studio_pack_import(file: UploadFile = File(...), title: str = Form(""),
                             px_per_square: float = Form(200.0)) -> dict:
    """A zip of bought or downloaded pictures as a pack (#79): opaque ones become grounds, transparent ones objects or
    clutter, sized in squares by ``px_per_square`` (the maker's stated scale)."""
    from .studio import importer, packs
    name = Path(file.filename or "pack.zip").name
    if Path(name).suffix.lower() != ".zip":
        raise HTTPException(400, "Upload a .zip of pictures")
    dest = settings.uploads_dir / f"pack-{flows.new_id()}.zip"
    size = 0
    try:
        with dest.open("wb") as fh:
            while chunk := await file.read(4 * 1024 * 1024):
                size += len(chunk)
                if size > MAX_PACK_ZIP:
                    raise HTTPException(413, "The zip is larger than 4 GB")
                fh.write(chunk)
        try:
            m = await asyncio.to_thread(importer.import_zip, dest, title.strip() or Path(name).stem, px_per_square)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
    finally:
        dest.unlink(missing_ok=True)
    summary = packs.summary(m)
    await svc.hub.broadcast({"type": "studio_pack", "pack": summary}, role="dm")
    return {"pack": summary, "skipped": m.get("skipped", [])}


class PackReroll(BaseModel):
    items: list[tuple[str, int]] = Field(default_factory=list, max_length=500)
    flagged: bool = False  # every picture the cut-out check flags (not the ones kept)


@app.post("/api/studio/packs/{pack_id}/audit")
async def studio_pack_audit(pack_id: str) -> dict:
    """Check every object's cut-out for key colour left behind; returns the ones that aren't clean."""
    from .studio import packs
    _pack_or_404(pack_id)
    flagged = await asyncio.to_thread(packs.audit, pack_id)
    return {"flagged": [list(f) for f in flagged]}


@app.post("/api/studio/packs/{pack_id}/reroll")
async def studio_pack_reroll_many(pack_id: str, body: PackReroll) -> dict:
    """Throw several pictures away (or every flagged one) and paint new ones in one job."""
    from .studio import packs
    _pack_or_404(pack_id)
    items = [tuple(i) for i in body.items]
    if body.flagged:
        items += [f for f in await asyncio.to_thread(packs.audit, pack_id) if f not in items]
    if not items:
        return {"job": None, "items": []}
    try:
        packs.reroll_many(pack_id, items)
    except KeyError as e:
        raise HTTPException(400, str(e)) from e
    job = await svc.jobs.submit("studio_pack", {"pack": pack_id, "only": [list(i) for i in items]})
    return {"job": job, "items": [list(i) for i in items]}


@app.delete("/api/studio/packs/{pack_id}")
async def studio_pack_delete(pack_id: str) -> dict:
    from .studio import packs
    _pack_or_404(pack_id)
    packs.delete(pack_id)
    return {"ok": True}


@app.get("/api/studio/packs/{pack_id}/files/{rel:path}")
async def studio_pack_file(pack_id: str, rel: str):
    from .studio import packs
    _pack_or_404(pack_id)
    try:
        p = packs.file_path(pack_id, rel)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    if not p.is_file():
        raise HTTPException(404, "No such file")
    return FileResponse(p, headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/studio/catalogue")
async def studio_catalogue() -> dict:
    """What a Studio map can be made of: materials, stamps, layer kinds, path styles, doors, light."""
    from .studio.service import catalogue
    return catalogue()


@app.get("/api/studio/swatch/{kind}/{name}.webp")
async def studio_swatch(kind: str, name: str, px: int = 96):
    """A small picture of a built-in material (a square of its tile at the maps' scale) or object (its stamp), for
    the editor's browser. Pack art has its own files (``/api/studio/packs/{id}/files/...``)."""
    from fastapi.responses import Response

    from .studio.service import swatch
    px = max(16, min(256, px))
    try:
        data = await asyncio.to_thread(swatch, kind, name, px)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    return Response(data, media_type="image/webp", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/studio")
async def studio_list() -> list[dict]:
    return svc.db.list_studio()


@app.post("/api/studio")
async def studio_create(body: StudioBody) -> dict:
    from .studio.service import new_id
    doc = _studio_doc(body.doc)
    return svc.db.put_studio(new_id(), doc.title, doc.model_dump())


@app.get("/api/studio/{doc_id}")
async def studio_get(doc_id: str) -> dict:
    return _studio_row(doc_id)


@app.put("/api/studio/{doc_id}")
async def studio_put(doc_id: str, body: StudioBody) -> dict:
    _studio_row(doc_id)
    doc = _studio_doc(body.doc)
    return svc.db.put_studio(doc_id, doc.title, doc.model_dump())


@app.delete("/api/studio/{doc_id}")
async def studio_delete(doc_id: str) -> dict:
    """Forget the document (its exported library map stays)."""
    from .studio.service import doc_dir
    _studio_row(doc_id)
    svc.db.delete_studio(doc_id)
    shutil.rmtree(doc_dir(doc_id), ignore_errors=True)
    return {"ok": True}


@app.put("/api/studio/{doc_id}/masks/{mask_id}")
async def studio_mask(doc_id: str, mask_id: str, file: UploadFile = File(...)) -> dict:
    """A painted mask (white = covered) for a terrain or water splat: refer to it as ``masks/<mask_id>.png``."""
    from .studio.service import save_mask
    _studio_row(doc_id)
    data = await file.read()
    if len(data) > 20_000_000:
        raise HTTPException(413, "Mask too large")
    try:
        return {"mask": await asyncio.to_thread(save_mask, doc_id, mask_id, data)}
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except OSError as e:
        raise HTTPException(400, f"Not an image: {e}") from e


@app.get("/api/studio/{doc_id}/preview.webp")
async def studio_preview(doc_id: str, width: int = 1200, dm: bool = True):
    """The map, smaller, for the DM (``dm=false``: as the table will see it)."""
    from fastapi.responses import Response

    from .studio.service import preview
    row = _studio_row(doc_id)
    doc = _studio_doc(row["doc"])
    data = await asyncio.to_thread(preview, doc, doc_id, width, dm)
    return Response(data, media_type="image/webp", headers={"Cache-Control": "no-store"})


@app.post("/api/studio/{doc_id}/export")
async def studio_export(doc_id: str, body: StudioExport | None = None) -> dict:
    """Render the table's copy at full size into the library at true scale (exporting again updates it); ``push``
    puts it on the table."""
    from .studio.service import export
    _studio_row(doc_id)
    out = await asyncio.to_thread(export, svc.db, doc_id)
    if body and body.push:
        await svc.table.push_map(out["asset"])
    await svc.hub.broadcast({"type": "library_changed"}, role="dm")
    return out


# ------------------------------------------------------------------- media + SPA
# Only expose media sub-folders (never the DB folder).
for sub in ("maps", "thumbs", "starter_pack"):
    (settings.data_dir / sub).mkdir(parents=True, exist_ok=True)
    app.mount(f"/media/{sub}", StaticFiles(directory=settings.data_dir / sub), name=f"media-{sub}")

DIST = settings.frontend_dist
if (DIST / "index.html").is_file():
    if (DIST / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str):
        if full_path.startswith(("api/", "media/", "ws")):
            raise HTTPException(404)
        candidate = (DIST / full_path).resolve()
        if full_path and DIST.resolve() in candidate.parents and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})
else:
    @app.get("/", include_in_schema=False)
    async def no_frontend():
        return JSONResponse({
            "message": "Frontend not built. Run `npm run build` in ./frontend, or use the Vite dev server on :5173.",
            "table": "/table", "dm": "/dm", "api": "/docs",
        })
