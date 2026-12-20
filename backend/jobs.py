"""Long jobs, per user, for the dashboard's job tray.

Paintings, town plans, our own plans, portraits and redrawn plans run on the VTT or in a thread for a minute or
more. :func:`track` records one for the signed-in user and, given a ``poll``, watches it in a thread of its own
(:func:`auth.spawn`: same user, same world) until it is done or failed. The watcher also *finishes* the job: polling
a VTT painting through ``vtt_link.session.collect`` is what links the finished map to its place, so a job started
from a card the DM closed still lands. :func:`for_user` lists them newest first, with the world's recent forecasts
(those have their own durable registry, ``simulation.runs``) added by the route.

Kept in memory: a backend restart forgets finished jobs (and unwatched VTT jobs are collected the next time someone
asks), but forecasts survive in their own files.

:func:`tabletop` adds the tabletop's own jobs (#251: a map or portrait started from its DM screen, or one of ours
whose watcher a restart lost), so there is one job list. The engine owns every map tied to a place: a finished
tabletop job tagged with a place of this world (``lwe:<id>``) is collected (linked to its place) here too.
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
          ref: str | None = None, refs: list[str] | None = None, give_up_s: float = GIVE_UP_S,
          stoppable: bool = False, on_start: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    """Record a job the signed-in user started (and watch it, given ``poll``). ``kind``: paint | town-plan |
    own-plan | portraits | plan-pins | battlemaps. ``ref`` is the job's own id where it has one (a VTT job, an
    own-plan job); ``refs`` the tabletop jobs it is made of (portraits), so :func:`tabletop` doesn't list them twice.
    ``stoppable``: the tray offers Stop, which sets the job's ``stop`` (the poll decides what that
    means); ``on_start`` gets the job before its watcher starts (a batch keeps it, to see ``stop``)."""
    job = {"id": uuid.uuid4().hex[:12], "kind": kind, "title": title, "place": place, "branch": branch,
           "campaign": _campaign(), "ref": ref, "status": "running", "message": None, "progress": None,
           "error": None, "started_at": time.time(), "finished_at": None, "give_up_s": give_up_s,
           "stoppable": stoppable, "stop": False, "refs": list(refs or [])}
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
    user = user or _user()
    with _lock:
        mine = _jobs.get(user, [])
        mine[:] = [j for j in mine if j["status"] == "running"]
        _hidden.setdefault(user, set()).update(_finished_tabletop.get(user, ()))


# ----------------------------------------------------------------------------------------- the tabletop's own
TABLETOP_RECENT_S = 24 * 3600
TABLETOP_PREFIX = "tabletop-"
TABLETOP_KINDS = {"generate": "Map", "animate": "Moving map", "token": "Portrait", "plan": "Town plan",
                  "studio_pack": "Map Studio pack", "battlemap": "Battle map"}
_hidden: dict[str, set[str]] = {}            # user -> tabletop job ids taken off the tray
_finished_tabletop: dict[str, list[str]] = {}  # user -> the finished ones last listed (for "Clear finished")
_collected: set[str] = set()                 # tabletop job ids already linked to their place by this process


def _title(kind: str, inp: dict[str, Any]) -> str:
    what = inp.get("title") or inp.get("name") or (f"pack {inp['pack']}" if inp.get("pack") else None) \
        or (inp.get("description") or "")[:60] or None
    label = TABLETOP_KINDS.get(kind, kind.replace("_", " ").capitalize())
    return f"{label}: {what}" if what else label


def tabletop(store=None, now: float | None = None) -> list[dict[str, Any]]:
    """The tabletop's recent jobs as tray entries (``kind: "tabletop"``), less those the engine tracks itself and
    those taken off the tray; ``[]`` if the tabletop isn't linked or doesn't answer. Finished place maps of this
    world are linked to their place on the way (once per process)."""
    from vtt_link import client
    if not client.configured():
        return []
    try:
        rows = client.jobs()
    except Exception:  # noqa: BLE001 - only the tray
        return []
    user = _user()
    now = now or time.time()
    with _lock:
        mine = _jobs.get(user, [])
        tracked = {j["ref"] for j in mine if j.get("ref")} | {r for j in mine for r in j.get("refs") or ()}
        hidden = set(_hidden.get(user, ()))
    out, finished = [], []
    for r in rows:
        if r["id"] in tracked or r["id"] in hidden:
            continue
        status = {"queued": "running", "running": "running", "done": "done"}.get(r.get("status"), "failed")
        updated = r.get("updated_at") or r.get("created_at") or now
        if status != "running" and now - updated > TABLETOP_RECENT_S:
            continue
        inp = r.get("input") or {}
        tags = inp.get("tags") or []
        place = next((t.removeprefix("lwe:") for t in tags if isinstance(t, str) and t.startswith("lwe:")), None)
        branch = next((t.removeprefix("lwe-branch:") for t in tags if isinstance(t, str)
                       and t.startswith("lwe-branch:")), "main")
        message = r.get("stage_label") or r.get("message") or None
        if place and r.get("kind") != "token" and status == "done" and store is not None:
            message = _link(store, r, tags) or message
        if r.get("kind") == "token":
            place = None  # a portrait's tag is a person, not a place
        if status != "running":
            finished.append(r["id"])
        out.append({"id": TABLETOP_PREFIX + r["id"], "kind": "tabletop", "title": _title(r.get("kind") or "", inp),
                    "place": place, "branch": branch, "campaign": None, "ref": r["id"], "status": status,
                    "message": message, "progress": r.get("progress") if status == "running" else None,
                    "error": r.get("error"), "started_at": r.get("created_at"),
                    "finished_at": updated if status != "running" else None})
    with _lock:
        _finished_tabletop[user] = finished
    return out


def _link(store, r: dict[str, Any], tags: list[str]) -> str | None:
    """A finished map of one of this world's places: linked to it (what the engine's watcher would have done)."""
    world = next((t.removeprefix("lwe-world:") for t in tags if t.startswith("lwe-world:")), None)
    if world and world != getattr(store, "db", None):
        return None  # another world's
    if r["id"] in _collected:
        return "Linked to its place"
    try:
        from vtt_link.session import collect
        got = collect(store, r["id"])
    except Exception as e:  # noqa: BLE001 - not a place here (another world's), or the tabletop is busy
        log.debug("couldn't link tabletop job %s: %s", r["id"], e)
        _collected.add(r["id"])  # don't try on every poll
        return None
    _collected.add(r["id"])
    return "Linked to its place" if got.get("linked") else None


def hide_tabletop(job_id: str, user: str | None = None) -> bool:
    """Take one of the tabletop's jobs off the tray (it stays on the tabletop's own list)."""
    if not job_id.startswith(TABLETOP_PREFIX):
        return False
    with _lock:
        _hidden.setdefault(user or _user(), set()).add(job_id.removeprefix(TABLETOP_PREFIX))
    return True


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


def vtt_jobs(vtt_job_ids: list[str], on_done: Callable[[], str | None] | None = None) -> Poll:
    """Several VTT jobs as one (portrait tokens): done when all are. ``on_done`` runs once then (portraits: send the
    place's scene again if it's on the tabletop) and may add to the message."""
    def poll() -> dict[str, Any]:
        from vtt_link import client
        states = [client.job(j)["status"] for j in vtt_job_ids]
        done = sum(s == "done" for s in states)
        failed = sum(s in ("error", "failed", "cancelled") for s in states)
        if done + failed == len(states):
            if failed == len(states):
                return {"status": "failed", "error": "The tabletop couldn't paint them."}
            message = f"{done} of {len(states)} painted"
            if on_done:
                try:
                    extra = on_done()
                except Exception as e:  # noqa: BLE001 - the portraits are made; only the resend failed
                    log.warning("after portraits: %s", e)
                    extra = None
                if extra:
                    message += f"; {extra}"
            return {"status": "done", "message": message}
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
