"""The battle-map worker's pure-Python parts: condition from words, the window cut from a plan, the job API (with the
Blender and painting stages stubbed: they need Blender and ComfyUI)."""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from battlemap import condition, prep  # noqa: E402


def town() -> dict:
    """An invented little walled town: a square with houses round it, two roads, a wall with a gate gap."""
    houses = []
    for i in range(-3, 4):
        for side in (-1, 1):
            x, y = i * 9, side * 22
            houses.append([[[x - 4, y - 4], [x + 4, y - 4], [x + 4, y + 4], [x - 4, y + 4], [x - 4, y - 4]]])
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "id": "values", "roadWidth": 8, "generator": "test"},
        {"type": "Polygon", "id": "earth", "coordinates": [[[-400, -400], [400, -400], [400, 400], [-400, 400],
                                                            [-400, -400]]]},
        {"type": "GeometryCollection", "id": "roads", "geometries": [
            {"type": "LineString", "width": 6, "coordinates": [[-200, 0], [200, 0]]},
            {"type": "LineString", "width": 6, "coordinates": [[0, -200], [0, 200]]}]},
        {"type": "GeometryCollection", "id": "walls", "geometries": [
            {"type": "Polygon", "width": 4, "coordinates": [[[-60, -60], [60, -60], [60, 60], [-60, 60], [-60, -60]]]}]},
        {"type": "MultiPolygon", "id": "buildings", "coordinates": houses},
        {"type": "MultiPolygon", "id": "squares", "coordinates": [[[[-12, -12], [12, -12], [12, 12], [-12, 12],
                                                                    [-12, -12]]]]},
    ]}


@pytest.mark.parametrize("text,level", [
    ("A royal palace, its courtyards gleaming", "pristine"),
    ("An old fishing harbour, damp and tired", "worn"),
    ("The abandoned keep of a forgotten lord, crumbling", "overgrown"),
    ("A market town on the river", "kept"),
    ("Grassland beside a road. Known in these wilds: a wolf pack (5)", "kept"),  # a brief's wilds: no ruin
    ("A desert port, sun-baked", "kept"),  # the climate, not neglect
    ("The gardens have gone wild", "overgrown"),
    (None, "kept"),
])
def test_condition_comes_from_the_words(text, level):
    assert condition.from_text(text) == level


def test_every_level_is_complete_and_wear_grows():
    levels = list(condition.LEVELS)
    assert levels == ["pristine", "kept", "worn", "overgrown"]
    for k in ("grime", "moss", "ivy", "weeds"):
        vals = [condition.LEVELS[lv][k] for lv in levels]
        assert vals == sorted(vals), k
    assert condition.get("nonsense") == {**condition.LEVELS["kept"], "dust": 0.0}


@pytest.mark.parametrize("level", list(condition.LEVELS))
def test_dry_country_wears_dusty_not_green(level):
    dry, wet, temperate = (condition.get(level, c) for c in ("dry", "wet", "temperate"))
    assert dry["moss"] == dry["ivy"] == 0 and dry["dust"] == 1 and temperate["dust"] == 0
    assert dry["weeds"] < temperate["weeds"] and dry["grime"] == temperate["grime"]  # as worn, just not green
    for word in ("moss", "ivy"):
        assert word not in dry["say"] and word in dry["avoid"]
    assert wet["moss"] >= temperate["moss"] and wet["ivy"] >= temperate["ivy"]
    assert condition.get(level, None) == condition.get(level, "temperate") == condition.get(level, "nonsense")


def test_a_window_is_cut_round_the_square(tmp_path):
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(town()))
    out = prep.prepare(str(plan), str(tmp_path / "w.json"), at="market", size="40x28", condition="worn")
    assert out["squares_wh"] == [40, 28] and out["size"] == pytest.approx([40 * 1.524, 28 * 1.524])
    assert out["condition"] == "worn" and out["kind"] == "village"  # under 150 houses: a village's look
    assert out["houses"] and out["squares"]
    assert Path(out["shore_png"]).exists()
    again = json.loads((tmp_path / "w.json").read_text())
    assert again["condition"] == "worn"


