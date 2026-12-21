"""Map Studio, phase 1 (#77): the document, the renderer, storage, the API and export at true scale."""

from __future__ import annotations

import io
import os
import sys
import tempfile
from pathlib import Path

import numpy as np

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="vtt-studio-"))
os.environ.setdefault("MOCK_AI_PIPELINE", "true")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from app.main import app  # noqa: E402
from app.studio import materials  # noqa: E402
from app.studio.document import Document  # noqa: E402
from app.studio.render import render  # noqa: E402


def _checker(n: int = 8, pps: int = 140) -> dict:
    """Snow on every other square, mud under the rest: hard edges, no softness, no raggedness."""
    rects = [{"kind": "rect", "pts": [[x, y], [x + 1, y + 1]]} for y in range(n) for x in range(n) if (x + y) % 2 == 0]
    return {"title": "Checker", "squares_w": n, "squares_h": n, "px_per_square": pps, "base": "mud",
            "layers": [{"id": "c", "kind": "terrain", "items": [{"material": "snow", "shapes": rects, "soft": 0, "edge": 0}]}]}


def _lum(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("L"), dtype=float)


def test_a_document_renders_the_same_every_time_at_its_size():
    doc = Document.model_validate({
        "seed": 3, "base": "meadow", "squares_w": 10, "squares_h": 6, "px_per_square": 60,
        "layers": [{"id": "t", "kind": "terrain", "items": [{"material": "dirt", "shapes": [
            {"kind": "circle", "pts": [[5, 3]], "r": 2}]}]},
            {"id": "w", "kind": "water", "items": [{"material": "water", "shapes": [
                {"kind": "poly", "pts": [[0, 4], [3, 3.5], [4, 6], [0, 6]]}]}]},
            {"id": "p", "kind": "paths", "items": [{"style": "road", "pts": [[0, 1], [10, 1.5]]}]},
            {"id": "s", "kind": "structures", "items": [{"pts": [[6, 3], [9, 3], [9, 5.5], [6, 5.5]],
                                                         "doors": [{"at": [7.5, 3]}]}]},
            {"id": "o", "kind": "objects", "items": [{"asset": "tree.oak", "x": 2, "y": 2}, {"asset": "crate", "x": 7, "y": 4}]},
            {"id": "l", "kind": "lighting", "items": [{"ambient": "dusk", "lights": [{"x": 7, "y": 4}]}]}]})
    a, b = render(doc), render(doc)
    assert a.size == (600, 360)
    assert a.tobytes() == b.tobytes()
    small = render(doc, scale=0.5)
    assert small.size == (300, 180)
    # the preview is the export, smaller: close once both are brought to the same size
    assert np.abs(_lum(a.resize((300, 180), Image.BOX)) - _lum(small)).mean() < 14


def test_squares_land_exactly_on_the_pixels():
    img = render(Document.model_validate(_checker()))
    lum = _lum(img)
    assert img.size == (8 * 140, 8 * 140)
    snow = lum > 150
    for y in range(8):
        for x in range(8):
            cell = snow[y * 140:(y + 1) * 140, x * 140:(x + 1) * 140]
            assert cell.mean() == (1.0 if (x + y) % 2 == 0 else 0.0), (x, y, cell.mean())


def test_dm_only_layers_and_notes_stay_off_the_table():
    doc = Document.model_validate({
        "base": "grass", "squares_w": 6, "squares_h": 6, "px_per_square": 40,
        "layers": [{"id": "secret", "kind": "terrain", "dm_only": True, "items": [
            {"material": "snow", "shapes": [{"kind": "rect", "pts": [[0, 0], [6, 6]]}], "soft": 0, "edge": 0}]},
            {"id": "n", "kind": "notes", "items": [{"x": 3, "y": 3, "text": "trap"}]}]})
    table, dm = _lum(render(doc, for_table=True)), _lum(render(doc, for_table=False))
    assert (table > 180).mean() < 0.02  # grass: no snow
    assert (dm > 180).mean() > 0.8  # the DM sees the secret snow


