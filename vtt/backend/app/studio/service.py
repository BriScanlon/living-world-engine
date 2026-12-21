"""Keeping and exporting Studio documents (#77).

Documents live in the ``studio_docs`` table; painted masks as PNGs under ``<data>/studio/<doc id>/masks``. Export
renders the table's copy (no DM-only layers or notes) at full size into the maps folder and registers it as a
library map at true scale (``pxPerSquare`` = the document's ``px_per_square``), so the table's grid lands exactly on
the painted squares. Exporting again updates the same library map.
"""
from __future__ import annotations

import io
import re
import time
import uuid
from pathlib import Path
from typing import Any

from PIL import Image

from ..config import settings
from ..db import Database
from . import materials, stamps
from .document import Document
from .render import render

MASK_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
MAX_PREVIEW = 2048


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def doc_dir(doc_id: str) -> Path:
    return settings.data_dir / "studio" / doc_id


def mask_path(doc_id: str, mask: str) -> Path:
    """``masks/<id>.png`` in a document -> its file (only plain ids: no paths out of the folder)."""
    name = mask.removeprefix("masks/").removesuffix(".png")
    if not MASK_ID.match(name):
        raise ValueError(f"Bad mask id: {mask!r}")
    return doc_dir(doc_id) / "masks" / f"{name}.png"


def _mask_source(doc_id: str):
    def load(mask: str) -> Image.Image | None:
        try:
            p = mask_path(doc_id, mask)
        except ValueError:
            return None
        return Image.open(p).convert("L") if p.exists() else None
    return load


def catalogue() -> dict[str, Any]:
    return {"materials": materials.names(), "stamps": stamps.names(),
            "layers": ["terrain", "water", "paths", "structures", "objects", "lighting", "notes"],
            "path_styles": ["road", "trail", "path", "river", "stream"],
            "door_kinds": ["door", "double", "secret", "arch", "window"], "ambient": ["day", "dusk", "night"]}


def swatch(kind: str, name: str, px: int) -> bytes:
    """A material's look over two squares, or an object's stamp, ``px`` square (WebP, objects with alpha)."""
    if kind == "material":
        if name not in materials.MATERIALS:
            raise KeyError(f"No material {name!r}")
        img = materials.tiled(name, (px, px), px // 2, settings.data_dir)
    elif kind == "object":
        if name not in stamps.STAMPS:
            raise KeyError(f"No object {name!r}")
        img = stamps.draw(name, 140, 1)
        img.thumbnail((px, px), Image.LANCZOS)
        pad = Image.new("RGBA", (px, px), (0, 0, 0, 0))
        pad.paste(img, ((px - img.width) // 2, (px - img.height) // 2), img)
        img = pad
    else:
        raise KeyError(f"No kind {kind!r}")
    buf = io.BytesIO()
    img.save(buf, "WEBP", quality=85)
    return buf.getvalue()


def save_mask(doc_id: str, mask_id: str, data: bytes) -> str:
    """Store a painted mask (any image; kept as greyscale PNG). Returns its name for the document."""
    p = mask_path(doc_id, mask_id)
    img = Image.open(io.BytesIO(data)).convert("L")
    p.parent.mkdir(parents=True, exist_ok=True)
    img.save(p, "PNG")
    return f"masks/{mask_id}.png"


def preview(doc: Document, doc_id: str, width: int = 1200, dm: bool = True) -> bytes:
    """A smaller picture of the map for the DM (WebP), DM-only layers and notes included unless ``dm`` is False."""
    full_w = doc.squares_w * doc.px_per_square
    scale = max(0.05, min(1.0, min(width, MAX_PREVIEW) / full_w))
    img = render(doc, scale=scale, data_dir=settings.data_dir, masks=_mask_source(doc_id), for_table=not dm)
    buf = io.BytesIO()
    img.save(buf, "WEBP", quality=88)
    return buf.getvalue()


def export(db: Database, doc_id: str) -> dict[str, Any]:
    """Render the table's copy at full size and register (or update) its library map at true scale. Returns the
    asset and the view it is shown with."""
    from ..pipeline.flows import register_asset
    row = db.get_studio(doc_id)
    if not row:
        raise KeyError(doc_id)
    doc = Document.model_validate(row["doc"])
    img = render(doc, data_dir=settings.data_dir, masks=_mask_source(doc_id), for_table=True)
    asset_id = row.get("asset_id") or f"studio-{doc_id}"
    stamp = int(time.time() * 1000)
    out = settings.maps_dir / f"{asset_id}-{stamp}.webp"  # a new name each time: no stale copies in browsers
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, "WEBP", quality=92, method=4)
    old = db.get_asset(asset_id)
    asset = register_asset(db, asset_id=asset_id, still=None, media_file=out, title=doc.title, source="studio",
                           description=f"Map Studio: {doc.squares_w} x {doc.squares_h} squares",
                           tags=[f"studio:{doc_id}", *doc.tags][:12])
    if old and old.get("media_path") and old["media_path"] != asset["media_path"]:
        (settings.data_dir / old["media_path"]).unlink(missing_ok=True)
    view = {"mode": "scale", "pxPerSquare": float(doc.px_per_square), "cx": 0.5, "cy": 0.5}
    db.set_view(asset_id, view)
    db.put_studio(doc_id, doc.title, row["doc"], asset_id=asset_id)
    return {"asset": asset, "view": view}
