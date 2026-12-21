"""A world's calendar: the engine counts in-world days (0, 1, ... and negative for the past); the calendar names them.

A year is its months and festival days in order (a festival with ``after = -1`` opens the year, ``after = i`` falls
after month ``i``). ``year_start_day`` is an engine day on which a year begins (any year's first day: dates repeat
every year's length either way), ``year`` the number of that year (``None``: the world's years aren't counted, so
dates show without one) and ``era`` what follows it ("1493 AR"). Realms may name the months, festivals and era
their own way (``realms``: same days, other names); ``Dates`` gives the forecast's prompts dates as an agent's own
people say them. Stored as one ``Calendar`` meta doc on ``main``; a world without one shows plain day numbers. The frontend has the same date arithmetic (``frontend/src/calendar.ts``).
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


class RealmNames(BaseModel):
    """How one realm (a Faction) names the year: ``months`` by index and ``festivals`` by the calendar's own festival
    name; a missing or empty name is the calendar's."""
    realm: str = Field(min_length=1)  # Faction id
    months: list[str] = Field(default_factory=list, max_length=30)
    festivals: dict[str, str] = Field(default_factory=dict)
    era: str | None = Field(default=None, max_length=30)


class Calendar(BaseModel):
    months: list[Month] = Field(min_length=1, max_length=30)
    festivals: list[Festival] = Field(default_factory=list, max_length=30)
    year_start_day: int = 0
    year: int | None = None
    era: str | None = Field(default=None, max_length=30)
    realms: list[RealmNames] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _festivals_fit(self) -> "Calendar":
        for f in self.festivals:
            if f.after >= len(self.months):
                raise ValueError(f"{f.name} falls after month {f.after + 1}, but there are only {len(self.months)}")
        seen = set()
        for r in self.realms:
            if r.realm in seen:
                raise ValueError("A realm has two sets of month names")
            seen.add(r.realm)
            if len(r.months) > len(self.months):
                raise ValueError(f"A realm names {len(r.months)} months, but the year has {len(self.months)}")
            for m in r.months:
                if len(m) > 40:
                    raise ValueError(f"Month name too long: {m[:40]}…")
        return self

    def names_of(self, realm: str | None) -> RealmNames | None:
        return next((r for r in self.realms if r.realm == realm), None) if realm else None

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

# The Forgotten Realms' year (Dalereckoning): twelve months of thirty days, five festivals, 365 days. Shieldmeet, the
# leap day after Midsummer every fourth year, isn't kept (this calendar has no leap years).
HARPTOS = Calendar(
    months=[Month(name=n, days=30, folk=f) for n, f in (
        ("Hammer", "Deepwinter"), ("Alturiak", "The Claw of Winter"), ("Ches", "The Claw of the Sunsets"),
        ("Tarsakh", "The Claw of the Storms"), ("Mirtul", "The Melting"), ("Kythorn", "The Time of Flowers"),
        ("Flamerule", "Summertide"), ("Eleasis", "Highsun"), ("Eleint", "The Fading"), ("Marpenoth", "Leaffall"),
        ("Uktar", "The Rotting"), ("Nightal", "The Drawing Down"))],
    festivals=[Festival(name="Midwinter", after=0), Festival(name="Greengrass", after=3),
               Festival(name="Midsummer", after=6), Festival(name="Highharvestide", after=8),
               Festival(name="The Feast of the Moon", after=10)],
    era="DR",
)
PRESETS = {"plain": PRESET, "harptos": HARPTOS}


def date_of(cal: Calendar, day: int, realm: str | None = None) -> dict[str, Any]:
    """Engine ``day`` as a date: ``year`` (None if uncounted), ``month`` index and ``date`` (1-based) or
    ``festival`` (its name, and ``date`` = which of its days), and ``text`` ("19 Weeping Fog, 1493 AR"); with
    ``realm``, ``text`` uses that realm's names where it has them."""
    own = cal.names_of(realm)
    n = cal.length()
    years, into = divmod(day - cal.year_start_day, n)
    year = cal.year + years if cal.year is not None else None
    out: dict[str, Any] = {"day": day, "year": year, "month": None, "festival": None, "date": 1}
    for kind, length, what in cal.parts():
        if into < length:
            out["date"] = into + 1
            if kind == "month":
                out["month"] = what
                name = (own.months[what] if own and what < len(own.months) else "") or cal.months[what].name  # type: ignore[operator,index]
                text = f"{into + 1} {name}"
            else:
                out["festival"] = what.name  # type: ignore[union-attr]
                name = ((own.festivals.get(what.name) if own else "") or what.name)  # type: ignore[union-attr]
                text = name if length == 1 else f"{name}, day {into + 1}"
            break
        into -= length
    era = (own.era if own and own.era else None) or cal.era
    if year is not None:
        text += f", {year}" + (f" {era}" if era else "")
    out["text"] = text
    return out


class Dates:
    """Dates for the forecast's prompts: ``text(day, who)`` = the day as ``who``'s realm names it (the calendar's own
    names when it has none). ``who``'s realm: the first faction with its own names among the agent itself (a
    faction), its faction, and the holder of where it is (that place's, else its province's controller). ``Dates.of``
    is None when the world has no calendar: prompts then show day numbers only."""

    def __init__(self, cal: Calendar, world) -> None:
        self.cal, self.w = cal, world
        self._realm: dict[str | None, str | None] = {}

    @classmethod
    def of(cls, world) -> "Dates | None":
        doc = world.all.get(DOC_ID)
        if not doc or not doc.get("data"):
            return None
        try:
            return cls(Calendar.model_validate_json(doc["data"]), world)
        except ValueError:
            return None

    def realm(self, who: str | None) -> str | None:
        if who in self._realm:
            return self._realm[who]
        named = {r.realm for r in self.cal.realms}
        found = None
        if named and who:
            w = self.w
            d = w.get(who) or {}
            tries = [who, d.get("faction")]
            place = d.get("location") or d.get("headquarters") or (who if d.get("@type") in ("Location", "Province") else None)
            for _ in range(8):  # up the place's parents: the first holder found
                if not place:
                    break
                p = w.get(place) or {}
                tries += [w.controller_of(place)] + ([w.controller_of(p["province"])] if p.get("province") else [])
                place = p.get("parent")
            for t in tries:
                if (w.get(t) or {}).get("@type") == "Character":  # a person holding a place: their faction
                    t = w.get(t).get("faction") or t
                if t in named:
                    found = t
                    break
        self._realm[who] = found
        return found

    def text(self, day: int | None, who: str | None = None) -> str | None:
        return None if day is None else date_of(self.cal, int(day), self.realm(who))["text"]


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
