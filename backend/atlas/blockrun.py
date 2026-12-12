"""Building every block of the world in the background (epic #128, phase 3 #131).

``build_all`` makes each block that holds land (``atlas.blocks``; those touching the region's own map too, for the
land outside it), **nearest the region first**, in spawned worker processes (``atlas_block_workers``; 0 = here, one at
a time), never more in flight than there are workers, so it stops soon when asked. Blocks already made at the current
``BLOCK_VERSION`` are skipped and half-written ones (``*.part``) cleared, so a build cut off by a restart carries on
where it was. Worker processes run at a lower priority than the server and the parchment tiles.

``start`` runs it in a daemon thread per atlas folder, once the coarse world round the region (``atlas.outer``) is
made: that build replaces ``outer/`` whole, blocks included. Started for every atlas folder on disk at start-up and
whenever the atlas is opened (``start_all``, ``atlas.service.atlas_state``); ``status`` feeds the job tray. Off with
``atlas_world_blocks`` (as in tests).
"""
from __future__ import annotations

import json
import logging
import math
import os
import shutil
import subprocess
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

from atlas import blockgen, blocks

log = logging.getLogger(__name__)

PUBLISH_EVERY_S = 60.0  # the globe's joined tiles are remade at most this often while blocks are landing
DETAIL = "detail.json"  # in ``outer/``: the blocks on the globe ({"v", "blocks", "mask"}); tiles in detail.pmtiles

_status: dict[str, dict[str, Any]] = {}
_lock = threading.Lock()


def _gc_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(a)))


def order(fr: blocks.Frame) -> list[blocks.Block]:
    """The blocks to make (any with land outside the region's map), nearest the region first."""
    rf = fr.meta.get("region_frame")
    cx, cy = ((rf[0] + rf[2]) / 2, (rf[1] + rf[3]) / 2) if rf else (fr.meta["centre_lon"], 0.0)

    def dist(b: blocks.Block) -> float:
        w, s, e, n = b.bounds
        if rf and b.region:
            return 0.0
        # nearest point of the block to the region's centre
        lon = min(max(cx, w), e)
        lat = min(max(cy, s), n)
        return _gc_km(cx, cy, lon, lat)

    return sorted((b for b in fr.blocks if b.land_cells > 0), key=lambda b: (round(dist(b)), b.row, b.col))


def pending(folder: Path, fr: blocks.Frame) -> list[str]:
    return [b.id for b in order(fr) if not blockgen.block_made(folder, b.id)]


def _clear_parts(folder: Path) -> None:
    d = blockgen.blocks_dir(folder)
    if d.exists():
        for p in d.glob("*.part"):
            shutil.rmtree(p, ignore_errors=True)


def _lower_priority() -> None:
    try:
        os.nice(10)  # Linux (the server); Windows has no nice: left as is
    except (AttributeError, OSError):
        pass


def _build_one(folder: str, slug: str, block_id: str) -> dict[str, Any]:
    """In a worker process: the frame from disk, then the block."""
    f = Path(folder)
    from atlas import outer
    fr = blocks.load(outer.outer_dir(f))
    if fr is None:
        raise RuntimeError(f"no frame in {f}")
    return blockgen.build_block(f, slug, fr, block_id)


def build_all(folder: Path, slug: str, *, workers: int = 0, stop: threading.Event | None = None,
              limit: int | None = None, status: dict[str, Any] | None = None,
              on_block: Callable[[str], None] | None = None) -> list[str]:
    """Make the blocks still to make, nearest first. ``limit``: stop after that many (tests); ``stop``: finish the
    blocks in flight, start no more. Returns the ids made, in the order they finished."""
    fr = blocks.ensure_frame(folder, slug)
    if fr is None:
        return []
    _clear_parts(folder)
    todo = pending(folder, fr)
    if limit is not None:
        todo = todo[:limit]
    st = status if status is not None else {}
    st.update(total=len(order(fr)), done=len(order(fr)) - len(pending(folder, fr)))
    made: list[str] = []
    t = time.monotonic()
    publish(folder)  # blocks made before a restart, if they aren't on the globe yet
    # [when last joined, how long it took]: no new blocks start while joining, so it waits 3x its own time at least
    published = [time.monotonic(), time.monotonic() - t]

    def finished(bid: str) -> None:
        made.append(bid)
        st["done"] = st.get("done", 0) + 1
        if on_block:
            on_block(bid)
        if time.monotonic() - published[0] >= max(PUBLISH_EVERY_S, 3 * published[1]):
            t0 = time.monotonic()
            publish(folder)
            published[:] = [time.monotonic(), time.monotonic() - t0]

    if workers <= 0:
        for bid in todo:
            if stop is not None and stop.is_set():
                break
            blockgen.build_block(folder, slug, fr, bid)
            finished(bid)
        publish(folder)
        return made
    import multiprocessing
    from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
    with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn"),
                             initializer=_lower_priority) as pool:
        queue = list(todo)
        flying: dict[Any, str] = {}
        while queue or flying:
            while queue and len(flying) < workers and not (stop is not None and stop.is_set()):
                bid = queue.pop(0)
                flying[pool.submit(_build_one, str(folder), slug, bid)] = bid
            if not flying:
                break
            done, _ = wait(list(flying), return_when=FIRST_COMPLETED)
            for fut in done:
                bid = flying.pop(fut)
                fut.result()  # a block that failed stops the build (it is made again next time)
                finished(bid)
    publish(folder)
    return made


