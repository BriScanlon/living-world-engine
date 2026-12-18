"""The shops of a settlement, generated when asked (docs/economy.md): never simulated one by one.

How many of each kind a place has comes from people per business (``SHOPS``: Medieval Demographics Made Easy's
support values, from the Paris tax roll of 1292) over its *catchment* (the town and a share of its province's
countryside, which comes to market there), at least one for each building of that kind on its town plan
(``atlas.buildings``). What a shop stocks and charges comes from SRD 5.2.1 prices (the catalogue's where it has
them, else ``PRICES``), times the place's fortunes (``simulation.economy.PRICES``): a ruined town has less and asks
more. Everything is seeded by the place, so a sheet is the same every time it is opened on the same day.

Only shops the DM makes real (``real``) become graph docs: a ``shop`` Location in the town with its keeper, its
workers and its stock as Items.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
from pathlib import Path
from typing import Any

# kind -> (name, people per shop, plan buildings that are one, workers, stock lines). People per shop are Medieval
# Demographics Made Easy's support values, but a temple is one a 1,500 (a priested temple: the parish chapels and
# wayside shrines between them aren't listed). A town's plan gives each shop a building of its kind (atlas.buildings).
SHOPS: dict[str, tuple[str, int, tuple[str, ...], int, tuple[str, ...]]] = {
    "tavern": ("Tavern", 400, ("tavern",), 2, ("ale", "wine", "meal", "bread", "cheese")),
    "general": ("General store", 700, ("general",), 1, ("rope", "torch", "rations", "bedroll", "backpack", "waterskin",
                                               "tinderbox", "lantern", "oil", "crowbar", "tent", "pole", "chalk",
                                               "candle", "string", "shovel", "piton")),
    "baker": ("Baker", 800, ("baker",), 1, ("bread", "rations")),
    "butcher": ("Butcher", 1200, ("butcher",), 1, ("meat", "rations")),
    "tailor": ("Tailor", 250, ("tailor",), 1, ("clothes_common", "clothes_fine", "clothes_traveller")),
    "stables": ("Livery stable", 1000, ("livery",), 1, ("riding_horse", "pony", "mule", "draft_horse", "saddle",
                                                         "feed", "stabling", "cart")),
    "smithy": ("Blacksmith", 1500, ("smithy",), 1, ("dagger", "handaxe", "mace", "spear", "sickle", "light_hammer",
                                                    "shortsword", "longsword", "battleaxe", "warhammer", "shield",
                                                    "manacles", "piton", "crowbar")),
    "armourer": ("Armourer", 2300, ("armourer",), 1, ("padded", "leather", "hide", "chain_shirt", "scale", "ring_mail",
                                          "chain_mail", "breastplate", "splint", "half_plate", "plate", "shield")),
    "bowyer": ("Bowyer and fletcher", 2000, ("bowyer",), 1, ("shortbow", "longbow", "light_crossbow", "heavy_crossbow",
                                                    "arrows", "bolts", "quiver")),
    "inn": ("Inn", 2000, ("inn",), 3, ("room_modest", "room_comfortable", "meal", "ale", "stabling")),
    "apothecary": ("Apothecary", 1700, ("apothecary",), 1, ("healing", "antitoxin", "healers_kit", "perfume", "vial")),
    "temple": ("Temple", 1500, ("temple", "chapel"), 2, ("holy_water", "healing", "cantrip_service")),
    "magic": ("Magic shop", 2800, ("magic",), 1, ("scroll_cantrip", "ink", "ink_pen", "parchment", "paper", "vial",
                                         "component_pouch", "magnifying_glass")),
    "bookseller": ("Bookseller", 6300, ("bookseller",), 1, ("book", "paper", "parchment", "ink", "map")),
    "fishmonger": ("Fishmonger", 1500, ("fishmonger",), 1, ("fish", "fish_salted")),  # only where fish isn't scarce
}
# what each kind's stock is made of (atlas.resources): plentiful locally is cheaper and fuller, scarce dearer and thin
MADE_OF = {"smithy": "iron", "armourer": "iron", "baker": "grain", "tavern": "grain", "butcher": "livestock",
           "stables": "livestock", "bowyer": "timber", "fishmonger": "fish"}
SUPPLY = {"plentiful": (0.85, 1.15), "usual": (1.0, 1.0), "scarce": (1.3, 0.6)}  # price x, share in stock x
# name, gp, unit; SRD 5.2.1 equipment prices (entered by hand: the catalogue's parser doesn't capture these tables
# yet; a catalogue price of the same name wins)
PRICES: dict[str, tuple[str, float, str]] = {
    "ale": ("Ale (mug)", 0.04, "mug"), "wine": ("Wine, common (pitcher)", 0.2, "pitcher"),
    "meal": ("Meal, modest", 0.3, "meal"), "bread": ("Bread (loaf)", 0.02, "loaf"),
    "cheese": ("Cheese (wedge)", 0.1, "wedge"), "meat": ("Meat (chunk)", 0.3, "chunk"),
    "rations": ("Rations (1 day)", 0.5, "day"), "rope": ("Rope (50 feet)", 1, "coil"), "torch": ("Torch", 0.01, "torch"),
    "bedroll": ("Bedroll", 1, "bedroll"), "backpack": ("Backpack", 2, "pack"), "waterskin": ("Waterskin", 0.2, "skin"),
    "tinderbox": ("Tinderbox", 0.5, "box"), "lantern": ("Lantern, hooded", 5, "lantern"), "oil": ("Oil (flask)", 0.1, "flask"),
    "crowbar": ("Crowbar", 2, "bar"), "tent": ("Tent", 2, "tent"), "pole": ("Pole", 0.05, "pole"),
    "chalk": ("Chalk", 0.01, "piece"), "candle": ("Candle", 0.01, "candle"), "string": ("String", 0.1, "length"),
    "shovel": ("Shovel", 2, "shovel"), "piton": ("Piton", 0.05, "piton"), "manacles": ("Manacles", 2, "pair"),
    "clothes_common": ("Clothes, common", 0.5, "set"), "clothes_fine": ("Clothes, fine", 15, "set"),
    "clothes_traveller": ("Clothes, traveler's", 2, "set"),
    "riding_horse": ("Riding horse", 75, "horse"), "pony": ("Pony", 30, "pony"), "mule": ("Mule", 8, "mule"),
    "draft_horse": ("Draft horse", 50, "horse"), "saddle": ("Saddle, riding", 10, "saddle"),
    "feed": ("Feed (1 day)", 0.05, "day"), "stabling": ("Stabling per day", 0.5, "day"), "cart": ("Cart", 15, "cart"),
    "dagger": ("Dagger", 2, "dagger"), "handaxe": ("Handaxe", 5, "axe"), "mace": ("Mace", 5, "mace"),
    "spear": ("Spear", 1, "spear"), "sickle": ("Sickle", 1, "sickle"), "light_hammer": ("Light hammer", 2, "hammer"),
    "shortsword": ("Shortsword", 10, "sword"), "longsword": ("Longsword", 15, "sword"),
    "battleaxe": ("Battleaxe", 10, "axe"), "warhammer": ("Warhammer", 15, "hammer"), "shield": ("Shield", 10, "shield"),
    "padded": ("Padded armor", 5, "suit"), "leather": ("Leather armor", 10, "suit"), "hide": ("Hide armor", 10, "suit"),
    "chain_shirt": ("Chain shirt", 50, "shirt"), "scale": ("Scale mail", 50, "suit"), "ring_mail": ("Ring mail", 30, "suit"),
    "chain_mail": ("Chain mail", 75, "suit"), "breastplate": ("Breastplate", 400, "suit"), "splint": ("Splint armor", 200, "suit"),
    "half_plate": ("Half plate armor", 750, "suit"), "plate": ("Plate armor", 1500, "suit"),
    "shortbow": ("Shortbow", 25, "bow"), "longbow": ("Longbow", 50, "bow"), "light_crossbow": ("Light crossbow", 25, "crossbow"),
    "heavy_crossbow": ("Heavy crossbow", 50, "crossbow"), "arrows": ("Arrows (20)", 1, "bundle"),
    "bolts": ("Bolts (20)", 1, "case"), "quiver": ("Quiver", 1, "quiver"),
    "room_modest": ("Room, modest (per night)", 0.5, "night"), "room_comfortable": ("Room, comfortable (per night)", 0.8, "night"),
    "healing": ("Potion of Healing", 50, "potion"), "antitoxin": ("Antitoxin", 50, "vial"),
    "healers_kit": ("Healer's kit", 5, "kit"), "perfume": ("Perfume", 5, "vial"), "vial": ("Vial", 1, "vial"),
    "holy_water": ("Holy water (flask)", 25, "flask"), "cantrip_service": ("Spellcasting: a cantrip", 30, "casting"),
    "scroll_cantrip": ("Spell Scroll (Cantrip)", 30, "scroll"), "ink": ("Ink", 10, "bottle"), "ink_pen": ("Ink pen", 0.02, "pen"),
    "parchment": ("Parchment", 0.1, "sheet"), "paper": ("Paper", 0.2, "sheet"), "component_pouch": ("Component pouch", 25, "pouch"),
    "magnifying_glass": ("Magnifying glass", 100, "glass"), "book": ("Book", 25, "book"), "map": ("Map", 1, "map"),
    "fish": ("Fish, fresh", 0.05, "fish"), "fish_salted": ("Fish, salted (barrel)", 3, "barrel"),
}
# a place's holder's attitude to magic (Faction.magic) -> the share of the usual magic shops it has
MAGIC = {"open": 1.0, "distrusted": 0.25, "shunned": 0.0}
SHOWN = 3                     # shops of a kind listed in full (the rest are counted)
COUNTRYSIDE_SHARE = 1         # a town draws market-goers from its province's countryside, up to this x its own people
LOCAL = ("tavern", "inn", "temple", "baker", "butcher", "tailor")  # used by the town's own people (villages have theirs)
NOUN = {"general": "Sundries", "baker": "Bakery", "butcher": "Butchery", "tailor": "Tailoring", "stables": "Livery",
        "smithy": "Forge", "armourer": "Armoury", "bowyer": "Bows and Arrows", "apothecary": "Remedies",
        "magic": "Curios", "bookseller": "Books"}
IN_STOCK = {"thriving": 1.0, "steady": 0.85, "poor": 0.6, "ruined": 0.35}  # share of a shop's lines it has
HAGGLE = 0.10                 # one shop asks up to this much more or less than another
FIRST = ["Aldo", "Bera", "Cael", "Dunstan", "Edda", "Fenn", "Garrick", "Hild", "Ivo", "Jory", "Kesta", "Lorne", "Maud",
         "Nils", "Osric", "Perrin", "Quill", "Rowan", "Sabine", "Tamsin", "Ulric", "Vesna", "Wynn", "Yara"]
FAMILY = ["Ashdown", "Brack", "Cobble", "Dray", "Elmsworth", "Farrow", "Gale", "Holt", "Ironside", "Kettle", "Lark",
          "Marsh", "Nettle", "Oakes", "Pike", "Reed", "Stone", "Thorne", "Underhill", "Vale", "Whitlock", "Yew"]
SIGN_A = ["Gilded", "Rusty", "Drowned", "Laughing", "Crooked", "Silver", "Black", "Wandering", "Sleeping", "Red",
          "Lucky", "Broken", "Golden", "Merry", "Lame", "Hanged"]
SIGN_B = ["Lantern", "Stag", "Goose", "Anchor", "Boar", "Crown", "Barrel", "Kettle", "Fiddler", "Dragon", "Plough",
          "Mermaid", "Wheel", "Raven", "Bell", "Fox"]


def _rng(*parts: Any) -> random.Random:
    return random.Random(int(hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:12], 16))


def catchment(place: dict[str, Any], province: dict[str, Any] | None, towns_in_province: int) -> int:
    """The people who shop here: the place's own, and its share of the countryside (up to COUNTRYSIDE_SHARE x)."""
    own = int(place.get("population") or 0)
    rural = int((province or {}).get("population") or 0) // max(1, towns_in_province)
    return own + min(rural, own * COUNTRYSIDE_SHARE)


