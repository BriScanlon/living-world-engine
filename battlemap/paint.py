"""Painted finish: repaint a rendered battle map in the illustrated style, tile by tile, keeping its layout.

    python -m battlemap.paint <render.png> <out.png> [--window window.json] [--denoise 0.8] [--crop x,y,w,h]

Each tile goes through ComfyUI (``COMFY_URL``, default http://127.0.0.1:8188; models in README): DreamShaper XL Lightning + the D&D battle-map LoRA, with the tile
itself as the ControlNet-tile guide and as the starting latent (img2img at ``--denoise``), so walls, piers, roads and
the grid's squares stay where the render put them while the surface becomes painted. Tiles overlap and are blended
with feathered masks, so no seams show.

Given ``context`` (pixels already painted by the maps next door, laid into this picture's frame, and where they are),
the painter starts from those pixels where it has them, so what it paints carries on from them; then keeps them where
they are, fading over a square or two into its own paint, so the maps meet without a seam.
"""
import argparse
import io
import json
import os
import time
import uuid
from pathlib import Path

import httpx
import numpy as np
from PIL import Image, ImageFilter

try:
    from . import condition
except ImportError:  # run as a script
    import condition

COMFY = os.environ.get("COMFY_URL", "http://127.0.0.1:8188").rstrip("/")
POSITIVE = ("dnd battle map, top down view, 2d, hand painted fantasy tabletop battlemap, highly detailed illustration, "
            "rich textures, cobblestones, wooden planks, clay roof tiles, soft shadows, vibrant colours, "
            "by Forgotten Adventures, Afternoon Maps")
# what the ground is made of differs by settlement: a village prompted with "cobblestones" paves its grass and turns its
# trees to boulders
VILLAGE = ("dnd battle map, top down view, 2d, hand painted fantasy tabletop battlemap, highly detailed illustration, "
           "lush grass meadow, packed dirt lanes, leafy green tree canopies seen from above, bushes, thatched and shingle "
           "roofs, soft shadows, vibrant colours, by Forgotten Adventures, Afternoon Maps")
WATER = ("dnd battle map, top down view, 2d, hand painted calm sea water, gentle ripples and soft wave lines, "
         "deep teal water with lighter shallows, painterly brush strokes, fantasy tabletop battlemap")
# what a stronghold or a house of show is, said so the painter keeps its stone, timber and bare earth
STRONGHOLD_SAY = {
    "watchtower": "round grey stone watchtower, crenellated stone top with flagstones, iron beacon basket of glowing "
                  "coals, trodden bare earth round its foot",
    "keep": "grey stone castle, square stone keep with grey lead roofs, crenellated grey stone curtain wall and round "
            "stone towers, flagstone wall walk, bare packed earth courtyard, slate roofed hall",
    "fort": "wooden palisade of sharpened log stakes, timber watch towers with plank platforms, muddy ditch, bare "
            "trodden earth yard, thatched timber longhouse, fire pit",
}
SHOW_SAY = {
    "playhouse": "open-air wooden playhouse, ring of thatched galleries round an open earth yard, timber stage "
                 "with a canopy on two painted pillars",
    "fightpit": "fighting pit, ring of thatched galleries, tiered wooden benches round a sanded arena with dark "
                "bloodstains, timber barrier",
}
NEGATIVE = ("photo, photograph, 3d render, cgi, blurry, isometric, perspective, people, text, watermark, signature, "
            "grid lines, frame, border, lowres, jpeg artifacts")


