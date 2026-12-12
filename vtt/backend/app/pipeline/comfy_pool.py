"""The ComfyUI pool (#143): helper machines' ComfyUI, pushed here by the engine (the VTT never calls it).

``PUT /api/comfy-pool`` (the gateway takes it in multi-user mode) saves the list to ``pool_file()``, shared by every
table's process. ``pick(base, graph)`` chooses, for one job, among the configured URL and the pool's servers that
have every model ``graph`` loads (when they said what they have), the one with the shortest ComfyUI queue that
answers; the configured URL wins a tie, and is the answer when nothing else is up.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import Any

import httpx

from ..config import settings

log = logging.getLogger(__name__)

# a graph input naming a model file -> the ComfyUI model folders it may be in
MODEL_INPUTS = {
    "ckpt_name": ("checkpoints",), "lora_name": ("loras",), "vae_name": ("vae",),
    "control_net_name": ("controlnet",), "unet_name": ("diffusion_models", "unet"),
    "clip_name": ("text_encoders", "clip"), "clip_name1": ("text_encoders", "clip"),
    "clip_name2": ("text_encoders", "clip"),
}
_cache: dict[str, Any] = {"mtime": None, "servers": []}


def pool_file() -> Path:
    return Path(os.environ.get("COMFY_POOL_FILE") or settings.data_dir / "comfy_pool.json")


def save(servers: list[dict[str, Any]]) -> int:
    """The engine's list: only entries with an http(s) url are kept."""
    keep = [{"url": s["url"].rstrip("/"), "name": str(s.get("name") or "")[:60],
             "models": s.get("models") if isinstance(s.get("models"), dict) else None}
            for s in servers if isinstance(s, dict) and isinstance(s.get("url"), str)
            and s["url"].startswith(("http://", "https://"))]
    p = pool_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".part")
    tmp.write_text(json.dumps({"at": time.time(), "servers": keep}), encoding="utf-8")
    os.replace(tmp, p)
    return len(keep)


def servers() -> list[dict[str, Any]]:
    p = pool_file()
    try:
        st = p.stat()
    except OSError:
        return []
    mtime = (str(p), st.st_mtime_ns, st.st_size)  # two quick writes can share a time stamp
    if _cache["mtime"] != mtime:
        try:
            _cache.update(mtime=mtime, servers=json.loads(p.read_text(encoding="utf-8")).get("servers") or [])
        except (OSError, ValueError):
            return []
    return list(_cache["servers"])


def needs(graph: dict[str, Any] | None) -> list[tuple[tuple[str, ...], str]]:
    """The model files a ComfyUI graph loads: (folders it may be in, file name)."""
    out = []
    for node in (graph or {}).values():
        for k, v in ((node or {}).get("inputs") or {}).items():
            if k in MODEL_INPUTS and isinstance(v, str):
                out.append((MODEL_INPUTS[k], v))
    return out


def fits(server: dict[str, Any], wanted: list[tuple[tuple[str, ...], str]]) -> bool:
    """Has it every model? (A server that didn't say what it has may try.)"""
    models = server.get("models")
    if not isinstance(models, dict):
        return True
    for folders, name in wanted:
        have = {m.replace("\\", "/") for f in folders for m in (models.get(f) or [])}
        if name.replace("\\", "/") not in have:
            return False
    return True


def candidates(base: str, graph: dict[str, Any] | None = None) -> list[str]:
    wanted = needs(graph)
    out = [base.rstrip("/")] if base else []
    for s in servers():
        if s["url"] not in out and fits(s, wanted):
            out.append(s["url"])
    return out


async def _queue_length(c: httpx.AsyncClient, url: str) -> int | None:
    try:
        r = await c.get(f"{url}/queue", timeout=3.0)
        if r.status_code != 200:
            return None
        q = r.json()
        return len(q.get("queue_running") or []) + len(q.get("queue_pending") or [])
    except (httpx.HTTPError, ValueError):
        return None


async def pick(base: str, graph: dict[str, Any] | None = None) -> str:
    """The ComfyUI for one job (see the module's note)."""
    urls = candidates(base, graph)
    if len(urls) <= 1:
        return urls[0] if urls else base
    async with httpx.AsyncClient() as c:
        loads = await asyncio.gather(*(_queue_length(c, u) for u in urls))
    up = [(n, i, u) for i, (u, n) in enumerate(zip(urls, loads)) if n is not None]
    if not up:
        return urls[0]
    n, _, url = min(up)
    if url != urls[0]:
        log.info("ComfyUI job goes to %s (%s queued there)", url, n)
    return url