def test_materials_repeat_without_a_seam():
    for name in materials.names():
        t = np.asarray(materials.tile(name), dtype=float)
        seam = np.abs(t[:, 0] - t[:, -1]).mean() + np.abs(t[0, :] - t[-1, :]).mean()
        inside = np.mean([np.abs(t[:, i] - t[:, i + 1]).mean() + np.abs(t[i, :] - t[i + 1, :]).mean()
                          for i in range(5, 500, 50)])
        assert seam < 2.5 * inside + 4, (name, seam, inside)


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_store_paint_a_mask_and_export_to_the_table(client):
    assert {"grass", "snow", "water"} <= set(client.get("/api/studio/catalogue").json()["materials"])
    bad = client.post("/api/studio", json={"doc": {"layers": [{"id": "x", "kind": "volcano"}]}})
    assert bad.status_code == 422
    made = client.post("/api/studio", json={"doc": _checker()}).json()
    doc_id = made["id"]
    assert client.get("/api/studio").json()[0]["id"] == doc_id

    # a painted mask: the right half of the map under snow
    m = Image.new("L", (80, 80), 0)
    m.paste(255, (40, 0, 80, 80))
    buf = io.BytesIO()
    m.save(buf, "PNG")
    up = client.put(f"/api/studio/{doc_id}/masks/half", files={"file": ("half.png", buf.getvalue(), "image/png")})
    assert up.json()["mask"] == "masks/half.png"
    assert client.put(f"/api/studio/{doc_id}/masks/..bad", files={"file": ("x.png", buf.getvalue())}).status_code == 400
    doc = made["doc"]
    doc["layers"] = [{"id": "m", "kind": "terrain",
                      "items": [{"material": "snow", "mask": "masks/half.png", "soft": 0, "edge": 0}]}]
    client.put(f"/api/studio/{doc_id}", json={"doc": doc})
    pv = Image.open(io.BytesIO(client.get(f"/api/studio/{doc_id}/preview.webp?width=400").content))
    lum = _lum(pv)
    assert pv.width == 400 and lum[:, :180].mean() < 130 and lum[:, 220:].mean() > 200

    # export at true scale, onto the table
    out = client.post(f"/api/studio/{doc_id}/export", json={"push": True}).json()
    asset = out["asset"]
    assert asset["width"] == 8 * 140 and asset["source"] == "studio" and f"studio:{doc_id}" in asset["tags"]
    view = client.get(f"/api/maps/{asset['id']}/view").json()
    assert view["mode"] == "scale" and view["pxPerSquare"] == 140 and abs(view["metresPerPx"] - 1.524 / 140) < 1e-6
    state = client.get("/api/state").json()
    assert state["map"]["id"] == asset["id"] and state["view"]["pxPerSquare"] == 140
    first_file = asset["media_path"]

    # exporting again updates the same library map (and drops the old picture)
    again = client.post(f"/api/studio/{doc_id}/export").json()["asset"]
    assert again["id"] == asset["id"] and again["media_path"] != first_file
    from app.config import settings
    assert not (settings.data_dir / first_file).exists() and (settings.data_dir / again["media_path"]).exists()
    assert client.get(f"/api/studio/{doc_id}").json()["asset_id"] == asset["id"]

    assert client.delete(f"/api/studio/{doc_id}").json()["ok"]
    assert client.get(f"/api/studio/{doc_id}").status_code == 404
    assert client.get(f"/api/maps/{asset['id']}").status_code == 200  # the library map stays



def test_dungeon_stamps_draw_at_their_footprint():
    from app.studio import stamps
    for name, (w, h) in {"stairs.down": (1, 2), "table": (2, 1), "sarcophagus": (1, 2), "chest": (0.9, 0.6)}.items():
        img = stamps.draw(name, 100, 3)
        assert img.size == (int(100 * (w + 0.2)), int(100 * (h + 0.2)))
        assert img.getchannel("A").getbbox()  # something drawn
    for name in ("bones", "altar", "bed", "statue", "pillar", "rubble", "brazier", "decal.trap", "stairs.up"):
        assert name in stamps.STAMPS and stamps.draw(name, 60, 1).getchannel("A").getbbox()


def test_a_door_on_a_shared_wall_opens_both_rooms():
    """#80: a tavern's common room and kitchen share a wall; the door in it must not be blocked by the kitchen's."""
    def tavern(door: bool) -> Document:
        hall = {"pts": [[2, 2], [8, 2], [8, 8], [2, 8]], "floor": "snow", "wall": "stone_wall"}
        if door:
            hall["doors"] = [{"at": [8, 5], "width": 1.2, "kind": "door", "open": True}]
        kitchen = {"pts": [[8, 2], [12, 2], [12, 8], [8, 8]], "floor": "snow", "wall": "stone_wall"}
        return Document.model_validate({"squares_w": 14, "squares_h": 10, "px_per_square": 40, "base": "mud",
                                        "layers": [{"id": "b", "kind": "structures", "items": [hall, kitchen]}]})
    pps = 40
    shut, open_ = _lum(render(tavern(False))), _lum(render(tavern(True)))
    at = open_[5 * pps - 2:5 * pps + 2, 8 * pps - 3:8 * pps + 3].mean()
    wall = shut[5 * pps - 2:5 * pps + 2, 8 * pps - 3:8 * pps + 3].mean()
    snow = open_[5 * pps, 5 * pps]
    assert abs(at - snow) < abs(wall - snow) / 2  # the doorway shows floor, not either room's wall


def test_fords_and_bridges():
    """#80: shallows draw as water you can see the bed through (lighter than the river), and bridges exist."""
    from app.studio import stamps
    doc = Document.model_validate({"squares_w": 12, "squares_h": 12, "px_per_square": 40, "base": "grass", "layers": [
        {"id": "r", "kind": "paths", "items": [{"style": "river", "pts": [[6, 0], [6, 12]], "width": 4}]},
        {"id": "f", "kind": "water", "items": [{"material": "shallows", "shapes": [{"kind": "rect", "pts": [[4, 5], [8, 7]]}]}]}]})
    lum = _lum(render(doc))
    assert lum[6 * 40 - 10:6 * 40 + 10, 220:260].mean() > lum[2 * 40 - 10:2 * 40 + 10, 220:260].mean() + 15
    for name in ("bridge", "bridge.stone"):
        img = stamps.draw(name, 50, 2)
        assert img.size == (int(50 * 2.2), int(50 * 6.2)) and img.getchannel("A").getbbox()
