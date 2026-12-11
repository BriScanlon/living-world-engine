"""The world round a region (#74): a low-detail version of the region's own world, map only.

The real thing is a planet at 100 km cells (a couple of minutes); here it is shrunk (a smaller map, coarser cells,
fewer towns) so the same code runs in seconds."""
import io
import json
import math

import numpy as np
import pytest
from PIL import Image
from shapely.geometry import Point, shape

from atlas import outer
from atlas.azgaar import AzgaarWorld
from atlas.sample_world import generate
from wizard.builder import REGION_SIZES


@pytest.fixture(scope="module")
def small(tmp_path_factory):
    """A region and its (shrunk) world, built into a throwaway atlas folder."""
    mp = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("outer")
    mp.setenv("ATLAS_DIR", str(root))
    mp.setenv("ATLAS_OUTER_WORLD", "true")
    from config import get_settings
    get_settings.cache_clear()
    mp.setattr(outer, "PLANET_KM", (14000.0, 8000.0))
    mp.setattr(outer, "CELL_KM", 180.0)
    mp.setattr(outer, "MAX_TOWNS", 60)
    mp.setattr(outer, "N_STATES", 6)
    mp.setattr(outer, "NOISE_SCALE", 3.0)
    mp.setattr(outer, "COAST_POINTS", 30_000)
    raw = generate(11, land="continents", climate="temperate", n_states=3, **REGION_SIZES["small"])
    p = root / "w.json"
    p.write_text(json.dumps(raw), encoding="utf-8")
    from atlas.service import atlas_path
    world = AzgaarWorld.load(p, "outer-test")
    layers = world.layers(detail=False)
    folder = atlas_path("outer-test")
    folder.mkdir(parents=True, exist_ok=True)
    for name, fc in layers.items():
        (folder / f"{name}.geojson").write_text(json.dumps(fc), encoding="utf-8")
    (folder / "source.full.json").write_text(json.dumps(raw), encoding="utf-8")  # the region's own map frame
    meta = outer.ensure(folder, "outer-test", wait=True)
    yield {"folder": folder, "layers": layers, "meta": meta, "raw": raw}
    mp.undo()
    get_settings.cache_clear()


def test_the_generator_hooks_do_what_they_say():
    base = dict(land="continents", climate="temperate", n_states=3, **REGION_SIZES["small"])
    plain = generate(4, **base)
    assert generate(4, **base) == plain  # and nothing changes when they're left out
    mid = plain["mapCoordinates"]["lonW"] + plain["mapCoordinates"]["lonT"] / 2
    sunk = generate(4, adjust_heights=lambda lon, lat, h: np.where(lon < mid, np.minimum(h, 5), h), **base)
    w = sunk["info"]["width"]
    west = [c for c in sunk["pack"]["cells"] if c["p"][0] < w * 0.45]
    assert west and not any(c["h"] >= 20 for c in west)  # the caller's heights are the ones used (west sunk)
    assert any(c["h"] >= 20 for c in sunk["pack"]["cells"])
    moved = generate(4, centre=(100.0, -10.0), **base)
    mc = moved["mapCoordinates"]
    assert abs(mc["lonW"] + mc["lonT"] / 2 - 100) < 1e-3 and abs(mc["latN"] - mc["latT"] / 2 + 10) < 1e-3  # (4 decimals)
    tongue = [["zz", "qq"], ["xx", "vv"]]
    named = generate(4, syllables=tongue, **base)
    assert all(set(b["name"].lower()) <= set("zqxv") for b in named["pack"]["burgs"][1:] if b.get("name"))


def test_a_world_round_the_region_made_like_the_region(small):
    meta, folder = small["meta"], small["folder"]
    assert meta and meta["tiles"] and meta["cell_km"] > 100
    d = meta["dir"]
    for name in outer.FILES + ("labels",):
        assert (d / f"{name}.geojson").exists()
    land = shape(json.loads((d / "land.geojson").read_text())["features"][0]["geometry"])
    rivers = json.loads((d / "rivers.geojson").read_text())["features"]
    burgs = json.loads((d / "burgs.geojson").read_text())["features"]
    roads = json.loads((d / "roads.geojson").read_text())["features"]
    assert land.area > 50 and rivers and len(burgs) > 10 and roads  # land, rivers, towns, roads: the same generator
    region = shape(small["layers"]["land"]["features"][0]["geometry"])
    assert not land.intersects(region)  # the region's own land is left to it: sea there
    gap_km = land.distance(region) * 111.32 * math.cos(math.radians(region.centroid.y))
    assert gap_km > 100  # and a sea between
    region_names = {b["properties"]["name"] for b in small["layers"]["burgs"]["features"]}
    assert not region_names & {b["properties"]["name"] for b in burgs}
    tongue = {s for syl in outer.SYLLABLES for s in syl}

    def spoken(name: str) -> bool:  # the name is made of the outer world's syllables only
        ok = [True] + [False] * len(name)
        for i in range(1, len(name) + 1):
            ok[i] = any(ok[i - len(s)] and name[i - len(s):i] == s for s in tongue if len(s) <= i)
        return ok[-1]

    names = [b["properties"]["name"].lower() for b in burgs if b["properties"].get("name")]
    assert names and all(spoken(n) for n in names)
    assert not all(spoken(n) for n in (b.lower() for b in region_names if b))  # and the region's aren't
    labels = json.loads((d / "labels.geojson").read_text())["features"]
    assert {f["properties"]["kind"] for f in labels} <= {"land", "ocean"}


