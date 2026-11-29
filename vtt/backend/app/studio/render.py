"""The Studio's renderer (#77): a document into a picture, the same picture every time.

Drawn bottom to top over the ``base`` material: terrain and water splats (a material masked by shapes and painted
masks, with a soft, noise-broken edge), paths, rooms (floors, walls, doors), objects (stamps with shadows), then light.
Everything random comes from the document's seed and the item's place in it, and noise is taken in map squares, so a
preview at any size is the export, scaled.

``for_table=True`` leaves out DM-only layers and notes (the table's copy); the DM's preview has them.
"""
from __future__ import annotations

import math
import zlib
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from . import materials, stamps
from .document import Document, Path as PathItem, Room, Splat

MaskSource = Callable[[str], Image.Image | None]


def _seed(*parts) -> int:
    return zlib.crc32("|".join(map(str, parts)).encode())


def map_noise(box: tuple[int, int, int, int], pps: float, seed: int,
              octaves=((0.9, 0.6), (0.3, 0.3), (0.1, 0.1))) -> np.ndarray:
    """Smooth noise in [0, 1] over a pixel ``box`` of the map, with octave scales in squares: the same at any size."""
    x0, y0, x1, y1 = box
    xs = (np.arange(x0, x1) + 0.5) / pps
    ys = (np.arange(y0, y1) + 0.5) / pps
    total = np.zeros((y1 - y0, x1 - x0), dtype=np.float32)
    norm = 0.0
    for k, (scale, w) in enumerate(octaves):
        gx, gy = xs / scale, ys / scale
        ix, iy = np.floor(gx).astype(np.int64), np.floor(gy).astype(np.int64)
        fx, fy = (gx - ix).astype(np.float32), (gy - iy).astype(np.float32)
        fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)

        def lat(a, b, s=seed + 7919 * k):
            h = (a[None, :] * 73856093) ^ (b[:, None] * 19349663) ^ (s * 83492791 & 0x7FFFFFFF)
            h = (h ^ (h >> 13)) * 1274126177
            return ((h ^ (h >> 16)) & 0xFFFF).astype(np.float32) / 65535.0

        a, b = lat(ix, iy), lat(ix + 1, iy)
        c, d = lat(ix, iy + 1), lat(ix + 1, iy + 1)
        top = a + (b - a) * fx[None, :]
        bot = c + (d - c) * fx[None, :]
        total += w * (top + (bot - top) * fy[:, None])
        norm += w
    return total / norm


def _chaikin(pts: list[tuple[float, float]], rounds: int = 2) -> list[tuple[float, float]]:
    for _ in range(rounds):
        if len(pts) < 3:
            return pts
        out = [pts[0]]
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            out += [(0.75 * ax + 0.25 * bx, 0.75 * ay + 0.25 * by), (0.25 * ax + 0.75 * bx, 0.25 * ay + 0.75 * by)]
        out.append(pts[-1])
        pts = out
    return pts


def _stroke(d: ImageDraw.ImageDraw, pts, width: float, fill) -> None:
    """A line with round joints and caps."""
    w = max(1, int(round(width)))
    if len(pts) >= 2:
        d.line(pts, fill=fill, width=w, joint="curve")
    r = width / 2
    for x, y in (pts[0], pts[-1]) if pts else ():
        d.ellipse([x - r, y - r, x + r, y + r], fill=fill)


