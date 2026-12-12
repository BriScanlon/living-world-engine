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


def test_a_launched_helper_updates_itself_when_the_engine_changes(client, monkeypatch, tmp_path):
    """#144: the engine names its code on every lease answer; a helper run by helper.launch with other code finishes
    its work and asks to be updated (not one run by hand, nor one whose update just failed)."""
    from helper import run as hr
    from helper.package import backend_root, code_version
    code = client.post("/api/machines/join-codes").json()["code"]
    key = client.post("/api/agents/join", json={"code": code, "name": "box"}).json()["key"]
    r = client.post("/api/agents/lease", json={"kinds": []}, headers={"X-LWE-Agent-Key": key})
    assert r.status_code == 204 and r.headers["X-LWE-Code-Version"] == code_version(backend_root())
    h = hr.Helper(client, key, 0)
    h.lease()
    assert h.engine_code == code_version(backend_root()) and not h.wants_update()  # the same code
    monkeypatch.setattr(hr, "_code", "older-code")  # this helper runs other code than the engine
    assert not h.wants_update()  # run by hand: never
    monkeypatch.setenv("LWE_HELPER_LAUNCHER", "1")
    assert h.wants_update()
    err = tmp_path / "update-error.json"
    monkeypatch.setenv("LWE_HELPER_UPDATE_ERROR", str(err))
    err.write_text(json.dumps({"error": "disk full", "at": time.time()}))
    assert not h.wants_update() and hr.versions()["update_error"] == "disk full"  # just failed: wait
    err.write_text(json.dumps({"error": "disk full", "at": time.time() - hr.UPDATE_RETRY_S - 1}))
    assert h.wants_update()
    h.run()  # workers 0: nothing to do, so it stops at once to update (each lease names the engine's code again)
    assert h.update
    h.say_updating()
    m = client.get("/api/machines").json()["machines"][0]
    assert m["version"]["updating"] and m["version"]["updates"]


def test_the_launcher_swaps_in_the_engines_code(monkeypatch, tmp_path):
    """#144: helper.launch fetches the package, keeps the venv when the requirements didn't change, swaps the code
    folder; a failure keeps the old code. Its loop restarts the helper after an update and ends on any other exit."""
    import http.server
    import threading
    from helper import launch
    from helper.package import backend_root, code_version, tarball
    data = tarball(backend_root())

    class Engine(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            ok = self.path == "/api/agents/package.tar.gz"
            self.send_response(200 if ok else 404)
            self.send_header("X-LWE-Code-Version", code_version(backend_root()))
            self.end_headers()
            if ok:
                self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Engine)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        prefix = tmp_path / "LWE Helper"
        (prefix / "venv").mkdir(parents=True)
        app = prefix / "app"
        (app / "helper").mkdir(parents=True)
        (app / "helper" / "old.py").write_text("# the old code")
        (app / "requirements-helper.txt").write_bytes((backend_root() / "requirements-helper.txt").read_bytes())
        cfg = tmp_path / "helper.json"
        cfg.write_text(json.dumps({"engine": f"http://127.0.0.1:{srv.server_address[1]}"}))
        monkeypatch.setenv("LWE_HELPER_CONFIG", str(cfg))
        ran = []
        monkeypatch.setattr(launch.subprocess, "run", lambda *a, **k: ran.append(a))  # pip
        assert launch.update(prefix, app) == code_version(backend_root())
        assert ran == []  # same requirements: no pip
        assert (app / "helper" / "launch.py").exists() and not (app / "helper" / "old.py").exists()
        assert code_version(app) == code_version(backend_root()) and not (prefix / "app.old").exists()
        (app / "requirements-helper.txt").write_text("numpy\n")
        launch.update(prefix, app)
        assert len(ran) == 1 and "pip" in ran[0][0]  # changed requirements: pip, with the new file
        cfg.write_text(json.dumps({"engine": "http://127.0.0.1:9"}))  # nothing there
        with pytest.raises(Exception):
            launch.update(prefix, app)
        assert code_version(app) == code_version(backend_root())  # the old code stays
    finally:
        srv.shutdown()
    # the loop: 75 -> update -> start again; anything else ends it
    monkeypatch.setattr(launch, "layout", lambda: (prefix, app))
    monkeypatch.setattr(launch.os, "chdir", lambda p: None)
    exits, updated = [75, 75, 3], []
    monkeypatch.setattr(launch.subprocess, "call", lambda cmd, **k: exits.pop(0))
    monkeypatch.setattr(launch, "update", lambda p, a: updated.append(1) or ("v" if len(updated) == 1 else 1 / 0))
    monkeypatch.setattr(launch.sys, "argv", ["launch", "--workers", "2"])
    assert launch.main() == 3 and len(updated) == 2
    assert "ZeroDivisionError" in json.loads((prefix / "update-error.json").read_text())["error"]
    # updated to the same code twice in a row: the engine's package isn't what it names; say so (the helper then
    # waits an hour) instead of updating every few seconds
    exits = [75, 75, 3]
    monkeypatch.setattr(launch.subprocess, "call", lambda cmd, **k: exits.pop(0))
    monkeypatch.setattr(launch, "update", lambda p, a: "same")
    (prefix / "update-error.json").unlink()
    assert launch.main() == 3
    assert "again" in json.loads((prefix / "update-error.json").read_text())["error"]


