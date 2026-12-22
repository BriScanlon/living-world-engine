"""A campaign region from a picture of a map (atlas.picture), as an Azgaar Full JSON for the New World wizard.

    python scripts/world_from_picture.py map.jpg spec.json out.json [--seed N] [--kinds kinds.png]
    python scripts/world_from_picture.py - spec.json out.json --read kinds.npy [--channels rivers.npy]

``spec.json``: ``frame`` [x0, y0, x1, y1] (the map's inner frame in the picture's pixels), ``km_px`` (from its scale
bar), ``centre_lat``, ``cell_km``, ``name``, ``cultures`` / ``religions`` (names), and ``realms``, ``places``
(``at`` in the picture's pixels) and ``rivers`` as ``atlas.picture.Picture`` takes them. The reader here suits
painted atlas maps (blue sea, green grass, dark green woods, grey hatched mountains, tan desert, white ice); check its
guess with ``--kinds`` before trusting a new style of map. A map in another style can be read by a reader of its own:
``--read`` takes its grid of kinds (a ``.npy`` of ``atlas.picture.KINDS`` indices, the frame already cut out, so
``km_px`` and the places' ``at`` are in its pixels) and ``--channels`` the map's rivers (a ``.npy`` of booleans).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

ICE_MIN_PX = 4000  # pixels: smaller patches of white are paper, not ice


def read_kinds(picture: Path, frame: list[int]) -> np.ndarray:
    """Terrain kinds (atlas.picture.KINDS) of each pixel inside ``frame``, from its colours."""
    from PIL import Image
    from scipy import ndimage as ndi

    from atlas.picture import DESERT, FOREST, GRASS, HILLS, ICE, MOUNTAINS, SCRUB, WATER
    raw = np.asarray(Image.open(picture).convert("RGB"), dtype=float)
    x0, y0, x1, y1 = frame
    raw = raw[y0:y1, x0:x1]
    a = ndi.gaussian_filter(raw, (8, 8, 0))  # labels, roads and hatching averaged away
    dark = ndi.gaussian_filter((raw.mean(2) < 120).astype(float), 8)  # hachure density: mountains
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    lum, mx, sat = a.mean(2), np.maximum(r, b), a.max(2) - a.min(2)
    k = np.full(r.shape, HILLS, np.uint8)
    k[(r - b > 35) & (np.abs(r - g) < 8)] = SCRUB
    k[(r - g >= 8) & (r - b > 40)] = DESERT
    k[g - mx > 8] = GRASS
    k[(g - mx > 19) & (lum < 160)] = FOREST
    k[(sat < 22) & (dark > 0.15) & (g - mx < 8)] = MOUNTAINS
    k[(lum > 212) & (sat < 18)] = ICE
    k[b - r > 35] = WATER
    k = ndi.median_filter(k, size=15)
    # pale parchment (label grounds, highlights) reads as ice: ice is only ice in a broad sheet
    lab, n = ndi.label(k == ICE)
    if n:
        small = np.flatnonzero(ndi.sum(np.ones_like(lab), lab, index=np.arange(1, n + 1)) < ICE_MIN_PX) + 1
        k[np.isin(lab, small)] = SCRUB
    return k


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("picture", help="the map's picture, or - with --read")
    ap.add_argument("spec", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--seed", type=int, default=1372)
    ap.add_argument("--kinds", type=Path, help="also save the terrain guess as a picture")
    ap.add_argument("--read", type=Path, help="the terrain already read: a .npy grid of kinds")
    ap.add_argument("--channels", type=Path, help="the map's rivers: a .npy grid of booleans")
    a = ap.parse_args(argv)
    from atlas.picture import Picture
    from atlas.sample_world import generate
    spec = json.loads(a.spec.read_text(encoding="utf-8"))
    if a.read:
        x0 = y0 = 0
        kinds = np.load(a.read)
    else:
        x0, y0 = spec["frame"][:2]
        kinds = read_kinds(Path(a.picture), spec["frame"])
    channels = np.load(a.channels) if a.channels else None
    if a.kinds:
        from PIL import Image
        pal = np.array([[40, 90, 170], [250, 250, 250], [230, 180, 80], [225, 220, 130], [200, 180, 130],
                        [140, 200, 100], [20, 110, 40], [100, 85, 75], [90, 140, 120], [20, 170, 60], [175, 185, 165]], dtype=np.uint8)
        Image.fromarray(pal[kinds]).save(a.kinds)
    places = [{**p, "at": [p["at"][0] - x0, p["at"][1] - y0]} for p in spec.get("places", [])]
    rivers = [{**r, **{k: [r[k][0] - x0, r[k][1] - y0] for k in ("mouth", "at") if k in r}}
              for r in spec.get("rivers", [])]
    pic = Picture(kinds, spec["km_px"], centre_lat=spec.get("centre_lat", 45.0), realms=spec.get("realms"),
                  places=places, rivers=rivers, channels=channels)
    cultures = spec.get("cultures") or ["Northfolk", "Southfolk", "Eastfolk"]
    religions = [(r, "Organized") for r in spec.get("religions") or ["The Old Faith"]]
    raw = generate(a.seed, name=spec.get("name", Path(a.picture).stem), n_cultures=len(cultures), culture_names=cultures,
                   n_religions=len(religions), religion_names=religions, max_towns=len(places) or 200,
                   **pic.generate_args(spec.get("cell_km", 20.0)))
    a.out.write_text(json.dumps(raw), encoding="utf-8")
    pack = raw["pack"]
    print(f"{len(pack['cells'])} cells, {sum(1 for s in pack['states'] if isinstance(s, dict) and s.get('i'))} realms, "
          f"{sum(1 for b in pack['burgs'] if isinstance(b, dict))} towns -> {a.out}")


if __name__ == "__main__":
    main()
