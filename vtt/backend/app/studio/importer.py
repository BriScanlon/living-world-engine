"""Bought or downloaded asset packs into Map Studio packs (#79).

A zip of pictures becomes a pack like the AI-painted ones (same manifest, same review grid, same renderer), so maps can
use art from asset makers. What each picture is comes from the picture itself:

* **opaque** (no transparency) and big: a **material** (a ground texture), blended by texture bombing like the rest;
* **transparent**: an **object**, or **clutter** (a decal: flat, no shadow) when its name says so (leaves, debris,
  blood...) or it is small and thin;
* its **size in squares** is its pixel size over the pack's pixels per square (asset makers state theirs: commonly
  100, 140, 200 or 256), so a 512 px tree at 200 px per square is about 2.6 squares across;
* pictures named alike but for a trailing number or letter (``Oak_Tree_A1``, ``Oak_Tree_A2``) are **variants** of one
  asset, picked between at random on the map.

Bought art stays in the VTT's data folder and never in the repository: check the maker's licence covers personal use
in your own tools. Nothing is extracted from anywhere: this only reads the files you give it.
"""
from __future__ import annotations

import io
import random
import re
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from . import packs

IMAGE_EXTS = {".png", ".webp", ".jpg", ".jpeg"}
MAX_FILES = 6000
MAX_MEMBER_BYTES = 80 * 1024 * 1024  # one picture, uncompressed
MAX_TOTAL_BYTES = 6 * 1024 ** 3  # the whole zip, uncompressed
MAX_SIDE = 12000
KEEP_PPS = 200  # pictures finer than this many px per square are scaled down to it (memory; the table is ~140)
MAX_VARIANTS = 16
DECAL_WORDS = ("decal", "clutter", "debris", "leaf", "leaves", "blood", "stain", "splatter", "puddle", "pebble",
               "gravel", "moss", "grass_tuft", "tuft", "footprint", "track", "crack", "scorch", "ash", "dirt_patch",
               "rubble_small", "petal", "straw", "paper", "coin", "bones_small", "twig")
FIXED_WORDS = ("table", "chair", "bed", "bench", "shelf", "shelves", "bookcase", "bar", "counter", "door", "wall",
               "wagon", "cart", "crate", "chest", "rug", "carpet", "stall", "window", "stair", "fence", "bridge",
               "boat", "ship", "building", "house", "tent", "throne", "altar", "desk", "wardrobe", "cabinet")


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9_.-]+", "_", s.lower()).strip("_.-")[:48] or "asset"


def asset_name(filename: str) -> str:
    """The asset a file is a variant of: its name less a trailing number, letter-and-number or single letter
    (``Oak_Tree_A1.png`` -> ``oak_tree``), and less a folder path."""
    stem = Path(filename).stem
    s = _slug(stem)
    for _ in range(3):
        new = re.sub(r"([_.-](?:v?\d+|[a-z]\d*|\d+[a-z]?))$", "", s)
        new = re.sub(r"(?<=[a-z])\d+$", "", new)
        if new == s or not new:
            break
        s = new
    return s or _slug(stem)


def classify(img: Image.Image, name: str, pps: float) -> str:
    """material | object | decal, from the picture's transparency, its name and its size."""
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        a = np.asarray(img.convert("RGBA").getchannel("A"))
        clear = float((a < 16).mean())
    else:
        clear = 0.0
    if clear < 0.01:
        return "material" if min(img.size) >= 2 * pps * 0.9 else "object"
    if any(w in name for w in DECAL_WORDS):
        return "decal"
    return "object"