def test_a_helper_started_any_way_runs_the_engines_code_and_updates(monkeypatch, tmp_path):
    """However a helper is started (a checkout's ``python -m helper``, an older service), it hands over to
    helper.launch, which keeps a copy of the engine's code beside the helper's settings and runs that: fetched on the
    first start, then updated like an installer's. One-offs and --no-update run as they are; no engine: as it is."""
    from helper import launch, run
    cfg = tmp_path / "LivingWorldHelper" / "helper.json"
    cfg.parent.mkdir()
    cfg.write_text(json.dumps({"engine": "http://127.0.0.1:9", "key": "k"}))
    monkeypatch.setenv("LWE_HELPER_CONFIG", str(cfg))
    monkeypatch.delenv("LWE_HELPER_LAUNCHER", raising=False)
    monkeypatch.delenv("LWE_HELPER_NO_UPDATE", raising=False)
    assert launch.managed() == (cfg.parent / "code", cfg.parent / "code" / "app")
    assert run._without_join(["--join", "abc", "--workers", "2", "--join=x", "--name", "n"]) == \
        ["--workers", "2", "--name", "n"]

    handed = []
    monkeypatch.setattr(launch, "main", lambda args: handed.append(args) or 0)
    with pytest.raises(SystemExit):
        run.main(["--workers", "2", "--no-ollama"])
    assert handed == [["--workers", "2", "--no-ollama"]]

    ran = []  # a one-off, or --no-update, or already under the launcher: the helper itself
    monkeypatch.setattr(run, "Helper", lambda *a, **k: type("H", (), {"run_once": lambda self: ran.append(1) or 0})())
    run.main(["--once"])
    assert ran == [1] and len(handed) == 1

    # the launcher outside an installer's layout: the first start fetches the engine's code, then runs it
    monkeypatch.undo()
    monkeypatch.setenv("LWE_HELPER_CONFIG", str(cfg))
    monkeypatch.setattr(launch, "layout", lambda: None)
    monkeypatch.setattr(launch.os, "chdir", lambda p: None)
    fetched, calls = [], []

    def fetch(prefix, app):
        fetched.append(app)
        app.mkdir(parents=True)
        return "v1"
    monkeypatch.setattr(launch, "update", fetch)
    monkeypatch.setattr(launch.subprocess, "call", lambda cmd, **k: calls.append(k["env"]) or 0)
    assert launch.main(["--workers", "2"]) == 0
    app = cfg.parent / "code" / "app"
    assert fetched == [app] and calls[0]["PYTHONPATH"] == str(app) and calls[0]["LWE_HELPER_LAUNCHER"] == "1"
    assert launch.main([]) == 0 and len(fetched) == 1  # there already: not fetched again until an update

    # no engine to fetch from on a first start: run this copy, as it is, never updated
    import shutil
    shutil.rmtree(app)
    monkeypatch.setattr(launch, "update", lambda p, a: 1 / 0)
    plain = []
    monkeypatch.setattr(run, "main", lambda args: plain.append(args))
    assert launch.main(["--workers", "2"]) == 0 and plain == [["--workers", "2", "--no-update"]]


