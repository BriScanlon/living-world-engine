"""A world's calendar: the engine counts in-world days (0, 1, ... and negative for the past); the calendar names them.

A year is its months and festival days in order (a festival with ``after = -1`` opens the year, ``after = i`` falls
after month ``i``). ``year_start_day`` is an engine day on which a year begins (any year's first day: dates repeat
every year's length either way), ``year`` the number of that year (``None``: the world's years aren't counted, so
dates show without one) and ``era`` what follows it ("1493 AR"). Stored as one ``Calendar`` meta doc on ``main``;
a world without one shows plain day numbers. The frontend has the same date arithmetic (``frontend/src/calendar.ts``).
"""
from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field, model_validator

DOC_ID = "Calendar/main"


class Month(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    days: int = Field(ge=1, le=100)
    folk: str | None = Field(default=None, max_length=40)  # the name common folk use ("Hearthfrost" for Novis)


class Festival(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    after: int = Field(ge=-1)  # month index it follows; -1 = the year's first day(s), before the first month
    days: int = Field(default=1, ge=1, le=30)


class Calendar(BaseModel):
    months: list[Month] = Field(min_length=1, max_length=30)
    festivals: list[Festival] = Field(default_factory=list, max_length=30)
    year_start_day: int = 0
    year: int | None = None
    era: str | None = Field(default=None, max_length=30)

    @model_validator(mode="after")
    def _festivals_fit(self) -> "Calendar":
        for f in self.festivals:
            if f.after >= len(self.months):
                raise ValueError(f"{f.name} falls after month {f.after + 1}, but there are only {len(self.months)}")
        return self

    def parts(self) -> list[tuple[str, int, int | Festival]]:
        """The year in order: (kind, length, month index | festival)."""
        out: list[tuple[str, int, int | Festival]] = [("festival", f.days, f) for f in self.festivals if f.after == -1]
        for i, m in enumerate(self.months):
            out.append(("month", m.days, i))
            out += [("festival", f.days, f) for f in self.festivals if f.after == i]
        return out

    def length(self) -> int:
        return sum(n for _, n, _ in self.parts())


# A ready-made year to start from: twelve months of 30 days and five festival days (the Midwinter Solstice opening
# the year, the equinoxes, Midsummer, Harvest Home), 365 days with no leap years. The DM renames everything.
PRESET = Calendar(
    months=[Month(name=n, days=30) for n in (
        "Hearthfrost", "Deepsnow", "Thaw", "Seedtide", "Greening", "Highsun",
        "Firemonth", "Harvest", "Vintage", "Leaffall", "Weeping Fog", "Longnight")],
    festivals=[Festival(name="Midwinter Solstice", after=-1), Festival(name="Spring Equinox", after=2),
               Festival(name="Midsummer", after=5), Festival(name="Harvest Home", after=7),
               Festival(name="Autumn Equinox", after=8)],
)


def date_of(cal: Calendar, day: int) -> dict[str, Any]:
    """Engine ``day`` as a date: ``year`` (None if uncounted), ``month`` index and ``date`` (1-based) or
    ``festival`` (its name, and ``date`` = which of its days), and ``text`` ("19 Weeping Fog, 1493 AR")."""
    n = cal.length()
    years, into = divmod(day - cal.year_start_day, n)
    year = cal.year + years if cal.year is not None else None
    out: dict[str, Any] = {"day": day, "year": year, "month": None, "festival": None, "date": 1}
    for kind, length, what in cal.parts():
        if into < length:
            out["date"] = into + 1
            if kind == "month":
                out["month"] = what
                text = f"{into + 1} {cal.months[what].name}"  # type: ignore[index]
            else:
                out["festival"] = what.name  # type: ignore[union-attr]
                text = what.name if length == 1 else f"{what.name}, day {into + 1}"  # type: ignore[union-attr]
            break
        into -= length
    if year is not None:
        text += f", {year}" + (f" {cal.era}" if cal.era else "")
    out["text"] = text
    return out


def anchor(cal: Calendar, day: int, *, month: int | None = None, festival: str | None = None, date: int = 1,
           year: int | None = None) -> Calendar:
    """The calendar moved so that engine ``day`` is ``date`` of ``month`` (an index), or of the festival named
    ``festival``, in ``year`` (None: years uncounted). Months, festivals and era stay as they are."""
    start = 0
    for kind, length, what in cal.parts():
        if (kind == "month" and what == month) or (kind == "festival" and festival is not None
                                                     and what.name == festival):  # type: ignore[union-attr]
            if not 1 <= date <= length:
                raise ValueError(f"That month or festival has {length} day{'s' if length != 1 else ''}, not {date}")
            break
        start += length
    else:
        raise ValueError("Choose a month or festival of this calendar")
    return cal.model_copy(update={"year_start_day": day - (start + date - 1), "year": year})


def load(store, branch: str = "main") -> Calendar | None:
    """The world's calendar, or None (plain day numbers)."""
    docs = store.all_documents(branch, doc_type="Calendar")
    return Calendar.model_validate_json(docs[0]["data"]) if docs else None


def save(store, cal: Calendar, message: str = "[dm] Calendar", today: int | None = None) -> None:
    """Save the calendar; with ``today``, the world's clock (graph.clock) too, in the same commit."""
    docs = [{"@type": "Calendar", "@id": DOC_ID, "uid": "main", "data": json.dumps(cal.model_dump())}]
    if today is not None:
        docs.append({"@type": "WorldClock", "@id": "WorldClock/main", "uid": "main", "today": int(today)})
    store.upsert(docs, "main", message)


def remove(store) -> None:
    if load(store):
        store.delete([DOC_ID], "main", "[dm] Calendar removed: plain day numbers")
