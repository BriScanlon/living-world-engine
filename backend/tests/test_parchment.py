"""Cartographic maps, phase 4c (#57): parchment raster tiles for the DM atlas."""
import io
import json
import math

import numpy as np
import pytest
from PIL import Image

from atlas.azgaar import AzgaarWorld
from atlas.sample_world import generate
from wizard.builder import REGION_SIZES


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """A small generated region's atlas layers in a throwaway atlas folder (no database needed)."""
    mp = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("atlas")
    mp.setenv("ATLAS_DIR", str(root))
    from config import get_settings
    get_settings.cache_clear()
    raw = generate(5, land="continents", climate="temperate", n_states=5, **REGION_SIZES["small"])
    p = root / "w.json"
    p.write_text(json.dumps(raw), encoding="utf-8")
    from atlas.service import atlas_path
    w = AzgaarWorld.load(p, "tile-test")
    folder = atlas_path("tile-test")
    folder.mkdir(parents=True, exist_ok=True)
    for name, fc in w.layers().items():
        (folder / f"{name}.geojson").write_text(json.dumps(fc), encoding="utf-8")
    land = json.loads((folder / "land.geojson").read_text())["features"][0]["geometry"]
    from shapely.geometry import shape
    c = shape(land).representative_point()
    yield "tile-test", (c.x, c.y)
    mp.undo()
    get_settings.cache_clear()


def _tile_at(lon, lat, z):
    n = 2 ** z
    return int((lon + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)


def _img(data):
    return np.asarray(Image.open(io.BytesIO(data)).convert("RGBA"), dtype=float)


def test_a_tile_draws_the_land_and_is_cached(world):
    from atlas import parchment
    from atlas.parchment import cache_dir, render_tile
    slug, (lon, lat) = world
    x, y = _tile_at(lon, lat, 6)
    data = render_tile(slug, 6, x, y)
    img = _img(data)
    assert img.shape == (512, 512, 4) and img[..., 3].mean() > 200  # drawn, opaque inside the region
    assert img[..., :3].std() > 10  # coast, symbols: not a flat fill
    assert (cache_dir(slug) / parchment.VERSION / "colour" / "6" / str(x) / f"{y}.webp").read_bytes() == data
    assert render_tile(slug, 6, x, y) == data


def test_tiles_outside_the_region_are_transparent_without_a_world_round_it(world):
    """Tests run without the world round a region (#74; tests/test_outer.py has its own): outside the region, as for
    a planet map, tiles are transparent so the globe's own sea shows."""
    from atlas import parchment
    slug, _ = world
    data, final = parchment._draw(slug, 4, 3, 5, "colour")  # half a world away
    assert final and _img(data)[..., 3].max() == 0
    assert _img(parchment.render_tile(slug, 2, 0, 0))[..., 3].max() == 0  # below the parchment's zooms: nothing


def test_neighbouring_tiles_meet_without_a_seam(world):
    from atlas.parchment import render_tile
    slug, (lon, lat) = world
    x, y = _tile_at(lon, lat, 7)
    left, right = _img(render_tile(slug, 7, x, y)), _img(render_tile(slug, 7, x + 1, y))
    seam = np.abs(left[:, -1, :3] - right[:, 0, :3]).mean()  # the two columns either side of the join
    # what two neighbouring columns differ by anywhere inside a tile (busy with symbols, so not small)
    inside = np.mean([np.abs(t[:, i, :3] - t[:, i + 1, :3]).mean() for t in (left, right) for i in range(0, 511, 7)])
    assert seam < 1.5 * inside  # the join looks like any other step across the picture: no seam


def test_ink_tiles_have_no_colour(world):
    from atlas.parchment import render_tile
    slug, (lon, lat) = world
    x, y = _tile_at(lon, lat, 6)
    rgb = _img(render_tile(slug, 6, x, y, "ink"))[..., :3]
    assert ((rgb.max(axis=2) - rgb.min(axis=2)) > 70).mean() < 0.01


def test_far_out_tiles_are_sparser():
    from atlas.parchment import terrain_density
    assert terrain_density(5) < terrain_density(7) < terrain_density(9) == 1.0


def test_only_tiles_over_land_are_drawn_ahead(world):
    from atlas.parchment import tiles_over_land
    slug, (lon, lat) = world
    tiles = tiles_over_land(slug, 6)
    assert _tile_at(lon, lat, 6) in tiles  # the land's own tile
    assert (0, 0) not in tiles and len(set(tiles)) == len(tiles)
    assert len(tiles_over_land(slug, 7)) > len(tiles)
    assert tiles_over_land(slug, 2) == [] and tiles_over_land("no-such-world", 6) == []


def test_drawing_ahead_takes_whole_zooms_up_to_the_cap(world):
    from atlas.parchment import tiles_over_land, warm_plan
    slug, _ = world
    n = {z: len(tiles_over_land(slug, z)) for z in (3, 4, 5, 6)}
    plan = warm_plan(slug, 6, 10 ** 6)
    assert len(plan) == sum(n.values())
    assert [z for z, *_ in plan] == sorted(z for z, *_ in plan)  # the far views first
    capped = warm_plan(slug, 6, n[3] + n[4] + n[5] + n[6] - 1)
    assert {z for z, *_ in capped} == {3, 4, 5}  # zoom 6 didn't fit: none of it, not half


def test_warm_draws_the_plan_once_and_clears_older_drawings(world):
    from atlas import parchment
    slug, _ = world
    old = parchment.cache_dir(slug) / "v0" / "colour"
    old.mkdir(parents=True, exist_ok=True)
    status = {}
    first = parchment.warm(slug, 5, 10 ** 6, "ink", status=status)
    plan = parchment.warm_plan(slug, 5, 10 ** 6)
    assert status == {"total": len(plan), "done": len(plan)}
    assert all(parchment.tile_file(slug, z, x, y, "ink").exists() for z, x, y in plan)
    assert first <= len(plan) and parchment.warm(slug, 5, 10 ** 6, "ink") == 0  # all cached now
    assert not old.parent.exists()
    assert not list(parchment.cache_dir(slug).rglob("*.part"))  # whole files only


def test_drawing_ahead_can_be_turned_off(world):
    from atlas import parchment
    slug, _ = world
    assert parchment.warm_in_background(slug) is False  # tests run with PARCHMENT_WARM_ZOOM=0 (conftest)
    assert parchment.warm_in_background(slug, "ink") is False
    assert parchment.warm_status(slug) == {}


def test_layers_are_parsed_once_and_reread_when_they_change(world):
    import os
    from atlas.party_map import _features, _shapes
    from atlas.service import atlas_path
    slug, _ = world
    p = atlas_path(slug) / "probe.geojson"
    p.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"n": 1}, "geometry": {"type": "Point", "coordinates": [0, 0]}}]}))
    first = _features(slug, "probe")
    assert _features(slug, "probe") is first  # cached
    p.write_text(json.dumps({"type": "FeatureCollection", "features": []}))
    st = p.stat()
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 9))  # a re-import: a newer file
    assert _features(slug, "probe") == [] and _shapes(slug, "probe") == []


