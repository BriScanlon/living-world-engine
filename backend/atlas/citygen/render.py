"""Draw a generated city plan for the table: ink and paper in the manner of Watabou's plans.

:func:`render` takes the plan (:mod:`atlas.citygen.plan`, metres) and returns a PNG framed round the walls and the
harbour: paper ground, grey-green water with a darker shore, fields in strips, gardens, paved squares, slate roofs
with a darker edge, the great buildings darker still, an ink wall with its towers, wharves and moles, the main roads,
the aqueduct, district names in red serif capitals, the landmarks' names, a faint grid every 250 m, the title, a
compass and a scale bar. It is drawn at twice the size and scaled down, for clean edges.
"""
from __future__ import annotations

import io
import math
from typing import Any

import numpy as np
import shapely
from PIL import Image, ImageDraw
from shapely.geometry import LineString, box, shape

from atlas.cartography import serif

PAPER = (194, 191, 178)
WATER = (143, 154, 152)
SHORE = (118, 128, 128)
FIELD = (183, 184, 156)
FIELD_EDGE = (166, 168, 140)
GREEN = (142, 156, 112)
SQUARE = (219, 213, 196)
ROOF = (98, 107, 124)
ROOF_EDGE = (62, 68, 82)
GREAT = (78, 84, 100)
INK = (44, 36, 30)
ROAD = (226, 220, 204)
WOOD = (104, 88, 66)
RED = (122, 40, 30)
GRID = (172, 169, 156)
LONG_SIDE = 2880   # px of the finished picture's longer side
SS = 2             # drawn at twice the size
MARGIN = 0.10      # of the frame round the city


def _layer(plan: dict[str, Any], fid: str) -> list[tuple[Any, dict[str, Any]]]:
    f = next((f for f in plan["features"] if f.get("id") == fid), None)
    if not f:
        return []
    if "geometries" in f:
        return [(shape(g), g) for g in f["geometries"] if g.get("coordinates")]
    return [(shape(f), {})] if f.get("coordinates") else []


def frame(plan: dict[str, Any]) -> tuple[float, float, float, float]:
    """The ground the picture shows (metres): the walls, or else the buildings, and the harbour, with a margin."""
    core = [g for g, _ in _layer(plan, "walls")] + [g for g, _ in _layer(plan, "planks")]
    if not core:
        core = [g for g, _ in _layer(plan, "buildings")]
    minx, miny, maxx, maxy = shapely.union_all(core).bounds
    w, h = maxx - minx, maxy - miny
    pad = MARGIN * max(w, h)
    return minx - pad, miny - pad, maxx + pad, maxy + pad


