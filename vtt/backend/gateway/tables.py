"""The per-DM VTT processes: started on first use, stopped when idle, restarted if they die."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

log = logging.getLogger("vtt.gateway")


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


DATA_DIR = Path(os.environ.get("DATA_DIR") or "/data")
APP_DIR = Path(__file__).resolve().parents[1]  # vtt/backend, where `app.main` lives
FIRST_PORT = _int("GATEWAY_CHILD_PORT", 9100)
IDLE_MINUTES = _int("GATEWAY_IDLE_MINUTES", 120)
# The table that keeps using DATA_DIR itself (a single-DM install's existing library), if any
LEGACY_TABLE = os.environ.get("GATEWAY_LEGACY_TABLE", "").strip()


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return (s or "user")[:40]


@dataclass
class Table:
    name: str
    port: int
    proc: asyncio.subprocess.Process | None = None
    last_used: float = field(default_factory=time.time)
    sockets: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def data_dir(self) -> Path:
        if LEGACY_TABLE and self.name == LEGACY_TABLE:
            return DATA_DIR
        return DATA_DIR / "tables" / slugify(self.name)

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.returncode is None


class Tables:
    def __init__(self) -> None:
        self._tables: dict[str, Table] = {}
        self._next_port = FIRST_PORT
        self._keys_path = DATA_DIR / "screen_keys.json"
        self._client = httpx.AsyncClient(timeout=None)

    # ------------------------------------------------------------- screen keys
    def _keys(self) -> dict[str, str]:
        try:
            return json.loads(self._keys_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save_keys(self, keys: dict[str, str]) -> None:
        self._keys_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._keys_path.with_suffix(".part")
        tmp.write_text(json.dumps(keys, indent=1), encoding="utf-8")
        os.replace(tmp, self._keys_path)

    def screen_key(self, name: str, rotate: bool = False) -> str:
        keys = self._keys()
        if rotate or name not in keys:
            keys[name] = secrets.token_urlsafe(18)
            self._save_keys(keys)
        return keys[name]

    def by_key(self, key: str) -> str | None:
        if not key:
            return None
        return next((n for n, k in self._keys().items() if secrets.compare_digest(k, key)), None)

    # ---------------------------------------------------------------- processes
    def get(self, name: str) -> Table:
        t = self._tables.get(name)
        if t is None:
            t = self._tables[name] = Table(name, self._next_port)
            self._next_port += 1
        t.last_used = time.time()
        return t

    async def ready(self, name: str) -> Table:
        """The table's VTT, started (and waited for) if it isn't running."""
        t = self.get(name)
        if t.running:
            return t
        async with t.lock:
            if t.running:
                return t
            t.data_dir.mkdir(parents=True, exist_ok=True)
            env = {**os.environ, "DATA_DIR": str(t.data_dir), "WATCH_INBOX": os.environ.get("TABLE_WATCH_INBOX", "false"),
                   "COMFY_POOL_FILE": str(DATA_DIR / "comfy_pool.json"),
                   "BATTLEMAP_POOL_FILE": str(DATA_DIR / "battlemap_pool.json")}  # one pool for every table (#143)
            log.info("Starting the VTT for %s on :%s (%s)", name, t.port, t.data_dir)
            t.proc = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(t.port),
                cwd=str(APP_DIR), env=env)
            for _ in range(240):  # up to a minute
                if t.proc.returncode is not None:
                    raise RuntimeError(f"The VTT for {name} exited with {t.proc.returncode}")
                try:
                    r = await self._client.get(t.url + "/api/health", timeout=2)
                    if r.status_code == 200:
                        return t
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.25)
            raise RuntimeError(f"The VTT for {name} didn't start")

    async def _busy(self, t: Table) -> bool:
        """Jobs still painting (a stopped VTT marks them failed on its next start)."""
        try:
            r = await self._client.get(t.url + "/api/jobs", timeout=5)
            return any(j.get("status") in ("queued", "running") for j in r.json())
        except (httpx.HTTPError, ValueError):
            return False

    async def reap(self) -> None:
        """Stop VTTs nobody has used for GATEWAY_IDLE_MINUTES (they start again on the next visit)."""
        while True:
            await asyncio.sleep(300)
            if IDLE_MINUTES <= 0:
                continue
            for t in list(self._tables.values()):
                idle = time.time() - t.last_used > IDLE_MINUTES * 60
                if t.running and idle and t.sockets == 0 and not await self._busy(t):
                    log.info("Stopping the idle VTT for %s", t.name)
                    await self._stop(t)

    async def _stop(self, t: Table) -> None:
        if not t.running:
            return
        t.proc.terminate()
        try:
            await asyncio.wait_for(t.proc.wait(), 20)
        except asyncio.TimeoutError:
            t.proc.kill()
            await t.proc.wait()

    async def stop_all(self) -> None:
        await asyncio.gather(*(self._stop(t) for t in self._tables.values()), return_exceptions=True)
        await self._client.aclose()

    @property
    def client(self) -> httpx.AsyncClient:
        return self._client


tables = Tables()
