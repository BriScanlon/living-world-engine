"""Town plans: a link to Watabou's generators for a settlement, built the way Azgaar's Fantasy Map Generator builds them.

Every settlement's plan, from a hamlet to a capital, comes from Watabou's free Medieval Fantasy City Generator
(https://watabou.github.io/city-generator/), the generator Azgaar's burg editor links towns to. Villages get it too,
not Watabou's Village Generator: only the City Generator exports its geometry, which lays a saved plan on the globe and
lets battle maps be built from its streets, so a village's local map is made the way a town's is. The plan is drawn on
Watabou's site from the link's parameters, so the same settlement always gets the same plan; nothing is stored here.

Parameters follow Azgaar (``createWatabouCityLinks`` in FMG v1.157, default units:
population scale 1000, urbanization rate 1, density 10), except the plan's size, which is bigger than Azgaar's
(``SIZE_K``, ``SIZE_EXP``) so a town has a house for every household. An Azgaar import keeps each burg's own features (citadel,
walls, plaza, temple, shanty, MFCG seed or custom link) in ``burgs.geojson``; otherwise they are decided like Azgaar's
``defineFeatures``, seeded from the place, so they never change between visits.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from atlas.settlements import population_for

CITY = "https://watabou.github.io/city-generator/"
DENSITY = 10        # Azgaar's urbanization density
# The generator's ``size`` from the population. Azgaar's own (2.13 x (people / DENSITY) ^ 0.385) drew a town of 9,000 as
# ~350 buildings, 26 people a building; a medieval town housed ~5-8 (a household and its workshop). Fitted to what the
# generator draws (size 40 gave 1,413 buildings, 72 gave 4,771): ~6-7 people a building from a village to a capital.
SIZE_K, SIZE_EXP = 0.72, 0.441
SIZE_MAX = 75       # past this the generator's cities grow far faster than their people (size 85: 17,000 buildings)
RIVER_KM = 1.5      # a river this close runs through the place


def _seed(*parts: Any) -> int:
    return int(hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:8], 16)


def features(people: int, capital: bool, seed: int) -> dict[str, int]:
    """Citadel, walls, shanty town and temple as Azgaar's ``defineFeatures`` decides them (population in thousands);
    a plaza from size, as Azgaar's markets give the bigger places one."""
    rng = random.Random(seed)
    t = people / 1000
    chance = lambda p: rng.random() < p  # noqa: E731
    citadel = capital or (t > 50 and chance(.75)) or (t > 15 and chance(.5)) or chance(.1)
    walls = capital or t > 30 or (t > 20 and chance(.75)) or (t > 10 and chance(.5)) or chance(.1)
    shanty = t > 60 or (t > 40 and chance(.75)) or (t > 20 and walls and chance(.4))
    temple = t > 50 or (t > 35 and chance(.75)) or (t > 20 and chance(.5))
    plaza = capital or t > 5 or chance(.5)
    return {"citadel": int(bool(citadel)), "walls": int(bool(walls)), "shanty": int(bool(shanty)),
            "temple": int(bool(temple)), "plaza": int(bool(plaza))}


# What the DM's lore says about a place turns a feature on (never off): a town plan that matches the setting.
LORE = {
    "plaza": r"\b(market(place)?s?|plaza|square|bazaar|forum|fair)\b",
    "temple": r"\b(temples?|cathedral|church|shrine|chapel|priest(ess)?|monaster(y|ies))\b",
    "walls": r"\b(city walls?|city's walls|town walls?|town's walls|the walls|ramparts|gatehouse|city gates?)\b",
    "citadel": r"\b(citadel|castle|fortress|stronghold|palace|(the|a|its) keep)\b",
    "shanty": r"\b(slums?|shanty|squalor|poverty|urchins?|beggars?|den of iniquity|shadow of its former)\b",
}


def lore_features(text: str) -> dict[str, list[str]]:
    """Features the lore names, with the words that named them (for the panel to show why)."""
    out = {}
    for k, pat in LORE.items():
        hits = sorted({m.group(0).lower() for m in re.finditer(pat, text or "", re.I)})
        if hits:
            out[k] = hits[:3]
    return out


def city_link(name: str, people: int, seed: int | str, *, river: bool, coast: bool, farms: bool,
              feats: dict[str, int], hub: bool = False, sea: float | None = None) -> str:
    size = min(SIZE_MAX, max(6, math.ceil(SIZE_K * max(people, 1) ** SIZE_EXP)))
    params = {"name": name, "population": str(people), "size": str(size), "seed": str(seed),
              "river": str(int(river)), "coast": str(int(coast)), "farms": str(int(farms)),
              "citadel": str(feats["citadel"]),
              # an urban castle sometimes, as Azgaar (P(1/2) per burg)
              "urban_castle": str(int(bool(feats["citadel"]) and _seed(seed, "castle") % 2 == 0)),
              "hub": str(int(hub)), "plaza": str(feats["plaza"]), "greens": str(feats["plaza"]),
              "temple": str(feats["temple"]), "walls": str(feats["walls"]), "shantytown": str(feats["shanty"]),
              "style": "natural"}
    if coast and sea is not None:
        params["sea"] = f"{sea:.2f}"
    return f"{CITY}?{urlencode(params)}"