def _key(folder: Path) -> str:
    return f"{folder.resolve()}|{blocks.FRAME_VERSION}|{blockgen.BLOCK_VERSION}"


def start(folder: Path, slug: str) -> bool:
    """Build ``folder``'s blocks in the background unless switched off, already running or done, or the world round
    the region isn't made yet (or is a planet map's marker). Returns whether it started."""
    from atlas import outer
    from config import get_settings
    s = get_settings()
    if not (s.atlas_world_blocks and s.atlas_outer_world) or not outer.made(folder) or outer.ready(folder) is None:
        return False
    key = _key(folder)
    with _lock:
        st = _status.get(key)
        if st and (st["running"] or st["finished"]):
            return False
        st = _status[key] = {"running": True, "finished": False, "failed": None, "done": 0, "total": 0,
                             "started_at": time.time(), "finished_at": None, "slug": slug}

    def run() -> None:
        t0 = time.monotonic()
        try:
            made = build_all(folder, slug, workers=s.atlas_block_workers, status=st)
            st["finished"] = True
            log.info("World blocks for %s: %s made, %s of %s in all, %.0f s", slug, len(made), st["done"],
                     st["total"], time.monotonic() - t0)
        except Exception as e:  # noqa: BLE001 - the coarse world still shows; started again next time
            st["failed"] = str(e) or e.__class__.__name__
            log.exception("Building the world's blocks for %s failed", slug)
        finally:
            st["running"] = False
            st["finished_at"] = time.time()

    threading.Thread(target=run, name=f"world-blocks-{slug}", daemon=True).start()
    return True


def start_all() -> list[str]:
    """Start every atlas folder on disk whose world round the region is made (every user's worlds, not only the
    active campaign's)."""
    from atlas.service import atlas_root
    root = atlas_root()
    started = []
    if root.exists():
        for f in sorted(p for p in root.iterdir() if p.is_dir() and (p / "land.geojson").exists()):
            try:
                if start(f, f.name):
                    started.append(f.name)
            except Exception:  # noqa: BLE001 - one world's trouble doesn't stop the others
                log.exception("World blocks for %s", f.name)
    return started


def status(folder: Path) -> dict[str, Any] | None:
    """How far building ``folder``'s blocks has got (``running``, ``done``, ``total``, ``failed``), if started."""
    st = _status.get(_key(folder))
    return dict(st) if st else None


def forget(folder: Path) -> None:
    """A re-import: the next :func:`start` begins again (the blocks went with ``outer/``)."""
    pre = f"{folder.resolve()}|"
    with _lock:
        for k in [k for k in _status if k.startswith(pre) and not _status[k]["running"]]:
            _status.pop(k)


# --- what is made, for the globe and the parchment (#132) ----------------------------------------------------------

def _shifted(bounds, rect) -> bool:
    """Whether lon/lat ``bounds`` overlap ``rect``, the block's longitudes taken as they are or a turn either way (the
    grid is centred on the region, so a block's may run past 180)."""
    w, s, e, n = bounds
    if n < rect[1] or s > rect[3]:
        return False
    return any(w + k <= rect[2] and e + k >= rect[0] for k in (-360.0, 0.0, 360.0))


@lru_cache(maxsize=16)
def _grid(path: str, stamp: int) -> tuple[list[tuple[str, tuple, int]], tuple | None] | None:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    if d["meta"].get("version") != blocks.FRAME_VERSION:
        return None
    rf = d["meta"].get("region_frame")
    return [(b["id"], tuple(b["bounds"]), b["land_cells"]) for b in d["blocks"]], (tuple(rf) if rf else None)


