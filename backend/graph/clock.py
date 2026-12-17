"""Today in a world: the party's day, kept apart from the last day canon holds facts for.

A forecast merged or cherry-picked into canon brings the world's moves past the session (an envoy arriving in ten
days, news on its way), so canon's ``max_day`` runs ahead of the table. The ``WorldClock/main`` meta doc holds
today; ``WorldView.today()`` reads it (``max_day`` when a world has none). The DM sets it (the calendar dialog, the
atlas's *Make this today*); taking in a session's forecast moves it on to the session's last day.
"""
from __future__ import annotations

from graph.store import MAIN
from graph.world import WorldView

DOC_ID = "WorldClock/main"


def set_today(store, day: int, message: str | None = None) -> int:
    """Today is ``day`` on canon (one ``[dm]`` commit; nothing if it already is)."""
    day = int(day)
    old = store.get(DOC_ID, MAIN)
    if old and int(old.get("today", -10**9)) == day:
        return day
    store.upsert([{"@type": "WorldClock", "@id": DOC_ID, "uid": "main", "today": day}], MAIN,
                 message or f"[dm] Today is day {day}")
    return day


def after_session(store, run: dict | None) -> int | None:
    """Canon took in a forecast: today moves on to the session's last day (the party's), never back. ``run`` is
    ``load_run``'s record (its request holds ``end_day``); without one today stays as it was."""
    end = ((run or {}).get("report") or {}).get("request", {}).get("end_day")
    if end is None:
        return None
    now = WorldView(store.all_documents(MAIN)).today()
    clock = store.get(DOC_ID, MAIN)
    if clock and now >= end:
        return now
    return set_today(store, max(end, now) if clock else end,
                     f"[forecast] Today is day {max(end, now) if clock else end}, the session's last day")
