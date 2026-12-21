"""Stamps (#77): top-down objects drawn procedurally, each instance a little different (its ``seed``).

A stamp is drawn at the map's scale (``px_per_square``) into its own transparent image, centred on its point; the
renderer turns, flips and tints it and casts its shadow. This is the starter set that proves the object layer; the
full set (about 60, phase 3, #79) builds on the same shape.
"""
from __future__ import annotations

import math
import random
from typing import Callable

from PIL import Image, ImageDraw, ImageFilter

INK = (40, 32, 24, 255)


def _canvas(px: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGBA", (px, px), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img, "RGBA")


def _blob(r: random.Random, cx: float, cy: float, rad: float, lobes: int, wobble: float) -> list[tuple[float, float]]:
    """A rough round outline: ``lobes`` bumps, each ``wobble`` of the radius."""
    pts = []
    phase = [r.uniform(0, 2 * math.pi) for _ in range(3)]
    for k in range(72):
        a = 2 * math.pi * k / 72
        f = 1 + wobble * (0.6 * math.sin(lobes * a + phase[0]) + 0.3 * math.sin((lobes + 3) * a + phase[1])
                          + 0.1 * math.sin(2 * a + phase[2]))
        pts.append((cx + rad * f * math.cos(a), cy + rad * f * math.sin(a)))
    return pts


def tree(pps: int, seed: int, kind: str = "oak") -> Image.Image:
    """A tree seen from above: a lumpy canopy, lit from the top-left, about two squares across."""
    r = random.Random(seed)
    size = int(pps * 2.6)
    img, d = _canvas(size)
    c = size / 2
    rad = pps * r.uniform(0.85, 1.1)
    greens = {"oak": [(58, 92, 40), (76, 114, 50), (98, 136, 62)], "pine": [(34, 68, 44), (46, 86, 54), (62, 104, 66)],
              "birch": [(94, 132, 62), (116, 152, 74), (140, 170, 90)]}[kind]
    d.polygon(_blob(r, c, c, rad, r.randint(6, 9), 0.12), fill=greens[0] + (255,), outline=INK, width=max(1, pps // 60))
    for _ in range(r.randint(7, 11)):  # clumps of leaves, lighter towards the light
        a = r.uniform(0, 2 * math.pi)
        dist = rad * r.uniform(0.05, 0.6)
        x, y = c + math.cos(a) * dist, c + math.sin(a) * dist
        lit = (math.cos(a + 2.4) + 1) / 2  # top-left is lit
        col = greens[1] if lit < 0.6 else greens[2]
        cr = rad * r.uniform(0.32, 0.5)
        d.polygon(_blob(r, x, y, cr, r.randint(4, 7), 0.15), fill=col + (255,))
    if kind == "pine":  # a star of needles from the trunk
        for k in range(10):
            a = 2 * math.pi * k / 10 + r.uniform(-0.1, 0.1)
            d.line([(c, c), (c + math.cos(a) * rad * 0.9, c + math.sin(a) * rad * 0.9)], fill=(28, 52, 34, 200),
                   width=max(1, pps // 40))
    return img


def bush(pps: int, seed: int) -> Image.Image:
    r = random.Random(seed)
    size = int(pps * 1.4)
    img, d = _canvas(size)
    c = size / 2
    rad = pps * r.uniform(0.38, 0.5)
    d.polygon(_blob(r, c, c, rad, r.randint(5, 8), 0.2), fill=(70, 104, 46, 255), outline=INK, width=max(1, pps // 70))
    for _ in range(4):
        x, y = c + r.uniform(-0.3, 0.2) * rad, c + r.uniform(-0.3, 0.2) * rad
        d.polygon(_blob(r, x, y, rad * 0.45, 5, 0.2), fill=(96, 132, 60, 255))
    return img


def rock(pps: int, seed: int) -> Image.Image:
    r = random.Random(seed)
    size = int(pps * 1.4)
    img, d = _canvas(size)
    c = size / 2
    rad = pps * r.uniform(0.3, 0.55)
    outline = _blob(r, c, c, rad, r.randint(3, 5), 0.18)
    grey = r.randint(112, 140)
    d.polygon(outline, fill=(grey, grey - 4, grey - 10, 255), outline=INK, width=max(1, pps // 60))
    d.polygon(_blob(r, c - rad * 0.18, c - rad * 0.2, rad * 0.55, 4, 0.15), fill=(grey + 26, grey + 22, grey + 14, 255))
    for _ in range(r.randint(1, 3)):  # cracks
        a = r.uniform(0, math.pi)
        d.line([(c, c), (c + math.cos(a) * rad * 0.7, c + math.sin(a) * rad * 0.7)], fill=INK[:3] + (150,),
               width=max(1, pps // 90))
    return img


def crate(pps: int, seed: int) -> Image.Image:
    r = random.Random(seed)
    size = int(pps * 1.2)
    img, d = _canvas(size)
    s = pps * r.uniform(0.62, 0.78)
    x0 = (size - s) / 2
    w = max(1, pps // 45)
    d.rectangle([x0, x0, x0 + s, x0 + s], fill=(150, 108, 64, 255), outline=INK, width=w)
    for k in range(1, 4):
        y = x0 + s * k / 4
        d.line([(x0, y), (x0 + s, y)], fill=(104, 72, 42, 255), width=max(1, w // 2))
    d.line([(x0, x0), (x0 + s, x0 + s)], fill=(96, 64, 36, 255), width=w)
    return img


def barrel(pps: int, seed: int) -> Image.Image:
    r = random.Random(seed)
    size = int(pps * 1.1)
    img, d = _canvas(size)
    c = size / 2
    rad = pps * r.uniform(0.3, 0.38)
    w = max(1, pps // 45)
    d.ellipse([c - rad, c - rad, c + rad, c + rad], fill=(132, 92, 54, 255), outline=INK, width=w)
    d.ellipse([c - rad * 0.8, c - rad * 0.8, c + rad * 0.8, c + rad * 0.8], outline=(70, 64, 58, 255), width=w)
    d.ellipse([c - rad * 0.12, c - rad * 0.12, c + rad * 0.12, c + rad * 0.12], fill=INK)
    return img


# -- dungeon furniture (#dungeons): drawn for a footprint in squares (``w`` x ``h``) before the renderer turns them

def _rect_canvas(pps: int, w: float, h: float, pad: float = 0.1) -> tuple[Image.Image, ImageDraw.ImageDraw, float, float, float, float]:
    W, H = int(pps * (w + 2 * pad)), int(pps * (h + 2 * pad))
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img, "RGBA"), pps * pad, pps * pad, pps * w, pps * h


def stairs(pps: int, seed: int, down: bool = True) -> Image.Image:
    """Two squares by one: steps going down (darker away from the top) or up (lighter)."""
    img, d, x0, y0, w, h = _rect_canvas(pps, 1, 2)
    steps = 7
    lw = max(1, pps // 45)
    for k in range(steps):
        t = k / (steps - 1)
        g = int(150 - 95 * t) if down else int(95 + 60 * t)
        d.rectangle([x0, y0 + h * k / steps, x0 + w, y0 + h * (k + 1) / steps], fill=(g, g - 4, g - 10, 255),
                    outline=INK, width=lw)
    d.rectangle([x0, y0, x0 + w, y0 + h], outline=INK, width=lw * 2)
    return img


def bridge(pps: int, seed: int, stone: bool = False) -> Image.Image:
    """A bridge two squares wide and six long, running top to bottom (turn it to lie across a river; ``scale``
    lengthens it): planks across between rails and posts, or a stone deck between parapets."""
    r = random.Random(seed)
    img, d, x0, y0, w, h = _rect_canvas(pps, 2, 6)
    lw = max(1, pps // 45)
    if stone:
        d.rectangle([x0, y0, x0 + w, y0 + h], fill=(132, 126, 116, 255), outline=INK, width=lw)
        rows = 18
        for k in range(rows):
            yy = y0 + h * k / rows
            off = (k % 2) * w / 6
            for j in range(4):
                xx = x0 + off + w * j / 3 - w / 6
                if xx >= x0 + w:
                    continue
                g = r.randint(118, 150)
                d.rectangle([max(x0, xx), yy, min(x0 + w, xx + w / 3), yy + h / rows], fill=(g, g - 4, g - 12, 255), outline=(70, 66, 60, 255))
        for side in (x0, x0 + w - w * 0.14):
            d.rectangle([side, y0, side + w * 0.14, y0 + h], fill=(104, 100, 94, 255), outline=INK, width=lw)
        return img
    planks = 22
    for k in range(planks):
        g = r.randint(-14, 14)
        jog = r.uniform(-0.04, 0.04) * w
        d.rectangle([x0 + jog, y0 + h * k / planks, x0 + w + jog, y0 + h * (k + 1) / planks - lw],
                    fill=(138 + g, 98 + g, 58 + g, 255), outline=(70, 48, 28, 255), width=lw)
    for side in (x0 + w * 0.04, x0 + w * 0.88):
        d.rectangle([side, y0, side + w * 0.08, y0 + h], fill=(104, 72, 42, 255), outline=INK, width=lw)
        for k in range(4):
            py = y0 + h * k / 3
            d.rectangle([side - w * 0.03, py - w * 0.07, side + w * 0.11, py + w * 0.07], fill=(86, 60, 36, 255), outline=INK, width=lw)
    return img


def chest(pps: int, seed: int) -> Image.Image:
    r = random.Random(seed)
    img, d, x0, y0, w, h = _rect_canvas(pps, 0.9, 0.6)
    lw = max(1, pps // 45)
    d.rounded_rectangle([x0, y0, x0 + w, y0 + h], radius=pps * 0.08, fill=(r.randint(118, 140), 80, 44, 255),
                        outline=INK, width=lw)
    for f in (0.18, 0.82):
        d.rectangle([x0 + w * f - pps * 0.04, y0, x0 + w * f + pps * 0.04, y0 + h], fill=(170, 150, 90, 255))
    d.rectangle([x0 + w * 0.45, y0 + h * 0.7, x0 + w * 0.55, y0 + h], fill=(200, 176, 96, 255), outline=INK)
    return img


def bones(pps: int, seed: int) -> Image.Image:
    r = random.Random(seed)
    size = int(pps * 1.2)
    img, d = _canvas(size)
    c = size / 2
    bone = (222, 214, 192, 255)
    lw = max(2, pps // 22)
    for _ in range(r.randint(4, 7)):
        a = r.uniform(0, math.pi)
        x, y = c + r.uniform(-0.3, 0.3) * pps, c + r.uniform(-0.3, 0.3) * pps
        L = r.uniform(0.15, 0.35) * pps
        p, q = (x - math.cos(a) * L, y - math.sin(a) * L), (x + math.cos(a) * L, y + math.sin(a) * L)
        d.line([p, q], fill=bone, width=lw)
        for e in (p, q):
            d.ellipse([e[0] - lw, e[1] - lw, e[0] + lw, e[1] + lw], fill=bone)
    sx, sy = c + r.uniform(-0.2, 0.2) * pps, c + r.uniform(-0.2, 0.2) * pps
    rad = pps * 0.12
    d.ellipse([sx - rad, sy - rad, sx + rad, sy + rad], fill=bone, outline=INK, width=max(1, pps // 70))
    for ex in (-0.4, 0.4):
        d.ellipse([sx + ex * rad - rad * 0.22, sy - rad * 0.1, sx + ex * rad + rad * 0.22, sy + rad * 0.3], fill=INK)
    return img


def table(pps: int, seed: int) -> Image.Image:
    img, d, x0, y0, w, h = _rect_canvas(pps, 2, 1)
    lw = max(1, pps // 45)
    d.rectangle([x0, y0, x0 + w, y0 + h], fill=(128, 90, 54, 255), outline=INK, width=lw)
    for k in range(1, 4):
        d.line([(x0, y0 + h * k / 4), (x0 + w, y0 + h * k / 4)], fill=(100, 70, 40, 255), width=lw)
    return img


def bed(pps: int, seed: int) -> Image.Image:
    r = random.Random(seed)
    img, d, x0, y0, w, h = _rect_canvas(pps, 1, 2)
    lw = max(1, pps // 45)
    d.rectangle([x0, y0, x0 + w, y0 + h], fill=(112, 82, 52, 255), outline=INK, width=lw)
    d.rectangle([x0 + w * 0.08, y0 + h * 0.06, x0 + w * 0.92, y0 + h * 0.94],
                fill=(r.randint(120, 160), r.randint(96, 120), 80, 255))
    d.rounded_rectangle([x0 + w * 0.15, y0 + h * 0.08, x0 + w * 0.85, y0 + h * 0.22], radius=pps * 0.06,
                        fill=(214, 204, 180, 255), outline=INK, width=lw)
    return img


def altar(pps: int, seed: int) -> Image.Image:
    img, d, x0, y0, w, h = _rect_canvas(pps, 2, 1)
    lw = max(1, pps // 40)
    d.rectangle([x0, y0, x0 + w, y0 + h], fill=(150, 146, 140, 255), outline=INK, width=lw)
    d.rectangle([x0 + w * 0.1, y0 + h * 0.15, x0 + w * 0.9, y0 + h * 0.85], outline=(90, 86, 82, 255), width=lw)
    d.ellipse([x0 + w * 0.42, y0 + h * 0.3, x0 + w * 0.58, y0 + h * 0.7], fill=(120, 30, 30, 230))
    return img


def sarcophagus(pps: int, seed: int) -> Image.Image:
    img, d, x0, y0, w, h = _rect_canvas(pps, 1, 2)
    lw = max(1, pps // 40)
    outline = [(x0 + w * 0.2, y0), (x0 + w * 0.8, y0), (x0 + w, y0 + h * 0.3), (x0 + w * 0.85, y0 + h),
               (x0 + w * 0.15, y0 + h), (x0, y0 + h * 0.3)]
    d.polygon(outline, fill=(146, 140, 128, 255), outline=INK, width=lw)
    d.ellipse([x0 + w * 0.3, y0 + h * 0.08, x0 + w * 0.7, y0 + h * 0.28], outline=(80, 76, 70, 255), width=lw)
    d.line([(x0 + w / 2, y0 + h * 0.3), (x0 + w / 2, y0 + h * 0.9)], fill=(80, 76, 70, 255), width=lw)
    return img


def statue(pps: int, seed: int) -> Image.Image:
    r = random.Random(seed)
    img, d, x0, y0, w, h = _rect_canvas(pps, 1, 1)
    lw = max(1, pps // 45)
    d.rectangle([x0, y0, x0 + w, y0 + h], fill=(120, 118, 112, 255), outline=INK, width=lw)
    c = (x0 + w / 2, y0 + h / 2)
    g = r.randint(160, 186)
    d.ellipse([c[0] - w * 0.32, c[1] - h * 0.2, c[0] + w * 0.32, c[1] + h * 0.2], fill=(g, g, g - 6, 255),
              outline=INK, width=lw)
    d.ellipse([c[0] - w * 0.13, c[1] - h * 0.13, c[0] + w * 0.13, c[1] + h * 0.13], fill=(g + 14, g + 14, g + 8, 255),
              outline=INK, width=lw)
    return img


def pillar(pps: int, seed: int) -> Image.Image:
    size = int(pps * 1.1)
    img, d = _canvas(size)
    c, rad = size / 2, pps * 0.4
    lw = max(1, pps // 40)
    d.ellipse([c - rad, c - rad, c + rad, c + rad], fill=(136, 132, 124, 255), outline=INK, width=lw)
    d.ellipse([c - rad * 0.7, c - rad * 0.7, c + rad * 0.7, c + rad * 0.7], fill=(158, 154, 146, 255))
    return img


def rubble(pps: int, seed: int) -> Image.Image:
    r = random.Random(seed)
    size = int(pps * 1.6)
    img, d = _canvas(size)
    for _ in range(r.randint(6, 10)):
        cx, cy = size / 2 + r.uniform(-0.45, 0.45) * pps, size / 2 + r.uniform(-0.45, 0.45) * pps
        rad = pps * r.uniform(0.08, 0.22)
        g = r.randint(96, 140)
        d.polygon(_blob(r, cx, cy, rad, 3, 0.25), fill=(g, g - 4, g - 10, 255), outline=INK, width=max(1, pps // 80))
    return img


def brazier(pps: int, seed: int) -> Image.Image:
    size = int(pps * 1.0)
    img, d = _canvas(size)
    c, rad = size / 2, pps * 0.3
    lw = max(1, pps // 40)
    d.ellipse([c - rad, c - rad, c + rad, c + rad], fill=(60, 54, 50, 255), outline=INK, width=lw)
    d.ellipse([c - rad * 0.7, c - rad * 0.7, c + rad * 0.7, c + rad * 0.7], fill=(236, 140, 40, 255))
    d.ellipse([c - rad * 0.35, c - rad * 0.35, c + rad * 0.35, c + rad * 0.35], fill=(255, 226, 120, 255))
    return img


def trap_mark(pps: int, seed: int) -> Image.Image:
    """The DM's mark for a trap (only on the DM's copy)."""
    size = int(pps * 1.0)
    img, d = _canvas(size)
    c, rad = size / 2, pps * 0.38
    d.regular_polygon((c, c, rad), 3, fill=(200, 40, 40, 170), outline=(90, 10, 10, 255))
    d.line([(c, c - rad * 0.4), (c, c + rad * 0.1)], fill=(255, 255, 255, 255), width=max(2, pps // 20))
    d.ellipse([c - pps * 0.03, c + rad * 0.22, c + pps * 0.03, c + rad * 0.32], fill=(255, 255, 255, 255))
    return img


STAMPS: dict[str, Callable[[int, int], Image.Image]] = {
    "tree.oak": lambda pps, s: tree(pps, s, "oak"),
    "tree.pine": lambda pps, s: tree(pps, s, "pine"),
    "tree.birch": lambda pps, s: tree(pps, s, "birch"),
    "bush": bush,
    "rock": rock,
    "crate": crate,
    "barrel": barrel,
    "stairs.down": lambda pps, s: stairs(pps, s, True),
    "stairs.up": lambda pps, s: stairs(pps, s, False),
    "chest": chest,
    "bridge": bridge,
    "bridge.stone": lambda pps, seed: bridge(pps, seed, stone=True),
    "bones": bones,
    "table": table,
    "bed": bed,
    "altar": altar,
    "sarcophagus": sarcophagus,
    "statue": statue,
    "pillar": pillar,
    "rubble": rubble,
    "brazier": brazier,
    "decal.trap": trap_mark,
}


def names() -> list[str]:
    return sorted(STAMPS)


def draw(name: str, pps: int, seed: int) -> Image.Image:
    """The stamp's image at ``pps`` px per square (RGBA, centred), or a plain marker for an unknown name."""
    make = STAMPS.get(name)
    if make is None:
        img, d = _canvas(pps)
        d.ellipse([pps * 0.3, pps * 0.3, pps * 0.7, pps * 0.7], fill=(200, 60, 60, 220), outline=INK)
        return img
    return make(pps, seed)


def shadow(img: Image.Image, pps: int) -> tuple[Image.Image, tuple[int, int]]:
    """A soft shadow for a stamp: its silhouette, blurred, offset down-right (light from the top-left)."""
    a = img.getchannel("A").point(lambda v: 110 if v > 20 else 0)
    blur = max(1, pps // 18)
    pad = blur * 3
    sil = Image.new("L", (img.width + 2 * pad, img.height + 2 * pad), 0)
    sil.paste(a, (pad, pad))
    sil = sil.filter(ImageFilter.GaussianBlur(blur))
    sh = Image.new("RGBA", sil.size, (10, 8, 6, 0))
    sh.putalpha(sil)
    off = max(1, pps // 10)
    return sh, (off - pad, off - pad)
