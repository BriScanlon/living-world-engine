"""Thin service over TerminusDB: branches, documents, commits, diff, merge, cherry-pick.

TerminusDB branch ids may not contain "/", so the *display* name
``forecast/session-14-20261124T1530`` maps to the branch id
``forecast--session-14-20261124T1530`` (see :func:`to_branch_id`).
"""
from __future__ import annotations

import contextvars
import json
import logging
import threading
from collections import OrderedDict
from typing import Any, Iterable

import requests
from terminusdb_client import Client
from terminusdb_client.errors import DatabaseError

from config import Settings, get_settings
from graph.schema import (
    LINK_FIELDS,
    SCHEMA,
    SOFT_LINK_FIELDS,
    clean_for_write,
    normalize,
)

log = logging.getLogger(__name__)

MAIN = "main"
AUTHOR = "living-world-engine"
CAMPAIGN_MARKER = "Living World Engine campaign"


def _valid_db_name(name: str) -> bool:
    import re
    return bool(re.fullmatch(r"[a-z][a-z0-9_]{1,62}", name or ""))


def to_branch_id(name: str) -> str:
    return name.replace("/", "--")


def to_display(branch_id: str) -> str:
    return branch_id.replace("--", "/", 1) if branch_id.startswith("forecast--") else branch_id


# Documents read at a commit (it never changes), as JSON text so every caller gets its own copy: see all_documents.
DOCS_KEPT = 24
_DOCS: OrderedDict[tuple, str] = OrderedDict()
_DOCS_LOCK = threading.Lock()


class GraphStoreError(RuntimeError):
    pass


