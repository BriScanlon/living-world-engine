"""AI-made asset packs (#78): the Studio's art, painted once on the GPU and reused by every map.

A pack is a folder under ``DATA_DIR/studio/packs/<id>/`` with a ``manifest.json`` and its pictures:

* **materials**: large pictures of a ground (meadow, dirt, flagstone...). They needn't tile: the renderer blends
  patches cut from anywhere in them (:func:`bombed`), so Flux's habit of framing its pictures does no harm.
* **objects** (trees, rocks, furniture...) and **decals** (pebbles, leaves, tufts...): painted top-down on a flat key
  colour and cut out by that colour's hue (:func:`key_out`), the shadows Flux paints on the key included.

Each asset has a size in squares, whether it may be turned freely, and variants; each variant is ``pending`` until the
DM keeps or rejects it (rejected ones are never drawn; re-rolling paints a new one). Painting runs as one job on the
VTT's GPU queue, through ComfyUI and Flux; with ``STUDIO_MOCK`` it makes stand-ins from the code-drawn art, so the
whole flow works without a GPU.
"""
from __future__ import annotations

import io
import json
import math
import random
import re
import shutil
import threading
import time
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any, Awaitable, Callable

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from ..config import settings

Report = Callable[[str, float, str], Awaitable[None]]
STYLE = ("hand-painted fantasy battle map asset, highly detailed, rich texture, soft even daylight from the top left")
KEY = "a solid flat pure magenta (#ff00ff) background"
PACK_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
ASSET = re.compile(r"^[a-z0-9_.-]{1,48}$")

# --- themes: what a pack is made of ------------------------------------------------------------------------------
# materials: name -> what it looks like; objects/decals: name -> (what, size in squares, may turn freely)
THEMES: dict[str, dict[str, Any]] = {
    "temperate": {
        "title": "Temperate wilds",
        "materials": {
            "meadow": "short lush meadow grass, dense blades, clover and a few tiny white and yellow wildflowers",
            "grass": "dense green grass, individual blades, a few darker tufts",
            "dirt": "packed brown dirt with small pebbles, ruts and dry cracks",
            "mud": "wet dark brown mud with puddles and footprints",
            "forest_floor": "forest floor of fallen brown leaves, moss patches, twigs and pine needles",
            "gravel": "loose grey gravel and small stones",
            "sand": "pale sand with faint wind ripples and a few shells",
            "stone": "rough grey rocky ground with cracks and lichen",
            "flagstone": "large worn grey flagstones set in mortar",
            "cobbles": "rounded grey cobblestones set in mortar",
            "wood_planks": "worn wooden plank floor, long weathered oak boards with nails and dark gaps",
            "water": "clear water, dark teal blue, gentle ripples and faint reflections",
            "stone_wall": "rough grey fieldstone masonry, irregular stones set in mortar, a little moss",
        },
        "objects": {
            "tree.oak": ("a single large oak tree, round leafy crown", 2.6, True),
            "tree.pine": ("a single pine tree, star-shaped dark green needled crown", 2.1, True),
            "tree.birch": ("a single birch tree, light green leafy crown", 2.0, True),
            "tree.dead": ("a single dead leafless tree, bare grey branches", 2.0, True),
            "bush": ("a single round leafy green bush", 1.1, True),
            "bush.berry": ("a single bush with red berries", 1.1, True),
            "fern": ("a single fern clump", 0.8, True),
            "stump": ("a single tree stump with rings", 0.8, True),
            "log": ("a single fallen log with bark and moss", 2.0, True),
            "rock": ("a single grey boulder with moss", 1.0, True),
            "rock.small": ("a few small grey rocks", 0.6, True),
            "boulder": ("a single large mossy boulder", 1.8, True),
            "crate": ("a single square wooden crate, nailed planks", 0.9, False),
            "barrel": ("a single wooden barrel, round lid with iron hoops", 0.8, False),
            "sack": ("a single tied burlap sack", 0.7, True),
            "chest": ("a single closed wooden treasure chest with iron bands", 0.9, False),
            "table.round": ("a single round wooden tavern table", 1.4, False),
            "table.long": ("a single long wooden table", 2.8, False),
            "chair": ("a single wooden chair", 0.6, False),
            "bench": ("a single wooden bench", 1.8, False),
            "bed": ("a single wooden bed with a blanket and pillow", 1.4, False),
            "cart": ("a single wooden cart with two wheels", 2.4, False),
            "well": ("a single round stone well", 1.4, False),
            "campfire": ("a single campfire in a ring of stones, glowing embers", 1.0, True),
            "haystack": ("a single round haystack", 1.6, True),
            "statue": ("a single weathered stone statue of a hooded figure", 1.2, False),
            "gravestone": ("a single old gravestone", 0.7, False),
            "anvil": ("a single blacksmith's anvil", 0.7, False),
            "bookshelf": ("a single tall wooden bookshelf full of books", 1.8, False),
            "rug": ("a single woven red rug with a border pattern", 2.4, False),
            "firewood": ("a single neat stack of firewood logs", 1.0, False),
            "lantern": ("a single lit iron lantern", 0.5, True),
        },
        "decals": {
            "decal.pebbles": ("a small scatter of grey and brown pebbles", 0.8, True),
            "decal.leaves": ("a small scatter of fallen autumn leaves", 1.0, True),
            "decal.tufts": ("a small clump of tall green grass tufts", 0.6, True),
            "decal.reeds": ("a small clump of green reeds and cattails", 0.9, True),
            "decal.flowers": ("a small patch of wildflowers", 0.7, True),
            "decal.mushrooms": ("a small cluster of brown mushrooms", 0.5, True),
            "decal.puddle": ("a small muddy puddle", 0.9, True),
            "decal.bones": ("a few scattered old bones", 0.8, True),
            "decal.rubble": ("a small pile of broken stone rubble", 1.0, True),
            "decal.moss": ("a small patch of green moss", 0.8, True),
            "decal.twigs": ("a few scattered twigs and sticks", 0.8, True),
            "decal.blood": ("a dark red bloodstain splatter", 0.8, True),
        },
    },
}
DEFAULT_VARIANTS = {"material": 2, "object": 3, "decal": 3}