def test_condition_from_the_description_and_weeds_with_it(tmp_path):
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(town()))
    kept = prep.prepare(str(plan), str(tmp_path / "a.json"), at="market", describe="a busy market town")
    wild = prep.prepare(str(plan), str(tmp_path / "b.json"), at="market", describe="long abandoned, overgrown")
    assert kept["condition"] == "kept" and wild["condition"] == "overgrown"
    assert len(wild["tufts"]) > len(kept["tufts"])
    dry = prep.prepare(str(plan), str(tmp_path / "c.json"), at="market", describe="long abandoned, overgrown",
                       climate="dry")
    assert kept["climate"] == "temperate" and dry["climate"] == "dry"
    assert len(dry["tufts"]) < len(wild["tufts"])  # neglected in dry country: sparse scrub, not a meadow
    assert dry["drifts"] and not wild["drifts"] and not kept["drifts"]  # sand blown in: only dry and neglected
    assert not any(k == "flowers" for *_, k in dry["tufts"])  # no meadow flowers there, scrub instead


def test_a_plan_on_the_globe_is_centred_by_lon_lat(tmp_path):
    lon0, lat0 = 10.0, 45.0
    k = 111320 * math.cos(math.radians(lat0))
    sq = [[(x / k + lon0, y / 110574 + lat0) for x, y in ring] for ring in
          [[(88, 88), (112, 88), (112, 112), (88, 112), (88, 88)]]]
    plan = {"type": "FeatureCollection", "properties": {"anchor": [lon0, lat0]}, "features": [
        {"type": "Feature", "properties": {"layer": "squares"}, "geometry": {"type": "Polygon", "coordinates": sq}}]}
    p = tmp_path / "globe.json"
    p.write_text(json.dumps(plan))
    out = prep.prepare(str(p), str(tmp_path / "w.json"), at=f"lonlat:{lon0 + 100 / k},{lat0 + 100 / 110574}",
                       size="20x20")
    assert out["centre"] == pytest.approx([100, 100], abs=0.01)
    assert out["squares"]  # the square is right under the window's centre


