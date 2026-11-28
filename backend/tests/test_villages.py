"""Villages and hamlets on the atlas (#72): map only, made from the atlas layers."""
import json
import math

import pytest
from shapely.geometry import Point, shape

from atlas import cartography as carto
from atlas.azgaar import AzgaarWorld
from atlas.sample_world import generate
from atlas.villages import HAMLET_KM, MIN_GAP_KM, TOWN_CLEAR_KM, ensure_villages, find_villages, syllables
from wizard.builder import REGION_SIZES


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    root = tmp_path_factory.mktemp("villages")
    raw = generate(7, land="continents", climate="temperate", n_states=4, **REGION_SIZES["small"])
    p = root / "w.json"
    p.write_text(json.dumps(raw), encoding="utf-8")
    w = AzgaarWorld.load(p, "village-test")
    return w, w.layers(detail=False), root


def test_names_split_into_syllables():
    assert syllables("Halfordthorp") == ["hal", "ford", "thorp"]
    assert syllables("Brinstead") == ["brin", "stead"]
    assert syllables("Thorpmere") == ["thorp", "mere"]
    assert syllables("Katoki") == ["ka", "to", "ki"]
    assert syllables("") == []


def test_villages_sit_on_land_apart_and_clear_of_towns(world):
    w, layers, _ = world
    vs = layers["villages"]["features"]
    assert len(vs) > len(layers["burgs"]["features"])  # more villages than towns
    assert {f["properties"]["kind"] for f in vs} == {"village", "hamlet"}
    land = shape(layers["land"]["features"][0]["geometry"]).buffer(0.01)
    lat0 = (land.bounds[1] + land.bounds[3]) / 2
    kx, ky = math.cos(math.radians(lat0)) * 111.32, 111.32
    pts = [(f["geometry"]["coordinates"][0] * kx, f["geometry"]["coordinates"][1] * ky) for f in vs]
    towns = [(f["geometry"]["coordinates"][0] * kx, f["geometry"]["coordinates"][1] * ky)
             for f in layers["burgs"]["features"]]
    assert all(land.contains(Point(f["geometry"]["coordinates"])) for f in vs)
    for i, a in enumerate(pts[:300]):
        assert min(math.dist(a, b) for j, b in enumerate(pts) if j != i) >= MIN_GAP_KM - 0.2
        assert min(math.dist(a, t) for t in towns) >= TOWN_CLEAR_KM - 0.2


def test_villages_are_not_a_lattice(world):
    """Settled vales and empty wilds, crowding along roads and rivers, hamlets huddled by villages: the spacing
    varies a lot (an even, lattice-like spread varies by about a quarter)."""
    import numpy as np
    _, layers, _ = world
    vs = layers["villages"]["features"]
    lat0 = np.mean([f["geometry"]["coordinates"][1] for f in vs])
    xy = np.array([f["geometry"]["coordinates"] for f in vs]) * [math.cos(math.radians(lat0)) * 111.32, 111.32]
    d = np.hypot(xy[:, None, 0] - xy[None, :, 0], xy[:, None, 1] - xy[None, :, 1])
    np.fill_diagonal(d, np.inf)
    nn = d.min(axis=1)
    assert nn.std() / nn.mean() > 0.45
    villages = [i for i, f in enumerate(vs) if f["properties"]["kind"] == "village"]
    huddled = sum(1 for i, f in enumerate(vs) if f["properties"]["kind"] == "hamlet"
                  and min(d[i][j] for j in villages) <= HAMLET_KM[1] + 0.05)
    assert huddled >= 0.1 * len(villages)


def test_village_names_are_new_and_from_the_land(world):
    _, layers, _ = world
    vs = layers["villages"]["features"]
    names = [f["properties"]["name"] for f in vs]
    towns = {f["properties"]["name"].lower() for f in layers["burgs"]["features"]}
    assert len(set(names)) == len(names) and not {n.lower() for n in names} & towns
    town_sylls = {s for t in towns for s in syllables(t)}
    for n in names[:200]:  # every piece of a village's name comes from a town's name
        assert "".join(syllables(n)) == n.lower()
        assert any(n.lower().startswith(s) for s in town_sylls)
    near = [f["properties"] for f in vs if f["properties"]["near"]]
    assert near and all(p["near"].lower() in towns and p["near_km"] >= TOWN_CLEAR_KM - 0.2 for p in near)


def test_same_layers_same_villages_and_older_atlases_get_them(world):
    w, layers, root = world
    again = find_villages(layers, carto.seed_of("villages", w.slug))
    assert again == layers["villages"]["features"]
    folder = root / "old-atlas"
    folder.mkdir()
    for name in ("relief", "burgs", "roads", "rivers", "land"):  # an import from before villages
        (folder / f"{name}.geojson").write_text(json.dumps(layers[name]), encoding="utf-8")
    out = ensure_villages(folder, w.slug)
    assert json.loads(out.read_text(encoding="utf-8"))["features"] == layers["villages"]["features"]
    assert ensure_villages(root / "empty", "x") is None


def test_over_the_cap_villages_thin_out_everywhere(world, monkeypatch):
    import numpy as np
    import atlas.villages as V
    w, layers, _ = world
    full = layers["villages"]["features"]
    monkeypatch.setattr(V, "MAX_VILLAGES", len(full) // 2)
    few = find_villages(layers, carto.seed_of("villages", w.slug))
    assert len(few) <= len(full) // 2

    def gaps(fs):
        xy = np.array([f["geometry"]["coordinates"] for f in fs])
        d = np.hypot(xy[:, None, 0] - xy[None, :, 0], xy[:, None, 1] - xy[None, :, 1])
        np.fill_diagonal(d, np.inf)
        return d.min(axis=1)

    assert np.median(gaps(few)) > np.median(gaps(full))  # spaced further apart, not just the best half kept


def test_parchment_tiles_draw_villages_close_in(tmp_path, monkeypatch, world):
    import numpy as np
    from PIL import Image
    import io
    w, layers, _ = world
    monkeypatch.setenv("ATLAS_DIR", str(tmp_path))
    from config import get_settings
    get_settings.cache_clear()
    try:
        from atlas import parchment
        from atlas.service import atlas_path
        folder = atlas_path("village-tiles")
        folder.mkdir(parents=True)
        for name, fc in layers.items():
            (folder / f"{name}.geojson").write_text(json.dumps(fc), encoding="utf-8")
        v = next(f for f in layers["villages"]["features"] if f["properties"]["kind"] == "village")
        lon, lat = v["geometry"]["coordinates"]
        z = parchment.VILLAGES_FROM
        n = 2 ** z
        x, y = int((lon + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
        with_v = np.asarray(Image.open(io.BytesIO(parchment._draw("village-tiles", z, x, y, "ink")[0])).convert("L"), float)
        (folder / "villages.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": []}))
        parchment._region.cache_clear()
        without = np.asarray(Image.open(io.BytesIO(parchment._draw("village-tiles", z, x, y, "ink")[0])).convert("L"), float)
        assert np.abs(with_v - without).mean() > 0.05  # the village (and its clearing) is drawn
        assert (with_v < 80).sum() > (without < 80).sum()  # more ink
    finally:
        parchment._region.cache_clear()
        get_settings.cache_clear()
