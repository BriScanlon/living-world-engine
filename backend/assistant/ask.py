"""Ask (#245): instant answers at the table, without the AI, for the questions a DM asks most.

``answer(w, q, place)`` reads the question's shape (a few plain patterns) and looks it up in one ``WorldView``:

* *who is / what is / where is X*, or just a name: what the world says of it (kind, role, side, where, holder,
  description) and the DM's line (``graph.tonight.secret_line``);
* *what does X know (about Y)*: X's KNOWS/BELIEVES marks, those touching Y if asked (Y, places inside it, things
  there, events there or aimed at it), facts before beliefs;
* *stats for X* / *X stats*: the catalogue's stat line (a creature in the world uses its ``srd_ref``);
* *price of X* / *how much is X*: the shop price list, moved by the party's place's fortunes;
* *how far (from A) to B*: the route from A (default: where the party is) by road, country and sea, in days;
* *rules for X* / *how does X work* / *what does X do*: the SRD rules section that fits best (``srd.rules``).

Anything else falls back to name search, then the rules (if one fits well, ``RULE_MIN``); nothing found =
``kind: "none"`` (the page then offers the assistant).
Callers resolving catalogue entries run this inside ``catalogue.homebrew(...)``.
"""
from __future__ import annotations

import re
from typing import Any

from graph.tonight import inside, secret_line
from graph.world import WorldView

MAX_LINES = 12
KNOWN_TYPES = ("Location", "Province", "Character", "Faction", "Monster", "Item", "Company", "Event")

_KNOWS = re.compile(r"^what (?:does|do|did) (.+?) know(?: about (.+?))?$")
_FAR = [re.compile(r"^how far (?:is it )?from (.+?) to (.+?)$"), re.compile(r"^how far (?:is it )?to (.+?)$"),
        re.compile(r"^how far (?:away )?is (.+?)(?: from (.+?))?$"), re.compile(r"^how long to (?:get to |reach )?(.+?)$")]
_PRICE = [re.compile(r"^(?:how much (?:is|are|does|do|for) |(?:the )?(?:price|cost) (?:of|for) )(?:an? |the )?(.+?)(?: cost)?$"),
          re.compile(r"^(.+?) (?:price|cost)$")]
_STATS = [re.compile(r"^(?:stat ?blocks?|statblock|stats?)(?: for| of)? (?:an? |the )?(.+?)$"),
          re.compile(r"^(?:an? |the )?(.+?) (?:stat ?blocks?|stats?)$")]
_RULES = [re.compile(r"^(?:what are the )?rules? (?:for|on|about|of) (.+?)$"),
          re.compile(r"^how (?:does|do) (.+?) work$"), re.compile(r"^how (?:does|do|to|can i|can you) (.+?)$"),
          re.compile(r"^what does (.+?) do$"), re.compile(r"^(?:spell|condition|rule)s? (.+?)$")]
RULE_MIN = 5.0  # a question that doesn't ask for a rule gets one only if it matches this well
RULE_PARAS = 8  # paragraphs shown; the rest behind "Read it all"
_WHO = re.compile(r"^(?:who|what|where)(?:'s| is| are| was)? (?:an? |the )?(.+?)$")


def _clean(q: str) -> str:
    return re.sub(r"\s+", " ", q.strip().rstrip("?!. ").strip()).lower()


def find(w: WorldView, text: str, types: tuple[str, ...] | None = None) -> dict[str, Any] | None:
    """The world's best match for a name (exact name or alias first, then the atlas search's order)."""
    from atlas.search import search
    t = text.strip().lower()
    if not t:
        return None
    exact = [d for d in w.of_type(*(types or KNOWN_TYPES))
             if (d.get("name") or "").lower() == t or t in [a.lower() for a in d.get("aliases") or []]]
    if exact:
        return exact[0]
    for hit in search(w, text, limit=8):
        if not types or hit["type"] in types:
            return w.get(hit["id"])
    return None


def _ref(w: WorldView, i: str | None) -> dict[str, Any] | None:
    d = w.get(i) if i else None
    return {"id": i, "name": d.get("name", i), "type": d["@type"]} if d else None


