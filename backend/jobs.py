"""Long jobs, per user, for the dashboard's job tray.

Paintings, town plans, our own plans, portraits and redrawn plans run on the VTT or in a thread for a minute or
more. :func:`track` records one for the signed-in user and, given a ``poll``, watches it in a thread of its own
(:func:`auth.spawn`: same user, same world) until it is done or failed. The watcher also *finishes* the job: polling
a VTT painting through ``vtt_link.session.collect`` is what links the finished map to its place, so a job started
from a card the DM closed still lands. :func:`for_user` lists them newest first, with the world's recent forecasts
(those have their own durable registry, ``simulation.runs``) added by the route.

Kept in memory: a backend restart forgets finished jobs (and unwatched VTT jobs are collected the next time someone
asks), but forecasts survive in their own files.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from typing import Any, Callable

log = logging.getLogger(__name__)

MAX_PER_USER = 40
POLL_S = 3.0
GIVE_UP_S = 3 * 3600   # a job still running after this is marked failed
_jobs: dict[str, list[dict[str, Any]]] = {}
_lock = threading.Lock()

# what a poll may answer: status running | done | failed, and optionally message, progress (0-1), error, place, link
Poll = Callable[[], dict[str, Any]]


def _user() -> str:
    import auth
    return auth.current().name


def _campaign() -> str | None:
    try:
        from graph.store import get_store
        return get_store().db
    except Exception:  # noqa: BLE001 - only a label for the tray
        return None


def track(kind: str, title: str, *, place: str | None = None, branch: str = "main", poll: Poll | None = None,
          ref: str | None = None, give_up_s: float = GIVE_UP_S, stoppable: bool = False,
          on_start: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    """Record a job the signed-in user started (and watch it, given ``poll``). ``kind``: paint | town-plan |
    own-plan | portraits | plan-pins | battlemaps. ``ref`` is the job's own id where it has one (a VTT job, an
    own-plan job). ``stoppable``: the tray offers Stop, which sets the job's ``stop`` (the poll decides what that
    means); ``on_start`` gets the job before its watcher starts (a batch keeps it, to see ``stop``)."""
    job = {"id": uuid.uuid4().hex[:12], "kind": kind, "title": title, "place": place, "branch": branch,
           "campaign": _campaign(), "ref": ref, "status": "running", "message": None, "progress": None,
           "error": None, "started_at": time.time(), "finished_at": None, "give_up_s": give_up_s,
           "stoppable": stoppable, "stop": False}
    if on_start:
        on_start(job)
    user = _user()
    with _lock:
        mine = _jobs.setdefault(user, [])
        mine.insert(0, job)
        del mine[MAX_PER_USER:]
    if poll:
        import auth
        auth.spawn(lambda: _watch(job, poll), f"job-{job['id']}")
    return job


def _watch(job: dict[str, Any], poll: Poll) -> None:
    started = time.time()
    misses = 0
    while job["status"] == "running":
        time.sleep(POLL_S)
        try:
            got = poll() or {}
            misses = 0
        except Exception as e:  # noqa: BLE001 - a passing outage: try again, give up after a while
            misses += 1
            if misses < 20:
                continue
            got = {"status": "failed", "error": str(e)}
        update(job, got)
        if job["status"] == "running" and time.time() - started > job.get("give_up_s", GIVE_UP_S):
            update(job, {"status": "failed", "error": "It took too long and was given up."})


def update(job: dict[str, Any], got: dict[str, Any]) -> None:
    with _lock:
        for k in ("message", "progress", "error", "place"):
            if got.get(k) is not None:
                job[k] = got[k]
        status = got.get("status")
        if status in ("done", "failed") and job["status"] == "running":
            job["status"] = status
            job["finished_at"] = time.time()
            if status == "done":
                job["progress"] = 1.0


def for_user(user: str | None = None) -> list[dict[str, Any]]:
    with _lock:
        return [dict(j) for j in _jobs.get(user or _user(), [])]


def dismiss(job_id: str, user: str | None = None) -> bool:
    with _lock:
        mine = _jobs.get(user or _user(), [])
        keep = [j for j in mine if j["id"] != job_id]
        found = len(keep) != len(mine)
        mine[:] = keep
        return found


def stop(job_id: str, user: str | None = None) -> bool:
    """Ask a stoppable job to stop (a batch lets the maps in hand finish and starts no more)."""
    with _lock:
        for j in _jobs.get(user or _user(), []):
            if j["id"] == job_id and j["status"] == "running" and j.get("stoppable"):
                j["stop"] = True
                j["message"] = "Stopping: the maps in hand will finish"
                return True
    return False


def clear_finished(user: str | None = None) -> None:
    with _lock:
        mine = _jobs.get(user or _user(), [])
        mine[:] = [j for j in mine if j["status"] == "running"]


# ----------------------------------------------------------------------------------------------- polls
def vtt_job(store, vtt_job_id: str) -> Poll:
    """A VTT painting or plan: collected (so its map is linked to its place) until it is done."""
    def poll() -> dict[str, Any]:
        from vtt_link.session import collect
        r = collect(store, vtt_job_id)
        if r["status"] in ("error", "failed", "cancelled"):
            return {"status": "failed", "error": r.get("error") or "The tabletop couldn't finish it."}
        if r["status"] == "done":
            linked = r.get("linked") or {}
            return {"status": "done", "place": linked.get("place"), "message": "Linked to its place" if linked else None}
        return {"status": "running", "message": r.get("message"), "progress": r.get("progress")}
    return poll


def vtt_jobs(vtt_job_ids: list[str]) -> Poll:
    """Several VTT jobs as one (portrait tokens): done when all are."""
    def poll() -> dict[str, Any]:
        from vtt_link import client
        states = [client.job(j)["status"] for j in vtt_job_ids]
        done = sum(s == "done" for s in states)
        failed = sum(s in ("error", "failed", "cancelled") for s in states)
        if done + failed == len(states):
            if failed == len(states):
                return {"status": "failed", "error": "The tabletop couldn't paint them."}
            return {"status": "done", "message": f"{done} of {len(states)} painted"}
        return {"status": "running", "progress": done / max(1, len(states)),
                "message": f"{done} of {len(states)} painted"}
    return poll


def own_plan(job_id: str) -> Poll:
    def poll() -> dict[str, Any]:
        from vtt_link.session import own_plan_job
        j = own_plan_job(job_id)
        if j is None:
            return {"status": "failed", "error": "The server restarted while it was being drawn."}
        return {"status": j["status"], "message": j.get("message"), "error": j.get("error")}
    return poll
