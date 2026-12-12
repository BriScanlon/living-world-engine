"""The whole world in blocks (epic #128), phase 3 (#131): every block built in the background, nearest first, resumable.
Shrunk (planet, blocks and cells) so a block builds in a few seconds; workers=0 (here, one at a time):
spawned workers would not see the shrunk settings."""
import json
import shutil
import threading

import pytest

from atlas import blockgen, blockrun, blocks, outer
from atlas.azgaar import AzgaarWorld
from atlas.sample_world import generate
from wizard.builder import REGION_SIZES

SLUG = "blockrun-test"


@pytest.fixture(scope="module")
def shrunk(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    for k, v in {"PLANET_KM": (14000.0, 8000.0), "CELL_KM": 180.0, "MAX_TOWNS": 60, "N_STATES": 6,
                 "NOISE_SCALE": 3.0}.items():
        mp.setattr(outer, k, v)
    mp.setattr(blocks, "BLOCK_KM", 2200.0)
    for k, v in {"CELL_KM": 70.0, "MARGIN_KM": 200.0, "CHANNEL_KM": 42.0, "VALLEY_KM": 140.0, "COAST_POINTS": 8_000,
                 "TOWN_SPACING_KM": 140.0, "PROVINCE_KM2": 200_000.0, "RIVER_FLUX": 4.0}.items():
        mp.setattr(blockgen, k, v)
    base = tmp_path_factory.mktemp("blockrun") / "base"
    base.mkdir()
    raw = generate(11, land="continents", climate="temperate", n_states=3, **REGION_SIZES["small"])
    (base / "source.full.json").write_text(json.dumps(raw), encoding="utf-8")
    layers = AzgaarWorld.load(base / "source.full.json", SLUG).layers(detail=False)
    (base / "land.geojson").write_text(json.dumps(layers["land"]), encoding="utf-8")
    fr = blocks.ensure_frame(base, SLUG)
    yield {"base": base, "frame": fr, "root": base.parent}
    mp.undo()


def _copy(shrunk, name):
    dst = shrunk["root"] / name
    shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(shrunk["base"], dst)
    return dst


def _files(folder):
    d = blockgen.blocks_dir(folder)
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file() and p.suffix != ".pmtiles"}


def test_blocks_go_nearest_the_region_first(shrunk):
    fr = shrunk["frame"]
    todo = blockrun.order(fr)
    assert todo and all(b.land_cells > 0 for b in todo)
    # every block with land outside the region's map, those touching the map included
    assert {b.id for b in todo} == {b.id for b in fr.blocks if b.land_cells > 0}
    region_first = [b.region for b in todo]
    assert region_first == sorted(region_first, reverse=True)  # the region's own blocks lead
    rf = fr.meta["region_frame"]
    cx, cy = (rf[0] + rf[2]) / 2, (rf[1] + rf[3]) / 2
    dist = [blockrun._gc_km(cx, cy, min(max(cx, b.bounds[0]), b.bounds[2]), min(max(cy, b.bounds[1]), b.bounds[3]))
            for b in todo if not b.region]
    assert dist == sorted(dist) or all(abs(a - b) < 1 for a, b in zip(dist, sorted(dist)))


def test_a_build_cut_off_halfway_finishes_the_same_as_one_that_never_stopped(shrunk):
    n = 4  # the nearest four blocks stand for the world (all of them take minutes)
    whole = _copy(shrunk, "whole")
    made = blockrun.build_all(whole, SLUG, limit=n)
    assert made == [b.id for b in blockrun.order(shrunk["frame"])][:n]  # finished nearest first

    cut = _copy(shrunk, "cut")
    stop = threading.Event()
    first = blockrun.build_all(cut, SLUG, stop=stop, on_block=lambda bid: stop.set())  # stopped after one
    assert first == made[:1]
    (blockgen.blocks_dir(cut) / f"{made[1]}.123.456.part").mkdir()  # a block a restart cut off halfway
    (blockgen.blocks_dir(cut) / f"{made[1]}.123.456.part" / "land.geojson").write_text("{")
    st = {}
    rest = blockrun.build_all(cut, SLUG, status=st, limit=n - 1)
    assert rest == made[1:]  # the made one isn't made again
    assert st["done"] == n
    assert not list(blockgen.blocks_dir(cut).glob("*.part"))
    assert _files(cut) == _files(whole)


def test_limit_and_status(shrunk):
    f = _copy(shrunk, "limited")
    st = {}
    assert len(blockrun.build_all(f, SLUG, limit=2, status=st)) == 2
    assert st["done"] == 2 and st["total"] == len(blockrun.order(shrunk["frame"]))


def test_switched_off_in_tests_and_never_before_the_world_round_is_made(shrunk):
    f = _copy(shrunk, "off")
    assert blockrun.start(f, SLUG) is False  # ATLAS_WORLD_BLOCKS is off in tests (conftest)
    assert blockrun.status(f) is None
