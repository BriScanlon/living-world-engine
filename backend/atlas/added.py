"""Settlements and strongholds the DM added on the map, for the parchment drawing.

The parchment tiles are drawn in worker processes from the atlas's files (no graph store), and they draw towns from
the import's ``burgs`` layer. A town, village or castle the DM adds ("Add a place here") is only a Location doc, so
:func:`sync` writes the ones not in that layer to ``<atlas>/added.geojson`` (as canon has them today) and drops the
cached tiles round any that came, went or moved, so they are drawn again with it.

It works the other way too: an imported town that canon has ended (destroyed, vanished) or made something other than
a settlement or stronghold (a landmark the map's picture drew as a town) goes into the file marked ``gone``, and
the parchment leaves it out.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from graph.store import GraphStore
from graph.world import WorldView

log = logging.getLogger(__name__)

FILE = "added.geojson"
DRAWN = ("hamlet", "village", "town", "city", "capital", "castle", "keep", "fort", "tower", "watchtower")
SAME_DEG = 0.005   # this near an imported town's point it is that town's symbol (~500 m)
REDRAW_DEG = 0.05  # tiles this far round a change are drawn again (a symbol and its name reach past its point)


def features(w: WorldView, folder: Path) -> list[dict[str, Any]]:
    """The settlements and strongholds with a spot of their own that the import's ``burgs`` layer doesn't draw."""
    burgs = folder / "burgs.geojson"
    feats = json.loads(burgs.read_text(encoding="utf-8"))["features"] if burgs.exists() else []
    known = {f["properties"].get("uid") for f in feats}
    spots = [f["geometry"]["coordinates"] for f in feats]
    out = []
    for loc in w.of_type("Location"):
        kind = loc.get("location_type")
        if kind not in DRAWN or loc.get("lon") is None or loc.get("parent") or loc.get("uid") in known:
            continue
        if any(abs(x - loc["lon"]) < SAME_DEG and abs(y - loc["lat"]) < SAME_DEG for x, y in spots):
            continue  # stands where the import already draws a town (the demo's town took a town's place)
        out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [loc["lon"], loc["lat"]]},
                    "properties": {"uid": loc.get("uid"), "name": loc["name"], "kind": kind,
                                   "capital": kind == "capital", "port": "port" in (loc.get("tags") or [])}})
    return sorted(out, key=lambda f: f["properties"]["uid"] or "") + gone(w, feats)


def gone(w: WorldView, burgs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The import's towns canon no longer has as a settlement or stronghold: their Location (same uid) is ended, or
    is now a kind :data:`DRAWN` doesn't hold. A town with no Location of its own is left alone."""
    out = []
    for f in burgs:
        uid = f["properties"].get("uid")
        doc_id = f"Location/{uid}"
        if not uid or doc_id not in w.all:
            continue
        loc = w.docs.get(doc_id)
        if loc is not None and (loc.get("location_type") or "town") in DRAWN:
            continue
        out.append({"type": "Feature", "geometry": f["geometry"],
                    "properties": {"uid": uid, "name": f["properties"].get("name") or "", "gone": True}})
    return sorted(out, key=lambda f: f["properties"]["uid"])


def sync(store: GraphStore) -> int:
    """Write ``added.geojson`` for the world's atlas from canon and redraw the tiles round what changed. Returns how
    many places it holds now (the DM's own and the import's gone ones); 0 with no atlas."""
    from atlas import parchment
    from atlas.service import atlas_path, plan_slug
    w = WorldView(store.all_documents("main"))
    w = WorldView(store.all_documents("main"), w.max_day())
    slug = plan_slug(w)
    if not slug:
        return 0
    folder = atlas_path(slug)
    path = folder / FILE
    old = json.loads(path.read_text(encoding="utf-8"))["features"] if path.exists() else []
    new = features(w, folder)
    if new == old:
        return len(new)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps({"type": "FeatureCollection", "features": new}, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)
    changed = [f for f in old if f not in new] + [f for f in new if f not in old]
    for f in changed:
        lon, lat = f["geometry"]["coordinates"]
        gone = parchment.forget_tiles(slug, (lon - REDRAW_DEG, lat - REDRAW_DEG, lon + REDRAW_DEG, lat + REDRAW_DEG))
        log.info("%s: %s tiles to draw again round %s", slug, gone, f["properties"]["name"])
    return len(new)
