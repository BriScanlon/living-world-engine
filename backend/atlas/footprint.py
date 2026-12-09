"""Battle maps laid on the globe so they melt into it: the map's own picture with soft, ragged edges.

A linked map is drawn at true scale where it belongs (``vtt_link.scene.footprints``). As a hard rectangle it looks
pasted on; the references fade into what's round them. :func:`feathered` turns the map into a WebP whose alpha falls
to nothing over a band at its edges, the band's inner edge wandering (smooth noise, seeded by the map) so no straight
line shows. The clean still is used when the VTT has one (battle maps rendered from the atlas: no title cartouche or
compass on the globe), else the picture itself; cached per user and map.

A tile (a map with a painted margin: :func:`with_margin`) is shown whole in its middle and with its margin round it,
the margin fading out raggedly at its outer edge and left out wherever another map's own picture lies, so it fills
the gaps between maps (a row that doesn't quite line up with the next, a corner) with paint that matches them, and
never lies over them.
"""
from __future__ import annotations

import hashlib
import io
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

VERSION = 1
MAX_PX = 1280   # on the globe a 140 ft map is ~43 m: 1280 px is ~3 cm a pixel, finer than zoom 20 shows
BAND = 0.14     # the fade, as a share of the map's shorter side
WANDER = 0.55   # how far the fade's inner edge wanders, as a share of the band


def _noise(w: int, h: int, seed: int, cells: int = 9) -> np.ndarray:
    """Smooth noise in 0..1 over w x h: a coarse random grid, upsampled bicubically."""
    rng = np.random.default_rng(seed)
    gw, gh = cells + 1, max(2, round(cells * h / w)) + 1
    coarse = (rng.random((gh, gw)) * 255).astype(np.uint8)
    return np.asarray(Image.fromarray(coarse).resize((w, h), Image.BICUBIC)).astype(np.float32) / 255


def feathered(data: bytes, seed: str) -> bytes:
    """The picture with its edges faded out raggedly (WebP with alpha)."""
    im = Image.open(io.BytesIO(data)).convert("RGB")
    im.thumbnail((MAX_PX, MAX_PX), Image.LANCZOS)
    w, h = im.size
    s = int(hashlib.sha1(seed.encode()).hexdigest()[:8], 16)
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    edge = np.minimum.reduce([x, w - 1 - x, y, h - 1 - y]) / min(w, h)   # distance to the nearest edge
    band = BAND * (1 - WANDER * _noise(w, h, s))                          # the fade's width wanders along the edge
    t = np.clip(edge / band, 0, 1)
    alpha = t * t * (3 - 2 * t)                                           # smoothstep
    alpha *= 0.85 + 0.15 * _noise(w, h, s + 1, cells=23) ** 0.5           # a little breakup inside the fade
    alpha = np.where(edge >= band, 1.0, alpha)
    rgba = im.convert("RGBA")
    rgba.putalpha(Image.fromarray((np.clip(alpha, 0, 1) * 255).astype(np.uint8)))
    out = io.BytesIO()
    rgba.save(out, "WEBP", quality=88, method=4)
    return out.getvalue()


def with_margin(data: bytes, seed: str, margin_px: int, core: tuple[int, int] | None,
                covered: list[tuple[float, float, float, float]]) -> bytes:
    """A tile as the globe shows it: its middle whole, its painted margin round it fading out at the outer edge and
    left out where ``covered`` (other maps' pictures: x0, y0, x1, y1 in this picture's pixels, the margin included).
    ``data`` is the padded picture; or the middle alone (``core`` its size): then the margin is empty."""
    im = Image.open(io.BytesIO(data)).convert("RGB")
    if core and im.size == tuple(core):  # no padded picture kept: the middle alone, an empty margin round it
        big = Image.new("RGB", (im.width + 2 * margin_px, im.height + 2 * margin_px))
        big.paste(im, (margin_px, margin_px))
        im, empty = big, True
    else:
        empty = False
    W, H = im.size
    im.thumbnail((MAX_PX, MAX_PX), Image.LANCZOS)
    w, h = im.size
    k = w / W
    m = max(1, margin_px * k)
    s = int(hashlib.sha1(seed.encode()).hexdigest()[:8], 16)
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    edge = np.minimum.reduce([x, w - 1 - x, y, h - 1 - y])            # distance to the picture's edge, in px
    t = np.clip(edge / (m * (1 - WANDER * 0.6 * _noise(w, h, s))), 0, 1)  # the margin fades out raggedly
    alpha = t * t * (3 - 2 * t)
    if empty:
        alpha = np.where(edge >= m, 1.0, 0.0)
    cover = np.zeros((h, w), np.float32)
    for x0, y0, x1, y1 in covered:  # another map's own picture: its middle wins there, our margin steps aside
        cover[max(0, int(y0 * k)):max(0, int(y1 * k)), max(0, int(x0 * k)):max(0, int(x1 * k))] = 1
    if cover.any():
        soft = np.asarray(Image.fromarray((cover * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(
            max(1, m / 6)))).astype(np.float32) / 255
        alpha *= 1 - soft
    alpha = np.where(edge >= m, 1.0, alpha)  # the tile's own middle, always
    rgba = im.convert("RGBA")
    rgba.putalpha(Image.fromarray((np.clip(alpha, 0, 1) * 255).astype(np.uint8)))
    out = io.BytesIO()
    rgba.save(out, "WEBP", quality=88, method=4)
    return out.getvalue()


def cache_path(root: Path, user: str, map_id: str, variant: str = "") -> Path:
    safe = "".join(c for c in user if c.isalnum() or c in "-_.") or "local"
    return root / "footprints" / safe / f"{map_id}-v{VERSION}{'-' + variant if variant else ''}.webp"
