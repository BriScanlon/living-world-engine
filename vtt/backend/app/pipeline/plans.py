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
import logging
import os
import shutil
import socket
import tempfile
from pathlib import Path
from typing import Awaitable, Callable
from urllib.parse import urlparse

import httpx
import websockets
from PIL import Image, ImageDraw, ImageFont, ImageStat

Report = Callable[[str, float, str], Awaitable[None]]
log = logging.getLogger(__name__)

ALLOWED_HOST = "watabou.github.io"
ALLOWED_PATHS = ("/city-generator/", "/village-generator/", "/dwellings/")
VIEW = (1920, 1080)   # CSS px: 16:9 like the table
SCALE = 1.5           # device pixels per CSS px: a 2880 x 1620 picture
MENU_BOX = (70, 44)   # CSS px from the top-right corner covering the generator's "Menu" button
SETTLE_S = 5.0        # after the page has loaded, time for the generator to draw
DRAW_WAIT_S = 30.0    # then up to this long for a big city's roofs to appear
TIMEOUT_S = 240.0  # a big city is drawn up to three times (each up to SETTLE_S + DRAW_WAIT_S), then opened for its geometry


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
    return (await render_plan(url, report, data=False))[0]


async def render_plan(url: str, report: Report | None = None, *, data: bool = True) -> tuple[bytes, dict | None]:
    """The plan's picture and, from the City Generator, its geometry (its own "Export as JSON": GeoJSON in metres,
    x east, y north, origin the town square). The geometry is None when it can't be had: the picture still counts."""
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
        return await asyncio.wait_for(_capture(port, url, report, data and "/city-generator/" in url), TIMEOUT_S)
    except asyncio.TimeoutError as e:
        raise PlanError("The plan took too long to draw") from e
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        shutil.rmtree(profile, ignore_errors=True)


async def _capture(port: int, url: str, report: Report, want_data: bool) -> tuple[bytes, dict | None]:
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

        async def draw(view: tuple[int, int], scale: float) -> bytes:
            """Open the generator in a window this size and capture it once it has drawn."""
            loaded.clear()
            await call("Emulation.setDeviceMetricsOverride", width=view[0], height=view[1], deviceScaleFactor=scale,
                       mobile=False)
            await call("Page.navigate", url=url)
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
            # a big city (a capital of 80,000) is still being drawn after SETTLE_S: wait for its roofs
            for _ in range(int(DRAW_WAIT_S / 2)):
                shot = base64.b64decode((await call("Page.captureScreenshot", format="png"))["data"])
                if drawn(shot):
                    return shot
                await asyncio.sleep(2)
            raise PlanError("The generator didn't finish drawing the plan")

        await call("Page.enable")
        await report("drawing", 0.4, "Drawing the plan")
        shot, scale = await draw(VIEW, SCALE), SCALE
        # Watabou fits the city to the window's width: a big city that runs north-south spills off a wide frame, so
        # draw it again in a squarer, then an upright, window. (Resizing a drawn page re-fits the city but loses
        # the sea, and it ignores a scripted mouse wheel, so each try is a fresh load.)
        for view, s in REFRAMES:
            if not runs_off(shot):
                break
            await report("drawing", 0.6, "The city is too big for the frame: drawing it again, further out")
            shot, scale = await draw(view, s), s
        geometry = None
        if want_data:
            await report("drawing", 0.75, "Taking the plan's streets and buildings")
            try:
                await draw(MENU_VIEW, 1.0)
                geometry = await _export_json(call)
            except (PlanError, ValueError, KeyError) as e:  # the picture still counts without it
                log.warning("No geometry from %s: %s", url, e)
        await report("saving", 0.85, "Saving the plan")
    return cover_menu(shot, scale), geometry


