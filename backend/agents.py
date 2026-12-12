"""Helper machines (epic #137, phase 1 #138): agents on other PCs of the LAN that take work off the server.

An admin makes a one-time **join code** (``new_join_code``); an agent swaps it for its own id and **key**
(``join``; only a hash of the key is kept, in ``<data>/agents.json``). From then on the agent asks for work with its
key (``authenticate``); the routes are ``/api/agents/*`` (``api/routes.py``), outside the sign-in proxy (they check
the key themselves). Admins see and switch machines off at ``/api/machines``.

Work is handed out by **leases** (``Lease``): a job is the agent's while it keeps reporting in (``LEASE_S``); one it
stops reporting on goes back to whoever offered it (``atlas.blockrun`` for world blocks: the only job kind yet).
Nothing here is kept across a restart but the machines themselves: offers and leases live with the builders that
made them, which start again with the server.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)

LEASE_S = 120.0  # a job not reported on for this long goes back to its offerer
JOIN_CODE_S = 24 * 3600.0  # a join code is good for a day, once
SEEN_S = 90.0  # an agent heard from within this long is online
KINDS = ("world-block",)  # what agents can be given (capability "cpu")

_lock = threading.RLock()


# --- machines --------------------------------------------------------------------------------------------------------

def _file() -> Path:
    from config import get_settings
    return Path(get_settings().atlas_dir).parent / "agents.json"


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _load() -> dict[str, Any]:
    p = _file()
    if not p.exists():
        return {"agents": {}, "codes": {}}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        log.exception("agents.json is unreadable: starting with no machines")
        return {"agents": {}, "codes": {}}


def _save(d: dict[str, Any]) -> None:
    p = _file()
    p.parent.mkdir(parents=True, exist_ok=True)
    part = p.with_name(f"{p.name}.{os.getpid()}.{threading.get_ident()}.part")
    part.write_text(json.dumps(d, indent=1), encoding="utf-8")
    os.replace(part, p)


def new_join_code(by: str) -> dict[str, Any]:
    """A one-time code an agent swaps for its key (good for ``JOIN_CODE_S``)."""
    code = "-".join(secrets.token_hex(3) for _ in range(3))  # e.g. 3f9a1c-07be42-d1e0aa: easy to type
    with _lock:
        d = _load()
        now = time.time()
        d["codes"] = {h: c for h, c in d.get("codes", {}).items() if c["expires"] > now}
        d["codes"][_hash(code)] = {"by": by, "expires": now + JOIN_CODE_S}
        _save(d)
    return {"code": code, "expires": now + JOIN_CODE_S}


class JoinError(Exception):
    pass


def join(code: str, name: str, capabilities: dict[str, Any], version: dict[str, Any]) -> dict[str, str]:
    """Swap a join code for an agent id and key (the key is shown this once)."""
    with _lock:
        d = _load()
        c = d.get("codes", {}).pop(_hash(code.strip()), None)
        if not c or c["expires"] < time.time():
            _save(d)
            raise JoinError("That join code is unknown, used or out of date: make a new one on the Machines page")
        aid = "m-" + secrets.token_hex(4)
        key = secrets.token_urlsafe(32)
        d["agents"][aid] = {"name": (name or aid)[:60], "key": _hash(key), "enabled": True, "added_by": c["by"],
                            "added_at": time.time(), "last_seen": time.time(), "capabilities": capabilities,
                            "version": version}
        _save(d)
    log.info("Machine %s (%s) joined", name, aid)
    return {"id": aid, "key": key}


def authenticate(key: str | None) -> str | None:
    """The agent id for a key, if it is known and switched on."""
    if not key:
        return None
    h = _hash(key)
    with _lock:
        for aid, a in _load()["agents"].items():
            if secrets.compare_digest(a["key"], h):
                return aid if a.get("enabled", True) else None
    return None


# what a machine may be given, each switched on or off on the Machines page: "cpu" (jobs leased to it: world areas),
# "ollama" (its model server in the engine's LLM pool), "comfyui" (its ComfyUI in the table's pool), "battlemap"
# (its battle-map worker in the table's farm, #158)
USES = ("cpu", "ollama", "comfyui", "battlemap")
JOB_USE = {"world-block": "cpu"}  # which use a leased job kind needs


def uses_of(a: dict[str, Any]) -> dict[str, bool]:
    got = a.get("uses") or {}
    return {u: bool(got.get(u, True)) for u in USES}


_seen: dict[str, float] = {}  # last heard from, kept in memory (not written on every call)
_reports: dict[str, dict[str, Any]] = {}


def seen(aid: str, capabilities: dict[str, Any] | None = None, version: dict[str, Any] | None = None) -> None:
    _seen[aid] = time.time()
    if capabilities is not None or version is not None:
        _reports[aid] = {"capabilities": capabilities, "version": version}


def machines() -> list[dict[str, Any]]:
    """Every machine, for the Machines page: no keys."""
    now = time.time()
    with _lock:
        d = _load()
    out = []
    for aid, a in d["agents"].items():
        last = max(a.get("last_seen", 0), _seen.get(aid, 0))
        rep = _reports.get(aid, {})
        out.append({"id": aid, "name": a["name"], "enabled": a.get("enabled", True), "uses": uses_of(a),
                    "added_by": a.get("added_by"),
                    "added_at": a.get("added_at"), "last_seen": last, "online": now - last < SEEN_S,
                    "capabilities": rep.get("capabilities") or a.get("capabilities") or {},
                    "version": rep.get("version") or a.get("version") or {},
                    "jobs": [ls.public() for ls in leases() if ls.agent == aid]})
    return sorted(out, key=lambda m: m["name"].lower())


def services(kind: str) -> list[dict[str, Any]]:
    """What machines that are on and online offer of a service (``"ollama"``, ``"comfyui"``): each as reported in
    their capabilities (``url``, and e.g. ``models``) plus the machine's ``id`` and ``name``."""
    now = time.time()
    with _lock:
        d = _load()
    out = []
    for aid, a in d["agents"].items():
        if not a.get("enabled", True) or now - _seen.get(aid, 0) >= SEEN_S or not uses_of(a).get(kind, True):
            continue
        svc = ((_reports.get(aid) or {}).get("capabilities") or {}).get(kind)
        if isinstance(svc, dict) and isinstance(svc.get("url"), str) and svc["url"].startswith(("http://", "https://")):
            out.append({**svc, "id": aid, "name": a["name"]})
    return out


