"""Helper machines (epic #137), phase 1 (#138): join codes, keys, leases, and world blocks built by a helper.

The helper talks to the real routes through FastAPI's TestClient (an httpx client) and builds in its own process
(workers=0), so it sees the shrunk test world as the server does."""
import json
import shutil
import threading
import time

import pytest
from fastapi.testclient import TestClient

import agents
from atlas import blockgen, blockrun, blocks, outer
from atlas.azgaar import AzgaarWorld
from atlas.sample_world import generate
from wizard.builder import REGION_SIZES

SLUG = "helpers-test"


@pytest.fixture()
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_DIR", str(tmp_path / "atlas"))
    from config import get_settings
    get_settings.cache_clear()
    agents.reset()
    yield tmp_path
    agents.reset()
    get_settings.cache_clear()


@pytest.fixture()
def client(data):
    from main import app
    return TestClient(app)  # not as a context manager: no start-up (no database needed)


def _join(client, name="spare-pc"):
    code = client.post("/api/machines/join-codes").json()["code"]
    r = client.post("/api/agents/join", json={"code": code, "name": name})
    assert r.status_code == 200
    return r.json()


def test_a_join_code_works_once_and_a_key_signs_the_machine_in(client):
    code = client.post("/api/machines/join-codes").json()["code"]
    first = client.post("/api/agents/join", json={"code": code, "name": "spare-pc"})
    assert first.status_code == 200 and first.json()["key"]
    assert client.post("/api/agents/join", json={"code": code}).status_code == 403  # once only
    assert client.post("/api/agents/join", json={"code": "nope"}).status_code == 403
    key = first.json()["key"]
    stored = json.loads((agents._file()).read_text())
    assert key not in json.dumps(stored)  # only its hash is kept
    hdr = {"X-LWE-Agent-Key": key}
    assert client.post("/api/agents/lease", json={"kinds": ["world-block"]}, headers=hdr).status_code == 204
    assert client.post("/api/agents/lease", json={}, headers={"X-LWE-Agent-Key": "wrong"}).status_code == 401
    listing = client.get("/api/machines").json()
    assert {k: listing["versions"][k] for k in ("block", "frame")} == {"block": blockgen.BLOCK_VERSION, "frame": blocks.FRAME_VERSION}
    m = listing["machines"]
    assert [x["name"] for x in m] == ["spare-pc"] and m[0]["online"]
    assert client.patch(f"/api/machines/{m[0]['id']}", json={"enabled": False}).status_code == 200
    assert client.post("/api/agents/lease", json={}, headers=hdr).status_code == 401  # switched off
    assert client.delete(f"/api/machines/{m[0]['id']}").status_code == 200
    assert client.get("/api/machines").json()["machines"] == []


def test_only_admins_manage_machines(client, monkeypatch):
    import auth
    monkeypatch.setattr(auth, "current", lambda: auth.User("someone", "Someone", (), False))
    assert client.post("/api/machines/join-codes").status_code == 403
    assert client.get("/api/machines").status_code == 403


def test_a_job_a_machine_goes_quiet_on_goes_back(data, monkeypatch):
    back, queue = [], ["a", "b"]
    agents.offer(agents.Offer("world-block", "k", lambda r: {"block": queue.pop()} if queue else None,
                              lambda p, f: None, lambda p, why: back.append((p["block"], why))))
    ls = agents.lease("m-1", {"kinds": ["world-block"]})
    assert ls.payload == {"block": "b"} and agents.outstanding("k") == 1
    assert agents.lease("m-1", {"kinds": ["something-else"]}) is None
    monkeypatch.setattr(agents, "LEASE_S", -1.0)
    agents.sweep()
    assert back == [("b", "lease ran out")] and agents.outstanding("k") == 0
    ls = agents.lease("m-2", {"kinds": ["world-block"]})
    assert agents.fail("m-2", ls.id, "out of memory") and back[-1] == ("a", "out of memory")


