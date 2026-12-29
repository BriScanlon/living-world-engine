"""HTTP API for the DM dashboard."""
from __future__ import annotations

import copy
import re

import asyncio
import hashlib
import json
import logging
import os
import shutil
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from atlas.service import atlas_path, atlas_state, bootstrap_sample, import_world, place_detail
from config import get_settings
from graph.briefing import build_briefing, load_run
from graph.seed import DEMO_SESSION_SUMMARY, seed
from graph.store import MAIN, GraphStoreError, get_store, store_for, to_branch_id, to_display
from graph.world import WorldView
from ingestion import audio, documents
from ingestion.pipeline import JOBS, Source, start_job
from simulation.engine import resume_forecast, start_forecast
from simulation.models import ForecastRequest

log = logging.getLogger(__name__)
from simulation.runs import RunBusy, registry

router = APIRouter(prefix="/api")


def _store():
    return get_store()


def _err(e: Exception) -> HTTPException:
    return HTTPException(status_code=400, detail=str(e))


def _same_campaign(run, store) -> bool:
    """A run belongs to this campaign (runs from before campaigns were recorded count as the default one's)."""
    return (run.campaign or get_settings().terminusdb_db) == store.db


# =========================================================================== health / meta
@router.get("/health")
def health() -> dict[str, Any]:
    s = get_settings()
    try:
        info = _store().ping()
        tdb = {"ok": True, "version": info.get("terminusdb", {}).get("version")}
    except Exception as e:  # noqa: BLE001
        tdb = {"ok": False, "error": str(e)}
    return {"status": "ok", "terminusdb": tdb, "mock_llm": s.mock_llm, "campaign": _store().db,
            "default_campaign": s.terminusdb_db, "vtt_public_url": s.vtt_public_url or None,
            "fmg_public_url": s.fmg_public_url or None,
            "llm_model": None if s.mock_llm else s.llm_model,
            "llm_models": None if s.mock_llm else s.llm_models(), "database": s.terminusdb_db,
            "docling": documents.docling_available(), "whisper": audio.whisper_available()}


@router.get("/meta")
def meta(branch: str = MAIN) -> dict[str, Any]:
    w = WorldView.load(_store(), branch)
    sessions = sorted({d.get("source_session") for d in w.all.values() if d.get("source_session")})
    runs = [d for d in w.all.values() if d["@type"] == "ForecastRun"]
    last_session = max([r["session_number"] for r in runs] or [0])
    for s in sessions:
        n = session_number(s)
        if n is not None:
            last_session = max(last_session, n)
    return {"branch": branch, "current_day": w.today() if branch == MAIN else w.max_day(), "max_day": w.max_day(), "last_session": last_session,
            "sessions": sessions, "demo_summary": DEMO_SESSION_SUMMARY,
            "counts": WorldView(w.all.values()).snapshot()["counts"]}


def session_number(source_session: str) -> int | None:
    """The session a source_session names ("session-14", "forecast/session-14", "ingest/session-15-notes",
    "ingest/recap-15"), or None.
    Other sources carry digits that are not sessions: an imported world's "import/azgaar-region-trial-3433" (its
    seed), "setup/kingdoms"... Counting those made a new wizard world's next session 3434."""
    m = re.search(r"session[-_ ]?(\d+)", source_session, re.I)
    if not m and source_session.startswith("ingest/"):  # ingested notes named e.g. "recap-15.md": a short number
        name = re.sub(r"\d{4}-\d{2}-\d{2}", " ", source_session.split("/", 1)[1])  # a dated file is not session 2026
        m = re.search(r"(?<!\d)(\d{1,3})(?!\d)", name)
    return int(m.group(1)) if m else None


@router.post("/admin/seed")
def admin_seed(reset: bool = True) -> dict[str, Any]:
    result = seed(_store(), reset=reset)
    if get_settings().atlas_sample_on_startup:
        result["atlas"] = bootstrap_sample(_store())
    return result


# =========================================================================== branches
@router.get("/branches")
def branches() -> list[dict[str, Any]]:
    store = _store()
    out = []
    for b in store.list_branches():
        info: dict[str, Any] = {**b, "is_forecast": b["id"].startswith("forecast--")}
        if info["is_forecast"]:
            doc = store.get(f"ForecastRun/{b['id']}", b["name"])
            if doc:
                info["run"] = {k: doc.get(k) for k in ("session_number", "start_day", "end_day", "created_at",
                                                       "status", "mock_llm", "base_commit", "summary")}
        live = next((r for r in registry.all() if to_branch_id(r.branch) == b["id"] and _same_campaign(r, store)), None)
        if live:
            info["live"] = {"id": live.id, "status": live.status}
        out.append(info)
    return out


class MergeBody(BaseModel):
    target: str = MAIN
    delete_after: bool = False


def _not_while_running(name: str, what: str) -> None:
    """Refuse to touch a forecast branch that is still being written (here or by another process)."""
    run = registry.active_on_branch(to_branch_id(name))
    if run:
        where = "in another process" if run.running_elsewhere else "here"
        raise HTTPException(409, f"Can't {what} {name}: its forecast is still running {where} "
                                 f"(run {run.id}); wait for it to finish")


_CLOSING: set[tuple[str, str]] = set()  # (database, branch) being merged, cherry-picked or discarded now
_CLOSING_LOCK = threading.Lock()


@contextmanager
def _closing(store, name: str, what: str):
    """One merge, cherry-pick or discard of a forecast at a time, and plain words when it's already gone (a phone
    that lost the reply to a long merge offered the buttons again, and the next press said "Unknown branch")."""
    key = (store.db, to_branch_id(name))
    with _CLOSING_LOCK:
        if key in _CLOSING:
            raise HTTPException(409, "This forecast is being merged into canon already: wait a moment and reload")
        _CLOSING.add(key)
    try:
        if store.head(name) is None:
            raise GraphStoreError("Unknown branch")
    except GraphStoreError:
        with _CLOSING_LOCK:
            _CLOSING.discard(key)
        shown = to_display(to_branch_id(name))
        done = any(shown in (c.get("message") or "") and (c.get("message") or "").startswith(("[merge]", "[cherry-pick]"))
                   for c in store.log(MAIN, 300))
        raise HTTPException(410, "This forecast was already merged into canon" if done
                            else f"This forecast is gone: it was merged or discarded, so there is nothing to {what}")
    try:
        yield
    finally:
        with _CLOSING_LOCK:
            _CLOSING.discard(key)


@router.post("/branches/{name:path}/merge")
def merge(name: str, body: MergeBody | None = None) -> dict[str, Any]:
    body = body or MergeBody()
    _not_while_running(name, "merge")
    store = _store()
    with _closing(store, name, "merge"):
        return _merge(store, name, body)


def _merge(store, name: str, body: MergeBody) -> dict[str, Any]:
    try:
        run = load_run(WorldView(store.all_documents(name)), name)
        res = store.merge(name, body.target, base_commit=(run or {}).get("base_commit"))
        if body.target == MAIN:
            from graph.clock import after_session
            res["today"] = after_session(store, run)
            _sync_added()  # towns the forecast destroyed leave the parchment map
        if body.delete_after:
            store.delete_branch(name)
        return {"merged": name, "into": body.target, **res}
    except Exception as e:  # noqa: BLE001
        raise _err(e) from e


class CherryPickBody(BaseModel):
    event_ids: list[str] = Field(min_length=1)
    target: str = MAIN
    discard_rest: bool = False  # the forecast is done: what wasn't ticked goes with the branch


@router.post("/branches/{name:path}/cherry-pick")
def cherry_pick(name: str, body: CherryPickBody) -> dict[str, Any]:
    _not_while_running(name, "cherry-pick from")
    store = _store()
    with _closing(store, name, "merge"):
        return _cherry_pick(store, name, body)


def _cherry_pick(store, name: str, body: CherryPickBody) -> dict[str, Any]:
    try:
        run = load_run(WorldView(store.all_documents(name)), name)
        res = store.cherry_pick(name, body.event_ids, body.target)
        if body.target == MAIN:
            from graph.clock import after_session
            res["today"] = after_session(store, run)
            _sync_added()
        if body.discard_rest:
            store.delete_branch(name)
        return {**res, "discarded": body.discard_rest}
    except Exception as e:  # noqa: BLE001
        raise _err(e) from e


@router.delete("/branches/{name:path}")
def discard(name: str) -> dict[str, Any]:
    _not_while_running(name, "discard")
    store = _store()
    with _closing(store, name, "discard"):
        try:
            store.delete_branch(name)
        except (GraphStoreError, Exception) as e:  # noqa: BLE001
            raise _err(e) from e
    return {"deleted": name}


@router.post("/branches/{name:path}/rerun")
def rerun(name: str) -> dict[str, Any]:
    """Discard a forecast branch and run a fresh forecast with the same inputs."""
    _not_while_running(name, "re-run")
    store = _store()
    run = load_run(WorldView(store.all_documents(name)), name)
    live = next((r for r in registry.all() if to_branch_id(r.branch) == to_branch_id(name) and _same_campaign(r, store)),
                None)
    if run and run["report"].get("request"):
        req = ForecastRequest(**run["report"]["request"])
    elif live:
        req = ForecastRequest(**live.request)
    else:
        raise HTTPException(404, f"No forecast inputs recorded for {name}")
    # A fresh seed so the re-run explores a different future
    req.seed = (req.seed if req.seed is not None else req.session_number) + int(os.urandom(2).hex(), 16)
    try:
        store.delete_branch(name)
    except Exception:  # noqa: BLE001
        pass
    new = start_forecast(req)
    return {"run_id": new.id, "branch": new.branch, "discarded": name}


@router.get("/branches/{name:path}/log")
def branch_log(name: str, limit: int = 100) -> list[dict[str, Any]]:
    try:
        return _store().log(name, limit)
    except Exception as e:  # noqa: BLE001
        raise _err(e) from e


class UndoEditBody(BaseModel):
    commit: str
    branch: str = MAIN


@router.post("/world/undo-edit")
def world_undo_edit(body: UndoEditBody) -> dict[str, Any]:
    """Take back one of the DM's edits (a ``[dm] Edited …`` save) with a new save, leaving later changes alone."""
    from graph.store import GraphStoreError
    store = _store()
    at = next((c for c in store.log(body.branch, 300) if c["commit"] == body.commit), None)
    if not at or not at["message"].startswith("[dm] Edited "):
        raise HTTPException(404, "That isn't one of your edits")
    try:
        out = store.revert(body.commit, body.branch, message=f"[dm] Undid: {at['message'][5:][:150]}")
    except GraphStoreError as e:
        raise HTTPException(409, str(e)) from e
    if body.branch == MAIN:
        _sync_added()
    return {"undone": at["message"], **out}


class UndoBody(BaseModel):
    commit: str
    dry_run: bool = True  # first say what would change


@router.post("/canon/undo")
def canon_undo(body: UndoBody) -> dict[str, Any]:
    """Put canon back as it was after ``commit``, as one new commit (so the undo can be undone). With dry_run, only
    list what would change back: the documents changed since, by name."""
    store = _store()
    log = store.log(MAIN, 500)
    at = next((c for c in log if c["commit"] == body.commit), None)
    if not at:
        raise HTTPException(404, "That save isn't in canon's history")
    if any(r.status in ("queued", "running") and _same_campaign(r, store) for r in registry.all()):
        raise HTTPException(409, "A forecast is running; undo canon once it has finished")
    later = [c for c in log[: log.index(at)]]
    try:
        patch = store.native_diff(body.commit, MAIN)
    except Exception as e:  # noqa: BLE001
        raise _err(e) from e
    ids = [p.get("@id") for p in patch if isinstance(p, dict) and p.get("@id")]
    now = store.all_documents(MAIN)
    names = {d["@id"]: d.get("name") or d.get("title") or d["@id"] for d in now}
    cards = {d["@id"] for d in now if not d["@type"].endswith("Edge")}  # things with a card to open
    then = {d["@id"]: d.get("name") or d.get("title") or d["@id"] for d in store.all_documents(MAIN, commit=body.commit)}
    changed = sorted({names.get(i) or then.get(i) or i for i in ids})
    out = {"commit": body.commit, "message": at["message"], "undoes": [c["message"] for c in later],
           "documents": len(ids), "names": changed[:40],
           "docs": sorted(({"id": i, "name": names[i]} for i in set(ids) if i in cards), key=lambda r: r["name"])[:40]}
    if body.dry_run:
        return out
    if not ids:
        return {**out, "restored": False}
    res = store.restore(body.commit, MAIN, message=f"[dm] Undo to: {at['message'][:120]}")
    _sync_added()
    return {**out, **res}


# =========================================================================== diff / briefing
@router.get("/diff")
def diff(base: str = MAIN, compare: str = Query(...)) -> dict[str, Any]:
    try:
        return build_briefing(_store(), base, compare)
    except Exception as e:  # noqa: BLE001
        raise _err(e) from e


@router.get("/diff/raw")
def raw_diff(base: str = MAIN, compare: str = Query(...)) -> list[dict[str, Any]]:
    """TerminusDB's native document patch between two branches."""
    try:
        return _store().native_diff(base, compare)
    except Exception as e:  # noqa: BLE001
        raise _err(e) from e


