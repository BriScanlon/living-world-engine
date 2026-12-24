"""A new world's map from a picture of the DM's own map (atlas.sketch, the wizard's "From a picture of my map")."""
import base64
import io

import numpy as np
import pytest
from PIL import Image, ImageDraw

from atlas import sketch
from atlas.picture import DESERT, GRASS, KINDS, MOUNTAINS, WATER

PAGE = (150, 100, 1050, 1300)  # the page in the photo: x0, y0, x1, y1


def drawn_map() -> Image.Image:
    """A photo of a coloured-pencil map on a wooden desk: sea strokes down the left, grass hatching top right, yellow
    sand bottom right, a grey-shaded mountain range between them, a dark blue river."""
    im = Image.new("RGB", (1200, 1400), (125, 96, 63))
    d = ImageDraw.Draw(im)
    x0, y0, x1, y1 = PAGE
    d.rectangle(PAGE, fill=(236, 232, 224))
    mid = (x0 + x1) // 2
    for y in range(y0 + 20, y1 - 20, 24):  # the sea: short horizontal blue strokes
        for x in range(x0 + 15, mid - 60, 70):
            d.line((x, y, x + 45, y), fill=(110, 160, 215), width=7)
    for k in range(-800, 800, 14):  # grass: diagonal green hatching
        d.line((mid + k, y0, mid + k + 400, y0 + 400), fill=(140, 190, 90), width=4)
    d.rectangle((mid, y0, x1, y0 + 30), fill=(236, 232, 224))
    d.rectangle((mid, y1 - 450, x1, y1), fill=(232, 200, 110))  # sand
    for i in range(6):  # a range of grey-shaded peaks across the middle
        px = mid + 30 + i * 70
        d.polygon([(px, 760), (px + 60, 620), (px + 120, 760)], fill=(120, 118, 116), outline=(30, 30, 30))
    d.rectangle((mid, 600, x1, 600), fill=(236, 232, 224))
    d.line([(mid + 200, y0 + 40), (mid + 150, 400), (mid + 220, 560)], fill=(35, 45, 120), width=9)
    return im


def test_the_page_is_found_squared_up_and_read():
    im = sketch.open_photo(_jpeg(drawn_map()))
    corners = sketch.guess_corners(im)
    for (cx, cy), (px, py) in zip(corners, [(PAGE[0], PAGE[1]), (PAGE[2], PAGE[1]), (PAGE[2], PAGE[3]),
                                            (PAGE[0], PAGE[3])]):
        assert abs(cx - px) < 40 and abs(cy - py) < 40
    flat = sketch.flatten(im, corners)
    assert max(flat.size) == sketch.FLAT_PX
    grid, rivers = sketch.read(flat)
    h, w = grid.shape
    assert max(h, w) == pytest.approx(sketch.GRID_PX, abs=2)

    def at(fx, fy):
        return KINDS[grid[int(fy * (h - 1)), int(fx * (w - 1))]]

    assert at(0.2, 0.5) == "water"
    assert at(0.85, 0.25) == "grass"
    assert at(0.8, 0.85) == "desert"
    assert at(0.7, 0.5) == "mountains"
    assert rivers.any() and not rivers[grid == WATER].any()


def test_a_scan_with_no_desk_round_it_is_the_whole_picture():
    im = Image.new("RGB", (400, 300), (240, 238, 230))
    assert sketch.guess_corners(im) == [[0, 0], [400, 0], [400, 300], [0, 300]]


def _grid() -> np.ndarray:
    g = np.full((80, 60), WATER, np.uint8)
    g[10:70, 10:50] = GRASS
    g[10:30, 10:50] = MOUNTAINS
    g[50:70, 30:50] = DESERT
    return g


PLACES = [{"name": "Highkeep", "x": 0.3, "y": 0.45, "kind": "capital", "realm": "Aldmere"},
          {"name": "Sandford", "x": 0.65, "y": 0.75, "kind": "town", "realm": "Aldmere"},
          {"name": "Lonely Tower", "x": 0.5, "y": 0.6, "kind": "castle"}]


def test_the_dms_map_becomes_a_region_with_their_realms_and_towns():
    raw = sketch.build(_grid(), None, km_tall=800, places=PLACES, realms=[{"name": "Aldmere", "capital": "Highkeep"}],
                       name="Test map", seed=5)
    pack = raw["pack"]
    states = [s for s in pack["states"] if isinstance(s, dict) and s.get("i")]
    assert [s["name"] for s in states] == ["Aldmere"] and states[0]["fullName"] == "Kingdom of Aldmere"
    towns = {b["name"]: b for b in pack["burgs"] if isinstance(b, dict) and b.get("i")}
    assert set(towns) == {"Highkeep", "Sandford", "Lonely Tower"}
    assert towns["Highkeep"]["capital"]
    provinces = {p["name"] for p in pack["provinces"] if isinstance(p, dict) and p.get("i")}
    assert {"Highkeep", "Sandford"} <= provinces
    assert raw["info"]["mapName"] == "Test map"
    assert sketch.preview(raw).size[0] == 900


