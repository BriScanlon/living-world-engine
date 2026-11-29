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


STAMPS: dict[str, Callable[[int, int], Image.Image]] = {
    "tree.oak": lambda pps, s: tree(pps, s, "oak"),
    "tree.pine": lambda pps, s: tree(pps, s, "pine"),
    "tree.birch": lambda pps, s: tree(pps, s, "birch"),
    "bush": bush,
    "rock": rock,
    "crate": crate,
    "barrel": barrel,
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
