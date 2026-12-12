"""The battle-map worker: a small HTTP service that turns a settlement plan into an illustrated battle map.

    BLENDER=/path/to/blender BATTLEMAP_ASSETS=/path/to/assets COMFY_URL=http://gpu-pc:8188 \\
        uvicorn battlemap.worker:app --host 0.0.0.0 --port 8095

Runs where Blender (and a GPU for Cycles) is; the painted finish runs on ComfyUI, which may be another machine. Jobs
go through two lanes, each one job at a time and in order: the render lane (prep and render, on this machine's card)
and the paint lane (paint and furnish), so with ComfyUI on another machine the next map renders while the last one is
painted. With ComfyUI here (``COMFY_URL`` on this machine, or ``BATTLEMAP_LANES=1``) the two share one card, so a job
goes through both before the next starts. The stages:

1. ``prep``: the window of the plan (``at``: a feature such as ``market`` or ``gate``, a point in plan metres
   ``X,Y``, or ``lonlat:LON,LAT`` for a plan laid on the globe), its condition from ``condition`` or the place's
   ``description`` (:mod:`battlemap.condition`).
2. ``render``: Blender builds the window as a 3D scene and renders it straight down (``blender/build.py``).
3. ``paint``: ComfyUI repaints it in the illustrated style (:mod:`battlemap.paint`). When ComfyUI can't be reached
   the render is used as it is and the job says ``painted: false``.
4. ``furnish``: a name tag on each named building (the smithy, the inn; unless ``labels`` is false), and the title
   cartouche, compass and "1 square = 5 feet" (when a ``title`` is given).

Jobs live in memory (and their files under ``BATTLEMAP_WORK``) for a day. ``BATTLEMAP_KEY``, when set, must come
as the ``X-Battlemap-Key`` header on every call but ``/health``.
"""
from __future__ import annotations

import contextlib
import json
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import comfy_pick, condition, paint, prep
from .furnish import furnish, labels
from .grade import grade

HERE = Path(__file__).parent
BLENDER = os.environ.get("BLENDER", "blender")
ASSETS = Path(os.environ.get("BATTLEMAP_ASSETS") or HERE / "assets")
WORK = Path(os.environ.get("BATTLEMAP_WORK") or Path(tempfile.gettempdir()) / "battlemap")
COMFY_URL = os.environ.get("COMFY_URL", "http://127.0.0.1:8188")
KEY = os.environ.get("BATTLEMAP_KEY", "")
SCALE = float(os.environ.get("BATTLEMAP_SCALE", "0.5"))  # of 140 px a square: 0.5 = 70 px a square
RENDER_TIMEOUT_S = int(os.environ.get("BATTLEMAP_RENDER_TIMEOUT_S", "1800"))
KEEP_S = 24 * 3600
PX_PER_SQUARE = round(140 * SCALE)
# render the next map while the last is painted: only when the painter has a card of its own
LANES = int(os.environ.get("BATTLEMAP_LANES") or
            (1 if (urlparse(COMFY_URL).hostname or "") in ("127.0.0.1", "localhost", "::1") else 2))


class JobRequest(BaseModel):
    plan: dict[str, Any]                       # GeoJSON FeatureCollection: a generator's export or a plan on the globe
    land: dict[str, Any] | None = None         # GeoJSON Feature (or geometry) of the land, for a plan on the globe
    at: str = Field(default="market", max_length=80)
    size: str = Field(default="40x28", pattern=r"^\d{1,3}x\d{1,3}$")
    condition: str | None = None               # pristine | kept | worn | overgrown; None: from the description
    climate: str | None = None                 # dry | warm | temperate | wet | cold (from the biome): wear and materials
    people: str | None = None                  # who builds: dwarf, wood_elf, ... (condition.PEOPLES); none: the climate's
    culture: str | None = None                 # what they live by: naval, highland, ... (condition.CULTURES)
    district: str | None = None                # rich | ordinary | poor; none: from the plan's district names
    description: str | None = Field(default=None, max_length=4000)
    title: str | None = Field(default=None, max_length=80)
    subtitle: str | None = Field(default=None, max_length=120)
    mode: str = Field(default="day", pattern="^(day|evening)$")
    paint: bool = True
    comfy: list[dict[str, Any]] = Field(default_factory=list, max_length=32)  # helper machines' ComfyUI (#143)
    labels: bool = True                        # a name tag on each smithy, inn, temple...
    seed: int = 5
    # one tile of a map made over time: ``margin`` squares rendered round it and painted to match ``context``, the
    # maps already made next door ({"image": base64 JPEG, "dx", "dy": its centre, metres east and north of this
    # one's}); the padded picture is kept (``/jobs/{id}/image?padded=true``) for the maps made after it
    margin: int = Field(default=0, ge=0, le=8)
    context: list[dict[str, Any]] = Field(default_factory=list, max_length=8)


