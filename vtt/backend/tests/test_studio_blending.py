"""Map Studio blending renderer (#79): even ground, edges, shading, ordering, scattered clutter, clean cut-outs."""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="vtt-blend-"))
os.environ.setdefault("MOCK_AI_PIPELINE", "true")
os.environ["STUDIO_MOCK"] = "true"  # never the GPU in tests
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from app.main import app  # noqa: E402
from app.studio import packs  # noqa: E402
from app.config import settings  # noqa: E402

object.__setattr__(settings, "studio_mock", True)  # an earlier test module may have loaded the container's env
from app.studio.document import Document  # noqa: E402
from app.studio.render import Renderer, render  # noqa: E402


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
    made = client.post("/api/studio/packs", json={"title": "Blend test", "only": ["meadow", "dirt", "crate", "decal.leaves"],
                                                   "variants": {"material": 2, "object": 2, "decal": 2}}).json()
    assert _wait(client, made["job"]["id"])["status"] == "done"
    return made["pack"]["id"]


def _blotchy_picture(path: Path, seed: int):
    """A ground picture with big light and dark blotches, the kind Flux paints (vignettes, framing)."""
    r = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:512, 0:512] / 512
    tone = 0.75 + 0.5 * np.hypot(xx - 0.5, yy - 0.5)  # darker middle, lighter edge
    fine = r.normal(0, 18, (512, 512, 1))
    img = np.clip(np.array([90, 140, 60]) * tone[..., None] + fine, 0, 255).astype(np.uint8)
    Image.fromarray(img).save(path)


def test_ground_has_no_patch_blotches(tmp_path):
    files = []
    for k in range(2):
        files.append(tmp_path / f"g{k}.png")
        _blotchy_picture(files[-1], k)
    pps = 40
    img = np.asarray(packs.bombed(files, (20 * pps, 14 * pps), pps, seed=3), np.float32).mean(-1)
    means = img.reshape(14, pps, 20, pps).mean(axis=(1, 3))  # one value per square
    jumps = np.abs(np.diff(means, axis=0)).max(), np.abs(np.diff(means, axis=1)).max()
    assert max(jumps) < 9  # neighbouring squares never jump in brightness: patches don't show
    assert img.std() > 8  # yet the detail is kept, not averaged away
    again = np.asarray(packs.bombed(files, (20 * pps, 14 * pps), pps, seed=3), np.float32).mean(-1)
    assert np.array_equal(img, again)


def _doc(**kw):
    base = {"squares_w": 10, "squares_h": 8, "px_per_square": 30, "base": "grass", "seed": 4, "layers": []}
    return Document.model_validate({**base, **kw})


def test_grass_creeps_over_a_dirt_edge():
    shapes = [{"kind": "rect", "pts": [[3, 0], [7, 8]]}]
    layers = lambda fringe: [{"id": "t", "kind": "terrain", "items": [  # noqa: E731
        {"material": "dirt", "shapes": shapes, "edge": 0.2, "fringe": fringe}]}]
    grass = np.asarray(render(_doc()), np.float32)
    plain = np.asarray(render(_doc(layers=layers(0))), np.float32)
    crept = np.asarray(render(_doc(layers=layers(0.6))), np.float32)
    edge = (slice(None), slice(int(3.0 * 30), int(3.6 * 30)))  # just inside the road's left edge
    back = np.abs(crept[edge] - grass[edge]).sum(-1)  # how far from the grass beneath
    was = np.abs(plain[edge] - grass[edge]).sum(-1)
    assert (back < 3).mean() > (was < 3).mean() + 0.05  # more of the edge is grass again
    middle = (slice(None), slice(int(4.5 * 30), int(5.5 * 30)))
    assert np.array_equal(crept[middle], plain[middle])  # the middle of the road is untouched


def test_floor_darkens_into_its_walls():
    doc = _doc(layers=[{"id": "s", "kind": "structures", "items": [
        {"pts": [[1, 1], [9, 1], [9, 7], [1, 7]], "floor": "flagstone"}]}])
    img = np.asarray(render(doc), np.float32).mean(-1)
    near = img[int(1.55 * 30):int(1.75 * 30), 90:210].mean()
    mid = img[int(3.8 * 30):int(4.2 * 30), 90:210].mean()
    assert near < mid - 8