# =========================================================================== world / time travel
@router.get("/world/snapshot")
def snapshot(branch: str = MAIN, day: int | None = None, commit: str | None = None) -> dict[str, Any]:
    """What was true on ``day`` (valid time) on ``branch``, optionally as recorded at ``commit`` (transaction time)."""
    try:
        w = WorldView.load(_store(), branch, day=day, commit=commit)
    except Exception as e:  # noqa: BLE001
        raise _err(e) from e
    snap = w.snapshot()
    snap["names"] = {i: d.get("name", i) for i, d in w.all.items() if d.get("name")}
    snap["max_day"] = w.max_day()
    snap["branch"] = branch
    snap["commit"] = commit
    return snap


@router.get("/world/agent/{agent_id:path}")
def agent_view(agent_id: str, branch: str = MAIN, day: int | None = None) -> dict[str, Any]:
    """The exact epistemic slice an agent's prompt would receive."""
    w = WorldView.load(_store(), branch, day=day)
    if agent_id not in w.docs:
        raise HTTPException(404, f"{agent_id} not active on {branch} at day {day}")
    return w.agent_context(agent_id)


@router.get("/world/names")
def world_names(types: str, branch: str = MAIN, day: int | None = None) -> list[dict[str, Any]]:
    """Everything of some types active on ``day`` (comma-separated), by name: the choices for an edit form."""
    docs = _store().all_documents(branch)
    w = WorldView(docs, day if day is not None else WorldView(docs).today())
    return sorted(({"id": d["@id"], "name": d.get("name") or d["@id"], "type": d["@type"],
                    "kind": d.get("location_type") or d.get("role") or d.get("challenge") and f"CR {d['challenge']}"
                    or d.get("item_type"),
                    "at": w.name(d["location"]) if d.get("location") else None}  # where someone or something is
                   for d in w.of_type(*types.split(","))),
                  key=lambda d: d["name"].lower())


class CalendarToday(BaseModel):
    day: int  # this engine day...
    month: int | None = None  # ...is ``date`` of this month (index)
    festival: str | None = None  # ...or of this festival
    date: int = 1
    year: int | None = None


class CalendarBody(BaseModel):
    calendar: dict[str, Any]
    today: CalendarToday | None = None  # where the calendar stands: moves ``year_start_day`` and ``year``


def _calendar_out(cal) -> dict[str, Any]:
    from graph import calendar as calmod
    docs = _store().all_documents(MAIN)
    today = WorldView(docs).today()
    return {"calendar": cal.model_dump() if cal else None, "preset": calmod.PRESET.model_dump(),
            "length": cal.length() if cal else None, "today": today,
            "date": calmod.date_of(cal, today) if cal else None}


@router.get("/world/calendar")
def world_calendar() -> dict[str, Any]:
    """The world's calendar (None: plain day numbers), a preset to start one from, and canon's last day as a date."""
    from graph import calendar as calmod
    return _calendar_out(calmod.load(_store()))


@router.put("/world/calendar")
def set_world_calendar(body: CalendarBody) -> dict[str, Any]:
    """Save the world's calendar; with ``today``, set which date an engine day is (one ``[dm] Calendar`` commit)."""
    from graph import calendar as calmod
    try:
        cal = calmod.Calendar.model_validate(body.calendar)
        if body.today:
            t = body.today
            cal = calmod.anchor(cal, t.day, month=t.month, festival=t.festival, date=t.date, year=t.year)
    except ValueError as e:  # pydantic's ValidationError is one
        raise _err(e)
    day = body.today.day if body.today else WorldView(_store().all_documents(MAIN)).today()
    # the date the DM gave is today's: the clock moves with it
    calmod.save(_store(), cal, f"[dm] Calendar: day {day} is {calmod.date_of(cal, day)['text']}",
                today=day if body.today else None)
    return _calendar_out(cal)


@router.delete("/world/calendar")
def remove_world_calendar() -> dict[str, Any]:
    from graph import calendar as calmod
    calmod.remove(_store())
    return _calendar_out(None)


class TodayBody(BaseModel):
    day: int


@router.put("/world/today")
def set_world_today(body: TodayBody) -> dict[str, Any]:
    """Today on canon is ``day``: the party's day, where the atlas opens and the DM's writes are dated. Canon may hold
    later facts (a forecast's events still to come)."""
    from graph import calendar as calmod
    from graph.clock import set_today
    cal = calmod.load(_store())
    set_today(_store(), body.day, f"[dm] Today is day {body.day}" + (f", {calmod.date_of(cal, body.day)['text']}" if cal else ""))
    return {"today": body.day}


@router.get("/world/codex")
def world_codex(kind: str = "people", branch: str = MAIN, day: int | None = None) -> dict[str, Any]:
    """Everything of a kind (people, factions, places, things) as rows for the codex: where, whose, what drives them,
    who knows of them. DM view."""
    from graph.codex import codex
    docs = _store().all_documents(branch)
    w = WorldView(docs, day if day is not None else WorldView(docs).today())
    try:
        return {"day": w.day, "rows": codex(w, kind)}
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/atlas/search")
def atlas_search(q: str, branch: str = MAIN, day: int | None = None, limit: int = 12,
                 view: str = "dm") -> list[dict[str, Any]]:
    """Places, provinces, realms, people, creatures and things whose name (or another name) matches ``q``, best first,
    with where they are, for the atlas's search box. ``view=party``: only places the party knows."""
    from atlas.search import search
    docs = _store().all_documents(branch)
    w = WorldView(docs, day if day is not None else WorldView(docs).today())
    return search(w, q, limit=max(1, min(limit, 40)), view="party" if view == "party" else "dm")


class EditBody(BaseModel):
    changes: dict[str, Any]
    branch: str = MAIN
    day: int | None = None


class AddBody(BaseModel):
    type: str = "Location"
    fields: dict[str, Any]
    branch: str = MAIN
    day: int | None = None
    locals_know: bool = False  # the people and factions of the place it's in (and a person's faction) know of it
    motive: dict[str, Any] | None = None  # a new person's or faction's first {kind, target, text, priority}
    members: list[str] = Field(default_factory=list)  # a new faction: people who join it


@router.post("/world/add")
def add_doc(body: AddBody) -> dict[str, Any]:
    """The DM adds something to the world from ``day``: a district, a tavern, a hideout inside a town (``parent``),
    or a place at its own spot (``lon``/``lat``: its province is found from the map when not given)."""
    from graph.edit import add
    fields = dict(body.fields)
    if body.type == "Location" and fields.get("lon") is not None and fields.get("lat") is not None \
            and not fields.get("parent") and not fields.get("province"):
        from atlas.local import spot
        try:
            prov = spot(_store(), float(fields["lon"]), float(fields["lat"]), body.branch, body.day)["province"]
        except (ValueError, TypeError):
            prov = None
        if prov:
            fields["province"] = prov["id"]
    try:
        out = add(_store(), body.type, fields, body.branch, body.day, locals_know=body.locals_know, motive=body.motive,
                  members=body.members)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if body.type == "Location" and body.branch == MAIN:
        _sync_added()
    return out


class FoundBody(BaseModel):
    place: dict[str, Any]
    ruler: dict[str, Any] | None = None
    places: list[dict[str, Any]] = Field(default_factory=list)
    people: list[dict[str, Any]] = Field(default_factory=list)
    creatures: list[dict[str, Any]] = Field(default_factory=list)
    move: list[str] = Field(default_factory=list)
    locals_know: bool = True
    party: str | None = Field(default=None, pattern="^(visited|heard)$")
    branch: str = MAIN
    day: int | None = None


class ShopBody(BaseModel):
    place: str
    kind: str
    index: int = 0
    locals_know: bool = True
    branch: str = MAIN
    day: int | None = None


@router.get("/world/shops")
def world_shops(place: str, branch: str = MAIN, day: int | None = None) -> dict[str, Any]:
    """A settlement's shops, generated (atlas.shops): how many of each kind, the first few with keeper and stock."""
    from atlas.shops import for_place
    try:
        return for_place(_store(), place, branch, day)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/world/shops")
def world_shop_real(body: ShopBody) -> dict[str, Any]:
    """Make one shop of the sheet real: a shop in the town, its keeper, workers and stock (one save)."""
    from atlas.shops import real
    try:
        return real(_store(), body.place, body.kind, body.index, body.branch, body.day, body.locals_know)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


class SellBody(BaseModel):
    place: str
    gp: int = Field(gt=0)
    what: str = ""
    branch: str = MAIN
    day: int | None = None
    magic: bool = False          # magic items: refused where the holder shuns magic...
    black_market: bool = False   # ...unless sold on the black market (secret, may be found out)


@router.post("/world/sell")
def world_sell(body: SellBody) -> dict[str, Any]:
    """The party sells loot in a settlement (simulation.economy.sell): refused past what the town can pay."""
    from simulation.economy import sell
    try:
        return sell(_store(), body.place, body.gp, body.what, body.branch, body.day, body.magic, body.black_market)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/world/found")
def world_found(body: FoundBody) -> dict[str, Any]:
    """Found a town, village or castle with all its details (the Atlas's wizard): one save."""
    from atlas.local import spot
    from graph.found import found
    spec = body.model_dump(exclude={"branch", "day"})
    place = spec["place"]
    if place.get("lon") is not None and not place.get("parent") and not place.get("province"):
        prov = spot(_store(), float(place["lon"]), float(place["lat"]), body.branch, body.day).get("province")
        if prov:
            place["province"] = prov["id"]
    try:
        out = found(_store(), spec, body.branch, body.day)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if body.branch == MAIN:
        _sync_added()
    if body.party:
        from atlas.party_map import refresh_if_shown
        refresh_if_shown(_store(), body.branch, out["day"])
    return out



class DungeonSpec(BaseModel):
    lon: float
    lat: float
    kind: str = "lair"
    name: str | None = Field(default=None, max_length=80)
    levels: int = Field(default=2, ge=1, le=4)
    rooms: int = Field(default=7, ge=3, le=15)
    party_level: int | None = Field(default=None, ge=1, le=20)
    party_size: int | None = Field(default=None, ge=1, le=8)
    denizens: list[str] = Field(default_factory=list, max_length=12)
    boss: str | None = Field(default=None, max_length=80)
    lair_of: str | None = None          # a Monster of the world who rules here
    story: str | None = Field(default=None, max_length=2000)
    seed: str | None = Field(default=None, max_length=80)
    town: str | None = Field(default=None, max_length=80)
    locals_know: bool = True
    party: str | None = None            # "visited" | "heard"
    style: str | None = Field(default=None, max_length=40)    # a flavour (dungeon.flavours.STYLES)
    maker: str | None = Field(default=None, max_length=40)    # who made it (MAKERS)
    age: str | None = Field(default=None, max_length=40)      # how old (AGES)
    makers_name: str | None = Field(default=None, max_length=80)
    biome: int | None = Field(default=None, ge=0, le=20)      # the spot's biome (a dragon's colour)
    to_vtt: bool = True                 # draw its levels for the VTT straight away
    branch: str = MAIN
    day: int | None = None


@router.get("/dungeons/suggest")
def dungeon_suggest(lon: float, lat: float, branch: str = MAIN, day: int | None = None) -> dict[str, Any]:
    """What the dungeon wizard offers at a spot: kinds that suit it (with names, hooks, denizens), the party, and
    creatures of the world nearby that could rule it."""
    from dungeon.service import suggest
    try:
        return suggest(_store(), lon, lat, branch, day)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/dungeons/plan")
def dungeon_plan(body: DungeonSpec) -> dict[str, Any]:
    """Preview: the whole dungeon the wizard's choices make (nothing is saved)."""
    from dungeon.service import party_of, plan
    from graph.world import WorldView
    from srd.homebrew import overlay_entries
    w = WorldView(_store().all_documents(body.branch))
    try:
        return plan(body.model_dump(), party_of(w), overlay_entries(_store()))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/dungeons")
def dungeon_save(body: DungeonSpec) -> dict[str, Any]:
    """Make the dungeon in the world (one ``[dm] Founded`` commit) and, with ``to_vtt``, draw its levels for the VTT
    in the background (the job tray shows it)."""
    from dungeon.service import save
    try:
        out = save(_store(), body.model_dump(), body.branch, body.day)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if body.branch == MAIN:
        _sync_added()
    if body.to_vtt:
        out["job"] = _dungeon_maps_job(out["id"], out["name"], body.branch)
    return out


class DungeonsPlace(BaseModel):
    count: str = Field(default="some", pattern="^(few|some|many|[0-9]{1,2})$")
    legendary: int = Field(default=1, ge=0, le=3)
    band: str | None = Field(default=None, pattern="^[0-9]{1,2}-[0-9]{1,2}$")  # party levels; None = the party's
    lost: str | None = Field(default=None, max_length=80)                     # the lost civilisation's name
    seed: str | None = Field(default=None, max_length=80)                     # the preview's, so saving makes it
    preview: bool = True
    branch: str = MAIN


@router.post("/dungeons/across")
def dungeons_across(body: DungeonsPlace) -> dict[str, Any]:
    """Dungeons across the whole world (*Add dungeons to this world*): ``preview`` lists what would be made; else they
    are made in one ``[dm] Placed`` commit (undo it from History)."""
    from dungeon.placing import place
    from srd import catalogue
    from srd.homebrew import overlay_entries
    st = _store()
    if not body.preview:
        return _dungeons_across_job(st, body)
    with catalogue.homebrew(overlay_entries(st)):
        try:
            out = place(st, count=body.count, legendary=body.legendary, band=body.band, lost=body.lost,
                        seed=body.seed, branch=body.branch, preview=True)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
    w = None
    names = {}
    if out["dungeons"]:
        from graph.world import WorldView
        w = WorldView(st.all_documents(body.branch))
        names = {d["province"]: w.name(d["province"]) for d in out["dungeons"]}
    from dungeon.flavours import AGES, STYLES
    from dungeon.kinds import KINDS
    out["dungeons"] = [{"name": d["name"], "kind": KINDS[d["kind"]]["label"], "flavour": STYLES[d["style"]]["label"],
                        "maker": d["maker"], "age": AGES[d["age"]]["label"], "legendary": d["legendary"],
                        "province": names.get(d["province"]), "town": d["town"], "lon": d["lon"], "lat": d["lat"],
                        "party_level": d["party_level"]} for d in out["dungeons"]]
    return out


