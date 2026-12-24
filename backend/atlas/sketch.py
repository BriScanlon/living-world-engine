"""A new world's map from a photo of the DM's own map, drawn or painted (the New World wizard's "From a picture" source).

Three steps, each one the wizard's editor shows before the next:

1. ``guess_corners``: the page in the photo (bright, unsaturated paper on whatever it lies on), as four corners the DM
   can drag; ``flatten`` cuts it out and squares it up (a perspective warp), ``FLAT_PX`` on its long side.
2. ``read``: a first guess at the ground, as a grid of ``atlas.picture.KINDS`` (``GRID_PX`` on its long side) and the
   rivers. The paper's colour is evened out first (``paper_white``: a photo's warm light and shadows), then pencil or
   paint strokes are told apart by hue (``HUES``: sea blue, pale cyan cold land, grass, sand, trees), mountains by how
   dense the grey shading is (``MOUNTAIN_SHARE``), rivers by dark blue ink; bare paper takes the nearest reading and
   specks (shields, banners) take their surroundings. It is only a first guess: the editor's brushes fix the rest.
3. ``build``: the grid, rivers, scale and the DM's named places and realms through ``atlas.picture.Picture`` and the
   region generator, as an Azgaar Full JSON the wizard then builds a world from, like an uploaded Azgaar export.
   ``preview`` draws it.
"""
from __future__ import annotations

import io
import math
from typing import Any

import numpy as np

from atlas.picture import DESERT, FOREST, GRASS, MOUNTAINS, TUNDRA, WATER

DESK_APART = 60         # RGB distance: the page's colours are this far from the desk's (the photo's edge)
FLAT_PX = 2000         # the flattened page's long side, pixels: the reading's smoothing is tuned to it
GRID_PX = 400           # the grid of kinds' long side
PAPER_BLUR = 31         # px (at a quarter size): the paper's own colour, from the brightest nearby
INK_SAT, INK_VAL = 0.15, 0.3      # a coloured stroke: this saturated, this bright, once the paper is white
HUES = [  # (kind, low, high, weight): hue ranges in degrees once the paper is white, and how strongly each counts
    (WATER, 197, 218, 1.0),    # sea: blue strokes
    (TUNDRA, 172, 197, 1.3),   # pale cyan: cold land
    (GRASS, 55, 100, 1.3),
    (GRASS, 150, 172, 1.3),    # blue-green hatching is grass too
    (DESERT, 25, 55, 1.0),     # yellow sand (saturated: see SAND_SAT)
    (FOREST, 105, 150, 2.5),   # trees are drawn sparse, so they count for more
]
SAND_SAT = 0.25
SPREAD_PX = 22          # px: how far a stroke's reading spreads (hatching and the paper between it)
SOME = 0.02             # below this much ink nearby the paper is bare
GREY = (0.3, 0.62)      # the grey of shaded mountains (value, once the paper is white; saturation < INK_SAT)
MOUNTAIN_SPREAD = 35    # px
MOUNTAIN_SHARE = 0.2    # this much grey shading nearby is mountains (hatched grass has ~0.09)
MOUNTAIN_MIN_PX = 20000  # smaller grey patches are drawings (a castle, a ruin), not ranges
SMOOTH_PX = 25
SPECK_SHARE = 0.007     # of the grid: smaller patches of one kind take their surroundings
LAKE_SHARE = 0.019      # the same for water away from the page's edge (blue on shields and banners)
RIVER_HUE, RIVER_SAT, RIVER_VAL = (212, 262), 0.12, (0.08, 0.72)
RIVER_MIN_PX = 3000
TARGET_CELLS = 6000     # the generated world's cells: the cell size follows the map's size
CELL_KM = (8.0, 40.0)
PALETTE = ["#2a5aaa", "#fafafa", "#e6b450", "#e1dc82", "#c8b482", "#8cc864", "#146e28", "#64554b", "#5a8c78",
           "#14aa3c", "#afb9a5"]  # one colour for each of KINDS, for the editor and ``kinds_picture``


# ------------------------------------------------------------------ 1. the page
def open_photo(data: bytes, max_px: int = 3000):
    """The photo the right way up (its EXIF orientation), RGB, at most ``max_px`` on its long side."""
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    if max(im.size) > max_px:
        k = max_px / max(im.size)
        im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
    return im