def graph(image_name: str, seed: int, denoise: float, cn: float, lora: float, w: int, h: int, negative: str = NEGATIVE,
          positive: str = POSITIVE) -> dict:
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "DreamShaperXL_Lightning.safetensors"}},
        "2": {"class_type": "LoraLoader", "inputs": {"model": ["1", 0], "clip": ["1", 1],
                                                     "lora_name": "dnd_battlemap_sdxl.safetensors",
                                                     "strength_model": lora, "strength_clip": lora}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 1], "text": positive}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 1], "text": negative}},
        "5": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "6": {"class_type": "VAELoader", "inputs": {"vae_name": "sdxl_vae_fp16_fix.safetensors"}},
        "7": {"class_type": "VAEEncode", "inputs": {"pixels": ["5", 0], "vae": ["6", 0]}},
        "8": {"class_type": "ControlNetLoader", "inputs": {"control_net_name": "xinsir_tile_sdxl.safetensors"}},
        "9": {"class_type": "ControlNetApplyAdvanced", "inputs": {"positive": ["3", 0], "negative": ["4", 0],
                                                                   "control_net": ["8", 0], "image": ["5", 0],
                                                                   "strength": cn, "start_percent": 0.0,
                                                                   "end_percent": 1.0, "vae": ["6", 0]}},
        "10": {"class_type": "KSampler", "inputs": {"model": ["2", 0], "positive": ["9", 0], "negative": ["9", 1],
                                                    "latent_image": ["7", 0], "seed": seed, "steps": 8, "cfg": 2.0,
                                                    "sampler_name": "dpmpp_sde", "scheduler": "karras",
                                                    "denoise": denoise}},
        "11": {"class_type": "VAEDecode", "inputs": {"samples": ["10", 0], "vae": ["6", 0]}},
        "12": {"class_type": "SaveImage", "inputs": {"images": ["11", 0], "filename_prefix": "bm_paint"}},
    }


def paint_tile(cli: httpx.Client, tile: Image.Image, seed: int, a) -> Image.Image:
    buf = io.BytesIO()
    tile.save(buf, "PNG")
    name = f"bm_{uuid.uuid4().hex}.png"
    cli.post(f"{COMFY}/upload/image", files={"image": (name, buf.getvalue(), "image/png")},
             data={"overwrite": "true"}).raise_for_status()
    pid = cli.post(f"{COMFY}/prompt", json={"prompt": graph(name, seed, a.denoise, a.cn, a.lora, *tile.size, positive=getattr(a, "prompt", POSITIVE),
                                                      negative=getattr(a, "negative", NEGATIVE))}
                   ).json()["prompt_id"]
    while True:
        time.sleep(1.0)
        h = cli.get(f"{COMFY}/history/{pid}").json()
        if pid in h:
            st = h[pid].get("status", {})
            if st.get("status_str") == "error":
                raise RuntimeError(json.dumps(st)[:800])
            out = next(iter(h[pid]["outputs"].values()))["images"][0]
            r = cli.get(f"{COMFY}/view", params={"filename": out["filename"], "subfolder": out["subfolder"],
                                                 "type": out["type"]})
            return Image.open(io.BytesIO(r.content)).convert("RGB").resize(tile.size, Image.LANCZOS)


def feather(w: int, h: int, ov: int) -> np.ndarray:
    ramp = lambda n: np.clip(np.minimum(np.arange(n) + 1, np.arange(n)[::-1] + 1) / max(ov, 1), 0, 1)  # noqa: E731
    return np.outer(ramp(h), ramp(w))[..., None]


