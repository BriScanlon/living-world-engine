"""Multi-user mode (AUTH_MODE=header): who may open which world, and the request plumbing. No TerminusDB needed."""
from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient

import auth
from config import get_settings
from graph import access

ALICE = auth.User("alice", "Alice")
BOB = auth.User("bob", "Bob")
ADMIN = auth.User("root", "Root", ("Admin",), True)


@pytest.fixture
def multi(monkeypatch, tmp_path):
    """Header mode, with access.json in a temp folder."""
    s = get_settings()
    for k, v in {"auth_mode": "header", "atlas_dir": str(tmp_path / "atlas"), "auth_proxy_secret": "",
                 "vtt_engine_key": "engine-key", "vtt_url": "http://vtt:8000"}.items():
        monkeypatch.setattr(s, k, v)
    monkeypatch.setattr(access, "_cache", None)
    return s


def hdr(user: str, groups: str = "") -> dict[str, str]:
    return {"X-authentik-username": user, "X-authentik-groups": groups}


# ------------------------------------------------------------------------------------------ who is asking
def test_single_user_mode_is_one_admin():
    assert get_settings().auth_mode == "none"
    assert auth.from_headers({}) is auth.LOCAL and auth.LOCAL.admin


def test_header_mode_reads_the_proxy_headers(multi):
    u = auth.from_headers(hdr("alice", "Family|Admin") | {"X-authentik-name": "Alice M"})
    assert (u.name, u.label, u.admin) == ("alice", "Alice M", True)
    assert not auth.from_headers(hdr("bob", "Family")).admin
    with pytest.raises(auth.AuthError):
        auth.from_headers({})


def test_proxy_secret_is_required_when_set(multi, monkeypatch):
    monkeypatch.setattr(multi, "auth_proxy_secret", "s3cret")
    with pytest.raises(auth.AuthError):
        auth.from_headers(hdr("alice"))
    assert auth.from_headers(hdr("alice") | {"X-LWE-Proxy-Key": "s3cret"}).name == "alice"


def test_spawned_threads_keep_the_user(multi):
    seen = []
    token = auth.set_current(ALICE)
    try:
        auth.spawn(lambda: seen.append(auth.current().name), "t").join(5)
    finally:
        auth.reset(token)
    other = threading.Thread(target=lambda: seen.append(auth.current().name))
    other.start(); other.join(5)
    assert seen == ["alice", "local"]


# ------------------------------------------------------------------------------------------ access rules
def test_owner_shared_admin_and_demo(multi):
    access.set_owner("campaign_a", ALICE)
    assert access.role(ALICE, "campaign_a") == "owner" and access.can_manage(ALICE, "campaign_a")
    assert access.role(BOB, "campaign_a") is None
    assert access.set_shared("campaign_a", ["bob", "alice", " bob "]) == ["bob"]  # the owner isn't "shared"
    assert access.role(BOB, "campaign_a") == "shared" and access.can_write(BOB, "campaign_a")
    assert not access.can_manage(BOB, "campaign_a")
    assert access.role(ADMIN, "campaign_a") == "admin" and access.can_manage(ADMIN, "campaign_a")
    demo = access.demo_db()
    assert access.role(BOB, demo) == "demo" and access.can_read(BOB, demo) and not access.can_write(BOB, demo)
    assert access.can_write(ADMIN, demo)
    assert access.role(BOB, "campaign_unowned") is None and access.role(ADMIN, "campaign_unowned") == "admin"


def test_active_world_falls_back_sensibly(multi, monkeypatch):
    assert access.active_for(ALICE) == access.demo_db()  # nothing of her own yet
    t = iter([1.0, 2.0])

    class Clock:  # each world made a moment after the last
        @staticmethod
        def time() -> float:
            return next(t, 3.0)

    monkeypatch.setattr(access, "time", Clock)
    access.set_owner("campaign_old", ALICE)
    access.set_owner("campaign_new", ALICE)
    assert access.active_for(ALICE) == "campaign_new"  # her newest
    access.set_active(ALICE, "campaign_old")
    assert access.active_for(ALICE) == "campaign_old"
    access.set_active(BOB, "campaign_old")  # not his: ignored
    assert access.active_for(BOB) == access.demo_db()
    access.forget("campaign_old")
    assert access.active_for(ALICE) == "campaign_new"


def test_known_users(multi):
    access.touch(BOB)
    access.touch(ALICE)
    assert [u["name"] for u in access.known_users()] == ["alice", "bob"]


def test_each_user_has_their_own_homebrew_library(multi):
    from srd import homebrew
    token = auth.set_current(auth.User("Mary Jane"))
    try:
        assert homebrew.library_db() == "homebrew_library_mary_jane"
    finally:
        auth.reset(token)


def test_vtt_calls_name_the_users_table(multi):
    from vtt_link import client
    token = auth.set_current(ALICE)
    try:
        assert client._headers() == {"X-LWE-Table": "alice", "X-LWE-Engine-Key": "engine-key"}
    finally:
        auth.reset(token)


# ------------------------------------------------------------------------------------------ the middleware
@pytest.fixture
def api(multi):
    from main import app
    return TestClient(app)  # no `with`: the lifespan (TerminusDB bootstrap) doesn't run


def test_requests_need_a_user(api):
    assert api.get("/api/me").status_code == 401
    r = api.get("/api/me", headers=hdr("alice", "Family"))
    assert r.json() == {"name": "alice", "display": "alice", "admin": False, "multi_user": True}


def test_the_demo_is_read_only_for_non_admins(api):
    r = api.post("/api/branches/main/merge", headers=hdr("bob", "Family"), json={})
    assert r.status_code == 403 and "copy" in r.json()["detail"]


def test_only_the_owner_shares(api):
    access.set_owner("campaign_a", ALICE)
    assert api.put("/api/campaigns/campaign_a/share", headers=hdr("bob"), json={"users": ["bob"]}).status_code == 403
    r = api.put("/api/campaigns/campaign_a/share", headers=hdr("alice"), json={"users": ["bob"]})
    assert r.status_code == 200 and r.json()["shared"] == ["bob"]
    assert access.can_write(BOB, "campaign_a")


def test_runs_of_other_peoples_worlds_are_hidden(api, monkeypatch):
    from simulation.runs import registry

    class FakeRun:
        def __init__(self, id, campaign):
            self.id, self.campaign = id, campaign

        def summary(self):
            return {"id": self.id, "resumable": False}

    access.set_owner("campaign_a", ALICE)
    monkeypatch.setattr(registry, "all", lambda: [FakeRun("r1", "campaign_a"), FakeRun("r2", access.demo_db())])
    assert [r["id"] for r in api.get("/api/forecasts", headers=hdr("bob")).json()] == ["r2"]
    # Only the open world's runs: alice has her own world open, so not the demo's run; on the demo, only its run.
    assert [r["id"] for r in api.get("/api/forecasts", headers=hdr("alice")).json()] == ["r1"]
    access.set_active(ALICE, access.demo_db())
    assert [r["id"] for r in api.get("/api/forecasts", headers=hdr("alice")).json()] == ["r2"]
    access.set_owner("campaign_b", BOB)
    access.set_active(BOB, "campaign_b")
    assert api.get("/api/forecasts", headers=hdr("bob")).json() == []