# The generator's own menu, in CSS px from the top-right corner of a MENU_VIEW window: Menu, its "Export as" row,
# and the submenu that opens to the left of it (PNG, SVG, JSON)
MENU_VIEW = (1600, 900)
MENU_BUTTON, EXPORT_ROW, SUBMENU_X, JSON_ROW = (35, 20), 145, 165, 205
CATCH_DOWNLOAD = """(() => { window.__lwe = []; const keep = (a) => window.__lwe.push(a.href);
  HTMLAnchorElement.prototype.click = function () { keep(this); };
  const d = HTMLElement.prototype.dispatchEvent;
  HTMLAnchorElement.prototype.dispatchEvent = function (e) {
    if (e.type === 'click') { keep(this); return true; } return d.call(this, e); };
  return true; })()"""
READ_DOWNLOAD = """(async () => { const h = (window.__lwe || [])[0];
  return h ? await (await fetch(h)).text() : null; })()"""


async def _export_json(call) -> dict:
    """Click Menu > Export as > JSON (the mouse goes left into the submenu, then down, as a submenu needs) with the
    page's downloads caught, and return the file."""
    w = MENU_VIEW[0]
    await call("Runtime.evaluate", expression=CATCH_DOWNLOAD, returnByValue=True)

    async def mouse(kind: str, x: float, y: float) -> None:
        extra = {"button": "left", "clickCount": 1} if kind != "mouseMoved" else {}
        await call("Input.dispatchMouseEvent", type=kind, x=x, y=y, **extra)

    async def click(x: float, y: float) -> None:
        await mouse("mouseMoved", x, y)
        await mouse("mousePressed", x, y)
        await mouse("mouseReleased", x, y)

    await click(w - MENU_BUTTON[0], MENU_BUTTON[1])
    await asyncio.sleep(1.0)
    for x in (w - 100, w - 60, w - 15):
        await mouse("mouseMoved", x, EXPORT_ROW)
    await asyncio.sleep(1.5)
    for x, y in ((w - 100, EXPORT_ROW), (w - SUBMENU_X, EXPORT_ROW), (w - SUBMENU_X, (EXPORT_ROW + JSON_ROW) / 2),
                 (w - SUBMENU_X, JSON_ROW)):
        await mouse("mouseMoved", x, y)
    await asyncio.sleep(0.5)
    await click(w - SUBMENU_X, JSON_ROW)
    for _ in range(20):
        await asyncio.sleep(0.5)
        r = await call("Runtime.evaluate", expression=READ_DOWNLOAD, awaitPromise=True, returnByValue=True)
        text = (r.get("result") or {}).get("value")
        if text:
            data = json.loads(text)
            values = next((f for f in data.get("features", []) if f.get("id") == "values"), {})
            if values.get("generator") != "mfcg":
                raise PlanError("The export wasn't a city plan")
            return data
    raise PlanError("The generator's menu didn't give a plan (its menu may have moved)")


# squarer windows for cities too big for the 16:9 frame; at 1.5x a 2430 px square the software renderer drops the
# sea (the plan's biggest shape), so these draw at 1.25x
REFRAMES = [((1620, 1620), 1.25), ((1215, 1620), 1.25)]
EDGE = 0.012          # of the picture's width: the strip along each edge that should be clear of the city


def drawn(png: bytes) -> bool:
    """Whether the plan has been drawn: a page still drawing is bare paper (a line or two). Anything else (roofs,
    fields, water, in any of the generators' styles) differs from the paper's colour."""
    img = Image.open(io.BytesIO(png)).convert("L")
    img.thumbnail((400, 400))
    hist = img.histogram()
    paper = max(range(256), key=lambda v: hist[v])
    other = sum(n for v, n in enumerate(hist) if abs(v - paper) > 12)
    return other > 0.02 * img.width * img.height


EDGE_INSET = 4       # px: the canvas has a 1 px dark line down its right edge
EDGE_DARK = 0.004    # of a strip: even a narrow tongue of the city reaching the edge counts