def test_the_worker_runs_a_job_through_its_stages(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from PIL import Image

    from battlemap import worker
    monkeypatch.setattr(worker, "WORK", tmp_path)

    def fake_blender(cmd, **kw):  # writes the render Blender would have made
        Image.new("RGB", (280, 196), (120, 110, 90)).save(cmd[cmd.index("--") + 2])
        return type("R", (), {"returncode": 0})()

    monkeypatch.setattr(worker.subprocess, "run", fake_blender)
    monkeypatch.setattr(worker.paint, "reachable", lambda url=None: False)  # no painter: the render is used as is
    with TestClient(worker.app) as client:
        assert client.post("/jobs", json={"plan": {"nope": 1}}).status_code == 400
        assert client.post("/jobs", json={"plan": town(), "condition": "shiny"}).status_code == 400
        assert client.post("/jobs", json={"plan": town(), "climate": "soggy"}).status_code == 400
        jid = client.post("/jobs", json={"plan": town(), "at": "market", "description": "crumbling and abandoned",
                                         "climate": "dry", "title": "Test Square"}).json()["id"]
        for _ in range(200):
            job = client.get(f"/jobs/{jid}").json()
            if job["status"] in ("done", "error"):
                break
            time.sleep(0.05)
        assert job["status"] == "done", job
        assert job["condition"] == "overgrown" and job["painted"] is False and job["px_per_square"] == 70
        assert job["climate"] == "dry"
        r = client.get(f"/jobs/{jid}/image")
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"


def test_the_worker_key_is_checked(monkeypatch):
    from fastapi.testclient import TestClient

    from battlemap import worker
    monkeypatch.setattr(worker, "KEY", "s3cret")
    with TestClient(worker.app) as client:
        assert client.get("/jobs/x").status_code == 401
        assert client.get("/jobs/x", headers={"X-Battlemap-Key": "s3cret"}).status_code == 404
        assert client.get("/health").status_code == 200


ROOFS, WALLS = condition.ROOF_KINDS, condition.WALL_KINDS


@pytest.mark.parametrize("climate", list(condition.CLIMATES))
def test_every_climate_says_what_its_houses_are_built_of(climate):
    b = condition.buildings(climate)
    assert set(b["town"]) <= ROOFS and set(b["village"]) <= ROOFS and set(b["walls"]) <= WALLS
    assert all(w > 0 for w in [*b["town"].values(), *b["village"].values()]) and b["walls"]
    assert condition.buildings(None) == condition.buildings("nonsense") == condition.BUILDINGS["temperate"]


def test_houses_follow_the_climate():
    dry, wet, cold = (condition.buildings(c) for c in ("dry", "wet", "cold"))
    assert "flat" in dry["town"] and not dry["town"].get("thatch")          # little straw in dry country
    assert "flat" not in wet["town"] and wet["village"]["thatch"] > 0       # steep thatch where it pours
    assert "turf" in cold["village"] and "logs" in cold["walls"]
    warm = condition.buildings("warm")  # whitewash everywhere hot; terracotta in Mediterranean country, flat in desert
    for b in (dry, warm):
        assert b["walls"].count("limewash") > len(b["walls"]) / 2
    assert max(warm["town"], key=warm["town"].get) == "clay" and max(dry["town"], key=dry["town"].get) == "flat"
    for level in condition.LEVELS:  # no ivy in the north: not in the words either
        assert "ivy" not in condition.get(level, "cold")["say"] and condition.get(level, "cold")["ivy"] == 0


@pytest.mark.parametrize("climate", list(condition.CLIMATES))
def test_every_climate_shapes_its_houses(climate):
    st = condition.buildings(climate)["style"]
    assert {"pitch", "eaves", "height", "chimney", "smoke_hole", "dormers", "crossed", "dome", "dome_m2", "terrace",
            "temple"} <= set(st)
    assert st["pitch"][0] <= st["pitch"][1] and st["height"][0] <= st["height"][1] and st["eaves"] >= 0
    assert all(0 <= st[k] <= 1 for k in ("chimney", "smoke_hole", "dormers", "crossed", "dome", "terrace"))
    assert st["temple"]["walls"] in WALLS and st["temple"]["roof"] in ROOFS
    assert st["temple"]["crown"] in ("dome", "spire", "tiers", "none")
    if st["dome"] or st["terrace"]:  # domes and terraces sit on flat roofs: only where they are built
        assert "flat" in condition.buildings(climate)["town"]


@pytest.mark.parametrize("people", list(condition.PEOPLES))
def test_every_people_builds_its_own_way(people):
    b = condition.buildings("temperate", people)
    st = condition.style(b)
    assert set(b["town"]) <= ROOFS and set(b["village"]) <= ROOFS and set(b["walls"]) <= WALLS and b["say"]
    assert set(st["shapes"]) <= condition.SHAPES and all(w > 0 for w in st["shapes"].values())
    assert all(0 <= st[k] <= 1 for k in ("chimney", "smoke_hole", "stilts", "tiers", "turret", "pipes", "forge"))
    assert st["temple"]["walls"] in WALLS and st["temple"]["roof"] in ROOFS
    assert b["town"] == condition.buildings("dry", people)["town"]  # theirs whatever the climate


@pytest.mark.parametrize("culture", list(condition.CULTURES))
def test_every_culture_shifts_the_mix(culture):
    b, base = condition.buildings("temperate", None, culture), condition.buildings("temperate")
    assert set(b["town"]) <= ROOFS and set(b["walls"]) <= WALLS and set(b["walls"]) >= set(base["walls"])
    assert set(condition.style(b)["shapes"]) <= condition.SHAPES


def test_a_culture_and_a_people_together():
    b = condition.buildings("temperate", "dwarf", "highland")
    assert b["town"]["stoneslate"] > condition.PEOPLES["dwarf"]["town"]["stoneslate"]
    assert condition.style(condition.buildings("dry", None, "nomadic"))["shapes"]["tent"] > 0
    assert condition.buildings("temperate", "nobody", "nothing") is condition.BUILDINGS["temperate"]


def test_elf_words_pick_the_right_elves():
    """The Realms' "grey elf" is a moon elf; sun and gold elves are its high elves; an elven mages' tower is elven."""
    assert [condition.people_from(t) for t in (
        "a grey elf enclave", "Gray elves keep it", "silver elves", "the moon-elven vale", "eladrin court",
        "sun elf palace", "gold elves", "high elven spires", "wood elves", "an elven village", "the elven mages' tower",
        "a wizard's academy", "the volcanic citadel of Skyhold")] == [
        "moon_elf", "moon_elf", "moon_elf", "moon_elf", "moon_elf", "high_elf", "high_elf", "high_elf", "wood_elf",
        "wood_elf", "wood_elf", "arcane", "volcanic_citadel"]


def test_a_volcanic_citadel_is_cut_stone_under_flat_roofs():
    b = condition.buildings("cold", "volcanic_citadel")
    assert max(b["town"], key=b["town"].get) in condition.FLAT_ROOFS and "thatch" not in b["town"]
    assert set(b["walls"]) <= {"granite", "stone"} and condition.style(b)["paving"] == "basalt"
    assert "hot spring" in b["say"] and "thatch" in b["avoid"]


def test_districts_afford_the_dear_or_the_cheap():
    assert [condition.district_of(n) for n in ("Castle Hill", "Free Mire", "The Harbour", None)] ==         ["rich", "poor", "ordinary", "ordinary"]
    mix = {"slate": 1, "thatch": 1}
    rich, poor = condition.afford(mix, "rich"), condition.afford(mix, "poor")
    assert rich["slate"] > rich["thatch"] and poor["thatch"] > poor["slate"]
    assert condition.afford(mix, None) == mix
    assert condition.DEAR.isdisjoint(condition.CHEAP) and condition.DEAR | condition.CHEAP <= ROOFS | WALLS


def test_what_people_keep_beside_their_houses():
    naval, hunting = (condition.style(condition.buildings("temperate", None, c)) for c in ("naval", "hunting"))
    assert naval["nets"] > 0 and hunting["racks"] > 0
    # a lake town builds on stilts only near water; a lizardfolk village everywhere
    assert condition.style(condition.buildings("temperate", None, "lake"))["stilts"] < condition.STILTS_ALWAYS
    assert condition.style(condition.buildings("wet", "lizardfolk"))["stilts"] >= condition.STILTS_ALWAYS


def test_overlapping_windows_agree_where_they_overlap(tmp_path):
    """Two maps a little apart build the same houses (a big block split into the same plots), trees and tufts where
    they overlap: everything is chosen by where it is, not by the window."""
    plan_ = town()
    plan_["features"][4]["coordinates"].append([[[20, 30], [52, 30], [52, 50], [20, 50], [20, 30]]])  # a block to split
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(plan_))
    a = prep.prepare(str(plan), str(tmp_path / "a.json"), at="0,10", describe="long abandoned, overgrown")
    b = prep.prepare(str(plan), str(tmp_path / "b.json"), at="25,20", describe="long abandoned, overgrown")

    def world(w, pts):
        return {(round(x + w["centre"][0], 2), round(y + w["centre"][1], 2)) for x, y in pts}

    def centroids(w):
        return world(w, [(sum(p[0] for p in r[0]) / len(r[0]), sum(p[1] for p in r[0]) / len(r[0])) for r in w["houses"]])

    both = (-3.5, 0.7, 28.5, 29.3)  # well inside both frames (world metres)

    def inside(pts):
        return {p for p in pts if both[0] < p[0] < both[2] and both[1] < p[1] < both[3]}
    assert inside(centroids(a)) and inside(centroids(a)) == inside(centroids(b))
    ta, tb = (inside(world(w, [t[:2] for t in w["tufts"]])) for w in (a, b))
    assert ta and ta == tb
    # a house the frame cuts is kept whole, so it is roofed as it stands
    assert any(max(p[0] for p in r[0]) > a["size"][0] / 2 + 4 for r in a["houses"])
    assert len(a["house_districts"]) == len(a["houses"])