class Renderer:
    def __init__(self, doc: Document, *, scale: float = 1.0, data_dir: Path | None = None,
                 masks: MaskSource | None = None, for_table: bool = True):
        self.doc, self.data_dir, self.for_table = doc, data_dir, for_table
        self.pps = doc.px_per_square * scale
        self.W = max(1, int(round(doc.squares_w * self.pps)))
        self.H = max(1, int(round(doc.squares_h * self.pps)))
        self.masks = masks or (lambda _id: None)
        self._tiles: dict[str, Image.Image] = {}
        from . import packs
        self.pack = packs.art(doc.pack)  # the document's asset pack (#78): its art wins over the code-drawn art

    # -- helpers
    def px(self, p) -> tuple[float, float]:
        return p[0] * self.pps, p[1] * self.pps

    def texture(self, name: str) -> Image.Image:
        if name not in self._tiles:
            entry = self.pack.get(name)
            if entry and entry["kind"] == "material":
                from . import packs
                self._tiles[name] = packs.bombed(entry["files"], (self.W, self.H), self.pps, _seed(self.doc.seed, name),
                                                 keep_direction=name in packs.KEEP_DIRECTION)
            else:
                self._tiles[name] = materials.tiled(name, (self.W, self.H), max(1, int(round(self.pps))), self.data_dir)
        return self._tiles[name]

    def _box(self, xs, ys, pad: float) -> tuple[int, int, int, int]:
        return (max(0, int(min(xs) - pad)), max(0, int(min(ys) - pad)),
                min(self.W, int(math.ceil(max(xs) + pad))), min(self.H, int(math.ceil(max(ys) + pad))))

    def splat_alpha(self, splat: Splat, seed: int) -> tuple[np.ndarray, tuple[int, int, int, int]] | None:
        """The splat's coverage (0..1) inside its box: shapes and painted mask, softened, its edge broken by noise."""
        pad = (splat.soft + splat.edge * 0.6 + 0.3) * self.pps
        if splat.mask or not splat.shapes:
            box = (0, 0, self.W, self.H)
        else:
            xs, ys = [], []
            for s in splat.shapes:
                r = (s.r if s.kind == "circle" else s.width / 2 if s.kind == "stroke" else 0) * self.pps
                for p in s.pts:
                    x, y = self.px(p)
                    xs += [x - r, x + r]
                    ys += [y - r, y + r]
            if not xs:
                return None
            box = self._box(xs, ys, pad)
        x0, y0, x1, y1 = box
        if x1 <= x0 or y1 <= y0:
            return None
        m = Image.new("L", (x1 - x0, y1 - y0), 0)
        d = ImageDraw.Draw(m)
        for s in splat.shapes:
            v = 0 if s.erase else 255
            pts = [(x - x0, y - y0) for x, y in (self.px(p) for p in s.pts)]
            if s.kind == "poly" and len(pts) >= 3:
                d.polygon(pts, fill=v)
            elif s.kind == "circle" and pts:
                (cx, cy), r = pts[0], s.r * self.pps
                d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=v)
            elif s.kind == "rect" and len(pts) >= 2:
                (ax, ay), (bx, by) = pts[0], pts[1]
                d.rectangle([min(ax, bx), min(ay, by), max(ax, bx) - 1, max(ay, by) - 1], fill=v)
            elif s.kind == "stroke" and pts:
                _stroke(d, pts, s.width * self.pps, v)
        if splat.mask:
            painted = self.masks(splat.mask)
            if painted is not None:
                pm = painted.convert("L").resize((self.W, self.H), Image.BILINEAR).crop(box)
                m = ImageChops.lighter(m, pm)
        if splat.edge > 0:
            # a ragged edge: coverage blurred over a band as wide as the raggedness asked for, the edge pushed about
            # inside that band by noise, then sharpened back to the softness asked for
            band = max(splat.soft, 1.1 * splat.edge)  # squares
            a = np.asarray(m.filter(ImageFilter.GaussianBlur(band * self.pps / 2)), dtype=np.float32) / 255.0
            n = map_noise(box, self.pps, seed)
            n = np.clip((n - 0.5) * 2.4, -1, 1)  # the noise's full swing
            t = a + n * 0.42 * min(1.0, splat.edge * 1.4)
            w = 0.03 + 0.2 * min(1.0, splat.soft / band)
            a = np.clip((t - 0.5) / (2 * w) + 0.5, 0, 1)
            a = a * a * (3 - 2 * a)
        elif splat.soft > 0:
            a = np.asarray(m.filter(ImageFilter.GaussianBlur(splat.soft * self.pps / 2)), dtype=np.float32) / 255.0
        else:
            a = np.asarray(m, dtype=np.float32) / 255.0
        if splat.edge <= 0 and splat.soft <= 0:
            a = (a >= 0.5).astype(np.float32)
        return a * splat.opacity, box

    def paint(self, canvas: Image.Image, material: str, alpha: np.ndarray, box) -> Image.Image:
        x0, y0, x1, y1 = box
        tex = self.texture(material).crop(box)
        region = canvas.crop(box)
        mask = Image.fromarray((alpha * 255).astype(np.uint8), "L")
        canvas.paste(Image.composite(tex, region, mask), (x0, y0))
        return canvas

    # -- layers
    def terrain(self, canvas, splat: Splat, seed: int):
        got = self.splat_alpha(splat, seed)
        if got:
            self.paint(canvas, splat.material, *got)

    def water(self, canvas, splat: Splat, seed: int):
        got = self.splat_alpha(splat, seed)
        if not got:
            return
        a, box = got
        x0, y0, x1, y1 = box
        region = np.asarray(canvas.crop(box), dtype=np.float32)
        tex = np.asarray(self.texture(splat.material or "water").crop(box), dtype=np.float32)
        am = Image.fromarray((a * 255).astype(np.uint8), "L")
        inner = np.asarray(am.filter(ImageFilter.GaussianBlur(1.2 * self.pps)), dtype=np.float32) / 255.0
        near = np.asarray(am.filter(ImageFilter.GaussianBlur(0.25 * self.pps)), dtype=np.float32) / 255.0
        depth = np.clip((inner - 0.5) * 2, 0, 1)  # deeper towards the middle: darker
        water = tex * (1 - 0.35 * depth[..., None])
        foam = np.clip((1 - near) * 3, 0, 1) * a  # a pale band at the shore
        water = water * (1 - 0.45 * foam[..., None]) + np.array([214, 228, 226], np.float32) * 0.45 * foam[..., None]
        bank = np.clip(near * 1.6, 0, 1) * (1 - a) * 0.35  # wet, darker ground just outside
        land = region * (1 - bank[..., None])
        out = land * (1 - a[..., None]) + water * a[..., None]
        canvas.paste(Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGB"), (x0, y0))

    def path(self, canvas, item: PathItem, seed: int):
        from .document import Shape
        pts = _chaikin([tuple(p) for p in item.pts], 3)
        splat = Splat(material=item.material or materials.DEFAULT_FOR_PATH.get(item.style, "dirt"),
                      shapes=[Shape(kind="stroke", pts=pts, width=item.width)], soft=0.2,
                      edge=0.5 if item.style in ("road", "trail", "path") else 0.3)
        if item.style in ("river", "stream"):
            self.water(canvas, splat, seed)
        else:
            self.terrain(canvas, splat, seed)

    def room(self, canvas, room: Room, seed: int, dm: bool):
        pts = [self.px(p) for p in room.pts]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        t = room.thickness * self.pps
        box = self._box(xs, ys, t * 2 + 4)
        x0, y0, x1, y1 = box
        if x1 <= x0 or y1 <= y0:
            return
        local = [(x - x0, y - y0) for x, y in pts]
        floor = Image.new("L", (x1 - x0, y1 - y0), 0)
        ImageDraw.Draw(floor).polygon(local, fill=255)
        self.paint(canvas, room.floor, np.asarray(floor, dtype=np.float32) / 255.0, box)
        # walls: the outline, thick; doors and windows cut out of it
        wall = Image.new("L", floor.size, 0)
        wd = ImageDraw.Draw(wall)
        ring = local + [local[0]]
        wd.line(ring, fill=255, width=max(1, int(round(t))), joint="curve")
        for x, y in local:
            wd.ellipse([x - t / 2, y - t / 2, x + t / 2, y + t / 2], fill=255)
        leaves = []
        for door in room.doors:
            if door.kind == "secret" and (self.for_table or not dm):
                continue  # a secret door is just wall on the table
            seg = _nearest_segment(local, (door.at[0] * self.pps - x0, door.at[1] * self.pps - y0))
            if seg is None:
                continue
            (cx, cy), (ux, uy) = seg
            half, deep = door.width * self.pps / 2, t
            quad = [(cx - ux * half - uy * deep, cy - uy * half + ux * deep), (cx + ux * half - uy * deep, cy + uy * half + ux * deep),
                    (cx + ux * half + uy * deep, cy + uy * half - ux * deep), (cx - ux * half + uy * deep, cy - uy * half - ux * deep)]
            wd.polygon(quad, fill=0)
            leaves.append((door, (cx, cy), (ux, uy), half, t))
        wa = np.asarray(wall, dtype=np.float32) / 255.0
        self.paint(canvas, room.wall, wa, box)
        d = ImageDraw.Draw(canvas, "RGBA")
        edge = Image.fromarray((wa * 255).astype(np.uint8), "L").filter(ImageFilter.FIND_EDGES)
        ink = Image.new("RGBA", edge.size, (34, 28, 22, 0))
        ink.putalpha(edge.point(lambda v: 220 if v > 60 else 0))
        canvas.paste(ink, (x0, y0), ink)
        for door, (cx, cy), (ux, uy), half, deep in leaves:
            cx, cy = cx + x0, cy + y0
            if door.kind in ("arch",) or door.open:
                continue
            if door.kind == "window":
                q = [(cx - ux * half - uy * deep * 0.25, cy - uy * half + ux * deep * 0.25),
                     (cx + ux * half - uy * deep * 0.25, cy + uy * half + ux * deep * 0.25),
                     (cx + ux * half + uy * deep * 0.25, cy + uy * half - ux * deep * 0.25),
                     (cx - ux * half + uy * deep * 0.25, cy - uy * half - ux * deep * 0.25)]
                d.polygon(q, fill=(186, 214, 226, 255), outline=(34, 28, 22, 255))
                continue
            q = [(cx - ux * half - uy * deep * 0.3, cy - uy * half + ux * deep * 0.3),
                 (cx + ux * half - uy * deep * 0.3, cy + uy * half + ux * deep * 0.3),
                 (cx + ux * half + uy * deep * 0.3, cy + uy * half - ux * deep * 0.3),
                 (cx - ux * half + uy * deep * 0.3, cy - uy * half - ux * deep * 0.3)]
            colour = (150, 104, 60, 255) if door.kind != "secret" else (150, 104, 60, 140)
            d.polygon(q, fill=colour, outline=(34, 28, 22, 255))

    def stamp(self, canvas, item, seed: int):
        entry = self.pack.get(item.asset)
        if entry and entry["kind"] != "material":
            from . import packs
            img = packs.object_image(entry, self.pps, item.seed or seed)
        else:
            img = stamps.draw(item.asset, max(4, int(round(self.pps))), item.seed or seed)
        if item.scale != 1:
            img = img.resize((max(1, int(img.width * item.scale)), max(1, int(img.height * item.scale))), Image.LANCZOS)
        if item.flip:
            img = img.transpose(Image.FLIP_LEFT_RIGHT)
        if item.rot:
            img = img.rotate(-item.rot, resample=Image.BICUBIC, expand=True)
        if item.tint:
            tint = Image.new("RGBA", img.size, _hex(item.tint) + (255,))
            img = Image.composite(ImageChops.multiply(img, tint), img, img.getchannel("A"))
        x, y = self.px((item.x, item.y))
        if item.shadow and not (entry and entry["kind"] == "decal"):  # decals lie flat: no shadow
            sh, (ox, oy) = stamps.shadow(img, max(4, int(round(self.pps))))
            canvas.paste(sh, (int(x - img.width / 2 + ox), int(y - img.height / 2 + oy)), sh)
        canvas.paste(img, (int(x - img.width / 2), int(y - img.height / 2)), img)

    def light(self, canvas, lighting):
        amb = {"day": None, "dusk": ((255, 206, 170), 0.22), "night": ((64, 78, 128), 0.62)}
        spec = amb.get(lighting.ambient, ((*_hex(lighting.ambient),), 0.35) if lighting.ambient.startswith("#") else None)
        arr = np.asarray(canvas, dtype=np.float32)
        level = np.ones((self.H, self.W, 3), np.float32)
        if spec:
            col, strength = spec
            level = level * (1 - strength) + np.array(col, np.float32) / 255.0 * strength
        if lighting.lights:
            yy, xx = np.mgrid[0:self.H, 0:self.W].astype(np.float32)
            for li in lighting.lights:
                cx, cy = self.px((li.x, li.y))
                r = li.radius * self.pps
                fall = np.clip(1 - np.hypot(xx - cx, yy - cy) / r, 0, 1) ** 1.6 * li.intensity
                level = level + fall[..., None] * (np.array(_hex(li.colour), np.float32) / 255.0)
        out = np.clip(arr * np.clip(level, 0, 1.6), 0, 255).astype(np.uint8)
        canvas.paste(Image.fromarray(out, "RGB"))

    def note(self, canvas, note):
        d = ImageDraw.Draw(canvas, "RGBA")
        x, y = self.px((note.x, note.y))
        r = self.pps * 0.18
        d.ellipse([x - r, y - r, x + r, y + r], fill=(220, 60, 50, 230), outline=(30, 20, 20, 255))
        d.text((x + r * 1.5, y - r), note.text[:80], fill=(250, 240, 220, 255), stroke_width=2, stroke_fill=(30, 20, 20, 255))

    # -- the whole map
    def render(self) -> Image.Image:
        canvas = self.texture(self.doc.base).copy()
        for li, layer in enumerate(self.doc.layers):
            if not layer.visible or (self.for_table and (layer.dm_only or layer.kind == "notes")):
                continue
            for ii, item in enumerate(layer.items):
                seed = _seed(self.doc.seed, layer.id, ii)
                if layer.kind == "terrain":
                    self.terrain(canvas, item, seed)
                elif layer.kind == "water":
                    self.water(canvas, item, seed)
                elif layer.kind == "paths":
                    self.path(canvas, item, seed)
                elif layer.kind == "structures":
                    self.room(canvas, item, seed, dm=not self.for_table)
                elif layer.kind == "objects":
                    self.stamp(canvas, item, seed)
                elif layer.kind == "lighting":
                    self.light(canvas, item)
                elif layer.kind == "notes":
                    self.note(canvas, item)
        return canvas


def _nearest_segment(ring, p):
    """The wall segment nearest ``p``: (the point on it, its unit direction), or None for a degenerate ring."""
    best = None
    pts = list(ring) + [ring[0]]
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        dx, dy = bx - ax, by - ay
        ln = math.hypot(dx, dy)
        if ln < 1e-6:
            continue
        t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / (ln * ln)))
        q = (ax + dx * t, ay + dy * t)
        dist = math.hypot(p[0] - q[0], p[1] - q[1])
        if best is None or dist < best[0]:
            best = (dist, q, (dx / ln, dy / ln))
    return (best[1], best[2]) if best else None


def _hex(c: str) -> tuple[int, int, int]:
    c = (c or "#ffffff").lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    try:
        return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    except ValueError:
        return 255, 255, 255


def render(doc: Document, *, scale: float = 1.0, data_dir: Path | None = None, masks: MaskSource | None = None,
           for_table: bool = True) -> Image.Image:
    """The map as an RGB image: ``doc.squares_w * doc.px_per_square * scale`` px wide."""
    return Renderer(doc, scale=scale, data_dir=data_dir, masks=masks, for_table=for_table).render()
