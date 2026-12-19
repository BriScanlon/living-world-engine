"""Dungeons across a whole world: the world wizard's dungeons step, and *Add dungeons to this world* for one that exists.

:func:`choose` is pure given the world, its atlas and a seed: it picks spots across the provinces (on land, outside
towns, apart from each other), a kind and flavour that suit each spot's land (``dungeon.flavours.styles_for``), who
made it and how long ago. A share of the built ones (``LOST_SHARE``) are the work of one **lost civilisation**,
named once for the world, so its ruins turn up everywhere in their land's own style. ``legendary`` lairs (a lich's
vault, a dragon's lair) go far from the party's town, made for a party well above the band, and are known to every
realm. Each spec is what :func:`dungeon.service.plan` takes, plus where it is and who knows of it.

:func:`place` plans and writes them all in one commit (:func:`dungeon.service.save_many`): the dungeons, their rooms,
denizens and treasure, the nearest town knowing the way in, and a founding event in the world's past.
"""
from __future__ import annotations

import math
import random
from typing import Any

from dungeon import flavours
from dungeon.kinds import KINDS, suggest_kinds

COUNTS = {"none": (0, 0), "few": (4, 6), "some": (2, 12), "many": (1, 20)}  # one per N provinces, at most M
LOST_SHARE = 0.35          # built dungeons (not dens) that are the lost civilisation's
MIN_APART_KM = 15          # two dungeons are at least this far apart
TOWN_CLEAR_KM = 3          # and this far from any town
TRIES = 6                  # spots tried in a province before giving up on it
RENAME_TRIES = 8           # other names tried for one already in the world before numbering it
REPEAT = 1.5               # each dungeon of a kind already made divides its weight by 1 + this
LEGEND_LEVELS = 6          # a legendary lair is made for a party this many levels above the band's top
ORDINARY = [k for k in KINDS if not KINDS[k].get("legendary")]
BUILT = ("lost", "realm", "faith", "delvers", "mage")
AGES_BY_MAKER = {"monsters": ["recent", "recent", "old"], "lost": ["ancient", "ancient", "primordial"],
                 "realm": ["old", "old", "ancient"], "faith": ["old", "ancient"], "delvers": ["old", "ancient"],
                 "mage": ["old", "ancient", "recent"]}
LOST_SYLLABLES = ["ael", "thar", "ith", "or", "an", "vel", "esh", "ka", "mor", "ul", "ys", "dra", "en", "sar"]


def band_levels(band: str | None) -> tuple[int, int]:
    """A level band ("1-4") as party levels."""
    try:
        lo, hi = (int(x) for x in str(band or "1-4").split("-"))
        return max(1, lo), min(20, max(lo, hi))
    except ValueError:
        return 1, 4


def lost_name(seed: Any) -> str:
    rng = random.Random(f"{seed}|lost-people")
    w = "".join(rng.choice(LOST_SYLLABLES) for _ in range(rng.choice([2, 3])))
    return "the " + w.capitalize() + rng.choice(["i", "ans", "ari", "im", "eth"])


def how_many(count: str | int, provinces: int) -> int:
    if isinstance(count, int) or str(count).isdigit():
        return max(0, min(40, int(count)))
    per, most = COUNTS.get(str(count), COUNTS["some"])
    return 0 if not per else max(1, min(most, math.ceil(provinces / per)))


def _spots(w, atlas_dir, rng: random.Random, provinces: list[dict[str, Any]], want: int,
           taken: list[tuple[float, float]]) -> list[dict[str, Any]]:
    """Up to ``want`` spots, one a province, in random order: (lon, lat, the look of it)."""
    from atlas.local import look
    from atlas.travel import haversine_km
    out = []
    for prov in sorted(provinces, key=lambda p: rng.random()):
        if len(out) >= want:
            break
        for _ in range(TRIES):
            lon = prov["lon"] + rng.uniform(-0.3, 0.3)
            lat = prov["lat"] + rng.uniform(-0.25, 0.25)
            seen = look(w, atlas_dir, lon, lat)
            if not seen.get("on_land") or seen.get("settlement"):
                continue
            if (seen.get("nearest") or {}).get("km", 99) < TOWN_CLEAR_KM:
                continue
            if any(haversine_km((lon, lat), t) < MIN_APART_KM for t in taken):
                continue
            taken.append((lon, lat))
            out.append({"lon": round(lon, 5), "lat": round(lat, 5), "look": seen, "province": prov["@id"]})
            break
    return out


def _flavour(rng: random.Random, kind: str, biome: int | None, coast: bool) -> str:
    styles = flavours.styles_for(kind, biome, coast)
    fits = styles[:styles.index("plain")]
    return fits[0] if fits and rng.random() < 0.85 else "plain"


def _spec(rng: random.Random, spot: dict[str, Any], kind: str, seed: str, party: tuple[int, int],
          lost: str, legendary: bool = False) -> dict[str, Any]:
    from dungeon.service import KNOWN_KM, name_for
    seen = spot["look"]
    biome = (seen.get("biome") or {}).get("index")
    coast = (seen.get("coast_km") if seen.get("coast_km") is not None else 99) <= 5
    style = _flavour(rng, kind, biome, coast)
    maker = flavours.STYLES[style].get("maker") or flavours.DEFAULT_MAKER.get(kind, "monsters")
    if maker in BUILT and rng.random() < LOST_SHARE:
        maker = "lost"
    if legendary:
        maker = "mage" if kind == "vault" else "monsters"
    age = rng.choice(AGES_BY_MAKER.get(maker, ["old"]))
    near = seen.get("nearest") or {}
    town = near.get("name") if near.get("km", 99) <= KNOWN_KM else None
    lvl = party[1] + LEGEND_LEVELS if legendary else rng.randint(*party)
    return {"lon": spot["lon"], "lat": spot["lat"], "kind": kind, "style": style, "maker": maker, "age": age,
            "makers_name": lost if maker == "lost" else None, "biome": biome, "seed": seed,
            "levels": 2 if legendary or age in ("ancient", "primordial") and rng.random() < 0.4 else 1,
            "rooms": rng.randint(8, 10) if legendary else rng.randint(5, 8),
            "party_level": max(1, min(20, lvl)), "party_size": 4, "town": town,
            "known_from": near.get("id") if town else None, "legendary": legendary,
            "name": name_for(kind, seed, town, style), "province": spot["province"]}