def test_a_map_without_realms_gets_the_generators_own():
    raw = sketch.build(_grid(), None, km_tall=800, places=[], realms=[], name="Bare", seed=5, n_states=2)
    assert sum(1 for s in raw["pack"]["states"] if isinstance(s, dict) and s.get("i")) == 2


@pytest.mark.parametrize("kw, words", [
    ({"realms": [{"name": "Aldmere", "capital": "Nowhere"}]}, "capital"),
    ({"realms": []}, "realm"),
    ({"km_tall": 0}, "height"),
])
def test_what_the_world_cant_be_made_from(kw, words):
    args = {"km_tall": 800, "places": PLACES, "realms": [{"name": "Aldmere", "capital": "Highkeep"}],
            "name": "x", "seed": 1, **kw}
    with pytest.raises(ValueError, match=words):
        sketch.build(_grid(), None, **args)
    with pytest.raises(ValueError, match="no land"):
        sketch.build(np.zeros((40, 40), np.uint8), None, km_tall=500, places=[], realms=[], name="x", seed=1)


# ---------------------------------------------------------------------------- the wizard's routes
@pytest.fixture()
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from config import get_settings
    monkeypatch.setenv("ATLAS_DIR", str(tmp_path / "atlas"))
    get_settings.cache_clear()
    from main import app
    yield TestClient(app)  # not as a context manager: no start-up (no database needed)
    get_settings.cache_clear()


def test_the_wizard_reads_a_picture_and_makes_a_map_it_can_build_from(client):
    from wizard.builder import upload_dir
    r = client.post("/api/wizard/sketch", files={"file": ("map.jpg", _jpeg(drawn_map()), "image/jpeg")})
    assert r.status_code == 200
    up = r.json()
    assert len(up["corners"]) == 4
    assert client.get(f"/api/wizard/sketch/{up['id']}/photo.jpg").status_code == 200
    r = client.post(f"/api/wizard/sketch/{up['id']}/read", json={"corners": up["corners"]})
    assert r.status_code == 200
    read = r.json()
    grid = np.frombuffer(base64.b64decode(read["grid"]), np.uint8).reshape(read["height"], read["width"])
    assert read["kinds"] == KINDS and len(read["palette"]) == len(KINDS)
    assert (grid == WATER).any() and (grid == MOUNTAINS).any()
    assert client.get(f"/api/wizard/sketch/{up['id']}/flat.jpg").status_code == 200
    body = {"width": read["width"], "height": read["height"], "grid": read["grid"], "rivers": read["rivers"],
            "km_tall": 900, "name": "Drawn", "seed": 3,
            "places": [{"name": "Peakwatch", "x": 0.75, "y": 0.3, "kind": "capital", "realm": "Hillrealm"}],
            "realms": [{"name": "Hillrealm", "capital": "Peakwatch", "color": "#aa3333"}]}
    r = client.post(f"/api/wizard/sketch/{up['id']}/build", json=body)
    assert r.status_code == 200, r.text
    made = r.json()
    assert made["states"] == 1 and made["towns"] == 1
    assert (upload_dir() / f"{made['upload_id']}.json").exists()
    assert client.get(f"/api/wizard/sketch/{up['id']}/preview.png").status_code == 200
    # what the editor sends wrong is refused
    assert client.post(f"/api/wizard/sketch/{up['id']}/build", json={**body, "width": 3}).status_code == 400
    bad = {**body, "realms": [{"name": "Hillrealm", "capital": "Elsewhere"}]}
    assert client.post(f"/api/wizard/sketch/{up['id']}/build", json=bad).status_code == 400


def test_the_wizard_refuses_what_isnt_a_picture_and_unknown_ids(client):
    r = client.post("/api/wizard/sketch", files={"file": ("notes.txt", b"not a picture", "text/plain")})
    assert r.status_code == 400
    assert client.get("/api/wizard/sketch/../../etc/photo.jpg").status_code == 404
    assert client.get("/api/wizard/sketch/0123456789ab/photo.jpg").status_code == 404
    assert client.post("/api/wizard/sketch/0123456789ab/read", json={"corners": [[0, 0]] * 4}).status_code == 404


def _jpeg(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    return buf.getvalue()
