"""Town plans as library maps: render a Watabou generator link to a PNG in headless Chromium.

The world engine links settlements to Watabou's Medieval Fantasy City Generator and Village Generator the way Azgaar's
map generator does (``backend/atlas/townplan.py``). Those generators only draw in a browser (one OpenFL canvas), so
saving a plan means opening the link in headless Chromium (``CHROMIUM_BIN``) over the DevTools protocol and
capturing the page: the full plan with its title, district names, compass and scale bar. The generator's own "Menu"
button, drawn into the same canvas in the top-right corner, is painted over with the colours around it.

Only https://watabou.github.io/ links are rendered.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import shutil
import socket
import tempfile
from typing import Awaitable, Callable
from urllib.parse import urlparse

import httpx
import websockets
from PIL import Image, ImageStat

Report = Callable[[str, float, str], Awaitable[None]]

ALLOWED_HOST = "watabou.github.io"
ALLOWED_PATHS = ("/city-generator/", "/village-generator/", "/dwellings/")
VIEW = (1920, 1080)   # CSS px: 16:9 like the table
SCALE = 1.5           # device pixels per CSS px: a 2880 x 1620 picture
MENU_BOX = (70, 44)   # CSS px from the top-right corner covering the generator's "Menu" button
SETTLE_S = 5.0        # after the page has loaded, time for the generator to draw
TIMEOUT_S = 90.0


class PlanError(RuntimeError):
    pass


def check_url(url: str) -> str:
    u = urlparse(url)
    if u.scheme != "https" or u.hostname != ALLOWED_HOST or not u.path.startswith(ALLOWED_PATHS):
        raise PlanError("Only Watabou's city, village and dwelling generator links can be saved as plans")
    return url


def chromium() -> str:
    exe = os.environ.get("CHROMIUM_BIN") or shutil.which("chromium") or shutil.which("chromium-browser") \
        or shutil.which("google-chrome")
    if not exe:
        raise PlanError("Saving town plans needs Chromium in the VTT container (CHROMIUM_BIN)")
    return exe


def cover_menu(png: bytes, scale: float = SCALE) -> bytes:
    """Paint over the generator's Menu button (top-right) with the median colour of the strip just around it."""
    img = Image.open(io.BytesIO(png)).convert("RGB")
    w, _ = img.size
    bw, bh = int(MENU_BOX[0] * scale), int(MENU_BOX[1] * scale)
    box = (w - bw, 0, w, bh)
    pad = int(8 * scale)
    ring = [img.crop((w - bw - pad, 0, w - bw, bh + pad)), img.crop((w - bw - pad, bh, w, bh + pad))]
    colours = [ImageStat.Stat(r).median for r in ring]
    fill = tuple(int(sorted(c[i] for c in colours)[len(colours) // 2]) for i in range(3))
    img.paste(fill, box)
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def render(url: str, report: Report | None = None) -> bytes:
    """The plan at ``url`` as a PNG (VIEW x SCALE), Menu button painted over."""
    check_url(url)
    exe = chromium()
    report = report or (lambda *_: asyncio.sleep(0))
    port = _free_port()
    profile = tempfile.mkdtemp(prefix="plan-chromium-")
    proc = await asyncio.create_subprocess_exec(
        exe, "--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--hide-scrollbars", "--mute-audio",
        "--use-angle=swiftshader", "--enable-unsafe-swiftshader", f"--remote-debugging-port={port}",
        f"--user-data-dir={profile}", "about:blank",
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    try:
        return await asyncio.wait_for(_capture(port, url, report), TIMEOUT_S)
    except asyncio.TimeoutError as e:
        raise PlanError("The plan took too long to draw") from e
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        shutil.rmtree(profile, ignore_errors=True)


async def _capture(port: int, url: str, report: Report) -> bytes:
    await report("starting", 0.1, "Opening the generator")
    target = None
    async with httpx.AsyncClient() as http:
        for _ in range(100):
            try:
                pages = (await http.get(f"http://127.0.0.1:{port}/json", timeout=2)).json()
                target = next((t for t in pages if t.get("type") == "page"), None)
                if target:
                    break
            except (httpx.HTTPError, ValueError):
                pass
            await asyncio.sleep(0.2)
    if not target:
        raise PlanError("Chromium didn't start")
    async with websockets.connect(target["webSocketDebuggerUrl"], max_size=None) as ws:
        ids = iter(range(1, 10**6))
        loaded = asyncio.Event()

        async def call(method: str, **params):
            i = next(ids)
            await ws.send(json.dumps({"id": i, "method": method, "params": params}))
            while True:
                msg = json.loads(await ws.recv())
                if msg.get("method") == "Page.loadEventFired":
                    loaded.set()
                if msg.get("id") == i:
                    if "error" in msg:
                        raise PlanError(f"{method}: {msg['error'].get('message')}")
                    return msg.get("result", {})

        await call("Emulation.setDeviceMetricsOverride", width=VIEW[0], height=VIEW[1], deviceScaleFactor=SCALE,
                   mobile=False)
        await call("Page.enable")
        await call("Page.navigate", url=url)
        await report("drawing", 0.4, "Drawing the plan")
        for _ in range(150):  # up to ~30 s for the load event (the generator script is ~1 MB)
            if loaded.is_set():
                break
            try:
                msg = json.loads(await asyncio.wait_for(ws.recv(), 0.2))
                if msg.get("method") == "Page.loadEventFired":
                    loaded.set()
            except asyncio.TimeoutError:
                pass
        await asyncio.sleep(SETTLE_S)
        canvas = await call("Runtime.evaluate", expression="document.querySelectorAll('canvas').length",
                            returnByValue=True)
        if not (canvas.get("result") or {}).get("value"):
            raise PlanError("The generator didn't draw a plan")
        await report("saving", 0.85, "Saving the plan")
        shot = await call("Page.captureScreenshot", format="png")
    return cover_menu(base64.b64decode(shot["data"]))


async def save_plan(db, *, url: str, title: str, tags: list[str] | None, report: Report) -> dict:
    """Render the plan and add it to the library (source "plan"; shown whole on the table, no battle grid)."""
    from . import flows
    from ..config import settings
    png = await render(url, report)
    asset_id = flows.new_id()
    path = settings.maps_dir / f"{asset_id}.png"
    await asyncio.to_thread(path.write_bytes, png)
    tags = list(dict.fromkeys([*(tags or []), "lwe-plan"]))
    return await asyncio.to_thread(
        flows.register_asset, db, asset_id=asset_id, still=None, media_file=path, title=title[:80], source="plan",
        description=f"Town plan from Watabou's generators: {url}", tags=tags)