JOBS: dict[str, dict[str, Any]] = {}
_queue: "queue.Queue[str]" = queue.Queue()  # waiting to render
_paints: "queue.Queue[tuple[str, dict[str, Any]]]" = queue.Queue()  # rendered, waiting to paint
_lock = threading.Lock()
_started = False


def _check_key(x_battlemap_key: str | None = Header(default=None)) -> None:
    if KEY and x_battlemap_key != KEY:
        raise HTTPException(401, "Wrong or missing X-Battlemap-Key")


_device: dict[str, Any] = {"gpu": None, "kind": None, "started": False}


def _probe_device() -> None:
    """Ask Blender once whether it has a card to render on (blender/device.py). A machine without one takes the
    best part of an hour for a map, so the helper keeps it out of the farm unless told otherwise (#159)."""
    try:
        out = subprocess.run([BLENDER, "-b", "--factory-startup", "-P", str(HERE / "blender" / "device.py"), "--",
                              str(HERE / "blender")], capture_output=True, text=True, timeout=300).stdout
        line = next((ln for ln in out.splitlines() if ln.startswith("DEVICE ")), "")
        if line:
            _, device, kind = line.split()[:3]
            _device.update(gpu=device == "GPU", kind=kind)
    except (OSError, subprocess.SubprocessError, ValueError):
        pass


def _start_probe() -> None:
    with _lock:
        if _device["started"]:
            return
        _device["started"] = True
    if shutil.which(BLENDER) or Path(BLENDER).exists():
        threading.Thread(target=_probe_device, name="battlemap-device", daemon=True).start()


@contextlib.asynccontextmanager
async def _lifespan(_app):
    WORK.mkdir(parents=True, exist_ok=True)
    global _started
    with _lock:  # the lanes start once a process, however often the app starts (tests)
        if not _started:
            _started = True
            threading.Thread(target=_render_loop, name="battlemap-render", daemon=True).start()
            threading.Thread(target=_paint_loop, name="battlemap-paint", daemon=True).start()  # idle with one lane
    if os.environ.get("BATTLEMAP_PROBE", "1") != "0":
        _start_probe()
    yield


app = FastAPI(title="Battle-map worker", lifespan=_lifespan)


@app.get("/health")
def health() -> dict[str, Any]:
    blender = shutil.which(BLENDER) or (BLENDER if Path(BLENDER).exists() else None)
    return {"ok": bool(blender) and (ASSETS / "textures").is_dir(), "blender": blender,
            "assets": (ASSETS / "textures").is_dir(), "comfy": paint.reachable(COMFY_URL), "queued": _queue.qsize() + _paints.qsize(), "lanes": LANES,
            # jobs not finished (waiting or being worked on): the farm's measure of how busy it is (#158)
            "active": sum(1 for j in list(JOBS.values()) if j["status"] in ("queued", "running")),
            # renders on a card (True), on the processor (False), or not known yet (None: still asking Blender)
            "gpu": _device["gpu"], "device": _device["kind"],
            "px_per_square": PX_PER_SQUARE, "conditions": list(condition.LEVELS),
            "climates": list(condition.CLIMATES), "peoples": list(condition.PEOPLES),
            "cultures": list(condition.CULTURES), "districts": list(condition.DISTRICTS)}


@app.post("/jobs", dependencies=[Depends(_check_key)])
def submit(req: JobRequest) -> dict[str, Any]:
    if req.condition and req.condition not in condition.LEVELS:
        raise HTTPException(400, f"condition is one of {', '.join(condition.LEVELS)}")
    if req.climate and req.climate not in condition.CLIMATES:
        raise HTTPException(400, f"climate is one of {', '.join(condition.CLIMATES)}")
    for field, known in (("people", condition.PEOPLES), ("culture", condition.CULTURES),
                         ("district", condition.DISTRICTS)):
        if getattr(req, field) and getattr(req, field) not in known:
            raise HTTPException(400, f"{field} is one of {', '.join(known)}")
    if not isinstance(req.plan.get("features"), list):
        raise HTTPException(400, "plan must be a GeoJSON FeatureCollection")
    jid = uuid.uuid4().hex[:16]
    with _lock:
        _sweep()
        JOBS[jid] = {"id": jid, "status": "queued", "stage": "queued", "progress": None, "error": None,
                     "painted": None, "condition": None, "climate": None, "people": None,
                     "culture": None, "district": None, "px_per_square": PX_PER_SQUARE, "created": time.time(),
                     "req": req.model_dump()}
    _queue.put(jid)
    return _public(JOBS[jid])


