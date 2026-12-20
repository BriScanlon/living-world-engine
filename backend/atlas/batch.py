"""Battle maps of a whole area at once (#160): the tiles round a spot, or every tile of a town's plan, rendered across
the battle-map farm (#157) as one job.

Each map paints its margin to match the maps already made next door (``atlas.tiles.neighbours`` reads the linked
``Map`` docs), so neighbours can't be made together: the tiles go out in **waves** by the parity of their column and
row (four waves; two tiles of one wave are at least a tile apart, so their padded frames never meet). A wave is sent
to the VTT at once (the farm spreads it over the workers) and the next starts only when every map of this one has
ended and been linked, so it paints up to them. Tiles that already have a map are left alone unless ``redo``; tiles
with nothing to build (open country without a road or river) are skipped.

The batch lives in the job tray (``jobs.track`` with :meth:`Batch.poll`): kept in memory, like the tray's other
jobs, so a backend restart ends it (the maps already made stay linked). ``stop`` lets the maps in hand finish and
starts no more.
"""
from __future__ import annotations

import json
import logging
import math
from typing import Any

from atlas import tiles
from graph.store import GraphStore
from graph.world import WorldView

log = logging.getLogger(__name__)

MAX_TILES = 64       # one batch: a town ~400 m across, or 8 x 8 tiles round a spot
MAX_RADIUS = 3       # tiles round a spot: 3 -> 7 x 7
GIVE_UP_S = 12 * 3600
WAVE_ORDER = ((0, 0), (1, 0), (0, 1), (1, 1))
SAME_TILE_M = 5.0    # a map anchored this near a tile's centre is that tile's


def tile_box(i: int, j: int):
    """A tile's rectangle (lon/lat) as a shapely box."""
    from shapely.geometry import box
    lon, lat = tiles.centre(i, j)
    half_w = tiles.TILE_W / 2 / tiles._m_per_deg_lon(lat)
    half_h = tiles.TILE_H / 2 / tiles.M_PER_DEG_LAT
    return box(lon - half_w, lat - half_h, lon + half_w, lat + half_h)


def around(lon: float, lat: float, radius: int) -> list[tuple[int, int]]:
    """The tiles within ``radius`` of the one at the spot (a square: radius 1 is 3 x 3)."""
    i0, j0 = tiles.tile_of(lon, lat)
    out = []
    for j in range(j0 - radius, j0 + radius + 1):
        # columns shift between bands of rows: find each row's column under the spot's longitude
        i_row = tiles.tile_of(lon, tiles.centre(i0, j)[1])[0]
        out += [(i, j) for i in range(i_row - radius, i_row + radius + 1)]
    return out


def over(shape) -> list[tuple[int, int]]:
    """The tiles a shape (lon/lat) touches."""
    minx, miny, maxx, maxy = shape.bounds
    j_lo, j_hi = tiles.tile_of(minx, miny)[1], tiles.tile_of(minx, maxy)[1]
    out = []
    for j in range(j_lo, j_hi + 1):
        lat = tiles.centre(0, j)[1]
        i_lo, i_hi = tiles.tile_of(minx, lat)[0], tiles.tile_of(maxx, lat)[0]
        out += [(i, j) for i in range(i_lo, i_hi + 1) if tile_box(i, j).intersects(shape)]
    return out


def town_tiles(store: GraphStore, lon: float, lat: float, branch: str = "main",
               day: int | None = None) -> tuple[str, list[tuple[int, int]]]:
    """The town under the spot and the tiles its plan on the globe covers (its built-up area). ValueError: no town
    here, or its plan isn't on the globe."""
    from atlas.local import _atlas_dir, _built_up, globe_plan, look
    docs = store.all_documents(branch)
    w = WorldView(docs, day if day is not None else WorldView(docs).today())
    folder = _atlas_dir(w)
    s = look(w, folder, lon, lat).get("settlement")
    path = globe_plan(folder, s)
    if not s or not path:
        raise ValueError("There's no town here with its plan on the globe")
    shape = _built_up(json.loads(path.read_text(encoding="utf-8")))
    if shape is None or shape.is_empty:
        raise ValueError(f"{s['name']}'s plan has no streets or houses to map")
    return s["name"], over(shape)


def made(store: GraphStore, branch: str = "main", day: int | None = None) -> set[tuple[int, int]]:
    """Tiles that already have a battle map (a current ``Map`` anchored at the tile's centre)."""
    docs = store.all_documents(branch)
    w = WorldView(docs, day if day is not None else WorldView(docs).today())
    out = set()
    for m in w.of_type("Map"):
        if (m.get("kind") or "battle") != "battle" or m.get("anchor_lon") is None or not m.get("vtt_map_id"):
            continue
        t = tiles.tile_of(m["anchor_lon"], m["anchor_lat"])
        dx, dy = tiles.offset_m(tiles.centre(*t), (m["anchor_lon"], m["anchor_lat"]))
        if math.hypot(dx, dy) < SAME_TILE_M:
            out.add(t)
    return out


