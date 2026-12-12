"""The world in blocks (epic #128), phase 4 (#132): the parchment and the globe draw the detailed blocks.

Shrunk as in test_blockgen (a smaller planet, 900 km blocks, 35 km cells), into a throwaway atlas folder."""
import io
import json
import math

import numpy as np
import pytest
from PIL import Image

from atlas import blockgen, blockrun, blocks, outer
from atlas.azgaar import AzgaarWorld
from atlas.sample_world import generate
from wizard.builder import REGION_SIZES

SLUG = "blockdraw-test"
Z = 9


def _tile_at(lon, lat, z):
    n = 2 ** z
    return int((lon + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)


def _img(data):
    return np.asarray(Image.open(io.BytesIO(data)).convert("RGBA"), dtype=float)


def _wrap(lon):
    return (lon + 180.0) % 360.0 - 180.0


def _land_pair(fr):
    """Two land blocks side by side in a row, and a spot on land on their shared edge well inside the row (so the
    tiles there touch only these two blocks)."""
    from atlas import cartography as carto
    field = blockgen.Field(fr, carto.seed_of("blocks", SLUG))
    by_id = {b.id: b for b in fr.blocks}
    for b in fr.blocks:
        nb = by_id.get(f"{b.col + 1}_{b.row}")
        if b.kind != "land" or not nb or nb.kind != "land":
            continue
        e = b.bounds[2]
        ys = np.linspace(b.bounds[1] + 2.5, b.bounds[3] - 2.5, 40)
        h = field.height(np.full_like(ys, e), ys)
        if (h > 30).any():
            return b.id, nb.id, (e, float(ys[int(np.argmax(h))]))
    raise AssertionError("no two land blocks side by side with land on their edge")


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("blockdraw")
    mp.setenv("ATLAS_DIR", str(root))
    mp.setenv("ATLAS_OUTER_WORLD", "true")
    mp.setenv("ATLAS_WORLD_BLOCKS", "true")  # so a tile knows blocks are coming (the builder itself isn't started)
    mp.setattr(blockrun, "start", lambda *a, **k: False)
    from config import get_settings
    get_settings.cache_clear()
    for k, v in {"PLANET_KM": (14000.0, 8000.0), "CELL_KM": 180.0, "MAX_TOWNS": 60, "N_STATES": 6,
                 "NOISE_SCALE": 3.0, "COAST_POINTS": 30_000}.items():
        mp.setattr(outer, k, v)
    mp.setattr(blocks, "BLOCK_KM", 900.0)
    for k, v in {"CELL_KM": 35.0, "MARGIN_KM": 180.0, "CHANNEL_KM": 21.0, "VALLEY_KM": 90.0, "COAST_POINTS": 20_000,
                 "TOWN_SPACING_KM": 70.0, "PROVINCE_KM2": 60_000.0, "RIVER_FLUX": 8.0}.items():
        mp.setattr(blockgen, k, v)
    from atlas.service import atlas_path
    folder = atlas_path(SLUG)
    folder.mkdir(parents=True)
    raw = generate(11, land="continents", climate="temperate", n_states=3, **REGION_SIZES["small"])
    (folder / "source.full.json").write_text(json.dumps(raw), encoding="utf-8")
    for name, fc in AzgaarWorld.load(folder / "source.full.json", SLUG).layers(detail=False).items():
        (folder / f"{name}.geojson").write_text(json.dumps(fc), encoding="utf-8")
    assert outer.ensure(folder, SLUG, wait=True)
    fr = blocks.ensure_frame(folder, SLUG)
    a, b, (e, y) = _land_pair(fr)
    yield {"folder": folder, "frame": fr, "a": a, "b": b, "edge": (_wrap(e), y)}
    mp.undo()
    get_settings.cache_clear()


def test_tiles_over_a_block_still_to_come_are_drawn_coarse_and_not_kept(world):
    from atlas import parchment
    e, y = world["edge"]
    x, ty = _tile_at(e - 0.6, y, Z)
    data, final = parchment._draw(SLUG, Z, x, ty, "colour")
    assert not final and _img(data)[..., :3].std() > 3  # drawn (the coarse world), but not the final word
    parchment.render_tile(SLUG, Z, x, ty)
    assert not parchment.tile_file(SLUG, Z, x, ty, "colour").exists()
    world["coarse"] = _img(data)


def test_a_built_block_draws_its_towns_villages_and_terrain(world):
    from atlas import parchment
    folder, fr = world["folder"], world["frame"]
    for bid in (world["a"], world["b"]):
        blockgen.build_block(folder, SLUG, fr, bid)
    e, y = world["edge"]
    x, ty = _tile_at(e - 0.6, y, Z)
    data, final = parchment._draw(SLUG, Z, x, ty, "colour")
    assert final  # every land block it touches is made: kept from now on
    img = _img(data)
    assert np.abs(img[..., :3] - world["coarse"][..., :3]).mean() > 3  # not the coarse world any more
    # at the region's density: the block's own towns and villages, far more than the coarse world had there
    a = blockgen.blocks_dir(folder) / world["a"]
    n_villages = len(json.loads((a / "villages.geojson").read_text())["features"])
    n_towns = len(json.loads((a / "burgs.geojson").read_text())["features"])
    w, s, east, n = fr.block(world["a"]).bounds
    coarse = [f for f in json.loads((outer.outer_dir(folder) / "burgs.geojson").read_text())["features"]
              if w <= f["geometry"]["coordinates"][0] <= east and s <= f["geometry"]["coordinates"][1] <= n]
    assert n_towns > 3 * max(1, len(coarse)) and n_villages > n_towns
    parchment.render_tile(SLUG, Z, x, ty)
    assert parchment.tile_file(SLUG, Z, x, ty, "colour").exists()


def test_tiles_meet_across_a_block_edge(world):
    from atlas.parchment import render_tile
    e, y = world["edge"]
    x, ty = _tile_at(e, y, Z)
    mid, right = _img(render_tile(SLUG, Z, x, ty)), _img(render_tile(SLUG, Z, x + 1, ty))
    left = _img(render_tile(SLUG, Z, x - 1, ty))
    inside = np.mean([np.abs(t[:, i, :3] - t[:, i + 1, :3]).mean() for t in (left, mid, right) for i in range(0, 511, 7)])
    for a, b in ((left, mid), (mid, right)):
        assert np.abs(a[:, -1, :3] - b[:, 0, :3]).mean() < 1.5 * inside  # tile joins: no seam
    col = int(((e + 180) / 360 * 2 ** Z - x) * 512)  # the block edge, inside the middle tile
    if 1 <= col < 510:
        assert np.abs(mid[:, col, :3] - mid[:, col + 1, :3]).mean() < 1.5 * inside  # nor at the block edge


def test_the_globe_gets_the_blocks_and_where_they_stand(world):
    folder = world["folder"]
    assert blockrun.publish(folder)
    d = blockrun.published(folder)
    assert d["blocks"] == sorted(d["blocks"], key=lambda b: [x.id for x in world["frame"].blocks].index(b))
    assert set(d["blocks"]) == {world["a"], world["b"]}
    from shapely.geometry import shape
    mask = shape(d["mask"])
    e, y = world["edge"]
    assert mask.contains(shape({"type": "Point", "coordinates": [e - 0.5, y]})) or \
        mask.contains(shape({"type": "Point", "coordinates": [e - 0.5 + 360, y]}))
    rf = outer.region_frame(folder)
    cx, cy = (rf[0] + rf[2]) / 2, (rf[1] + rf[3]) / 2
    assert not mask.contains(shape({"type": "Point", "coordinates": [cx, cy]}))  # never over the region's own map
    assert not blockrun.publish(folder)  # nothing new: left as it is
    import shutil
    from config import get_settings
    if shutil.which(get_settings().tippecanoe_bin):  # each block's tiles, joined into one archive for the globe
        assert d["tiles"] and (outer.outer_dir(folder) / "detail.pmtiles").stat().st_size > 1000
    from atlas.service import _outer_detail
    od = _outer_detail(SLUG)
    assert od["v"] == d["v"] and od["mask"] and od["building"] is False
