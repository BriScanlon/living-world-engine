"""The whole world in blocks (epic #128), phase 2 (#130): one block at the region's detail, meeting its neighbours.
Shrunk throughout (planet, blocks and cells) so a block takes seconds, not a minute."""
import json
import math
import shutil

import numpy as np
import pytest
from shapely.geometry import LineString, Point, shape
from shapely.ops import unary_union

from atlas import blockgen, blocks, outer
from atlas import cartography as carto
from atlas.azgaar import AzgaarWorld
from atlas.sample_world import generate
from wizard.builder import REGION_SIZES

SLUG = "blockgen-test"


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    for k, v in {"PLANET_KM": (14000.0, 8000.0), "CELL_KM": 180.0, "MAX_TOWNS": 60, "N_STATES": 6,
                 "NOISE_SCALE": 3.0}.items():
        mp.setattr(outer, k, v)
    mp.setattr(blocks, "BLOCK_KM", 900.0)
    for k, v in {"CELL_KM": 35.0, "MARGIN_KM": 180.0, "CHANNEL_KM": 21.0, "VALLEY_KM": 90.0, "COAST_POINTS": 20_000,
                 "TOWN_SPACING_KM": 70.0, "PROVINCE_KM2": 60_000.0, "RIVER_FLUX": 8.0}.items():
        mp.setattr(blockgen, k, v)
    folder = tmp_path_factory.mktemp("blockgen") / SLUG
    folder.mkdir()
    raw = generate(11, land="continents", climate="temperate", n_states=3, **REGION_SIZES["small"])
    (folder / "source.full.json").write_text(json.dumps(raw), encoding="utf-8")
    layers = AzgaarWorld.load(folder / "source.full.json", SLUG).layers(detail=False)
    (folder / "land.geojson").write_text(json.dumps(layers["land"]), encoding="utf-8")
    fr = blocks.ensure_frame(folder, SLUG)
    pair = _river_pair(fr)
    stats = {bid: blockgen.build_block(folder, SLUG, fr, bid) for bid in pair[:2]}
    yield {"folder": folder, "frame": fr, "pair": pair, "stats": stats}
    mp.undo()


def _river_pair(fr):
    """Two land blocks side by side in a row with a big river crossing their shared edge on land, and where."""
    seed = carto.seed_of("blocks", SLUG)
    field = blockgen.Field(fr, seed)
    by_id = {b.id: b for b in fr.blocks}
    for r in fr.rivers:
        course = blockgen.river_course(r["points"], seed)
        for (x0, y0), (x1, y1) in zip(course[:-1], course[1:]):
            for b in fr.blocks:
                if b.kind != "land":
                    continue
                e = b.bounds[2]
                nb = by_id.get(f"{b.col + 1}_{b.row}")
                if not nb or nb.kind != "land" or not (min(x0, x1) < e <= max(x0, x1)):
                    continue
                t = (e - x0) / (x1 - x0)
                y = y0 + t * (y1 - y0)
                if b.bounds[1] + 0.5 < y < b.bounds[3] - 0.5 and field.height(np.array([e]), np.array([y]))[0] > 24:
                    return b.id, nb.id, (e, y)
    raise AssertionError("no big river crosses between two land blocks in this world")


def _feats(folder, bid, name):
    return json.loads((blockgen.blocks_dir(folder) / bid / f"{name}.geojson").read_text())["features"]


def test_a_block_is_a_region_in_miniature(world):
    folder, (a, _b, _) = world["folder"], world["pair"]
    meta = json.loads((blockgen.blocks_dir(folder) / a / "meta.json").read_text())
    assert meta["version"] == blockgen.BLOCK_VERSION and meta["land_cells"] > 100
    for name in ("land", "biomes", "provinces", "rivers", "roads", "burgs", "relief", "villages"):
        assert _feats(folder, a, name), name
    groups = {f["properties"]["group"] for f in _feats(folder, a, "roads")}
    assert "highways" in groups  # the frame's trunk roads
    st = world["stats"][a]
    assert st["total_s"] > 0 and st["generate_s"] >= 0 and st["layers_s"] >= 0  # timed, and logged


def test_layers_stay_inside_the_block_and_off_the_regions_map(world):
    fr, folder = world["frame"], world["folder"]
    for bid in world["pair"][:2]:
        keep = blockgen.keep_shape(fr, fr.block(bid)).buffer(1e-6)
        for name in blockgen.LAYER_FILES:
            for f in _feats(folder, bid, name):
                g = Point(f["properties"]["label"]) if name == "waters" else shape(f["geometry"])
                assert keep.covers(g), (bid, name)


def test_neighbours_meet_at_their_shared_edge(world):
    fr, folder = world["frame"], world["folder"]
    a, b, (edge, y_river) = world["pair"]
    land = {k: unary_union([shape(f["geometry"]) for f in _feats(folder, k, "land")]) for k in (a, b)}
    s, n = fr.block(a).bounds[1], fr.block(a).bounds[3]
    cell_deg = blockgen.CELL_KM / 111.32
    eps = 1e-4
    off = 0
    for y in np.linspace(s + 0.05, n - 0.05, 200):
        left = land[a].contains(Point(edge - eps, y))
        right = land[b].contains(Point(edge + eps, y))
        if left != right:  # where they disagree, it is at a coast, within about a cell
            coast = min(land[a].boundary.distance(Point(edge, y)), land[b].boundary.distance(Point(edge, y)))
            assert coast * 111.32 * math.cos(math.radians(y)) < 1.5 * blockgen.CELL_KM, y
            off += 1
    assert off < 20  # land and sea agree along most of the edge
    # the big river that crosses there is drawn on both sides, near the same place, and reaches the edge
    here = Point(edge, y_river)
    for k, side in ((a, -1), (b, 1)):
        rivers = [shape(f["geometry"]) for f in _feats(folder, k, "rivers")]
        assert rivers, k
        near = min(r.distance(here) for r in rivers)
        assert near < 2.5 * cell_deg, (k, near)
    seam = LineString([(edge, y_river - 3 * cell_deg), (edge, y_river + 3 * cell_deg)])
    ends = [r for k in (a, b) for r in (shape(f["geometry"]) for f in _feats(folder, k, "rivers"))
            if r.distance(seam) < 0.02]
    assert len(ends) >= 2  # one on each side, touching the seam


def test_a_block_made_again_is_the_same_byte_for_byte(world, tmp_path):
    fr, folder = world["frame"], world["folder"]
    a = world["pair"][0]
    first = tmp_path / "first"
    shutil.copytree(blockgen.blocks_dir(folder) / a, first)
    blockgen.build_block(folder, SLUG, fr, a)
    again = blockgen.blocks_dir(folder) / a
    names = sorted(p.name for p in first.iterdir())
    assert names == sorted(p.name for p in again.iterdir())
    for name in names:
        if name != "tiles.pmtiles":  # tippecanoe's archive isn't byte-stable; the layers it is made from are
            assert (first / name).read_bytes() == (again / name).read_bytes(), name
    assert blockgen.block_made(folder, a)
