"""Living World Engine — FastAPI entrypoint (`uvicorn main:app`)."""
from __future__ import annotations

import logging
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers

import auth
from api.routes import router
from atlas.service import bootstrap_sample
from config import get_settings
from graph import access
from graph.seed import seed
from graph.store import get_store, reset_request, store_for, use_for_request

settings = get_settings()
logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("lwe")


def _bootstrap() -> None:
    # multi-user: there is no process-wide active campaign, so keep the shared demo ready
    store = store_for(settings.terminusdb_db) if auth.multi_user() else get_store()
    for attempt in range(30):
        try:
            store.ping()
            break
        except Exception:  # noqa: BLE001
            log.info("Waiting for TerminusDB at %s (%s)…", settings.terminusdb_url, attempt + 1)
            time.sleep(2)
    created = store.ensure_database()
    if settings.rules_on_startup:  # the SRD rules into their own database, for Ask (only when the files changed)
        from srd import rules
        rules.ensure_in_background(settings)
    if auth.multi_user():  # every user's world gets new schema fields too, not just the shared demo
        for c in store.list_campaigns():
            if c["id"] != store.db:
                try:
                    store_for(c["id"]).apply_schema()
                except Exception:  # noqa: BLE001 - one odd world mustn't stop the server starting
                    log.warning("Couldn't update the schema of %s", c["id"], exc_info=True)
    if store.db != settings.terminusdb_db:  # a wizard-made campaign: only keep its schema current
        log.info("Active campaign: %s", store.db)
        _warm_parchment(store)
        _warm_travel()
        _world_blocks()
        return
    if settings.seed_on_startup and (created or not store.all_documents("main", doc_type="Character")):
        result = seed(store)
        log.info("Seeded demo world: %s documents", result["documents"])
    if settings.atlas_sample_on_startup:
        try:
            placed = bootstrap_sample(store)
            if placed:
                log.info("Imported sample atlas %s (%s documents)", placed["name"], placed["documents"])
        except Exception:  # noqa: BLE001 - the dashboard still works without a map
            log.exception("Sample atlas import failed")
    _warm_parchment(store)
    _warm_travel()
    _world_blocks()


def _warm_travel() -> None:
    """Build the travel caches (roads, land, ground) of the most recently changed atlases in the background: a card
    asks how far it is from the party, and building them on the first card after a restart took seconds."""
    def run() -> None:
        try:
            from atlas.service import atlas_root
            from atlas.terrain import ground
            from atlas.travel import land, road_net
            root = atlas_root()
            folders = sorted((f for f in root.iterdir() if (f / "roads.geojson").exists()),
                             key=lambda f: (f / "roads.geojson").stat().st_mtime, reverse=True) if root.exists() else []
            for f in folders[:WARM_TRAVEL]:
                road_net(f), land(f), ground(f)
            if folders:
                log.info("Travel ready for %s", ", ".join(f.name for f in folders[:WARM_TRAVEL]))
        except Exception:  # noqa: BLE001 - cards build what they need when asked
            log.exception("Could not get travel ready ahead")
    threading.Thread(target=run, name="warm-travel", daemon=True).start()


WARM_TRAVEL = 6  # atlases whose travel is built at start-up (the caches keep 8)


def _world_blocks() -> None:
    """Carry on detailing every world's blocks (#128): every atlas on disk, so every user's worlds, not only the
    active campaign's. A world whose coarse world round it isn't made yet starts once it is."""
    try:
        from atlas.blockrun import start_all
        started = start_all()
        if started:
            log.info("Detailing the world in blocks: %s", ", ".join(started))
    except Exception:  # noqa: BLE001 - the coarse world still shows
        log.exception("Could not start building world blocks")
    try:  # helper machines' ComfyUI, sent to the VTT (#143)
        from vtt_link import comfy_pool
        comfy_pool.start()
    except Exception:  # noqa: BLE001
        log.exception("Could not start sending the ComfyUI pool")
    try:  # helper machines' battle-map workers, sent to the VTT (#158)
        from vtt_link import battlemap_pool
        battlemap_pool.start()
    except Exception:  # noqa: BLE001
        log.exception("Could not start sending the battle-map farm")