def _line(text: str, tone: str = "fact", ref: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"text": text, "tone": tone, "ref": ref}


def who(w: WorldView, d: dict[str, Any]) -> dict[str, Any]:
    t = d["@type"]
    bits = [d.get("role"), d.get("species"), d.get("char_class"), d.get("location_type"), d.get("item_type"),
            d.get("kind") if t == "Company" else None, d.get("event_type")]
    lines = []
    head = ", ".join(str(b) for b in bits if b)
    if head:
        lines.append(_line(head[:1].upper() + head[1:]))
    if d.get("faction"):
        lines.append(_line(f"Of {w.name(d['faction'])}", ref=_ref(w, d["faction"])))
    where = d.get("location") or d.get("parent") or d.get("headquarters")
    if where and w.get(where):
        lines.append(_line(f"At {w.name(where)}", ref=_ref(w, where)))
    if t in ("Location", "Province"):
        holder = w.controller_of(d["@id"])
        if holder:
            lines.append(_line(f"Held by {w.name(holder)}", ref=_ref(w, holder)))
        if d.get("population"):
            lines.append(_line(f"About {int(d['population']):,} people"))
    if t == "Event" and d.get("in_world_start") is not None:
        lines.append(_line(f"Day {d['in_world_start']}"))
    if d.get("description") or d.get("summary"):
        text = (d.get("description") or d.get("summary") or "").strip()
        lines.append(_line(text if len(text) <= 400 else text[:397].rsplit(" ", 1)[0] + "…"))
    secret = secret_line(w, d["@id"]) if t in ("Character", "Faction") else None
    if secret:
        lines.append(_line(secret, "secret"))
    return {"kind": "who", "title": d["name"], "about": _ref(w, d["@id"]), "lines": lines[:MAX_LINES],
            "catalogue": d.get("srd_ref")}


def _touches(w: WorldView, fact: dict[str, Any], area: set[str], target: str) -> bool:
    if fact["@id"] == target or fact["@id"] in area:
        return True
    for key in ("location", "parent", "headquarters", "province"):
        if fact.get(key) in area:
            return True
    return bool(set(fact.get("targets") or []) & ({target} | area))


def knows(w: WorldView, who_doc: dict[str, Any], about: dict[str, Any] | None) -> dict[str, Any]:
    me = who_doc["@id"]
    area = inside(w, about["@id"]) if about and about["@type"] == "Location" else ({about["@id"]} if about else set())
    marks = []
    for e in w.of_type("EpistemicEdge"):
        if e.get("agent_id") != me:
            continue
        fact = w.get(e.get("fact_or_event_id"))
        if not fact or (about and not _touches(w, fact, area, about["@id"])):
            continue
        marks.append((e.get("kind") != "KNOWS", -(fact.get("in_world_start") or 0), e, fact))
    marks.sort(key=lambda m: m[:2])
    lines = []
    for _, _, e, fact in marks[:MAX_LINES]:
        text = fact["name"]
        if fact["@type"] == "Event":
            text = f"{fact.get('summary') or fact['name']} (day {fact.get('in_world_start')})"
        belief = e.get("kind") == "BELIEVES"
        lines.append(_line(f"Believes: {text}" if belief else text, "belief" if belief else "fact", _ref(w, fact["@id"])))
    if about and about["@id"] not in w.known_ids(me):
        lines.insert(0, _line(f"Doesn't know of {about['name']}.", "belief"))
    if not lines:
        lines.append(_line("Nothing the world records." if not about else f"Nothing about {about['name']}.", "belief"))
    secret = secret_line(w, me)
    if secret:
        lines.append(_line(secret, "secret"))
    title = f"{who_doc['name']} knows" + (f" about {about['name']}" if about else "")
    return {"kind": "knows", "title": title, "about": _ref(w, me), "lines": lines, "catalogue": None}