def _dungeons_across_job(st, body: DungeonsPlace) -> dict[str, Any]:
    """Making many dungeons takes minutes (longer than a proxy waits), so it runs in the job tray; one at a time per
    world, so a second press can't make a second set."""
    import auth
    import jobs
    from dungeon.placing import place
    from srd import catalogue
    from srd.homebrew import overlay_entries
    busy = [j for j in jobs.for_user() if j["kind"] == "dungeons" and j["status"] == "running"
            and j["campaign"] == jobs._campaign()]
    if busy:
        raise HTTPException(409, "Dungeons are already being placed in this world: see the job tray")
    job = jobs.track("dungeons", "Dungeons across the world", branch=body.branch, give_up_s=3600)

    def work() -> None:
        try:
            jobs.update(job, {"message": "Making the dungeons…"})
            with catalogue.homebrew(overlay_entries(st)):
                out = place(st, count=body.count, legendary=body.legendary, band=body.band, lost=body.lost,
                            seed=body.seed, branch=body.branch, preview=False)
            if body.branch == MAIN:
                _sync_added()
            jobs.update(job, {"status": "done", "message": f"Made {len(out['made'])} dungeons (History can undo them)"})
        except Exception as e:  # noqa: BLE001 - shown in the tray
            jobs.update(job, {"status": "failed", "error": str(e)})
    auth.spawn(work, f"dungeons-{job['id']}")
    return {"job": job["id"], "lost": body.lost or "", "band": body.band or "", "seed": body.seed or "",
            "dungeons": [], "made": []}


def _dungeon_maps_job(place_id: str, name: str, branch: str, push: int | None = None) -> str | None:
    import auth
    import jobs
    from vtt_link import client
    if not client.configured():
        return None
    job = jobs.track("dungeon", f"Maps of {name}", place=place_id, branch=branch)
    store = _store()

    def work() -> None:
        from dungeon.service import to_vtt
        try:
            to_vtt(store, place_id, branch, push,
                   progress=lambda f, msg: jobs.update(job, {"progress": f, "message": msg}))
            jobs.update(job, {"status": "done", "message": "On the VTT: denizens hidden on each level"})
        except Exception as e:  # noqa: BLE001 - shown in the tray
            jobs.update(job, {"status": "failed", "error": str(e)})
    auth.spawn(work, f"dungeon-{job['id']}")
    return job["id"]


@router.get("/dungeons/{uid}")
def dungeon_get(uid: str, branch: str = MAIN) -> dict[str, Any]:
    """A dungeon's plan: levels, rooms with their keys, and the VTT maps made of it."""
    from dungeon.service import load
    try:
        return load(_store(), f"Location/{uid}", branch)
    except (KeyError, ValueError) as e:
        raise HTTPException(404, "No plan for that dungeon") from e


class DungeonTable(BaseModel):
    level: int = Field(default=0, ge=0, le=3)
    redraw: bool = False
    branch: str = MAIN


@router.post("/dungeons/{uid}/table")
def dungeon_table(uid: str, body: DungeonTable) -> dict[str, Any]:
    """Put a level on the table (fog hides it until the DM reveals it); ``redraw`` (or no maps yet) draws them first,
    in the background."""
    from dungeon.service import load, table_level
    from vtt_link.client import VTTError
    try:
        p = load(_store(), f"Location/{uid}", body.branch)
    except (KeyError, ValueError) as e:
        raise HTTPException(404, "No plan for that dungeon") from e
    if body.redraw or not p.get("maps"):
        return {"job": _dungeon_maps_job(p["id"], p["name"], body.branch, body.level)}
    try:
        return table_level(_store(), p["id"], body.level, body.branch)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    except VTTError as e:
        raise HTTPException(502, str(e)) from e

def _sync_added() -> None:
    """The DM's own towns, villages and castles onto the parchment map, and the import's towns canon ended off it
    (atlas.added)."""
    from atlas import added
    try:
        added.sync(_store())
    except Exception:  # noqa: BLE001 - the place is saved; only the drawing waits
        log.warning("Couldn't update the added places' drawing", exc_info=True)


@router.post("/world/edit/{doc_id:path}")
def edit_doc(doc_id: str, body: EditBody) -> dict[str, Any]:
    """The DM's edit of anything in the world (fields in place; a new holder from ``day``)."""
    from atlas.party_map import refresh_if_shown
    from graph.edit import edit
    try:
        out = edit(_store(), doc_id, body.changes, body.branch, body.day)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if {"name", "controller"} & set(out["changed"]):  # the players' map letters names and colours realms
        refresh_if_shown(_store(), body.branch, out["day"])
    if doc_id.startswith("Location/") and body.branch == MAIN \
            and {"name", "lon", "lat", "location_type", "parent", "tags"} & set(out["changed"]):
        _sync_added()
    return out


class TieBody(BaseModel):
    a: str  # who feels
    b: str  # about whom
    trust: int = Field(default=0, ge=-100, le=100)
    label: str = ""
    both: bool = False  # and the other way round
    end: bool = False   # no tie any more
    branch: str = MAIN
    day: int | None = None


@router.post("/world/tie")
def world_tie(body: TieBody) -> dict[str, Any]:
    """How one person or faction feels about another from ``day`` (a RelationshipEdge), or the tie ended."""
    from graph.ties import end_tie, set_tie
    try:
        if body.end:
            return end_tie(_store(), body.a, body.b, body.branch, body.day, both=body.both)
        return set_tie(_store(), body.a, body.b, body.trust, body.label, body.branch, body.day, both=body.both)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


class KnowsBody(BaseModel):
    agent: str
    fact: str
    kind: str | None = Field(default="KNOWS", pattern="^(KNOWS|BELIEVES)$")  # None: forgets it
    branch: str = MAIN
    day: int | None = None


@router.post("/world/knows")
def world_knows(body: KnowsBody) -> dict[str, Any]:
    """A person or faction knows (or believes in) something from ``day``, or forgets it: what agents reason over."""
    from graph.ties import set_knows
    try:
        return set_knows(_store(), body.agent, body.fact, body.kind, body.branch, body.day)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


class DesireBody(BaseModel):
    agent: str
    kind: str = Field(default="WANTS", pattern="^(WANTS|NEEDS|FEARS)$")
    target: str | None = None    # someone or something in the world
    text: str | None = None      # or in words
    priority: float | None = None
    replace: str | None = None   # the desire this one takes the place of
    end: str | None = None       # a desire to end instead
    branch: str = MAIN
    day: int | None = None


@router.post("/world/desire")
def world_desire(body: DesireBody) -> dict[str, Any]:
    """A person or faction wants, needs or fears something from ``day`` (a DesireEdge), or no longer does."""
    from graph.motives import end_desire, set_desire
    try:
        if body.end:
            return end_desire(_store(), body.end, body.branch, body.day)
        return set_desire(_store(), body.agent, body.kind, body.target, body.text, body.priority, body.branch,
                          body.day, replace=body.replace)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


class GoalBody(BaseModel):
    owner: str
    goal: str | None = None      # change this one; none: a new goal
    name: str = ""
    target: str | None = None
    segments: int = 6
    progress: int = 0
    every: int = 3
    priority: float | None = None
    description: str | None = None
    end: str | None = Field(default=None, pattern="^(achieved|failed|abandoned)$")  # end ``goal`` so
    branch: str = MAIN
    day: int | None = None


@router.post("/world/goal")
def world_goal(body: GoalBody) -> dict[str, Any]:
    """A new goal with a progress clock for a person or faction, a change to one, or one ended."""
    from graph.motives import end_goal, set_goal
    try:
        if body.end:
            if not body.goal:
                raise ValueError("Which goal ends?")
            return end_goal(_store(), body.goal, body.end, body.branch, body.day)
        return set_goal(_store(), body.owner, body.name, body.target, body.segments, body.progress, body.every,
                        body.priority, body.description, body.branch, body.day, goal=body.goal)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


class CountdownBody(BaseModel):
    countdown: str | None = None  # change this one; none: a new countdown
    name: str = ""
    due_day: int | None = None
    description: str | None = None
    actors: list[str] = Field(default_factory=list)
    location: str | None = None
    visibility: str = "public"
    known_by: list[str] = Field(default_factory=list)
    settle: str | None = Field(default=None, pattern="^(happened|failed|called_off)$")  # settle ``countdown`` so
    outcome: str | None = None
    branch: str = MAIN
    day: int | None = None


@router.get("/world/countdowns")
def world_countdowns(branch: str = MAIN, day: int | None = None) -> dict[str, Any]:
    """Things set for a coming day, open on ``day`` (today), soonest first, and the last ones settled."""
    from graph.countdowns import listing
    return listing(_store(), branch, day)


@router.post("/world/countdowns")
def world_countdown(body: CountdownBody) -> dict[str, Any]:
    """A new countdown, a change to one, or one settled (happened, failed, called off)."""
    from graph.countdowns import set_countdown, settle
    try:
        if body.settle:
            if not body.countdown:
                raise ValueError("Which countdown is settled?")
            return settle(_store(), body.countdown, body.settle, body.outcome, body.branch, body.day)
        if body.due_day is None:
            raise ValueError("A countdown needs its day")
        return set_countdown(_store(), body.name, body.due_day, body.description, body.actors, body.location,
                             body.visibility, body.known_by, body.branch, body.day, countdown=body.countdown)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


class MarchBody(BaseModel):
    id: str               # a company or a person
    to: str               # a Location
    branch: str = MAIN
    day: int | None = None
    pace: str | None = None  # army | foot | horse (default: by the company's kind)


@router.post("/world/march")
def world_march(body: MarchBody) -> dict[str, Any]:
    """Send a company (with its people) or a person to a place from ``day``: along the roads at its pace, arriving
    days later; a march under way turns about from where it has got to."""
    from graph.companies import march
    try:
        return march(_store(), body.id, body.to, body.branch, body.day, body.pace)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


class EndBody(BaseModel):
    id: str
    how: str                     # died, left, disbanded, destroyed... (graph.ending.ENDINGS)
    note: str | None = None
    record: bool = True          # as an event on the day
    branch: str = MAIN
    day: int | None = None


@router.post("/world/end")
def world_end(body: EndBody) -> dict[str, Any]:
    """End something from ``day``: a death, a departure, a faction disbanded, a place destroyed, a thing lost."""
    from graph.ending import end_doc
    try:
        out = end_doc(_store(), body.id, body.how, body.branch, body.day, body.note, body.record)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if body.id.startswith("Location/") and body.branch == MAIN:
        _sync_added()
    return out


# =========================================================================== atlas
ATLAS_FILES = {"land.geojson", "biomes.geojson", "provinces.geojson", "rivers.geojson", "roads.geojson",
               "burgs.geojson", "waters.geojson", "villages.geojson", "tiles.pmtiles"}
OUTER_FILES = {"labels.geojson", "tiles.pmtiles", "detail.pmtiles"}  # detail: the world's blocks (#132)


@router.get("/atlas")
def atlas(branch: str = MAIN, day: int | None = None, compare: str | None = None,
          view: str = "dm") -> dict[str, Any]:
    """Live map state: province controllers, places, events and rumors on ``day`` of ``branch``.
    ``view=party`` shows only what the party knows (fog of war)."""
    if view not in ("dm", "party"):
        raise HTTPException(400, "view must be dm or party")
    try:
        return atlas_state(_store(), branch, day, compare, view)
    except Exception as e:  # noqa: BLE001
        raise _err(e) from e


@router.get("/atlas/place/{doc_id:path}")
def atlas_place(doc_id: str, branch: str = MAIN, day: int | None = None, view: str = "dm") -> dict[str, Any]:
    out = place_detail(_store(), doc_id, branch, day, "party" if view == "party" else "dm")
    if not out:
        raise HTTPException(404, "The party doesn't know this place" if view == "party" else f"{doc_id} not found on {branch}")
    return out


@router.get("/travel")
def travel_between(a: str, b: str, branch: str = MAIN, day: int | None = None) -> dict[str, Any]:
    """Route and travel days between two things (places, people, factions): on foot, horseback, an army, news."""
    from atlas.travel import for_world
    docs = _store().all_documents(branch)
    w = WorldView(docs, day if day is not None else WorldView(docs).today())
    r = for_world(w).between(a, b)
    if not r:
        raise HTTPException(404, "One of those has no position on the map")
    return {"from": w.name(a), "to": w.name(b), **r.summary()}


@router.get("/atlas/spot")
def atlas_spot(lon: float, lat: float, branch: str = MAIN, day: int | None = None) -> dict[str, Any]:
    """Where a place dropped at this spot would be: province, town, district, the building under it (from the town's
    plan on the globe) and the places it could be inside, innermost first."""
    from atlas.local import spot
    try:
        return spot(_store(), lon, lat, branch, day)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


@router.get("/atlas/local-brief")
def atlas_local_brief(lon: float, lat: float, branch: str = MAIN, day: int | None = None) -> dict[str, Any]:
    """What is at a spot on the globe: biome, province and holder, nearest town, road/river/coast, creatures, events."""
    from atlas.local import brief
    try:
        return brief(_store(), lon, lat, branch, day)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