class GraphStore:
    """One instance per process; every call opens a cheap client copy bound to a branch."""

    _lock = threading.RLock()

    def __init__(self, settings: Settings | None = None, db: str | None = None) -> None:
        self.s = settings or get_settings()
        self.db = db or self.s.terminusdb_db
        self.team = self.s.terminusdb_team
        self._base: Client | None = None

    # ------------------------------------------------------------------ campaigns (one database per world)
    def bound(self) -> "GraphStore":
        """A store pinned to the current campaign: long jobs keep writing to the database they
        started on even if the user switches campaigns meanwhile."""
        return GraphStore(self.s, self.db)

    def use(self, db: str) -> None:
        if not _valid_db_name(db):
            raise GraphStoreError(f"Invalid campaign id: {db}")
        self.db = db

    def list_campaigns(self) -> list[dict[str, Any]]:
        r = requests.get(self._api("db"), auth=self._http_auth, params={"verbose": "true"}, timeout=10)
        r.raise_for_status()
        out = []
        for d in r.json():
            path = d.get("path", "")
            team, _, name = path.partition("/")
            if team != self.team or name.startswith("lwe_test_"):
                continue
            if not str(d.get("comment", "")).startswith(CAMPAIGN_MARKER):
                continue
            out.append({"id": name, "label": d.get("label") or name, "description": d.get("comment"),
                        "active": name == self.db})
        return sorted(out, key=lambda c: (not c["active"], c["label"].lower()))

    def create_campaign(self, db: str, label: str) -> None:
        if not _valid_db_name(db):
            raise GraphStoreError(f"Invalid campaign id: {db}")
        target = GraphStore(self.s, db)
        if target.db_exists():
            raise GraphStoreError(f"Campaign {db} already exists")
        self._root().create_database(db, team=self.team, label=label[:100],
                                     description=f"{CAMPAIGN_MARKER} graph: {label}"[:250])
        target.apply_schema()

    def clone_campaign(self, source: str, db: str, label: str) -> None:
        """A new campaign that starts as a full copy of another, history and branches included (TerminusDB clones
        it from itself over HTTP)."""
        if not _valid_db_name(db) or not _valid_db_name(source):
            raise GraphStoreError(f"Invalid campaign id: {db}")
        if GraphStore(self.s, db).db_exists():
            raise GraphStoreError(f"Campaign {db} already exists")
        import base64
        remote = base64.b64encode(f"{self.s.terminusdb_user}:{self.s.terminusdb_pass}".encode()).decode()
        # The server fetches from itself, so it is addressed from inside its own container
        r = requests.post(self._api(f"clone/{self.team}/{db}"), auth=self._http_auth, timeout=600,
                          headers={"Authorization-Remote": f"Basic {remote}"},
                          json={"remote_url": f"http://127.0.0.1:6363/{self.team}/{source}", "label": label[:100],
                                "comment": f"{CAMPAIGN_MARKER} graph: {label}"[:250]})
        if r.status_code >= 400:
            raise GraphStoreError(f"Could not copy {source}: {r.text[:300]}")

    def delete_campaign(self, db: str) -> None:
        if db == self.s.terminusdb_db:
            raise GraphStoreError("Refusing to delete the default campaign")
        self._root().delete_database(db, team=self.team, force=True)

    # ------------------------------------------------------------------ clients
    def _root(self) -> Client:
        if self._base is None:
            c = Client(self.s.terminusdb_url)
            c.connect(user=self.s.terminusdb_user, key=self.s.terminusdb_pass, team=self.team)
            self._base = c
        return self._base

    def client(self, branch: str = MAIN, ref: str | None = None) -> Client:
        c = self._root().copy()
        c.db = self.db
        c.branch = to_branch_id(branch)
        c.ref = ref
        return c

    @property
    def _http_auth(self) -> tuple[str, str]:
        return (self.s.terminusdb_user, self.s.terminusdb_pass)

    def _api(self, path: str) -> str:
        return self.s.terminusdb_url.rstrip("/") + "/api/" + path.lstrip("/")

    # ------------------------------------------------------------------ database
    def ping(self) -> dict[str, Any]:
        r = requests.get(self._api("info"), auth=self._http_auth, timeout=5)
        r.raise_for_status()
        return r.json().get("api:info", {})

    def db_exists(self) -> bool:
        r = requests.get(self._api(f"db/{self.team}/{self.db}"), auth=self._http_auth, timeout=10)
        return r.status_code == 200

    def ensure_database(self) -> bool:
        """Create the database + schema if missing. Returns True if it was created."""
        with self._lock:
            created = False
            if not self.db_exists():
                root = self._root()
                root.create_database(
                    self.db, team=self.team, label="Living World",
                    description=f"{CAMPAIGN_MARKER} graph",
                )
                created = True
            self.apply_schema()
            return created

    def apply_schema(self) -> None:
        c = self.client(MAIN)
        current = c.get_all_documents(graph_type="schema", as_list=True)
        wanted = {d.get("@id", "@context"): d for d in SCHEMA}
        have = {d.get("@id", "@context"): d for d in current}
        if set(wanted) == set(have) and all(_schema_eq(wanted[k], have[k]) for k in wanted if k != "@context"):
            return
        c.insert_document(SCHEMA, graph_type="schema", full_replace=True,
                          commit_msg="[schema] apply Living World schema")
        log.info("Applied TerminusDB schema")

    def reset_database(self) -> None:
        with self._lock:
            if self.db_exists():
                self._root().delete_database(self.db, team=self.team, force=True)
            self.ensure_database()

    # ------------------------------------------------------------------ branches
    def list_branches(self) -> list[dict[str, Any]]:
        c = self.client(MAIN)
        out = []
        for b in c.get_all_branches():
            out.append({
                "id": b["name"],
                "name": to_display(b["name"]),
                "head": (b.get("head") or "").split("/")[-1] or None,
            })
        return sorted(out, key=lambda b: (b["id"] != MAIN, b["id"]))

    def branch_exists(self, name: str) -> bool:
        bid = to_branch_id(name)
        return any(b["id"] == bid for b in self.list_branches())

    def head(self, name: str) -> str | None:
        bid = to_branch_id(name)
        for b in self.list_branches():
            if b["id"] == bid:
                return b["head"]
        raise GraphStoreError(f"Unknown branch {name}")

    def create_branch(self, name: str, origin: str = MAIN) -> str:
        c = self.client(origin)
        c.create_branch(to_branch_id(name))
        return name

    def delete_branch(self, name: str) -> None:
        if to_branch_id(name) == MAIN:
            raise GraphStoreError("Refusing to delete main")
        self.client(MAIN).delete_branch(to_branch_id(name))

    def log(self, branch: str = MAIN, limit: int = 100) -> list[dict[str, Any]]:
        url = self._api(f"log/{self.team}/{self.db}/local/branch/{to_branch_id(branch)}")
        r = requests.get(url, auth=self._http_auth, params={"count": limit}, timeout=15)
        if r.status_code != 200:
            raise GraphStoreError(r.text)
        return [
            {
                "commit": e.get("identifier"),
                "author": e.get("author"),
                "message": e.get("message"),
                "timestamp": e.get("timestamp"),
            }
            for e in r.json()
        ]

    # ------------------------------------------------------------------ documents
    def all_documents(self, branch: str = MAIN, commit: str | None = None,
                      doc_type: str | None = None) -> list[dict[str, Any]]:
        """Every document on ``branch`` (or as at ``commit``), optionally of one type. A commit never changes, so what
        was read at one is kept (`_DOCS`, shared by every store): a read of a branch asks for its head (~0.03 s) and,
        unless something was saved since, gives a copy of what was read there before (fetching took ~1.6 s for a
        world of 4,000 documents, on every request). Each caller gets its own copy, free to change."""
        if commit is None:
            try:
                commit = self.head(branch)
            except GraphStoreError:
                raise
            except Exception:  # noqa: BLE001 - no head to key on: read the branch as it is
                commit = None
        if commit is None:
            return [normalize(d) for d in self._fetch(f"branch/{to_branch_id(branch)}", doc_type)]
        key = (self.s.terminusdb_url, self.team, self.db, commit, doc_type or "")
        with _DOCS_LOCK:
            text = _DOCS.get(key)
            if text is not None:
                _DOCS.move_to_end(key)
        if text is None:
            text = json.dumps([normalize(d) for d in self._fetch(f"commit/{commit}", doc_type)])
            with _DOCS_LOCK:
                _DOCS[key] = text
                while len(_DOCS) > DOCS_KEPT:
                    _DOCS.popitem(last=False)
        return json.loads(text)

    def _fetch(self, path: str, doc_type: str | None) -> list[dict[str, Any]]:
        params = {"as_list": "true", "graph_type": "instance"}
        if doc_type:
            params["type"] = doc_type
        r = requests.get(self._api(f"document/{self.team}/{self.db}/local/{path}"), auth=self._http_auth,
                         params=params, timeout=300)
        if r.status_code != 200:
            raise GraphStoreError(r.text[:500])
        return r.json()

    def get(self, doc_id: str, branch: str = MAIN) -> dict[str, Any] | None:
        c = self.client(branch)
        try:
            return normalize(c.get_document(doc_id))
        except DatabaseError:
            return None

    def upsert(self, docs: Iterable[dict[str, Any]], branch: str, message: str) -> int:
        payload = [clean_for_write(d) for d in docs]
        if not payload:
            return 0
        with self._lock:
            self.client(branch).replace_document(payload, create=True, commit_msg=message)
        return len(payload)

    def delete(self, ids: list[str], branch: str, message: str) -> None:
        if ids:
            with self._lock:
                self.client(branch).delete_document(ids, commit_msg=message)

    # ------------------------------------------------------------------ diff / merge
    def native_diff(self, before: str, after: str) -> list[dict[str, Any]]:
        """TerminusDB's own JSON patch between two branches (or commits)."""
        c = self.client(MAIN)
        return c.diff_version(_version(before), _version(after))

    def restore(self, commit: str, branch: str = MAIN, message: str | None = None) -> dict[str, Any]:
        """Put ``branch`` back as it was at ``commit`` (one of its own earlier commits) with ONE new commit: the patch
        from its head to that commit, applied on top. Nothing is rewound or lost: the later commits stay in the log,
        so restoring is itself undone by restoring to the commit before it."""
        with self._lock:
            head = self.head(branch)
            if head == commit:
                return {"restored": False, "head": head}
            self.client(branch).apply(head, commit, branch=to_branch_id(branch),
                                      message=message or f"[dm] Undo to {commit[:8]}", author=AUTHOR)
            return {"restored": True, "head": self.head(branch)}

    def revert(self, commit: str, branch: str = MAIN, message: str | None = None) -> dict[str, Any]:
        """Take back one commit on ``branch`` with a new commit: the patch from it to the commit before it, applied on
        top. Refused (GraphStoreError) when later commits changed the same things, or for the branch's first commit."""
        with self._lock:
            ids = [c["commit"] for c in self.log(branch, 1000)]
            if commit not in ids or ids.index(commit) + 1 >= len(ids):
                raise GraphStoreError("That save can't be taken back on its own")
            parent = ids[ids.index(commit) + 1]
            try:
                self.client(branch).apply(commit, parent, branch=to_branch_id(branch),
                                          message=message or f"[dm] Undid {commit[:8]}", author=AUTHOR)
            except DatabaseError as e:
                raise GraphStoreError("It has been changed again since; undo it from canon's history instead") from e
            return {"head": self.head(branch)}

    def merge(self, source: str, target: str = MAIN, base_commit: str | None = None,
              message: str | None = None) -> dict[str, Any]:
        """Merge ``source`` into ``target``.

        If ``target`` has not moved since the fork we fast-forward via rebase; otherwise a field-level 3-way merge
        (fork point -> source head, applied over ``target`` as it is now) is written as ONE commit, so all references
        resolve together. A field both sides changed takes the forecast's value. TerminusDB's own ``apply`` did the
        same but slowly: 25 s for 2,500 new documents in a small world, 199 s on a real one.
        """
        with self._lock:
            msg = message or f"[merge] {to_display(to_branch_id(source))} -> {target}"
            target_head = self.head(target)
            if base_commit is None or base_commit == target_head:
                res = self.client(target).rebase(branch=to_branch_id(source), message=msg, author=AUTHOR)
                return {"strategy": "fast-forward", "result": res}
            base = {d["@id"]: d for d in self.all_documents(target, commit=base_commit)}
            src = {d["@id"]: d for d in self.all_documents(source)}
            now = {d["@id"]: d for d in self.all_documents(target, commit=target_head)}
            out, conflicts = three_way(base, src, now)
            removed = [i for i in base if i not in src and i in now]
            if out:
                note = f" (3-way, {len(conflicts)} conflicts: forecast wins)" if conflicts else ""
                self.upsert(out, target, msg + note)
            if removed:
                self.delete(removed, target, msg + " (removals)")
            return {"strategy": "document-3way", "conflicts": conflicts, "written": len(out),
                    "removed": len(removed)}

    def cherry_pick(self, source: str, event_ids: list[str], target: str = MAIN) -> dict[str, Any]:
        """Copy forecasted events plus everything they caused into ``target``.

        Picks the Event docs, every doc whose ``source_event`` / ``ended_by_event`` is one of
        them, rumors about them, and the hard-link dependency closure of all of those.
        Provenance links whose target is absent in ``target`` are dropped.
        """
        src = {d["@id"]: d for d in self.all_documents(source)}
        dst_ids = {d["@id"] for d in self.all_documents(target)}
        picked: dict[str, dict[str, Any]] = {}
        wanted = set(event_ids)
        for d in src.values():
            if d["@id"] in wanted or d.get("source_event") in wanted \
                    or d.get("ended_by_event") in wanted or d.get("about_event") in wanted:
                picked[d["@id"]] = d
        missing = [e for e in event_ids if e not in src]
        if missing:
            raise GraphStoreError(f"Events not on {source}: {missing}")

        # Hard-link closure (e.g. a brand-new NPC introduced by the event)
        queue = list(picked.values())
        while queue:
            d = queue.pop()
            for f in LINK_FIELDS - SOFT_LINK_FIELDS:
                vals = d.get(f)
                for v in vals if isinstance(vals, list) else [vals]:
                    if isinstance(v, str) and v in src and v not in picked and v not in dst_ids:
                        picked[v] = src[v]
                        queue.append(src[v])

        final_ids = dst_ids | set(picked)
        out = []
        for d in picked.values():
            d = dict(d)
            for f in SOFT_LINK_FIELDS:
                if isinstance(d.get(f), str) and d[f] not in final_ids:
                    d.pop(f)
            out.append(d)
        names = ", ".join(src[e].get("name", e) for e in event_ids)
        self.upsert(out, target, f"[cherry-pick] {names} from {to_display(to_branch_id(source))}")
        return {"picked": sorted(picked), "count": len(out)}