def test_open_country_maps_next_door_scatter_alike(tmp_path):
    """Open country's plan is anchored at its own spot, so each map had its own frame: its tufts and patches were
    seeded there, and two maps showing the same meadow scattered it differently (a seam where one's paint met the
    other's). Seeded in the world's frame (prep.world_at), they agree, plan or no plan."""
    lon, lat = 9.9086, 36.9321
    k = 111320 * math.cos(math.radians(36.875))  # the band's middle, as world_at
    windows = []
    road = [[lon - 0.002, lat - 0.0005], [lon + 0.002, lat + 0.0005]]  # one road through both
    for i, (lo, la) in enumerate(((lon, lat), (lon + 50 / k, lat + 9 / 110574))):  # 50 m east, 9 m north
        plan = {"type": "FeatureCollection", "properties": {"anchor": [lo, la]}, "features": [
            {"type": "Feature", "geometry": {"type": "LineString", "coordinates": road},
             "properties": {"layer": "roads", "width": 3.0}}]}
        path = tmp_path / f"wild{i}.json"
        path.write_text(json.dumps(plan))
        windows.append(prep.prepare(str(path), str(tmp_path / f"w{i}.json"), at=f"lonlat:{lo},{la}",
                                    describe="long abandoned, overgrown"))
    a, b = windows
    assert a["world"] != b["world"] and a["centre"] == b["centre"] == [0.0, 0.0]  # each plan round its own spot

    def world(w):
        return {(round(x + w["world"][0], 1), round(y + w["world"][1], 1)) for x, y, _ in w["tufts"]}

    both = (a["world"][0] + 21, a["world"][1] - 10, a["world"][0] + 29, a["world"][1] + 10)  # in both frames

    def inside(pts):
        return {p for p in pts if both[0] < p[0] < both[2] and both[1] < p[1] < both[3]}
    ta, tb = inside(world(a)), inside(world(b))
    assert len(ta) > 15 and ta == tb