def test_a_first_fetch_makes_the_code_folder(monkeypatch, tmp_path):
    """The managed copy's first fetch: no code folder yet, the requirements compared with what runs now."""
    import http.server
    import threading
    from helper import launch
    from helper.package import backend_root, code_version, tarball
    data = tarball(backend_root())

    class Engine(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("X-LWE-Code-Version", code_version(backend_root()))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Engine)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        cfg = tmp_path / "helper.json"
        cfg.write_text(json.dumps({"engine": f"http://127.0.0.1:{srv.server_address[1]}"}))
        monkeypatch.setenv("LWE_HELPER_CONFIG", str(cfg))
        ran = []
        monkeypatch.setattr(launch.subprocess, "run", lambda *a, **k: ran.append(a))
        prefix, app = launch.managed()
        assert launch.update(prefix, app) == code_version(backend_root())
        assert code_version(app) == code_version(backend_root()) and ran == []  # same requirements as this copy
        assert (app / "battlemap" / "worker.py").exists()
    finally:
        srv.shutdown()


def test_a_machine_is_given_only_what_its_switches_allow(client):
    """The Machines page switches each use of a machine: world building (jobs it leases), its Ollama and its
    ComfyUI; a job it holds is taken back when its use is switched off, and the rest keep going."""
    code = client.post("/api/machines/join-codes").json()["code"]
    key = client.post("/api/agents/join", json={"code": code, "name": "both-box"}).json()["key"]
    hdr = {"X-LWE-Agent-Key": key}
    caps = {"ollama": {"url": "http://10.0.0.7:11434/v1", "models": ["m"]},
            "comfyui": {"url": "http://10.0.0.7:8188", "gpu": "G", "vram_gb": 8.0, "models": None}}
    back, queue = [], ["a", "b", "c"]
    agents.offer(agents.Offer("world-block", "k", lambda r: {"block": queue.pop()} if queue else None,
                              lambda p, f: None, lambda p, why: back.append((p["block"], why))))
    report = {"kinds": ["world-block"], "capabilities": caps}
    assert client.post("/api/agents/lease", json=report, headers=hdr).status_code == 200
    aid = client.get("/api/machines").json()["machines"][0]["id"]
    assert client.get("/api/machines").json()["machines"][0]["uses"] == {"cpu": True, "ollama": True, "comfyui": True, "battlemap": True}

    assert client.patch(f"/api/machines/{aid}", json={"uses": {"cpu": False}}).status_code == 200
    assert back == [("c", "switched off on the Machines page")]  # the area it held goes back to the server
    assert client.post("/api/agents/lease", json=report, headers=hdr).status_code == 204  # and it gets no more
    assert [s["name"] for s in agents.services("ollama")] == ["both-box"]  # its other uses carry on
    assert [s["name"] for s in agents.services("comfyui")] == ["both-box"]

    client.patch(f"/api/machines/{aid}", json={"uses": {"ollama": False, "nonsense": False}})
    m = client.get("/api/machines").json()["machines"][0]
    assert m["uses"] == {"cpu": False, "ollama": False, "comfyui": True, "battlemap": True}
    assert agents.services("ollama") == [] and len(agents.services("comfyui")) == 1
    client.patch(f"/api/machines/{aid}", json={"uses": {"comfyui": False, "cpu": True}})
    assert agents.services("comfyui") == []
    assert client.post("/api/agents/lease", json=report, headers=hdr).status_code == 200  # world building again
    assert client.patch("/api/machines/m-nobody", json={"uses": {"cpu": False}}).status_code == 404
    agents.withdraw("k")