def set_enabled(aid: str, enabled: bool) -> bool:
    with _lock:
        d = _load()
        if aid not in d["agents"]:
            return False
        d["agents"][aid]["enabled"] = enabled
        _save(d)
    if not enabled:
        for ls in leases():
            if ls.agent == aid:
                expire(ls.id, "machine switched off")
    return True


def set_uses(aid: str, uses: dict[str, bool]) -> bool:
    """Switch what the machine may be given (``USES``); jobs it holds of a use switched off are taken back."""
    with _lock:
        d = _load()
        if aid not in d["agents"]:
            return False
        a = d["agents"][aid]
        a["uses"] = {**uses_of(a), **{u: bool(v) for u, v in uses.items() if u in USES}}
        now = a["uses"]
        _save(d)
    for ls in leases():
        if ls.agent == aid and not now.get(JOB_USE.get(ls.kind, "cpu"), True):
            expire(ls.id, "switched off on the Machines page")
    return True


def remove(aid: str) -> bool:
    with _lock:
        d = _load()
        if d["agents"].pop(aid, None) is None:
            return False
        _save(d)
    for ls in leases():
        if ls.agent == aid:
            expire(ls.id, "machine removed")
    return True


# --- offers and leases -----------------------------------------------------------------------------------------------

@dataclass
class Offer:
    """Work a builder will hand to agents: ``take()`` gives a job's payload (or None: nothing now); the lease's end
    is reported back through ``done(payload, result_path)`` / ``give_back(payload, why)``."""
    kind: str
    key: str  # one offer per builder (e.g. a world's block builder)
    take: Callable[[dict[str, Any]], dict[str, Any] | None]  # (the agent's report) -> payload
    done: Callable[[dict[str, Any], Path], None]
    give_back: Callable[[dict[str, Any], str], None]