def _warm_parchment(store) -> None:
    """Draw every world's parchment tiles ahead (a no-op for those already cached), the default campaign's first.
    Only the default campaign's were: a user's world waited until someone opened its parchment map."""
    try:
        from atlas.parchment import warm_all
        first = []
        try:
            first = [a.get("uid") or a["@id"].split("/", 1)[1]
                     for a in store.all_documents("main", doc_type="WorldAtlas")]
        except Exception:  # noqa: BLE001 - no default campaign: every world in name order
            pass
        started = warm_all(first)
        if started:
            log.info("Drawing parchment tiles ahead: %s", ", ".join(started))
    except Exception:  # noqa: BLE001 - tiles are still drawn when asked for
        log.exception("Could not start drawing parchment tiles ahead")


@asynccontextmanager
async def lifespan(_: FastAPI):
    _bootstrap()
    log.info("Living World Engine ready (MOCK_LLM=%s)", settings.mock_llm)
    yield


SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# Changes that check their own permissions (or only touch the user's own things), so a read-only world allows them
OWN_CHECKS = ("/api/campaigns", "/api/wizard/", "/api/homebrew", "/api/srd", "/api/ingest/transcribe",
              "/api/jobs",  # the job tray is the user's own, whatever world is open
              "/api/machines")  # admins only (checked by the routes): not about the open world
# Helper machines (epic #137) sign in with their own key, which the routes check: not through the sign-in proxy
AGENT_PATHS = "/api/agents/"


class UserMiddleware:
    """Multi-user mode: who is asking, and the store for the campaign they have open, for the rest of the request.
    A world they may only read (the demo) refuses changes. Pure ASGI, so the context reaches streaming responses."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/") or not auth.multi_user()                 or scope["path"].startswith(AGENT_PATHS):
            await self.app(scope, receive, send)
            return
        path, method = scope["path"], scope["method"]
        try:
            user = auth.from_headers(Headers(scope=scope))
        except auth.AuthError as e:
            if path == "/api/health":  # the container healthcheck has no user
                await self.app(scope, receive, send)
                return
            await JSONResponse({"detail": str(e)}, 401)(scope, receive, send)
            return
        db = await run_in_threadpool(_open_for, user)
        own_checks = path.startswith(OWN_CHECKS) and path != "/api/homebrew/copy-to-world"
        if method not in SAFE_METHODS and not own_checks and not access.can_write(user, db):
            await JSONResponse({"detail": "This world is read-only for you. Make your own copy to change it."},
                               403)(scope, receive, send)
            return
        user_token = auth.set_current(user)
        store_token = use_for_request(store_for(db))
        try:
            await self.app(scope, receive, send)
        finally:
            reset_request(store_token)
            auth.reset(user_token)


SLOW_S = 1.0  # requests slower than this (to their first byte) are logged: what to speed up next


class SlowLog:
    """Logs ``slow request <method> <path> <s>`` for any API request whose answer took more than ``SLOW_S`` to start
    (a stream's first byte, so live feeds aren't counted as slow). Read with ``docker compose logs backend | grep
    'slow request'``."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        import time
        began = time.perf_counter()

        async def timed(message) -> None:
            if message["type"] == "http.response.start":
                took = time.perf_counter() - began
                if took > SLOW_S:
                    log.warning("slow request %s %s %.2fs (%s)", scope["method"], scope["path"], took,
                                message.get("status"))
            await send(message)
        await self.app(scope, receive, timed)


def _open_for(user: auth.User) -> str:
    access.touch(user)
    return access.active_for(user)


app = FastAPI(title="Living World Engine", version="0.1.0", lifespan=lifespan,
              description="Bi-temporal knowledge graph + multi-agent world simulator for tabletop RPGs.")
app.add_middleware(UserMiddleware)
app.add_middleware(SlowLog)  # outermost but CORS: times the whole request, opening the user's world included
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
                   allow_methods=["*"], allow_headers=["*"])
app.include_router(router)
