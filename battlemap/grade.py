"""Finish a render as one picture: a gentle vignette, a touch of warmth and contrast."""
import sys

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter


def grade(src: str, out: str, mode: str = "day") -> Image.Image:
    im = Image.open(src).convert("RGB")
    a = np.asarray(im).astype(np.float32) / 255
    h, w = a.shape[:2]
    y, x = np.ogrid[0:h, 0:w]  # broadcast, not two full-size grids
    r = np.sqrt(((x - w / 2) / (w / 2)) ** 2 + ((y - h / 2) / (h / 2)) ** 2) / np.sqrt(2)
    a *= (1 - (0.22 if mode == "day" else 0.32) * np.clip(r - 0.35, 0, 1) ** 1.5 / 0.65 ** 1.5)[..., None]
    a[..., 0] *= 1.03 if mode == "day" else 1.0
    a[..., 2] *= 0.97 if mode == "day" else 1.02
    im = Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))
    im = ImageEnhance.Contrast(im).enhance(1.06)
    im = im.filter(ImageFilter.UnsharpMask(radius=2, percent=40, threshold=2))
    im.save(out)
    return im


if __name__ == "__main__":
    print("graded", grade(sys.argv[1], sys.argv[1].replace(".png", "_graded.png"), sys.argv[2]).size)