def plan_buildings(atlas_dir: Path | None, place_id: str) -> dict[str, int]:
    """How many of each building kind the town's plan on the globe has (none without a plan)."""
    from atlas.local import globe_plan
    p = globe_plan(atlas_dir, {"id": place_id}) if atlas_dir else None
    if not p:
        return {}
    out: dict[str, int] = {}
    for f in json.loads(p.read_text(encoding="utf-8")).get("features", []):
        pr = f.get("properties", {})
        if pr.get("layer") == "building-label" and pr.get("kind"):
            out[pr["kind"]] = out.get(pr["kind"], 0) + 1
    return out


def counts(people: int, buildings: dict[str, int], rng: random.Random, own: int | None = None,
           magic: float = 1.0) -> dict[str, int]:
    """Shops of each kind: people / support value (the fraction a chance of one more), at least one a building.
    ``people`` is the catchment; the ``LOCAL`` kinds count only the place's ``own`` people; ``magic`` scales the
    magic shops (:data:`MAGIC`)."""
    out = {}
    for kind, (_, sv, kinds, _, _) in SHOPS.items():
        n = (own if own is not None and kind in LOCAL else people) / sv * (magic if kind == "magic" else 1.0)
        n = math.floor(n) + (1 if rng.random() < n - math.floor(n) else 0)
        n = max(n, sum(buildings.get(k, 0) for k in kinds))
        if n:
            out[kind] = n
    return out


