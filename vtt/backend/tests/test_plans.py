"""Town plans saved to the library (app.pipeline.plans): only Watabou links, the Menu corner painted over, and a real
render when Chromium and the internet are there (PLAN_RENDER_LIVE=1)."""

from __future__ import annotations

import asyncio
import io
import os
import sys
import tempfile
from pathlib import Path

import pytest

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="vtt-plans-"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image  # noqa: E402

from app.pipeline import plans  # noqa: E402

CITY = ("https://watabou.github.io/city-generator/?name=Greywater&population=9000&size=30&seed=192674469&river=1"
        "&coast=1&farms=1&citadel=0&urban_castle=0&hub=0&plaza=1&greens=1&temple=0&walls=0&shantytown=0&style=natural")


def test_only_watabou_generator_links():
    assert plans.check_url(CITY) == CITY
    assert plans.check_url("https://watabou.github.io/village-generator/?pop=200")
    for bad in ("http://watabou.github.io/city-generator/", "https://evil.example/city-generator/",
                "https://watabou.github.io.evil.example/city-generator/", "https://watabou.github.io/other/",
                "file:///etc/passwd", "http://127.0.0.1:8000/api/state"):
        with pytest.raises(plans.PlanError):
            plans.check_url(bad)


def test_the_menu_corner_takes_the_colour_around_it():
    img = Image.new("RGB", (600, 300), (190, 188, 175))  # parchment-ish land
    img.paste((40, 40, 50), (600 - 60, 4, 600 - 6, 34))   # a dark "Menu" button in the corner
    out = Image.open(io.BytesIO(plans.cover_menu(_png(img), scale=1.0))).convert("RGB")
    assert out.getpixel((600 - 30, 18)) == (190, 188, 175)
    assert out.getpixel((10, 150)) == (190, 188, 175)  # the rest untouched


def test_the_api_refuses_other_links():
    os.environ.update(MOCK_AI_PIPELINE="true", WATCH_INBOX="false")
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as client:
        r = client.post("/api/plans", json={"url": "https://example.com/x", "title": "Nope"})
        assert r.status_code == 400 and "Watabou" in r.json()["detail"]


def test_pins_land_where_the_dm_put_them_and_the_key_sits_beside():
    paper = (190, 188, 175)
    plan = _png(Image.new("RGB", (1000, 500), paper))
    legend = {"title": "Saltmere", "places": [
        {"name": "Harbour Row", "kind": "district", "pin": [0.25, 0.5]},
        {"name": "The Sewers", "kind": "sewers"}]}  # listed, not pinned
    out = Image.open(io.BytesIO(plans.add_key(plan, legend))).convert("RGB")
    assert out.size == (1000 + plans.KEY_WIDTH, 500)
    assert out.getpixel((250 + plans.PIN_R - 2, 250)) == plans.INK          # the pin's rim at its spot
    assert out.getpixel((750, 250)) == paper                                # nothing where no pin was put
    assert plans.add_key(plan, {"places": []}) == plan                      # no places, no key


def test_a_city_running_off_the_frame_is_noticed():
    paper, roofs = (190, 188, 175), (80, 90, 110)
    fits = Image.new("RGB", (1600, 900), paper)
    fits.paste(roofs, (400, 200, 1200, 700))
    assert not plans.runs_off(_png(fits))
    spills = fits.copy()
    spills.paste(roofs, (600, 600, 1000, 900))      # the south of the city reaches the bottom edge
    assert plans.runs_off(_png(spills))
    corner = fits.copy()
    corner.paste((40, 30, 30), (1450, 750, 1600, 900))  # the compass in a corner doesn't count
    assert not plans.runs_off(_png(corner))
    tongue = fits.copy()
    tongue.paste(roofs, (700, 700, 760, 900))           # a narrow street of houses reaching the bottom
    assert plans.runs_off(_png(tongue))
    framed = fits.copy()
    framed.paste((40, 40, 50), (1599, 0, 1600, 900))    # the canvas's own 1 px line down the right edge
    framed.paste((40, 30, 30), (700, 10, 900, 60))      # and the title, top middle
    assert not plans.runs_off(_png(framed))