def test_world_frame_is_shared_across_a_band():
    """Two spots a tile apart in one band are as far apart in the world's frame as on the ground; small numbers."""
    a, b = prep.world_at(9.9086, 36.9321), prep.world_at(9.9086 + 0.0006846, 36.9321 + 0.000386)
    k = 111320 * math.cos(math.radians(36.875))
    assert abs((b[0] - a[0]) - 0.0006846 * k) < 0.01 and abs((b[1] - a[1]) - 0.000386 * 110574) < 0.01
    assert 0 <= a[0] < 0.25 * 111320 and 0 <= a[1] < 0.25 * 110574


def test_a_tile_is_painted_to_match_the_maps_next_door(tmp_path, monkeypatch):
    """A tile is rendered with a margin, its neighbours' pictures laid into that frame by their offsets and given to
    the painter; their paint is kept where they have it (fading into the new), the core is cut out as the map and
    the padded picture kept for the next tile."""
    import base64
    import io

    import numpy as np
    from fastapi.testclient import TestClient
    from PIL import Image

    from battlemap import paint, worker
    monkeypatch.setattr(worker, "WORK", tmp_path)
    px = worker.PX_PER_SQUARE

    def fake_blender(cmd, **kw):  # the render: plain grey, the padded frame's size
        w = json.loads(Path(cmd[-1]).read_text())
        Image.new("RGB", (w["squares_wh"][0] * px, w["squares_wh"][1] * px), (100, 100, 100)).save(cmd[cmd.index("--") + 2])
        return type("R", (), {"returncode": 0})()

    seen = {}

    def fake_paint(src, out, *, context=None, **kw):  # paints everything green, keeping the context as paint.run does
        im = np.full(np.asarray(Image.open(src)).shape, (40, 160, 40), float)
        if context is not None:
            seen["mask"] = context[1]
            F = paint.keep(context[1], 105)[..., None]
            im = im * (1 - F) + context[0] * F
        Image.fromarray(im.astype(np.uint8)).save(out)

    monkeypatch.setattr(worker.subprocess, "run", fake_blender)
    monkeypatch.setattr(worker.paint, "reachable", lambda url=None: True)
    monkeypatch.setattr(worker.paint, "paint", fake_paint)
    red = Image.new("RGB", (48 * px, 36 * px), (200, 20, 20))  # the padded tile to the east
    buf = io.BytesIO()
    red.save(buf, "JPEG")
    east = {"image": base64.b64encode(buf.getvalue()).decode(), "dx": 40 * 1.524, "dy": 0.0}
    with TestClient(worker.app) as client:
        jid = client.post("/jobs", json={"plan": town(), "at": "market", "margin": 4, "context": [east]}).json()["id"]
        for _ in range(200):
            job = client.get(f"/jobs/{jid}").json()
            if job["status"] in ("done", "error"):
                break
            time.sleep(0.05)
        assert job["status"] == "done", job
        assert job["squares"] == [40, 28] and job["margin"] == 4
        core = Image.open(io.BytesIO(client.get(f"/jobs/{jid}/image", params={"clean": "true"}).content))
        padded = Image.open(io.BytesIO(client.get(f"/jobs/{jid}/image", params={"padded": "true"}).content))
    assert core.size == (40 * px, 28 * px) and padded.size == (48 * px, 36 * px)
    m = seen["mask"]
    assert m[:, -px].all() and not m[:, px * 30].any()  # the east tile's padded picture reaches 8 squares in
    a = np.asarray(core).astype(int)
    assert a[14 * px, -2][0] > 150 > a[14 * px, -2][1]       # at the east edge: the neighbour's red, kept
    assert a[14 * px, 20 * px][1] > 120 > a[14 * px, 20 * px][0]  # in the middle: this map's own paint