@pytest.fixture()
def world(data, monkeypatch):
    for k, v in {"PLANET_KM": (14000.0, 8000.0), "CELL_KM": 180.0, "MAX_TOWNS": 60, "N_STATES": 6,
                 "NOISE_SCALE": 3.0}.items():
        monkeypatch.setattr(outer, k, v)
    monkeypatch.setattr(blocks, "BLOCK_KM", 2200.0)
    for k, v in {"CELL_KM": 70.0, "MARGIN_KM": 200.0, "CHANNEL_KM": 42.0, "VALLEY_KM": 140.0, "COAST_POINTS": 8_000,
                 "TOWN_SPACING_KM": 140.0, "PROVINCE_KM2": 200_000.0, "RIVER_FLUX": 4.0}.items():
        monkeypatch.setattr(blockgen, k, v)
    from atlas.service import atlas_path
    folder = atlas_path(SLUG)
    folder.mkdir(parents=True)
    raw = generate(11, land="continents", climate="temperate", n_states=3, **REGION_SIZES["small"])
    (folder / "source.full.json").write_text(json.dumps(raw), encoding="utf-8")
    layers = AzgaarWorld.load(folder / "source.full.json", SLUG).layers(detail=False)
    (folder / "land.geojson").write_text(json.dumps(layers["land"]), encoding="utf-8")
    fr = blocks.ensure_frame(folder, SLUG)
    return folder, fr


def _layers(folder, bid):
    d = blockgen.blocks_dir(folder) / bid
    return {p.name: p.read_bytes() for p in sorted(d.iterdir()) if p.suffix == ".geojson"}


def test_a_helper_and_the_server_share_a_worlds_blocks(client, world):
    from helper.run import Helper
    folder, fr = world
    n = 4
    want = [b.id for b in blockrun.order(fr)][:n]
    key = _join(client)["key"]
    st, made = {}, []
    t = threading.Thread(target=lambda: made.extend(
        blockrun.build_all(folder, SLUG, limit=n, status=st, helpers=True)))
    t.start()
    deadline = time.time() + 30
    while not agents._offers and time.time() < deadline:  # the builder is offering its blocks
        time.sleep(0.05)
    sent = Helper(client, key, workers=0, work=folder.parent / "helper-work").run_once()
    t.join(300)
    assert not t.is_alive()
    assert sent >= 1 and st["helpers"] == sent  # the helper took some (from the far end)...
    assert sorted(made) == sorted(want) and st["done"] == n  # ...and every block was made once
    assert not agents._offers and not agents.leases()  # the builder took its offer back when done
    # a helper's block is the same as one made here
    helped = want[-1]  # the far end: the helper's first lease
    here = folder.parent / "here"
    shutil.copytree(folder, here)
    shutil.rmtree(blockgen.blocks_dir(here))
    blockgen.build_block(here, SLUG, fr, helped)
    assert _layers(here, helped) == _layers(folder, helped)


def test_a_helpers_result_is_checked(world, tmp_path):
    import io
    import tarfile
    folder, fr = world
    bid = blockrun.order(fr)[0].id
    bad = tmp_path / "bad.tar"
    with tarfile.open(bad, "w") as tf:
        data = b"{}"
        info = tarfile.TarInfo("../escape.geojson")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    with pytest.raises(ValueError):
        blockrun.receive(folder, bid, bad)
    assert not blockgen.block_made(folder, bid) and not list(blockgen.blocks_dir(folder).glob("*.part"))