def guess_corners(im) -> list[list[float]]:
    """The page's corners (top left, top right, bottom right, bottom left) in the photo's pixels: the largest patch of
    bright, unsaturated paper, with whatever inside its bounds is unlike the desk round it (a map coloured to its
    edges). The whole photo when no page stands out, or it is paper to the edges (a scan)."""
    from scipy import ndimage as ndi
    w, h = im.size
    whole = [[0, 0], [w, 0], [w, h], [0, h]]
    small = im.resize((max(1, w // 4), max(1, h // 4)))
    hsv = np.asarray(small.convert("HSV"), dtype=float) / 255
    bright = (hsv[..., 1] < 0.3) & (hsv[..., 2] > 0.55)  # plain paper
    paper = ndi.gaussian_filter(bright.astype(float), 5) > 0.5
    lab, n = ndi.label(paper)
    if not n:
        return whole
    paper = lab == 1 + int(np.argmax(ndi.sum(paper, lab, range(1, n + 1))))
    if paper.mean() > 0.9:  # a scan: paper to the edges
        return whole
    if paper.mean() < 0.15:  # no page to speak of
        return whole
    # coloured parts of the page (sand, sea painted to its edge) unlike the desk, within the plain paper's bounds
    ys, xs = np.nonzero(paper)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    rgb = ndi.gaussian_filter(np.asarray(small, dtype=float), (3, 3, 0))
    desk = np.median(np.r_[rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]], axis=0)  # the colour round the photo's edge
    unlike = (np.linalg.norm(rgb - desk, axis=2) > DESK_APART) & (hsv[..., 2] > 0.45)
    inside = np.zeros_like(paper)
    inside[y0:y1, x0:x1] = True
    page = ndi.binary_fill_holes(ndi.gaussian_filter((paper | unlike & inside).astype(float), 5) > 0.5) & inside
    lab, n = ndi.label(page)
    page = lab == 1 + int(np.argmax(ndi.sum(page, lab, range(1, n + 1))))
    ys, xs = np.nonzero(page)
    s, d = xs + ys, xs - ys
    pick = [np.argmin(s), np.argmax(d), np.argmax(s), np.argmin(d)]
    cx, cy = xs.mean(), ys.mean()
    out = []
    for i in pick:  # a little inside the paper's edge
        x, y = xs[i] + (cx - xs[i]) * 0.02, ys[i] + (cy - ys[i]) * 0.02
        out.append([round(float(x) * w / small.width, 1), round(float(y) * h / small.height, 1)])
    return out


def flatten(im, corners: list[list[float]]):
    """The page cut out of the photo and squared up, ``FLAT_PX`` on its long side."""
    from PIL import Image
    (ax, ay), (bx, by), (cx, cy), (dx, dy) = corners
    wide = (math.dist((ax, ay), (bx, by)) + math.dist((dx, dy), (cx, cy))) / 2
    tall = (math.dist((ax, ay), (dx, dy)) + math.dist((bx, by), (cx, cy))) / 2
    if wide < 10 or tall < 10:
        raise ValueError("The corners are too close together")
    k = FLAT_PX / max(wide, tall)
    size = (max(1, round(wide * k)), max(1, round(tall * k)))
    # PIL's QUAD: the source's upper left, lower left, lower right, upper right
    return im.transform(size, Image.QUAD, (ax, ay, dx, dy, cx, cy, bx, by), Image.BICUBIC)


# ------------------------------------------------------------------ 2. the first guess
def paper_white(rgb: np.ndarray) -> np.ndarray:
    """Colours 0..1 with the paper made white: each channel over the brightest nearby (the paper between strokes)."""
    from scipy import ndimage as ndi
    small = rgb[::4, ::4]
    paper = np.stack([ndi.gaussian_filter(ndi.maximum_filter(small[..., c], PAPER_BLUR), 15) for c in range(3)], -1)
    paper = np.repeat(np.repeat(paper, 4, 0), 4, 1)[:rgb.shape[0], :rgb.shape[1]]
    return np.clip(rgb / np.maximum(paper, 1.0), 0, 1)


def _hsv(n: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    from PIL import Image
    hsv = np.asarray(Image.fromarray((n * 255).astype(np.uint8)).convert("HSV"), dtype=float)
    return hsv[..., 0] * 360 / 255, hsv[..., 1] / 255, hsv[..., 2] / 255


def _fill_from_nearest(grid: np.ndarray, holes: np.ndarray) -> np.ndarray:
    from scipy import ndimage as ndi
    if not holes.any() or holes.all():
        return grid
    idx = ndi.distance_transform_edt(holes, return_distances=False, return_indices=True)
    return grid[idx[0], idx[1]]


def read(flat) -> tuple[np.ndarray, np.ndarray]:
    """The flattened page's first guess: (grid of KINDS indices, rivers as booleans), both ``GRID_PX`` on the long
    side."""
    from scipy import ndimage as ndi
    rgb = np.asarray(flat.convert("RGB"), dtype=float)
    H, S, V = _hsv(paper_white(rgb))
    ink = (S > INK_SAT) & (V > INK_VAL)
    kinds = sorted({k for k, *_ in HUES})
    weight = {k: np.zeros(H.shape) for k in kinds}
    for k, lo, hi, w in HUES:
        m = ink & (H >= lo) & (H < hi)
        if k == DESERT:
            m &= S > SAND_SAT
        weight[k] += w * ndi.gaussian_filter(m.astype(float), SPREAD_PX)
    stack = np.stack([weight[k] for k in kinds])
    best = np.asarray(kinds, dtype=np.uint8)[stack.argmax(0)]
    best = _fill_from_nearest(best, stack.max(0) <= SOME)
    grey = (S < INK_SAT) & (V > GREY[0]) & (V < GREY[1])
    mount = ndi.gaussian_filter(grey.astype(float), MOUNTAIN_SPREAD) > MOUNTAIN_SHARE
    lab, n = ndi.label(mount)
    if n:
        sizes = ndi.sum(mount, lab, range(1, n + 1))
        mount = np.isin(lab, 1 + np.flatnonzero(sizes >= MOUNTAIN_MIN_PX))
    best[mount] = MOUNTAINS
    best = ndi.median_filter(best, SMOOTH_PX)
    step = max(1, round(max(best.shape) / GRID_PX))
    grid = best[::step, ::step].copy()
    for kd in np.unique(grid):  # specks take their surroundings; sea touching the page's edge stays
        lab, n = ndi.label(grid == kd)
        if not n:
            continue
        sizes = ndi.sum(grid == kd, lab, range(1, n + 1))
        edge = set(np.unique(np.r_[lab[0], lab[-1], lab[:, 0], lab[:, -1]]).tolist())
        least = (LAKE_SHARE if kd == WATER else SPECK_SHARE) * grid.size
        small = [i + 1 for i, sz in enumerate(sizes) if sz < least and not (kd == WATER and i + 1 in edge)]
        if small:
            grid = _fill_from_nearest(grid, np.isin(lab, small))
    river = (S > RIVER_SAT) & (H >= RIVER_HUE[0]) & (H < RIVER_HUE[1]) & (V > RIVER_VAL[0]) & (V < RIVER_VAL[1])
    river = ndi.binary_dilation(river, iterations=3)
    lab, n = ndi.label(river)
    if n:
        sizes = ndi.sum(river, lab, range(1, n + 1))
        river = np.isin(lab, 1 + np.flatnonzero(sizes >= RIVER_MIN_PX))
    rivers = ndi.binary_dilation(river[::step, ::step], iterations=1) & (grid != WATER)
    return grid.astype(np.uint8), rivers


def kinds_picture(grid: np.ndarray, rivers: np.ndarray | None = None):
    """The grid in ``PALETTE``'s colours (rivers dark blue), as a PIL image."""
    from PIL import Image
    pal = np.array([[int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in PALETTE], dtype=np.uint8)
    img = pal[np.clip(grid, 0, len(PALETTE) - 1)]
    if rivers is not None:
        img[rivers.astype(bool)] = (20, 30, 140)
    return Image.fromarray(img)


# ------------------------------------------------------------------ 3. the world
def build(grid: np.ndarray, rivers: np.ndarray | None, *, km_tall: float, places: list[dict[str, Any]],
          realms: list[dict[str, Any]], name: str, seed: int, centre_lat: float = 45.0, n_states: int = 6,
          n_cultures: int = 4, culture_names: list[str] | None = None,
          religion_names: list[tuple[str, str]] | None = None) -> dict[str, Any]:
    """An Azgaar Full JSON region from the DM's corrected grid. ``places``: ``{name, x, y (0..1 across and down the
    page), kind: capital|city|town|castle|village, realm?}``; ``realms``: ``{name, capital (a place's name), form?,
    color?}``. Every named place is a town whose lands are its province; with no realms the generator makes
    ``n_states`` of its own (and its own towns)."""
    from atlas.picture import Picture
    from atlas.sample_world import generate
    if km_tall <= 0:
        raise ValueError("The map's height in km must be more than 0")
    h, w = grid.shape
    if not (grid != WATER).any():
        raise ValueError("The map has no land: paint some before making the world")
    km_px = km_tall / h
    names = {p["name"] for p in places}
    if places and not realms:
        raise ValueError("Name at least one realm: places are towns of the realms you draw")
    for r in realms:
        if r.get("capital") not in names:
            raise ValueError(f"{r['name']}: choose its capital among the places")
    pop = {"capital": 30.0, "city": 15.0, "town": 6.0, "castle": 2.0, "village": 1.0}
    pts = [{"name": p["name"], "at": [float(p["x"]) * (w - 1), float(p["y"]) * (h - 1)],
            "pop": pop.get(p.get("kind") or "town", 6.0), **({"realm": p["realm"]} if p.get("realm") else {})}
           for p in places]
    wkm, hkm = w * km_px, h * km_px
    reach = 0.45 * math.sqrt(wkm * hkm / max(1, len(realms)))  # a realm reaches about its share of the land
    spec_realms = [{"name": r["name"], "fullName": r.get("fullName") or f"{r.get('form') or 'Kingdom'} of {r['name']}",
                    "form": r.get("form") or "Kingdom", "capital": r["capital"], "reach_km": reach,
                    **({"color": r["color"]} if r.get("color") else {})} for r in realms]
    pic = Picture(grid, km_px, centre_lat=centre_lat, realms=spec_realms, places=pts if realms else [],
                  channels=rivers if rivers is not None and rivers.any() else None)
    cell_km = min(CELL_KM[1], max(CELL_KM[0], math.sqrt(wkm * hkm / TARGET_CELLS)))
    args = pic.generate_args(cell_km)
    if not realms:
        args["n_states"] = n_states
    religions = religion_names or [("The Old Faith", "Organized")]
    raw = generate(seed, name=name, n_cultures=n_cultures, culture_names=culture_names, n_religions=len(religions),
                   religion_names=religions, max_towns=len(pts) if realms and pts else 200, **args)
    return raw


def preview(raw: dict[str, Any], width: int = 900):
    """The generated world drawn plainly: biomes shaded by height, realms tinted and outlined, rivers, towns named."""
    from PIL import Image, ImageDraw, ImageFont
    pack = raw["pack"]
    W, H = raw["info"]["width"], raw["info"]["height"]
    k = width / W
    verts = [v["p"] for v in pack["vertices"]]
    biome_rgb = {b["i"]: tuple(int(b["color"][i:i + 2], 16) for i in (1, 3, 5))
                 for b in pack.get("biomes") or [] if isinstance(b, dict) and len(b.get("color") or "") == 7}
    states = {s["i"]: s for s in pack["states"] if isinstance(s, dict)}
    img = Image.new("RGB", (round(W * k), round(H * k)), (70, 110, 170))
    d = ImageDraw.Draw(img, "RGBA")

    def rgb(c: str) -> tuple[int, int, int]:
        c = (c or "#888888").lstrip("#")
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4)) if len(c) == 6 else (136, 136, 136)

    cells = pack["cells"]
    for c in cells:
        poly = [(verts[i][0] * k, verts[i][1] * k) for i in c["v"]]
        if len(poly) < 3:
            continue
        if c["h"] < 20:
            continue
        col = biome_rgb.get(c["biome"], (150, 170, 120))
        shade = min(1.0, max(0.0, (c["h"] - 20) / 60))
        d.polygon(poly, fill=tuple(int(x * (1 - 0.35 * shade)) for x in col))
        if c.get("state"):
            d.polygon(poly, fill=rgb(states.get(c["state"], {}).get("color", "")) + (60,))
    for c in cells:
        for n in c["c"]:
            o = cells[n]
            if n > c["i"] and c["h"] >= 20 and o["h"] >= 20 and o.get("state") != c.get("state"):
                shared = set(c["v"]) & set(o["v"])
                if len(shared) == 2:
                    (ax, ay), (bx, by) = (verts[i] for i in shared)
                    d.line((ax * k, ay * k, bx * k, by * k), fill=(110, 20, 20), width=2)
    for rv in pack.get("rivers") or []:
        pts = [(cells[c]["p"][0] * k, cells[c]["p"][1] * k) for c in (rv.get("cells") or []) if 0 <= c < len(cells)]
        if len(pts) > 1:
            d.line(pts, fill=(40, 70, 160), width=2)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 13)
        bold = ImageFont.truetype("DejaVuSans-Bold.ttf", 15)
    except OSError:
        font = bold = ImageFont.load_default()
    for b in pack["burgs"]:
        if not isinstance(b, dict) or not b.get("i"):
            continue
        x, y, cap = b["x"] * k, b["y"] * k, b.get("capital")
        r = 5 if cap else 3
        d.ellipse((x - r, y - r, x + r, y + r), fill=(0, 0, 0))
        d.text((x + r + 3, y - 8), b.get("name", ""), fill=(0, 0, 0), font=bold if cap else font)
    return img