def test_objects_are_drawn_top_down_and_clutter_first():
    a = {"asset": "crate", "x": 5, "y": 4, "shadow": False, "seed": 1}
    b = {"asset": "barrel", "x": 5.3, "y": 4.4, "shadow": False, "seed": 2}
    leaf = {"asset": "decal.leaves", "x": 5.1, "y": 4.2, "seed": 3}
    one = render(_doc(layers=[{"id": "o", "kind": "objects", "items": [a, b, leaf]}]))
    two = render(_doc(layers=[{"id": "o", "kind": "objects", "items": [leaf, b, a]}]))
    assert one.tobytes() == two.tobytes()  # document order doesn't matter: lower on the map is in front


def test_scatter_clumps_inside_its_area():
    sc = {"scatter": ["decal.leaves", "rock.small"], "shapes": [{"kind": "rect", "pts": [[0, 0], [20, 20]]}],
          "density": 1.0, "clump": 0.8, "seed": 2}
    d = Document.model_validate({"squares_w": 40, "squares_h": 30, "px_per_square": 20, "seed": 1, "layers": [
        {"id": "o", "kind": "objects", "items": [sc]}]})
    r = Renderer(d)
    placed = r.scatter(d.layers[0].items[0], 99, [])
    pts = np.array([(s.x, s.y) for s, _ in placed])
    assert 250 < len(pts) < 550  # about density x area (400 squares)
    assert pts.max() <= 20 and pts.min() >= 0
    counts = np.histogram2d(pts[:, 0], pts[:, 1], bins=5, range=[[0, 20], [0, 20]])[0]
    assert counts.std() / counts.mean() > 0.5  # clumps and gaps, never an even sprinkle
    assert [(s.x, s.y) for s, _ in r.scatter(d.layers[0].items[0], 99, [])] == [tuple(p) for p in pts]
    near = Document.model_validate({**d.model_dump(), "layers": [{"id": "o", "kind": "objects", "items": [
        {**sc, "clump": 0.2, "near_objects": 1.0}]}]})
    around = Renderer(near).scatter(near.layers[0].items[0], 99, [(15.0, 15.0)])
    dist = np.array([np.hypot(s.x - 15, s.y - 15) for s, _ in around])
    assert (dist < 3).mean() > 0.25  # gathered round the object (leaves under a tree)


def test_key_colour_is_chosen_per_asset():
    assert packs.key_for("tree.oak", {"what": "a single large oak tree"}) == "magenta"
    assert packs.key_for("bed", {"what": "a single wooden bed with a blanket and pillow"}) == "green"
    assert "green" in packs.prompt_for({"kind": "object", "what": "a chair"}, "green")


def test_green_key_cut_out_and_its_check():
    img = Image.new("RGB", (200, 200), (40, 214, 70))
    d = ImageDraw.Draw(img)
    d.ellipse([95, 95, 175, 175], fill=(30, 80, 40))  # its darker green shadow
    d.rectangle([60, 60, 140, 140], fill=(225, 205, 190))  # a pale linen bed: the thing magenta used to eat
    cut = packs.key_out(img)
    assert cut.width < 95 and cut.height < 95
    q = packs.quality(cut, 200 * 200, (40, 214, 70))
    assert q["ok"] and q["residue"] < 0.01
    dirty = Image.new("RGBA", (100, 100), (225, 205, 190, 255))
    ImageDraw.Draw(dirty).rectangle([0, 0, 60, 60], fill=(236, 70, 150, 255))  # a pink pool left in
    assert not packs.quality(dirty)["ok"]
    # measured against the key's true colour, not an off-tint background: a rose-pink patch on a "magenta" picture
    rose = Image.new("RGBA", (100, 100), (90, 140, 60, 255))
    ImageDraw.Draw(rose).rectangle([0, 0, 60, 60], fill=(230, 110, 170, 255))
    assert not packs.quality(rose, None, packs._KEY_RGB["magenta"])["ok"]


def test_second_theme_and_keys():
    assert {t["id"] for t in packs.themes()} >= {"temperate", "camps_taverns"}
    assert packs.key_for("decal.twigs", {"what": "a few scattered twigs"}) == "green"  # brown: not a plant for keying
    assert packs.key_for("tent.large", {"what": "a canvas pavilion tent"}) == "green"


