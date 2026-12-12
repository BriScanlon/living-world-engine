"""The battle-map farm (#158): helper machines' battle-map workers, pushed here by the engine (the VTT never calls it).

``PUT /api/battlemap-pool`` (the gateway takes it in multi-user mode) saves the list to ``pool_file()``, shared by
every table's process: each worker's ``url``, ``name`` and ``key`` (its ``X-Battlemap-Key``). ``pick()`` chooses,
for one job, among the configured worker (``BATTLEMAP_URL`` / ``BATTLEMAP_KEY``) and the pool's, the one that answers
``/health`` as ok with the fewest jobs waiting for each of its lanes; the configured one wins a tie. The job is then
polled on that worker to the end.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from ..config import settings

log = logging.getLogger(__name__)
_cache: dict[str, Any] = {"mtime": None, "workers": []}


@dataclass(frozen=True)
class Worker:
    url: str
    key: str
    name: str

    def headers(self) -> dict[str, str]:
        return {"X-Battlemap-Key": self.key} if self.key else {}


def pool_file() -> Path:
    return Path(os.environ.get("BATTLEMAP_POOL_FILE") or settings.data_dir / "battlemap_pool.json")


def clean(workers: list[Any]) -> list[dict[str, str]]:
    """The engine's list: only entries with an http(s) url are kept."""
    return [{"url": w["url"].rstrip("/"), "name": str(w.get("name") or "")[:60], "key": str(w.get("key") or "")[:200]}
            for w in workers if isinstance(w, dict) and isinstance(w.get("url"), str)
            and w["url"].startswith(("http://", "https://"))]


def save(workers: list[Any]) -> int:
    keep = clean(workers)
    p = pool_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".part")
    tmp.write_text(json.dumps({"at": time.time(), "workers": keep}), encoding="utf-8")
    os.replace(tmp, p)
    return len(keep)


def pooled() -> list[dict[str, str]]:
    p = pool_file()
    try:
        st = p.stat()
    except OSError:
        return []
    mtime = (str(p), st.st_mtime_ns, st.st_size)  # two quick writes can share a time stamp
    if _cache["mtime"] != mtime:
        try:
            _cache.update(mtime=mtime, workers=json.loads(p.read_text(encoding="utf-8")).get("workers") or [])
        except (OSError, ValueError):
            return []
    return list(_cache["workers"])


def workers() -> list[Worker]:
    """Every worker that may take a job: the configured one first."""
    out = [Worker(settings.battlemap_url.rstrip("/"), settings.battlemap_key, "")] if settings.battlemap_url else []
    for w in pooled():
        if w["url"] not in {o.url for o in out}:
            out.append(Worker(w["url"], w.get("key") or "", w.get("name") or ""))
    return out


async def _load(c: httpx.AsyncClient, w: Worker) -> float | None:
    """Jobs not finished per lane on a worker that is up and able (Blender and assets there), else None. ``active``
    counts the jobs being worked on too (an older worker only says how many wait: ``queued``)."""
    try:
        r = await c.get(f"{w.url}/health", headers=w.headers(), timeout=5.0)
        if r.status_code != 200:
            return None
        h = r.json()
        if not h.get("ok"):
            return None
        return float(h.get("active", h.get("queued")) or 0) / max(1, int(h.get("lanes") or 1))
    except (httpx.HTTPError, ValueError, TypeError):
        return None


async def loads() -> list[tuple[Worker, float | None]]:
    ws = workers()
    if not ws:
        return []
    async with httpx.AsyncClient() as c:
        got = await asyncio.gather(*(_load(c, w) for w in ws))
    return list(zip(ws, got))


async def pick() -> Worker | None:
    """The worker for one job (see the module's note); None when there is none. With only the configured one, it is
    the answer without asking (its own errors then say what's wrong)."""
    ws = workers()
    if len(ws) <= 1:
        return ws[0] if ws else None
    up = [(n, i, w) for i, (w, n) in enumerate(await loads()) if n is not None]
    if not up:
        return ws[0]
    n, _, w = min(up, key=lambda t: (t[0], t[1]))
    if w is not ws[0]:
        log.info("Battle map goes to %s (%s) with %.1f waiting a lane", w.name or w.url, w.url, n)
    return w
