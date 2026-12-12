"""GeoJSON layers -> one PMTiles archive for the globe, with tippecanoe (>= 2.17 writes .pmtiles directly).

On its own, without the graph store, so a helper machine (#140) can make a world block's tiles with only
``requirements-helper.txt`` installed."""
from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path

from config import get_settings

log = logging.getLogger(__name__)

LAYERS = ["land", "biomes", "provinces", "rivers", "roads", "burgs"]  # a region's tiled layers


def build_tiles(folder: Path, layers: "list[str] | tuple[str, ...]" = tuple(LAYERS)) -> bool:
    """``folder``'s ``<layer>.geojson`` files -> ``folder/tiles.pmtiles``. False without tippecanoe (or if it fails):
    the atlas then serves GeoJSON instead."""
    exe = shutil.which(get_settings().tippecanoe_bin)
    if not exe:
        log.info("tippecanoe not found: the atlas will serve GeoJSON layers instead of PMTiles")
        return False
    out = folder / "tiles.pmtiles"
    cmd = [exe, "-o", str(out), "--force", "-Z0", "-z9", "--no-tile-size-limit", "--no-feature-limit",
           "--quiet"]
    for name in layers:
        cmd += ["-L", f"{name}:{folder / f'{name}.geojson'}"]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=600)
        return out.exists()
    except (subprocess.SubprocessError, OSError) as e:
        log.warning("tippecanoe failed, falling back to GeoJSON: %s", getattr(e, "stderr", e))
        return False
