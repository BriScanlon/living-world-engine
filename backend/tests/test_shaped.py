"""Shaped lands (atlas.shaped): the DM's own country drawn into the world round a region, laid out as their notes say.

Runs on a shrunk planet (as tests/test_outer.py does) so a whole world is made in seconds."""
import json
import math

import numpy as np
import pytest

from atlas import outer, shaped
from atlas.sample_world import generate
from wizard.builder import REGION_SIZES

LAND = {"name": "Testland", "size_km": [2400, 2000], "rain": 1.0,
        "mountains": {"side": "north", "depth": 0.3, "gap": "east"},
        "river": {"name": "Silver River", "from": "west", "to": "east"},
        "coast": {"side": "east", "at": 0.7, "sea_km": 600},
        "desert": {"side": "south"}, "highlands": {"side": "west"},
        "syllables": ["xian", "zheng", "feng", "yuan", "lian", "cheng", "bai", "shun"],
        "states": [{"name": "Testland", "fullName": "Empire of Testland", "capital": "Capitol"},
                   {"name": "Hold", "fullName": "Kingdom of the Hold", "where": "mountains", "capital": "Deephold",
                    "syllables": ["dur", "grim", "bar", "kar"]}],
        "places": [{"name": "Capitol", "at": [0.0, 0.2], "kind": "capital"},
                   {"name": "Deephold", "at": [-0.1, 0.8]},
                   {"name": "Saltmouth", "at": [0.66, 0.0], "kind": "port"}]}


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setattr(outer, "PLANET_KM", (14000.0, 8000.0))
    mp.setattr(outer, "CELL_KM", 140.0)
    mp.setattr(outer, "MAX_TOWNS", 120)
    mp.setattr(outer, "N_STATES", 6)
    mp.setattr(outer, "NOISE_SCALE", 3.0)
    raw = generate(11, land="continents", climate="temperate", n_states=3, **REGION_SIZES["small"])
    from atlas.azgaar import AzgaarWorld
    folder = tmp_path_factory.mktemp("shaped")
    p = folder / "w.json"
    p.write_text(json.dumps(raw), encoding="utf-8")
    land_fc = AzgaarWorld.load(p, "shaped-test").layers(detail=False)["land"]
    x0, y0, x1, y1 = outer.region_land(land_fc).bounds
    spec = {**LAND, "centre": [round(x1 + 32, 2), 12.0]}  # well inside the shrunk planet (it ends at 36 degrees)
    plain, _ = outer.generate_world(land_fc, "shaped-test")
    given = json.loads(json.dumps(spec))
    world, carve = outer.generate_world(land_fc, "shaped-test", lands=[spec])
    yield {"plain": plain, "world": world, "carve": carve, "spec": spec, "land_fc": land_fc, "folder": folder,
           "given": given}
    mp.undo()


def _cells(raw):
    mc, info = raw["mapCoordinates"], raw["info"]
    cells = raw["pack"]["cells"]
    lon = np.array([mc["lonW"] + c["p"][0] / info["width"] * mc["lonT"] for c in cells])
    lat = np.array([mc["latN"] - c["p"][1] / info["height"] * mc["latT"] for c in cells])
    return cells, lon, lat


def test_the_land_is_laid_out_as_described(made):
    cells, lon, lat = _cells(made["world"])
    land = shaped.Land(made["spec"], 0)
    u, v = land.uv(lon, lat)
    h = np.array([c["h"] for c in cells])
    biome = np.array([c["biome"] for c in cells])
    box = (np.abs(u) < 0.8) & (np.abs(v) < 0.8)
    north = box & (v > 0.55) & (u < 0.5)
    assert north.any() and np.median(h[north]) >= 60                       # a mountain wall along the north
    assert (biome[north] >= 9).any()                                        # snow or tundra on its heights
    east = (np.abs(v) < 0.6) & (u > 0.95) & (u < 1.2)
    assert east.any() and (h[east] < 20).mean() > 0.8                       # sea past the eastern coast
    south = box & (v < -0.6) & (h >= 20)
    middle = box & (np.abs(v) < 0.3) & (np.abs(u) < 0.5) & (h >= 20)
    assert (biome[south] == 1).mean() > 0.5                                 # desert to the south
    assert np.isin(biome[middle], [4, 5, 6, 8]).mean() > 0.6                # a green heartland


def test_its_realms_towns_and_river_bear_its_names(made):
    pack = made["world"]["pack"]
    states = {s["name"]: s for s in pack["states"] if isinstance(s, dict) and not s.get("removed")}
    assert states["Testland"]["fullName"] == "Empire of Testland" and "Hold" in states
    burgs = {b["name"]: b for b in pack["burgs"] if isinstance(b, dict)}
    cap = burgs["Capitol"]
    assert cap["capital"] and states["Testland"]["capital"] == cap["i"]
    assert burgs["Deephold"]["capital"] and burgs["Deephold"]["state"] == states["Hold"]["i"]
    cells, lon, lat = _cells(made["world"])
    land = shaped.Land(made["spec"], 0)
    want = land.lonlat(0.0, 0.2)
    got = (lon[cap["cell"]], lat[cap["cell"]])
    assert math.dist(want, got) * 111 < 300                                  # where the notes put it
    tongue = set(LAND["syllables"])
    towns = [b for b in burgs.values() if b.get("state") == states["Testland"]["i"]
             and b["name"] not in ("Capitol", "Saltmouth")]
    assert towns and all(any(b["name"].lower().startswith(s) for s in tongue) for b in towns)  # its own tongue
    rivers = [r for r in pack["rivers"] if isinstance(r, dict) and r.get("named")]
    assert [r["name"] for r in rivers] == ["Silver River"]
    mouth = rivers[0]["cells"][-1]
    assert land.uv(lon[mouth], lat[mouth])[0] > 0.3                         # it runs out to the east