def test_tiles_above_and_below_each_other_meet_without_a_seam(world):
    """Mercator's scale changes with latitude: every tile of a zoom must still scatter symbols at the same cell size,
    or rows of tiles disagree where they meet."""
    import atlas.symbols as S
    from atlas.parchment import TILE, RENDER, _draw
    slug, (lon, lat) = world
    z = 8
    x, y = _tile_at(lon, lat, z)
    real, seen = S.place, {}

    def spy(*a, **k):
        out = real(*a, **k)
        ox, oy = k.get("origin", (0, 0))
        seen["s"] = {(s.kind, round(s.x + ox, 1), round(s.y + oy, 1)) for s in out}
        return out

    S.place = spy
    try:
        sets = []
        for ty in (y, y + 1):
            _draw(slug, z, x, ty, "colour")  # (tile, final)
            sets.append(seen["s"])
    finally:
        S.place = real
    join = (y + 1) * TILE * RENDER
    near = [{s for s in st if abs(s[2] - join) < 100} for st in sets]
    assert near[0] and near[0] == near[1]  # the same symbols either side of the join


def test_a_town_plan_gets_clear_ground_close_in(world):
    """From PLANS_FROM the globe draws a town's own plan over the tiles: no woods on its streets. Placing a plan drops
    the cached tiles round it, so they're drawn again."""
    from atlas import parchment
    from atlas.parchment import forget_plan_tiles, render_tile, tile_file
    slug, (lon, lat) = world
    z = parchment.PLANS_FROM + 1
    x, y = _tile_at(lon, lat, z)
    before = _img(render_tile(slug, z, x, y, "ink"))
    assert tile_file(slug, z, x, y, "ink").exists()
    d = 0.02  # a plan bigger than the tile
    ground = {"type": "Polygon", "coordinates": [[[lon - d, lat - d], [lon + d, lat - d], [lon + d, lat + d],
                                                  [lon - d, lat + d], [lon - d, lat - d]]]}
    towns = parchment.atlas_path(slug) / "towns"
    towns.mkdir(exist_ok=True)
    (towns / "a-town.geojson").write_text(json.dumps({"type": "FeatureCollection", "properties": {"anchor": [lon, lat]},
        "features": [{"type": "Feature", "properties": {"layer": "districts"}, "geometry": ground}]}))
    assert forget_plan_tiles(slug, (lon - d, lat - d, lon + d, lat + d)) >= 1
    assert not tile_file(slug, z, x, y, "ink").exists()
    after = _img(render_tile(slug, z, x, y, "ink"))
    ink = lambda img: (255 - img[..., :3].mean(axis=2)).mean()  # noqa: E731
    assert ink(after) <= ink(before)                              # symbols gone, nothing added
    assert after[..., :3].std() <= before[..., :3].std() + 1e-6


