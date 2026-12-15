"""Map furniture, as the city references carry it: a parchment title cartouche, a compass rose and a scale box; and
a small name tag on each building worth naming (the smithy, the inn), as drawn town maps name them.

    python -m battlemap.furnish <map.png> <out.png> --title "The Quayside" [--sub "By the harbour"] [--px-per-square 70]

Drawn over the finished map (rendered or painted), sized from the map's scale so it reads the same at any size.
"""
import argparse
import math

from PIL import Image, ImageDraw, ImageFilter, ImageFont



def _font(names: tuple[str, ...], size: int):
    """The first serif face found (Georgia on Windows, DejaVu Serif on Linux), else Pillow's own."""
    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


SERIF_B = ("georgiab.ttf", "DejaVuSerif-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf")
SERIF_I = ("georgiai.ttf", "DejaVuSerif-Italic.ttf", "georgia.ttf", "DejaVuSerif.ttf")
SERIF = ("georgia.ttf", "DejaVuSerif.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf")
PAPER, INK, EDGE = (232, 219, 190, 236), (52, 38, 26, 255), (120, 92, 60, 255)


def panel(img, box, radius):
    """A parchment panel with a soft drop shadow and a double ink rule."""
    x0, y0, x1, y1 = box
    sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((x0 + radius * 0.4, y0 + radius * 0.5, x1 + radius * 0.4, y1 + radius * 0.5),
                                         radius, fill=(0, 0, 0, 120))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(radius * 0.6)))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle(box, radius, fill=PAPER, outline=EDGE, width=max(2, radius // 5))
    inset = radius * 0.55
    d.rounded_rectangle((x0 + inset, y0 + inset, x1 - inset, y1 - inset), max(1, radius // 2), outline=EDGE,
                        width=max(1, radius // 10))


def compass(img, cx, cy, r):
    d = ImageDraw.Draw(img)
    panel(img, (cx - r * 1.35, cy - r * 1.35, cx + r * 1.35, cy + r * 1.35), int(r * 0.18))
    for k in range(8):  # eight points: the four long ones dark on one side
        a = math.radians(90 - k * 45)
        long = k % 2 == 0
        tip = r * (1.0 if long else 0.55)
        side = r * (0.16 if long else 0.1)
        p = (cx + tip * math.cos(a), cy - tip * math.sin(a))
        l = (cx + side * math.cos(a + math.pi / 2), cy - side * math.sin(a + math.pi / 2))
        rr = (cx + side * math.cos(a - math.pi / 2), cy - side * math.sin(a - math.pi / 2))
        d.polygon([(cx, cy), l, p], fill=INK)
        d.polygon([(cx, cy), rr, p], fill=PAPER[:3] + (255,), outline=INK)
    d.ellipse((cx - r * 0.08, cy - r * 0.08, cx + r * 0.08, cy + r * 0.08), fill=INK)
    f = _font(SERIF_B, int(r * 0.32))
    for t, (dx, dy) in (("N", (0, -1.18)), ("S", (0, 1.18)), ("E", (1.18, 0)), ("W", (-1.18, 0))):
        d.text((cx + dx * r, cy + dy * r), t, font=f, fill=INK, anchor="mm")


# what a building of each kind (prep's ``house_kinds``) is called on the map; houses, barns and stables go unnamed
NAMES = {"church": "Temple", "chapel": "Chapel", "inn": "Inn", "tavern": "Tavern", "smithy": "Smithy",
         "guildhall": "Guildhall", "warehouse": "Warehouse", "windmill": "Windmill", "watermill": "Watermill",
         "bathhouse": "Baths", "brewery": "Brewery", "granary": "Granary", "tannery": "Tannery", "pottery": "Potter",
         "playhouse": "Playhouse", "fightpit": "Fighting Pit",
         # the town's shops (the engine's atlas.buildings gives its houses the kinds on its Shops tab)
         "general": "General Store", "baker": "Baker", "butcher": "Butcher", "tailor": "Tailor",
         "livery": "Livery Stable", "armourer": "Armourer", "bowyer": "Bowyer", "apothecary": "Apothecary",
         "magic": "Curios", "bookseller": "Bookseller", "fishmonger": "Fishmonger"}


def labels(img, window: dict, px_per_square: float, margin: int = 0):
    """A parchment tag with its name on each named building whose middle is on the map. ``window`` is prep's (the
    picture rendered is its ``size`` in metres, north up, ``margin`` squares of it cut off each side since)."""
    (wm, hm), (sw, sh) = window["size"], window["squares_wh"]
    kx, ky = (sw * px_per_square) / wm, (sh * px_per_square) / hm
    cut = margin * px_per_square
    s = px_per_square
    f = _font(SERIF_B, int(s * 0.3))
    seen = []
    for rings, kind in zip(window.get("houses", []), window.get("house_kinds", [])):
        name = NAMES.get(kind)
        if not name:
            continue
        ring = rings[0]
        x = sum(p[0] for p in ring) / len(ring)
        y = sum(p[1] for p in ring) / len(ring)
        px, py = (x + wm / 2) * kx - cut, (hm / 2 - y) * ky - cut
        if not (s <= px <= img.width - s and s <= py <= img.height - s):
            continue
        if any(n == name and math.dist((px, py), q) < s * 8 for n, q in seen):  # a church's tower, nave and chancel
            continue
        seen.append((name, (px, py)))
        d = ImageDraw.Draw(img)
        w = d.textlength(name, font=f)
        box = (px - w / 2 - s * 0.22, py - s * 0.26, px + w / 2 + s * 0.22, py + s * 0.26)
        panel(img, box, int(s * 0.1))
        ImageDraw.Draw(img).text((px, py), name, font=f, fill=INK, anchor="mm")
    return img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--title", required=True)
    ap.add_argument("--sub", default="")
    ap.add_argument("--px-per-square", type=float, default=70)
    a = ap.parse_args()
    furnish(a.src, a.out, title=a.title, sub=a.sub, px_per_square=a.px_per_square)


def furnish(src: str, out: str, *, title: str, sub: str = "", px_per_square: float = 70) -> None:
    """A title cartouche (top left), a compass rose and "1 square = 5 feet" (bottom right)."""
    a = argparse.Namespace(src=src, out=out, title=title, sub=sub)
    img = Image.open(a.src).convert("RGBA")
    s = px_per_square
    d = ImageDraw.Draw(img)
    # title cartouche, top left
    ft, fs = _font(SERIF_B, int(s * 0.62)), _font(SERIF_I, int(s * 0.36))
    tw = max(d.textlength(a.title, font=ft), d.textlength(a.sub, font=fs) if a.sub else 0)
    pad = s * 0.45
    h = s * 0.62 + (s * 0.5 if a.sub else 0) + pad * 2
    box = (s * 0.5, s * 0.5, s * 0.5 + tw + pad * 2.4, s * 0.5 + h)
    panel(img, box, int(s * 0.2))
    d = ImageDraw.Draw(img)
    d.text(((box[0] + box[2]) / 2, box[1] + pad + s * 0.31), a.title, font=ft, fill=INK, anchor="mm")
    if a.sub:
        d.text(((box[0] + box[2]) / 2, box[1] + pad + s * 0.86), a.sub, font=fs, fill=INK, anchor="mm")
    # compass and scale, bottom right
    r = s * 0.9
    cx, cy = img.width - s * 0.6 - r * 1.35, img.height - s * 0.6 - r * 1.35
    compass(img, cx, cy, r)
    fsc = _font(SERIF, int(s * 0.34))
    label = "1 square = 5 feet"
    lw = ImageDraw.Draw(img).textlength(label, font=fsc)
    sb = (cx - r * 1.35 - s * 0.35 - lw - s * 0.7, cy + r * 1.35 - s * 0.95, cx - r * 1.35 - s * 0.35, cy + r * 1.35)
    panel(img, sb, int(s * 0.14))
    ImageDraw.Draw(img).text(((sb[0] + sb[2]) / 2, (sb[1] + sb[3]) / 2), label, font=fsc, fill=INK, anchor="mm")
    img.convert("RGB").save(a.out)


if __name__ == "__main__":
    main()
