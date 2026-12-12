"""The DM and screen listeners: work out whose table a request is for, then pass it to that table's VTT."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import secrets
import time
from typing import Any

import httpx
import websockets
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from starlette.background import BackgroundTask

from .tables import tables

log = logging.getLogger("vtt.gateway")

USER_HEADER = os.environ.get("AUTH_USER_HEADER", "X-authentik-username")
PROXY_SECRET = os.environ.get("AUTH_PROXY_SECRET", "")
ENGINE_KEY = os.environ.get("VTT_ENGINE_KEY", "")
SCREEN_URL = os.environ.get("SCREEN_URL", "").rstrip("/")
COOKIE = "lwe_screen"

# Not passed on: connection-level headers, and who-is-asking headers (the table is decided here)
DROP_REQUEST = {"host", "connection", "keep-alive", "upgrade", "transfer-encoding", "te", "trailer",
                "proxy-authorization", "x-lwe-proxy-key", "x-lwe-engine-key", "x-lwe-table", "cookie"}
DROP_RESPONSE = {"connection", "keep-alive", "transfer-encoding", "content-encoding", "content-length"}


class NoTable(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def dm_table(headers) -> str:
    """Whose table a DM-port request is for: the engine naming one, else the signed-in user."""
    engine = headers.get("x-lwe-engine-key", "")
    if ENGINE_KEY and engine and secrets.compare_digest(engine, ENGINE_KEY):
        name = headers.get("x-lwe-table", "").strip()
        if name:
            return name
    if PROXY_SECRET and not secrets.compare_digest(headers.get("x-lwe-proxy-key", ""), PROXY_SECRET):
        raise NoTable(401, "Requests must come through the sign-in proxy")
    name = headers.get(USER_HEADER, "").strip()
    if not name:
        raise NoTable(401, "Not signed in")
    return name


async def forward(request: Request, name: str, path: str) -> Response:
    try:
        t = await tables.ready(name)
    except RuntimeError as e:
        log.exception("Could not start a table")
        return JSONResponse({"detail": str(e)}, 503)
    headers = {k: v for k, v in request.headers.items() if k.lower() not in DROP_REQUEST}
    body = request.stream() if request.method not in ("GET", "HEAD") else None
    req = tables.client.build_request(request.method, t.url + path, params=request.query_params, headers=headers,
                                      content=body)
    try:
        r = await tables.client.send(req, stream=True)
    except httpx.HTTPError as e:
        return JSONResponse({"detail": f"The table didn't answer: {e}"}, 502)
    out = {k: v for k, v in r.headers.items() if k.lower() not in DROP_RESPONSE}
    return StreamingResponse(r.aiter_raw(), status_code=r.status_code, headers=out, background=BackgroundTask(r.aclose))


async def pipe_socket(ws: WebSocket, name: str, query: str) -> None:
    try:
        t = await tables.ready(name)
    except RuntimeError:
        await ws.close(code=1011)
        return
    await ws.accept()
    t.sockets += 1
    try:
        async with websockets.connect(f"ws://127.0.0.1:{t.port}/ws?{query}", max_size=None) as up:
            async def down() -> None:
                async for msg in up:
                    await ws.send_text(msg) if isinstance(msg, str) else await ws.send_bytes(msg)

            async def upward() -> None:
                while True:
                    m = await ws.receive()
                    if m["type"] == "websocket.disconnect":
                        return
                    if m.get("text") is not None:
                        await up.send(m["text"])
                    elif m.get("bytes") is not None:
                        await up.send(m["bytes"])

            tasks = [asyncio.create_task(down()), asyncio.create_task(upward())]
            _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for p in pending:
                p.cancel()
    except (WebSocketDisconnect, websockets.ConnectionClosed, OSError):
        pass
    finally:
        t.sockets -= 1
        t.last_used = time.time()
        with contextlib.suppress(RuntimeError):
            await ws.close()


# =============================================================================== DM port
def dm_app() -> FastAPI:
    app = FastAPI(title="VTT gateway (DM)", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/gateway/health")
    async def health() -> dict[str, Any]:
        return {"ok": True}

    @app.get("/gateway/screen")
    async def screen(request: Request) -> Response:
        try:
            name = dm_table(request.headers)
        except NoTable as e:
            return JSONResponse({"detail": e.detail}, e.status)
        return JSONResponse(_screen_info(name))

    @app.post("/gateway/screen/rotate")
    async def rotate(request: Request) -> Response:
        try:
            name = dm_table(request.headers)
        except NoTable as e:
            return JSONResponse({"detail": e.detail}, e.status)
        return JSONResponse(_screen_info(name, rotate=True))

    @app.websocket("/ws")
    async def socket(ws: WebSocket) -> None:
        try:
            name = dm_table(ws.headers)
        except NoTable:
            await ws.close(code=1008)
            return
        await pipe_socket(ws, name, str(ws.url.query))

    async def _pool(request: Request, what: str, file: str, field: str, keep) -> Response:
        """An engine's list of helper machines' services, kept here for every table's process: only the engine (its
        key) may set it."""
        given = request.headers.get("X-LWE-Engine-Key", "")
        if not (ENGINE_KEY and secrets.compare_digest(given, ENGINE_KEY)):
            return JSONResponse({"detail": f"Only the engine sets the {what}"}, 403)
        import json
        import time
        from .tables import DATA_DIR
        try:
            body = await request.json()
        except ValueError:
            return JSONResponse({"detail": "Not JSON"}, 422)
        kept = keep([s for s in (body.get(field) or []) if isinstance(s, dict) and isinstance(s.get("url"), str)
                     and s["url"].startswith(("http://", "https://"))])
        p = DATA_DIR / file
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".part")
        tmp.write_text(json.dumps({"at": time.time(), field: kept}), encoding="utf-8")
        os.replace(tmp, p)
        return JSONResponse({field: len(kept)})

    @app.put("/api/comfy-pool")
    async def comfy_pool(request: Request) -> Response:
        """Helper machines' ComfyUI (#143)."""
        return await _pool(request, "ComfyUI pool", "comfy_pool.json", "servers", lambda ss: [
            {"url": s["url"].rstrip("/"), "name": str(s.get("name") or "")[:60],
             "models": s.get("models") if isinstance(s.get("models"), dict) else None} for s in ss])

    @app.put("/api/battlemap-pool")
    async def battlemap_pool(request: Request) -> Response:
        """Helper machines' battle-map workers (#158), with their keys: the file stays in the gateway's data."""
        return await _pool(request, "battle-map pool", "battlemap_pool.json", "workers", lambda ws: [
            {"url": w["url"].rstrip("/"), "name": str(w.get("name") or "")[:60], "key": str(w.get("key") or "")[:200]}
            for w in ws])

    @app.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"])
    async def anything(path: str, request: Request) -> Response:
        try:
            name = dm_table(request.headers)
        except NoTable as e:
            if path == "api/health":  # the container healthcheck
                return JSONResponse({"status": "ok", "gateway": True})
            return JSONResponse({"detail": e.detail}, e.status)
        return await forward(request, name, "/" + path)

    return app