def test_the_engine_serves_its_own_code_and_the_linux_installer(client, tmp_path):
    import io
    import tarfile
    from helper.package import backend_root, code_version
    r = client.get("/api/agents/package.tar.gz")  # no key: a machine installing hasn't joined yet
    assert r.status_code == 200
    with tarfile.open(fileobj=io.BytesIO(r.content)) as tf:
        names = tf.getnames()
        tf.extractall(tmp_path / "app", filter="data")
    assert "helper/run.py" in names and "atlas/blockgen.py" in names and "requirements.txt" in names
    assert not any(n.startswith("tests/") or "__pycache__" in n or n.endswith(".pyc") for n in names)
    # the helper's fingerprint of the unpacked code is the engine's
    assert code_version(tmp_path / "app") == code_version(backend_root()) == r.headers["X-LWE-Code-Version"]
    assert client.get("/api/agents/package.tar.gz").content == r.content  # the same code, the same bytes
    assert client.get("/api/machines").json()["versions"]["code"] == r.headers["X-LWE-Code-Version"]
    for script in ("install.sh", "uninstall.sh"):
        text = client.get(f"/api/agents/{script}").text
        assert text.startswith("#!/bin/sh") and "@ENGINE@" not in text and "\r" not in text
        assert "http://testserver" in text  # where it was fetched from (or AGENT_PUBLIC_URL)


def test_a_helper_needs_only_its_own_requirements():
    """requirements-helper.txt is all a Linux helper installs: the code it runs mustn't import the rest."""
    import subprocess
    import sys
    from helper.package import backend_root
    code = r'''
import importlib.abc, sys
BLOCK = {"terminusdb_client", "fastapi", "starlette", "uvicorn", "langgraph", "openai", "rapidfuzz", "frontmatter",
         "pypdf", "docx", "multipart"}
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name.split(".")[0] in BLOCK:
            raise ImportError("a helper must not need " + name)
sys.meta_path.insert(0, Block())
import helper.run, atlas.blockgen, atlas.blocks, atlas.vector_tiles
helper.run.versions()
'''
    r = subprocess.run([sys.executable, "-c", code], cwd=backend_root(), capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]


def test_the_windows_installer(client, monkeypatch):
    """#141: install.ps1 served with the engine filled in; the .msi's source runs it as SYSTEM after the files are in
    place (and uninstall.ps1 before they go); the .msi is admins' only, and needs wixl."""
    import shutil
    import xml.etree.ElementTree as ET
    import auth
    from helper import msi
    text = client.get("/api/agents/install.ps1").text
    assert "http://testserver" in text and "@ENGINE@" not in text and "\r\n" in text
    assert client.get("/api/agents/uninstall.ps1").status_code == 200
    assert client.get("/api/agents/run.py").status_code == 404  # only the four scripts
    root = ET.fromstring(msi.wxs("http://engine:8010", "ABC-123"))
    ns = {"w": "http://schemas.microsoft.com/wix/2006/wi"}
    props = {p.get("Id"): p.get("Value") for p in root.iter("{%s}Property" % ns["w"])}
    assert props["ENGINE"] == "http://engine:8010" and props["JOIN"] == "ABC-123"
    assert ET.fromstring(msi.wxs("http://e")).find(".//w:Property[@Id='JOIN']", ns).get("Value") == " "  # trimmed
    acts = {a.get("Id"): a for a in root.iter("{%s}CustomAction" % ns["w"])}
    assert acts["RunInstall"].get("Impersonate") == "no" and acts["RunInstall"].get("Execute") == "deferred"
    assert 'install.ps1" -Engine "[ENGINE]" -Join "[JOIN]"' in acts["RunInstall"].get("ExeCommand")
    seq = {c.get("Action"): c for c in root.iter("{%s}Custom" % ns["w"])}
    # inside InstallInitialize (1500) .. InstallFinalize (6600): before RemoveFiles (3500), after InstallFiles (4000)
    assert 1500 < int(seq["RunUninstall"].get("Sequence")) < 3500 < 4000 < int(seq["RunInstall"].get("Sequence")) < 6600
    monkeypatch.setattr(msi, "available", lambda: False)
    assert client.get("/api/machines/helper.msi?code=ABC-123").status_code == 503
    monkeypatch.setattr(msi, "available", lambda: True)
    assert client.get("/api/machines/helper.msi?code=bad code!").status_code == 422
    if shutil.which("wixl"):
        r = client.get("/api/machines/helper.msi?code=ABC-123")
        assert r.status_code == 200 and r.content[:8] == bytes.fromhex("d0cf11e0a1b11ae1")  # an OLE compound file
    monkeypatch.setattr(auth, "current", lambda: auth.User("someone", "Someone", (), False))
    assert client.get("/api/machines/helper.msi").status_code == 403


