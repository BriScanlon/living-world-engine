"""The multi-user gateway: one VTT per DM, the engine naming a table, and the no-sign-in table screen.

Starts ``python -m gateway`` for real (it starts a VTT process per table), on spare ports with a temp DATA_DIR.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

websockets = pytest.importorskip("websockets")

BACKEND = Path(__file__).resolve().parents[1]
SECRET, ENGINE = "proxy-secret", "engine-key"


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def gw(tmp_path_factory):
    dm, screen, child = _port(), _port(), _port()
    env = {**os.environ, "DATA_DIR": str(tmp_path_factory.mktemp("gw")), "GATEWAY_PORT": str(dm),
           "GATEWAY_SCREEN_PORT": str(screen), "GATEWAY_CHILD_PORT": str(child + 1000),
           "AUTH_PROXY_SECRET": SECRET, "VTT_ENGINE_KEY": ENGINE, "SCREEN_URL": "https://screen.test",
           "MOCK_AI_PIPELINE": "true", "WATCH_INBOX": "false"}
    proc = subprocess.Popen([sys.executable, "-m", "gateway"], cwd=BACKEND, env=env)
    base = f"http://127.0.0.1:{dm}"
    for _ in range(100):
        try:
            if httpx.get(base + "/gateway/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    yield {"dm": base, "screen": f"http://127.0.0.1:{screen}", "screen_port": screen}
    proc.terminate()
    proc.wait(30)


def as_user(name: str) -> dict[str, str]:
    return {"X-authentik-username": name, "X-LWE-Proxy-Key": SECRET}


def test_dm_requests_need_the_proxy_and_a_user(gw):
    assert httpx.get(gw["dm"] + "/api/health").json()["gateway"] is True  # the container healthcheck
    assert httpx.get(gw["dm"] + "/api/maps", headers={"X-authentik-username": "alice"}).status_code == 401
    assert httpx.get(gw["dm"] + "/api/maps", headers={"X-LWE-Proxy-Key": SECRET}).status_code == 401


def test_each_dm_has_their_own_table(gw):
    alice, bob = as_user("alice"), as_user("bob")
    r = httpx.post(gw["dm"] + "/api/session-log", headers=alice, json={"text": "Alice's note"}, timeout=90)
    assert r.status_code == 200, r.text
    httpx.get(gw["dm"] + "/api/session-log", headers=bob, timeout=90)  # starts Bob's
    log = lambda h: [e["text"] for e in httpx.get(gw["dm"] + "/api/session-log", headers=h).json()["entries"]]
    assert log(alice) == ["Alice's note"]
    assert log(bob) == []
    # the engine names a table with its key; with a wrong key the name is ignored (and there's no user: refused)
    engine = {"X-LWE-Table": "alice", "X-LWE-Engine-Key": ENGINE}
    assert [e["text"] for e in httpx.get(gw["dm"] + "/api/session-log", headers=engine).json()["entries"]] == \
        ["Alice's note"]
    assert httpx.get(gw["dm"] + "/api/session-log", headers={**engine, "X-LWE-Engine-Key": "nope"}).status_code == 401


def test_the_table_screen_shows_only_the_table(gw):
    alice = as_user("alice")
    info = httpx.get(gw["dm"] + "/gateway/screen", headers=alice).json()
    assert info["table"] == "alice" and info["url"].startswith("https://screen.test/join/")
    key = info["url"].rsplit("/", 1)[1]
    with httpx.Client(base_url=gw["screen"]) as c:
        assert c.get("/table").status_code == 403  # no link opened yet
        assert c.get("/join/wrong").status_code == 404
        r = c.get(f"/join/{key}")
        assert r.status_code == 303 and r.headers["location"] == "/table"
        assert c.get("/table").status_code == 200
        assert c.get("/api/session-log").status_code == 404  # no API on the screen
        assert c.get("/dm", follow_redirects=False).headers["location"] == "/table"
        cookie = c.cookies.get("lwe_screen")

    async def first_messages() -> list[str]:
        url = f"ws://127.0.0.1:{gw['screen_port']}/ws?role=dm"  # asks to be the DM: gets the table role anyway
        new_api = int(websockets.__version__.split(".")[0]) >= 14  # renamed extra_headers -> additional_headers
        headers = {("additional_headers" if new_api else "extra_headers"): {"Cookie": f"lwe_screen={cookie}"}}
        async with websockets.connect(url, **headers) as ws:
            kinds = []
            try:
                while True:
                    kinds.append(json.loads(await asyncio.wait_for(ws.recv(), 2))["type"])
            except asyncio.TimeoutError:
                return kinds

    kinds = asyncio.run(first_messages())
    assert "state" in kinds and "tokens" in kinds
    assert not {"scene", "log_full", "jobs"} & set(kinds)  # DM-only messages never reach the screen

    # a new link cuts the old one off
    new = httpx.post(gw["dm"] + "/gateway/screen/rotate", headers=alice).json()["url"]
    assert new.rsplit("/", 1)[1] != key
    assert httpx.get(gw["screen"] + "/table", cookies={"lwe_screen": key}).status_code == 403


def test_the_engine_sets_one_comfyui_pool_for_every_table(gw):
    """#143: only the engine's key sets it; each DM's table process reads the same list."""
    alice = {"X-LWE-Proxy-Key": SECRET, "X-authentik-username": "alice"}
    bob = {"X-LWE-Proxy-Key": SECRET, "X-authentik-username": "bob"}
    pool = {"servers": [{"url": "http://10.0.0.7:8188", "name": "gpu-box", "models": {"checkpoints": ["a.safetensors"]}},
                        {"url": "file:///etc/passwd", "name": "nope"}]}
    assert httpx.put(gw["dm"] + "/api/comfy-pool", headers=alice, json=pool).status_code == 403
    r = httpx.put(gw["dm"] + "/api/comfy-pool", headers={"X-LWE-Engine-Key": ENGINE}, json=pool)
    assert r.status_code == 200 and r.json() == {"servers": 1}
    for who in (alice, bob):
        got = httpx.get(gw["dm"] + "/api/comfy-pool", headers=who, timeout=90).json()["servers"]
        assert [s["name"] for s in got] == ["gpu-box"]


def test_the_engine_sets_one_battlemap_farm_for_every_table(gw):
    """#158: only the engine's key sets it; each DM's table sees the same workers, never their keys."""
    alice = {"X-LWE-Proxy-Key": SECRET, "X-authentik-username": "alice"}
    farm = {"workers": [{"url": "http://10.0.0.7:8095", "name": "render-box", "key": "k1"},
                        {"url": "ftp://10.0.0.8", "name": "nope"}]}
    assert httpx.put(gw["dm"] + "/api/battlemap-pool", headers=alice, json=farm).status_code == 403
    r = httpx.put(gw["dm"] + "/api/battlemap-pool", headers={"X-LWE-Engine-Key": ENGINE}, json=farm)
    assert r.status_code == 200 and r.json() == {"workers": 1}
    got = httpx.get(gw["dm"] + "/api/battlemap-pool", headers=alice, timeout=90).json()["workers"]
    assert [w["name"] for w in got] == ["render-box"] and "key" not in got[0]
