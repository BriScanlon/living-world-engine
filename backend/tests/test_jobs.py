"""The job tray's tracker (jobs.py): watched jobs finish in the background, per user."""
import time

import pytest

import auth
import jobs


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(jobs, "POLL_S", 0.01)
    monkeypatch.setattr(jobs, "_campaign", lambda: "lwe_test")
    jobs._jobs.clear()
    yield
    jobs._jobs.clear()


def _wait(job, status, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end:
        got = next(j for j in jobs.for_user() if j["id"] == job["id"])
        if got["status"] == status:
            return got
        time.sleep(0.01)
    raise AssertionError(f"job never became {status}: {got}")


def test_a_watched_job_finishes_without_anyone_looking():
    answers = iter([{"status": "running", "progress": 0.5, "message": "Painting"},
                    {"status": "done", "place": "Location/the-mill"}])
    job = jobs.track("paint", "Painting the mill", poll=lambda: next(answers))
    done = _wait(job, "done")
    assert done["place"] == "Location/the-mill" and done["progress"] == 1.0 and done["finished_at"]


def test_a_failing_poll_is_retried_then_given_up(monkeypatch):
    calls = []

    def poll():
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("tabletop restarting")
        return {"status": "failed", "error": "The tabletop couldn't finish it."}
    job = jobs.track("town-plan", "Plan of Lowford", poll=poll)
    failed = _wait(job, "failed")
    assert failed["error"] == "The tabletop couldn't finish it." and len(calls) == 3


def test_jobs_are_per_user_newest_first_and_can_be_dismissed():
    first = jobs.track("paint", "First")
    second = jobs.track("paint", "Second")
    assert [j["title"] for j in jobs.for_user()] == ["Second", "First"]
    token = auth.set_current(auth.User("someone-else"))
    try:
        assert jobs.for_user() == []
        assert not jobs.dismiss(first["id"])
    finally:
        auth.reset(token)
    jobs.update(second, {"status": "done"})
    jobs.clear_finished()
    assert [j["title"] for j in jobs.for_user()] == ["First"]
    assert jobs.dismiss(first["id"]) and jobs.for_user() == []


def test_a_vtt_painting_is_collected_until_linked(monkeypatch):
    from vtt_link import session
    states = iter([{"status": "running", "progress": 0.2, "message": "Painting", "error": None, "linked": None},
                   {"status": "done", "progress": 1.0, "message": None, "error": None,
                    "linked": {"map": "Map/m1", "place": "Location/the-mill"}}])
    monkeypatch.setattr(session, "collect", lambda store, job_id: next(states))
    poll = jobs.vtt_job(None, "vtt-job-1")
    assert poll()["status"] == "running"
    assert poll() == {"status": "done", "place": "Location/the-mill", "message": "Linked to its place"}


def test_a_vtt_error_is_a_failure(monkeypatch):
    from vtt_link import session
    monkeypatch.setattr(session, "collect", lambda store, job_id: {"status": "error", "error": "GPU out of memory",
                                                                   "linked": None})
    assert jobs.vtt_job(None, "j")() == {"status": "failed", "error": "GPU out of memory"}


def test_portraits_are_one_job(monkeypatch):
    from vtt_link import client
    status = {"a": "done", "b": "running"}
    monkeypatch.setattr(client, "job", lambda j: {"status": status[j]})
    poll = jobs.vtt_jobs(["a", "b"])
    assert poll() == {"status": "running", "progress": 0.5, "message": "1 of 2 painted"}
    status["b"] = "error"
    assert poll() == {"status": "done", "message": "1 of 2 painted"}


def test_placing_dungeons_runs_in_the_tray_once_at_a_time(monkeypatch):
    """Placing many dungeons outlasts a proxy's wait: the route hands back a tray job at once, and refuses a second
    while the first runs (a second press made a second set of dungeons)."""
    import threading
    from fastapi import HTTPException
    from api import routes
    from dungeon import placing
    from srd import homebrew
    gate = threading.Event()
    calls = []

    def slow(st, **kw):
        calls.append(kw)
        gate.wait(2)
        return {"made": [{"id": "Location/x"}], "dungeons": [], "lost": "the Old Ones", "band": "2-5", "seed": "s"}
    monkeypatch.setattr(placing, "place", slow)
    monkeypatch.setattr(homebrew, "overlay_entries", lambda st: [])
    monkeypatch.setattr(routes, "_store", lambda: object())
    monkeypatch.setattr(routes, "_sync_added", lambda: None)
    body = routes.DungeonsPlace(count="some", legendary=1, seed="s", preview=False)
    out = routes.dungeons_across(body)
    job = next(j for j in jobs.for_user() if j["id"] == out["job"])
    assert job["kind"] == "dungeons" and job["status"] == "running"
    with pytest.raises(HTTPException) as e:
        routes.dungeons_across(body)
    assert e.value.status_code == 409
    gate.set()
    done = _wait(job, "done")
    assert "Made 1 dungeons" in done["message"] and len(calls) == 1 and calls[0]["seed"] == "s"