def test_machines_join_the_battlemap_farm(client, monkeypatch):
    """#158: a helper's battle-map worker (with its key) is pushed to the VTT while its machine and its "battle maps"
    use are on; the page never sees the key."""
    from vtt_link import battlemap_pool, client as vtt
    code = client.post("/api/machines/join-codes").json()["code"]
    key = client.post("/api/agents/join", json={"code": code, "name": "render-box"}).json()["key"]
    caps = {"battlemap": {"url": "http://10.0.0.6:8095", "key": "worker-secret", "ok": True, "lanes": 2,
                          "blender": True, "assets": True, "comfy": False}}
    client.post("/api/agents/lease", json={"kinds": [], "capabilities": caps}, headers={"X-LWE-Agent-Key": key})
    monkeypatch.setattr(battlemap_pool, "healthy", lambda url: True)
    monkeypatch.setattr(vtt, "configured", lambda: True)
    sent = []
    monkeypatch.setattr(battlemap_pool, "push", lambda farm: sent.append(farm))
    battlemap_pool._last.update(workers=None, at=0.0, error=None)
    assert battlemap_pool.push_once()
    assert sent[-1] == [{"url": "http://10.0.0.6:8095", "name": "render-box", "key": "worker-secret"}]
    assert not battlemap_pool.push_once()  # unchanged
    page = client.get("/api/machines").json()["machines"][0]
    assert "key" not in page["capabilities"]["battlemap"] and "worker-secret" not in json.dumps(page)
    assert page["capabilities"]["battlemap"]["reachable"] and page["uses"]["battlemap"]
    assert agents.services("battlemap")[0]["key"] == "worker-secret"  # the stored report keeps it for the push
    client.patch(f"/api/machines/{page['id']}", json={"uses": {"battlemap": False}})
    assert battlemap_pool.push_once() and sent[-1] == []  # switched off: the table stops sending it maps
    client.patch(f"/api/machines/{page['id']}", json={"uses": {"battlemap": True}})
    caps["battlemap"].update(gpu=False, device="NONE", farm=False)  # #159: no card to render on
    client.post("/api/agents/lease", json={"kinds": [], "capabilities": caps}, headers={"X-LWE-Agent-Key": key})
    assert battlemap_pool.workers() == []
    bm = client.get("/api/machines").json()["machines"][0]["capabilities"]["battlemap"]
    assert bm["reachable"] and bm["farm"] is False and not bm["shared"]


def test_a_helper_reports_its_battlemap_worker(monkeypatch, tmp_path):
    """#158: the helper finds a worker on its own machine and reports it with the worker's key."""
    from helper import run as hr
    monkeypatch.setattr(hr, "lan_ip", lambda engine: "10.0.0.5")
    monkeypatch.setattr(hr, "_services", {})
    (tmp_path / "key").write_text("from-file\n", encoding="utf-8")
    monkeypatch.setenv("BATTLEMAP_KEY_FILE", str(tmp_path / "key"))
    monkeypatch.delenv("BATTLEMAP_KEY", raising=False)
    monkeypatch.setenv("BATTLEMAP_PORT", "8096")

    class R:
        status_code = 200

        @staticmethod
        def json():
            return {"ok": True, "lanes": 2, "blender": "C:/blender.exe", "assets": True, "comfy": True, "queued": 4}
    asked = []
    monkeypatch.setattr(hr.httpx, "get", lambda url, timeout: asked.append(url) or R())
    got = hr.battlemap("http://engine:8000")
    assert asked == ["http://127.0.0.1:8096/health"]
    assert got == {"url": "http://10.0.0.5:8096", "key": "from-file", "ok": True, "lanes": 2, "blender": True,
                   "assets": True, "comfy": True, "gpu": True, "device": None, "farm": True}  # older worker: as before
    # #159: a worker without a card is reported but kept out of the farm, unless the machine's settings let it in
    health = {"ok": True, "lanes": 1, "blender": "b", "assets": True, "comfy": False, "gpu": None, "device": None}
    R.json = staticmethod(lambda: health)
    monkeypatch.setattr(hr, "_settings", lambda: {})
    for gpu, device, cpu_ok, farm in ((None, None, False, False), (True, "HIP", False, True),
                                      (False, "NONE", False, False), (False, "NONE", True, True)):
        health.update(gpu=gpu, device=device)
        monkeypatch.setattr(hr, "_services", {})
        monkeypatch.setattr(hr, "_settings", lambda cpu_ok=cpu_ok: {"battlemap_cpu": True} if cpu_ok else {})
        got = hr.battlemap("http://engine:8000")
        assert (got["gpu"], got["device"], got["farm"]) == (gpu, device, farm)
    monkeypatch.setattr(hr, "SHARE", {**hr.SHARE, "battlemap": False})
    assert hr.battlemap("http://engine:8000") is None