def render(plan: dict[str, Any], title: str = "") -> bytes:
    x0, y0, x1, y1 = frame(plan)
    scale = LONG_SIDE * SS / max(x1 - x0, y1 - y0)       # px per metre while drawing
    W, H = int((x1 - x0) * scale), int((y1 - y0) * scale)
    view = box(x0, y0, x1, y1)
    img = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(img)

    def px(g):
        return shapely.transform(g, lambda xy: np.c_[(xy[:, 0] - x0) * scale, (y1 - xy[:, 1]) * scale])

    def polys(g, fill=None, edge=None, width=1):
        # no clipping (houses may touch: GEOS calls that invalid); parts off the picture are skipped, the rest
        # Pillow clips itself
        parts = shapely.get_parts(g)
        for p in shapely.get_parts(px(shapely.multipolygons(list(parts[shapely.intersects(parts, view)]))
                                       if len(parts) else g)):
            if p.geom_type != "Polygon" or p.is_empty:
                continue
            d.polygon(list(p.exterior.coords), fill=fill, outline=edge, width=width if edge else 0)
            for hole in p.interiors:
                d.polygon(list(hole.coords), fill=PAPER)

    def lines(g, colour, width):
        for p in shapely.get_parts(px(g.intersection(view))):
            if p.geom_type == "LineString" and not p.is_empty:
                d.line(list(p.coords), fill=colour, width=max(1, int(width)), joint="curve")

    m = scale  # px per metre
    # the faint grid every 250 m
    for gx in np.arange(math.ceil(x0 / 250) * 250, x1, 250):
        d.line([((gx - x0) * m, 0), ((gx - x0) * m, H)], fill=GRID, width=SS)
    for gy in np.arange(math.ceil(y0 / 250) * 250, y1, 250):
        d.line([(0, (y1 - gy) * m), (W, (y1 - gy) * m)], fill=GRID, width=SS)
    for g, _ in _layer(plan, "water"):
        polys(g, fill=WATER)
        lines(g.boundary, SHORE, 3 * SS)
    for g, _ in _layer(plan, "fields"):
        polys(g, fill=FIELD, edge=FIELD_EDGE, width=SS)
    for g, p in _layer(plan, "roads"):
        lines(g, INK, (p.get("width") or 8) * m + 2 * SS)
    for g, p in _layer(plan, "roads"):
        lines(g, ROAD, (p.get("width") or 8) * m)
    for g, p in _layer(plan, "aqueducts"):
        lines(g, INK, (p.get("width") or 5) * m + 2 * SS)
        lines(g, (150, 132, 108), (p.get("width") or 5) * m)
    for g, _ in _layer(plan, "greens"):
        polys(g, fill=GREEN)
    for g, _ in _layer(plan, "squares"):
        polys(g, fill=SQUARE)
    for g, p in _layer(plan, "planks"):
        lines(g, WOOD, (p.get("width") or 8) * m)
    for g, _ in _layer(plan, "buildings"):
        polys(g, fill=ROOF, edge=ROOF_EDGE, width=SS)
    for g, _ in _layer(plan, "landmarks"):
        polys(g, fill=GREAT, edge=INK, width=SS)
    for g, p in _layer(plan, "walls"):  # bolder than life, as on a drawn plan
        lines(g, INK, max(7 * SS, 1.8 * (p.get("width") or 6) * m))
    for g, _ in _layer(plan, "towers"):
        polys(g, fill=INK)

    # names: districts in red capitals, landmarks smaller
    def label(text: str, at, font, fill, halo=PAPER):
        x, y = (at.x - x0) * m, (y1 - at.y) * m
        d.text((x, y), text, font=font, fill=fill, anchor="mm", stroke_width=max(2, SS * 2), stroke_fill=halo)

    big = serif(int(30 * SS * LONG_SIDE / 2880), bold=True)
    small = serif(int(19 * SS * LONG_SIDE / 2880))
    named = [g.buffer(70) for g, p in _layer(plan, "landmarks") if p.get("name")]
    keep_clear = shapely.union_all(named) if named else None
    for g, p in _layer(plan, "districts"):
        if p.get("name"):  # clear of the landmarks' own names
            room = g.buffer(-60).difference(keep_clear) if keep_clear is not None else g
            at = room.representative_point() if not room.is_empty else g.representative_point()
            label(" ".join(p["name"].upper()), at, big, RED)
    for g, p in _layer(plan, "landmarks"):
        if p.get("name"):
            label(p["name"], g.centroid, small, INK)
    # street names along their streets, once each: in the city first (a road out of a gate shares its street's
    # name), where the street runs straightest; then out in the country for names not lettered yet
    street = serif(int(15 * SS * LONG_SIDE / 2880))
    town = shapely.union_all([g for g, _ in _layer(plan, "districts")] or [shapely.Polygon()])
    done: set[str] = set()
    avoid = [px(g).buffer(10 * SS) for g, p in _layer(plan, "landmarks")] + \
        [px(g).buffer(25 * SS) for g, p in _layer(plan, "squares")]
    for where in (town, view):
        for g, p in sorted(_layer(plan, "roads"), key=lambda gp: -gp[0].intersection(where).length):
            if p.get("name") and p["name"] not in done and \
                    _street_label(img, px(g.intersection(where).intersection(view)), p["name"], street, avoid):
                done.add(p["name"])

    # title, compass, scale bar
    if title:
        d.text((W / 2, 40 * SS), title, font=serif(int(56 * SS)), fill=INK, anchor="mt",
               stroke_width=3 * SS, stroke_fill=PAPER)
    _compass(d, W - 110 * SS, H - 130 * SS, 70 * SS)
    _scale_bar(d, 40 * SS, H - 50 * SS, m)
    out = img.resize((W // SS, H // SS), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _street_label(img: Image.Image, line, text: str, font, avoid: list) -> bool:
    """Letter ``text`` along a street (pixels) on a straight stretch long enough for it, nearest the street's middle,
    clear of everything in ``avoid`` (pixel shapes: great buildings, names already lettered; the label's own box is
    added to it)."""
    parts = [p for p in shapely.get_parts(line) if p.geom_type == "LineString" and not p.is_empty]
    if not parts:
        return False
    tw = ImageDraw.Draw(img).textlength(text, font=font)
    clear = shapely.union_all(avoid) if avoid else None
    best = None
    for p in parts:
        n = max(2, int(p.length // max(tw * 0.25, 1)))
        for i in range(n):
            d = p.length * (i + 0.5) / n
            if d < tw * 0.6 or p.length - d < tw * 0.6:
                continue
            a, b = p.interpolate(d - tw * 0.55), p.interpolate(d + tw * 0.55)
            straight = a.distance(b) / (tw * 1.1)  # 1 on a straight stretch
            if straight < 0.92:
                continue
            footprint = LineString([a, b]).buffer(font.size * 0.8, cap_style="flat")
            if clear is not None and footprint.intersects(clear):
                continue
            score = straight - 0.5 * abs(d / p.length - 0.5)  # towards the middle of the street
            if best is None or score > best[0]:
                best = (score, p.interpolate(d), math.degrees(math.atan2(-(b.y - a.y), b.x - a.x)), footprint)
    if best is None:
        return False
    _, at, angle, footprint = best
    avoid.append(footprint.buffer(font.size))
    if angle > 90 or angle < -90:  # never upside down
        angle += 180 if angle < -90 else -180
    pad = 8
    h = font.size * 2
    tile = Image.new("RGBA", (int(tw) + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(tile).text((tile.width / 2, tile.height / 2), text, font=font, fill=INK + (255,), anchor="mm",
                              stroke_width=max(2, font.size // 6), stroke_fill=ROAD + (255,))
    tile = tile.rotate(angle, expand=True, resample=Image.BICUBIC)
    img.paste(tile, (int(at.x - tile.width / 2), int(at.y - tile.height / 2)), tile)
    return True


def _compass(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float) -> None:
    for ang, length, colour in ((90, r, INK), (270, r, PAPER), (0, r * 0.7, PAPER), (180, r * 0.7, INK)):
        a = math.radians(ang)
        tip = (cx + length * math.cos(a), cy - length * math.sin(a))
        side = r * 0.16
        left = (cx + side * math.cos(a + math.pi / 2), cy - side * math.sin(a + math.pi / 2))
        right = (cx + side * math.cos(a - math.pi / 2), cy - side * math.sin(a - math.pi / 2))
        d.polygon([tip, left, (cx, cy), right], fill=colour, outline=INK, width=2)
    d.text((cx, cy - r - 8), "N", font=serif(int(r * 0.45), bold=True), fill=INK, anchor="mb")


def _scale_bar(d: ImageDraw.ImageDraw, x: float, y: float, px_per_m: float) -> None:
    metres = next(v for v in (2000, 1000, 500, 250, 100, 50) if v * px_per_m < 520 * SS)
    length = metres * px_per_m
    d.line([(x, y), (x + length, y)], fill=INK, width=2 * SS)
    font = serif(int(20 * SS))
    for k in range(3):
        tx = x + length * k / 2
        d.line([(tx, y - 8 * SS), (tx, y)], fill=INK, width=2 * SS)
        d.text((tx, y - 12 * SS), f"{int(metres * k / 2)}" + (" m" if k == 2 else ""), font=font, fill=INK,
               anchor="mb")