@pytest.mark.parametrize("z", [12, 14])
def test_close_in_tiles_meet_without_a_seam(world, z):
    """Close in a cell is wider than the frame: its trees are scattered block by block (symbols._block_spots), the
    same blocks whichever tile draws them."""
    from atlas.parchment import render_tile
    slug, (lon, lat) = world
    x, y = _tile_at(lon, lat, z)
    left, right = _img(render_tile(slug, z, x, y)), _img(render_tile(slug, z, x + 1, y))
    seam = np.abs(left[:, -1, :3] - right[:, 0, :3]).mean()
    inside = np.mean([np.abs(t[:, i, :3] - t[:, i + 1, :3]).mean() for t in (left, right) for i in range(0, 511, 7)])
    assert seam < 1.5 * inside + 0.5


def test_block_spots_are_the_same_whatever_the_frame():
    from atlas.symbols import _block_spots
    a, _, _ = _block_spots(7, 5000.0, 1500, 1500, 3000, 2000, 2000, (0, 0))
    b, _, _ = _block_spots(7, 5000.0, 1500 - 600, 1500, 3000, 2000, 2000, (600, 0))  # the frame 600 px further east
    on_map = lambda p, ox: {(round(px + ox, 6), round(py, 6)) for px, py in p}  # noqa: E731
    both = on_map(a, 0) & on_map(b, 600)
    assert len(both) > 0.3 * len(a)                              # where the frames overlap, the same spots
    assert {s for s in on_map(a, 0) if 600 <= s[0] < 2000} <= on_map(b, 600)


def test_worker_processes_draw_the_same_tile(world):
    from atlas import parchment
    from config import get_settings
    slug, (lon, lat) = world
    x, y = _tile_at(lon, lat, 6)
    here = parchment._draw(slug, 6, x, y, "ink")
    object.__setattr__(get_settings(), "parchment_workers", 1)
    try:
        assert parchment._drawn(slug, 6, x, y, "ink") == here
    finally:
        object.__setattr__(get_settings(), "parchment_workers", 0)
        parchment._pool.shutdown()
        parchment._pool = None


def test_the_world_round_the_region_is_drawn_ahead_for_views_zoomed_out(world, monkeypatch):
    """Zoomed out, a view is mostly the world round the region: its land's tiles come after the region's, up to
    OUTER_WARM_ZOOM (each took 3-8 s when first looked at)."""
    from atlas import parchment
    from atlas.service import atlas_path
    slug, (lon, lat) = world
    region = parchment.warm_plan(slug, 6, 10 ** 6)  # no world round it yet
    outer = atlas_path(slug) / "outer"
    outer.mkdir(exist_ok=True)
    far = {"type": "Polygon", "coordinates": [[[lon + 40, lat - 10], [lon + 60, lat - 10], [lon + 60, lat + 10],
                                               [lon + 40, lat + 10], [lon + 40, lat - 10]]]}
    (outer / "land.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": far}]}), encoding="utf-8")
    try:
        monkeypatch.setattr(parchment, "OUTER_WARM_ZOOM", 5)
        plan = parchment.warm_plan(slug, 6, 10 ** 6)
        extra = plan[len(region):]
        assert plan[:len(region)] == region and extra  # the region's own first, then the rest
        assert {z for z, *_ in extra} <= {3, 4, 5} and len(set(plan)) == len(plan)
        assert (5, *_tile_at(lon + 50, lat, 5)) in extra
    finally:
        (outer / "land.geojson").unlink()
        outer.rmdir()