@app.get("/jobs/{jid}", dependencies=[Depends(_check_key)])
def status(jid: str) -> dict[str, Any]:
    job = JOBS.get(jid)
    if not job:
        raise HTTPException(404, "No such job")
    return _public(job)


@app.get("/jobs/{jid}/image", dependencies=[Depends(_check_key)])
def image(jid: str, clean: bool = False, padded: bool = False) -> FileResponse:
    """The finished map; ``clean``: without the title, compass and scale (for the atlas, where it lies on the
    globe); ``padded``: the painted picture with its margin (a tile's, for the maps made next to it)."""
    job = JOBS.get(jid)
    if not job or job["status"] != "done":
        raise HTTPException(404, "No finished map for that job")
    if padded and not job.get("padded"):
        raise HTTPException(404, "That map has no padded picture")
    path = job["padded"] if padded else job["clean"] if clean else job["image"]
    return FileResponse(path, media_type="image/jpeg",
                        filename=f"battlemap-{jid}{'-padded' if padded else '-clean' if clean else ''}.jpg")


def _public(job: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in job.items() if k not in ("req", "image", "clean", "padded")}


def _sweep() -> None:
    now = time.time()
    for jid in [j for j, job in JOBS.items() if job["status"] in ("done", "error") and now - job["created"] > KEEP_S]:
        shutil.rmtree(WORK / jid, ignore_errors=True)
        JOBS.pop(jid, None)


def _set(jid: str, **kw) -> None:
    with _lock:
        JOBS[jid].update(kw)


def run_job(jid: str) -> None:
    """Every stage of one job, in its own folder under WORK."""
    finish_job(jid, render_job(jid))


def render_job(jid: str) -> dict[str, Any]:
    """The render lane: the window laid out and rendered (and graded); what the paint lane needs to finish it."""
    job = JOBS[jid]
    req = JobRequest(**job["req"])
    d = WORK / jid
    d.mkdir(parents=True, exist_ok=True)
    (d / "plan.json").write_text(json.dumps(req.plan), "utf-8")
    land = None
    if req.land:
        land = d / "land.json"
        feat = req.land if req.land.get("type") == "Feature" else {"type": "Feature", "geometry": req.land}
        land.write_text(json.dumps(feat), "utf-8")
    _set(jid, status="running", stage="prep", progress=0.02)
    sw, sh = map(int, req.size.lower().split("x"))
    m = req.margin
    window = prep.prepare(str(d / "plan.json"), str(d / "window.json"), at=req.at, size=f"{sw + 2 * m}x{sh + 2 * m}",
                          land=str(land) if land else None, seed=req.seed, condition=req.condition,
                          describe=req.description, climate=req.climate, people=req.people, culture=req.culture,
                          district=req.district)
    _set(jid, condition=window["condition"], climate=window["climate"], people=window["people"],
         culture=window["culture"], district=window["district"], kind=window["kind"], squares=[sw, sh], margin=m,
         stage="render", progress=0.05)

    png = d / "render.png"
    env = {**os.environ, "BATTLEMAP_ASSETS": str(ASSETS)}
    cmd = [BLENDER, "-b", "-P", str(HERE / "blender" / "build.py"), "--", str(HERE / "blender"), str(png), str(SCALE),
           req.mode, "render", str(d / "window.json")]
    with open(d / "blender.log", "w", encoding="utf-8", errors="replace") as log:
        rc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, timeout=RENDER_TIMEOUT_S).returncode
    if rc != 0 or not png.exists():
        tail = (d / "blender.log").read_text("utf-8", errors="replace")[-1500:]
        raise RuntimeError(f"Blender failed (exit {rc}): {tail}")
    graded = d / "graded.png"
    grade(str(png), str(graded), req.mode)
    return {"window": window, "graded": graded}


