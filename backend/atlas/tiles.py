"""Battle-map tiles: the world cut into a grid of map-sized tiles, so maps made near each other line up and, over
time, join into one map of the town.

A tile is a battle map's size (40 x 28 five-foot squares). Rows run east-west a tile tall; rows are cut into
columns a tile wide at the latitude of their band (a quarter of a degree of rows, ~28 km), so the rows of a band line
up column for column (a row's own latitude would shift its columns a few metres from the next row's) and a tile is
the size of a map on the ground to within a fifth of a percent. A map asked for anywhere
is the map of the tile there (its centre snapped to the tile's), rendered with a margin of extra squares round it:
the worker paints that margin to match the maps already made next door (their pictures given as context) and keeps
the padded picture, so the next map along continues from it.
"""
from __future__ import annotations

import math
from typing import Any

SQUARE_M = 1.524                 # a five-foot square
CORE = (40, 28)                  # a tile, in squares: a battle map's size
MARGIN = 6                       # squares rendered round a tile's edge, painted to blend with its neighbours: wide
                                 # enough that a house across the edge is painted whole by the tile that came first
M_PER_DEG_LAT = 110_574.0
BAND_DEG = 0.25                  # rows of a band share their columns
TILE_W, TILE_H = CORE[0] * SQUARE_M, CORE[1] * SQUARE_M


def _m_per_deg_lon(lat: float) -> float:
    return 111_320.0 * math.cos(math.radians(lat))


def _band_k(j: int) -> float:
    """Metres a degree of longitude for the columns of row ``j``: at the middle of its band of rows."""
    lat = (j + 0.5) * TILE_H / M_PER_DEG_LAT
    return _m_per_deg_lon((math.floor(lat / BAND_DEG) + 0.5) * BAND_DEG)


def tile_of(lon: float, lat: float) -> tuple[int, int]:
    """The tile (column, row) a point is in."""
    j = math.floor(lat * M_PER_DEG_LAT / TILE_H)
    return math.floor(lon * _band_k(j) / TILE_W), j


def centre(i: int, j: int) -> tuple[float, float]:
    """A tile's centre (lon, lat)."""
    return (i + 0.5) * TILE_W / _band_k(j), (j + 0.5) * TILE_H / M_PER_DEG_LAT


def snap(lon: float, lat: float) -> tuple[float, float]:
    """The centre of the tile a point is in: where a map asked for there is centred."""
    return centre(*tile_of(lon, lat))


def offset_m(frm: tuple[float, float], to: tuple[float, float]) -> tuple[float, float]:
    """How far ``to`` lies east and north of ``frm``, in metres."""
    return ((to[0] - frm[0]) * _m_per_deg_lon((frm[1] + to[1]) / 2), (to[1] - frm[1]) * M_PER_DEG_LAT)


def neighbours(maps: list[dict[str, Any]], lon: float, lat: float, margin: int = MARGIN,
               limit: int = 8) -> list[dict[str, Any]]:
    """The battle maps already made whose pictures overlap this map's padded frame, nearest first, as the worker's
    context: ``{"map_id", "dx", "dy"}`` (their centres, metres east and north of this one's). A map centred where
    this one is (an older version of the same tile) is left out: redoing a tile paints it afresh."""
    half_w, half_h = (CORE[0] / 2 + margin) * SQUARE_M, (CORE[1] / 2 + margin) * SQUARE_M
    out = []
    for m in maps:
        if (m.get("kind") or "battle") != "battle" or m.get("anchor_lon") is None or not m.get("vtt_map_id"):
            continue
        mpp, w, h = m.get("metres_per_px"), m.get("width_px"), m.get("height_px")
        if not (mpp and w and h):
            continue
        dx, dy = offset_m((lon, lat), (m["anchor_lon"], m["anchor_lat"]))
        if math.hypot(dx, dy) < 5.0:
            continue
        # their picture may be padded too: allow for a margin round it
        mw, mh = w * mpp / 2 + margin * SQUARE_M, h * mpp / 2 + margin * SQUARE_M
        if abs(dx) < half_w + mw and abs(dy) < half_h + mh:
            out.append({"map_id": m["vtt_map_id"], "dx": round(dx, 3), "dy": round(dy, 3)})
    return sorted(out, key=lambda c: math.hypot(c["dx"], c["dy"]))[:limit]
