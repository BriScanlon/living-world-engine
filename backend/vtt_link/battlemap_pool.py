"""Helper machines' battle-map workers for the VTT: the battle-map farm (#158). Like the ComfyUI pool (#143), the
engine pushes the list, since the VTT never calls it: ``PUT /api/battlemap-pool`` on the VTT (the gateway keeps one
list for every table), every ``PUSH_S`` when it changed and every ``REFRESH_S`` anyway. Only machines that are on,
online, with "battle maps" switched on and whose worker answers the engine (``GET /health``, checked at most every
``HEALTH_S``) are sent, each with its worker's key; the VTT sends each job to the least busy worker.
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
_last: dict[str, Any] = {"workers": None, "at": 0.0, "error": None}


def healthy(url: str) -> bool:
    now = time.time()
    with _lock:
        hit = _health.get(url)
        if hit and now - hit[0] < HEALTH_S:
            return hit[1]
    try:
        ok = httpx.get(url.rstrip("/") + "/health", timeout=3.0).status_code == 200
    except httpx.HTTPError:
        ok = False
    with _lock:
        _health[url] = (time.time(), ok)
    return ok


def workers() -> list[dict[str, Any]]:
    import agents
    return [{"url": m["url"], "name": m["name"], "key": m.get("key") or ""}
            for m in agents.services("battlemap") if m.get("farm", True) and healthy(m["url"])]  # #159: farm False = no card


def push(farm: list[dict[str, Any]]) -> None:
    from vtt_link import client
    s = get_settings()
    headers = {"X-LWE-Engine-Key": s.vtt_engine_key} if s.vtt_engine_key else {}
    r = httpx.put(s.vtt_url.rstrip("/") + "/api/battlemap-pool", json={"workers": farm}, headers=headers,
                  timeout=15.0)
    if r.status_code >= 400:
        raise client.VTTError(f"The VTT refused the battle-map farm ({r.status_code}): {r.text[:200]}")


def push_once(force: bool = False) -> bool:
    """Push if the list changed (or it's time to refresh it). True if something was sent."""
    from vtt_link import client
    if not client.configured():
        return False
    farm = workers()
    key = sorted((w["url"], w["name"], w["key"]) for w in farm)
    if not force and key == _last["workers"] and time.time() - _last["at"] < REFRESH_S:
        return False
    try:
        push(farm)
    except Exception as e:  # noqa: BLE001 - the VTT may be down; try again next round
        if str(e) != _last["error"]:
            log.warning("Couldn't send the battle-map farm to the VTT: %s", e)
        _last["error"] = str(e)
        return False
    if [k[:2] for k in key] != [k[:2] for k in (_last["workers"] or [])]:
        log.info("Battle-map farm sent to the VTT: %s", ", ".join(w["name"] for w in farm) or "none")
    _last.update(workers=key, at=time.time(), error=None)
    return True


def start() -> None:
    """The pushing thread (once per process)."""
    global _started
    if _started or not get_settings().battlemap_farm:
        return
    _started = True

    def loop() -> None:
        while True:
            try:
                push_once()
            except Exception:  # noqa: BLE001
                log.exception("Battle-map farm round failed")
            time.sleep(PUSH_S)

    threading.Thread(target=loop, name="battlemap-farm", daemon=True).start()
