"""main.SlowLog: API requests slower than SLOW_S to their first byte are logged, others not."""
import asyncio
import logging
import time

import main


def _run(slow_s, wait, caplog, path="/api/world/codex"):
    async def app(scope, receive, send):
        time.sleep(wait)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    async def send(message):
        pass

    main.SLOW_S = slow_s
    with caplog.at_level(logging.WARNING, logger="lwe"):
        asyncio.run(main.SlowLog(app)({"type": "http", "path": path, "method": "GET"}, None, send))
    return [r.getMessage() for r in caplog.records if "slow request" in r.getMessage()]


def test_a_slow_request_is_logged_and_a_quick_one_is_not(caplog, monkeypatch):
    monkeypatch.setattr(main, "SLOW_S", main.SLOW_S)
    got = _run(0.01, 0.03, caplog)
    assert len(got) == 1 and got[0].startswith("slow request GET /api/world/codex") and got[0].endswith("(200)")
    caplog.clear()
    assert not _run(5, 0, caplog)
    assert not _run(0.01, 0.03, caplog, path="/assets/x.js")  # only the API