def stats(w: WorldView, text: str) -> dict[str, Any] | None:
    from srd import catalogue
    d = find(w, text, ("Monster", "Character"))
    entry = catalogue.by_id(d["srd_ref"]) if d and d.get("srd_ref") else None
    if not entry:
        entry = catalogue.monster(text) or next((catalogue.by_id(h["id"]) for h in catalogue.search(text, "monster", 1)), None)
    if not entry:
        return None
    acts = entry.get("actions") or []
    names = [a if isinstance(a, str) else a.get("name", "") for a in acts]
    lines = [_line(f"{entry.get('size', '')} {entry.get('type', '')}, CR {entry.get('cr')} ({entry.get('xp')} XP)".strip()),
             _line(f"AC {entry.get('ac')} · HP {entry.get('hp')} ({entry.get('hit_dice')}) · Speed {entry.get('speed')}")]
    ab = entry.get("abilities") or {}
    if isinstance(ab, dict) and ab:
        lines.append(_line(" ".join(f"{k.upper()} {v}" for k, v in ab.items())))
    if names:
        lines.append(_line("Actions: " + ", ".join(n for n in names if n)))
    if entry.get("senses"):
        lines.append(_line(str(entry["senses"])))
    title = entry["name"] + (f" ({d['name']})" if d and d["name"] != entry["name"] else "")
    return {"kind": "stats", "title": title, "about": _ref(w, d["@id"]) if d else None, "lines": lines,
            "catalogue": entry["id"]}


def price(w: WorldView, text: str, place: str | None) -> dict[str, Any] | None:
    from atlas.shops import PRICES as LIST
    from simulation import economy
    t = text.strip().lower()
    hits: list = []
    for form in dict.fromkeys([t, re.sub(r"es$", "", t), re.sub(r"s$", "", t)]):  # "torches" finds "torch"
        word = re.compile(rf"\b{re.escape(form)}\b", re.I)  # whole words: "ale" isn't "scale mail"
        hits = [(k, v) for k, v in LIST.items() if word.search(v[0]) or word.search(k.replace("_", " "))]
        if hits:
            break
    if not hits:
        return None
    town = next((p for p in [place, *([] if not place else _up(w, place))] if p and w.get(p) and
                 w.get(p).get("prosperity") is not None), None)
    b = economy.band(economy.prosperity_of(w.get(town))) if town else "steady"
    x = 1 + economy.PRICES[b]
    lines = [_line(f"{label}: {_gp(gp * x)} a {unit}") for _, (label, gp, unit) in hits[:MAX_LINES]]
    change = f", {'+' if x > 1 else '−'}{abs(round((x - 1) * 100))}%" if x != 1 else ""
    lines.append(_line(f"Prices in {w.name(town)} ({b}{change})." if town else "Usual prices."))
    return {"kind": "price", "title": f"Price of {text.strip()}", "about": None, "lines": lines, "catalogue": None}


def _up(w: WorldView, place: str) -> list[str]:
    from graph.tonight import ancestors
    return ancestors(w, place)


def _gp(gp: float) -> str:
    if gp >= 1:
        return f"{round(gp, 1):g} gp"
    if gp >= 0.1:
        return f"{round(gp * 10):g} sp"
    return f"{max(1, round(gp * 100)):g} cp"


def far(w: WorldView, a_text: str | None, b_text: str, place: str | None) -> dict[str, Any] | None:
    from atlas.travel import for_world
    b = find(w, b_text, ("Location", "Province", "Character", "Faction", "Company"))
    a = find(w, a_text, ("Location", "Province", "Character", "Faction", "Company")) if a_text else (w.get(place) if place else None)
    if not a or not b:
        return None
    r = for_world(w).between(a["@id"], b["@id"])
    if r is None:
        return {"kind": "far", "title": f"{a['name']} to {b['name']}", "about": _ref(w, b["@id"]),
                "lines": [_line("The map doesn't place one of them.", "belief")], "catalogue": None}
    if r.km < 0.5:
        lines = [_line("Same place: no journey.")]
    else:
        lines = [_line(f"{round(r.km)} km" + (f", {round(r.road_km)} on roads" if r.road_km >= 1 else "")
                       + (f", {round(r.sea_km)} by sea" if r.sea_km >= 1 else "")),
                 _line(f"On foot {_days(r.days('foot'))}; riding {_days(r.days('horse'))}; an army {_days(r.days('army'))}")]
        if r.wait_days:
            lines.append(_line(f"Includes about {round(r.wait_days, 1):g} days waiting for a boat."))
    return {"kind": "far", "title": f"{a['name']} to {b['name']}", "about": _ref(w, b["@id"]), "lines": lines,
            "catalogue": None, "route": [[round(x, 4), round(y, 4)] for x, y in r.path]}