def price_of(key: str, catalogue_prices: dict[str, float]) -> tuple[str, float, str]:
    name, gp, unit = PRICES[key]
    return name, catalogue_prices.get(name.lower(), gp), unit


def _name(kind: str, rng: random.Random) -> tuple[str, str]:
    keeper = f"{rng.choice(FIRST)} {rng.choice(FAMILY)}"
    label = SHOPS[kind][0]
    if kind in ("tavern", "inn"):
        return f"The {rng.choice(SIGN_A)} {rng.choice(SIGN_B)}", keeper
    if kind == "temple":
        return f"Temple of the {rng.choice(SIGN_A)} {rng.choice(SIGN_B)}", keeper
    return f"{keeper.split()[1]}'s {NOUN.get(kind, label)}", keeper


def money(gp: float) -> str:
    if gp >= 1:
        return f"{round(gp, 1):g} gp"
    if gp >= 0.1:
        return f"{round(gp * 10):g} sp"
    return f"{max(1, round(gp * 100)):g} cp"


def sheet(place: dict[str, Any], province: dict[str, Any] | None, towns_in_province: int, day: int,
          atlas_dir: Path | None = None, catalogue_prices: dict[str, float] | None = None,
          supply: dict[str, str] | None = None, magic: float = 1.0, boom: float = 0.0) -> dict[str, Any]:
    """The shops of ``place`` (a settlement Location doc) on ``day``: counts by kind, the first few in full.
    ``supply``: plentiful / usual / scarce of each material in its province (atlas.resources.supply); ``magic``: the
    share of magic shops its holder allows (:data:`MAGIC`); ``boom``: prices up from loot coin spent there lately
    (simulation.treasure.boom)."""
    from simulation.economy import PRICES as BY_BAND, band
    fortunes = band(place.get("prosperity"))
    people = catchment(place, province, towns_in_province)
    buildings = plan_buildings(atlas_dir, place["@id"])
    n = _counted(place, people, buildings, supply or {}, magic)
    supply = supply or {}
    cat = catalogue_prices or {}
    kinds = []
    for kind, total in sorted(n.items(), key=lambda kv: list(SHOPS).index(kv[0])):
        label, _, _, workers, lines = SHOPS[kind]
        shops = []
        for i in range(min(total, SHOWN)):
            rng = _rng("shop", place["@id"], kind, i)       # who and what: the same every day
            name, keeper = _name(kind, rng)
            local = SUPPLY[supply.get(MADE_OF.get(kind, ""), "usual")]
            dear = (1 + BY_BAND[fortunes] + boom + rng.uniform(-HAGGLE, HAGGLE)) * local[0]
            today = _rng("stock", place["@id"], kind, i, day // 7)  # what's on the shelves changes weekly
            stock = []
            for key in lines:
                if today.random() >= IN_STOCK[fortunes] * local[1]:
                    continue
                item, gp, unit = price_of(key, cat)
                gp = gp * dear
                stock.append({"key": key, "name": item, "unit": unit, "gp": round(gp, 2), "price": money(gp),
                              "count": max(1, round(today.uniform(1, 6) * (1 if gp > 10 else 3)))})
            shops.append({"kind": kind, "index": i, "name": name, "keeper": keeper, "workers": workers,
                          "markup": round(dear - 1, 2), "stock": stock})
        kinds.append({"kind": kind, "label": label, "count": total, "shops": shops})
    return {"place": place["@id"], "name": place.get("name"), "day": day, "fortunes": fortunes,
            "prosperity": place.get("prosperity"), "catchment": people, "buildings": buildings,
            "price_change": round(BY_BAND[fortunes] + boom, 3), "boom": boom, "kinds": kinds,
            "supply": {MADE_OF[k["kind"]]: supply.get(MADE_OF[k["kind"]], "usual") for k in kinds if k["kind"] in MADE_OF}}


def _counted(place: dict[str, Any], people: int, buildings: dict[str, int], supply: dict[str, str],
             magic: float) -> dict[str, int]:
    n = counts(people, buildings, _rng("shops", place["@id"]), int(place.get("population") or 0), magic)
    if supply.get("fish", "scarce") == "scarce":
        n.pop("fishmonger", None)
    return n


def spec_for(shop: dict[str, Any], place: dict[str, Any], locals_know: bool = True) -> dict[str, Any]:
    """A shop from a sheet as a ``graph.found.found`` spec: the shop, its keeper, workers and stock."""
    label = SHOPS[shop["kind"]][0]
    rng = _rng("staff", place["@id"], shop["kind"], shop["index"])
    workers = [{"name": f"{rng.choice(FIRST)} {rng.choice(FAMILY)}", "role": f"works at {shop['name']}"}
               for _ in range(max(0, shop.get("workers", 1) - 1))]
    return {
        "place": {"name": shop["name"], "location_type": "shop", "parent": place["@id"],
                  "province": place.get("province"), "tags": ["shop", shop["kind"]],
                  "description": f"A {label.lower()} in {place.get('name')}, kept by {shop['keeper']}."},
        "ruler": {"name": shop["keeper"], "role": f"keeps {shop['name']}",
                  "description": f"Keeps {shop['name']}, a {label.lower()}."},
        "people": workers,
        "things": [{"name": s["name"], "item_type": "goods", "value": max(0, round(s["gp"])),
                    "description": f"{s['count']} in stock at {s['price']} a {s['unit']}."} for s in shop["stock"]],
        "locals_know": locals_know,
    }


# ------------------------------------------------------------------ against a world
def _view(store, place_id: str, branch: str, day: int | None):
    from graph.world import WorldView
    from simulation.economy import SETTLEMENTS
    docs = store.all_documents(branch)
    day = day if day is not None else WorldView(docs).today()
    w = WorldView(docs, day)
    place = w.get(place_id)
    if not place or place["@type"] != "Location":
        raise ValueError(f"{place_id} isn't a place in this world on day {day}")
    if place.get("parent") or place.get("location_type") not in SETTLEMENTS:
        raise ValueError(f"{place.get('name')} isn't a settlement: shops are a town's, a village's or a city's")
    return w, place, day


def magic_of(w, place: dict[str, Any]) -> float:
    """The share of the usual magic shops a place has: its holder's attitude to magic (``Faction.magic``; open if it
    has none, or no holder)."""
    from simulation.spies import _holder
    try:
        side = w.get(_holder(w, place["@id"]))
    except Exception:  # a holder that can't be worked out is no rule against magic
        side = None
    return MAGIC.get(((side or {}).get("magic") or "open").lower(), 1.0)


def _setting(w, place: dict[str, Any]):
    """What a settlement's shops depend on in its world: its province, the towns sharing it, supply and magic."""
    from simulation.economy import SETTLEMENTS
    province = w.get(place.get("province")) if place.get("province") else None
    towns = sum(1 for l in w.of_type("Location") if l.get("province") == place.get("province")
                and not l.get("parent") and l.get("location_type") in SETTLEMENTS) if province else 1
    return province, towns, supply_at(w, province), magic_of(w, place)


def for_place(store, place_id: str, branch: str = "main", day: int | None = None) -> dict[str, Any]:
    """The sheet for a settlement in a world: its province, the towns sharing it, its plan and the catalogue."""
    from atlas.local import _atlas_dir
    from srd import catalogue
    w, place, day = _view(store, place_id, branch, day)
    province, towns, supply, magic = _setting(w, place)
    try:
        folder = _atlas_dir(w)
    except ValueError:
        folder = None
    prices = {p["item"].lower(): float(p["gp"]) for p in catalogue.load().get("prices", []) if p.get("gp") is not None}
    from simulation.treasure import boom
    return sheet(place, province, towns, day, folder, prices, supply, magic, boom(w, place, day))


def counts_for(w, place: dict[str, Any] | None) -> dict[str, int] | None:
    """How many shops of each kind a settlement has from its people alone (not its plan's buildings): what its plan's
    houses are given (atlas.buildings), so the plan shows every shop on its Shops tab. None if it isn't a settlement."""
    from simulation.economy import SETTLEMENTS
    if not place or place.get("@type") != "Location" or place.get("parent") \
            or place.get("location_type") not in SETTLEMENTS:
        return None
    province, towns, supply, magic = _setting(w, place)
    return _counted(place, catchment(place, province, towns), {}, supply, magic)


def supply_at(w, province: dict[str, Any] | None) -> dict[str, str]:
    """How plentiful each material is in a province, from what it makes for its people (towns included) and what
    caravans brought in lately (simulation.economy.supplies)."""
    from atlas.resources import supply
    from simulation.economy import delivered, people_of, production
    if not province:
        return {}
    made = production(w, [province]).get(province["@id"], {})
    if not made:  # no atlas to read the land from: usual prices, and no fishmonger
        return {}
    day = w.day if w.day is not None else w.max_day()
    got = delivered(w.all.values(), w.get, day).get(province["@id"], ())
    return supply(made, people_of(w, province), got)


def real(store, place_id: str, kind: str, index: int, branch: str = "main", day: int | None = None,
         locals_know: bool = True) -> dict[str, Any]:
    """Make one shop of the sheet real: found it in the town with its keeper, workers and stock."""
    from graph.found import found
    s = for_place(store, place_id, branch, day)
    shop = next((x for k in s["kinds"] if k["kind"] == kind for x in k["shops"] if x["index"] == index), None)
    if not shop:
        raise ValueError(f"No {kind} number {index + 1} on {s['name']}'s sheet")
    _, place, _ = _view(store, place_id, branch, day)
    return found(store, spec_for(shop, place, locals_know), branch, s["day"])