def test_a_tile_asked_for_twice_at_once_is_drawn_once(world, monkeypatch):
    import threading
    import time
    from atlas import parchment
    slug, (lon, lat) = world
    calls = []

    def slow(*a):
        calls.append(a)
        time.sleep(0.3)
        return b"tile", True
    monkeypatch.setattr(parchment, "_drawn", slow)
    x, y = _tile_at(lon, lat, 9)
    parchment.tile_file(slug, 9, x, y, "colour").unlink(missing_ok=True)
    got = []
    ts = [threading.Thread(target=lambda: got.append(parchment.render_tile(slug, 9, x, y))) for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert got == [b"tile"] * 3 and len(calls) == 1 and not parchment._drawing
    parchment.tile_file(slug, 9, x, y, "colour").unlink()


def test_start_up_draws_every_world_ahead_the_named_ones_first(world, monkeypatch):
    """Only the default campaign's world was drawn ahead at start-up: a user's waited for someone to open it."""
    import threading
    from atlas import parchment
    from atlas.service import atlas_path, atlas_root
    from config import get_settings
    slug, _ = world
    other = atlas_root() / "aaa-other-world"
    other.mkdir(exist_ok=True)
    (other / "land.geojson").write_text((atlas_path(slug) / "land.geojson").read_text(), encoding="utf-8")
    monkeypatch.setenv("PARCHMENT_WARM_ZOOM", "4")
    get_settings.cache_clear()
    ran, done = [], threading.Event()

    def fake(s, style, st):
        ran.append(s)
        st["running"] = False
        st["finished"] = True
        if len(ran) == 2:
            done.set()
    monkeypatch.setattr(parchment, "_run_warm", fake)
    monkeypatch.setattr(parchment, "_warming", {})
    try:
        assert parchment.warm_all([slug]) == [slug, "aaa-other-world"]
        assert done.wait(5) and ran == [slug, "aaa-other-world"]  # one after another, the named one first
        assert parchment.warm_all([slug]) == []  # done already: not again
    finally:
        (other / "land.geojson").unlink()
        other.rmdir()
        get_settings.cache_clear()


def test_bridges_only_close_in_and_far_tiles_are_redrawn_once(world, monkeypatch):
    """Far out, every road over every river made a crisscross of bridges over the land: from BRIDGES_FROM only."""
    from atlas import parchment, symbols
    slug, (lon, lat) = world
    calls = []
    real = symbols.crossings
    monkeypatch.setattr(symbols, "crossings", lambda *a, **k: calls.append(1) or real(*a, **k))
    for z in (parchment.BRIDGES_FROM - 1, parchment.BRIDGES_FROM):
        parchment._draw(slug, z, *_tile_at(lon, lat, z), "colour")
    assert len(calls) == 1  # the closer one only
    # tiles cached before: the far ones go once (the near ones stay), then the marker keeps them
    look = parchment.cache_dir(slug) / parchment.VERSION / "colour"
    for z in (4, parchment.BRIDGES_FROM):
        (look / str(z) / "1").mkdir(parents=True, exist_ok=True)
        (look / str(z) / "1" / "1.webp").write_bytes(b"x")
    (parchment.cache_dir(slug) / parchment.VERSION / parchment.BRIDGES_REDRAWN).unlink(missing_ok=True)
    parchment._forget_far_bridges(slug)
    assert not (look / "4").exists() and (look / str(parchment.BRIDGES_FROM) / "1" / "1.webp").exists()
    (look / "4" / "1").mkdir(parents=True)
    (look / "4" / "1" / "1.webp").write_bytes(b"x")
    parchment._forget_far_bridges(slug)
    assert (look / "4" / "1" / "1.webp").exists()  # once only
    for z in (4, parchment.BRIDGES_FROM):
        (look / str(z) / "1" / "1.webp").unlink()
