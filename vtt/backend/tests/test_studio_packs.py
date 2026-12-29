"""Map Studio asset packs (#78): made, painted (stand-ins here: no GPU), reviewed, and drawn by the renderer."""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="vtt-packs-"))
os.environ.setdefault("MOCK_AI_PIPELINE", "true")
os.environ["STUDIO_MOCK"] = "true"  # never the GPU in tests, whatever the container says
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from app.main import app  # noqa: E402
from app.studio import packs  # noqa: E402
from app.config import settings  # noqa: E402

object.__setattr__(settings, "studio_mock", True)  # an earlier test module may have loaded the container's env
from app.studio.document import Document  # noqa: E402
from app.studio.render import render  # noqa: E402

ONLY = ["meadow", "dirt", "tree.oak", "crate", "decal.pebbles"]


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _wait(client, job_id, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "error"):
            return job
        time.sleep(0.2)
    raise AssertionError("job did not finish")


@pytest.fixture(scope="module")
def pack(client):
    made = client.post("/api/studio/packs", json={"title": "Test wilds", "only": ONLY,
                                                   "variants": {"material": 2, "object": 2, "decal": 1}}).json()
    assert _wait(client, made["job"]["id"])["status"] == "done"
    return made["pack"]["id"]


def test_a_pack_is_made_from_a_theme_and_painted(client, pack):
    assert client.get("/api/studio/themes").json()[0]["id"] == "temperate"
    m = client.get(f"/api/studio/packs/{pack}").json()
    assert set(m["assets"]) == set(ONLY)
    assert m["assets"]["tree.oak"]["kind"] == "object" and m["assets"]["tree.oak"]["size"] > 2
    for a in m["assets"].values():
        for v in a["variants"]:
            assert v["file"] and v["status"] == "pending"
            img = Image.open(packs.file_path(pack, v["file"]))
            assert img.mode == ("RGB" if a["kind"] == "material" else "RGBA")
    listed = client.get("/api/studio/packs").json()
    assert listed[0]["id"] == pack and listed[0]["counts"]["pending"] == 2 + 2 + 2 + 2 + 1
    thumb = m["assets"]["dirt"]["variants"][0]["thumb"]
    assert client.get(f"/api/studio/packs/{pack}/files/{thumb}").status_code == 200
    assert client.get(f"/api/studio/packs/{pack}/files/../../db/vtt.sqlite3").status_code == 404
    assert client.post("/api/studio/packs", json={"title": "x", "theme": "lunar"}).status_code == 400


def test_review_keeps_rejects_and_rerolls(client, pack):
    assert client.put(f"/api/studio/packs/{pack}/assets/crate/0", json={"status": "kept"}).json()["ok"]
    assert client.put(f"/api/studio/packs/{pack}/assets/crate/1", json={"status": "rejected"}).json()["ok"]
    assert client.put(f"/api/studio/packs/{pack}/assets/crate/1", json={"status": "lost"}).status_code == 400
    art = packs.art(pack)
    assert len(art["crate"]["files"]) == 1  # the rejected one is never drawn
    before = client.get(f"/api/studio/packs/{pack}").json()["assets"]["tree.oak"]["variants"][1]
    job = client.post(f"/api/studio/packs/{pack}/assets/tree.oak/1/reroll").json()["job"]
    assert _wait(client, job["id"])["status"] == "done"
    after = client.get(f"/api/studio/packs/{pack}").json()["assets"]["tree.oak"]["variants"][1]
    assert after["seed"] != before["seed"] and after["file"] and after["file"] != before["file"]
    assert not packs.file_path(pack, before["file"]).exists()


def test_a_map_naming_the_pack_is_drawn_with_its_art(pack):
    doc = {"squares_w": 8, "squares_h": 6, "px_per_square": 40, "base": "meadow", "seed": 2,
           "layers": [{"id": "o", "kind": "objects", "items": [{"asset": "tree.oak", "x": 4, "y": 3}]}]}
    plain = np.asarray(render(Document.model_validate(doc)), np.float32)
    with_pack = render(Document.model_validate({**doc, "pack": pack}))
    assert with_pack.size == (320, 240)
    assert np.abs(np.asarray(with_pack, np.float32) - plain).mean() > 2  # its art, not the code-drawn art
    again = render(Document.model_validate({**doc, "pack": pack}))
    assert again.tobytes() == with_pack.tobytes()  # still the same picture every time
    assert render(Document.model_validate({**doc, "pack": "no-such-pack"})).size == (320, 240)  # falls back


def test_key_out_takes_the_background_and_its_shadow():
    img = Image.new("RGB", (200, 200), (236, 70, 120))  # the rose Flux paints for "magenta"
    d = ImageDraw.Draw(img)
    d.ellipse([95, 95, 175, 175], fill=(90, 40, 110))  # a purple shadow, down-right
    d.ellipse([60, 60, 140, 140], fill=(60, 140, 60))  # the thing: a green bush
    cut = packs.key_out(img)
    a = np.asarray(cut)[..., 3]
    assert cut.width < 110 and cut.height < 110  # cropped to the bush: the shadow went with the background
    assert a[a.shape[0] // 2, a.shape[1] // 2] == 255 and a[0, 0] == 0


def test_patches_blend_without_seams(pack):
    files = packs.art(pack)["dirt"]["files"]
    img = np.asarray(packs.bombed(files, (400, 300), 40, seed=5), np.float32)
    rows = np.abs(np.diff(img, axis=0)).mean(axis=(1, 2))
    cols = np.abs(np.diff(img, axis=1)).mean(axis=(0, 2))
    assert rows.max() < 6 * np.median(rows) + 3 and cols.max() < 6 * np.median(cols) + 3  # no line stands out


def test_the_volcanic_citadel_theme_paints_with_the_right_keys(client):
    """Orelin's grey elves' citadel: its own floors, towers, bridges and lava; plants on magenta, the rest on green."""
    t = packs.THEMES["volcanic_citadel"]
    assert {"cut_stone", "basalt_paving", "ash", "lava", "hot_spring"} <= set(t["materials"])
    assert {"spire", "gatehouse", "bridge.chasm"} <= set(t["objects"])
    assert all(packs.ASSET.match(n) for n in [*t["materials"], *t["objects"], *t["decals"]])
    assert packs.key_for("tree.mountain_pine", {"what": t["objects"]["tree.mountain_pine"][0]}) == "magenta"
    assert packs.key_for("spire", {"what": t["objects"]["spire"][0]}) == "green"
    assert "volcanic_citadel" in [th["id"] for th in client.get("/api/studio/themes").json()]
    only = ["cut_stone", "spire", "decal.lava_crack"]
    made = client.post("/api/studio/packs", json={"title": "Skyhold", "theme": "volcanic_citadel", "only": only,
                                                   "variants": {"material": 1, "object": 1, "decal": 1}}).json()
    assert _wait(client, made["job"]["id"])["status"] == "done"
    m = client.get(f"/api/studio/packs/{made['pack']['id']}").json()
    assert set(m["assets"]) == set(only) and m["assets"]["spire"]["kind"] == "object"