def _days(d: float) -> str:
    if d < 1:
        return f"{max(1, round(d * 24))} hours"
    return f"{round(d, 1):g} days"


def spell(text: str, exact: bool = False) -> dict[str, Any] | None:
    """A homebrew spell (the SRD's own spells are in the rules): level and school, how it's cast, what it does."""
    from srd import catalogue
    name = re.sub(r"^(?:the |an? )?(?:spell )?", "", text.strip(), flags=re.I)
    e = catalogue.spell(name)
    if not e or (exact and e["name"].lower() != name.lower()):
        return None
    how = " · ".join(f"{label} {e[k]}" for k, label in (("casting_time", "Casting time"), ("range", "Range"),
                                                       ("components", "Components"), ("duration", "Duration"))
                     if e.get(k))
    lines = [_line(catalogue.spell_line(e) + (", concentration" if e.get("concentration") else ""))]
    if how:
        lines.append(_line(how))
    if e.get("classes"):
        lines.append(_line("Spell lists: " + ", ".join(e["classes"])))
    lines += [_line(p.strip()) for p in (e.get("description") or "").split("\n\n") if p.strip()]
    return {"kind": "spell", "title": e["name"], "about": None, "lines": lines, "catalogue": e["id"]}


def rule(text: str, least: float = 0.0) -> dict[str, Any] | None:
    """The SRD rules section that best answers ``text`` (srd.rules), with the next best as ``also``."""
    from srd import rules
    found = rules.search(text, limit=4)
    if not found or found[0]["score"] < least:
        return None
    top = found[0]
    paras = [p for p in top["text"].split("\n\n") if p.strip()]
    return {"kind": "rule", "title": top["title"], "about": None, "catalogue": None,
            "lines": [_line(p.strip()) for p in paras[:RULE_PARAS]],
            "rule": {"trail": top["trail"], "text": top["text"], "more": len(paras) > RULE_PARAS,
                     "book": rules.BOOK_NAME,
                     "also": [{"title": d["title"], "trail": d["trail"]} for d in found[1:]]}}


def answer(w: WorldView, q: str, place: str | None = None) -> dict[str, Any]:
    """The answer to ``q`` on this view (``place``: where the party is, for distances and prices)."""
    t = _clean(q)
    out: dict[str, Any] | None = None
    if m := _KNOWS.match(t):
        agent = find(w, m.group(1), ("Character", "Faction"))
        about = find(w, m.group(2)) if m.group(2) else None
        if agent and (about or not m.group(2)):
            out = knows(w, agent, about)
    if out is None:
        for i, rx in enumerate(_FAR):
            if m := rx.match(t):
                g = m.groups()
                a, b = (g[0], g[1]) if i == 0 else (g[1] if len(g) > 1 else None, g[0])
                out = far(w, a, b, place)
                break
    if out is None:
        for rx in _PRICE:
            if (m := rx.match(t)) and (out := price(w, m.group(1), place)):
                break
    if out is None:
        for rx in _STATS:
            if (m := rx.match(t)) and (out := stats(w, m.group(1))):
                break
    if out is None:
        for rx in _RULES:
            if (m := rx.match(t)) and (out := spell(m.group(1)) or rule(m.group(1))):
                break
    if out is None:
        out = spell(t, exact=True)
    if out is None:
        name = (m.group(1) if (m := _WHO.match(t)) else t)
        d = find(w, name)
        out = who(w, d) if d else None
    if out is None:
        out = rule(t, RULE_MIN)
    if out is None:
        out = {"kind": "none", "title": "No quick answer", "about": None, "catalogue": None,
               "lines": [_line("Nothing in the world or the rules matches that. Ask the assistant instead.", "belief")]}
    return {"q": q.strip(), **out}
