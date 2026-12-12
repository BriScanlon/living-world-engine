"""Battle maps from the battle-map worker (app.pipeline.battlemaps), against a fake worker on a mock transport."""

from __future__ import annotations

import base64
import io
import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="vtt-battlemaps-"))
os.environ.update(MOCK_AI_PIPELINE="true", WATCH_INBOX="false")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
import pytest  # noqa: E402
from PIL import Image  # noqa: E402

from app.config import settings  # noqa: E402
from app.pipeline import battlemaps  # noqa: E402

PLAN = {"type": "FeatureCollection", "features": [{"type": "Feature", "id": "earth", "geometry": None}]}


class FakeWorker:
    """Answers like battlemap.worker: a job that is running once, then done; ``painted`` as given."""

    def __init__(self, painted: bool = True, drops: int = 0):
        self.painted = painted
        self.drops = drops  # polls answered by dropping the connection
        self.jobs: dict[str, dict] = {}
        self.polls = 0
        self.clean_asked = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/health":
            return httpx.Response(200, json={"ok": True, "comfy": self.painted})
        if path == "/jobs" and request.method == "POST":
            self.jobs["j1"] = json.loads(request.content)
            return httpx.Response(200, json={"id": "j1", "status": "queued"})
        if path == "/jobs/j1":
            if self.drops:
                self.drops -= 1
                raise httpx.RemoteProtocolError("Server disconnected without sending a response.", request=request)
            self.polls += 1
            if self.polls < 2:
                return httpx.Response(200, json={"id": "j1", "status": "running", "stage": "render", "progress": 0.1})
            return httpx.Response(200, json={"id": "j1", "status": "done", "stage": "done", "progress": 1.0,
                                             "painted": self.painted, "condition": "worn", "px_per_square": 70,
                                             "squares": [40, 28], "margin": self.jobs["j1"].get("margin", 0)})
        if path == "/jobs/j1/image":
            self.clean_asked = self.clean_asked or request.url.params.get("clean") == "true"
            padded = request.url.params.get("padded") == "true"
            buf = io.BytesIO()
            Image.new("RGB", (3360, 2520) if padded else (2800, 1960), (120, 110, 90)).save(buf, "JPEG")
            return httpx.Response(200, content=buf.getvalue(), headers={"content-type": "image/jpeg"})
        return httpx.Response(404)


@pytest.fixture
def worker(monkeypatch):
    fake = FakeWorker()
    object.__setattr__(settings, "battlemap_url", "http://worker.test")
    monkeypatch.setattr(battlemaps, "POLL_S", 0.01)
    monkeypatch.setattr(battlemaps, "_client", lambda w: httpx.AsyncClient(
        base_url="http://worker.test", transport=httpx.MockTransport(fake.handler)))
    yield fake
    object.__setattr__(settings, "battlemap_url", "")


def _wait(client, job_id: str) -> dict:
    for _ in range(200):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "error"):
            return job
        time.sleep(0.05)
    raise AssertionError("job never finished")


def test_without_a_worker_the_api_says_so():
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as client:
        r = client.post("/api/battlemaps", json={"plan": PLAN})
        assert r.status_code == 503
        assert client.get("/api/battlemaps/health").json()["configured"] is False


def test_a_plan_becomes_a_map_at_true_scale(worker):
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as client:
        r = client.post("/api/battlemaps", json={"plan": PLAN, "at": "gate", "description": "an old harbour",
                                                 "title": "The Gate", "tags": ["lwe-place:x"]})
        assert r.status_code == 200
        assert client.get("/api/jobs").json()[0]["input"]["plan"] is None  # on disk, not in the job's row
        job = _wait(client, r.json()["id"])
        assert job["status"] == "done", job
        sent = worker.jobs["j1"]
        assert sent["plan"] == PLAN and sent["at"] == "gate" and sent["description"] == "an old harbour"
        asset = client.get(f"/api/maps/{job['result_asset_id']}").json()
        assert asset["source"] == "battlemap"
        assert worker.clean_asked and asset["still_path"].endswith("-clean.jpg")  # the atlas gets the clean one
        assert {"lwe-place:x", "lwe-battlemap", "condition:worn"} <= set(asset["tags"])
        view = client.get(f"/api/maps/{job['result_asset_id']}/view").json()
        assert view["pxPerSquare"] == 70 and view["metresPerPx"] == round(1.524 / 70, 6)
        assert not list(Path(settings.uploads_dir).glob("*.battlemap.json"))  # the plan's file is cleared up


def test_an_unpainted_map_says_why(worker):
    worker.painted = False
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as client:
        job = _wait(client, client.post("/api/battlemaps", json={"plan": PLAN}).json()["id"])
        assert job["status"] == "done" and "unreachable" in job["message"]


def test_a_saved_plan_without_geometry_is_refused(worker):
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as client:
        assert client.post("/api/battlemaps", json={"plan_id": "nope"}).status_code == 409
        assert client.post("/api/battlemaps", json={"plan_id": "../x"}).status_code == 422
        assert client.post("/api/battlemaps", json={"plan": PLAN, "condition": "shiny"}).status_code == 422


def test_a_tile_keeps_its_padded_picture_for_the_next_one(worker):
    """A map with a margin keeps the worker's padded picture; the map made next to it later sends that picture to
    the worker as its context, placed by the offset the engine gave."""
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as client:
        first = _wait(client, client.post("/api/battlemaps", json={"plan": PLAN, "margin": 4}).json()["id"])
        a = first["result_asset_id"]
        assert (settings.maps_dir / f"{a}-padded.jpg").exists()
        worker.polls = 0
        r = client.post("/api/battlemaps", json={"plan": PLAN, "margin": 4,
                                                 "context": [{"map_id": a, "dx": 60.96, "dy": 0},
                                                             {"map_id": "gone", "dx": -60.96, "dy": 0}]})
        assert _wait(client, r.json()["id"])["status"] == "done"
        ctx = worker.jobs["j1"]["context"]
        assert len(ctx) == 1 and ctx[0]["dx"] == 60.96  # the one we still have, padded; the missing one left out
        assert Image.open(io.BytesIO(base64.b64decode(ctx[0]["image"]))).size == (3360, 2520)
        assert client.post("/api/battlemaps", json={"plan": PLAN, "context": [{"map_id": "../x", "dx": 0, "dy": 0}]}
                           ).status_code == 422


def test_a_dropped_poll_does_not_lose_the_map(worker):
    """The worker may drop a poll's connection (closing an idle one as it is reused): the job is still running
    there, so the VTT asks again rather than failing a map that is nearly done."""
    from fastapi.testclient import TestClient

    from app.main import app
    worker.drops = 2
    with TestClient(app) as client:
        job = _wait(client, client.post("/api/battlemaps", json={"plan": PLAN}).json()["id"])
        assert job["status"] == "done", job