def finish_job(jid: str, rendered: dict[str, Any]) -> None:
    """The paint lane: the render painted, cropped to the tile, named and titled."""
    req = JobRequest(**JOBS[jid]["req"])
    d = WORK / jid
    m = req.margin
    window, graded = rendered["window"], rendered["graded"]
    final = graded
    painted = False
    comfy = None
    if req.paint and req.comfy:  # helper machines' ComfyUI too: the least busy that has the painter's models
        comfy = comfy_pick.pick(COMFY_URL, req.comfy, paint.graph("x", 0, 0.5, 0.5, 0.5, 8, 8))
    elif req.paint and paint.reachable(COMFY_URL):
        comfy = COMFY_URL
    if comfy:
        _set(jid, stage="paint", progress=0.3)
        out = d / "painted.png"
        paint.paint(str(graded), str(out), window=str(d / "window.json"), comfy_url=comfy,
                    progress=lambda done, total: _set(jid, progress=round(0.3 + 0.65 * done / total, 3)),
                    context=_context(req.context, graded, d) if req.context else None)
        final, painted = out, True
    from PIL import Image
    padded = None
    if m:  # the tile itself is the middle; the painted margin is kept for the maps next door
        full = Image.open(final).convert("RGB")
        if painted:
            padded = d / "padded.jpg"
            full.save(padded, quality=92)
        px = m * PX_PER_SQUARE
        final = d / "core.png"
        full.crop((px, px, full.width - px, full.height - px)).save(final)
    clean = d / "clean.jpg"
    Image.open(final).convert("RGB").save(clean, quality=92)
    if req.labels:  # the named buildings' tags: on the table's map, not the clean one the globe shows
        named = d / "named.png"
        labels(Image.open(final).convert("RGBA"), window, PX_PER_SQUARE, m).convert("RGB").save(named)
        final = named
    if req.title:
        _set(jid, stage="furnish", progress=0.97)
        furnished = d / "furnished.png"
        furnish(str(final), str(furnished), title=req.title, sub=req.subtitle or "", px_per_square=PX_PER_SQUARE)
        final = furnished
    jpg = d / "map.jpg"
    Image.open(final).convert("RGB").save(jpg, quality=92)
    _set(jid, status="done", stage="done", progress=1.0, painted=painted, image=str(jpg), clean=str(clean),
         padded=str(padded) if padded else None)


def _context(context: list[dict[str, Any]], render: Path, d: Path):
    """The maps next door laid into this map's frame: their pixels (nearest first: a nearer one's paint wins where
    two overlap) and where they are. North is up on every map and all are at PX_PER_SQUARE, so each is placed by
    its centre's offset alone."""
    import base64
    import io

    import numpy as np
    from PIL import Image
    W, H = Image.open(render).size
    K = np.zeros((H, W, 3))
    M = np.zeros((H, W))
    px_m = PX_PER_SQUARE / 1.524
    for c in context:
        try:
            im = Image.open(io.BytesIO(base64.b64decode(c["image"]))).convert("RGB")
        except (KeyError, ValueError, OSError):
            continue
        x0 = round(W / 2 + float(c["dx"]) * px_m - im.width / 2)
        y0 = round(H / 2 - float(c["dy"]) * px_m - im.height / 2)
        sx0, sy0 = max(0, -x0), max(0, -y0)
        dx0, dy0 = max(0, x0), max(0, y0)
        w_, h_ = min(im.width - sx0, W - dx0), min(im.height - sy0, H - dy0)
        if w_ <= 0 or h_ <= 0:
            continue
        a = np.asarray(im).astype(float)[sy0:sy0 + h_, sx0:sx0 + w_]
        free = M[dy0:dy0 + h_, dx0:dx0 + w_] == 0
        K[dy0:dy0 + h_, dx0:dx0 + w_][free] = a[free]
        M[dy0:dy0 + h_, dx0:dx0 + w_][free] = 1
    if not M.any():
        return None
    Image.fromarray(K.astype(np.uint8)).save(d / "context.jpg", quality=85)
    return K, M


def _failed(jid: str, e: Exception) -> None:
    traceback.print_exc()
    _set(jid, status="error", stage="error", error=str(e)[:2000])


def _render_loop() -> None:
    while True:
        jid = _queue.get()
        try:
            if LANES > 1:
                rendered = render_job(jid)
                _set(jid, stage="rendered", progress=0.3)  # waiting for the painter
                _paints.put((jid, rendered))
            else:
                run_job(jid)
        except Exception as e:  # noqa: BLE001 - a failed job is reported, the worker carries on
            _failed(jid, e)


def _paint_loop() -> None:
    while True:
        jid, rendered = _paints.get()
        try:
            finish_job(jid, rendered)
        except Exception as e:  # noqa: BLE001
            _failed(jid, e)

