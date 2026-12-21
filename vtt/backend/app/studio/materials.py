"""Materials (#77): seamless procedural textures the Studio paints with.

Each material is a 512 px tile that repeats without a seam (its noise lives on a lattice that wraps, and anything
scattered on it is drawn again across the edges it crosses), drawn at 140 px per square (one tile covers ~3.7
squares). Tiles are made once per version and cached on disk, so a map renders the same every time.
"""
from __future__ import annotations

import math
import random
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

TILE = 512
VERSION = "m5"  # bump when a material's drawing changes
Rgb = tuple[int, int, int]


# --- seamless noise -----------------------------------------------------------------------------------------------

def tile_noise(size: int, cells: int, rng: np.random.Generator) -> np.ndarray:
    """Smooth noise in [0, 1] on a ``size`` square that wraps: random values on a ``cells`` lattice, interpolated."""
    lat = rng.random((cells, cells))
    c = np.arange(size) * cells / size
    i0 = np.floor(c).astype(int)
    f = c - i0
    f = f * f * (3 - 2 * f)
    i1 = (i0 + 1) % cells
    a = lat[np.ix_(i0, i0)]
    b = lat[np.ix_(i0, i1)]
    cc = lat[np.ix_(i1, i0)]
    d = lat[np.ix_(i1, i1)]
    fx, fy = f[None, :], f[:, None]
    return a * (1 - fx) * (1 - fy) + b * fx * (1 - fy) + cc * (1 - fx) * fy + d * fx * fy


def fbm(size: int, rng: np.random.Generator, base: int = 4, octaves: int = 5, gain: float = 0.5) -> np.ndarray:
    total, amp, norm = np.zeros((size, size)), 1.0, 0.0
    for o in range(octaves):
        total += amp * tile_noise(size, base * 2 ** o, rng)
        norm += amp
        amp *= gain
    t = total / norm
    return (t - t.min()) / max(1e-9, t.max() - t.min())


def ramp(v: np.ndarray, stops: list[tuple[float, Rgb]]) -> np.ndarray:
    """Colours along ``v`` (0..1) through (position, colour) stops: an HxWx3 array."""
    xs = [s for s, _ in stops]
    out = np.zeros(v.shape + (3,))
    for ch in range(3):
        out[..., ch] = np.interp(v, xs, [c[ch] for _, c in stops])
    return out


def _wrap_draw(size: int, draw_fn) -> None:
    """Call ``draw_fn(dx, dy)`` for the nine offsets, so whatever crosses an edge comes back on the other side."""
    for dx in (-size, 0, size):
        for dy in (-size, 0, size):
            draw_fn(dx, dy)


def voronoi(size: int, n: int, rng: np.random.Generator, jitter: float = 1.0):
    """Wrapped Voronoi on a jittered grid of about ``n`` sites: (nearest distance, second distance, site index)."""
    k = max(2, int(round(math.sqrt(n))))
    gx, gy = np.meshgrid(np.arange(k), np.arange(k))
    sites = (np.column_stack([gx.ravel(), gy.ravel()]) + 0.5 + (rng.random((k * k, 2)) - 0.5) * jitter) * size / k
    yy, xx = np.mgrid[0:size, 0:size]
    d1 = np.full((size, size), np.inf)
    d2 = np.full((size, size), np.inf)
    idx = np.zeros((size, size), dtype=int)
    for i, (sx, sy) in enumerate(sites):
        dx = np.abs(xx - sx)
        dy = np.abs(yy - sy)
        dx = np.minimum(dx, size - dx)
        dy = np.minimum(dy, size - dy)
        d = np.hypot(dx, dy)
        closer = d < d1
        d2 = np.where(closer, d1, np.minimum(d2, d))
        idx = np.where(closer, i, idx)
        d1 = np.where(closer, d, d1)
    return d1, d2, idx


# --- the materials ------------------------------------------------------------------------------------------------

def _img(arr: np.ndarray) -> Image.Image:
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def _grass(rng: np.random.Generator, flowers: bool = False) -> Image.Image:
    v = fbm(TILE, rng, base=3)
    img = _img(ramp(v, [(0, (74, 102, 46)), (0.5, (98, 128, 58)), (1, (128, 150, 72))]))
    d = ImageDraw.Draw(img)
    r = random.Random(int(rng.integers(1 << 30)))
    for _ in range(5200):  # blades: short strokes, a little darker or lighter
        x, y = r.uniform(0, TILE), r.uniform(0, TILE)
        a = r.uniform(-0.6, 0.6) - math.pi / 2
        ln = r.uniform(4, 10)
        c = (60 + r.randint(-12, 30), 92 + r.randint(-14, 34), 40 + r.randint(-10, 20))
        _wrap_draw(TILE, lambda dx, dy: d.line([(x + dx, y + dy), (x + dx + math.cos(a) * ln, y + dy + math.sin(a) * ln)],
                                               fill=c, width=1))
    if flowers:
        for _ in range(260):
            x, y = r.uniform(0, TILE), r.uniform(0, TILE)
            c = r.choice([(236, 226, 120), (240, 240, 236), (206, 120, 168), (150, 160, 230)])
            _wrap_draw(TILE, lambda dx, dy: d.ellipse([x + dx - 1.6, y + dy - 1.6, x + dx + 1.6, y + dy + 1.6], fill=c))
    return img.filter(ImageFilter.SMOOTH)


