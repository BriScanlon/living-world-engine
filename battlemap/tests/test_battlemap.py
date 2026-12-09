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
