"""Stock a dungeon's rooms: denizens fitted to the party's encounter budget, traps, treasure and secrets.

Everything is seeded (``random.Random(f"{seed}|stock|<room id>")``), so a plan made again is the same plan. Monsters
come from the catalogue (homebrew first, as everywhere: run inside ``catalogue.homebrew(...)``), matched loosely by
name to the kind's ``denizens`` (or ``denizen`` names the DM chose), and filtered to what the party can face: no
single creature's XP over the room's whole budget.
"""
from __future__ import annotations

import random
from typing import Any

from dungeon.kinds import (BOSS, COINS, ENTRANCE, HOARD_COINS, HOARD_RARITY, KINDS, SECRETS, STAIRS_DOWN, STAIRS_UP,
                           TRAP_DC, TRAPS, TREASURE, XP_BUDGET, tier)
from srd import catalogue

DIFFICULTY = {"easy": 0, "moderate": 1, "hard": 2}
# encounter multiplier for a group of creatures (rough, like the old DMG table, so swarms don't blow the budget)
GROUP = [(1, 1.0), (2, 1.5), (3, 2.0), (7, 2.5), (11, 3.0), (15, 4.0)]
MAX_GROUP = 12


def _mult(n: int) -> float:
    return [m for k, m in GROUP if n >= k][-1]


def pool(names: list[str]) -> list[dict[str, Any]]:
    """Catalogue monsters whose name matches any of ``names`` (exact names first, then names ending with it)."""
    out, seen = [], set()
    mons = catalogue.data()["monsters"]
    for w in names:
        wl = w.lower()
        exact = [m for m in mons if m["name"].lower() == wl]
        # "Wolf" takes a Dire Wolf or a Werewolf, not a Giant Wolf Spider; "Troll" not a Troll Limb
        loose = [m for m in mons if m["name"].lower().endswith(wl) and m not in exact]
        for m in exact + loose:
            if m["id"] in seen:
                continue
            if m.get("xp") is None:  # a few catalogue entries lack it: work it out from the challenge rating
                from simulation.strength import cr_number, xp_for
                cr = cr_number(m.get("cr_value", m.get("cr")))
                if cr is None:
                    continue
                m = {**m, "xp": xp_for(cr)}
            seen.add(m["id"])
            out.append(m)
    return out


def budget(level: int, size: int, difficulty: str) -> int:
    lvl = max(1, min(20, int(level)))
    return XP_BUDGET[lvl][DIFFICULTY.get(difficulty, 1)] * max(1, int(size))


