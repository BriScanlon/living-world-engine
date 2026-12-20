"""The table screen (#251): a Studio map's rooms as fog shapes, the "between scenes" card, the engine's link."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="vtt-screen-"))
os.environ.setdefault("MOCK_AI_PIPELINE", "true")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.state import merge_known  # noqa: E402
from app.studio.document import Document  # noqa: E402
from app.studio.rooms import grow, rooms_of  # noqa: E402


def _dungeon(named: bool = True) -> dict:
    hall = {"pts": [[2, 2], [8, 2], [8, 6], [2, 6]], "thickness": 0.5}
    vault = {"pts": [[12, 2], [16, 2], [16, 6], [12, 6]], "thickness": 0.5}
    way = {"pts": [[8, 3.5], [12, 3.5], [12, 4.5], [8, 4.5]], "thickness": 0.5}
    if named:
        hall["name"], vault["name"] = "1. Entrance", "2. Treasure"
    return {"title": "Crypt", "squares_w": 20, "squares_h": 10, "base": "dirt",
            "layers": [{"id": "secret", "kind": "structures", "dm_only": True, "items": [vault]},
                       {"id": "ways", "kind": "structures", "items": [way]},
                       {"id": "rooms", "kind": "structures", "items": [hall]}]}


def test_grow_pushes_a_room_out_by_its_walls_whichever_way_it_is_wound():
    sq = [(0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (0.0, 4.0)]
    for pts in (sq, sq[::-1]):
        xs = [p[0] for p in grow(pts, 0.5)]
        assert min(xs) == -0.5 and max(xs) == 4.5


def test_named_rooms_only_when_named_secret_ones_marked():
    rooms = rooms_of(Document.model_validate(_dungeon()))
    assert [r["name"] for r in rooms] == ["2. Treasure", "1. Entrance"]  # corridors (unnamed) left out
    assert rooms[0]["secret"] and not rooms[1]["secret"]
    hall = rooms[1]
    assert hall["centre"] == [0.25, 0.4]  # squares 5,4 of 20 x 10
    xs = [p[0] for p in hall["pts"]]
    assert min(xs) == pytest.approx(1.5 / 20) and max(xs) == pytest.approx(8.5 / 20)
    # nothing named: every room of the visible layers, numbered, secret layers left out
    plain = rooms_of(Document.model_validate(_dungeon(named=False)))
    assert [r["name"] for r in plain] == ["Room 1", "Room 2"] and not any(r["secret"] for r in plain)


def test_rooms_route_for_an_exported_studio_map():
    with TestClient(app) as client:
        doc_id = client.post("/api/studio", json={"doc": _dungeon()}).json()["id"]
        asset = client.post(f"/api/studio/{doc_id}/export", json={}).json()["asset"]
        rooms = client.get(f"/api/maps/{asset['id']}/rooms").json()["rooms"]
        assert {r["name"] for r in rooms} == {"1. Entrance", "2. Treasure"}
        # each room is a fog op the server takes as it is
        from app.state import sanitize_fog_op
        assert sanitize_fog_op({"mode": "reveal", "shape": "poly", "pts": rooms[0]["pts"]})
        assert client.get("/api/maps/nope/rooms").status_code == 404
        assert "engineUrl" in client.get("/api/config").json()


def test_the_between_scenes_card_is_a_display_setting():
    display = {"playbackRate": 1.0, "blackout": False, "card": ""}
    assert merge_known(display, {"blackout": True, "card": "Between scenes"})
    assert display == {"playbackRate": 1.0, "blackout": True, "card": "Between scenes"}
    assert not merge_known(display, {"card": "x" * 100})  # too long: ignored