def _version(name: str) -> str:
    # Accept a branch name (display or id) or a raw commit id.
    return to_branch_id(name)


def three_way(base: dict[str, dict], src: dict[str, dict], now: dict[str, dict]) -> tuple[list[dict], list[str]]:
    """What a merge of ``src`` (forked from ``base``) writes over ``now``: each document the source made or changed,
    with only the fields the source changed laid over the target's copy (so the target's own edits to other fields
    stay). Returns the documents and the ids where both sides changed a field differently (the source's value
    wins)."""
    out, conflicts = [], []
    for i, s in src.items():
        b0 = base.get(i)
        if s == b0:
            continue
        t = now.get(i)
        if t is None or b0 is None:  # new in the source, or gone from the target: the source's copy
            if t is not None and t != s:
                conflicts.append(i)
            out.append(s)
            continue
        doc, clash = dict(t), False
        for k in set(b0) | set(s):
            if b0.get(k) == s.get(k):
                continue
            if t.get(k) != b0.get(k) and t.get(k) != s.get(k):
                clash = True
            if k in s:
                doc[k] = s[k]
            else:
                doc.pop(k, None)
        if clash:
            conflicts.append(i)
        if doc != t:
            out.append(doc)
    return out, conflicts


def _schema_eq(a: dict, b: dict) -> bool:
    """Whether two schema classes are the same. TerminusDB gives a lone parent back as ``"@inherits": "Entity"``,
    not ``["Entity"]``: compared as written, every inheriting class looked changed, so each start-up committed the
    schema again and moved canon, and forecasts begun before then could no longer merge by fast-forward."""
    def norm(x: Any) -> Any:
        if isinstance(x, dict):
            return {k: norm([v] if k == "@inherits" and isinstance(v, str) else v)
                    for k, v in x.items() if k != "@documentation"}
        if isinstance(x, list):
            return sorted((norm(i) for i in x), key=repr)
        return x
    return norm(a) == norm(b)