_lock = threading.RLock()


# --- the pack on disk ---------------------------------------------------------------------------------------------

def packs_dir() -> Path:
    return settings.data_dir / "studio" / "packs"


def pack_dir(pack_id: str) -> Path:
    if not PACK_ID.match(pack_id):
        raise ValueError(f"Bad pack id: {pack_id!r}")
    return packs_dir() / pack_id


def load(pack_id: str) -> dict[str, Any] | None:
    p = pack_dir(pack_id) / "manifest.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def save(manifest: dict[str, Any]) -> None:
    manifest["updated_at"] = time.time()
    d = pack_dir(manifest["id"])
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f"manifest.{uuid.uuid4().hex[:6]}.part"
    tmp.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    tmp.replace(d / "manifest.json")


def summary(manifest: dict[str, Any]) -> dict[str, Any]:
    counts = {"pending": 0, "kept": 0, "rejected": 0, "to_paint": 0}
    for a in manifest["assets"].values():
        for v in a["variants"]:
            counts["to_paint" if not v.get("file") else v["status"]] += 1
    return {k: manifest[k] for k in ("id", "title", "theme", "created_at", "updated_at")} | {"counts": counts}


def list_packs() -> list[dict[str, Any]]:
    out = []
    if packs_dir().exists():
        for d in sorted(packs_dir().iterdir()):
            m = load(d.name) if d.is_dir() and PACK_ID.match(d.name) else None
            if m:
                out.append(summary(m))
    return sorted(out, key=lambda s: -s["updated_at"])