def waves(todo: list[tuple[int, int]], centre: tuple[int, int] | None = None) -> list[list[tuple[int, int]]]:
    """The tiles in waves by the parity of column and row (no two neighbours, diagonals included, in one wave);
    empty waves dropped, each nearest the centre first."""
    c = centre or (todo[0] if todo else (0, 0))
    out = []
    for pi, pj in WAVE_ORDER:
        wave = sorted((t for t in dict.fromkeys(todo) if t[0] % 2 == pi and t[1] % 2 == pj),
                      key=lambda t: (math.hypot(t[0] - c[0], t[1] - c[1]), t))
        if wave:
            out.append(wave)
    return out


def plan(store: GraphStore, lon: float, lat: float, *, area: str = "around", radius: int = 1, branch: str = "main",
         day: int | None = None, redo: bool = False) -> dict[str, Any]:
    """What a batch would make: ``{"name", "tiles", "waves", "existing"}`` (``existing``: tiles left alone because
    they have a map). ValueError: no town, too many tiles."""
    if area == "town":
        name, area_tiles = town_tiles(store, lon, lat, branch, day)
    elif area == "around":
        if not 0 <= radius <= MAX_RADIUS:
            raise ValueError(f"radius is 0 to {MAX_RADIUS} tiles")
        name, area_tiles = None, around(lon, lat, radius)
    else:
        raise ValueError("area is 'around' or 'town'")
    have = set() if redo else made(store, branch, day) & set(area_tiles)
    todo = [t for t in area_tiles if t not in have]
    if len(todo) > MAX_TILES:
        raise ValueError(f"That's {len(todo)} battle maps; a batch is at most {MAX_TILES}")
    return {"name": name, "tiles": todo, "waves": waves(todo, tiles.tile_of(lon, lat)), "existing": len(have)}


class Batch:
    """A batch's progress, advanced by the job tray's watcher calling :meth:`poll` (every few seconds)."""

    def __init__(self, store: GraphStore, plan_: dict[str, Any], *, branch: str = "main", day: int | None = None,
                 condition: str | None = None, description: str | None = None):
        self.store, self.branch, self.day = store, branch, day
        self.condition, self.description = condition, description
        self.waves: list[list[tuple[int, int]]] = [list(w) for w in plan_["waves"]]
        self.total = sum(len(w) for w in self.waves)
        self.wave = 0                        # waves started
        self.running: dict[str, tuple[int, int]] = {}  # VTT job id -> tile
        self.made: list[tuple[int, int]] = []
        self.failed: list[tuple[int, int]] = []
        self.skipped: list[tuple[int, int]] = []
        self.errors: list[str] = []
        self.job: dict[str, Any] | None = None  # the tray's entry: its "stop" ends the batch after the maps in hand

    def _start(self, t: tuple[int, int]) -> None:
        from atlas.local import render_here
        from vtt_link import client
        lon, lat = tiles.centre(*t)
        try:
            r = render_here(self.store, lon, lat, branch=self.branch, day=self.day, condition=self.condition,
                            description=self.description)
            self.running[r["job"]] = t
            if self.job is not None:  # the tray then doesn't list the tabletop's own copy of it
                self.job.setdefault("refs", []).append(r["job"])
        except ValueError:  # nothing to build here
            self.skipped.append(t)
        except client.VTTError as e:
            self.failed.append(t)
            self.errors.append(str(e))
        except Exception as e:  # noqa: BLE001 - one tile never ends the batch
            log.exception("A battle map of tile %s couldn't be started", t)
            self.failed.append(t)
            self.errors.append(str(e))

    def _collect(self) -> None:
        from vtt_link.session import collect
        for jid, t in list(self.running.items()):
            try:
                r = collect(self.store, jid)
            except Exception as e:  # noqa: BLE001 - the VTT may be restarting: try again next time
                log.warning("Couldn't collect battle map %s: %s", jid, e)
                continue
            if r["status"] in ("error", "failed", "cancelled"):
                self.failed.append(t)
                self.errors.append(r.get("error") or "The tabletop couldn't finish it")
                del self.running[jid]
            elif r["status"] == "done" and r.get("linked") is not None:
                self.made.append(t)
                del self.running[jid]

    def stopped(self) -> bool:
        return bool(self.job and self.job.get("stop"))

    def poll(self) -> dict[str, Any]:
        self._collect()
        # the next wave once this one's maps are all linked (a wave with nothing to build: straight on to the next)
        while not self.running and self.wave < len(self.waves) and not self.stopped():
            for t in self.waves[self.wave]:
                self._start(t)
            self.wave += 1
        ended = len(self.made) + len(self.failed) + len(self.skipped)
        summary = f"{len(self.made)} of {self.total} made" + (f", {len(self.failed)} failed" if self.failed else "") \
            + (f", {len(self.skipped)} with nothing to build" if self.skipped else "")
        if self.running or (self.wave < len(self.waves) and not self.stopped()):
            return {"status": "running", "progress": ended / max(1, self.total),
                    "message": f"Wave {self.wave} of {len(self.waves)}: {summary}"}
        if self.stopped():
            summary += ", stopped"
        if self.failed and not self.made:
            return {"status": "failed", "error": f"{summary}: {self.errors[-1] if self.errors else ''}".rstrip(": ")}
        return {"status": "done", "message": summary}