def test_helpers_can_set_up_and_run_a_battlemap_worker(client, monkeypatch, tmp_path):
    """#159: the package carries the battle-map worker; the installers' battle-map option is there (Linux flag,
    Windows parameter, the .msi's BATTLEMAPPORT); the helper runs the worker, starts it again when it stops, and
    stops it with itself."""
    import sys
    import xml.etree.ElementTree as ET
    from helper import msi, run as hr
    from helper.package import backend_root, entries
    names = [rel for rel, _ in entries(backend_root())]
    assert "battlemap/worker.py" in names and "battlemap/blender/build.py" in names
    assert not any(n.startswith("battlemap/tests/") for n in names)
    sh, ps = client.get("/api/agents/install.sh").text, client.get("/api/agents/install.ps1").text
    assert "--battlemap)" in sh and "sha256sum -c" in sh and "[switch]$Battlemap" in ps and "Get-FileHash" in ps
    for text in (sh, ps):  # nothing but text (an escape slipped into one once: a backspace in a path)
        assert not [c for c in text if ord(c) < 32 and c not in "\r\n\t"]
    ns = {"w": "http://schemas.microsoft.com/wix/2006/wi"}
    port = lambda root: root.find(".//w:Property[@Id='BATTLEMAPPORT']", ns).get("Value")  # noqa: E731
    assert port(ET.fromstring(msi.wxs("http://e"))) == "0"
    assert port(ET.fromstring(msi.wxs("http://e", "C", battlemap=True))) == "8095"
    assert "-BattlemapPort [BATTLEMAPPORT]" in msi.wxs("http://e")

    assert not hr.WorkerKeeper({}).wanted()  # not set up: nothing runs
    keeper = hr.WorkerKeeper({"battlemap_blender": "blender", "battlemap_work": str(tmp_path)})
    assert keeper.wanted() and keeper.code_root() == backend_root().parent
    cmd, env, work = keeper.command()
    assert cmd[2:5] == ["uvicorn", "battlemap.worker:app", "--host"] and env["BLENDER"] == "blender" and work == tmp_path
    runs = []

    def fake_command():  # a "worker" that stops at once the first time, then keeps running
        runs.append(1)
        code = "import time; time.sleep(60)" if len(runs) > 1 else "pass"
        return [sys.executable, "-c", code], dict(env), tmp_path
    monkeypatch.setattr(keeper, "command", fake_command)
    monkeypatch.setattr(keeper, "RESTART_S", 0.0)
    keeper.check()  # starts it
    first = keeper.proc
    first.wait(timeout=30)
    keeper.check()  # it stopped: noted
    assert keeper.proc is None
    keeper.check()  # and started again
    assert keeper.proc is not None and keeper.proc.poll() is None and len(runs) == 2
    p = keeper.proc
    keeper.stop()
    assert p.poll() is not None and keeper.proc is None


def test_an_update_waits_for_the_workers_battle_maps(monkeypatch):
    """#159: a helper about to update leaves the battle-map farm (telling the engine as it waits) and stops its
    worker only once its battle maps are done, so a render isn't cut off."""
    import sys
    import subprocess
    from helper import run as hr
    monkeypatch.setattr(hr, "SHARE", {**hr.SHARE, "battlemap": True})
    keeper = hr.WorkerKeeper({"battlemap_blender": "blender"})
    keeper.proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    in_hand = [2, 1, 1, 0, 0, 0, 0]
    monkeypatch.setattr(keeper, "active", lambda: in_hand.pop(0) if len(in_hand) > 1 else 0)
    monkeypatch.setattr(keeper, "CHECK_S", 0.01)
    monkeypatch.setattr(keeper, "QUIET_S", 0.03)
    said = []
    keeper.drain(lambda: said.append(hr.battlemap("http://engine:8000")))
    assert hr.SHARE["battlemap"] is False and said and said[0] is None  # out of the farm while it waits
    assert len(in_hand) <= 3 and keeper.proc.poll() is None  # it waited for the maps; the worker still ran
    keeper.stop()
    assert keeper.proc is None


def test_stopping_the_worker_stops_its_blender_too(tmp_path):
    """#159: the worker runs Blender as a child; stopping the worker left a render running on its own."""
    import os
    import subprocess
    import sys
    import time
    from helper import run as hr
    pid_file = tmp_path / "child.pid"
    parent = f"import subprocess, sys, time; c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)']); " \
             f"open(r'{pid_file}', 'w').write(str(c.pid)); time.sleep(120)"
    extra = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    p = subprocess.Popen([sys.executable, "-c", parent], **extra)
    for _ in range(100):
        if pid_file.exists() and pid_file.read_text():
            break
        time.sleep(0.1)
    child = int(pid_file.read_text())
    hr.stop_tree(p)
    assert p.poll() is not None
    time.sleep(0.5)
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {child}", "/NH"], capture_output=True, text=True).stdout
        assert str(child) not in out
    else:
        try:
            os.kill(child, 0)
            alive = open(f"/proc/{child}/stat").read().split(")")[1].split()[0] != "Z"
        except (ProcessLookupError, FileNotFoundError):
            alive = False
        assert not alive
