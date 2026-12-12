"""Which ComfyUI paints a job (#143): this worker's ``COMFY_URL``, or one of the helper machines' ComfyUI that the
VTT sent with the job (``JobRequest.comfy``), if it has every model the painter loads: the one with the shortest
queue that answers. ``COMFY_URL`` wins a tie and is the answer when nothing else is up."""
from __future__ import annotations

import logging
from typing import Any

import httpx

log = logging.getLogger(__name__)

MODEL_INPUTS = {
    "ckpt_name": ("checkpoints",), "lora_name": ("loras",), "vae_name": ("vae",),
    "control_net_name": ("controlnet",), "unet_name": ("diffusion_models", "unet"),
    "clip_name": ("text_encoders", "clip"),
}


def needs(graph: dict[str, Any]) -> list[tuple[tuple[str, ...], str]]:
    return [(MODEL_INPUTS[k], v) for node in graph.values() for k, v in ((node or {}).get("inputs") or {}).items()
            if k in MODEL_INPUTS and isinstance(v, str)]


def fits(server: dict[str, Any], wanted: list[tuple[tuple[str, ...], str]]) -> bool:
    models = server.get("models")
    if not isinstance(models, dict):
        return True
    return all(name.replace("\\", "/") in {m.replace("\\", "/") for f in folders for m in (models.get(f) or [])}
               for folders, name in wanted)


def queue_length(url: str) -> int | None:
    try:
        r = httpx.get(f"{url.rstrip('/')}/queue", timeout=3.0)
        if r.status_code != 200:
            return None
        q = r.json()
        return len(q.get("queue_running") or []) + len(q.get("queue_pending") or [])
    except (httpx.HTTPError, ValueError):
        return None


def pick(base: str, pool: list[dict[str, Any]] | None, graph: dict[str, Any]) -> str | None:
    """The ComfyUI to paint with, or None if none answers."""
    wanted = needs(graph)
    urls = [base.rstrip("/")] if base else []
    for s in pool or []:
        u = str(s.get("url") or "").rstrip("/")
        if u.startswith(("http://", "https://")) and u not in urls and fits(s, wanted):
            urls.append(u)
    up = [(n, i, u) for i, u in enumerate(urls) if (n := queue_length(u)) is not None]
    if not up:
        return None
    n, _, url = min(up)
    if url != urls[0]:
        log.info("Painting on %s (%s queued there)", url, n)
    return url