def test_flagged_pictures_are_found_and_painted_again(client, pack):
    m = packs.load(pack)
    v = m["assets"]["crate"]["variants"][0]
    pic = packs.file_path(pack, v["file"])
    im = Image.open(pic).convert("RGBA")
    key = packs._KEY_RGB[v.get("key") or "magenta"]  # a pool of its own key colour left in
    ImageDraw.Draw(im).rectangle([0, 0, im.width, im.height // 2], fill=key + (255,))
    im.save(pic)
    packs._picture.cache_clear()
    flagged = client.post(f"/api/studio/packs/{pack}/audit").json()["flagged"]
    assert flagged == [["crate", 0]]
    got = client.post(f"/api/studio/packs/{pack}/reroll", json={"flagged": True}).json()
    assert got["items"] == [["crate", 0]]
    assert _wait(client, got["job"]["id"])["status"] == "done"
    after = client.get(f"/api/studio/packs/{pack}").json()["assets"]["crate"]["variants"][0]
    assert after["file"] and after["file"] != v["file"]
    assert client.post(f"/api/studio/packs/{pack}/audit").json()["flagged"] == []


def test_scatter_keeps_out_of_buildings_and_missing_art_is_left_out():
    d = Document.model_validate({"squares_w": 20, "squares_h": 20, "px_per_square": 20, "seed": 1, "layers": [
        {"id": "s", "kind": "structures", "items": [{"pts": [[5, 5], [15, 5], [15, 15], [5, 15]]}]},
        {"id": "o", "kind": "objects", "items": [{"scatter": ["decal.leaves"], "density": 2, "clump": 0.3}]}]})
    placed = Renderer(d).scatter(d.layers[1].items[0], 7, [])
    assert placed and not any(5.2 < s.x < 14.8 and 5.2 < s.y < 14.8 for s, _ in placed)
    ghost = _doc(layers=[{"id": "o", "kind": "objects", "items": [{"asset": "decal.not-painted-yet", "x": 5, "y": 4}]}])
    assert render(ghost).tobytes() == render(_doc()).tobytes()  # the table's copy: nothing, not a red marker
    assert render(ghost, for_table=False).tobytes() != render(_doc(), for_table=False).tobytes()  # the DM sees it


def _bought_zip() -> bytes:
    import io
    import zipfile
    r = np.random.default_rng(1)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        def put(name, img):
            b = io.BytesIO()
            img.save(b, "PNG")
            z.writestr(name, b.getvalue())
        put("Textures/Grass_Tile.png", Image.fromarray(r.integers(60, 160, (400, 400, 3)).astype(np.uint8)))
        for k in (1, 2):  # two variants of one tree, padded to their scale (256 px at 100 px per square)
            t = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
            ImageDraw.Draw(t).ellipse([20, 20, 236, 236], fill=(40, 120 + k * 10, 50, 255))
            put(f"Trees/Oak_Tree_A{k}.png", t)
        leaf = Image.new("RGBA", (60, 40), (0, 0, 0, 0))
        ImageDraw.Draw(leaf).ellipse([5, 5, 55, 35], fill=(200, 120, 30, 255))
        put("Clutter/Leaves_01.png", leaf)
        tab = Image.new("RGBA", (200, 120), (0, 0, 0, 0))
        ImageDraw.Draw(tab).rectangle([10, 10, 190, 110], fill=(120, 80, 40, 255))
        put("Furniture/Table_Long.png", tab)
        z.writestr("Furniture/broken.png", b"not a picture")
        z.writestr("readme.txt", b"licence")
    return buf.getvalue()


def test_a_bought_pack_is_imported_and_drawn(client):
    from app.studio import importer
    assert importer.asset_name("Trees/Oak_Tree_A1.png") == "oak_tree"
    assert importer.asset_name("barrel_03.webp") == "barrel"
    got = client.post("/api/studio/packs/import", data={"title": "Bought wilds", "px_per_square": "100"},
                      files={"file": ("wilds.zip", _bought_zip(), "application/zip")}).json()
    pid = got["pack"]["id"]
    assert any("broken.png" in s for s in got["skipped"])
    m = client.get(f"/api/studio/packs/{pid}").json()["assets"]
    assert m["grass_tile"]["kind"] == "material"
    assert m["oak_tree"]["kind"] == "object" and len(m["oak_tree"]["variants"]) == 2
    assert 2.1 < m["oak_tree"]["size"] < 2.2  # its trimmed size (217 px of the 256 px frame) at 100 px per square
    assert m["decal.leaves"]["kind"] == "decal"
    assert m["table_long"]["turn"] is False
    assert client.post(f"/api/studio/packs/{pid}/audit").json()["flagged"] == []  # no key colour to check
    doc = _doc(base="grass_tile", layers=[{"id": "o", "kind": "objects", "items": [{"asset": "oak_tree", "x": 5, "y": 4}]}])
    plain = np.asarray(render(doc), np.float32)
    both = Document.model_validate({**doc.model_dump(), "pack": [pid, "no-such-pack"]})
    assert np.abs(np.asarray(render(both), np.float32) - plain).mean() > 2  # drawn with the bought art
    assert client.post("/api/studio/packs/import", files={"file": ("x.zip", b"nope", "application/zip")}).status_code == 400