def _ground(rng: np.random.Generator, stops, specks: int, speck_cols, speck_r=(1.0, 2.6), base=4) -> Image.Image:
    v = fbm(TILE, rng, base=base)
    img = _img(ramp(v, stops))
    d = ImageDraw.Draw(img)
    r = random.Random(int(rng.integers(1 << 30)))
    for _ in range(specks):
        x, y = r.uniform(0, TILE), r.uniform(0, TILE)
        rad = r.uniform(*speck_r)
        c = r.choice(speck_cols)
        _wrap_draw(TILE, lambda dx, dy: d.ellipse([x + dx - rad, y + dy - rad, x + dx + rad, y + dy + rad], fill=c))
    return img.filter(ImageFilter.SMOOTH)


def _sand(rng: np.random.Generator) -> Image.Image:
    v = fbm(TILE, rng, base=3)
    yy, xx = np.mgrid[0:TILE, 0:TILE]
    warp = fbm(TILE, rng, base=2) * 6
    ripples = 0.5 + 0.5 * np.sin(2 * math.pi * (18 * yy + 4 * xx) / TILE + warp)  # whole waves both ways: no seam
    v = 0.75 * v + 0.25 * ripples
    return _img(ramp(v, [(0, (196, 172, 124)), (0.6, (218, 196, 148)), (1, (232, 214, 170))]))


def _stones(rng: np.random.Generator, n: int, mortar: Rgb, cols: list[Rgb], gap: float, round_: float) -> Image.Image:
    d1, d2, idx = voronoi(TILE, n, rng, jitter=0.9)
    tone = np.array(cols)[np.asarray(rng.integers(0, len(cols), idx.max() + 1))][idx].astype(float)
    grain = fbm(TILE, rng, base=8)[..., None]
    stone = tone * (0.82 + 0.3 * grain)
    edge = (d2 - d1)  # distance to the cell's border
    shade = np.clip(edge / round_, 0, 1)[..., None]  # rounded: darker near the joints
    stone = stone * (0.72 + 0.28 * shade)
    joint = (edge < gap)[..., None]
    out = np.where(joint, np.array(mortar, dtype=float), stone)
    return _img(out).filter(ImageFilter.SMOOTH)


def _planks(rng: np.random.Generator) -> Image.Image:
    rows = 8
    h = TILE / rows
    img = Image.new("RGB", (TILE, TILE))
    d = ImageDraw.Draw(img)
    grain = fbm(TILE, rng, base=2, octaves=3)
    r = random.Random(int(rng.integers(1 << 30)))
    base_cols = [(128, 88, 52), (138, 96, 58), (118, 80, 48), (146, 104, 64)]
    for row in range(rows):
        y0 = row * h
        x = r.uniform(0, TILE)
        lengths = []
        while sum(lengths) < TILE:
            lengths.append(r.uniform(140, 260))
        lengths[-1] -= sum(lengths) - TILE  # planks along a row add up to the tile: the row wraps
        for ln in lengths:
            c = r.choice(base_cols)
            for dx in (-TILE, 0):
                d.rectangle([x + dx, y0, x + dx + ln, y0 + h], fill=c)
                d.line([(x + dx, y0), (x + dx, y0 + h)], fill=(70, 46, 26), width=2)
            x = (x + ln) % TILE
    for row in range(rows):  # the joints between rows, over every plank: the rows either side of each boundary
        for yy_ in (row * h, row * h + TILE):
            d.rectangle([0, yy_ - 1, TILE, yy_], fill=(64, 42, 24))
    arr = np.asarray(img, dtype=float)
    yy = np.mgrid[0:TILE, 0:TILE][0]
    lines = 0.5 + 0.5 * np.sin(yy / h * 2 * math.pi * 3 + grain * 9)
    arr = arr * (0.86 + 0.14 * lines[..., None])
    return _img(arr)


def _water(rng: np.random.Generator) -> Image.Image:
    v = fbm(TILE, rng, base=3, octaves=4)
    return _img(ramp(v, [(0, (44, 86, 104)), (0.5, (56, 104, 122)), (1, (78, 128, 142))]))