def test_the_neighbours_paint_joins_ours_without_a_hazy_strip():
    """Their paint is kept inside where they have it and ours outside; across the band between, fine detail switches
    along a wavy line instead of fading, so the band keeps the detail of both (fading two paintings into each other
    left a hazy strip at every join) while colour still fades gently."""
    import argparse

    import numpy as np

    from battlemap import paint
    rng = np.random.default_rng(3)
    H, W = 400, 1000
    ours = 90 + rng.normal(0, 30, (H, W, 3))       # two textures as busy as each other, different in tone
    theirs = 160 + rng.normal(0, 30, (H, W, 3))
    M = np.zeros((H, W))
    M[:, 500:] = 1                                  # they painted the right half
    a = argparse.Namespace(window=None, seed=1, ramp=210)
    out = paint.join_neighbours(ours, (theirs, M), a)
    assert abs(out[:, :250].mean() - 90) < 2 and abs(out[:, 800:].mean() - 160) < 2  # ours, then theirs
    band = out[:, 560:660]                          # the middle of the band
    assert 100 < band.mean() < 150                  # colour fades through it
    fine = band - paint._blur(paint._blur(band))    # the detail left once the tone is taken away
    assert fine.std() > 0.8 * (ours - paint._blur(paint._blur(ours))).std()  # as sharp as either painting
    # the line wanders: the switch from ours to theirs isn't at one column in every row
    hold = paint.keep(M, 210)
    line = (hold + (paint._noise(H, W, paint.WOBBLE_PX, 1) - 0.5) * paint.WOBBLE) > 0.5
    starts = [int(np.argmax(r)) for r in line]
    assert max(starts) - min(starts) > 40


def test_keep_fades_into_the_new_paint():
    import numpy as np

    from battlemap import paint
    m = np.zeros((200, 400))
    m[:, 200:] = 1
    k = paint.keep(m, 80)
    assert k[100, 100] == 0 and k[100, 399] == 1 and 0 < k[100, 240] < 1  # none outside, all deep in, a fade between
    assert k[0, 399] == 1  # the frame's own edge is no edge


def test_a_roof_is_never_half_one_painting_and_half_another():
    import numpy as np

    from battlemap import paint
    wj = {"size": [40.0, 20.0], "houses": [[[[2, -3], [8, -3], [8, 3], [2, 3]]],      # all in the neighbour's paint
                                           [[[-4, -3], [1, -3], [1, 3], [-4, 3]]]]}  # half in it
    w, h = 400, 200  # 10 px a metre; the neighbour's paint covers x >= 0 m (the right half)
    m = np.zeros((h, w))
    m[:, 200:] = 1
    F = paint.by_house(paint.keep(m, 30), m, wj)
    assert F[100, 225] == 1 and F[100, 275] == 1  # the first house kept whole, even near the coverage's edge
    assert F[100, 205] == 0 and F[100, 170] == 0   # the second one all ours, even where they have paint
    assert F[20, 390] == 1                          # open ground deep in their paint: theirs


def test_houses_sharing_a_wall_are_not_built_through_each_other():
    """A plan's houses share walls and are a little skewed: each is squared up inside its own footprint, so the
    rectangles don't overlap the house next door (a rectangle round a skewed house did, by up to a third)."""
    from shapely.geometry import Polygon
    a = Polygon([(0, 0), (8, 0), (9, 10), (0, 10)])    # a house with a slanting wall...
    b = Polygon([(8, 0), (16, 0), (16, 10), (9, 10)])  # ...shared with the one next door
    assert a.minimum_rotated_rectangle.intersection(b.minimum_rotated_rectangle).area > 4  # the old way overlapped
    ra, rb = prep.squared(a)[0], prep.squared(b)[0]
    assert ra.intersection(rb).area < 0.5
    assert ra.difference(a.buffer(0.2)).area < 0.1 and rb.difference(b.buffer(0.2)).area < 0.1
    assert ra.area > 0.8 * a.area and rb.area > 0.8 * b.area     # still nearly the whole house
    assert prep.squared(Polygon([(0, 0), (20, 0), (0, 2)])) == []  # a sliver: no house