class LocalMapBody(BaseModel):
    lon: float
    lat: float
    branch: str = MAIN
    day: int | None = None
    name: str | None = None
    description: str | None = None
    style: str = ""
    animate: bool = False
    # "auto": rendered from the town's plan when the spot is in a town whose plan is on the globe (and the VTT has a
    # battle-map worker), else painted from the description; "plan" / "paint" force one
    renderer: str = Field(default="auto", pattern="^(auto|plan|paint)$")
    condition: str | None = Field(default=None, pattern="^(pristine|kept|worn|overgrown)$")  # None: from descriptions


class LocalPlanBody(BaseModel):
    lon: float
    lat: float
    branch: str = MAIN
    day: int | None = None
    push: bool = True


@router.post("/atlas/local-plan")
def atlas_local_plan(body: LocalPlanBody) -> dict[str, Any]:
    """Save the plan of the town or village under a spot (Watabou's generators) to the VTT library, and the table;
    poll /vtt/jobs/{job}/collect to link it to the place."""
    from atlas.local import plan_here
    from vtt_link import client
    try:
        r = plan_here(_store(), body.lon, body.lat, branch=body.branch, day=body.day, push=body.push)
        _track_vtt("town-plan", f"Plan of {r['name']}", r["place"], body.branch, r["job"])
        return r
    except client.VTTError as e:
        raise HTTPException(502, str(e)) from e
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


@router.get("/atlas/village-plan")
def atlas_village_plan(name: str, kind: str, lon: float, lat: float) -> dict[str, Any]:
    """The plan link of a village dot on the globe (the same one its saved plan will have)."""
    from atlas import townplan
    from atlas.local import _atlas_dir
    from atlas.service import plan_slug
    w = WorldView(_store().all_documents(MAIN))
    slug = plan_slug(w) or ""
    plan = townplan.plan(townplan.village_doc(name, kind, lon, lat, slug), _atlas_dir(w), slug)
    if not plan:
        raise HTTPException(404, "No plan")
    return plan