def group(rng: random.Random, mons: list[dict[str, Any]], xp: int,
          leader: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """A group from ``mons`` (and ``leader``) whose adjusted XP fits ``xp``: [{id, name, cr, xp, count}]."""
    fits = [m for m in mons if 0 < m["xp"] <= xp]
    if not fits and not leader:
        cheapest = min(mons, key=lambda m: m["xp"], default=None)
        return [_row(cheapest, 1)] if cheapest else []
    rows: list[dict[str, Any]] = []
    spent = 0
    if leader:
        rows.append(_row(leader, 1))
        spent = leader["xp"]
    if not fits:
        return rows
    # one or two kinds of creature, the stronger first
    kinds = sorted(rng.sample(fits, min(len(fits), rng.choice([1, 1, 2]))), key=lambda m: -m["xp"])
    counts = {m["id"]: 0 for m in kinds}
    while True:
        added = False
        for m in kinds:
            n = sum(counts.values()) + (1 if leader else 0) + 1
            total = (spent + sum(k["xp"] * counts[k["id"]] for k in kinds) + m["xp"]) * _mult(n)
            if total <= xp and n <= MAX_GROUP:
                counts[m["id"]] += 1
                added = True
        if not added:
            break
    if not any(counts.values()) and not leader:
        counts[kinds[-1]["id"]] = 1
    rows += [_row(m, counts[m["id"]]) for m in kinds if counts[m["id"]]]
    return rows


def _row(m: dict[str, Any], n: int) -> dict[str, Any]:
    return {"ref": m["id"], "name": m["name"], "cr": m.get("cr"), "xp": m["xp"], "count": n}


def trap(rng: random.Random, level: int, extra: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """A trap of the party's tier; ``extra`` (a flavour's own traps) are as likely as all the common ones together."""
    t = dict(rng.choice(extra) if extra and rng.random() < 0.5 else rng.choice(TRAPS))
    tr = tier(level)
    return {"name": t["name"], "trigger": t["trigger"], "effect": t["effect"], "dc": TRAP_DC[tr],
            "save": t["save"], "damage": f"{t['damage'][tr - 1]} {t['type']}"}


def coins(rng: random.Random, span: tuple[int, int]) -> int:
    lo, hi = span
    return int(round(rng.uniform(lo, hi) / 5) * 5) or lo


def hoard(rng: random.Random, level: int, k: int) -> dict[str, Any]:
    tr = tier(level)
    items = [i for i in catalogue.data()["magic_items"] if i.get("rarity") in HOARD_RARITY[tr] and "," not in i["name"]]
    rng.shuffle(items)
    items.sort(key=lambda i: not i.get("homebrew"))
    return {"gp": coins(rng, HOARD_COINS[tr]),
            "items": [{"ref": i["id"], "name": i["name"], "rarity": i.get("rarity")} for i in items[:k]]}


def stock(seed: Any, kind: str, levels: list[dict[str, Any]], *, party_level: int = 3, party_size: int = 4,
          denizens: list[str] | None = None, boss: str | None = None, d: dict[str, Any] | None = None,
          age: str | None = None, maker: str | None = None) -> None:
    """Fill each room (in place) with ``monsters``, ``trap``, ``treasure`` and ``secret``. ``d`` is the kind as its
    flavour makes it; ``age`` and ``maker`` (``dungeon.flavours``) leave the makers' guardians in some rooms, break
    or sharpen traps, and make old hoards richer."""
    d = d or KINDS[kind]
    _stock(seed, d, levels, party_level, party_size, denizens, boss)
    if age:
        _aged(seed, d, levels, party_level, party_size, age, maker)


def _stock(seed: Any, d: dict[str, Any], levels: list[dict[str, Any]], party_level: int, party_size: int,
           denizens: list[str] | None, boss: str | None) -> None:
    names = denizens or d["denizens"]
    mons = pool(names)
    minions = pool(d.get("minions", [])) or mons
    bosses = pool([boss]) if boss else pool(d.get("bosses", [])) or mons
    deep = len(levels)
    for lv in levels:
        for r in lv["rooms"]:
            rng = random.Random(f"{seed}|stock|{r['id']}")
            r.update(monsters=[], trap=None, treasure=None, secret=None)
            # deeper levels are harder
            hard = "hard" if lv["index"] == deep - 1 else "moderate" if lv["index"] else "easy"
            role = r["role"]
            if role == BOSS:
                cap = budget(party_level, party_size, "hard") * 1.3
                fit = [m for m in bosses if m["xp"] <= cap] or sorted(bosses, key=lambda m: m["xp"])[:1]
                lead = max(fit, key=lambda m: (m["xp"], -bosses.index(m))) if fit else None  # ties: first named
                rest = int(cap - (lead["xp"] if lead else 0))
                r["monsters"] = group(rng, minions, rest // 2, lead) if lead else group(rng, mons, int(cap))
                r["treasure"] = hoard(rng, party_level, 2) if d.get("legendary") else \
                    {"gp": coins(rng, COINS[tier(party_level)]) * 2, "items": []}  # a legend sleeps on its hoard
                continue
            if role == TREASURE:
                r["treasure"] = hoard(rng, party_level, 1 + tier(party_level) // 2 + (1 if deep > 2 else 0))
                if rng.random() < 0.6:
                    r["trap"] = trap(rng, party_level, d.get("style_traps"))
                continue
            if role in (STAIRS_UP,):
                continue
            if rng.random() >= d["empty"] or role in (ENTRANCE, STAIRS_DOWN) and rng.random() < 0.5:
                r["monsters"] = group(rng, mons, budget(party_level, party_size, hard))
            if rng.random() < d["traps"] and role != ENTRANCE:
                r["trap"] = trap(rng, party_level, d.get("style_traps"))
            if r["monsters"] and rng.random() < 0.5:
                r["treasure"] = {"gp": coins(rng, COINS[tier(party_level)]), "items": []}
            if r.get("hidden") or rng.random() < 0.15:
                r["secret"] = rng.choice(SECRETS)


def _aged(seed: Any, d: dict[str, Any], levels: list[dict[str, Any]], party_level: int, party_size: int,
          age: str, maker: str | None) -> None:
    from dungeon.flavours import AGES, WARDED_DC
    a = AGES.get(age) or AGES["old"]
    guards = pool(d.get("guardians") or []) if maker and maker != "monsters" else []
    deep = len(levels)
    for lv in levels:
        for r in lv["rooms"]:
            rng = random.Random(f"{seed}|aged|{r['id']}")
            t = r.get("trap")
            if t:
                if d.get("warded"):
                    if a["broken"] >= 0.4:  # the deadliest old tombs only grow worse
                        t["dc"] += WARDED_DC
                        t["warded"] = True
                elif rng.random() < a["broken"]:
                    t["broken"] = True
            tr = r.get("treasure")
            if tr:
                tr["gp"] = int(round(tr["gp"] * a["coins"] / 5) * 5) or tr["gp"]
                if r["role"] == TREASURE and a["magic"]:
                    more = hoard(rng, party_level, len(tr.get("items") or []) + a["magic"])["items"]
                    have = {i["ref"] for i in tr.get("items") or []}
                    tr["items"] = (tr.get("items") or []) + [i for i in more if i["ref"] not in have][:a["magic"]]
            if guards and r["role"] != BOSS and r["monsters"] and rng.random() < a["remain"]:
                hard = "hard" if lv["index"] == deep - 1 else "moderate" if lv["index"] else "easy"
                r["monsters"] = group(rng, guards, budget(party_level, party_size, hard))
                r["guardians"] = True


def xp_total(levels: list[dict[str, Any]]) -> int:
    return sum(m["xp"] * m["count"] for lv in levels for r in lv["rooms"] for m in r.get("monsters") or [])