@dataclass
class Lease:
    id: str
    agent: str
    kind: str
    offer: str
    payload: dict[str, Any]
    started: float = field(default_factory=time.time)
    renewed: float = field(default_factory=time.time)

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "started": self.started,
                **{k: v for k, v in self.payload.items() if k in ("slug", "block")}}


_offers: dict[str, Offer] = {}
_leases: dict[str, Lease] = {}


def offer(o: Offer) -> None:
    with _lock:
        _offers[o.key] = o


def withdraw(key: str) -> None:
    """The builder has finished or stopped: no more of its jobs, and those out are given back (to nobody)."""
    with _lock:
        _offers.pop(key, None)
        for lid in [lid for lid, ls in _leases.items() if ls.offer == key]:
            _leases.pop(lid)


def leases() -> list[Lease]:
    with _lock:
        return list(_leases.values())


def outstanding(key: str) -> int:
    """How many of an offer's jobs agents hold."""
    sweep()
    with _lock:
        return sum(1 for ls in _leases.values() if ls.offer == key)


def lease(aid: str, report: dict[str, Any]) -> Lease | None:
    """The next job for an agent that can do ``report["kinds"]``, if any."""
    sweep()
    kinds = set(report.get("kinds") or ())
    with _lock:
        a = _load()["agents"].get(aid) or {}
    allowed = uses_of(a)
    kinds = {k for k in kinds if allowed.get(JOB_USE.get(k, "cpu"), True)}
    with _lock:
        offers = [o for o in _offers.values() if o.kind in kinds]
    for o in offers:
        payload = o.take(report)
        if payload is not None:
            ls = Lease("j-" + secrets.token_hex(6), aid, o.kind, o.key, payload)
            with _lock:
                _leases[ls.id] = ls
            return ls
    return None


def renew(aid: str, lid: str) -> bool:
    with _lock:
        ls = _leases.get(lid)
        if not ls or ls.agent != aid:
            return False
        ls.renewed = time.time()
        return True


def held(aid: str, lid: str) -> Lease | None:
    with _lock:
        ls = _leases.get(lid)
        return ls if ls and ls.agent == aid else None


def finish(aid: str, lid: str, result: Path) -> bool:
    """An agent's finished job: handed to its offerer (which checks and keeps it). False if the lease is gone."""
    with _lock:
        ls = _leases.get(lid)
        if not ls or ls.agent != aid:
            return False
        o = _offers.get(ls.offer)
    try:
        if o is None:
            return False
        try:
            o.done(ls.payload, result)
        except Exception:
            o.give_back(ls.payload, "its result was refused")  # someone else makes it
            raise
        return True
    finally:
        with _lock:
            _leases.pop(lid, None)


def fail(aid: str, lid: str, why: str) -> bool:
    with _lock:
        ls = _leases.get(lid)
        if not ls or ls.agent != aid:
            return False
    log.warning("Machine %s failed %s %s: %s", aid, ls.kind, ls.payload, why)
    expire(lid, why)
    return True


def expire(lid: str, why: str) -> None:
    with _lock:
        ls = _leases.pop(lid, None)
        o = _offers.get(ls.offer) if ls else None
    if ls and o:
        o.give_back(ls.payload, why)


def sweep() -> None:
    """Leases not reported on within ``LEASE_S`` go back to their offerers."""
    now = time.time()
    for ls in leases():
        if now - ls.renewed > LEASE_S:
            log.warning("Machine %s went quiet on %s %s: given back", ls.agent, ls.kind, ls.payload)
            expire(ls.id, "lease ran out")


def reset() -> None:
    """Tests: no offers or leases."""
    with _lock:
        _offers.clear()
        _leases.clear()
        _seen.clear()
        _reports.clear()