def _screen_info(name: str, rotate: bool = False) -> dict[str, Any]:
    key = tables.screen_key(name, rotate=rotate)
    return {"table": name, "url": f"{SCREEN_URL}/join/{key}" if SCREEN_URL else f"/join/{key}"}


# =============================================================================== screen port
TABLE_ONLY = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Table screen</title><body style="font:16px system-ui;background:#0b0d12;color:#cbd5e1;display:grid;
place-items:center;height:100vh;margin:0;text-align:center"><div><h1 style="font-weight:600">Table screen</h1>
<p>Open the <b>player screen link</b> from your DM screen on this device.</p></div></body>"""


def screen_app() -> FastAPI:
    app = FastAPI(title="VTT gateway (table screen)", docs_url=None, redoc_url=None, openapi_url=None)

    def table_for(request_or_ws) -> str | None:
        return tables.by_key(request_or_ws.cookies.get(COOKIE, ""))

    @app.get("/join/{key}")
    async def join(key: str, request: Request) -> Response:
        if not tables.by_key(key):
            return HTMLResponse(TABLE_ONLY, 404)
        r = RedirectResponse("/table", 303)
        secure = request.url.scheme == "https"  # behind the proxy too (proxy_headers)
        r.set_cookie(COOKIE, key, max_age=400 * 86400, httponly=True, samesite="lax", secure=secure)
        return r

    @app.websocket("/ws")
    async def socket(ws: WebSocket) -> None:
        name = table_for(ws)
        if not name:
            await ws.close(code=1008)
            return
        await pipe_socket(ws, name, "role=table")  # whatever it asked for: the table never gets DM messages

    @app.get("/{path:path}")
    async def page(path: str, request: Request) -> Response:
        name = table_for(request)
        if not name:
            return HTMLResponse(TABLE_ONLY, 403)
        if path in ("", "dm") or path.startswith("dm/"):
            return RedirectResponse("/table", 303)
        if path.startswith(("api/", "docs", "openapi", "redoc", "gateway/")):
            return JSONResponse({"detail": "Not on the table screen"}, 404)
        return await forward(request, name, "/" + path)

    return app