_store: GraphStore | None = None
# Multi-user mode: the store for the campaign the signed-in user has open, set per request (see main.py)
_request_store: contextvars.ContextVar[GraphStore | None] = contextvars.ContextVar("lwe_store", default=None)
_by_db: dict[str, GraphStore] = {}


def _active_file():
    from pathlib import Path
    return Path(get_settings().atlas_dir).parent / "active_campaign.txt"


def store_for(db: str) -> GraphStore:
    """A store for one campaign, shared by every request on it (so its TerminusDB connection is reused)."""
    with GraphStore._lock:
        if db not in _by_db:
            _by_db[db] = GraphStore(db=db)
        return _by_db[db]


def use_for_request(store: GraphStore | None) -> contextvars.Token:
    return _request_store.set(store)


def reset_request(token: contextvars.Token) -> None:
    _request_store.reset(token)


def get_store() -> GraphStore:
    """The store for the active campaign: the signed-in user's in multi-user mode, else the process-wide one
    (remembered across restarts)."""
    scoped = _request_store.get()
    if scoped is not None:
        return scoped
    global _store
    if _store is None:
        _store = GraphStore()
        try:
            saved = _active_file().read_text(encoding="utf-8").strip()
            if saved and _valid_db_name(saved) and GraphStore(_store.s, saved).db_exists():
                _store.db = saved
        except OSError:
            pass
    return _store


def set_active_campaign(db: str) -> None:
    import auth
    from graph import access
    if not GraphStore(get_settings(), db).db_exists():
        raise GraphStoreError(f"No campaign called {db}")
    if auth.multi_user():
        user = auth.current()
        if not access.can_read(user, db):
            raise GraphStoreError(f"No campaign called {db}")
        access.set_active(user, db)
        _request_store.set(store_for(db))
        return
    store = get_store()
    store.use(db)
    try:
        _active_file().parent.mkdir(parents=True, exist_ok=True)
        _active_file().write_text(db, encoding="utf-8")
    except OSError:
        log.warning("Could not remember the active campaign on disk")