def test_a_plans_building_kinds_reach_the_builder(tmp_path):
    """A plan on the globe groups its buildings by kind: the window keeps each house's kind, and a temple is built
    as the climate builds its church."""
    def sq(x, y, s=4):  # metres round the anchor, as lon/lat
        return [[(px / 111320, py / 110574) for px, py in
                 [(x - s, y - s), (x + s, y - s), (x + s, y + s), (x - s, y + s), (x - s, y - s)]]]
    plan = {"type": "FeatureCollection", "properties": {"anchor": [0.0, 0.0]}, "features": [
        {"type": "Feature", "properties": {"layer": "buildings", "kind": "inn"},
         "geometry": {"type": "MultiPolygon", "coordinates": [sq(-10, 0)]}},
        {"type": "Feature", "properties": {"layer": "buildings", "kind": "temple"},
         "geometry": {"type": "MultiPolygon", "coordinates": [sq(12, 0, 6)]}},
        {"type": "Feature", "properties": {"layer": "buildings"},
         "geometry": {"type": "MultiPolygon", "coordinates": [sq(0, 15)]}},
        # our own city plans' temples are landmarks
        {"type": "Feature", "properties": {"layer": "landmarks", "kind": "temple", "name": "Temple"},
         "geometry": {"type": "Polygon", "coordinates": sq(0, -16, 5)}}]}
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(plan), "utf-8")
    w = prep.prepare(str(p), str(tmp_path / "w.json"), at="lonlat:0,0", size="20x20")
    kinds = sorted(set(w["house_kinds"]))
    assert "inn" in kinds and "house" in kinds and "church" in kinds and "temple" not in kinds
    assert w["house_kinds"].count("church") >= 2  # the plan's temple and the landmark temple
    # round the temples, a grassed churchyard with graves in it, none on a building, the same from next door
    from shapely.geometry import Point, Polygon
    assert w["churchyards"] and w["graves"]
    built = [Polygon(r[0]) for r in w["houses"]]
    assert not any(h.contains(Point(x, y)) for x, y, _ in w["graves"] for h in built)
    w2 = prep.prepare(str(p), str(tmp_path / "w2.json"), at="lonlat:0.00003,0", size="20x20")  # 3.3 m east
    shift = 0.00003 * 111320
    near = lambda g, gs: any(abs(g[0] - shift - h[0]) < 0.01 and abs(g[1] - h[1]) < 0.01 for h in gs)  # noqa: E731
    # (on both maps, and clear of the buildings: a landmark's outline is squared a little differently in each window)
    inside = [g for g in w["graves"] if abs(g[0]) < 15 and abs(g[0] - shift) < 15
              and min(h.distance(Point(g[0], g[1])) for h in built) > 3]
    assert inside and all(near(g, w2["graves"]) for g in inside)


def test_labels_name_trade_buildings_where_they_stand():
    """A smithy's tag sits on the smithy (north up, the margin cut off); a house gets none; a church's parts one."""
    from PIL import Image

    from battlemap.furnish import labels

    def at(x, y):
        return [[[x - 2, y - 2], [x + 2, y - 2], [x + 2, y + 2], [x - 2, y + 2]]]
    # 40 x 20 m drawn as 12 x 6 squares of 70 px, a square of margin cut off each side: 700 x 280 px
    window = {"size": [40.0, 20.0], "squares_wh": [12, 6], "houses": [at(10, 0), at(-10, 0), at(0, 0), at(2, 0)],
              "house_kinds": ["smithy", "house", "church", "church"]}
    out = labels(Image.new("RGBA", (700, 280), (0, 0, 0, 255)), window, 70, margin=1)

    def inked(x, y):
        return out.getpixel((x, y))[:3] != (0, 0, 0)
    assert inked(560, 140)                 # the smithy: (10 + 20) m x 21 px/m - 70 px, (10 - 0) m x 21 - 70
    assert not inked(140, 140)             # the house
    assert inked(350, 140) and not inked(440, 140)  # one tag for the church, on its first part


