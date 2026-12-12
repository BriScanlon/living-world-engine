"""The ComfyUI pool (#143): the engine's list, which servers fit a graph, and the least busy one."""
from __future__ import annotations

import asyncio
import os
import tempfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="vtt-pool-"))
os.environ.setdefault("MOCK_AI_PIPELINE", "true")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.pipeline import comfy_pool  # noqa: E402

GRAPH = {"1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "flux1-dev-fp8.safetensors"}},
         "2": {"class_type": "LoraLoader", "inputs": {"lora_name": "maps.safetensors", "model": ["1", 0]}}}


def test_the_pool_goes_where_the_models_are_and_the_queue_is_shortest(monkeypatch, tmp_path):
    monkeypatch.setenv("COMFY_POOL_FILE", str(tmp_path / "pool.json"))
    has = {"checkpoints": ["flux1-dev-fp8.safetensors"], "loras": ["sub\maps.safetensors", "maps.safetensors"]}
    comfy_pool.save([{"url": "http://a:8188/", "name": "a", "models": has},
                     {"url": "http://b:8188", "name": "b", "models": {"checkpoints": ["other.safetensors"]}},
                     {"url": "http://c:8188", "name": "c"},  # didn't say: may try
                     {"url": "ftp://d", "name": "d"}])
    assert comfy_pool.needs(GRAPH) == [(("checkpoints",), "flux1-dev-fp8.safetensors"), (("loras",), "maps.safetensors")]
    assert comfy_pool.candidates("http://base:8188", GRAPH) == ["http://base:8188", "http://a:8188", "http://c:8188"]
    queues = {"http://base:8188": 2, "http://a:8188": 0, "http://c:8188": None}

    async def fake(c, url):
        return queues[url]
    monkeypatch.setattr(comfy_pool, "_queue_length", fake)
    assert asyncio.run(comfy_pool.pick("http://base:8188", GRAPH)) == "http://a:8188"
    queues["http://a:8188"] = 2
    assert asyncio.run(comfy_pool.pick("http://base:8188", GRAPH)) == "http://base:8188"  # a tie: the configured one
    queues.update({"http://base:8188": None, "http://a:8188": None})
    assert asyncio.run(comfy_pool.pick("http://base:8188", GRAPH)) == "http://base:8188"  # nothing up: as before
    comfy_pool.save([])
    assert asyncio.run(comfy_pool.pick("http://base:8188", GRAPH)) == "http://base:8188"  # no pool: no lookups


def test_a_single_vtt_takes_the_pool_itself(monkeypatch, tmp_path):
    monkeypatch.setenv("COMFY_POOL_FILE", str(tmp_path / "pool.json"))
    client = TestClient(app)
    assert client.put("/api/comfy-pool", json={"servers": [{"url": "http://a:8188", "name": "a"}]}).json() == {"servers": 1}
    assert [s["url"] for s in client.get("/api/comfy-pool").json()["servers"]] == ["http://a:8188"]
