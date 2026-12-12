"""The battle-map farm (#158): the engine's list of workers, and each job sent to the least busy one and polled
there to the end."""
from __future__ import annotations

import asyncio
import os
import tempfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="vtt-farm-"))
os.environ.setdefault("MOCK_AI_PIPELINE", "true")

import httpx  # noqa: E402
import pytest  # noqa: E402

from app.config import settings  # noqa: E402
from app.pipeline import battlemap_pool, battlemaps  # noqa: E402


@pytest.fixture
def farm(monkeypatch, tmp_path):
    monkeypatch.setenv("BATTLEMAP_POOL_FILE", str(tmp_path / "farm.json"))
    object.__setattr__(settings, "battlemap_url", "http://base:8095")
    object.__setattr__(settings, "battlemap_key", "base-key")
    yield
    object.__setattr__(settings, "battlemap_url", "")
    object.__setattr__(settings, "battlemap_key", "")


def _health(by_host):
    """A mock transport answering /health per host: (ok, queued, lanes), or None (down)."""
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host, request.headers.get("X-Battlemap-Key")))
        h = by_host.get(request.url.host)
        if h is None:
            raise httpx.ConnectError("down")
        ok, queued, lanes = h
        return httpx.Response(200, json={"ok": ok, "queued": queued, "lanes": lanes})
    return handler, seen


_REAL_CLIENT = httpx.AsyncClient


def _use(monkeypatch, handler):
    monkeypatch.setattr(battlemap_pool.httpx, "AsyncClient",
                        lambda **kw: _REAL_CLIENT(transport=httpx.MockTransport(handler), **kw))


def test_the_farm_list_keeps_only_web_addresses_and_the_configured_worker_comes_first(farm):
    assert battlemap_pool.save([{"url": "http://a:8095/", "name": "a", "key": "ka"}, {"url": "file:///x"},
                                {"url": "http://base:8095", "name": "dup"}, "junk"]) == 2
    assert [(w.url, w.key, w.name) for w in battlemap_pool.workers()] == [
        ("http://base:8095", "base-key", ""), ("http://a:8095", "ka", "a")]


def test_a_job_goes_to_the_worker_with_least_waiting_a_lane(farm, monkeypatch):
    battlemap_pool.save([{"url": "http://a:8095", "name": "a", "key": "ka"},
                         {"url": "http://b:8095", "name": "b", "key": "kb"},
                         {"url": "http://c:8095", "name": "c"}])
    handler, seen = _health({"base": (True, 3, 1), "a": (True, 2, 2), "b": (False, 0, 2), "c": None})
    _use(monkeypatch, handler)
    assert asyncio.run(battlemap_pool.pick()).name == "a"  # 1 a lane; b can't render (not ok), c is down
    assert ("a", "ka") in seen and ("base", "base-key") in seen  # each asked with its own key
    handler, _ = _health({"base": (True, 2, 2), "a": (True, 1, 1)})
    _use(monkeypatch, handler)
    assert asyncio.run(battlemap_pool.pick()).url == "http://base:8095"  # a tie: the configured one
    handler, _ = _health({})
    _use(monkeypatch, handler)
    assert asyncio.run(battlemap_pool.pick()).url == "http://base:8095"  # nothing answers: the configured one


def test_with_no_worker_configured_the_farm_alone_does_the_work(farm, monkeypatch):
    object.__setattr__(settings, "battlemap_url", "")
    assert asyncio.run(battlemap_pool.pick()) is None
    battlemap_pool.save([{"url": "http://a:8095", "name": "a", "key": "ka"}])
    w = asyncio.run(battlemap_pool.pick())
    assert (w.url, w.headers()) == ("http://a:8095", {"X-Battlemap-Key": "ka"})


def test_health_answers_for_the_first_worker_that_is_ok(farm, monkeypatch):
    battlemap_pool.save([{"url": "http://a:8095", "name": "a", "key": "ka"}])
    handler, _ = _health({"a": (True, 0, 2)})  # the configured one is down
    monkeypatch.setattr(battlemaps, "_client", lambda w: httpx.AsyncClient(
        base_url=w.url, headers=w.headers(), transport=httpx.MockTransport(handler)))
    h = asyncio.run(battlemaps.health())
    assert h["ok"] and h["worker"] == "a" and h["workers"] == 2