def keep(mask: np.ndarray, ramp: int) -> np.ndarray:
    """How much of the neighbours' paint to keep at each pixel: all of it well inside where they have it, fading to
    none over ``ramp`` pixels towards where they don't (the frame's own edge doesn't count as an edge)."""
    k = 8  # worked on an eighth-size mask: fast, and it is blurred anyway
    h, w = mask.shape
    small = np.asarray(Image.fromarray((mask * 255).astype(np.uint8)).resize((max(1, w // k), max(1, h // k)),
                                                                             Image.BILINEAR)) > 127
    steps = max(1, ramp // k)
    pad = np.pad(small, steps + 1, mode="edge")
    cur = Image.fromarray(pad.astype(np.uint8) * 255)
    acc = np.zeros(pad.shape)
    for _ in range(steps):
        cur = cur.filter(ImageFilter.MinFilter(3))
        acc += np.asarray(cur) / 255
    ramp_small = (acc / steps)[steps + 1:-(steps + 1), steps + 1:-(steps + 1)]
    full = np.asarray(Image.fromarray((ramp_small * 255).astype(np.uint8)).resize((w, h), Image.BILINEAR)) / 255
    return np.clip(full, 0, 1) * mask


def by_house(F: np.ndarray, mask: np.ndarray, wj: dict) -> np.ndarray:
    """The keep mask house by house, so a roof is never half one painting and half another (the painter may make
    the same roof thatch in one map and shingle in the next): a house the neighbours painted whole is kept whole
    from them; one they painted only part of (out past their own map's edge, where nobody sees theirs) is ours."""
    from PIL import ImageDraw
    h, w = mask.shape
    px_m = w / wj["size"][0]  # pixels a metre
    whole = Image.new("L", (w, h), 0)
    part = Image.new("L", (w, h), 0)
    for r in wj.get("houses", []):
        pts = [(w / 2 + x * px_m, h / 2 - y * px_m) for x, y in r[0]]
        one = Image.new("L", (w, h), 0)
        ImageDraw.Draw(one).polygon(pts, fill=255)
        inside = np.asarray(one) > 0
        if not inside.any():
            continue
        cover = mask[inside].mean()
        if cover >= 0.98:
            ImageDraw.Draw(whole).polygon(pts, fill=255, outline=255, width=3)
        elif cover > 0:
            ImageDraw.Draw(part).polygon(pts, fill=255, outline=255, width=3)
    F = np.where(np.asarray(whole) > 0, mask, F)
    return np.where(np.asarray(part) > 0, 0.0, F)


def paint(src: str, out: str, *, window: str | None = None, comfy_url: str | None = None, progress=None,
          context=None) -> None:
    """Paint ``src`` into ``out`` at the defaults; ``progress(done, total)`` after each tile. ``context``: (pixels,
    mask) from the maps next door, in this picture's frame (pixels HxWx3, mask HxW, 1 where they have paint)."""
    global COMFY
    if comfy_url:
        COMFY = comfy_url.rstrip("/")
    a = _parser().parse_args([src, out] + (["--window", window] if window else []))
    a.progress = progress
    a.context = context
    run(a)


def reachable(comfy_url: str | None = None) -> bool:
    """Is ComfyUI answering (and so worth painting with)?"""
    try:
        return httpx.get(f"{(comfy_url or COMFY).rstrip('/')}/system_stats", timeout=5).status_code == 200
    except httpx.HTTPError:
        return False


def main():
    run(_parser().parse_args())


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--denoise", type=float, default=0.8)
    ap.add_argument("--cn", type=float, default=0.45)
    ap.add_argument("--lora", type=float, default=1.0)
    ap.add_argument("--tile", type=int, default=1024)
    ap.add_argument("--overlap", type=int, default=128)
    ap.add_argument("--crop")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--water-denoise", type=float, default=0.55,
                    help="water (found by its teal colour) is painted again this gently and blended in; 0 = off")
    ap.add_argument("--window", help="the window JSON the render came from: the prompt says what's on it")
    ap.add_argument("--extra", default="", help="more prompt, e.g. what's on this map")
    ap.add_argument("--kind", choices=("town", "village"), default="town", help="picks the prompt")
    return ap


def run(a) -> None:
    ap_extra = a.extra
    if a.window:  # say what's on this map, from the window's own layers, so the painter keeps it (not turns
        # striped awnings into planks or battlements into crates)
        wj = json.loads(Path(a.window).read_text())
        a.kind = wj.get("kind", a.kind)
        bits = [ap_extra] if ap_extra else []
        nots = []  # what the painter tends to make of these things: said in the negative too
        if wj.get("squares"):
            bits.append("busy market square, market stalls with colourful striped red white blue and green cloth "
                        "awnings, canvas tents, crates of produce")
        if wj.get("walls"):
            bits.append("town wall with grey stone crenellated battlements, round stone towers, flagstone wall walk, "
                        "stone gatehouse")
            nots.append("wooden crates, wooden blocks, brown battlements")
        if wj.get("piers"):
            bits.append("timber piers on posts, moored wooden ships")
        if wj.get("house_kinds") and any(k in ("church", "chapel") for k in wj["house_kinds"]):
            bits.append("stone church with clean blue-grey slate roof, churchyard with headstones")
            nots.append("ivy on roof, moss covered roof, green roof")
        held = {s.get("kind") for s in wj.get("strongholds") or []}
        for kind, say in STRONGHOLD_SAY.items():
            if kind in held:
                bits.append(say)
        if held:  # in open country the meadow prompt grasses over stone, earth and roofs alike
            nots.append("grass on roofs, grass on stone, moss covered stone, green roof, grassy courtyard, "
                        "green battlements")
        shows = {k for k in wj.get("house_kinds") or [] if k in SHOW_SAY}
        for kind in sorted(shows):
            bits.append(SHOW_SAY[kind])
        if shows:  # its galleries' shadow, and its dark yard, are painted as a pool otherwise
            nots.append("water, pool, pond, puddle")
        if wj.get("fields"):
            bits.append("ploughed fields, hedgerows")
        # what the houses are built of here, by whom, and who can afford what
        built = condition.buildings(wj.get("climate"), wj.get("people"), wj.get("culture"))
        if built["say"]:
            bits.append(built["say"])
        if condition.DISTRICTS.get(wj.get("district") or "", {}).get("say"):
            bits.append(condition.DISTRICTS[wj["district"]]["say"])
        if built.get("avoid"):
            nots.append(built["avoid"])
        cond = condition.get(wj.get("condition"), wj.get("climate"))  # how well kept, and what neglect looks like there
        if cond["say"]:
            bits.append(cond["say"])
        if cond["avoid"]:
            nots.append(cond["avoid"])
        ap_extra = ", ".join(bits)
        a.negative = ", ".join([NEGATIVE] + nots)
    a.prompt = (VILLAGE if a.kind == "village" else POSITIVE) + (", " + ap_extra if ap_extra else "")
    im = Image.open(a.src).convert("RGB")
    if a.crop:
        x, y, w, h = map(int, a.crop.split(","))
        im = im.crop((x, y, x + w, y + h))
    W, H = im.size
    T, ov = min(a.tile, W, H), a.overlap
    step = T - ov
    xs = list(range(0, max(W - T, 0) + 1, step)) or [0]
    ys = list(range(0, max(H - T, 0) + 1, step)) or [0]
    if xs[-1] + T < W:
        xs.append(W - T)
    if ys[-1] + T < H:
        ys.append(H - T)
    out = paint_all(im, xs, ys, T, ov, a, a.denoise, a.cn)
    if a.water_denoise:
        src = np.asarray(im).astype(float)
        r, g, b = src[..., 0], src[..., 1], src[..., 2]
        water = ((b > r * 1.25) & (g > r * 1.15)).astype(np.uint8) * 255  # teal: the only water-coloured thing
        # only broad water: a min filter wipes out thin teal things (a blue-striped stall) before the blur
        mask = np.asarray(Image.fromarray(water).filter(ImageFilter.MinFilter(15)).filter(ImageFilter.GaussianBlur(6))).astype(float)[..., None] / 255
        if mask.mean() >= 0.01:  # water worth a second pass
            gentle = paint_all(im, xs, ys, T, ov, argparse.Namespace(**{**vars(a), "prompt": WATER}), a.water_denoise,
                               0.6)
            out = out * (1 - mask) + gentle * mask
    ctx = getattr(a, "context", None)
    if ctx is not None:
        out = join_neighbours(out, ctx, a)
    Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)).save(a.out)
    print("painted", a.out)