def test_machines_offer_their_ollama(client, monkeypatch):
    """#142: what an online, switched-on machine reports of its Ollama reaches the pool; the page says if it's usable."""
    from llm import pool
    code = client.post("/api/machines/join-codes").json()["code"]
    key = client.post("/api/agents/join", json={"code": code, "name": "gpu-box"}).json()["key"]
    caps = {"ollama": {"url": "http://10.0.0.9:11434/v1", "models": ["llama3:latest"]}}
    hdr = {"X-LWE-Agent-Key": key}
    assert client.post("/api/agents/lease", json={"kinds": [], "capabilities": caps}, headers=hdr).status_code == 204
    assert [(s["name"], s["models"]) for s in agents.services("ollama")] == [("gpu-box", ["llama3:latest"])]
    monkeypatch.setattr(pool, "healthy", lambda url: url == "http://10.0.0.9:11434/v1")
    monkeypatch.setenv("LLM_MODEL", "llama3")
    from config import get_settings
    get_settings.cache_clear()
    try:
        m = client.get("/api/machines").json()["machines"][0]
        assert m["capabilities"]["ollama"]["serves"] and m["capabilities"]["ollama"]["reachable"]
        assert [e.name for e in pool.helper_endpoints("llama3")] == ["gpu-box"]
        assert pool.helper_endpoints("other:7b") == []
        aid = m["id"]
        client.patch(f"/api/machines/{aid}", json={"enabled": False})
        assert agents.services("ollama") == []  # switched off: nothing of it is used
        client.patch(f"/api/machines/{aid}", json={"enabled": True})
        caps["ollama"]["url"] = "file:///etc/passwd"  # only http(s) addresses are taken
        client.post("/api/agents/lease", json={"kinds": [], "capabilities": caps}, headers=hdr)
        assert agents.services("ollama") == []
    finally:
        get_settings.cache_clear()


def test_machines_offer_their_comfyui_to_the_table(client, monkeypatch):
    """#143: a reachable helper ComfyUI is pushed to the VTT when the list changes; the page shows model counts
    without touching the stored report (the pool needs the names)."""
    from vtt_link import client as vtt, comfy_pool
    code = client.post("/api/machines/join-codes").json()["code"]
    key = client.post("/api/agents/join", json={"code": code, "name": "paint-box"}).json()["key"]
    models = {"checkpoints": ["a.safetensors", "b.safetensors"], "loras": ["c.safetensors"]}
    caps = {"comfyui": {"url": "http://10.0.0.8:8188", "gpu": "Some GPU", "vram_gb": 24.0, "models": models}}
    client.post("/api/agents/lease", json={"kinds": [], "capabilities": caps}, headers={"X-LWE-Agent-Key": key})
    monkeypatch.setattr(comfy_pool, "healthy", lambda url: True)
    monkeypatch.setattr(vtt, "configured", lambda: True)
    sent = []
    monkeypatch.setattr(comfy_pool, "push", lambda pool: sent.append(pool))
    comfy_pool._last.update(servers=None, at=0.0, error=None)
    assert comfy_pool.push_once() and sent[-1] == [{"url": "http://10.0.0.8:8188", "name": "paint-box", "models": models}]
    assert not comfy_pool.push_once()  # unchanged: not sent again until REFRESH_S
    m = client.get("/api/machines").json()["machines"][0]["capabilities"]["comfyui"]
    assert m["reachable"] and m["models"] == {"checkpoints": 2, "loras": 1}
    assert agents.services("comfyui")[0]["models"] == models  # the stored report keeps the names
    monkeypatch.setattr(comfy_pool, "healthy", lambda url: False)
    assert comfy_pool.push_once() and sent[-1] == []  # gone unreachable: the table stops using it