def runs_off(png: bytes) -> bool:
    """Whether the city's dark roofs reach an edge of the picture (skipping the corners, with the compass and the
    scale bar, and the title in the middle of the top)."""
    img = Image.open(io.BytesIO(png)).convert("L")
    w, h = img.size
    e, i = max(8, int(w * EDGE)), EDGE_INSET
    strips = [img.crop((int(w * .2), i, int(w * .38), e)), img.crop((int(w * .62), i, int(w * .8), e)),
              img.crop((int(w * .2), h - e, int(w * .8), h - i)),
              img.crop((i, int(h * .2), e, int(h * .8))), img.crop((w - e, int(h * .2), w - i, int(h * .8)))]
    for s in strips:
        dark = sum(s.histogram()[:120])  # roofs are dark slate; paper, fields, water and roads are pale
        if dark > EDGE_DARK * s.width * s.height:
            return True
    return False


KEY_WIDTH = 640     # px of the key panel beside a 2880 px plan
KEY_ROWS = 24
INK = (52, 40, 34)  # the plan's own dark lettering
FONT_DIRS = ("/usr/share/fonts/truetype/dejavu", "C:/Windows/Fonts")


def _font(names: tuple[str, ...], size: int):
    for d in FONT_DIRS:
        for n in names:
            try:
                return ImageFont.truetype(str(Path(d) / n), size)
            except OSError:
                continue
    return ImageFont.load_default()


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        test = f"{line} {word}".strip()
        if draw.textlength(test, font=font) <= width or not line:
            line = test
        else:
            lines.append(line)
            line = word
    return lines + ([line] if line else [])


PIN_R = 30  # px: a numbered pin on a 2880 px plan


def _pin(d: ImageDraw.ImageDraw, x: float, y: float, num: str, font, paper: tuple) -> None:
    """A numbered disc in the plan's ink and paper, with a pale halo so it reads over rooftops."""
    r = PIN_R
    d.ellipse((x - r - 5, y - r - 5, x + r + 5, y + r + 5), fill=paper)
    d.ellipse((x - r, y - r, x + r, y + r), fill=(250, 244, 230), outline=INK, width=5)
    d.text((x, y + 1), num, font=font, fill=INK, anchor="mm")


def add_key(png: bytes, legend: dict | None) -> bytes:
    """A numbered key of the town's places down the right of the plan (``{"title", "places": [{"name", "kind",
    "faction", "pin"}]}``), in the plan's own paper colour and serif lettering. A place with a ``pin`` ([x, y] as
    fractions of the plan, set by the DM: Watabou's plan doesn't say where its districts are) also gets its number
    drawn there. No places, no key."""
    places = [p for p in (legend or {}).get("places") or [] if p.get("name")][:KEY_ROWS]
    if not places:
        return png
    plan = Image.open(io.BytesIO(png)).convert("RGB")
    w, h = plan.size
    paper = tuple(int(c) for c in ImageStat.Stat(plan.crop((0, h - 40, 200, h))).median)
    pin_f = _font(("DejaVuSerif-Bold.ttf", "georgiab.ttf", "timesbd.ttf"), 30)
    pd = ImageDraw.Draw(plan)
    for i, p in enumerate(places, 1):
        pin = p.get("pin")
        if pin and len(pin) == 2 and all(0 <= v <= 1 for v in pin):
            _pin(pd, pin[0] * w, pin[1] * h, str(i), pin_f, paper)
    out = Image.new("RGB", (w + KEY_WIDTH, h), paper)
    out.paste(plan, (0, 0))
    d = ImageDraw.Draw(out)
    d.line([(w + 2, 40), (w + 2, h - 40)], fill=INK, width=3)
    serif = ("DejaVuSerif.ttf", "georgia.ttf", "times.ttf")
    title_f, head_f = _font(serif, 64), _font(("DejaVuSerif-Bold.ttf", "georgiab.ttf", "timesbd.ttf"), 34)
    # fonts-dejavu-core has no serif italic: fall back to the upright face, never to PIL's tiny bitmap font
    row_f, small_f = _font(serif, 32), _font(("DejaVuSerif-Italic.ttf", "georgiai.ttf", "timesi.ttf", *serif), 26)
    x, y, inner = w + 48, 56, KEY_WIDTH - 88
    for line in _wrap(d, (legend or {}).get("title") or "Places", title_f, inner):
        d.text((x, y), line, font=title_f, fill=INK)
        y += 76
    d.text((x, y + 4), "PLACES", font=head_f, fill=INK)
    y += 64
    for i, p in enumerate(places, 1):
        num = f"{i}."
        d.text((x, y), num, font=row_f, fill=INK)
        lines = _wrap(d, p["name"], row_f, inner - 56)
        for line in lines:
            d.text((x + 56, y), line, font=row_f, fill=INK)
            y += 40
        sub = ", ".join(t for t in (p.get("kind"), p.get("faction")) if t)
        if sub:
            for line in _wrap(d, sub, small_f, inner - 56):
                d.text((x + 56, y), line, font=small_f, fill=INK)
                y += 32
        y += 14
        if y > h - 120 and i < len(places):
            d.text((x + 56, y), f"... and {len(places) - i} more", font=small_f, fill=INK)
            break
    buf = io.BytesIO()
    out.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def bare_path(asset_id: str) -> Path:
    """The plan as the generator drew it, before pins and key (served at /media/maps/plans/<id>.png)."""
    from ..config import settings
    return settings.maps_dir / "plans" / f"{asset_id}.png"