def join_neighbours(out: np.ndarray, ctx, a) -> np.ndarray:
    """Our paint joined to the neighbours' where they have painted (``ctx`` = their pixels and where they have
    some). Theirs is kept well inside; across the ``RAMP`` band the two are joined band by band (``blend``): colour
    and tone fade over the whole band, fine detail switches along one wavy line through it, so palettes meet gently
    and the grass stays sharp. Ours is painted from the render alone. Earlier ways each showed: their paint laid into
    the render before painting left an edge the painter drew as a path; fading one painting into the other left a
    hazy strip; painting that strip again kept the haze, or lined the join with stones."""
    K, M = ctx
    hold = keep(M, ramp=int(getattr(a, "ramp", RAMP)))
    if a.window:
        hold = by_house(hold, M, json.loads(Path(a.window).read_text()))
    if not hold.any():
        return out
    theirs = K * M[..., None] + out * (1 - M[..., None])  # past their edge, ours: no black for the blur to pull in
    h, w = hold.shape
    wobble = (_noise(h, w, WOBBLE_PX, getattr(a, "seed", 0)) - 0.5) * WOBBLE
    line = np.where(hold >= 0.98, 1.0, np.where(hold <= 0.02, 0.0, (hold + wobble > 0.5).astype(float)))
    return blend(out, theirs, line, coarse=hold)


