"""Async job queue (one GPU job at a time) with live WebSocket progress. Battle maps go round it: they're rendered on
the battle-map farm's machines (#158), so up to ``BATTLEMAP_AT_ONCE`` run at once, each worker queueing its own."""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import Any

from ..config import settings
from ..db import Database
from ..hub import Hub
from . import flows

log = logging.getLogger("vtt.jobs")
BATTLEMAP_AT_ONCE = 8  # battle maps in flight at once from one table (the workers queue the rest)

STAGE_LABELS = {
    "queued": "Queued",
    "prompting": "Prompting",
    "base_map": "Generating Base Map",
    "animating": "Animating Loop",
    "painting": "Painting Asset Pack",
    "starting": "Opening the Generator",  # town plans (pipeline/plans.py)
    "drawing": "Drawing the Plan",
    "battlemap": "Rendering Battle Map",  # pipeline/battlemaps.py
    "saving": "Saving",
    "done": "Done",
    "error": "Failed",
}


class JobManager:
    def __init__(self, db: Database, hub: Hub, on_asset=None):
        self.db = db
        self.hub = hub
        self.on_asset = on_asset  # async callback(asset, job_input) e.g. auto-push to table
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._worker: asyncio.Task | None = None
        self._farm = asyncio.Semaphore(BATTLEMAP_AT_ONCE)
        self._farmed: set[asyncio.Task] = set()

    def start(self) -> None:
        self._worker = asyncio.create_task(self._run_forever())

    async def stop(self) -> None:
        if self._worker:
            self._worker.cancel()
        for t in list(self._farmed):
            t.cancel()

    async def submit(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        now = time.time()
        job = {
            "id": flows.new_id(),
            "kind": kind,
            "status": "queued",
            "stage": "queued",
            "progress": 0.0,
            "message": "Waiting for a battle-map worker" if kind == "battlemap"
                       else f"Waiting for GPU ({self.queue.qsize()} ahead)",
            "error": None,
            "input": payload,
            "result_asset_id": None,
            "created_at": now,
            "updated_at": now,
        }
        await self._publish(job)
        if kind == "battlemap":  # the farm's lane: not behind the GPU queue, nor holding it
            t = asyncio.create_task(self._farm_one(job))
            self._farmed.add(t)
            t.add_done_callback(self._farmed.discard)
        else:
            await self.queue.put(job)
        return job

    async def _farm_one(self, job: dict[str, Any]) -> None:
        async with self._farm:
            await self._run_safely(job)

    async def _publish(self, job: dict[str, Any]) -> None:
        job["updated_at"] = time.time()
        job["stage_label"] = STAGE_LABELS.get(job["stage"], job["stage"])
        self.db.upsert_job(job)
        await self.hub.broadcast({"type": "job", "job": job}, role="dm")

    async def _run_forever(self) -> None:
        while True:
            job = await self.queue.get()
            try:
                await self._run_safely(job)
            finally:
                self.queue.task_done()

    async def _run_safely(self, job: dict[str, Any]) -> None:
        try:
            await self._run(job)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("Job %s failed", job["id"])
            job.update(status="error", stage="error", error=str(exc) or exc.__class__.__name__, message="Failed")
            await self._publish(job)

    async def _run(self, job: dict[str, Any]) -> None:
        job["status"] = "running"
        last_sent = 0.0

        async def report(stage: str, progress: float, message: str) -> None:
            nonlocal last_sent
            changed_stage = stage != job["stage"]
            job.update(stage=stage, progress=round(min(max(progress, 0), 1), 3), message=message)
            now = time.monotonic()
            if changed_stage or now - last_sent > 0.2:
                last_sent = now
                await self._publish(job)

        p = job["input"]
        if job["kind"] == "studio_pack":  # Map Studio asset pack (#78): paints into the pack, not the library
            from ..studio import packs
            only = [(str(n), int(i)) for n, i in p.get("only") or []] or None
            done = await packs.paint(p["pack"], report, only)
            c = done["counts"]
            job.update(status="done", stage="done", progress=1.0,
                       message=f"Pack '{done['title']}': {c['pending']} to review, {c['kept']} kept")
            await self._publish(job)
            await self.hub.broadcast({"type": "studio_pack", "pack": done}, role="dm")
            return
        if job["kind"] == "generate":
            asset = await flows.generate_map(
                self.db, description=p["description"], style=p.get("style", ""), report=report,
                animate=p.get("animate", True), title=p.get("title") or None, tags=p.get("tags") or None,
            )
        elif job["kind"] == "token":
            asset = await flows.generate_token(
                self.db, name=p["name"], description=p["description"], report=report, pack=None,
                out_dir=settings.maps_dir / "tokens", tags=p.get("tags") or None,
            )
        elif job["kind"] == "plan":  # a town plan from Watabou's generators (world engine)
            from . import plans
            asset = await plans.save_plan(self.db, url=p["url"], title=p.get("title") or "Town plan",
                                          tags=p.get("tags") or None, report=report, legend=p.get("legend"))
        elif job["kind"] == "battlemap":  # rendered from a town plan by the battle-map worker
            from . import battlemaps
            asset = await battlemaps.render(self.db, p, report)
        elif job["kind"] == "animate":
            asset = await flows.animate_image(
                self.db, image_path=Path(p["path"]), report=report, source=p.get("source", "inbox"),
                title=p.get("title"),
            )
        else:
            raise ValueError(f"Unknown job kind {job['kind']}")

        notes = asset.pop("_notes", [])
        job.update(status="done", stage="done", progress=1.0, result_asset_id=asset["id"],
                   message="; ".join(notes) if notes else f"Added '{asset['title']}' to library")
        await self._publish(job)
        await self.hub.broadcast({"type": "asset_added", "asset": asset}, role="dm")
        if self.on_asset:
            await self.on_asset(asset, p)
