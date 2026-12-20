"""Baseline screenshots of every screen (#237): engine and tabletop, desktop and phone. Usage: python scripts/ui_baseline.py <out dir> (ENGINE, TABLE: the two apps' addresses). Needs `pip install playwright` + its Chromium."""
import os, sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright

OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
ENGINE = os.environ.get("ENGINE", "http://localhost:5173")
TABLE = os.environ.get("TABLE", "http://localhost:8080")
SCREENS = [
    ("session", f"{ENGINE}/#/session", None),
    ("play-briefing", f"{ENGINE}/#/play", None),
    ("play-new-forecast", f"{ENGINE}/#/play/new", None),
    ("world-atlas", f"{ENGINE}/#/world", "atlas"),
    ("world-card-place", f"{ENGINE}/#/world/place/Location/greywater", "atlas"),
    ("world-card-person", f"{ENGINE}/#/world/place/Character/sela-marrow", "atlas"),
    ("card-page", f"{ENGINE}/#/card/Location/greywater", None),
    ("codex-people", f"{ENGINE}/#/codex/people", None),
    ("codex-places", f"{ENGINE}/#/codex/places", None),
    ("codex-factions", f"{ENGINE}/#/codex/factions", None),
    ("library-ingest", f"{ENGINE}/#/library", None),
    ("library-homebrew", f"{ENGINE}/#/library/homebrew", None),
    ("assistant", f"{ENGINE}/#/assistant", None),
    ("history", f"{ENGINE}/#/history", None),
    ("new-world", f"{ENGINE}/#/new", None),
    ("machines", f"{ENGINE}/#/machines", None),
    ("palette", f"{ENGINE}/#/play", "palette"),
    ("tabletop-home", f"{TABLE}/", None),
    ("tabletop-dm", f"{TABLE}/dm", None),
    ("tabletop-table", f"{TABLE}/table", None),
]
SIZES = {"desktop": dict(viewport={"width": 1440, "height": 900}),
         "phone": dict(viewport={"width": 390, "height": 844}, device_scale_factor=3, is_mobile=True, has_touch=True)}

with sync_playwright() as p:
    browser = p.chromium.launch(args=["--use-gl=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"])
    for size, opts in SIZES.items():
        ctx = browser.new_context(**opts)
        for name, url, extra in SCREENS:
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url, wait_until="networkidle", timeout=60000)
            time.sleep(6 if extra == "atlas" else 2)
            if extra == "palette":
                page.keyboard.press("Control+k"); time.sleep(0.5); page.keyboard.type("grey"); time.sleep(1.5)
            page.screenshot(path=str(OUT / f"{size}-{name}.png"), full_page=extra not in ("atlas", "palette"))
            print(size, name, "errors:" if errors else "ok", "; ".join(errors)[:200])
            page.close()
        ctx.close()
    browser.close()