def _compose(db, asset_id: str, legend: dict | None, *, title: str, description: str, tags: list[str]) -> dict:
    """Draw pins and key over the bare plan into a new file (a new name each time: no stale copies in browsers)
    and point the library map at it."""
    from . import flows
    from ..config import settings
    import time
    out = settings.maps_dir / f"{asset_id}-{int(time.time() * 1000)}.png"
    out.write_bytes(add_key(bare_path(asset_id).read_bytes(), legend))
    old = db.get_asset(asset_id)
    asset = flows.register_asset(db, asset_id=asset_id, still=None, media_file=out, title=title[:80], source="plan",
                                 description=description, tags=tags)
    if old and old.get("media_path") and old["media_path"] != asset["media_path"]:
        (settings.data_dir / old["media_path"]).unlink(missing_ok=True)
    return asset


def geometry_path(asset_id: str) -> Path:
    """The plan's streets and buildings as the generator exported them (served at /media/maps/plans/<id>.json)."""
    return bare_path(asset_id).with_suffix(".json")


async def save_plan(db, *, url: str, title: str, tags: list[str] | None, report: Report,
                    legend: dict | None = None) -> dict:
    """Render the plan (with a key of the town's places and their pins, if given) and add it to the library
    (source "plan"; shown whole on the table, no battle grid). The bare plan is kept for :func:`rekey`."""
    png, geometry = await render_plan(url, report)
    return await asyncio.to_thread(store_plan, db, png=png, geometry=geometry, title=title, tags=tags, legend=legend,
                                   description=f"Town plan from Watabou's generators: {url}")


def store_plan(db, *, png: bytes, geometry: dict | None, title: str, tags: list[str] | None, legend: dict | None,
               description: str) -> dict:
    """Add a plan to the library: its bare picture and geometry kept (for :func:`rekey` and the engine's globe), its
    key and pins drawn over. Used for Watabou's plans and for the engine's own (``POST /api/plans/upload``)."""
    from . import flows
    asset_id = flows.new_id()
    bare = bare_path(asset_id)
    bare.parent.mkdir(parents=True, exist_ok=True)
    bare.write_bytes(png)
    if geometry:
        geometry_path(asset_id).write_text(json.dumps(geometry), "utf-8")
    tags = list(dict.fromkeys([*(tags or []), "lwe-plan"]))
    return _compose(db, asset_id, legend, title=title, description=description, tags=tags)


def rekey(db, asset_id: str, legend: dict | None) -> dict:
    """Redraw a saved plan's pins and key from its bare plan (no new render). KeyError: no such plan;
    PlanError: saved before bare plans were kept."""
    asset = db.get_asset(asset_id)
    if not asset or asset.get("source") != "plan":
        raise KeyError(asset_id)
    if not bare_path(asset_id).exists():
        raise PlanError("This plan was saved before pins could be added: save it again")
    return _compose(db, asset_id, legend, title=asset["title"], description=asset.get("description") or "",
                    tags=asset.get("tags") or [])