def test_the_regions_sea_and_everything_else_are_left_alone(made):
    p_cells, lon, lat = _cells(made["plain"])
    s_cells, _, _ = _cells(made["world"])
    land = shaped.Land(made["spec"], 0)
    u, v = land.uv(lon, lat)
    far = (np.abs(u) > 2.5) | (np.abs(v) > 2.5)
    near_region = made["carve"].ring_km(lon, lat, ragged=False) < outer.HARD_RING_KM
    hp, hs = np.array([c["h"] for c in p_cells]), np.array([c["h"] for c in s_cells])
    assert (hs[near_region] < 20).all()                                      # the region's own sea always wins
    assert (hp[far] == hs[far]).mean() > 0.97                                # heights far away are as they were


def test_the_world_is_made_again_when_its_lands_change(tmp_path):
    (tmp_path / "outer").mkdir()
    (tmp_path / "outer" / "meta.json").write_text(json.dumps({"version": outer.VERSION}), encoding="utf-8")
    assert outer.made(tmp_path)                                              # no lands: as before
    (tmp_path / shaped.FILE).write_text(json.dumps({"lands": [LAND]}), encoding="utf-8")
    assert not outer.made(tmp_path)                                          # lands added: made again
    meta = {"version": outer.VERSION, "lands": shaped.stamp(shaped.load(tmp_path))}
    (tmp_path / "outer" / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    assert outer.made(tmp_path)


def test_tiles_wait_for_blocks_that_have_no_frame_yet(tmp_path, monkeypatch):
    """A world round the region made again (new lands) has no frame for a while: tiles drawn then aren't final."""
    from atlas import blockrun
    from config import get_settings
    (tmp_path / "outer").mkdir()
    (tmp_path / "outer" / "meta.json").write_text(json.dumps({"version": outer.VERSION}), encoding="utf-8")
    monkeypatch.setenv("ATLAS_OUTER_WORLD", "true")
    monkeypatch.setenv("ATLAS_WORLD_BLOCKS", "true")
    get_settings.cache_clear()
    try:
        assert blockrun.blocks_at(tmp_path, (0, 0, 1, 1))["pending"]
        monkeypatch.setenv("ATLAS_WORLD_BLOCKS", "false")
        get_settings.cache_clear()
        assert not blockrun.blocks_at(tmp_path, (0, 0, 1, 1))["pending"]  # no blocks coming: the coarse world is final
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_new_lands_are_new_blocks_to_make(tmp_path):
    from atlas import blockrun
    before = blockrun._key(tmp_path)
    (tmp_path / shaped.FILE).write_text(json.dumps({"lands": [LAND]}), encoding="utf-8")
    assert blockrun._key(tmp_path) != before  # a finished build of the old lands doesn't stop the new one


def test_a_world_made_while_someone_waits_goes_on_to_its_blocks(tmp_path, monkeypatch):
    from atlas import blockrun
    from config import get_settings
    started = []

    def fake_build(folder, slug):
        (folder / "outer").mkdir(exist_ok=True)
        (folder / "outer" / "meta.json").write_text(json.dumps({"version": outer.VERSION}), encoding="utf-8")

    monkeypatch.setenv("ATLAS_OUTER_WORLD", "true")
    get_settings.cache_clear()
    monkeypatch.setattr(outer, "build", fake_build)
    monkeypatch.setattr(blockrun, "start", lambda folder, slug: started.append(slug) or True)
    try:
        assert outer.ensure(tmp_path, "w", wait=True) is not None
        assert started == ["w"]  # the parchment warmer waits for the world, and nothing else would start its blocks
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_making_the_world_leaves_the_lands_as_given(made):
    """outer.build stamps the file's lands: if making them changed them, the world would never count as made."""
    assert made["spec"] == made["given"]
    assert shaped.stamp([made["spec"]]) == shaped.stamp([made["given"]])


def test_a_helper_loads_the_frame_it_was_sent_without_the_lands_file(tmp_path, monkeypatch):
    """Helpers get frame.json + frame.npz only: a frame made under lands must still load there."""
    from atlas import blocks
    out = tmp_path / "outer"
    out.mkdir()
    arrays = {k: np.zeros(1) for k in blocks.ARRAYS}
    np.savez(out / "frame.npz", **arrays)
    meta = {"version": blocks.FRAME_VERSION, "lands": {"stamp": shaped.stamp([LAND])}}
    (out / "frame.json").write_text(json.dumps({"meta": meta, "rivers": [], "routes": [], "states": [],
                                                "capitals": [], "blocks": []}), encoding="utf-8")
    assert blocks.load(out) is None                     # on the engine, with no lands.json: made under other lands
    assert blocks.load(out, lands=False) is not None    # on a helper: the frame it was sent
    (tmp_path / shaped.FILE).write_text(json.dumps({"lands": [LAND]}), encoding="utf-8")
    assert blocks.load(out) is not None