@router.post("/atlas/local-map")
def atlas_local_map(body: LocalMapBody) -> dict[str, Any]:
    """Paint a battle map of a spot on the globe; poll /vtt/jobs/{job}/collect to link it where it belongs."""
    from atlas.local import paint_here, plan_renderable, render_here
    from vtt_link import client
    if not (-180 <= body.lon <= 180 and -90 <= body.lat <= 90):
        raise HTTPException(400, "lon/lat out of range")
    try:
        if body.renderer == "plan" or (body.renderer == "auto"
                                       and plan_renderable(_store(), body.lon, body.lat, body.branch)):
            r = render_here(_store(), body.lon, body.lat, branch=body.branch, day=body.day, name=body.name,
                            description=body.description, condition=body.condition)
            _track_vtt("paint", f"Battle map of {r['name']}", r["place"], body.branch, r["job"])
            return r
        r = paint_here(_store(), body.lon, body.lat, branch=body.branch, day=body.day, name=body.name,
                       description=body.description, style=body.style, animate=body.animate)
        _track_vtt("paint", f"Painting {r['name']}", r["place"], body.branch, r["job"])
        return {**r, "renderer": "paint"}
    except client.VTTError as e:
        raise HTTPException(502, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


class LocalMapsBody(BaseModel):
    lon: float
    lat: float
    branch: str = MAIN
    day: int | None = None
    area: str = Field(default="around", pattern="^(around|town)$")  # the tiles round the spot, or the town's plan
    radius: int = Field(default=1, ge=0, le=3)  # "around": 1 = 3 x 3 tiles
    description: str | None = None
    condition: str | None = Field(default=None, pattern="^(pristine|kept|worn|overgrown)$")
    redo: bool = False  # make tiles that already have a map again
    preview: bool = False  # only say what it would make


@router.post("/atlas/local-maps")
def atlas_local_maps(body: LocalMapsBody) -> dict[str, Any]:
    """Battle maps of a whole area (#160): the tiles round a spot or a town's whole plan, sent across the battle-map
    farm in waves (no two neighbours at once, so each paints up to the ones made before it), as one job in the tray.
    ``preview``: the tiles and waves, nothing started."""
    import jobs
    from atlas import batch
    from vtt_link import client
    if not (-180 <= body.lon <= 180 and -90 <= body.lat <= 90):
        raise HTTPException(400, "lon/lat out of range")
    try:
        p = batch.plan(_store(), body.lon, body.lat, area=body.area, radius=body.radius, branch=body.branch,
                       day=body.day, redo=body.redo)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    out = {"name": p["name"], "tiles": len(p["tiles"]), "waves": [len(w) for w in p["waves"]],
           "existing": p["existing"], "job": None}
    if body.preview or not p["tiles"]:
        return out
    try:
        if not client.battlemap_health().get("ok"):
            raise HTTPException(400, "The tabletop has no battle-map worker that can render")
    except client.VTTError as e:
        raise HTTPException(502, str(e)) from e
    b = batch.Batch(_store(), p, branch=body.branch, day=body.day, condition=body.condition,
                    description=body.description)
    what = f"all of {p['name']}" if p["name"] else f"{len(p['tiles'])} tiles round the spot"
    job = jobs.track("battlemaps", f"Battle maps of {what}", branch=body.branch, poll=b.poll,
                     give_up_s=batch.GIVE_UP_S, stoppable=True, on_start=lambda j: setattr(b, "job", j))
    return {**out, "job": job["id"]}


class PartyMarkBody(BaseModel):
    place: str
    state: str  # visited | heard | unknown
    branch: str = MAIN
    day: int | None = None


@router.post("/party/knowledge")
def party_knowledge(body: PartyMarkBody) -> dict[str, Any]:
    """Mark what the party knows of a place from a day: been there, heard of it, or (from now) unknown."""
    from atlas.party import mark
    from atlas.party_map import refresh_if_shown
    try:
        out = mark(_store(), body.place, body.state, branch=body.branch, day=body.day)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    # if the players are looking at the party's map, redraw it with what they now know
    out["table_refreshed"] = bool(out.get("changed")) and refresh_if_shown(_store(), body.branch, out["day"])
    return out


@router.get("/party/map.webp")
def party_map_image(branch: str = MAIN, day: int | None = None, style: str | None = None):
    """The party's overland map: the atlas as the party knows it, fogged, as an image."""
    from fastapi.responses import Response

    from atlas.party_map import NothingKnown, render
    try:
        data, _ = render(_store(), branch, day, style=style)
    except NothingKnown as e:
        raise HTTPException(404, str(e)) from e
    return Response(data, media_type="image/webp", headers={"Cache-Control": "no-store"})


class PartyMapBody(BaseModel):
    branch: str = MAIN
    day: int | None = None
    style: str | None = None  # "colour" or "ink"; default: the PARTY_MAP_STYLE setting


@router.post("/party/map-to-table")
def party_map_to_table(body: PartyMapBody) -> dict[str, Any]:
    """Put the party's overland map on the table (it redraws itself while it is there and the party learns more)."""
    from atlas.party_map import NothingKnown, to_table
    from vtt_link import client
    try:
        return to_table(_store(), body.branch, body.day, style=body.style)
    except NothingKnown as e:
        raise HTTPException(400, str(e)) from e
    except client.VTTError as e:
        raise HTTPException(502, str(e)) from e


@router.get("/atlas/files/{slug}/{name}")
def atlas_file(slug: str, name: str) -> FileResponse:
    """Static layers: GeoJSON, or PMTiles (served with HTTP range support for the pmtiles client)."""
    if name not in ATLAS_FILES or not slug.replace("-", "").isalnum():
        raise HTTPException(404, "Unknown atlas file")
    path = atlas_path(slug) / name
    if name == "villages.geojson" and not path.exists():
        from atlas.villages import ensure_villages
        ensure_villages(atlas_path(slug), slug)  # an atlas imported before villages (#72): made from its layers
    if not path.exists():
        raise HTTPException(404, "Not built")
    media = "application/geo+json" if name.endswith(".geojson") else "application/vnd.pmtiles"
    return FileResponse(path, media_type=media, headers={"Cache-Control": "public, max-age=300"})


@router.get("/atlas/files/{slug}/towns/{name}")
def atlas_town_file(slug: str, name: str) -> FileResponse:
    """A town's saved plan at true scale (atlas.townmap)."""
    from atlas.townmap import town_dir
    if not slug.replace("-", "").isalnum() or not name.endswith(".geojson") or \
            not name.removesuffix(".geojson").replace("-", "").isalnum():
        raise HTTPException(404, "Unknown town plan")
    path = town_dir(atlas_path(slug)) / name
    if not path.exists():
        raise HTTPException(404, "No plan on the globe for that town")
    return FileResponse(path, media_type="application/geo+json", headers={"Cache-Control": "public, max-age=300"})


@router.post("/places/{place_id:path}/plan-on-globe")
def place_plan_on_globe(place_id: str, branch: str = MAIN) -> dict[str, Any]:
    """Draw the town's saved plan on the globe again (from the geometry saved with it)."""
    from vtt_link.session import plan_on_globe
    placed = plan_on_globe(_store(), place_id, branch)
    if not placed:
        raise HTTPException(404, "That town's saved plan has no geometry: save the plan again")
    return placed


@router.get("/atlas/files/{slug}/outer/{name}")
def atlas_outer_file(slug: str, name: str) -> FileResponse:
    """The world round a region (#74): its vector tiles and its names. Made in the background the first time (404
    until then)."""
    from atlas import outer
    if name not in OUTER_FILES or not slug.replace("-", "").isalnum():
        raise HTTPException(404, "Unknown atlas file")
    if not outer.ensure(atlas_path(slug), slug, wait=False):
        raise HTTPException(404, "Not made yet")
    path = outer.outer_dir(atlas_path(slug)) / name
    if not path.exists():
        raise HTTPException(404, "Not built")
    media = "application/geo+json" if name.endswith(".geojson") else "application/vnd.pmtiles"
    return FileResponse(path, media_type=media, headers={"Cache-Control": "public, max-age=300"})


@router.get("/atlas/parchment/{slug}/{z}/{x}/{y}.webp")
def atlas_parchment_tile(slug: str, z: int, x: int, y: int, style: str = "colour"):
    """A parchment raster tile (Web Mercator): the party map's drawn look for the DM atlas (#57)."""
    from fastapi.responses import Response

    from atlas.parchment import render_tile, warm_in_background
    if not slug.replace("-", "").isalnum() or not (0 <= z <= 22 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise HTTPException(404, "No such tile")
    if not (atlas_path(slug) / "land.geojson").exists():
        raise HTTPException(404, "Not built")
    warm_in_background(slug, style)  # once per world, drawing and look: the rest of the regional zooms, ahead
    return Response(render_tile(slug, z, x, y, style), media_type="image/webp",
                    headers={"Cache-Control": "public, max-age=3600"})


@router.post("/atlas/import")
def atlas_import(file: UploadFile = File(...), branch: str = Form(MAIN),
                 place_greywater: bool = Form(False)) -> dict[str, Any]:
    """Import an Azgaar 'Export > Export to JSON > Full' file as a new atlas."""
    path = _save_upload(file)
    store = _store()
    if not store.branch_exists(branch):
        store.create_branch(branch, MAIN)  # review a new world on its own branch before merging
    try:
        return import_world(store, path, branch=branch, place_greywater=place_greywater)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


# =========================================================================== virtual tabletop link
@router.get("/vtt/status")
def vtt_status() -> dict[str, Any]:
    from vtt_link import client
    return {**client.status(), "url": client.base_url() or None}


@router.get("/vtt/maps")
def vtt_maps() -> list[dict[str, Any]]:
    """The VTT's map library, with thumbnails re-served through this API (same origin)."""
    from vtt_link import client
    try:
        maps = client.maps()
    except client.VTTError as e:
        raise HTTPException(502, str(e)) from e
    return [{"id": m["id"], "title": m["title"], "source": m.get("source"), "media_type": m.get("media_type"),
             "width": m.get("width"), "height": m.get("height"),
             "thumb": f"/api/vtt/media/{m['thumb_url'].removeprefix('/media/')}" if m.get("thumb_url") else None}
            for m in maps]


@router.get("/vtt/media/{path:path}")
def vtt_media(path: str):
    from fastapi.responses import Response

    from vtt_link import client
    try:
        r = client.media(path)
    except client.VTTError as e:
        raise HTTPException(404, str(e)) from e
    return Response(r.content, media_type=r.headers.get("content-type", "application/octet-stream"),
                    headers={"Cache-Control": "public, max-age=3600"})


@router.get("/atlas/footprint/{vtt_map_id}")
def atlas_footprint(vtt_map_id: str, px: int | None = None):
    """A linked map as the globe shows it: soft, ragged edges so it melts into the atlas round it (WebP, alpha).
    ``px``: a smaller copy, at most that many pixels across (one of ``FOOTPRINT_SIZES``): a phone runs out of
    memory holding many full-size pictures."""
    from fastapi.responses import Response

    import auth
    from atlas.footprint import cache_path, feathered
    from vtt_link import client
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", vtt_map_id):
        raise HTTPException(400, "Not a map id")
    tile, covered = _tile_cover(vtt_map_id)
    variant = hashlib.sha1(json.dumps(covered).encode()).hexdigest()[:10] if tile else ""  # redrawn as maps come
    path = cache_path(Path(get_settings().atlas_dir).parent, auth.current().name, vtt_map_id, variant)
    if not path.exists() and tile:
        from atlas.footprint import with_margin
        try:
            asset = client.get_map(vtt_map_id)
            try:  # the padded picture, kept by the VTT for a tile; else the middle alone
                data = client.media(f"maps/{vtt_map_id}-padded.jpg").content
            except client.VTTError:
                src = asset.get("still_path") or asset.get("media_path")
                if not src:
                    raise HTTPException(404, "That map has no picture")
                data = client.media(src).content
            pic = with_margin(data, vtt_map_id, tile["margin_px"], (asset.get("width"), asset.get("height")), covered)
        except client.VTTError as e:
            raise HTTPException(404, str(e)) from e
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        tmp.write_bytes(pic)
        os.replace(tmp, path)
    if not path.exists():
        try:
            asset = client.get_map(vtt_map_id)
            src = asset.get("still_path") or (asset.get("media_path") if asset.get("media_type") == "image"
                                              else asset.get("thumb_path"))
            if not src:
                raise HTTPException(404, "That map has no picture")
            data = feathered(client.media(src).content, vtt_map_id)
        except client.VTTError as e:
            raise HTTPException(404, str(e)) from e
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        tmp.write_bytes(data)
        os.replace(tmp, path)
    if px is not None:
        if px not in FOOTPRINT_SIZES:
            raise HTTPException(400, f"px must be one of {FOOTPRINT_SIZES}")
        small = path.with_name(f"{path.stem}-{px}px.webp")
        if not small.exists():
            import io

            from PIL import Image
            im = Image.open(io.BytesIO(path.read_bytes()))
            im.thumbnail((px, px), Image.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, "WEBP", quality=82)
            tmp = small.with_suffix(".part")
            tmp.write_bytes(buf.getvalue())
            os.replace(tmp, small)
        path = small
    return Response(path.read_bytes(), media_type="image/webp", headers={"Cache-Control": "private, max-age=86400"})


FOOTPRINT_SIZES = (512,)


def _tile_cover(vtt_map_id: str) -> tuple[dict[str, Any] | None, list[list[float]]]:
    """A tile's Map (one with a painted margin) and where the other maps' own pictures lie over its padded picture
    (pixel boxes, rounded so the list is a stable cache key); (None, []) for any other map."""
    from atlas import tiles
    docs = _store().all_documents(MAIN)
    w = WorldView(docs, WorldView(docs).today())  # the maps as they are now
    me = next((m for m in w.of_type("Map") if m.get("vtt_map_id") == vtt_map_id and m.get("margin_px")), None)
    if not me or None in (me.get("anchor_lon"), me.get("metres_per_px"), me.get("width_px"), me.get("height_px")):
        return None, []
    mpp, pad = me["metres_per_px"], me["margin_px"]
    W, H = me["width_px"] + 2 * pad, me["height_px"] + 2 * pad
    out = []
    for o in w.of_type("Map"):
        if o is me or o.get("vtt_map_id") == vtt_map_id or None in (o.get("anchor_lon"), o.get("metres_per_px"),
                                                                     o.get("width_px"), o.get("height_px")):
            continue
        dx, dy = tiles.offset_m((me["anchor_lon"], me["anchor_lat"]), (o["anchor_lon"], o["anchor_lat"]))
        hw, hh = o["width_px"] * o["metres_per_px"] / 2, o["height_px"] * o["metres_per_px"] / 2
        x0, x1 = W / 2 + (dx - hw) / mpp, W / 2 + (dx + hw) / mpp
        y0, y1 = H / 2 - (dy + hh) / mpp, H / 2 - (dy - hh) / mpp
        if x1 > 0 and y1 > 0 and x0 < W and y0 < H:
            out.append([round(x0), round(y0), round(x1), round(y1)])
    return me, sorted(out)


class LinkMapBody(BaseModel):
    vtt_map_id: str
    branch: str = MAIN
    day: int | None = None
    kind: str = "battle"
    rotation_deg: float = 0.0
    replace: bool = True


@router.get("/places/{place_id:path}/maps")
def place_maps(place_id: str, branch: str = MAIN, day: int | None = None) -> list[dict[str, Any]]:
    from vtt_link.scene import maps_for
    return maps_for(_store(), place_id, branch, day)


@router.post("/places/{place_id:path}/maps")
def place_link_map(place_id: str, body: LinkMapBody) -> dict[str, Any]:
    from vtt_link import client
    from vtt_link.scene import link_map
    day = body.day if body.day is not None else WorldView(_store().all_documents(body.branch)).today()
    try:
        return link_map(_store(), place_id, body.vtt_map_id, branch=body.branch, day=day, kind=body.kind,
                        rotation_deg=body.rotation_deg, replace=body.replace)
    except client.VTTError as e:
        raise HTTPException(502, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.delete("/maps/{map_doc_id:path}")
def unlink(map_doc_id: str, branch: str = MAIN, day: int | None = None) -> dict[str, Any]:
    from vtt_link.scene import unlink_map
    try:
        unlink_map(_store(), map_doc_id, branch=branch, day=day)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"unlinked": map_doc_id}


@router.get("/places/{place_id:path}/scene")
def place_scene(place_id: str, branch: str = MAIN, day: int | None = None) -> dict[str, Any]:
    """Preview what the VTT's DM screen would receive for this place."""
    from vtt_link.scene import build_scene
    try:
        return build_scene(_store(), place_id, branch, day)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


class ToTableBody(BaseModel):
    branch: str = MAIN
    day: int | None = None
    map_doc_id: str | None = None
    mark_visited: bool = True  # the table is where the party is


@router.post("/places/{place_id:path}/to-table")
def place_to_table(place_id: str, body: ToTableBody) -> dict[str, Any]:
    """Show the place on the table: its linked battle map, and its scene on the VTT's DM screen."""
    from vtt_link import client
    from vtt_link.scene import to_table
    try:
        return to_table(_store(), place_id, body.branch, body.day, body.map_doc_id, body.mark_visited)
    except client.VTTError as e:
        raise HTTPException(502, str(e)) from e
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


class PaintMapBody(BaseModel):
    branch: str = MAIN
    day: int | None = None
    style: str = ""
    animate: bool = False
    description: str | None = None  # override the generated brief


@router.get("/places/{place_id:path}/map-brief")
def place_map_brief(place_id: str, branch: str = MAIN, day: int | None = None) -> dict[str, Any]:
    """The description the VTT would paint this place from, as it stands on that branch and day."""
    from vtt_link.session import map_brief
    try:
        return map_brief(_store(), place_id, branch, day)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


@router.post("/places/{place_id:path}/paint-map")
def place_paint_map(place_id: str, body: PaintMapBody) -> dict[str, Any]:
    """Ask the VTT to paint this place as it is now; poll /vtt/jobs/{job}/collect to link the result."""
    from vtt_link import client
    from vtt_link.session import paint_map
    try:
        r = paint_map(_store(), place_id, body.branch, body.day, style=body.style, animate=body.animate,
                      description=body.description)
        _track_vtt("paint", f"Painting {r['brief'].get('title') or 'a map'}", place_id, body.branch, r["job"])
        return r
    except client.VTTError as e:
        raise HTTPException(502, str(e)) from e
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


class ReplaceBody(BaseModel):
    branch: str = MAIN
    day: int | None = None
    dry_run: bool = True  # first say what would end


@router.post("/places/{place_id:path}/replace-generated")
def place_replace_generated(place_id: str, body: ReplaceBody) -> dict[str, Any]:
    """End what the New World wizard invented at this place (its districts, notables, factions based there, their
    goals and rumors), so the DM's own lore stands alone. With dry_run, only list it."""
    from graph.lore import replace_generated
    try:
        return replace_generated(_store(), place_id, branch=body.branch, day=body.day, dry_run=body.dry_run)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


class TownPlanBody(BaseModel):
    branch: str = MAIN
    day: int | None = None
    push: bool = True  # put it on the table as soon as it's saved


@router.post("/places/{place_id:path}/town-plan")
def place_save_town_plan(place_id: str, body: TownPlanBody) -> dict[str, Any]:
    """Save this settlement's town plan (Watabou's generators) to the VTT library and link it to the place; poll
    /vtt/jobs/{job}/collect like a painting."""
    from vtt_link import client
    from vtt_link.session import save_town_plan
    try:
        r = save_town_plan(_store(), place_id, body.branch, body.day, push=body.push)
        _track_vtt("town-plan", f"Plan of {r['name']}", place_id, body.branch, r["job"])
        return r
    except client.VTTError as e:
        raise HTTPException(502, str(e)) from e
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


class OwnPlanBody(BaseModel):
    branch: str = MAIN
    day: int | None = None
    layout: str | None = None  # grown | planned | grid | citadel (atlas.citygen.plan.LAYOUTS); none: its people's own
    push: bool = False


@router.post("/places/{place_id:path}/own-plan")
def place_own_plan(place_id: str, body: OwnPlanBody) -> dict[str, Any]:
    """Draw this town with our own city generator where it is on the atlas, save it to the VTT library as its town
    plan and lay it on the globe; poll /own-plans/{job}."""
    from vtt_link.session import draw_own_plan
    try:
        import jobs
        r = draw_own_plan(_store(), place_id, body.branch, body.day, layout=body.layout, push=body.push)
        jobs.track("own-plan", f"Our own plan of {r['name']}", place=place_id, branch=body.branch,
                   poll=jobs.own_plan(r["job"]), ref=r["job"])
        return r
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


@router.get("/own-plans/{job_id}")
def own_plan_status(job_id: str) -> dict[str, Any]:
    from vtt_link.session import own_plan_job
    job = own_plan_job(job_id)
    if job is None:
        raise HTTPException(404, "No such plan being drawn (the server may have restarted)")
    return job


@router.get("/places/{place_id:path}/plan-pins")
def place_plan_pins(place_id: str, branch: str = MAIN, day: int | None = None) -> dict[str, Any]:
    """The town's saved plan (bare, for placing pins) and its places with their pins on it."""
    from vtt_link.session import plan_pins
    try:
        return plan_pins(_store(), place_id, branch, day)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


class PlanPinsBody(BaseModel):
    branch: str = MAIN
    day: int | None = None
    pins: dict[str, list[float] | None]  # place id -> [x, y] as fractions of the plan, or None to unpin


@router.post("/places/{place_id:path}/plan-pins")
def place_set_plan_pins(place_id: str, body: PlanPinsBody) -> dict[str, Any]:
    """Pin the town's places on its plan and redraw the saved plan's pins and key (the table follows)."""
    from vtt_link import client
    from vtt_link.session import set_plan_pins
    if any(xy is not None and len(xy) != 2 for xy in body.pins.values()):
        raise HTTPException(400, "A pin is [x, y]")
    try:
        r = set_plan_pins(_store(), place_id, body.pins, body.branch, body.day)
        if r.get("job"):
            _track_vtt("town-plan", f"Redrawing the plan of {r['name']}", place_id, body.branch, r["job"])
        return r
    except client.VTTError as e:
        raise HTTPException(502, str(e)) from e
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


def _track_vtt(kind: str, title: str, place: str | None, branch: str, vtt_job_id: str) -> None:
    """Show a VTT job in the job tray and finish it there (link its map) even if the page stops polling."""
    import jobs
    jobs.track(kind, title, place=place, branch=branch, poll=jobs.vtt_job(_store(), vtt_job_id), ref=vtt_job_id)


FORECAST_RECENT_S = 24 * 3600  # finished forecasts stay in the tray this long


@router.get("/jobs")
def list_jobs() -> dict[str, Any]:
    """The signed-in user's long jobs (paintings, plans, portraits), newest first, and this world's forecasts that
    are running or finished in the last day."""
    import time

    import jobs
    out = jobs.for_user()
    now = time.time()
    for r in registry.all():
        if not _same_campaign(r, _store()) or not _run_visible(r):
            continue
        if r.status not in ("queued", "running") and now - (r.updated_at or 0) > FORECAST_RECENT_S:
            continue
        status = {"complete": "done", "failed": "failed", "interrupted": "failed"}.get(r.status, "running")
        steps = [e for e in r.events if e.get("kind") == "done"]
        out.append({"id": f"forecast-{r.id}", "kind": "forecast", "title": f"Forecast {r.branch.removeprefix('forecast/')}", "place": None,
                    "branch": r.branch, "campaign": r.campaign, "ref": r.id, "status": status,
                    "message": r.error if status == "failed" else (f"{len(steps)} steps done" if steps else None),
                    "progress": None, "error": r.error, "resumable": r.resumable,
                    "started_at": r.created_at, "finished_at": r.updated_at if status != "running" else None})
    out += _world_block_jobs(now)
    out += jobs.tabletop(_store() if _can_write_world() else None, now)  # the tabletop's own jobs (#251)
    out.sort(key=lambda j: -(j.get("started_at") or 0))
    return {"jobs": out}


def _can_write_world() -> bool:
    """Whether the signed-in user may write the open world (the tray links finished place maps only then)."""
    import auth
    from graph import access
    if not auth.multi_user():
        return True
    return access.can_write(auth.current(), _store().db)


def _world_block_jobs(now: float) -> list[dict[str, Any]]:
    """This world's map being detailed block by block (#128): while it runs, and for a day after it ends."""
    try:
        from atlas import blockrun
        from atlas.service import atlas_path
        atlases = _store().all_documents("main", doc_type="WorldAtlas")
    except Exception:  # noqa: BLE001 - only the tray
        return []
    out = []
    for a in atlases:
        slug = a.get("uid") or a["@id"].split("/", 1)[1]
        st = blockrun.status(atlas_path(slug))
        if not st or (not st["running"] and now - (st["finished_at"] or now) > FORECAST_RECENT_S):
            continue
        status = "running" if st["running"] else "failed" if st["failed"] else "done"
        total = st["total"] or 0
        helped = f" ({st['helpers']} by helper machines)" if st.get("helpers") else ""
        out.append({"id": f"world-{slug}", "kind": "world", "title": "Detailing the world map", "place": None,
                    "branch": "main", "campaign": None, "ref": slug, "status": status,
                    "message": f"{st['done']} of {total} areas{helped}" if total else "Starting…",
                    "progress": (st["done"] / total) if total else None, "error": st["failed"],
                    "started_at": st["started_at"], "finished_at": st["finished_at"]})
    return out


@router.post("/jobs/{job_id}/stop")
def stop_job(job_id: str) -> dict[str, Any]:
    """Stop a batch of battle maps: the maps in hand finish, no more are started."""
    import jobs
    if not jobs.stop(job_id):
        raise HTTPException(404, "No such running job to stop")
    return {"ok": True}


@router.delete("/jobs/{job_id}")
def dismiss_job(job_id: str) -> dict[str, Any]:
    """Take a job off the tray (finished ones; a forecast stays until it is a day old)."""
    import jobs
    if job_id == "finished":
        jobs.clear_finished()
        return {"ok": True}
    if job_id.startswith(jobs.TABLETOP_PREFIX):
        return {"ok": jobs.hide_tabletop(job_id)}
    return {"ok": jobs.dismiss(job_id)}


@router.get("/vtt/jobs/{job_id}/collect")
def vtt_collect(job_id: str) -> dict[str, Any]:
    """A paint job's progress; once it's done, its map is linked to the place from the day it was painted for."""
    from vtt_link import client
    from vtt_link.session import collect
    try:
        return collect(_store(), job_id)
    except client.VTTError as e:
        raise HTTPException(502, str(e)) from e


class TokensBody(BaseModel):
    branch: str = MAIN
    day: int | None = None
    redo: bool = False


@router.post("/places/{place_id:path}/tokens")
def place_tokens(place_id: str, body: TokensBody) -> dict[str, Any]:
    """Queue portrait tokens on the VTT for the people at a place who haven't got one."""
    from vtt_link import client
    from vtt_link.session import paint_tokens
    try:
        import jobs
        store = _store()
        r = paint_tokens(store, place_id, body.branch, body.day, body.redo)
        if r["queued"]:
            from vtt_link.scene import resend_if_shown

            def again() -> str | None:  # one step (#251): the scene on the tabletop gets its new portraits
                return "the scene on your tabletop has them now" if resend_if_shown(store, place_id) else None

            ids = [q["job"] for q in r["queued"]]
            jobs.track("portraits", f"Portraits at {r['name']} ({len(r['queued'])})", place=place_id,
                       branch=body.branch, poll=jobs.vtt_jobs(ids, on_done=again), refs=ids)
        return r
    except client.VTTError as e:
        raise HTTPException(502, str(e)) from e
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


@router.get("/session")
def session_screen(place: str | None = None) -> dict[str, Any]:
    """The Session screen (#245): where the party is today (or ``place``), who's there with a line for the DM,
    rumours, maps of it, and what the table shows."""
    from graph.tonight import tonight
    from graph.world import WorldView
    from vtt_link import client
    docs = _store().all_documents(MAIN)
    out = tonight(WorldView(docs, WorldView(docs).today()), place)
    table: dict[str, Any] = {"configured": client.configured(), "reachable": False, "showing": None}
    if table["configured"]:
        try:
            shown = client.table_state().get("map")
            table["reachable"] = True
            table["showing"] = shown.get("id") if isinstance(shown, dict) else shown
        except client.VTTError:
            pass
    return {**out, "table": table}


class AskBody(BaseModel):
    q: str = Field(min_length=1, max_length=500)
    place: str | None = None  # where the party is (distances, prices)


@router.post("/session/ask")
def session_ask(body: AskBody) -> dict[str, Any]:
    """A quick answer at the table, without the AI: who/what is, what someone knows, stats, prices, how far."""
    from assistant.ask import answer
    from graph.world import WorldView
    from srd import catalogue, homebrew
    store = _store()
    docs = store.all_documents(MAIN)
    w = WorldView(docs, WorldView(docs).today())
    with catalogue.homebrew(homebrew.overlay_entries(store)):
        return answer(w, body.q, body.place)


class SessionNoteBody(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


@router.post("/session/note")
def session_note(body: SessionNoteBody) -> dict[str, Any]:
    """A line for tonight's log on the table (what the next forecast reads)."""
    from vtt_link import client
    if not client.configured():
        raise HTTPException(409, "No tabletop is linked, so there is no session log to write to")
    try:
        return client.add_note(body.text.strip())
    except client.VTTError as e:
        raise HTTPException(502, str(e)) from e


@router.get("/vtt/session-log")
def vtt_session_log() -> dict[str, Any]:
    """The table's session log as a summary for the next forecast."""
    from vtt_link import client
    from vtt_link.session import from_table
    try:
        return from_table()
    except client.VTTError as e:
        raise HTTPException(502, str(e)) from e


# =========================================================================== campaigns (one database per world)
@router.get("/campaigns")
def campaigns() -> list[dict[str, Any]]:
    """The campaigns this user may open, with who owns each, who it's shared with and what they may do with it."""
    import auth
    from graph import access
    user, store = auth.current(), _store()
    out = []
    for c in store.list_campaigns():
        role = access.role(user, c["id"])
        if role is None:
            continue
        e = access.entry(c["id"])
        out.append({**c, "active": c["id"] == store.db, "role": role, "owner": e.get("owner"),
                    "shared": e.get("shared") or [], "writable": access.can_write(user, c["id"]),
                    "manageable": access.can_manage(user, c["id"]) and c["id"] != access.demo_db(),
                    "demo": c["id"] == access.demo_db()})
    return sorted(out, key=lambda c: (not c["active"], c["role"] == "demo", c["label"].lower()))


class CampaignBody(BaseModel):
    id: str


@router.post("/campaigns/active")
def campaign_activate(body: CampaignBody) -> dict[str, Any]:
    from graph.store import set_active_campaign
    try:
        set_active_campaign(body.id)
    except GraphStoreError as e:
        raise _err(e) from e
    return {"active": body.id}


class CopyBody(BaseModel):
    label: str = Field(default="", max_length=100)


@router.post("/campaigns/{campaign_id}/copy")
def campaign_copy(campaign_id: str, body: CopyBody | None = None) -> dict[str, Any]:
    """Make the signed-in user their own copy of a world they can open (history included), and open it."""
    import uuid as _uuid

    import auth
    from graph import access
    from graph.store import set_active_campaign
    user = auth.current()
    if not access.can_read(user, campaign_id):
        raise HTTPException(404, f"No campaign called {campaign_id}")
    src = next((c for c in _store().list_campaigns() if c["id"] == campaign_id), None)
    if not src:
        raise HTTPException(404, f"No campaign called {campaign_id}")
    base = "Greywater demo" if campaign_id == access.demo_db() else src["label"]
    label = ((body.label if body else "") or f"{base} ({user.label})").strip()
    db = f"campaign_{user.slug}_{_uuid.uuid4().hex[:6]}"[:62]
    try:
        _store().clone_campaign(campaign_id, db, label)
    except GraphStoreError as e:
        raise _err(e) from e
    if auth.multi_user():
        access.set_owner(db, user)
    set_active_campaign(db)
    return {"id": db, "label": label, "active": db}


class ShareBody(BaseModel):
    users: list[str] = Field(default_factory=list, max_length=50)


@router.put("/campaigns/{campaign_id}/share")
def campaign_share(campaign_id: str, body: ShareBody) -> dict[str, Any]:
    """Who else may open and change this world (co-DMs). Only its owner or an admin can change it."""
    import auth
    from graph import access
    if campaign_id == access.demo_db() or not access.can_manage(auth.current(), campaign_id):
        raise HTTPException(403, "Only the world's owner can share it")
    return {"id": campaign_id, "shared": access.set_shared(campaign_id, body.users)}


@router.delete("/campaigns/{campaign_id}")
def campaign_delete(campaign_id: str) -> dict[str, Any]:
    import auth
    from graph import access
    store = _store()
    if not access.can_manage(auth.current(), campaign_id):
        raise HTTPException(403, "Only the world's owner can delete it")
    if campaign_id == store.db:
        raise HTTPException(400, "Switch to another campaign before deleting this one")
    try:
        store.delete_campaign(campaign_id)
    except GraphStoreError as e:
        raise _err(e) from e
    if auth.multi_user():
        access.forget(campaign_id)
    return {"deleted": campaign_id}


# =========================================================================== users
@router.get("/me")
def me() -> dict[str, Any]:
    import auth
    u = auth.current()
    return {"name": u.name, "display": u.label, "admin": u.admin, "multi_user": auth.multi_user()}


@router.get("/users")
def users() -> list[dict[str, Any]]:
    """People who have signed in, to share worlds with."""
    from graph import access
    return access.known_users()


# =========================================================================== new-world wizard
@router.get("/wizard/spec")
def wizard_spec() -> dict[str, Any]:
    from wizard.spec import spec
    return {**spec(), "fmg_port": get_settings().fmg_port, "fmg_url": get_settings().fmg_public_url or None}


@router.post("/wizard/upload")
def wizard_upload(file: UploadFile = File(...)) -> dict[str, Any]:
    """Stash an Azgaar Full JSON export for the wizard's 'use my Azgaar export' option."""
    import uuid as _uuid

    from atlas.azgaar import AzgaarWorld
    from wizard.builder import upload_dir
    uid = _uuid.uuid4().hex[:12]
    path = upload_dir() / f"{uid}.json"
    with open(path, "wb") as out:
        shutil.copyfileobj(file.file, out)
    try:
        w = AzgaarWorld.load(path)
    except (ValueError, json.JSONDecodeError) as e:
        path.unlink(missing_ok=True)
        raise HTTPException(400, str(e)) from e
    return {"upload_id": uid, "name": w.name, "states": len(w.live(w.raw["pack"].get("states", [])))}


SKETCH_ID = re.compile(r"^[0-9a-f]{12}$")
SKETCH_MAX_BYTES = 30 * 1024 * 1024
SKETCH_FILES = {"photo.jpg": "image/jpeg", "flat.jpg": "image/jpeg", "preview.png": "image/png"}
SKETCH_LAT = {"northern": 58.0, "temperate": 45.0, "tropical": 12.0, "southern": -45.0, "whole-world": 45.0}


def _sketch_dir(sketch_id: str) -> Path:
    from wizard.builder import upload_dir
    if not SKETCH_ID.match(sketch_id):
        raise HTTPException(404, "Unknown map picture")
    d = upload_dir() / "sketches" / sketch_id
    if not d.is_dir():
        raise HTTPException(404, "That map picture is gone: upload it again")
    return d


@router.post("/wizard/sketch")
def wizard_sketch(file: UploadFile = File(...)) -> dict[str, Any]:
    """A photo or scan of the DM's own map for the wizard's "From a picture of my map": kept the right way up, with a
    guess at the page's corners."""
    import uuid as _uuid

    from PIL import UnidentifiedImageError

    from atlas import sketch
    from wizard.builder import upload_dir
    data = file.file.read(SKETCH_MAX_BYTES + 1)
    if len(data) > SKETCH_MAX_BYTES:
        raise HTTPException(413, "That picture is over 30 MB")
    try:
        im = sketch.open_photo(data)
    except (UnidentifiedImageError, OSError, ValueError) as e:
        raise HTTPException(400, "That file isn't a picture we can read (try a JPEG or PNG)") from e
    sid = _uuid.uuid4().hex[:12]
    d = upload_dir() / "sketches" / sid
    d.mkdir(parents=True)
    im.save(d / "photo.jpg", quality=90)
    return {"id": sid, "width": im.width, "height": im.height, "corners": sketch.guess_corners(im)}


@router.get("/wizard/sketch/{sketch_id}/{name}")
def wizard_sketch_file(sketch_id: str, name: str) -> FileResponse:
    if name not in SKETCH_FILES:
        raise HTTPException(404, "Unknown file")
    path = _sketch_dir(sketch_id) / name
    if not path.exists():
        raise HTTPException(404, "Not made yet")
    return FileResponse(path, media_type=SKETCH_FILES[name], headers={"Cache-Control": "no-store"})


class SketchRead(BaseModel):
    corners: list[list[float]] = Field(min_length=4, max_length=4)


@router.post("/wizard/sketch/{sketch_id}/read")
def wizard_sketch_read(sketch_id: str, body: SketchRead) -> dict[str, Any]:
    """Square up the page between ``corners`` and make a first guess at its ground and rivers, for the editor."""
    import base64

    import numpy as np
    from PIL import Image

    from atlas import picture, sketch
    d = _sketch_dir(sketch_id)
    if any(len(c) != 2 for c in body.corners):
        raise HTTPException(400, "Each corner is [x, y]")
    try:
        flat = sketch.flatten(Image.open(d / "photo.jpg").convert("RGB"), body.corners)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    flat.save(d / "flat.jpg", quality=88)
    grid, rivers = sketch.read(flat)
    h, w = grid.shape
    return {"width": w, "height": h, "kinds": picture.KINDS, "palette": sketch.PALETTE,
            "grid": base64.b64encode(grid.astype(np.uint8).tobytes()).decode(),
            "rivers": base64.b64encode(rivers.astype(np.uint8).tobytes()).decode()}


class SketchPlace(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    kind: str = "town"
    realm: str | None = None


class SketchRealm(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    capital: str
    form: str | None = None
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")


class SketchBuild(BaseModel):
    width: int = Field(gt=0, le=2000)
    height: int = Field(gt=0, le=2000)
    grid: str
    rivers: str = ""
    km_tall: float = Field(gt=0, le=20000)
    places: list[SketchPlace] = []
    realms: list[SketchRealm] = []
    name: str = ""
    seed: int | None = None
    climate: str = "temperate"
    n_states: int = Field(default=6, ge=1, le=14)
    n_cultures: int = Field(default=4, ge=1, le=10)
    culture_style: str | None = None


@router.post("/wizard/sketch/{sketch_id}/build")
def wizard_sketch_build(sketch_id: str, body: SketchBuild) -> dict[str, Any]:
    """The DM's corrected map as a region, stashed like an uploaded Azgaar export (its ``upload_id`` goes into the
    wizard's answers), with a picture of it."""
    import base64
    import binascii
    import random
    import uuid as _uuid

    import numpy as np

    from atlas import picture, sketch
    from wizard import spec as wspec
    from wizard.builder import upload_dir
    d = _sketch_dir(sketch_id)
    try:
        grid = np.frombuffer(base64.b64decode(body.grid), dtype=np.uint8)
        rivers = np.frombuffer(base64.b64decode(body.rivers), dtype=np.uint8) if body.rivers else None
    except (binascii.Error, ValueError) as e:
        raise HTTPException(400, "The painted map couldn't be read") from e
    n = body.width * body.height
    if grid.size != n or (rivers is not None and rivers.size != n) or grid.max(initial=0) >= len(picture.KINDS):
        raise HTTPException(400, "The painted map doesn't match its size")
    grid = grid.reshape(body.height, body.width)
    rivers = rivers.reshape(body.height, body.width).astype(bool) if rivers is not None else None
    names = [p.name.strip() for p in body.places]
    if len(set(names)) != len(names):
        raise HTTPException(400, "Two places have the same name")
    seed = body.seed if body.seed is not None else random.randrange(1, 10**9)
    style = wspec.CULTURE_STYLES.get(body.culture_style or "", None)
    name = body.name.strip() or "My map"
    try:
        raw = sketch.build(grid, rivers, km_tall=body.km_tall, name=name, seed=seed,
                           places=[{**p.model_dump(), "name": p.name.strip()} for p in body.places],
                           realms=[r.model_dump() for r in body.realms],
                           centre_lat=SKETCH_LAT.get(body.climate, 45.0), n_states=body.n_states,
                           n_cultures=body.n_cultures, culture_names=style[:body.n_cultures] if style else None)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    uid = _uuid.uuid4().hex[:12]
    (upload_dir() / f"{uid}.json").write_text(json.dumps(raw), encoding="utf-8")
    sketch.preview(raw).save(d / "preview.png")
    pack = raw["pack"]
    return {"upload_id": uid, "name": name, "seed": seed,
            "states": sum(1 for s in pack["states"] if isinstance(s, dict) and s.get("i")),
            "towns": sum(1 for b in pack["burgs"] if isinstance(b, dict) and b.get("i")),
            "cells": len(pack["cells"])}


@router.post("/wizard/build")
def wizard_build(answers: dict[str, Any]) -> dict[str, Any]:
    from wizard.builder import start_build
    return start_build(answers).dump()


@router.get("/wizard/jobs/{job_id}")
def wizard_job(job_id: str) -> dict[str, Any]:
    from wizard.builder import JOBS
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "Unknown job")
    return job.dump()


# =========================================================================== SRD 5.2.1 reference
@router.get("/srd")
def srd_info() -> dict[str, Any]:
    from srd import catalogue
    c = catalogue.load()
    return {"attribution": c.get("attribution"), "license": c.get("license"),
            "counts": {k: len(c.get(k, [])) for k in ("monsters", "magic_items", "species", "classes", "backgrounds")}}


@router.get("/srd/entry/{entry_id:path}")
def srd_entry(entry_id: str) -> dict[str, Any]:
    """An SRD entry, or a homebrew one (``home:...``) from this campaign or the library."""
    from srd import catalogue, homebrew
    with catalogue.homebrew(homebrew.overlay_entries(_store())):
        e = catalogue.by_id(entry_id)
    if not e:
        raise HTTPException(404, "Not in the SRD catalogue or the homebrew")
    return e


@router.get("/catalogue/search")
def catalogue_search(q: str = "", kind: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    """SRD entries and this campaign's homebrew (its copies, then the library's), homebrew first: the choices when
    the DM puts a creature, a person's people or an item somewhere."""
    from srd import catalogue, homebrew
    if kind and kind not in catalogue.KIND_KEYS:
        raise HTTPException(400, f"kind must be one of {', '.join(catalogue.KIND_KEYS)}")
    with catalogue.homebrew(homebrew.overlay_entries(_store())):
        return catalogue.search(q, kind, limit=max(1, min(limit, 50)))


@router.get("/srd/search")
def srd_search(q: str = "", kind: str | None = None) -> list[dict[str, Any]]:
    from srd import homebrew
    return homebrew.search_srd(q, kind)


# =========================================================================== homebrew (the DM's own catalogue)
def _homebrew_call(fn, *args, **kw):
    from srd import homebrew
    try:
        return fn(*args, **kw)
    except homebrew.HomebrewError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/homebrew")
def homebrew_list() -> dict[str, Any]:
    """The homebrew library, plus this campaign's own copies (what its world was built with)."""
    from srd import homebrew
    lib = homebrew.entries(homebrew.library())
    world = homebrew.entries(_store())
    own, in_lib = {e["uid"] for e in world}, {e["uid"] for e in lib}
    return {"entries": [{**e, "in_world": e["uid"] in own} for e in lib],
            "in_world_only": [e for e in world if e["uid"] not in in_lib],
            "kinds": list(homebrew.KINDS), "fields": homebrew.FIELDS, "sizes": list(homebrew.SIZES),
            "rarities": list(homebrew.RARITIES), "schools": list(homebrew.SCHOOLS), "biomes": homebrew.BIOMES, "campaign": _store().db}


class HomebrewBody(BaseModel):
    entry: dict[str, Any]
    replace_uid: str | None = None  # the uid it had before a rename


@router.post("/homebrew")
def homebrew_save(body: HomebrewBody) -> dict[str, Any]:
    from srd import homebrew
    return _homebrew_call(homebrew.save, homebrew.library(), body.entry, replace_uid=body.replace_uid)


@router.delete("/homebrew/{uid:path}")
def homebrew_delete(uid: str) -> dict[str, Any]:
    from srd import homebrew
    try:
        homebrew.remove(homebrew.library(), uid)
    except Exception as e:  # noqa: BLE001
        raise _err(e) from e
    return {"removed": uid}


@router.get("/homebrew/from-srd/{srd_id:path}")
def homebrew_from_srd(srd_id: str) -> dict[str, Any]:
    """A new entry pre-filled from an SRD entry, to rename and modify."""
    from srd import homebrew
    return _homebrew_call(homebrew.from_srd, srd_id)


@router.get("/homebrew/export")
def homebrew_export():
    from fastapi.responses import JSONResponse

    from srd import homebrew
    return JSONResponse(homebrew.export(homebrew.library()),
                        headers={"Content-Disposition": 'attachment; filename="homebrew.json"'})


@router.post("/homebrew/import")
def homebrew_import(items: list[dict[str, Any]]) -> dict[str, Any]:
    from srd import homebrew
    return homebrew.import_entries(homebrew.library(), items)


@router.post("/homebrew/copy-to-world")
def homebrew_copy_to_world() -> dict[str, Any]:
    """Give the current campaign up-to-date copies of the library (worlds keep what they were built with)."""
    from srd import homebrew
    items = homebrew.entries(homebrew.library())
    return {"copied": _homebrew_call(homebrew.copy_into, _store(), items), "campaign": _store().db}


# =========================================================================== forecasts
@router.post("/forecasts")
def create_forecast(req: ForecastRequest) -> dict[str, Any]:
    if not _store().branch_exists(req.base_branch):
        raise HTTPException(400, f"Unknown base branch {req.base_branch}")
    run = start_forecast(req)
    return {"run_id": run.id, "branch": run.branch}


def _run_visible(run, write: bool = False) -> bool:
    """Runs belong to campaigns: only people who may open (or change) a run's campaign see (or resume) it."""
    import auth
    from graph import access
    campaign = run.campaign or get_settings().terminusdb_db
    user = auth.current()
    return access.can_write(user, campaign) if write else access.can_read(user, campaign)


def _run_or_404(run_id: str, write: bool = False):
    run = registry.get(run_id)
    if not run or not _run_visible(run, write):
        raise HTTPException(404, "Unknown run")
    return run


def _branch_gone(run) -> bool:
    """A run past its first step whose forecast branch was discarded (or merged and closed): nothing to resume."""
    if run.next_step in (None, "fork_canon"):
        return False
    try:
        return not store_for(run.campaign or get_settings().terminusdb_db).branch_exists(run.branch)
    except Exception:  # noqa: BLE001 - can't tell: leave it resumable
        return False


@router.get("/forecasts")
def list_forecasts() -> list[dict[str, Any]]:
    """The open world's runs only: the Play page offers these to resume, so another world's must not show there."""
    out = []
    store = _store()
    for r in registry.all():
        if not _same_campaign(r, store) or not _run_visible(r):
            continue
        d = r.summary()
        if d["resumable"] and _branch_gone(r):
            d.update(resumable=False, branch_gone=True)
        out.append(d)
    return out


@router.get("/forecasts/{run_id}")
def get_forecast(run_id: str) -> dict[str, Any]:
    run = _run_or_404(run_id)
    return {**run.summary(), "events": run.events, "result": run.result}


@router.post("/forecasts/{run_id}/resume")
def resume_run(run_id: str) -> dict[str, Any]:
    """Continue an interrupted (backend restarted) or failed run from its last checkpoint."""
    if _branch_gone(_run_or_404(run_id, write=True)):
        raise HTTPException(409, "This forecast was discarded (or merged and closed), so there's nothing to resume: "
                                 "start a new forecast from the same notes instead")
    try:
        run = resume_forecast(run_id)
    except KeyError as e:
        raise HTTPException(404, "Unknown run") from e
    except (RunBusy, ValueError) as e:
        raise HTTPException(409, str(e)) from e
    return {"run_id": run.id, "branch": run.branch}


@router.get("/forecasts/{run_id}/events")
async def forecast_events(run_id: str) -> StreamingResponse:
    """Server-sent events: live LangGraph step progress."""
    run = _run_or_404(run_id)

    async def gen():
        sent = 0
        while True:
            registry.get(run_id)  # a run in another process is re-read from disk (refreshed in place)
            while sent < len(run.events):
                yield f"data: {json.dumps(run.events[sent], default=str)}\n\n"
                sent += 1
            if run.status in ("complete", "failed", "interrupted") and sent >= len(run.events):
                yield f"event: end\ndata: {json.dumps({'status': run.status, 'branch': run.branch})}\n\n"
                return
            await asyncio.sleep(0.25)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# =========================================================================== ingestion
class TextIngest(BaseModel):
    title: str = "pasted-notes.md"
    text: str = Field(min_length=1)
    branch: str = MAIN
    is_session: bool = False
    in_world_day: int | None = None  # blank = the branch's latest day; below 0 = before the campaign's day 0
    dry_run: bool = False  # work out what the notes would write, write nothing


@router.post("/ingest/text")
def ingest_text(body: TextIngest) -> dict[str, Any]:
    job = start_job([Source(name=body.title, kind="markdown", text=body.text, is_session=body.is_session)],
                    body.branch, body.in_world_day, dry_run=body.dry_run)
    return job.dump()


def _save_upload(f: UploadFile) -> str:
    d = Path(get_settings().upload_dir)
    d.mkdir(parents=True, exist_ok=True)
    fd, path = tempfile.mkstemp(suffix=Path(f.filename or "upload").suffix, dir=d)
    with os.fdopen(fd, "wb") as out:
        shutil.copyfileobj(f.file, out)
    return path


@router.post("/ingest/files")
def ingest_files(files: list[UploadFile] = File(...), branch: str = Form(MAIN),
                 is_session: bool = Form(False), in_world_day: int | None = Form(None),
                 dry_run: bool = Form(False)) -> dict[str, Any]:
    sources = []
    for f in files:
        ext = Path(f.filename or "").suffix.lower()
        if ext in documents.TEXT_EXT:
            kind = "markdown"
        elif ext in documents.AUDIO_EXT:
            if not audio.whisper_available():
                raise HTTPException(400, "Audio needs faster-whisper (INSTALL_WHISPER=true)")
            kind = "audio"
        elif ext in documents.DOC_EXT:
            kind = "document"
        else:
            raise HTTPException(400, f"Unsupported file type: {f.filename}")
        sources.append(Source(name=f.filename or "upload", kind=kind, path=_save_upload(f),
                              is_session=is_session or kind == "audio"))
    return start_job(sources, branch, in_world_day, dry_run=dry_run).dump()


@router.post("/ingest/audio")
def ingest_audio(file: UploadFile = File(...), branch: str = Form(MAIN),
                 in_world_day: int | None = Form(None)) -> dict[str, Any]:
    if not audio.whisper_available():
        raise HTTPException(400, "faster-whisper is not installed (set INSTALL_WHISPER=true and rebuild)")
    src = Source(name=file.filename or "session-audio", kind="audio", path=_save_upload(file), is_session=True)
    return start_job([src], branch, in_world_day).dump()


@router.post("/ingest/transcribe")
async def transcribe_only(file: UploadFile = File(...)) -> dict[str, Any]:
    """Transcribe audio and return text (lets the DM edit it before running a forecast)."""
    if not audio.whisper_available():
        raise HTTPException(400, "faster-whisper is not installed (set INSTALL_WHISPER=true and rebuild)")
    path = _save_upload(file)
    return {"text": await run_in_threadpool(audio.transcribe, path)}


@router.get("/ingest/jobs/{job_id}")
def ingest_job(job_id: str) -> dict[str, Any]:
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "Unknown job")
    return job.dump()


class IngestReviewBody(BaseModel):
    skip: list[str] = Field(default_factory=list)          # documents not to write (a new thing takes its edges)
    rename: dict[str, str] = Field(default_factory=dict)   # new thing id -> name
    retype: dict[str, str] = Field(default_factory=dict)   # new thing id -> Character | Faction | Location | ...
    merge: dict[str, str] = Field(default_factory=dict)    # new thing id -> what in the world it is
    force: bool = False                                    # save even though the world changed since the preview


@router.post("/ingest/jobs/{job_id}/save")
def ingest_save(job_id: str, body: IngestReviewBody) -> dict[str, Any]:
    """Save a preview as the DM reviewed it: exactly what it showed, less what was unticked, with new things renamed,
    retyped or merged into what is already in the world. 409 when the world changed since (``force`` saves anyway)."""
    from ingestion.pipeline import commit_reviewed
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "Unknown job (previews are kept until the engine restarts)")
    try:
        out = commit_reviewed(_store(), job, body.model_dump(exclude={"force"}), force=body.force)
    except LookupError as e:
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    _sync_added()  # a note may end a town or say it's a ruin or a landmark
    return out


@router.get("/ingest/jobs")
def ingest_jobs() -> list[dict[str, Any]]:
    return [j.dump() for j in sorted(JOBS.values(), key=lambda j: -j.created_at)]


# =========================================================================== DM assistant
# A chat on the open world: questions answered from it, changes proposed and saved only as the DM ticks them
# (assistant/chat.py). Conversations are per user and kept in memory until the engine restarts.

class AssistantMessage(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class AssistantSave(BaseModel):
    chosen: list[int] = Field(default_factory=list)  # proposal numbers to make
    force: bool = False  # save even though canon changed since the chat began


def _conversation(cid: str):
    from assistant import chat
    from auth import current
    try:
        return chat.get(cid, current().name, _store().db)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@router.post("/assistant")
def assistant_start() -> dict[str, Any]:
    """A new conversation with the DM assistant about the open world, on its today."""
    from assistant import chat
    from auth import current
    return chat.start(_store(), current().name).dump()


@router.get("/assistant/{cid}")
def assistant_get(cid: str) -> dict[str, Any]:
    return _conversation(cid).dump()


@router.post("/assistant/{cid}/messages")
def assistant_send(cid: str, body: AssistantMessage) -> dict[str, Any]:
    """Ask: the assistant answers in the background (``status`` thinking until it replies); poll the conversation."""
    from assistant import chat
    c = _conversation(cid)
    try:
        chat.send(_store(), c, body.text)
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return c.dump()


@router.post("/assistant/{cid}/save")
def assistant_save(cid: str, body: AssistantSave) -> dict[str, Any]:
    """Make the ticked proposals in canon, one ``[dm]`` commit each, in order; the rest are dropped. 409 when the
    world changed since the chat began (``force`` saves anyway, each change checked again as it is made)."""
    from assistant import chat
    c = _conversation(cid)
    try:
        return chat.save(_store(), c, body.chosen, force=body.force)
    except (LookupError, RuntimeError) as e:
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


# =========================================================================== helper machines (epic #137)
# /api/machines: admins (signed in as usual). /api/agents: the machines themselves, by their key (outside sign-in).

def _admin() -> None:
    from auth import current
    if not current().admin:
        raise HTTPException(403, "Only admins manage helper machines")


@router.get("/machines")
def list_machines() -> dict[str, Any]:
    """Helper machines, the versions they must match, and where they reach the engine."""
    import agents
    from atlas import blockgen, blocks
    from llm import pool
    _admin()
    s = get_settings()
    machines = agents.machines()
    for m in machines:  # #142: is its Ollama any use to the engine?
        m["capabilities"] = copy.deepcopy(m["capabilities"])  # it's the stored report: the pools read it too
        o = m["capabilities"].get("ollama")
        if isinstance(o, dict) and o.get("url"):
            wanted = sorted(set(s.llm_models().values()))
            o["serves"] = pool.serves(o.get("models") or [], s.llm_model)
            o["serves_models"] = [x for x in wanted if pool.serves(o.get("models") or [], x)]  # takes those calls
            o["reachable"] = m["online"] and pool.healthy(o["url"])
            # the server's own (LLM_BASE_URL) is always used: switching it off here only stops counting it twice
            o["is_server"] = o["url"].rstrip("/") == s.llm_base_url.rstrip("/")
        c = m["capabilities"].get("comfyui")  # #143
        if isinstance(c, dict) and c.get("url"):
            from vtt_link import comfy_pool
            c["reachable"] = m["online"] and comfy_pool.healthy(c["url"])
            c["shared"] = c["reachable"] and m["enabled"] and m["uses"]["comfyui"] and s.comfy_pool and bool(s.vtt_url)
            c["models"] = {k: len(v) for k, v in (c.get("models") or {}).items()} if c.get("models") else None
        bm = m["capabilities"].get("battlemap")  # #158: the worker's key never reaches the page
        if isinstance(bm, dict) and bm.get("url"):
            from vtt_link import battlemap_pool
            bm.pop("key", None)
            bm["reachable"] = m["online"] and battlemap_pool.healthy(bm["url"])
            bm["shared"] = bm["reachable"] and bool(bm.get("ok")) and bm.get("farm", True) and m["enabled"]                 and m["uses"]["battlemap"] and s.battlemap_farm and bool(s.vtt_url)
    return {"machines": machines, "engine_url": s.agent_public_url or None,
            "versions": {"block": blockgen.BLOCK_VERSION, "frame": blocks.FRAME_VERSION, "code": _helper_package()[0]},
            "llm": {"model": s.llm_model, "models": s.llm_models(), "mock": s.mock_llm, "pool": s.llm_pool, "servers": pool.status()}}


@router.post("/machines/join-codes")
def machine_join_code() -> dict[str, Any]:
    import agents
    from auth import current
    _admin()
    return agents.new_join_code(current().name)


class MachineSwitch(BaseModel):
    enabled: bool | None = None
    uses: dict[str, bool] | None = None  # agents.USES: cpu, ollama, comfyui


@router.patch("/machines/{aid}")
def switch_machine(aid: str, body: MachineSwitch) -> dict[str, Any]:
    import agents
    _admin()
    if body.enabled is not None and not agents.set_enabled(aid, body.enabled):
        raise HTTPException(404, "No such machine")
    if body.uses is not None and not agents.set_uses(aid, body.uses):
        raise HTTPException(404, "No such machine")
    return {"ok": True}


@router.delete("/machines/{aid}")
def remove_machine(aid: str) -> dict[str, Any]:
    import agents
    _admin()
    if not agents.remove(aid):
        raise HTTPException(404, "No such machine")
    return {"ok": True}


AGENT_KEY_HEADER = "X-LWE-Agent-Key"


def _agent(request: Request) -> str:
    import agents
    aid = agents.authenticate(request.headers.get(AGENT_KEY_HEADER))
    if not aid:
        raise HTTPException(401, "Unknown or switched-off machine")
    agents.seen(aid)
    return aid


class AgentJoin(BaseModel):
    code: str
    name: str = ""
    capabilities: dict[str, Any] = Field(default_factory=dict)
    version: dict[str, Any] = Field(default_factory=dict)


@router.post("/agents/join")
def agent_join(body: AgentJoin) -> dict[str, str]:
    import agents
    try:
        return agents.join(body.code, body.name, body.capabilities, body.version)
    except agents.JoinError as e:
        raise HTTPException(403, str(e)) from e


class AgentReport(BaseModel):
    kinds: list[str] = Field(default_factory=list)
    block_version: int | None = None
    frame_version: int | None = None
    capabilities: dict[str, Any] = Field(default_factory=dict)
    version: dict[str, Any] = Field(default_factory=dict)


@router.post("/agents/lease")
def agent_lease(body: AgentReport, request: Request):
    """The next job for this machine, or 204 (nothing now: ask again in a while)."""
    import agents
    from fastapi import Response
    aid = _agent(request)
    agents.seen(aid, body.capabilities, body.version)
    ls = agents.lease(aid, body.model_dump())
    code = {"X-LWE-Code-Version": _helper_package()[0]}  # a helper with other code updates itself (#144)
    if ls is None:
        return Response(status_code=204, headers=code)
    from fastapi.responses import JSONResponse
    return JSONResponse({"id": ls.id, "kind": ls.kind, "payload": ls.payload, "lease_s": agents.LEASE_S},
                        headers=code)


@router.post("/agents/jobs/{lid}/renew")
def agent_renew(lid: str, request: Request) -> dict[str, Any]:
    import agents
    if not agents.renew(_agent(request), lid):
        raise HTTPException(410, "That job is no longer yours")
    return {"ok": True}


AGENT_FRAME_FILES = {"frame.json", "frame.npz"}


@router.get("/agents/jobs/{lid}/frame/{name}")
def agent_frame(lid: str, name: str, request: Request) -> FileResponse:
    """The world's frame a world-block job is built from."""
    import agents
    from atlas import outer
    from atlas.service import atlas_path
    ls = agents.held(_agent(request), lid)
    if ls is None or ls.kind != "world-block" or name not in AGENT_FRAME_FILES:
        raise HTTPException(404, "No such job file")
    return FileResponse(outer.outer_dir(atlas_path(ls.payload["folder"])) / name)


@router.put("/agents/jobs/{lid}/result")
async def agent_result(lid: str, request: Request) -> dict[str, Any]:
    """A finished job's files (a tar), streamed to disk, then handed to whoever offered the job."""
    import agents
    aid = _agent(request)
    if agents.held(aid, lid) is None:
        raise HTTPException(410, "That job is no longer yours")
    fd, tmp = tempfile.mkstemp(suffix=".tar")
    try:
        with os.fdopen(fd, "wb") as f:
            async for chunk in request.stream():
                f.write(chunk)
        try:
            ok = await run_in_threadpool(agents.finish, aid, lid, Path(tmp))
        except Exception as e:  # noqa: BLE001 - a bad result: the job goes to someone else
            raise HTTPException(422, f"Result refused: {e}") from e
        if not ok:
            raise HTTPException(410, "That job is no longer wanted")
        return {"ok": True}
    finally:
        Path(tmp).unlink(missing_ok=True)


class AgentFail(BaseModel):
    error: str = ""


@router.post("/agents/jobs/{lid}/fail")
def agent_fail(lid: str, body: AgentFail, request: Request) -> dict[str, Any]:
    import agents
    agents.fail(_agent(request), lid, body.error[:500])
    return {"ok": True}


# Linux helpers (#140): the engine's own code for them, and the scripts that install and remove one (no key: a machine
# installing hasn't joined yet; the code is the public repository's)
_package_cache: dict[str, Any] = {}


def _helper_package() -> tuple[str, bytes]:
    from helper.package import backend_root, code_version, tarball
    root = backend_root()
    version = code_version(root)
    if _package_cache.get("version") != version:
        _package_cache.update(version=version, data=tarball(root))
    return version, _package_cache["data"]


@router.get("/agents/package.tar.gz")
def agent_package():
    from fastapi import Response
    version, data = _helper_package()
    return Response(data, media_type="application/gzip",
                    headers={"Content-Disposition": f'attachment; filename="lwe-helper-{version}.tar.gz"',
                             "X-LWE-Code-Version": version})


def _engine_url(request: Request) -> str:
    return get_settings().agent_public_url or str(request.base_url).rstrip("/")


_SCRIPTS = {"install.sh": "text/x-shellscript", "uninstall.sh": "text/x-shellscript",
            "install.ps1": "text/plain", "uninstall.ps1": "text/plain"}


@router.get("/agents/{script}")
def agent_script(script: str, request: Request):
    """The helper installers (Linux: install.sh; Windows by hand: install.ps1), the engine's address filled in."""
    from fastapi.responses import PlainTextResponse
    from helper.package import backend_root
    if script not in _SCRIPTS:
        raise HTTPException(404, "No such script")
    text = (backend_root() / "helper" / script).read_text(encoding="utf-8").replace("\r\n", "\n")
    text = text.replace("@ENGINE@", _engine_url(request))
    if script.endswith(".ps1"):
        text = text.replace("\n", "\r\n")
    return PlainTextResponse(text, media_type=_SCRIPTS[script])


@router.get("/machines/helper.msi")
def machine_installer(request: Request, code: str = "", battlemap: bool = False):
    """The Windows helper installer (#141), built here with wixl: the engine's address and, given one, a join code
    baked in, so it installs with a double-click."""
    from fastapi import Response
    from helper import msi
    _admin()
    if not msi.available():
        raise HTTPException(503, "This server can't build Windows installers (wixl isn't installed)")
    if code and not re.fullmatch(r"[A-Za-z0-9-]{4,64}", code):
        raise HTTPException(422, "That isn't a join code")
    data = msi.build(_engine_url(request), code, battlemap)
    name = "lwe-helper-battlemaps.msi" if battlemap else "lwe-helper.msi"
    return Response(data, media_type="application/x-msi",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