def test_a_page_still_drawing_is_not_taken_for_the_plan():
    paper = (191, 191, 181)
    blank = Image.new("RGB", (1600, 900), paper)
    blank.paste((150, 150, 145), (0, 450, 1600, 453))   # a road across bare paper: still drawing
    assert not plans.drawn(_png(blank))
    town = blank.copy()
    town.paste((102, 112, 127), (500, 200, 1100, 700))  # roofs
    assert plans.drawn(_png(town))
    village = blank.copy()
    village.paste((170, 160, 120), (400, 300, 900, 600))  # a village's fields and pale roofs count too
    assert plans.drawn(_png(village))


def test_rekey_redraws_pins_on_the_same_library_map():
    os.environ.update(MOCK_AI_PIPELINE="true", WATCH_INBOX="false")
    from fastapi.testclient import TestClient

    from app.main import app, svc
    from app.pipeline import flows
    with TestClient(app) as client:
        asset_id = flows.new_id()
        bare = plans.bare_path(asset_id)
        bare.parent.mkdir(parents=True, exist_ok=True)
        bare.write_bytes(_png(Image.new("RGB", (800, 400), (190, 188, 175))))
        first = plans._compose(svc.db, asset_id, {"places": [{"name": "Docks"}]}, title="Town: town plan",
                               description="", tags=["lwe-plan"])
        r = client.post(f"/api/plans/{asset_id}/key",
                        json={"legend": {"places": [{"name": "Docks", "pin": [0.5, 0.5]}]}})
        assert r.status_code == 200
        again = r.json()["asset"]
        assert again["id"] == asset_id and again["title"] == "Town: town plan"
        assert again["media_path"] != first["media_path"]                 # a new file: browsers don't keep the old
        assert not (plans.bare_path(asset_id).parent.parent / Path(first["media_path"]).name).exists()
        assert client.post("/api/plans/nope/key", json={}).status_code == 404
        client.delete(f"/api/maps/{asset_id}")
        assert not bare.exists()                                           # the bare plan goes with it


def test_a_plan_the_engine_drew_is_kept_like_a_rendered_one():
    os.environ.update(MOCK_AI_PIPELINE="true", WATCH_INBOX="false")
    import json

    from fastapi.testclient import TestClient

    from app.main import app
    png = _png(Image.new("RGB", (900, 600), (194, 191, 178)))
    geometry = {"type": "FeatureCollection", "features": [{"type": "Feature", "id": "values", "generator": "lwe-citygen"}]}
    meta = {"title": "Saltmere: town plan", "tags": ["lwe:Location/saltmere"],
            "legend": {"title": "Saltmere", "places": [{"name": "Harbour Row", "pin": [0.5, 0.5]}]}}
    with TestClient(app) as client:
        r = client.post("/api/plans/upload", data={"meta": json.dumps(meta)},
                        files={"file": ("plan.png", png, "image/png"),
                               "geometry": ("plan.json", json.dumps(geometry), "application/json")})
        assert r.status_code == 200
        asset = r.json()
        assert asset["source"] == "plan" and "lwe-plan" in asset["tags"] and asset["width"] == 900 + plans.KEY_WIDTH
        assert json.loads(plans.geometry_path(asset["id"]).read_text())["features"][0]["generator"] == "lwe-citygen"
        assert client.post(f"/api/plans/{asset['id']}/key", json={"legend": {"places": []}}).status_code == 200
        bad = client.post("/api/plans/upload", data={"meta": "{}"}, files={"file": ("x.png", b"not a png", "image/png")})
        assert bad.status_code == 400
        client.delete(f"/api/maps/{asset['id']}")


@pytest.mark.skipif(os.environ.get("PLAN_RENDER_LIVE") != "1", reason="needs Chromium and the internet")
def test_a_real_plan_renders():
    png = asyncio.run(plans.render(CITY))
    img = Image.open(io.BytesIO(png))
    assert img.size == (int(plans.VIEW[0] * plans.SCALE), int(plans.VIEW[1] * plans.SCALE))
    assert len(img.convert("RGB").resize((64, 36)).getcolors(64 * 36)) > 20  # a drawn plan, not a blank page


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()