def create(title: str, theme: str = "temperate", variants: dict[str, int] | None = None,
           only: list[str] | None = None) -> dict[str, Any]:
    """A new pack's manifest: every asset of the theme (or just ``only``), its variants waiting to be painted."""
    th = THEMES.get(theme)
    if th is None:
        raise ValueError(f"No such theme: {theme}")
    n = {**DEFAULT_VARIANTS, **(variants or {})}
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:30] or "pack"
    pack_id = f"{slug}-{uuid.uuid4().hex[:4]}"
    rng = random.Random(pack_id)
    assets: dict[str, Any] = {}
    for name, what in th["materials"].items():
        assets[name] = {"kind": "material", "what": what, "turn": True, "size": 3.2}
    for kind in ("objects", "decals"):
        for name, (what, size, turn) in th[kind].items():
            assets[name] = {"kind": kind[:-1], "what": what, "size": size, "turn": turn}
    if only:
        assets = {k: v for k, v in assets.items() if k in set(only)}
    for a in assets.values():
        a["variants"] = [{"seed": rng.randrange(1 << 31), "status": "pending", "file": None}
                         for _ in range(max(1, min(8, n[a["kind"]])))]
    m = {"id": pack_id, "title": title[:60], "theme": theme, "style": STYLE, "created_at": time.time(),
         "assets": assets}
    save(m)
    return m


def set_status(pack_id: str, name: str, index: int, status: str) -> dict[str, Any]:
    if status not in ("pending", "kept", "rejected"):
        raise ValueError(f"Bad status: {status}")
    with _lock:
        m = load(pack_id)
        if not m or name not in m["assets"] or not 0 <= index < len(m["assets"][name]["variants"]):
            raise KeyError(f"{pack_id}/{name}/{index}")
        m["assets"][name]["variants"][index]["status"] = status
        save(m)
    _art.cache_clear()
    return m


def reroll(pack_id: str, name: str, index: int) -> dict[str, Any]:
    """Throw a variant away and give it a new seed: the next paint job paints it again."""
    with _lock:
        m = load(pack_id)
        if not m or name not in m["assets"] or not 0 <= index < len(m["assets"][name]["variants"]):
            raise KeyError(f"{pack_id}/{name}/{index}")
        v = m["assets"][name]["variants"][index]
        for key in ("file", "thumb"):
            if v.get(key):
                (pack_dir(pack_id) / v[key]).unlink(missing_ok=True)
        v.update(seed=random.randrange(1 << 31), status="pending", file=None, thumb=None)
        save(m)
    _art.cache_clear()
    return m


def delete(pack_id: str) -> None:
    shutil.rmtree(pack_dir(pack_id), ignore_errors=True)
    _art.cache_clear()


def file_path(pack_id: str, rel: str) -> Path:
    """A pack's file, refusing anything outside the pack's folder."""
    base = pack_dir(pack_id).resolve()
    p = (base / rel).resolve()
    if base not in p.parents:
        raise ValueError("Outside the pack")
    return p


# --- painting -----------------------------------------------------------------------------------------------------

def prompt_for(asset: dict[str, Any]) -> str:
    if asset["kind"] == "material":
        return (f"a flat uniform surface texture filling the entire image edge to edge, {asset['what']}, like a "
                f"photograph of the ground taken straight down, no border, no frame, no vignette, no path, no objects, "
                f"{STYLE}")
    return (f"{asset['what']}, viewed from straight above, true top-down view, not isometric, not perspective, "
            f"centered, isolated on {KEY}, game asset, {STYLE}")


