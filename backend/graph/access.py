"""Who may open which campaign, and which one each user has open (multi-user mode).

A small JSON file beside the atlas folder (``access.json``, in the data volume):

    {"campaigns": {"campaign_x_12": {"owner": "alice", "shared": ["bob"]}},
     "users": {"alice": {"display": "Alice", "active": "campaign_x_12", "seen": 1765000000.0}}}

Rules: the owner and the people a campaign is shared with can read and change it; admins can do anything; the demo
(the default campaign, ``TERMINUSDB_DB``) can be read by everyone and changed only by admins (others copy it).
Campaigns made before multi-user mode have no owner: only admins see them until one shares them.
In single-user mode (AUTH_MODE=none) the one user is an admin, so none of this restricts anything.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from auth import User
from config import get_settings

_lock = threading.RLock()
_cache: tuple[float, dict[str, Any]] | None = None  # (file mtime, data)

SEEN_EVERY_S = 3600.0  # how often a returning user's "seen" time is rewritten


def _path() -> Path:
    return Path(get_settings().atlas_dir).parent / "access.json"


def _load() -> dict[str, Any]:
    global _cache
    p = _path()
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return {"campaigns": {}, "users": {}}
    if _cache and _cache[0] == mtime:
        return _cache[1]
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data.setdefault("campaigns", {})
    data.setdefault("users", {})
    _cache = (mtime, data)
    return data


def _save(data: dict[str, Any]) -> None:
    global _cache
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.part")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, p)
    _cache = (p.stat().st_mtime, data)


def _snapshot() -> dict[str, Any]:
    with _lock:
        return json.loads(json.dumps(_load()))


# --------------------------------------------------------------------------- rules
def demo_db() -> str:
    return get_settings().terminusdb_db


def entry(db: str) -> dict[str, Any]:
    with _lock:
        return dict(_load()["campaigns"].get(db) or {})


def role(user: User, db: str) -> str | None:
    """owner | shared | admin | demo (read-only) | None (no access)."""
    e = entry(db)
    if e.get("owner") == user.name:
        return "owner"
    if user.name in (e.get("shared") or []):
        return "shared"
    if user.admin:
        return "admin"
    if db == demo_db():
        return "demo"
    return None


def can_read(user: User, db: str) -> bool:
    return role(user, db) is not None


def can_write(user: User, db: str) -> bool:
    return role(user, db) in ("owner", "shared", "admin")


def can_manage(user: User, db: str) -> bool:
    """Share, rename or delete: the owner, or an admin."""
    return role(user, db) in ("owner", "admin")


# --------------------------------------------------------------------------- changes
def set_owner(db: str, user: User) -> None:
    with _lock:
        data = _load()
        data["campaigns"].setdefault(db, {})["owner"] = user.name
        data["campaigns"][db].setdefault("shared", [])
        data["campaigns"][db].setdefault("created", time.time())
        _save(data)


def set_shared(db: str, users: list[str]) -> list[str]:
    clean = sorted({u.strip() for u in users if u and u.strip()})
    with _lock:
        data = _load()
        e = data["campaigns"].setdefault(db, {})
        e["shared"] = [u for u in clean if u != e.get("owner")]
        _save(data)
        return e["shared"]


def forget(db: str) -> None:
    with _lock:
        data = _load()
        data["campaigns"].pop(db, None)
        for u in data["users"].values():
            if u.get("active") == db:
                u.pop("active", None)
        _save(data)


# --------------------------------------------------------------------------- users
def touch(user: User) -> None:
    """Remember a signed-in user (for the share picker), at most once an hour per user."""
    with _lock:
        data = _load()
        u = data["users"].get(user.name) or {}
        if u.get("display") == user.label and time.time() - float(u.get("seen") or 0) < SEEN_EVERY_S:
            return
        data["users"][user.name] = {**u, "display": user.label, "seen": time.time()}
        _save(data)


def known_users() -> list[dict[str, Any]]:
    users = _snapshot()["users"]
    return sorted(({"name": n, "display": u.get("display") or n} for n, u in users.items()),
                  key=lambda u: u["display"].lower())


def active_for(user: User) -> str:
    """The campaign this user has open: the one they chose if they still may, else their own newest, else the demo."""
    data = _snapshot()
    chosen = (data["users"].get(user.name) or {}).get("active")
    if chosen and can_read(user, chosen):
        return chosen
    by_age = sorted(data["campaigns"].items(), key=lambda kv: float(kv[1].get("created") or 0))
    mine = [db for db, e in by_age if e.get("owner") == user.name]
    shared = [db for db, e in by_age if user.name in (e.get("shared") or [])]
    return (mine or shared or [demo_db()])[-1]


def set_active(user: User, db: str) -> None:
    with _lock:
        data = _load()
        data["users"].setdefault(user.name, {"display": user.label, "seen": time.time()})["active"] = db
        _save(data)