def grid(folder: Path):
    """The frame's blocks as [(id, bounds, land cells)] and the region's map frame, read once per frame version (no
    arrays: tiles ask for this)."""
    from atlas import outer
    p = outer.outer_dir(folder) / "frame.json"
    try:
        return _grid(str(p), p.stat().st_mtime_ns)
    except (OSError, ValueError, KeyError):
        return None


def keep_of(bounds, region_frame):
    """A block's square less the region's own map: where its detail stands in for the coarse world."""
    from shapely.geometry import box
    k = box(*bounds)
    return k.difference(box(*region_frame)) if region_frame else k


def blocks_at(folder: Path, rect: tuple[float, float, float, float]) -> dict[str, Any]:
    """The blocks a drawing over the lon/lat ``rect`` touches: ``made`` [(folder, bounds, cell km)], ``cut`` (their
    squares less the region's map, in lon/lat, shifted to the rect's longitudes; None if none) and ``pending``
    (whether one holding land isn't made yet, while blocks are being made at all)."""
    from config import get_settings
    from shapely import affinity
    from shapely.ops import unary_union
    out: dict[str, Any] = {"made": [], "cut": None, "pending": False}
    g = grid(folder)
    if g is None:
        return out
    cuts = []
    for bid, bounds, land in g[0]:
        if land <= 0 or not _shifted(bounds, rect):
            continue
        if not blockgen.block_made(folder, bid):
            out["pending"] = True
            continue
        out["made"].append((blockgen.blocks_dir(folder) / bid, bounds, blockgen.CELL_KM))
        k = keep_of(bounds, g[1])
        cuts += [affinity.translate(k, xoff=s) for s in (-360.0, 0.0, 360.0)]
    if cuts:
        out["cut"] = unary_union(cuts)
    s = get_settings()
    if not (s.atlas_world_blocks and s.atlas_outer_world):
        out["pending"] = False  # not being made here: the coarse world is the final word
    return out


def _tile_join() -> str | None:
    from config import get_settings
    exe = shutil.which(get_settings().tippecanoe_bin)
    if not exe:
        return None
    p = Path(exe)
    join = p.with_name("tile-join" + p.suffix)
    return str(join) if join.exists() else shutil.which("tile-join")


def published(folder: Path) -> dict[str, Any] | None:
    """What the globe shows of the blocks (``outer/detail.json``), if any."""
    from atlas import outer
    p = outer.outer_dir(folder) / DETAIL
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except ValueError:
        return None


def publish(folder: Path) -> bool:
    """Join the made blocks' tiles into ``outer/detail.pmtiles`` and write ``detail.json`` (the blocks in it, their
    squares less the region's map as ``mask``, a version ``v``). A no-op when nothing new has landed."""
    from shapely.geometry import mapping
    from shapely.ops import unary_union
    from atlas import outer
    g = grid(folder)
    if g is None:
        return False
    made = [bid for bid, _, land in g[0] if land > 0 and blockgen.block_made(folder, bid)]
    old = published(folder)
    if not made or (old and old.get("blocks") == made):
        return False
    od = outer.outer_dir(folder)
    tag = f"{os.getpid()}.{threading.get_ident()}"
    tiles = [blockgen.blocks_dir(folder) / bid / "tiles.pmtiles" for bid in made]
    tiles = [t for t in tiles if t.exists()]
    has_tiles = False
    join = _tile_join()
    if join and tiles:
        part = od / f"detail.{tag}.pmtiles"
        try:
            subprocess.run([join, "-o", str(part), "--force", "--no-tile-size-limit", "--quiet"] + [str(t) for t in tiles],
                           check=True, capture_output=True, timeout=1800)
            os.replace(part, od / "detail.pmtiles")
            has_tiles = True
        except (subprocess.SubprocessError, OSError) as e:
            log.warning("Joining the world's block tiles failed: %s", getattr(e, "stderr", e))
            part.unlink(missing_ok=True)
    bounds = {bid: b for bid, b, _ in g[0]}
    mask = unary_union([keep_of(bounds[bid], g[1]) for bid in made])
    doc = {"v": str(int(time.time())), "blocks": made, "tiles": has_tiles,
           "mask": mapping(mask.simplify(0.01))}
    part = od / f"{DETAIL}.{tag}.part"
    part.write_text(json.dumps(doc, separators=(",", ":")), encoding="utf-8")
    os.replace(part, od / DETAIL)
    return True