def test_made_once_in_the_background_and_not_for_a_planet(small, tmp_path, monkeypatch):
    assert outer.ensure(small["folder"], "outer-test", wait=False) == small["meta"]  # made: returned at once
    planet = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [
            [[-150, -50], [150, -50], [150, 50], [-150, 50], [-150, -50]]]}}]}
    (tmp_path / "land.geojson").write_text(json.dumps(planet), encoding="utf-8")
    assert outer.ensure(tmp_path, "planet", wait=True) is None
    assert json.loads((tmp_path / "outer" / "meta.json").read_text())["none"]  # remembered: not tried again
    monkeypatch.setenv("ATLAS_OUTER_WORLD", "false")
    from config import get_settings
    get_settings.cache_clear()
    empty = tmp_path / "other"
    empty.mkdir()
    (empty / "land.geojson").write_text(json.dumps(small["layers"]["land"]), encoding="utf-8")
    assert outer.ensure(empty, "other", wait=False) is None and not (empty / "outer").exists()  # switched off
    monkeypatch.setenv("ATLAS_OUTER_WORLD", "true")
    get_settings.cache_clear()


def test_parchment_draws_the_world_round_the_region(small):
    from atlas import parchment
    lon, lat = small["raw"]["mapCoordinates"]["lonW"] - 30, 0.0
    z = 4
    n = 2 ** z
    x, y = int((lon + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    data, final = parchment._draw("outer-test", z, x, y, "colour")
    img = np.asarray(Image.open(io.BytesIO(data)).convert("RGBA"), dtype=float)
    assert final and img[..., 3].min() == 255 and img[..., :3].std() > 5  # far from the region: drawn, all of it


def test_a_lake_cut_by_the_frame_is_still_a_lake(tmp_path, monkeypatch):
    """A lake the frame cuts through is drawn like one it holds whole (not as sea with ripples and shallows)."""
    from atlas import party_map
    from atlas.party_map import STYLES, draw_world
    monkeypatch.setenv("ATLAS_DIR", str(tmp_path))
    from config import get_settings
    get_settings.cache_clear()
    folder = tmp_path / "lake"
    folder.mkdir()
    land = {"type": "Polygon", "coordinates": [[[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]],
                                                [[3, 3], [7, 3], [7, 7], [3, 7], [3, 3]]]}
    (folder / "land.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"detail": "fractal"}, "geometry": land}]}), encoding="utf-8")

    class Flat:  # 1 degree = 40 px, from a corner
        def __init__(self, x0, y0):
            self.x0, self.y0 = x0, y0

        def arr(self, a):
            return np.column_stack([(a[:, 0] - self.x0) * 40, (self.y0 - a[:, 1]) * 40])

        def __call__(self, lon, lat):
            return float((lon - self.x0) * 40), float((self.y0 - lat) * 40)

        def inverse(self, px, py):
            return self.x0 + px / 40, self.y0 - py / 40

    pal = STYLES["colour"]
    whole, *_ = draw_world(Flat(1, 9), 320, 320, "lake", pal, 1, 2.0, cell_px=40, wobble=False)
    cut, *_ = draw_world(Flat(4, 9), 120, 320, "lake", pal, 1, 2.0, cell_px=40, wobble=False)
    a = np.asarray(whole.convert("RGB"))[200, 200]  # the lake's middle (lon 6, lat 4) in each
    b = np.asarray(cut.convert("RGB"))[200, 80]
    assert np.abs(a.astype(int) - b.astype(int)).max() <= 3
    party_map._split.cache_clear()
    get_settings.cache_clear()


def test_the_world_round_keeps_out_of_the_regions_map_and_is_mostly_sea(small):
    from shapely.geometry import box
    from shapely.ops import unary_union
    d = small["meta"]["dir"]
    land = unary_union([shape(f["geometry"]) for f in json.loads((d / "land.geojson").read_text())["features"]])
    w, s, e, n = outer.region_frame(small["folder"])
    assert (w, s, e, n) == tuple(small["raw"]["mapCoordinates"][k] for k in ("lonW", "latS", "lonE", "latN"))
    assert not land.intersects(box(w, s, e, n))  # the region's whole map is the region's
    lon0, lat0 = small["raw"]["mapCoordinates"]["lonW"], 0  # the shrunk planet: PLANET_KM round the region
    km2 = lambda g: sum(p.area * 111.32 ** 2 * math.cos(math.radians(p.centroid.y))  # noqa: E731
                        for p in getattr(g, "geoms", [g]))
    planet_km2 = outer.PLANET_KM[0] * outer.PLANET_KM[1]
    assert km2(land) / planet_km2 < 0.42  # was about half land; Earth is under a third
    assert json.loads((d / "meta.json").read_text())["version"] == outer.VERSION


def test_an_older_world_round_is_made_again(small, monkeypatch):
    folder = small["folder"]
    assert outer.made(folder) and outer.ready(folder)
    monkeypatch.setattr(outer, "VERSION", outer.VERSION + 1)
    assert not outer.made(folder) and outer.ready(folder) is None  # stale: not drawn from, tiles not kept
    from config import get_settings
    assert outer.pending(folder) == get_settings().atlas_outer_world