def _snow(rng: np.random.Generator) -> Image.Image:
    v = fbm(TILE, rng, base=3)
    return _img(ramp(v, [(0, (214, 224, 232)), (0.6, (236, 242, 246)), (1, (250, 252, 253))]))


def _wall(rng: np.random.Generator) -> Image.Image:
    return _stones(rng, 90, (46, 44, 42), [(112, 110, 104), (98, 96, 92), (124, 120, 112)], 2.0, 9.0)


MATERIALS = {
    "grass": lambda rng: _grass(rng),
    "meadow": lambda rng: _grass(rng, flowers=True),
    "dirt": lambda rng: _ground(rng, [(0, (104, 78, 52)), (0.55, (128, 98, 66)), (1, (150, 118, 82))], 900,
                                [(92, 70, 48), (160, 134, 100), (120, 112, 100)]),
    "mud": lambda rng: _ground(rng, [(0, (62, 48, 34)), (0.5, (82, 64, 44)), (1, (104, 84, 60))], 300,
                               [(54, 42, 30), (110, 96, 78)], base=3),
    "forest_floor": lambda rng: _ground(rng, [(0, (58, 62, 36)), (0.5, (78, 76, 44)), (1, (98, 88, 54))], 2200,
                                        [(110, 84, 40), (132, 96, 42), (70, 92, 40), (92, 64, 34)], (1.2, 3.2)),
    "gravel": lambda rng: _ground(rng, [(0, (118, 112, 102)), (1, (150, 144, 132))], 5200,
                                  [(96, 92, 86), (170, 164, 152), (132, 126, 116)], (1.4, 3.4)),
    "sand": _sand,
    "snow": _snow,
    "stone": lambda rng: _ground(rng, [(0, (96, 96, 92)), (0.5, (122, 120, 114)), (1, (148, 146, 138))], 600,
                                 [(80, 80, 76), (160, 158, 150)], base=5),
    "flagstone": lambda rng: _stones(rng, 36, (70, 66, 60), [(150, 144, 132), (138, 132, 122), (162, 156, 142),
                                                                (128, 124, 116)], 3.0, 18.0),
    "cobbles": lambda rng: _stones(rng, 140, (78, 72, 64), [(140, 132, 120), (124, 118, 110), (156, 148, 134)], 2.4, 7.0),
    "wood_planks": _planks,
    "water": _water,
    # a ford's or a beach's shallow water: a pebbly bed seen through it (drawn as water, without depth)
    "shallows": lambda rng: _ground(rng, [(0, (78, 112, 116)), (0.5, (98, 128, 128)), (1, (122, 146, 140))], 2600,
                                    [(70, 94, 98), (140, 156, 146), (108, 120, 112)], (1.6, 4.0)),
    "stone_wall": _wall,
}
DEFAULT_FOR_PATH = {"road": "dirt", "trail": "dirt", "path": "gravel", "river": "water", "stream": "water"}


def names() -> list[str]:
    return sorted(MATERIALS)


def cache_dir(data_dir: Path) -> Path:
    return data_dir / "studio" / "materials" / VERSION


@lru_cache(maxsize=64)
def tile(name: str, data_dir: Path | None = None) -> Image.Image:
    """A material's seamless tile (RGB, ``TILE`` px), made once and cached on disk if ``data_dir`` is given."""
    make = MATERIALS.get(name) or MATERIALS["grass"]
    if data_dir is not None:
        p = cache_dir(data_dir) / f"{name}.png"
        if p.exists():
            return Image.open(p).convert("RGB")
    seed = int.from_bytes(name.encode()[:8].ljust(8, b"\0"), "little") ^ 0x5EED
    img = make(np.random.default_rng(seed))
    if data_dir is not None:
        p.parent.mkdir(parents=True, exist_ok=True)
        part = p.with_suffix(f".{random.getrandbits(32)}.part")
        img.save(part, "PNG")
        part.replace(p)
    return img


def tiled(name: str, size: tuple[int, int], px_per_square: int, data_dir: Path | None = None,
          offset: tuple[int, int] = (0, 0)) -> Image.Image:
    """The material repeated over ``size`` at the map's scale (the tile is drawn for 140 px per square)."""
    t = tile(name, data_dir)
    s = max(16, round(TILE * px_per_square / 140))
    if s != TILE:
        t = t.resize((s, s), Image.LANCZOS)
    w, h = size
    out = Image.new("RGB", (w, h))
    ox, oy = offset[0] % s, offset[1] % s
    for y in range(-oy, h, s):
        for x in range(-ox, w, s):
            out.paste(t, (x, y))
    return out
