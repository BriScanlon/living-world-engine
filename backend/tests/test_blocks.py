"""The whole world in blocks (epic #128), phase 1 (#129): the frame blocks follow. On a shrunk planet, as in
``test_outer.py``, so the coarse pass runs in seconds."""
import json
import math

import numpy as np
import pytest

from atlas import blocks, outer
from atlas.azgaar import AzgaarWorld
from atlas.sample_world import generate
from wizard.builder import REGION_SIZES


@pytest.fixture(scope="module")
def region(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setattr(outer, "PLANET_KM", (14000.0, 8000.0))
    mp.setattr(outer, "CELL_KM", 180.0)
    mp.setattr(outer, "MAX_TOWNS", 60)
    mp.setattr(outer, "N_STATES", 6)
    mp.setattr(outer, "NOISE_SCALE", 3.0)
    folder = tmp_path_factory.mktemp("blocks") / "blocks-test"
    folder.mkdir()
    raw = generate(11, land="continents", climate="temperate", n_states=3, **REGION_SIZES["small"])
    p = folder / "source.full.json"
    p.write_text(json.dumps(raw), encoding="utf-8")
    layers = AzgaarWorld.load(p, "blocks-test").layers(detail=False)
    (folder / "land.geojson").write_text(json.dumps(layers["land"]), encoding="utf-8")
    fr = blocks.ensure_frame(folder, "blocks-test")
    yield {"folder": folder, "frame": fr, "raw": raw}
    mp.undo()


def test_the_grid_is_equal_area_and_covers_the_map():
    grid = blocks.block_grid(12.5)
    areas = []
    for b in grid:
        w, s, e, n = b.bounds
        areas.append((e - w) * (math.sin(math.radians(n)) - math.sin(math.radians(s))))
    assert max(areas) / min(areas) < 1.6  # rows round to whole columns: equal area, roughly
    side = [math.sqrt(a * 6371.0 ** 2 * math.pi / 180) for a in areas]
    assert 0.75 * blocks.BLOCK_KM < float(np.median(side)) < 1.25 * blocks.BLOCK_KM
    rng = np.random.default_rng(1)
    lon, lat = rng.uniform(12.5 - 180, 12.5 + 180, 5000), rng.uniform(-79.9, 79.9, 5000)
    idx = blocks.block_index(lon, lat, 12.5)
    assert (idx >= 0).all()
    for k in rng.choice(len(lon), 200):  # each point is inside the block it is given
        w, s, e, n = grid[idx[k]].bounds
        assert w <= lon[k] <= e and s <= lat[k] <= n
    assert blocks.block_index(np.array([0.0]), np.array([85.0]), 12.5)[0] == -1  # past the map's poles
    assert len({b.id for b in grid}) == len(grid)


def test_the_frame_is_saved_and_reloads_the_same(region):
    fr, folder = region["frame"], region["folder"]
    d = outer.outer_dir(folder)
    assert (d / "frame.json").exists() and (d / "frame.npz").exists()
    again = blocks.load(d)
    for k in blocks.ARRAYS:
        assert np.array_equal(getattr(fr, k), getattr(again, k)), k
    assert again.rivers == fr.rivers and again.routes == fr.routes and again.states == fr.states
    assert again.capitals == fr.capitals and again.meta == fr.meta
    assert [b.to_json() for b in again.blocks] == [b.to_json() for b in fr.blocks]
    assert blocks.ensure_frame(folder, "blocks-test").meta == fr.meta  # read back, not made again


def test_the_frame_is_the_outer_worlds_planet(region):
    """The same coarse pass the outer world is drawn from: made again from scratch, it is the same planet."""
    fr = region["frame"]
    assert fr.meta["cells"] == len(fr.h) > 1000
    assert fr.land.mean() < 0.45  # mostly sea (outer.SEA_SHARE)
    assert fr.states and all(c["state"] for c in fr.capitals)
    assert fr.rivers and all(len(r["points"]) >= 2 for r in fr.rivers)
    assert {r["group"] for r in fr.routes} <= set(blocks.TRUNK)
    land = json.loads((region["folder"] / "land.geojson").read_text())
    raw, _ = outer.generate_world(land, "blocks-test", outer.region_frame(region["folder"]))
    assert np.array_equal(np.array([c["h"] for c in raw["pack"]["cells"]], dtype=np.int16), fr.h)


def test_every_land_cell_is_in_one_block_and_sea_blocks_have_none(region):
    fr = region["frame"]
    idx = fr.block_of(fr.lon, fr.lat)
    assert (idx[fr.land] >= 0).all()  # no land past the poles, so every land cell is in a block (exactly one: an index)
    w, s, e, n = fr.meta["region_frame"]
    outside = fr.land & ~((fr.lon >= w) & (fr.lon <= e) & (fr.lat >= s) & (fr.lat <= n))
    counts = np.bincount(idx[outside], minlength=len(fr.blocks))
    for k, b in enumerate(fr.blocks):
        assert b.land_cells == counts[k]
        if b.kind == "sea":
            assert counts[k] == 0
    kinds = {b.kind for b in fr.blocks}
    assert {"land", "sea", "region"} <= kinds


def test_the_regions_map_falls_only_in_its_own_blocks(region):
    fr = region["frame"]
    w, s, e, n = fr.meta["region_frame"]
    assert (w, s, e, n) == tuple(region["raw"]["mapCoordinates"][k] for k in ("lonW", "latS", "lonE", "latN"))
    lon, lat = np.meshgrid(np.linspace(w, e, 40), np.linspace(s, n, 40))
    hit = set(fr.block_of(lon.ravel(), lat.ravel()).tolist())
    assert hit and all(fr.blocks[k].region for k in hit)
    assert all(k in hit for k, b in enumerate(fr.blocks) if b.region)  # and a block is the region's only if it's hit