@pytest.mark.parametrize("kind", sorted(prep.STRONGHOLDS))
def test_a_stronghold_is_sited_clear_of_the_road_facing_it(tmp_path, kind):
    """A watchtower, keep or fort marked on the road is moved off it, its gate turned to the road, a track out to it;
    no tree or house stands on its ground; a map next door sites it in the same place."""
    import shapely.ops
    from shapely.geometry import LineString, Point, Polygon
    lon0, lat0 = 10.0, 45.0
    k = 111320 * math.cos(math.radians(lat0))
    ll = lambda x, y: [lon0 + x / k, lat0 + y / 110574]  # noqa: E731
    feats = [{"type": "Feature", "properties": {"layer": "roads", "width": 4.5},
              "geometry": {"type": "LineString", "coordinates": [ll(-150, -3), ll(150, 3)]}},
             {"type": "Feature", "properties": {"layer": "landmarks", "kind": kind, "seed": "Location/x"},
              "geometry": {"type": "Point", "coordinates": ll(0, 0)}},
             {"type": "Feature", "properties": {"layer": "buildings"},
              "geometry": {"type": "Polygon", "coordinates": [[ll(-4, 14), ll(4, 14), ll(4, 20), ll(-4, 20), ll(-4, 14)]]}}]
    feats += [{"type": "Feature", "properties": {"layer": "trees"}, "geometry": {"type": "Point", "coordinates": ll(x, y)}}
              for x in range(-60, 61, 7) for y in range(-40, 41, 7)]
    p = tmp_path / "wild.json"
    p.write_text(json.dumps({"type": "FeatureCollection", "properties": {"anchor": [lon0, lat0]}, "features": feats}))
    a = prep.prepare(str(p), str(tmp_path / "a.json"), at=f"lonlat:{lon0},{lat0}")
    b = prep.prepare(str(p), str(tmp_path / "b.json"), at=f"lonlat:{lon0 + 12 / k},{lat0 + 5 / 110574}")
    (s,), (s2,) = a["strongholds"], b["strongholds"]
    assert s["kind"] == kind and s["seed"] == "Location/x"
    ground = prep.stronghold_ground(s["x"], s["y"], s["ang"], kind)
    road = LineString([(-150, -3), (150, 3)]).buffer(2.25)
    assert not ground.intersects(road)  # moved off the road
    vx, vy = -math.sin(s["ang"]), math.cos(s["ang"])  # the gate side looks at the road
    near = shapely.ops.nearest_points(Point(s["x"], s["y"]), road)[1]
    assert (near.x - s["x"]) * vx + (near.y - s["y"]) * vy > 0.9 * Point(s["x"], s["y"]).distance(near)
    assert not any(ground.contains(Point(t[:2])) for t in a["trees"])
    assert not any(Polygon(r[0]).intersects(ground) for r in a["houses"])
    assert any(Polygon(r[0]).distance(ground) < 1 and Polygon(r[0]).intersects(road.buffer(1)) for r in a["roads"])
    ca, cb = a["centre"], b["centre"]
    assert (s["x"] + ca[0], s["y"] + ca[1], s["ang"]) == pytest.approx((s2["x"] + cb[0], s2["y"] + cb[1], s2["ang"]))


def test_the_next_map_renders_while_the_last_is_painted(tmp_path, monkeypatch):
    import threading

    from fastapi.testclient import TestClient
    from PIL import Image

    from battlemap import worker
    monkeypatch.setattr(worker, "WORK", tmp_path)
    monkeypatch.setattr(worker, "LANES", 2)
    renders, painting = [], threading.Event()
    release = threading.Event()

    def fake_blender(cmd, **kw):
        renders.append(painting.is_set())  # was a map being painted while this one rendered?
        Image.new("RGB", (280, 196), (120, 110, 90)).save(cmd[cmd.index("--") + 2])
        return type("R", (), {"returncode": 0})()

    def fake_paint(src, out, **kw):
        painting.set()
        release.wait(10)  # the painter holds the first map until the second has rendered
        Image.open(src).save(out)

    monkeypatch.setattr(worker.subprocess, "run", fake_blender)
    monkeypatch.setattr(worker.paint, "reachable", lambda url=None: True)
    monkeypatch.setattr(worker.paint, "paint", fake_paint)
    with TestClient(worker.app) as client:
        ids = [client.post("/jobs", json={"plan": town(), "at": "market"}).json()["id"] for _ in range(2)]
        for _ in range(200):
            if len(renders) == 2:
                break
            time.sleep(0.05)
        assert renders == [False, True]  # the second rendered while the first was painted
        assert client.get(f"/jobs/{ids[1]}").json()["stage"] == "rendered"  # and waits its turn to be painted
        release.set()
        for _ in range(200):
            jobs = [client.get(f"/jobs/{j}").json() for j in ids]
            if all(j["status"] in ("done", "error") for j in jobs):
                break
            time.sleep(0.05)
        assert [j["status"] for j in jobs] == ["done", "done"] and all(j["painted"] for j in jobs)


def test_the_worker_says_whether_blender_renders_on_a_card(monkeypatch):
    """#159: the worker asks Blender once (blender/device.py) and /health says gpu true/false (null until it knows),
    so a helper keeps a machine without a card out of the battle-map farm."""
    from types import SimpleNamespace
    from battlemap import worker
    monkeypatch.setattr(worker, "_device", {"gpu": None, "kind": None, "started": True})
    assert worker.health()["gpu"] is None
    for out, gpu, kind in (("noise\nDEVICE CPU NONE\n", False, "NONE"), ("DEVICE GPU HIP\nBlender quit\n", True, "HIP")):
        asked = []
        monkeypatch.setattr(worker.subprocess, "run",
                            lambda cmd, out=out, **kw: asked.append(cmd) or SimpleNamespace(stdout=out, returncode=0))
        worker._probe_device()
        assert asked[0][-3].endswith("device.py") and asked[0][-2] == "--"
        h = worker.health()
        assert (h["gpu"], h["device"]) == (gpu, kind)
