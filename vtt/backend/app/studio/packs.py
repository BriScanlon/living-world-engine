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
# the colour an object is painted on, to be cut out of: magenta for plants, green for everything else (pale wood,
# linen, stone and red things came out too near magenta: beds and chairs lost pieces, a well kept a pink pool)
KEYS = {"magenta": "a solid flat pure magenta (#ff00ff) background",
        "green": "a solid flat pure chroma-key green (#00ff00) background"}
KEY = KEYS["magenta"]
PLANT_WORDS = ("tree", "bush", "fern", "grass", "tuft", "reed", "moss", "flower", "hay", "log", "stump")
TOP_DOWN = ("seen from directly overhead, orthographic top-down view with the camera pointing straight down at the "
            "ground, not isometric, not perspective, no horizon")
TRIES = 3  # pictures painted for one variant before keeping the best cut-out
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
            "statue": ("a single weathered stone statue of a hooded figure on a square plinth, only the top of "
                       "its hood, its shoulders and the plinth visible from above", 1.2, False),
            "gravestone": ("a single old stone grave slab lying flat on the ground", 0.7, False),
            "anvil": ("a single blacksmith's anvil", 0.7, False),
            "bookshelf": ("a single tall wooden bookshelf full of books", 1.8, False),
            "rug": ("a single woven red rug with a border pattern", 2.4, False),
            "firewood": ("a single neat stack of firewood logs", 1.0, False),
            "lantern": ("a single lit iron lantern", 0.5, True),
        },
        "decals": {
            "decal.pebbles": ("a small scatter of grey and brown pebbles", 0.8, True),
            "decal.leaves": ("a small scatter of fallen autumn leaves", 1.0, True),
            "decal.tufts": ("a few separate tufts of long grass blades splaying outward, sparse, see-through", 0.6, True),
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
    "camps_taverns": {
        "title": "Camps and taverns",
        "materials": {
            "tavern_floor": "worn dark tavern floorboards, wide oak planks, scuffs, spilled ale stains",
            "tavern_flagstone": "warm brown and grey tavern flagstones, worn smooth, set in dark mortar",
            "cobbled_yard": "a cobbled inn yard, rounded grey and brown cobbles with straw and mud between them",
            "trampled_earth": "trampled bare earth of a camp, boot prints, flattened grass at the edges, ash flecks",
            "straw": "loose golden straw spread over a stable floor",
            "hearth_stone": "soot-blackened hearth stone slabs with ash and embers",
        },
        "objects": {
            "tent.small": ("a single small canvas ridge tent for two, guy ropes pegged out", 2.2, True),
            "tent.large": ("a single large round canvas pavilion tent, conical roof, guy ropes", 3.6, True),
            "bedroll": ("a single rolled-out bedroll, wool blanket on a leather mat", 1.0, True),
            "spit": ("a single cooking spit over a fire, a pot hanging from a tripod", 1.2, True),
            "weapon_rack": ("a single wooden weapon rack with spears and swords", 1.4, False),
            "hitching_post": ("a single wooden hitching post with a trough", 1.6, False),
            "bar_counter": ("a single long wooden bar counter with tankards on it", 3.6, False),
            "keg": ("a single wooden ale keg lying on its side on a stand", 0.9, False),
            "hearth": ("a single stone fireplace hearth with a burning log fire", 2.2, False),
            "bench.tavern": ("a single long wooden tavern bench", 2.0, False),
            "stool": ("a single round wooden stool", 0.5, True),
            "table.tavern": ("a single square wooden tavern table with tankards and plates", 1.4, False),
            "shelf.bottles": ("a single wooden shelf of glass bottles and jars", 1.8, False),
            "crate.open": ("a single open wooden crate full of apples", 0.9, False),
            "woodpile": ("a single stack of split firewood logs", 1.4, False),
            "wagon": ("a single covered wagon with a canvas top", 3.2, False),
            "cauldron": ("a single black iron cauldron", 0.8, True),
            "chest.small": ("a single small wooden travel chest", 0.8, False),
        },
        "decals": {
            "decal.ash": ("a scatter of grey ash and charcoal", 0.9, True),
            "decal.straw": ("a few scattered wisps of straw", 0.8, True),
            "decal.spill": ("a spilled puddle of ale with a dropped tankard", 0.8, True),
            "decal.footprints": ("a few muddy boot prints", 0.9, True),
            "decal.crumbs": ("scattered bread crumbs and a gnawed bone", 0.6, True),
            "decal.coins": ("a few scattered copper and silver coins", 0.4, True),
        },
    },
    # a proud elven people's hidden citadel in volcanic peaks (Orelin's grey elves): severe cut grey stone, basalt,
    # ash, hot springs and lava light; nothing humble or cluttered
    "volcanic_citadel": {
        "title": "Volcanic elven citadel",
        "materials": {
            "cut_stone": "large precisely cut pale grey stone paving slabs, tight hairline joints, smooth and clean",
            "basalt_paving": "black hexagonal basalt paving stones, tightly fitted, faintly glossy",
            "ash": "fine grey volcanic ash ground with small pumice pebbles and faint wind streaks",
            "scoria": "rough reddish-black volcanic scoria rock, porous and jagged, with cracks",
            "obsidian": "glassy black obsidian rock floor, sharp conchoidal fractures, dark reflections",
            "lava": "glowing molten lava, bright orange and yellow cracks between dark cooling crust",
            "hot_spring": "steaming turquoise hot spring water over pale mineral terraces, white crust at the edges",
            "terrace_stone": "smooth pale grey stone terrace floor with a fine geometric elven inlay of silver lines",
            "citadel_wall": "massive pale grey ashlar masonry, huge cut blocks, perfect joints, severe and clean",
        },
        "objects": {
            "spire": ("a single slender pale grey stone elven tower, round, with a pointed silver-grey roof", 2.4, False),
            "gatehouse": ("a single severe pale grey stone gatehouse with a closed bronze gate between two towers",
                          4.0, False),
            "bridge.chasm": ("a single narrow pale stone arch bridge with slim parapets, seen straight down", 6.0, False),
            "brazier": ("a single tall bronze brazier with glowing coals", 0.8, True),
            "statue.elf": ("a single tall statue of a proud elven noble on a square plinth, only the head, shoulders "
                           "and plinth visible from above", 1.4, False),
            "obelisk": ("a single pale grey stone obelisk with carved elven runes", 1.0, False),
            "forge.lava": ("a single elven forge built over a lava vent, glowing orange, a stone anvil beside it",
                           2.2, False),
            "fountain.steam": ("a single round stone basin of steaming milky pale blue hot spring water", 2.0, False),
            "tree.mountain_pine": ("a single gnarled mountain pine tree, windswept dark needled crown", 1.8, True),
            "boulder.basalt": ("a single black basalt boulder with sharp edges", 1.2, True),
            "rock.pumice": ("a few pale grey pumice rocks", 0.7, True),
            "bench.stone": ("a single long pale stone bench with elegant carved ends", 2.0, False),
            "lantern.crystal": ("a single standing lantern holding a glowing pale blue crystal", 0.6, True),
            "banner": ("a single tall banner pole with a long grey and silver pennant lying in the wind", 1.2, True),
            "planter": ("a single square stone planter with a small silver-leaved tree", 1.2, False),
            "throne": ("a single high-backed pale stone throne inlaid with silver", 1.4, False),
        },
        "decals": {
            "decal.ash": ("a drift of fine grey volcanic ash", 1.0, True),
            "decal.steam_vent": ("a small steaming vent in cracked rock, wisps of white steam", 0.8, True),
            "decal.lava_crack": ("a thin crack in dark rock glowing orange with lava", 1.2, True),
            "decal.sulphur": ("a small yellow sulphur crust around a crack", 0.7, True),
            "decal.runes": ("a circle of faintly glowing silver elven runes inlaid in stone", 1.2, True),
            "decal.cinders": ("a scatter of black cinders and small pumice", 0.8, True),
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
            assets[name] = {"kind": kind[:-1], "what": what, "size": size, "turn": turn,
                            "key": key_for(name, {"what": what})}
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
    return reroll_many(pack_id, [(name, index)])


def reroll_many(pack_id: str, items: list[tuple[str, int]]) -> dict[str, Any]:
    with _lock:
        m = load(pack_id)
        for name, index in items:
            if not m or name not in m["assets"] or not 0 <= index < len(m["assets"][name]["variants"]):
                raise KeyError(f"{pack_id}/{name}/{index}")
        theme = THEMES.get(m.get("theme"), {})
        for name, index in items:
            a = m["assets"][name]
            current = theme.get(a["kind"] + "s", {}).get(name)  # the theme's wording may have improved since
            if current:
                a["what"] = current if isinstance(current, str) else current[0]
                if a["kind"] != "material":
                    a["key"] = key_for(name, a)
            v = a["variants"][index]
            for key in ("file", "thumb"):
                if v.get(key):
                    (pack_dir(pack_id) / v[key]).unlink(missing_ok=True)
            v.update(seed=random.randrange(1 << 31), status="pending", file=None, thumb=None, quality=None)
        save(m)
    _art.cache_clear()
    return m


def audit(pack_id: str) -> list[tuple[str, int]]:
    """Check every painted object's cut-out (``quality``), store the result, and return the ones not clean (only
    those still pending review: kept and rejected are the DM's call). Older pictures, painted before keys were chosen per asset, were magenta."""
    flagged = []
    with _lock:
        m = load(pack_id)
        if not m:
            raise KeyError(pack_id)
        for name, a in m["assets"].items():
            if a["kind"] == "material" or a.get("imported"):  # bought art has no key colour to check
                continue
            for i, v in enumerate(a["variants"]):
                if not v.get("file"):
                    continue
                if (v.get("quality") or {}).get("check") != 2:  # never checked, or by the first (looser) check
                    v["quality"] = quality(_picture(pack_dir(pack_id) / v["file"], "RGBA"), None,
                                           _KEY_RGB[v.get("key") or "magenta"])
                if not v["quality"]["ok"] and v["status"] == "pending":  # kept and rejected are the DM's call
                    flagged.append((name, i))
        save(m)
    return flagged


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

def key_for(name: str, asset: dict[str, Any]) -> str:
    """The key colour an object is painted on: magenta for plants (green would eat them), green for the rest."""
    words = f"{name} {asset.get('what', '')}".lower()
    return "magenta" if any(w in words for w in PLANT_WORDS) else "green"


def prompt_for(asset: dict[str, Any], key: str = "magenta") -> str:
    if asset["kind"] == "material":
        return (f"a flat uniform surface texture filling the entire image edge to edge, {asset['what']}, like a "
                f"photograph of the ground taken straight down, no border, no frame, no vignette, no path, no objects, "
                f"{STYLE}")
    return (f"{asset['what']}, {TOP_DOWN}, centered with space around it, isolated on {KEYS[key]}, game asset, "
            f"{STYLE}")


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


def _keyish(a: np.ndarray, key_rgb: np.ndarray) -> np.ndarray:
    """Pixels whose colour leans the same way as the key's (chroma direction), however dark."""
    kc = key_rgb - key_rgb.mean()
    pc = a - a.mean(axis=-1, keepdims=True)
    dot = (pc * kc).sum(-1)
    return (dot > 0.45 * np.linalg.norm(pc, axis=-1) * np.linalg.norm(kc) + 1e-6) & (np.linalg.norm(pc, axis=-1) > 10)


def quality(cut: Image.Image, painted_px: int | None = None, key_rgb=None) -> dict[str, Any]:
    """How clean a cut-out is: ``residue`` = share of its solid pixels still the key colour (bright and saturated),
    ``fill`` = its share of the painted picture (near 1 means the key wasn't found). ``ok`` when both are small."""
    a = np.asarray(cut.convert("RGBA"), np.float32)
    solid = a[..., 3] > 200
    n = int(solid.sum())
    if n < 50:
        return {"residue": 1.0, "fill": 0.0, "ok": False}
    rgb = a[..., :3][solid]
    key = np.asarray(key_rgb if key_rgb is not None else _KEY_RGB["magenta"], np.float32)
    kh, _, _ = _hsv(key[None, None])
    h, s, v = _hsv(rgb[None])
    dh = np.abs((h - float(kh.ravel()[0]) + 180) % 360 - 180)
    residue = float(((dh < 18) & (s > 0.45) & (v > 0.5)).mean())
    fill = n / painted_px if painted_px else None
    ok = residue < 0.012 and (fill is None or 0.004 < fill < 0.82)
    return {"residue": round(residue, 4), "fill": None if fill is None else round(fill, 4), "ok": bool(ok),
            "check": 2}


_KEY_RGB = {"magenta": (236, 70, 150), "green": (40, 220, 60)}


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
    purple = _keyish(a, c.mean(0))  # leaning the key's way (for magenta: purple): its darker shadows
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
    from ..pipeline import comfy_pool
    from ..pipeline.comfy import ComfyClient
    m = load(pack_id)
    if not m:
        raise KeyError(pack_id)
    todo = [(n, i) for n, a in m["assets"].items() for i, v in enumerate(a["variants"]) if not v.get("file")]
    if only:
        todo = [t for t in todo if t in set(only)]
    mock = settings.studio_mock
    d = pack_dir(pack_id)
    for k, (name, i) in enumerate(todo):
        asset = m["assets"][name]
        v = asset["variants"][i]
        await report("painting", k / max(1, len(todo)), f"{name} ({i + 1}/{len(asset['variants'])}), "
                                                       f"{k + 1} of {len(todo)}" + (" [mock]" if mock else ""))
        key = asset.get("key") or key_for(name, asset)
        seed, q = v["seed"], None
        if mock:
            pic = _mock_picture(name, asset, seed)
        else:
            size = 1024 if asset["kind"] == "material" else 768
            # each picture to the least busy ComfyUI that has the checkpoint (helper machines' too, #143)
            client = ComfyClient(await comfy_pool.pick(settings.comfy_image_url, flux_graph("", size, 0)),
                                 settings.comfy_timeout_s)
            best = None
            for attempt in range(1 if asset["kind"] == "material" else TRIES):
                s_try = v["seed"] if attempt == 0 else (v["seed"] * 1103515245 + 12345 * attempt) % (1 << 31)
                files = await client.run(flux_graph(prompt_for(asset, key), size, s_try), expected_s=40)
                raw = Image.open(io.BytesIO(files[0][1])).convert("RGB")
                if asset["kind"] == "material":
                    best = (raw, s_try, None)
                    break
                cut = key_out(raw)
                # measured against the key's true colour: Flux's background is sometimes off-tint (rose, peach),
                # and measuring against that let pink patches through
                qq = quality(cut, size * size, _KEY_RGB[key])
                if best is None or (qq["ok"], -qq["residue"]) > (best[2]["ok"], -best[2]["residue"]):
                    best = (cut, s_try, qq)
                if qq["ok"]:
                    break
                await report("painting", k / max(1, len(todo)), f"{name}: cut-out not clean "
                             f"({qq['residue']:.1%} key left), painting another")
            pic, seed, q = best
        folder = "materials" if asset["kind"] == "material" else "objects"
        rel = f"{folder}/{name}/{i}-{seed}.png"
        thumb = f"thumbs/{name}-{i}-{seed}.webp"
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
                cv[i].update(seed=seed, file=rel, thumb=thumb, made_at=time.time(), key=key, quality=q,
                             prompt=None if mock else prompt_for(asset, key))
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


def art_many(pack_ids: str | list[str] | None) -> dict[str, Any]:
    """What several packs can draw together: the first pack that has an asset wins."""
    out: dict[str, Any] = {}
    for pid in ([pack_ids] if isinstance(pack_ids, str) else pack_ids or []):
        for name, entry in art(pid).items():
            out.setdefault(name, entry)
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
    """A material over ``size`` by texture bombing: patches cut from anywhere in its pictures, turned (freely, or only
    by half-turns for boards and coursed stone), flipped and placed at random. Only each patch's *detail* (the
    picture less its blurred self) is blended, with a variance-preserving weighting so detail stays crisp where
    patches overlap; the broad colour is the material's own, varied gently over the map by noise in squares. So
    there is no seam, no blotch where a darker patch lands, and no visible repeat."""
    W, H = size
    P = max(16, int(patch_squares * pps))
    r = random.Random(seed)
    srcs = [_picture(f, "RGB") for f in files]
    means = np.array([np.asarray(s.resize((32, 32), Image.BOX), np.float32).reshape(-1, 3).mean(0) for s in srcs])
    mean = means.mean(0)
    blur = max(2.0, P * 0.12)
    pieces = []
    for _ in range(18):
        s = r.choice(srcs)
        cs = int(min(s.size) * r.uniform(0.38, 0.5))
        x, y = r.randint(0, s.width - cs), r.randint(0, s.height - cs)
        piece = s.crop((x, y, x + cs, y + cs)).resize((P, P), Image.LANCZOS)
        pieces.append((piece, piece.filter(ImageFilter.GaussianBlur(blur))))
    yy, xx = (np.mgrid[0:P, 0:P].astype(np.float32) - (P - 1) / 2) / (P / 2)
    rr = np.hypot(xx, yy)
    n = P // 6 + 1  # seeded noise (PIL's effect_noise isn't: the same map must give the same picture)
    wob = np.asarray(Image.fromarray((np.random.default_rng(r.randrange(1 << 30)).normal(128, 70, (n, n))
                                      .clip(0, 255)).astype(np.uint8)).resize((P, P), Image.BICUBIC), np.float32)
    w0 = np.clip(1 - rr * (0.95 + (wob - 128) / 900), 0, 1) ** 1.5
    wimg = Image.fromarray((w0 * 255).astype(np.uint8))
    acc = np.zeros((H, W, 3), np.float32)  # sum of w * detail
    wsum = np.zeros((H, W), np.float32)
    w2sum = np.zeros((H, W), np.float32)
    step = max(4, int(P * 0.38))
    for y in range(-P // 2, H + P // 2, step):
        for x in range(-P // 2, W + P // 2, step):
            piece, low = r.choice(pieces)
            if keep_direction:
                ang = r.choice([0, 180])
                ww = wimg.rotate(ang)
            else:
                ang = r.uniform(0, 360)
                ww = wimg.rotate(ang, resample=Image.BILINEAR)
            p, lo = piece.rotate(ang, resample=Image.BICUBIC), low.rotate(ang, resample=Image.BICUBIC)
            if not keep_direction and r.random() < 0.5:
                p, lo, ww = (im.transpose(Image.FLIP_LEFT_RIGHT) for im in (p, lo, ww))
            jx = int(x + r.uniform(-0.3, 0.3) * step)
            jy = int(y + r.uniform(-0.3, 0.3) * step)
            ax0, ay0, ax1, ay1 = max(0, jx), max(0, jy), min(W, jx + P), min(H, jy + P)
            if ax1 <= ax0 or ay1 <= ay0:
                continue
            sl = (slice(ay0 - jy, ay1 - jy), slice(ax0 - jx, ax1 - jx))
            detail = np.asarray(p, np.float32)[sl] - np.asarray(lo, np.float32)[sl]
            w = np.asarray(ww, np.float32)[sl] / 255.0
            acc[ay0:ay1, ax0:ax1] += detail * w[..., None]
            wsum[ay0:ay1, ax0:ax1] += w
            w2sum[ay0:ay1, ax0:ax1] += w * w
    detail = acc / np.sqrt(np.maximum(w2sum, 1e-4))[..., None]  # variance-preserving: overlaps stay crisp
    from .render import map_noise
    broad = map_noise((0, 0, W, H), pps, seed ^ 0x5EED, octaves=((5.0, 0.6), (1.8, 0.4)))
    # the broad colour wanders between the pictures' own colours, and a little lighter and darker
    k = len(means)
    base = means[0][None, None] * (1 - broad[..., None]) + means[-1][None, None] * broad[..., None] if k > 1 \
        else np.broadcast_to(mean, (H, W, 3))
    base = base * (0.93 + 0.14 * map_noise((0, 0, W, H), pps, seed ^ 0xB12, octaves=((3.0, 0.7), (1.0, 0.3))))[..., None]
    covered = np.clip(wsum * 4, 0, 1)[..., None]
    return Image.fromarray(np.clip(base + detail * covered, 0, 255).astype(np.uint8))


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
