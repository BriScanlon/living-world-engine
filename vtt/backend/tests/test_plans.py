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
