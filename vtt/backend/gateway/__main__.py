"""``python -m gateway``: the DM and table-screen listeners in one process (see the package docstring)."""

from __future__ import annotations

import asyncio
import logging
import os

import uvicorn

from .proxy import dm_app, screen_app
from .tables import tables

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


async def main() -> None:
    servers = [
        uvicorn.Server(uvicorn.Config(dm_app(), host="0.0.0.0", port=int(os.environ.get("GATEWAY_PORT", 8000)),
                                      proxy_headers=True, forwarded_allow_ips="*", log_level="info")),
        uvicorn.Server(uvicorn.Config(screen_app(), host="0.0.0.0",
                                      port=int(os.environ.get("GATEWAY_SCREEN_PORT", 8001)),
                                      proxy_headers=True, forwarded_allow_ips="*", log_level="info")),
    ]
    reaper = asyncio.create_task(tables.reap())
    try:
        await asyncio.gather(*(s.serve() for s in servers))
    finally:
        reaper.cancel()
        await tables.stop_all()


if __name__ == "__main__":
    asyncio.run(main())