def _preview(link: str) -> str:
    return link + ("&" if "?" in link else "?") + "preview=1"


def village_doc(name: str, kind: str, lon: float, lat: float, world_seed: str) -> dict[str, Any]:
    """A village or hamlet dot on the globe (``villages.geojson``, not in the graph) as the Location it becomes when its
    plan is saved: the same id, size and coordinates every time, so its pop-up link and the saved plan always match."""
    from graph.schema import stable_uid
    lon, lat = round(lon, 6), round(lat, 6)
    uid = stable_uid("village", name, round(lon, 4), round(lat, 4))
    s = _seed(world_seed, uid, "people")
    hamlet = kind == "hamlet"
    return {"@id": f"Location/{uid}", "@type": "Location", "name": name, "location_type": "hamlet" if hamlet else "village",
            "population": population_for("hamlet" if hamlet else "village", (s % 1000) / 1000),  # DMG sizes
            "lon": lon, "lat": lat, "tags": ["village"]}


# ------------------------------------------------------------------------------------------- from an atlas
@lru_cache(maxsize=32)
def _burgs(path: str, mtime: float) -> dict[str, dict[str, Any]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    out = {}
    for f in data.get("features", []):
        p = f.get("properties") or {}
        if p.get("uid"):
            out[p["uid"]] = {**p, "lonlat": f.get("geometry", {}).get("coordinates")}
    return out


@lru_cache(maxsize=32)
def _rivers(path: str, mtime: float):
    from shapely.geometry import shape
    from shapely.strtree import STRtree
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    lines = [shape(f["geometry"]) for f in data.get("features", []) if f.get("geometry")]
    return STRtree(lines) if lines else None


def _near_river(folder: Path, lon: float, lat: float) -> bool:
    p = folder / "rivers.geojson"
    if not p.exists():
        return False
    tree = _rivers(str(p), p.stat().st_mtime)
    if tree is None:
        return False
    from shapely.geometry import Point
    deg = RIVER_KM / (111.32 * max(0.2, math.cos(math.radians(lat))))
    return len(tree.query(Point(lon, lat).buffer(deg), predicate="intersects")) > 0


def burg_props(folder: Path | None, uid: str) -> dict[str, Any] | None:
    if not folder:
        return None
    p = folder / "burgs.geojson"
    if not p.exists():
        return None
    return _burgs(str(p), p.stat().st_mtime).get(uid)


def plan(doc: dict[str, Any], folder: Path | None, world_seed: str, *, coastal: bool = False,
         lore: str = "") -> dict[str, Any] | None:
    """The town plan for a settlement Location: which generator, the link, and an embeddable preview."""
    if doc.get("@type") != "Location" or doc.get("location_type") not in ("capital", "city", "town", "village",
                                                                           "hamlet", "port"):
        return None
    uid = doc["@id"].split("/", 1)[1]
    burg = burg_props(folder, uid) or {}
    if burg.get("link"):  # the DM's own MFCG link in Azgaar wins, as there
        return {"generator": "custom", "link": burg["link"], "preview": burg["link"]}
    # the world's own figure (the DM may have changed it) wins over the import's
    people = int(doc.get("population") or burg.get("people") or 0) or 1000
    capital = doc.get("location_type") == "capital" or bool(burg.get("capital"))
    seed = burg.get("MFCG") or _seed(world_seed, uid) % 10**9
    lon, lat = doc.get("lon"), doc.get("lat")
    coast = coastal or bool(burg.get("port")) or "port" in (doc.get("tags") or [])
    river = bool(burg["river"]) if "river" in burg else (
        folder is not None and lon is not None and lat is not None and _near_river(folder, lon, lat))
    biome = burg.get("biome")
    farms = biome is None or biome in (range(1, 9) if river else range(5, 9))
    # Azgaar's features were decided for its own population: a place that has since grown or shrunk is re-decided
    known = all(k in burg for k in ("citadel", "walls", "plaza", "temple", "shanty")) and \
        int(burg.get("people") or people) == people
    feats = {k: int(burg[k]) for k in ("citadel", "walls", "plaza", "temple", "shanty")} if known else \
        features(people, capital, _seed(world_seed, uid, "features"))
    from_lore = lore_features(lore)
    feats.update({k: 1 for k in from_lore})
    name = doc.get("name") or ""
    link = city_link(name, people, seed, river=river, coast=coast, farms=farms, feats=feats,
                     hub=capital, sea=burg.get("sea"))
    return {"generator": "city", "link": link, "preview": _preview(link), "from_lore": from_lore}