def flux_graph(prompt: str, size: int, seed: int) -> dict[str, Any]:
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": settings.flux_checkpoint}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["1", 1]}},
        "3": {"class_type": "FluxGuidance", "inputs": {"conditioning": ["2", 0], "guidance": 3.5}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["1", 1]}},
        "5": {"class_type": "EmptySD3LatentImage", "inputs": {"width": size, "height": size, "batch_size": 1}},
        "6": {"class_type": "KSampler", "inputs": {"model": ["1", 0], "positive": ["3", 0], "negative": ["4", 0],
                                                   "latent_image": ["5", 0], "seed": seed, "steps": 22, "cfg": 1.0,
                                                   "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}},
        "7": {"class_type": "VAEDecode", "inputs": {"samples": ["6", 0], "vae": ["1", 2]}},
        "8": {"class_type": "SaveImage", "inputs": {"images": ["7", 0], "filename_prefix": "lwe_studio"}},
    }


def _hsv(a: np.ndarray):
    r, g, b = a[..., 0] / 255, a[..., 1] / 255, a[..., 2] / 255
    mx, mn = np.maximum(np.maximum(r, g), b), np.minimum(np.minimum(r, g), b)
    d = mx - mn + 1e-9
    h = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) * 60
    return h, d / (mx + 1e-9), mx


def key_out(img: Image.Image) -> Image.Image:
    """Cut an object out of its key colour: the background's hue (sampled at the corners) at any brightness, and its
    darker purple shadows, wherever they join the border; the key's tint taken off the edge. Cropped to the object."""
    a = np.asarray(img.convert("RGB"), np.float32)
    h, s, v = _hsv(a)
    c = np.concatenate([a[:12, :12].reshape(-1, 3), a[:12, -12:].reshape(-1, 3),
                        a[-12:, :12].reshape(-1, 3), a[-12:, -12:].reshape(-1, 3)])
    ch, _, _ = _hsv(c[None])
    bh = float(np.degrees(np.angle(np.mean(np.exp(1j * np.radians(ch))))) % 360)
    dh = np.abs((h - bh + 180) % 360 - 180)
    purple = (a[..., 2] > a[..., 1] + 6) & (a[..., 0] > a[..., 1] + 6)
    bgish = ((dh < 30) & (s > 0.2)) | ((dh < 75) & (v < 0.6) & (s > 0.12) & purple)
    hh, ww = bgish.shape
    bg = np.zeros_like(bgish)
    stack = [(0, x) for x in range(ww)] + [(hh - 1, x) for x in range(ww)] + \
            [(y, 0) for y in range(hh)] + [(y, ww - 1) for y in range(hh)]
    while stack:
        y, x = stack.pop()
        if 0 <= y < hh and 0 <= x < ww and bgish[y, x] and not bg[y, x]:
            bg[y, x] = True
            stack += [(y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)]
    alpha = Image.fromarray(np.where(bg, 0, 255).astype(np.uint8)).filter(ImageFilter.MinFilter(3)) \
        .filter(ImageFilter.GaussianBlur(1.2))
    lean = np.clip(1 - dh / 45, 0, 1) * 0.5 * purple
    rgb = a * (1 - lean[..., None]) + a.mean(axis=2, keepdims=True) * lean[..., None]
    out = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).convert("RGBA")
    out.putalpha(alpha)
    box = out.getbbox()
    return out.crop(box) if box else out