def import_zip(data: bytes | Path, title: str, px_per_square: float = 200.0) -> dict[str, Any]:
    """Make a pack from a zip of pictures. Returns the manifest. Raises ValueError on a bad zip."""
    if not 20 <= px_per_square <= 1000:
        raise ValueError("px_per_square must be between 20 and 1000")
    try:
        zf = zipfile.ZipFile(data if isinstance(data, Path) else io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ValueError("Not a zip file") from e
    members = [m for m in zf.infolist() if not m.is_dir() and Path(m.filename).suffix.lower() in IMAGE_EXTS
               and not Path(m.filename).name.startswith(("._", "."))]
    if not members:
        raise ValueError("No pictures (.png, .webp, .jpg) in the zip")
    if len(members) > MAX_FILES:
        raise ValueError(f"Too many pictures ({len(members)} > {MAX_FILES}): split the pack")
    if sum(m.file_size for m in members) > MAX_TOTAL_BYTES:
        raise ValueError("The zip is too large once unpacked")
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:30] or "pack"
    pack_id = f"{slug}-{uuid.uuid4().hex[:4]}"
    d = packs.pack_dir(pack_id)
    rng = random.Random(pack_id)
    assets: dict[str, Any] = {}
    skipped: list[str] = []
    for m in sorted(members, key=lambda m: m.filename.lower()):
        if m.file_size > MAX_MEMBER_BYTES:
            skipped.append(f"{m.filename}: too big")
            continue
        try:
            with zf.open(m) as fh:
                img = Image.open(io.BytesIO(fh.read()))
                img.load()
        except Exception:  # noqa: BLE001 - a broken picture is skipped, not fatal
            skipped.append(f"{m.filename}: not a readable picture")
            continue
        if max(img.size) > MAX_SIDE or min(img.size) < 8:
            skipped.append(f"{m.filename}: {img.size[0]}x{img.size[1]} px")
            continue
        name = asset_name(m.filename)
        kind = classify(img, name, px_per_square)
        if kind == "decal" and not name.startswith("decal."):
            name = f"decal.{name}"
        a = assets.setdefault(name, {"kind": kind, "what": Path(m.filename).stem, "imported": True,
                                     "size": 0.0, "turn": True, "variants": []})
        if a["kind"] != kind:  # variants disagree (one opaque, one not): keep the first kind, but never mix
            name = f"{name}_{kind}"
            a = assets.setdefault(name, {"kind": kind, "what": Path(m.filename).stem, "imported": True,
                                         "size": 0.0, "turn": True, "variants": []})
        if len(a["variants"]) >= MAX_VARIANTS:
            skipped.append(f"{m.filename}: more than {MAX_VARIANTS} variants of {name}")
            continue
        pic = img.convert("RGB" if kind == "material" else "RGBA")
        if kind != "material":
            box = pic.getbbox()  # trim the empty margin, but measure size on the whole frame (makers pad to scale)
            squares = max(pic.size) / px_per_square
            pic = pic.crop(box) if box else pic
            squares *= max(pic.size) / max(1, max(img.size))
        else:
            squares = 3.2
        k = min(1.0, KEEP_PPS / px_per_square)
        if k < 1:
            pic = pic.resize((max(1, int(pic.width * k)), max(1, int(pic.height * k))), Image.LANCZOS)
        i = len(a["variants"])
        seed = rng.randrange(1 << 31)
        folder = "materials" if kind == "material" else "objects"
        rel = f"{folder}/{name}/{i}-{seed}.png"
        thumb = f"thumbs/{name}-{i}-{seed}.webp"
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / thumb).parent.mkdir(parents=True, exist_ok=True)
        pic.save(d / rel, "PNG")
        t = pic.copy()
        t.thumbnail((256, 256))
        t.save(d / thumb, "WEBP", quality=85)
        a["variants"].append({"seed": seed, "status": "pending", "file": rel, "thumb": thumb, "source": m.filename,
                              "made_at": time.time()})
        a["size"] = round(max(a["size"], squares), 2) if kind != "material" else 3.2
        if kind == "object" and any(w in name for w in FIXED_WORDS):
            a["turn"] = False
    if not assets:
        raise ValueError("None of the pictures could be read: " + "; ".join(skipped[:5]))
    manifest = {"id": pack_id, "title": title[:60], "theme": "imported", "style": "imported",
                "px_per_square": px_per_square, "created_at": time.time(), "assets": assets,
                "skipped": skipped[:200]}
    packs.save(manifest)
    packs._art.cache_clear()
    return manifest