def choose(w, atlas_dir, *, count: str | int = "some", legendary: int = 1, band: str | None = "1-4",
           lost: str | None = None, seed: Any = "world", start_town: str | None = None) -> dict[str, Any]:
    """The dungeons for a world: specs, and the lost civilisation's name."""
    from atlas.travel import coords, haversine_km
    from dungeon.service import name_for
    rng = random.Random(f"{seed}|dungeons")
    provinces = [p for p in w.of_type("Province") if p.get("lon") is not None and p.get("lat") is not None]
    lost = (lost or "").strip() or lost_name(seed)
    party = band_levels(band)
    taken = [tuple(c) for c in (coords(w, d["@id"]) for d in w.of_type("Location")
                                if d.get("location_type") == "dungeon") if c]
    specs: list[dict[str, Any]] = []
    names: set[str] = {d.get("name") for d in w.of_type("Location")}
    home = coords(w, start_town) if start_town else None
    # legendary lairs first, as far from the party's town as the land allows
    n_leg = max(0, min(3, int(legendary or 0)))
    if n_leg:
        far = sorted(provinces, key=lambda p: -haversine_km(home, (p["lon"], p["lat"])) if home else rng.random())
        pool = far[:max(n_leg * 3, len(far) // 3)]
        for i, spot in enumerate(_spots(w, atlas_dir, rng, pool, n_leg, taken)):
            kind = ("dragon", "vault", "dragon")[i]
            specs.append(_spec(rng, spot, kind, f"{seed}|legend|{i}", party, lost, legendary=True))
    n = how_many(count, len(provinces))
    used: dict[str, int] = {}
    for i, spot in enumerate(_spots(w, atlas_dir, rng, provinces, n, taken)):
        seen = spot["look"]
        biome = (seen.get("biome") or {}).get("index")
        near_town = (seen.get("nearest") or {}).get("km", 99) <= 15
        suited = [k for k in suggest_kinds(biome, near_town, False) if k in ORDINARY][:7]
        # the best suited most often, others now and then, and a kind already made less often (variety)
        weights = [w_ / (1 + REPEAT * used.get(k, 0)) for k, w_ in zip(suited, (4, 3, 2, 1.5, 1, 1, 1))]
        kind = rng.choices(suited, weights)[0]
        used[kind] = used.get(kind, 0) + 1
        specs.append(_spec(rng, spot, kind, f"{seed}|{i}", party, lost))
    for s in specs:  # names stay unique in the world: another name of its kind first, a number only after that
        base, k = s["name"], 0
        while s["name"] in names and k < RENAME_TRIES:
            s["name"] = name_for(s["kind"], f"{s['seed']}|again|{k}", s["town"], s["style"])
            k += 1
        k = 2
        while s["name"] in names:
            s["name"] = f"{base} {['', '', 'II', 'III', 'IV', 'V', 'VI'][k] if k < 7 else k}".strip()
            k += 1
        names.add(s["name"])
    return {"lost": lost, "dungeons": specs}


def place(store, *, count: str | int = "some", legendary: int = 1, band: str | None = None, lost: str | None = None,
          seed: Any = None, branch: str = "main", day: int | None = None, start_town: str | None = None,
          preview: bool = False, message: str | None = None) -> dict[str, Any]:
    """Choose dungeons for the world in ``store`` and (unless ``preview``) write them in one commit."""
    from atlas.local import _atlas_dir
    from dungeon.service import party_of, save_many
    from graph.world import WorldView
    docs = store.all_documents(branch)
    w = WorldView(docs, day if day is not None else WorldView(docs).today())
    if band is None:
        lvl = party_of(w)["level"]
        band = f"{max(1, lvl - 1)}-{min(20, lvl + 2)}"
    if start_town is None and w.party:
        start_town = next((c.get("location") for c in w.of_type("Character")
                           if c.get("faction") == w.party["@id"] and c.get("location")), None)
    seed = seed if seed is not None else f"{store.db}|{w.day}"
    chosen = choose(w, _atlas_dir(w), count=count, legendary=legendary, band=band, lost=lost, seed=seed,
                    start_town=start_town)
    if preview or not chosen["dungeons"]:
        return {**chosen, "made": [], "band": band, "seed": str(seed)}
    from contextlib import nullcontext

    from srd import catalogue, homebrew
    # the campaign's homebrew once for the whole save (else every room's catalogue check fetches it again)
    with nullcontext() if catalogue.layered() else catalogue.homebrew(homebrew.overlay_entries(store)):
        made = save_many(store, chosen["dungeons"], branch, w.day,
                         (message or "[dm] Placed {n} dungeons across the world").format(n=len(chosen["dungeons"])))
    return {**chosen, "made": made, "band": band, "seed": str(seed)}