def _mock_picture(name: str, asset: dict[str, Any], seed: int) -> Image.Image:
    """Stand-ins from the code-drawn art (no GPU): a material's tile, or a stamp."""
    from . import materials, stamps
    r = random.Random(seed)
    if asset["kind"] == "material":
        t = materials.tile(name if name in materials.MATERIALS else "grass").resize((1024, 1024))
        tint = Image.new("RGB", t.size, tuple(int(128 + r.uniform(-14, 14)) for _ in range(3)))
        return Image.blend(t, tint, 0.08)
    if name.startswith("tree."):
        stamp = name if name in stamps.STAMPS else "tree.oak"
    else:
        stamp = {"rock": "rock", "boulder": "rock", "crate": "crate", "chest": "crate", "barrel": "barrel",
                 "bush": "bush", "fern": "bush"}.get(name.split(".")[0], "bush" if asset["kind"] == "decal" else "crate")
    img = stamps.draw(stamp, 160, seed)
    if asset["kind"] == "decal":
        img = img.resize((max(1, img.width // 2), max(1, img.height // 2)))
    box = img.getbbox()
    return img.crop(box) if box else img


async def paint(pack_id: str, report: Report, only: list[tuple[str, int]] | None = None) -> dict[str, Any]:
    """Paint every variant that has no picture yet (or just ``only``), saving the manifest after each one so a
    stopped job loses nothing. Returns the summary."""
    from ..pipeline.comfy import ComfyClient
    m = load(pack_id)
    if not m:
        raise KeyError(pack_id)
    todo = [(n, i) for n, a in m["assets"].items() for i, v in enumerate(a["variants"]) if not v.get("file")]
    if only:
        todo = [t for t in todo if t in set(only)]
    mock = settings.studio_mock
    client = None if mock else ComfyClient(settings.comfy_image_url, settings.comfy_timeout_s)
    d = pack_dir(pack_id)
    for k, (name, i) in enumerate(todo):
        asset = m["assets"][name]
        v = asset["variants"][i]
        await report("painting", k / max(1, len(todo)), f"{name} ({i + 1}/{len(asset['variants'])}), "
                                                       f"{k + 1} of {len(todo)}" + (" [mock]" if mock else ""))
        if mock:
            pic = _mock_picture(name, asset, v["seed"])
        else:
            size = 1024 if asset["kind"] == "material" else 768
            files = await client.run(flux_graph(prompt_for(asset), size, v["seed"]), expected_s=40)
            pic = Image.open(io.BytesIO(files[0][1])).convert("RGB")
            if asset["kind"] != "material":
                pic = key_out(pic)
        folder = "materials" if asset["kind"] == "material" else "objects"
        rel = f"{folder}/{name}/{i}-{v['seed']}.png"
        thumb = f"thumbs/{name}-{i}-{v['seed']}.webp"
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / thumb).parent.mkdir(parents=True, exist_ok=True)
        pic.save(d / rel, "PNG")
        t = pic.copy()
        t.thumbnail((256, 256))
        t.save(d / thumb, "WEBP", quality=85)
        with _lock:  # the DM may be reviewing meanwhile: merge into the manifest as it is now
            cur = load(pack_id) or m
            cv = cur["assets"].get(name, {}).get("variants", [])
            if i < len(cv) and cv[i]["seed"] == v["seed"]:
                cv[i].update(file=rel, thumb=thumb, made_at=time.time(), prompt=None if mock else prompt_for(asset))
                save(cur)
            m = cur
        _art.cache_clear()
    await report("painting", 1.0, f"{len(todo)} painted")
    return summary(load(pack_id) or m)


# --- the art a renderer uses ----------------------------------------------------------------------------------------

@lru_cache(maxsize=8)
def _art(pack_id: str, stamp: float) -> dict[str, Any]:
    m = load(pack_id) or {"assets": {}}
    d = pack_dir(pack_id)
    out = {}
    for name, a in m["assets"].items():
        files = [d / v["file"] for v in a["variants"] if v.get("file") and v["status"] != "rejected"]
        if files:
            out[name] = {**{k: a[k] for k in ("kind", "size", "turn")}, "files": files}
    return out


def art(pack_id: str | None) -> dict[str, Any]:
    """What a pack can draw: name -> {kind, size, turn, files} (painted, not rejected variants)."""
    if not pack_id:
        return {}
    try:
        p = pack_dir(pack_id) / "manifest.json"
    except ValueError:
        return {}
    return _art(pack_id, p.stat().st_mtime) if p.exists() else {}


@lru_cache(maxsize=64)
def _picture(path: Path, mode: str) -> Image.Image:
    return Image.open(path).convert(mode)


def bombed(files: list[Path], size: tuple[int, int], pps: float, seed: int, keep_direction: bool = False,
           patch_squares: float = 3.2) -> Image.Image:
    """A material over ``size``: overlapping patches cut from anywhere in its pictures, turned (freely, or only by
    half-turns for boards and coursed stone), flipped and placed at random, each pulled towards the material's mean
    colour and blended with a soft, ragged edge, over a smear of that colour. No seams, no visible repeat."""
    W, H = size
    P = max(16, int(patch_squares * pps))
    r = random.Random(seed)
    srcs = [_picture(f, "RGB") for f in files]
    mean = np.mean([np.asarray(s.resize((16, 16), Image.BOX), np.float32).reshape(-1, 3).mean(0) for s in srcs], axis=0)
    out = Image.new("RGB", (W, H), tuple(int(c) for c in mean))
    smear = srcs[0].resize((8, 8), Image.BOX).resize((W, H), Image.BICUBIC).filter(ImageFilter.GaussianBlur(P * 0.3))
    out = Image.blend(out, smear, 0.6)
    pieces = []
    for _ in range(16):
        s = r.choice(srcs)
        cs = int(min(s.size) * r.uniform(0.38, 0.5))
        x, y = r.randint(0, s.width - cs), r.randint(0, s.height - cs)
        piece = np.asarray(s.crop((x, y, x + cs, y + cs)).resize((P, P), Image.LANCZOS), np.float32)
        piece = piece + (mean - piece.reshape(-1, 3).mean(0)) * 0.55  # nearer the material's own colour: no blotches
        pieces.append(Image.fromarray(np.clip(piece, 0, 255).astype(np.uint8)))
    m = Image.new("L", (P, P), 0)
    ImageDraw.Draw(m).ellipse([P * 0.06, P * 0.06, P * 0.94, P * 0.94], fill=255)
    n = P // 5 + 1  # seeded noise (PIL's effect_noise isn't: the same map must give the same picture)
    noise = Image.fromarray((np.random.default_rng(r.randrange(1 << 30)).normal(128, 90, (n, n)).clip(0, 255))
                            .astype(np.uint8)).resize((P, P), Image.BICUBIC)
    m = Image.fromarray(np.clip(np.asarray(m, np.float32) * (0.7 + np.asarray(noise, np.float32) / 380), 0, 255)
                        .astype(np.uint8)).filter(ImageFilter.GaussianBlur(P * 0.1))
    step = int(P * 0.5)
    for y in range(-P // 2, H + P // 2, step):
        for x in range(-P // 2, W + P // 2, step):
            p = r.choice(pieces)
            if keep_direction:
                p = p.rotate(r.choice([0, 180]))
                mm = m
            else:
                ang = r.uniform(0, 360)
                p = p.rotate(ang, resample=Image.BICUBIC)
                mm = m.rotate(ang, resample=Image.BICUBIC)
                if r.random() < 0.5:
                    p, mm = p.transpose(Image.FLIP_LEFT_RIGHT), mm.transpose(Image.FLIP_LEFT_RIGHT)
            jx, jy = int(x + r.uniform(-0.25, 0.25) * step), int(y + r.uniform(-0.25, 0.25) * step)
            out.paste(p, (jx, jy), mm)
    return out


def object_image(entry: dict[str, Any], pps: float, seed: int) -> Image.Image:
    """One of an object's variants at its size in squares, a little bigger or smaller each time, turned freely if it
    may be (the renderer still applies the stamp's own rotation, scale and flip)."""
    r = random.Random(seed)
    img = _picture(r.choice(entry["files"]), "RGBA")
    side = entry["size"] * pps * r.uniform(0.9, 1.1)
    k = side / max(img.size)
    out = img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.LANCZOS)
    if entry["turn"]:
        out = out.rotate(r.uniform(0, 360), resample=Image.BICUBIC, expand=True)
    return out


KEEP_DIRECTION = {"wood_planks", "stone_wall", "flagstone", "cobbles"}


def themes() -> list[dict[str, Any]]:
    return [{"id": k, "title": v["title"], "materials": len(v["materials"]), "objects": len(v["objects"]),
             "decals": len(v["decals"])} for k, v in THEMES.items()]
