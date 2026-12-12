"""Helper machines' ComfyUI for the VTT (#143). The VTT never calls the engine, so the engine pushes the list:
``PUT /api/comfy-pool`` on the VTT (the gateway, in multi-user mode, keeps one list for every table), every
``PUSH_S`` when it changed and every ``REFRESH_S`` anyway. Only machines that are on, online and whose ComfyUI
answers the engine (``GET /system_stats``, checked at most every ``HEALTH_S``) are sent; the VTT and the battle-map
worker pick among them and their own ``COMFY_*`` URL per job.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

import httpx

from config import get_settings

log = logging.getLogger(__name__)

PUSH_S = 30.0
REFRESH_S = 300.0
HEALTH_S = 60.0
_health: dict[str, tuple[float, bool]] = {}
_lock = threading.Lock()
_started = False
_last: dict[str, Any] = {"servers": None, "at": 0.0, "error": None}


def healthy(url: str) -> bool:
    now = time.time()
    with _lock:
        hit = _health.get(url)
        if hit and now - hit[0] < HEALTH_S:
            return hit[1]
    try:
        ok = httpx.get(url.rstrip("/") + "/system_stats", timeout=3.0).status_code == 200
    except httpx.HTTPError:
        ok = False
    with _lock:
        _health[url] = (time.time(), ok)
    return ok


def servers() -> list[dict[str, Any]]:
    import agents
    return [{"url": m["url"], "name": m["name"], "models": m.get("models")}
            for m in agents.services("comfyui") if healthy(m["url"])]


def push(pool: list[dict[str, Any]]) -> None:
    from vtt_link import client
    s = get_settings()
    headers = {"X-LWE-Engine-Key": s.vtt_engine_key} if s.vtt_engine_key else {}
    r = httpx.put(s.vtt_url.rstrip("/") + "/api/comfy-pool", json={"servers": pool}, headers=headers, timeout=15.0)
    if r.status_code >= 400:
        raise client.VTTError(f"The VTT refused the ComfyUI pool ({r.status_code}): {r.text[:200]}")


def push_once(force: bool = False) -> bool:
    """Push if the list changed (or it's time to refresh it). True if something was sent."""
    from vtt_link import client
    if not client.configured():
        return False
    pool = servers()
    key = sorted((p["url"], p["name"]) for p in pool)
    if not force and key == _last["servers"] and time.time() - _last["at"] < REFRESH_S:
        return False
    try:
        push(pool)
    except Exception as e:  # noqa: BLE001 - the VTT may be down; try again next round
        if str(e) != _last["error"]:
            log.warning("Couldn't send the ComfyUI pool to the VTT: %s", e)
        _last["error"] = str(e)
        return False
    if key != _last["servers"]:
        log.info("ComfyUI pool sent to the VTT: %s", ", ".join(p["name"] for p in pool) or "none")
    _last.update(servers=key, at=time.time(), error=None)
    return True


def start() -> None:
    """The pushing thread (once per process)."""
    global _started
    if _started or not get_settings().comfy_pool:
        return
    _started = True

    def loop() -> None:
        while True:
            try:
                push_once()
            except Exception:  # noqa: BLE001
                log.exception("ComfyUI pool round failed")
            time.sleep(PUSH_S)

    threading.Thread(target=loop, name="comfy-pool", daemon=True).start()
