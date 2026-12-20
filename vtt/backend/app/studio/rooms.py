"""Rooms of a Map Studio map, for fog of war (#251): reveal or hide a room in one click, frame the table on it.

A library map exported from the Studio carries the tag ``studio:<doc id>``; its picture is the document drawn at
``px_per_square``, so a point in squares is ``(x / squares_w, y / squares_h)`` of the picture, the same space fog ops
use (fractions of the map image). Each room's floor is grown by its wall's thickness, so revealing a room shows its
walls too.

Which rooms: named ones if the document names any (the engine's dungeon levels name every room and leave corridors
unnamed), else every room of the visible structure layers, numbered. Rooms on DM-only layers (secret rooms) are listed
with ``secret: true``: the DM reveals them once they're found.
"""
from __future__ import annotations

import math
from typing import Any

from .document import Document, Room

MAX_POINTS = 400  # a fog op takes at most 500


def _area(pts: list[tuple[float, float]]) -> float:
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1])) / 2


def grow(pts: list[tuple[float, float]], d: float) -> list[tuple[float, float]]:
    """The polygon pushed out by ``d`` (mitred corners, mitres capped at 3 x ``d``): enough for a room's walls."""
    pts = [p for i, p in enumerate(pts) if p != pts[i - 1]] or pts
    n = len(pts)
    if n < 3 or d <= 0:
        return list(pts)
    s = 1.0 if _area(pts) > 0 else -1.0  # which way round it is wound

    def normal(a, b):  # the edge's outward unit normal
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy) or 1.0
        return (dy / length * s, -dx / length * s)

    out = []
    for i in range(n):
        prev, cur, nxt = pts[i - 1], pts[i], pts[(i + 1) % n]
        n1, n2 = normal(prev, cur), normal(cur, nxt)
        mx, my = n1[0] + n2[0], n1[1] + n2[1]
        m = math.hypot(mx, my)
        if m < 1e-9:
            out.append((cur[0] + n1[0] * d, cur[1] + n1[1] * d))
            continue
        mx, my = mx / m, my / m
        cos = max(mx * n1[0] + my * n1[1], 1 / 3)
        out.append((cur[0] + mx * d / cos, cur[1] + my * d / cos))
    return out


def _room_out(room: Room, name: str, secret: bool, w: int, h: int) -> dict[str, Any]:
    pts = [tuple(p) for p in room.pts][:MAX_POINTS]
    grown = grow(pts, room.thickness)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return {"name": name, "secret": secret,
            "pts": [[round(x / w, 5), round(y / h, 5)] for x, y in grown],
            "centre": [round((min(xs) + max(xs)) / 2 / w, 5), round((min(ys) + max(ys)) / 2 / h, 5)]}


def rooms_of(doc: Document) -> list[dict[str, Any]]:
    """The document's rooms as fog shapes in fractions of the exported picture."""
    w, h = doc.squares_w, doc.squares_h
    layers = [layer for layer in doc.layers if layer.kind == "structures" and layer.visible]
    named = any(r.name for layer in layers for r in layer.items)
    out, n = [], 0
    for layer in layers:
        for room in layer.items:
            if named and not room.name:
                continue
            if not named and layer.dm_only:
                continue  # unnamed secret ways: too many to list
            n += 1
            out.append(_room_out(room, room.name or f"Room {n}", layer.dm_only, w, h))
    return out