def _noise(h: int, w: int, cell: int, seed: int) -> np.ndarray:
    """Smooth value noise in 0..1 with features about ``cell`` pixels across."""
    rng = np.random.default_rng(seed + 7919)
    small = rng.random((max(2, h // cell + 2), max(2, w // cell + 2)))
    im = Image.fromarray((small * 255).astype(np.uint8)).resize(((w // cell + 2) * cell, (h // cell + 2) * cell),
                                                                Image.BICUBIC)
    return np.asarray(im).astype(float)[:h, :w] / 255


def _down(x: np.ndarray) -> np.ndarray:
    """Half size, after the pyramid's 5-tap binomial blur."""
    return _blur(x)[::2, ::2]


def _blur(x: np.ndarray) -> np.ndarray:
    k = np.array([1, 4, 6, 4, 1], np.float32) / 16
    for axis in (0, 1):
        pad = [(2, 2) if i == axis else (0, 0) for i in range(x.ndim)]
        p = np.pad(x, pad, mode="edge")
        n = x.shape[axis]
        x = sum(k[i] * np.take(p, range(i, i + n), axis=axis) for i in range(5))
    return x


def _resize(x: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    chans = [x] if x.ndim == 2 else [x[..., c] for c in range(x.shape[2])]
    outs = [np.asarray(Image.fromarray(c.astype(np.float32), mode="F").resize(size, Image.BILINEAR)) for c in chans]
    return outs[0] if x.ndim == 2 else np.stack(outs, -1)


def blend(ours: np.ndarray, theirs: np.ndarray, line: np.ndarray, coarse: np.ndarray, levels: int = 6) -> np.ndarray:
    """``ours`` and ``theirs`` (HxWx3) joined band by band (a Laplacian pyramid): fine detail switches along ``line``
    (1 = theirs) with the mask blurred to each level's scale, so it is sharp but not cut; the coarsest level (colour
    and tone) follows ``coarse``, a wide fade."""
    def pyramid(x):
        g = [x]
        for _ in range(levels):
            g.append(_down(g[-1]))
        lap = [g[i] - _resize(g[i + 1], (g[i].shape[1], g[i].shape[0])) for i in range(levels)]
        return lap + [g[-1]]
    A, Bp = pyramid(ours.astype(np.float32)), pyramid(theirs.astype(np.float32))
    m = [line.astype(np.float32)]
    for _ in range(levels):
        m.append(_down(m[-1]))
    cs = coarse.astype(np.float32)
    for _ in range(levels):
        cs = _down(cs)
    m[-1] = cs
    res = A[-1] * (1 - m[-1][..., None]) + Bp[-1] * m[-1][..., None]
    for i in range(levels - 1, -1, -1):
        res = _resize(res, (A[i].shape[1], A[i].shape[0]))
        res = res + A[i] * (1 - m[i][..., None]) + Bp[i] * m[i][..., None]
    return res


RAMP = 210  # px (three squares): how wide the band where the neighbours' paint and ours are joined
WOBBLE = 0.8  # how far the join line wanders across that band (in its 0..1 fade), so it is never a straight line
WOBBLE_PX = 90  # and over what distance


def paint_all(im, xs, ys, T, ov, a, denoise, cn):
    """Every tile painted at one strength, blended with feathered overlaps."""
    W, H = im.size
    a = argparse.Namespace(**{**vars(a), "denoise": denoise, "cn": cn})
    acc = np.zeros((H, W, 3))
    wts = np.zeros((H, W, 1))
    t0 = time.time()
    with httpx.Client(timeout=900) as cli:
        for j, y in enumerate(ys):
            for i, x in enumerate(xs):
                tile = im.crop((x, y, x + T, y + T))
                p = np.asarray(paint_tile(cli, tile, a.seed + j * 97 + i, a)).astype(float)
                f = feather(T, T, ov)
                acc[y:y + T, x:x + T] += p * f
                wts[y:y + T, x:x + T] += f
                print(f"tile {j * len(xs) + i + 1}/{len(xs) * len(ys)} at {x},{y} ({time.time() - t0:.0f}s)", flush=True)
                if getattr(a, "progress", None):
                    a.progress(j * len(xs) + i + 1, len(xs) * len(ys))
    print(f"pass at {denoise}: {time.time() - t0:.0f}s")
    return acc / np.maximum(wts, 1e-6)


if __name__ == "__main__":
    main()
