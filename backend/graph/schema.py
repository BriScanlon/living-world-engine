"""TerminusDB schema for the Living World Engine.

Two independent time axes make the graph *bi-temporal*:

* **Transaction time** — every write is a TerminusDB commit on a branch, so the
  full history of *what we recorded and when* is preserved, branchable, diffable.
* **Valid (in-world) time** — every node and edge carries ``in_world_start`` /
  ``in_world_end`` (campaign day integers). Facts are never deleted when they stop
  being true; their ``in_world_end`` is set instead, so you can ask
  "what was true on day 42?" on any branch, at any commit.

Node types: Character, Faction, Location, Item, Monster, Event, Rumor, Goal.
Edge types (first-class documents so they can carry temporal properties):
DesireEdge (WANTS/NEEDS/FEARS), ControlEdge (CONTROLS/OWNS),
RelationshipEdge (trust -100..+100), EpistemicEdge (KNOWS/BELIEVES).

Epistemic rule: an agent may only reason over nodes linked to it through
KNOWS/BELIEVES edges (plus itself and its own desires/goals/holdings/relationships).
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Any

# ---------------------------------------------------------------------------
# Vocabulary
# ---------------------------------------------------------------------------
NODE_TYPES = ["Character", "Faction", "Location", "Province", "Item", "Monster", "Event", "Rumor", "Goal", "Company", "Countdown"]
COMPANY_KINDS = ["army", "warband", "adventurers", "caravan", "spies"]
AGENT_TYPES = ["Character", "Faction"]
EDGE_TYPES = ["DesireEdge", "ControlEdge", "RelationshipEdge", "EpistemicEdge"]
# where someone or something was, between two days (graph.presence); not an agent-to-agent tie, so not in EDGE_TYPES
HISTORY_TYPES = ["PresenceEdge", "JourneyEdge"]
META_TYPES = ["ForecastRun", "Alias", "WorldAtlas", "Map", "CatalogueEntry", "Calendar", "WorldClock", "RuleSection",
              "RuleBook"]

DESIRE_KINDS = ["WANTS", "NEEDS", "FEARS"]
CONTROL_KINDS = ["CONTROLS", "OWNS"]
EPISTEMIC_KINDS = ["KNOWS", "BELIEVES"]
ACCURACY = ["True", "Exaggerated", "False"]
VISIBILITY = ["public", "secret", "leaked"]


def _opt(cls: str) -> dict:
    return {"@type": "Optional", "@class": cls}


def _set(cls: str) -> dict:
    return {"@type": "Set", "@class": cls}


_LEX_UID = {"@type": "Lexical", "@fields": ["uid"]}

TEMPORAL_FIELDS = {
    "in_world_start": _opt("xsd:integer"),
    "in_world_end": _opt("xsd:integer"),
    "source_session": _opt("xsd:string"),
    # Provenance links that make cherry-picking an event (and its consequences) possible
    "source_event": _opt("Event"),
    "ended_by_event": _opt("Event"),
}

SCHEMA: list[dict[str, Any]] = [
    {
        "@type": "@context",
        "@base": "terminusdb:///lwe/data/",
        "@schema": "terminusdb:///lwe/schema#",
        "@documentation": {
            "@title": "Living World Engine",
            "@description": "Bi-temporal, motivational and epistemic world graph for tabletop RPGs.",
        },
    },
    {"@type": "Enum", "@id": "DesireKind", "@value": DESIRE_KINDS},
    {"@type": "Enum", "@id": "ControlKind", "@value": CONTROL_KINDS},
    {"@type": "Enum", "@id": "EpistemicKind", "@value": EPISTEMIC_KINDS},
    {"@type": "Enum", "@id": "Accuracy", "@value": ACCURACY},
    {"@type": "Enum", "@id": "Visibility", "@value": VISIBILITY},
    # ---------------------------------------------------------------- nodes
    {
        "@type": "Class",
        "@id": "Entity",
        "@abstract": [],
        "uid": "xsd:string",
        "name": "xsd:string",
        "aliases": _set("xsd:string"),
        "description": _opt("xsd:string"),
        "tags": _set("xsd:string"),
        **TEMPORAL_FIELDS,
    },
    {
        "@type": "Class",
        "@id": "Character",
        "@inherits": ["Entity"],
        "@key": _LEX_UID,
        "role": _opt("xsd:string"),
        "kind": _opt("xsd:string"),  # npc | pc
        "is_major": _opt("xsd:boolean"),
        "location": _opt("Location"),
        "faction": _opt("Faction"),
        "personality": _opt("xsd:string"),
        # SRD 5.2.1-backed details (see backend/srd)
        "species": _opt("xsd:string"),
        "char_class": _opt("xsd:string"),
        "background": _opt("xsd:string"),
        "level": _opt("xsd:integer"),
        "srd_ref": _opt("xsd:string"),
        "company": _opt("Company"),  # the band they travel with (graph.companies)
    },
    {
        "@type": "Class",
        "@id": "Company",
        "@inherits": ["Entity"],
        "@key": _LEX_UID,
        "@documentation": {"@comment": "A body that moves together: an army, war band, adventuring party, caravan or spy "
                                       "ring. Its marches are JourneyEdges; its location is where it is (or is bound)."},
        "company_kind": _opt("xsd:string"),  # army | warband | adventurers | caravan | spies
        "faction": _opt("Faction"),
        "leader": _opt("Character"),
        "troops": _opt("xsd:integer"),  # rank and file, besides named members
        "srd_ref": _opt("xsd:string"),  # what the rank and file are (an SRD/homebrew stat block); default a guard
        "location": _opt("Location"),
        "trade_with": _opt("Location"),  # a caravan's other end (the first is its faction's seat): simulation.economy
        "wage": _opt("xsd:double"),  # gp a trooper a day (missing: an untrained hireling's 0.2; a trained one is 2)
    },
    {
        "@type": "Class",
        "@id": "Faction",
        "@inherits": ["Entity"],
        "@key": _LEX_UID,
        "resources": _opt("xsd:integer"),  # its means, 0-100, for prompts and battles: from treasury (economy.means)
        "treasury": _opt("xsd:integer"),  # gold pieces (missing: worked out from resources, economy.treasury_of)
        "tax_burden": _opt("xsd:string"),  # light | normal | heavy | war (economy.BURDENS)
        "other_income": _opt("xsd:integer"),  # gp a day besides taxes: mines, tribute, tolls
        "magic": _opt("xsd:string"),  # open | distrusted | shunned: magic in the places it holds (atlas.shops.MAGIC)
        "building_style": _opt("xsd:string"),  # how its places are built on battle maps (edit.BUILDING_STYLES)
        "influence": _opt("xsd:integer"),
        "is_party": _opt("xsd:boolean"),
        "is_major": _opt("xsd:boolean"),
        "headquarters": _opt("Location"),
        "color": _opt("xsd:string"),  # map colour for its territory
    },
    {
        "@type": "Class",
        "@id": "Location",
        "@inherits": ["Entity"],
        "@key": _LEX_UID,
        "location_type": _opt("xsd:string"),  # capital | city | town | district | tavern | wilderness | building
        "parent": _opt("Location"),
        # Geography (atlas): WGS84-style lon/lat on the campaign planet
        "lon": _opt("xsd:double"),
        "lat": _opt("xsd:double"),
        "province": _opt("Province"),
        "population": _opt("xsd:integer"),
        "prosperity": _opt("xsd:integer"),  # 0-100, missing = economy.BASELINE (simulation.economy)
        "produces": _opt("xsd:string"),  # a mine, quarry, lumber camp, fishery or farm: which material (atlas.resources)
        # where the DM pinned it on its town's saved plan: "<plan tag>:<x>,<y>" (fractions; atlas.service.plan_key)
        "plan_pin": _opt("xsd:string"),
    },
    {
        "@type": "Class",
        "@id": "Province",
        "@inherits": ["Entity"],
        "@key": _LEX_UID,
        "@documentation": {"@comment": "A territory polygon. The geometry lives in the atlas tiles (feature id = uid); "
                                       "who holds it is a bi-temporal ControlEdge, so borders move with time and branch."},
        "lon": _opt("xsd:double"),
        "lat": _opt("xsd:double"),
        "area_cells": _opt("xsd:integer"),
        "population": _opt("xsd:integer"),  # its countryside (towns count their own)
        "prosperity": _opt("xsd:integer"),
        "atlas": _opt("xsd:string"),
    },
    {
        "@type": "Class",
        "@id": "Item",
        "@inherits": ["Entity"],
        "@key": _LEX_UID,
        "item_type": _opt("xsd:string"),
        "value": _opt("xsd:integer"),
        "location": _opt("Location"),
        "rarity": _opt("xsd:string"),
        "srd_ref": _opt("xsd:string"),
    },
    {
        "@type": "Class",
        "@id": "Monster",
        "@inherits": ["Entity"],
        "@key": _LEX_UID,
        "threat": _opt("xsd:integer"),
        "location": _opt("Location"),
        "challenge": _opt("xsd:string"),  # SRD challenge rating, e.g. "1/4", "17"
        "srd_ref": _opt("xsd:string"),
        "count": _opt("xsd:integer"),
    },
    {
        "@type": "Class",
        "@id": "Goal",
        "@inherits": ["Entity"],
        "@key": _LEX_UID,
        "owner": "Entity",
        "target": _opt("Entity"),
        "priority": "xsd:double",
        # Progress clock (Blades-in-the-Dark style): ticks every N in-world days
        "clock_segments": "xsd:integer",
        "clock_progress": "xsd:integer",
        "ticks_every_days": "xsd:integer",
        "status": "xsd:string",  # active | achieved | failed | abandoned
    },
    {
        "@type": "Class",
        "@id": "Countdown",
        "@inherits": ["Entity"],
        "@key": _LEX_UID,
        "@documentation": {"@comment": "Something set for a coming day (a ritual, a wedding, a fleet's sailing): "
                                       "known from in_world_start, due on due_day. graph.countdowns."},
        "due_day": "xsd:integer",
        "actors": _set("Entity"),  # who takes part: they know of it and wake for it
        "location": _opt("Location"),
        "visibility": "Visibility",
        "status": "xsd:string",  # coming | due (the day came in a forecast) | happened | failed | called_off
        "outcome": _opt("xsd:string"),
    },
    {
        "@type": "Class",
        "@id": "Event",
        "@inherits": ["Entity"],
        "@key": _LEX_UID,
        "summary": "xsd:string",
        "event_type": "xsd:string",  # party_action | faction_move | npc_action | goal_progress | ...
        "actors": _set("Entity"),
        "targets": _set("Entity"),
        "location": _opt("Location"),
        "visibility": "Visibility",
        "caused_by": _opt("Event"),
        "consequences": _opt("xsd:string"),
    },
    {
        "@type": "Class",
        "@id": "Rumor",
        "@inherits": ["Entity"],
        "@key": _LEX_UID,
        "text": "xsd:string",
        "dialogue": "xsd:string",
        "speaker": _opt("xsd:string"),
        "accuracy": "Accuracy",
        "about_event": _opt("Event"),
        "location": "Location",
        "heard_from": _opt("xsd:string"),  # the rumour it was passed on from (simulation.news.onward)
        "hops": _opt("xsd:integer"),  # tellings since it was first heard near its event
    },
    # ---------------------------------------------------------------- edges
    {
        "@type": "Class",
        "@id": "TemporalEdge",
        "@abstract": [],
        "uid": "xsd:string",
        "note": _opt("xsd:string"),
        **TEMPORAL_FIELDS,
    },
    {
        "@type": "Class",
        "@id": "DesireEdge",
        "@inherits": ["TemporalEdge"],
        "@key": _LEX_UID,
        "from_id": "Entity",
        "kind": "DesireKind",
        "target_id": _opt("Entity"),
        "target_text": _opt("xsd:string"),
        "priority": "xsd:double",
    },
    {
        "@type": "Class",
        "@id": "ControlEdge",
        "@inherits": ["TemporalEdge"],
        "@key": _LEX_UID,
        "from_id": "Entity",
        "kind": "ControlKind",
        "target_id": "Entity",
    },
    {
        "@type": "Class",
        "@id": "JourneyEdge",
        "@inherits": ["TemporalEdge"],
        "@key": _LEX_UID,
        "@documentation": {"@comment": "A journey under way from in_world_start until arrival (in_world_end): the road "
                                       "taken (route: JSON [[lon, lat], ...]) at a pace (army, horse, foot)."},
        "who": "Entity",
        "from_place": _opt("Location"),
        "to_place": "Location",
        "pace": "xsd:string",
        "route": "xsd:string",
        "km": _opt("xsd:double"),
    },
    {
        "@type": "Class",
        "@id": "PresenceEdge",
        "@inherits": ["TemporalEdge"],
        "@key": _LEX_UID,
        "@documentation": {"@comment": "A past stay: who was at place from in_world_start until in_world_end (always "
                                       "closed). The entity's own location field is where it is now."},
        "who": "Entity",
        "place": "Location",
    },
    {
        "@type": "Class",
        "@id": "RelationshipEdge",
        "@inherits": ["TemporalEdge"],
        "@key": _LEX_UID,
        "from_id": "Entity",
        "to_id": "Entity",
        "trust_score": "xsd:integer",
        "label": "xsd:string",
    },
    {
        "@type": "Class",
        "@id": "EpistemicEdge",
        "@inherits": ["TemporalEdge"],
        "@key": _LEX_UID,
        "agent_id": "Entity",
        "kind": "EpistemicKind",
        "fact_or_event_id": "Entity",
        "confidence": "xsd:double",
    },
    # ---------------------------------------------------------------- meta
    {
        "@type": "Class",
        "@id": "Alias",
        "@key": _LEX_UID,
        "@documentation": {"@comment": "Entity-resolution alias table: surface form -> canonical node."},
        "uid": "xsd:string",
        "surface": "xsd:string",
        "canonical": "Entity",
    },
    {
        "@type": "Class",
        "@id": "Map",
        "@inherits": ["Entity"],
        "@key": _LEX_UID,
        "@documentation": {"@comment": "A virtual-tabletop map linked to a place. Bi-temporal: a new version (say, after "
                                       "the warehouse burns) starts on its day and the old one ends."},
        "place": "Location",
        "kind": _opt("xsd:string"),  # battle | building | town | region
        "vtt_map_id": "xsd:string",
        "width_px": _opt("xsd:integer"),
        "height_px": _opt("xsd:integer"),
        "metres_per_px": _opt("xsd:double"),
        "rotation_deg": _opt("xsd:double"),
        "anchor_lon": _opt("xsd:double"),
        "anchor_lat": _opt("xsd:double"),
        "thumb_path": _opt("xsd:string"),
        "media_type": _opt("xsd:string"),
        "margin_px": _opt("xsd:integer"),  # a tile's painted margin round its picture (the VTT keeps it padded)
        "source": _opt("xsd:string"),  # what made the picture, as the tabletop says: generated, battlemap, plan, studio...
    },
    {
        "@type": "Class",
        "@id": "CatalogueEntry",
        "@key": _LEX_UID,
        "@documentation": {"@comment": "A homebrew creature, people or item, shaped like an SRD entry (id home:<uid>). "
                                       "Lives in the homebrew library and is copied into each world the wizard builds."},
        "uid": "xsd:string",
        "name": "xsd:string",
        "kind": "xsd:string",  # monster | species | item
        "data": "xsd:string",  # JSON: the SRD-shaped fields (ac, hp, cr, size, type, traits, biomes, rarity...)
        "tags": _set("xsd:string"),
        "overrides": _opt("xsd:string"),  # an SRD id this entry replaces, e.g. srd:goblin
        "derived_from": _opt("xsd:string"),  # the SRD entry it was started from (keeps SRD attribution)
        "updated_at": _opt("xsd:string"),
    },
    {
        "@type": "Class",
        "@id": "RuleSection",
        "@key": _LEX_UID,
        "@documentation": {"@comment": "One section of a rules book (SRD 5.2.1, CC-BY-4.0), from backend/srd/rules/*.md. "
                                       "Lives in the rules database (RULES_DB), loaded at start-up; Ask searches it."},
        "uid": "xsd:string",
        "book": "xsd:string",
        "title": "xsd:string",
        "chapter": "xsd:string",
        "trail": "xsd:string",  # the headings above it: "Playing the Game > Combat > Cover"
        "level": "xsd:integer",  # heading depth: 1 = a chapter
        "order": "xsd:integer",  # place in the book
        "text": "xsd:string",  # Markdown
    },
    {
        "@type": "Class",
        "@id": "RuleBook",
        "@key": _LEX_UID,
        "@documentation": {"@comment": "A rules book in the rules database: its files' hash says whether to reload it."},
        "uid": "xsd:string",
        "name": "xsd:string",
        "hash": "xsd:string",
        "sections": "xsd:integer",
        "licence": "xsd:string",
    },
    {
        "@type": "Class",
        "@id": "WorldClock",
        "@key": _LEX_UID,
        "@documentation": {"@comment": "Today in the world (graph.clock): the party's day. Canon may hold later facts "
                                       "(forecast events still to come); they don't make today."},
        "uid": "xsd:string",
        "today": "xsd:integer",
    },
    {
        "@type": "Class",
        "@id": "Calendar",
        "@key": _LEX_UID,
        "@documentation": {"@comment": "The world's calendar (graph.calendar): months, festival days, which engine day a "
                                       "year starts on, the year and era. One doc, Calendar/main, on main."},
        "uid": "xsd:string",
        "data": "xsd:string",  # JSON: graph.calendar.Calendar
    },
    {
        "@type": "Class",
        "@id": "WorldAtlas",
        "@key": _LEX_UID,
        "@documentation": {"@comment": "A generated or imported planet whose static layers live on disk (GeoJSON / PMTiles)."},
        "uid": "xsd:string",
        "name": "xsd:string",
        "source": "xsd:string",  # e.g. azgaar-full-json, sample
        "seed": _opt("xsd:string"),
        "bbox": "xsd:string",  # JSON [west, south, east, north]
        "centre": _opt("xsd:string"),  # JSON [lon, lat] to open the map on
        "imported_at": "xsd:string",
        "layers": "xsd:string",  # JSON list of layer names available on disk
        "has_tiles": "xsd:boolean",
    },
    {
        "@type": "Class",
        "@id": "ForecastRun",
        "@key": _LEX_UID,
        "uid": "xsd:string",
        "branch": "xsd:string",
        "base_branch": "xsd:string",
        "base_commit": _opt("xsd:string"),
        "session_label": "xsd:string",
        "session_number": "xsd:integer",
        "start_day": "xsd:integer",
        "end_day": "xsd:integer",
        "summary": "xsd:string",
        "created_at": "xsd:string",
        "status": "xsd:string",
        "mock_llm": "xsd:boolean",
        "report_json": _opt("xsd:string"),
    },
]

def _integer_fields() -> set[str]:
    """Every field the schema stores as ``xsd:integer`` (plain or Optional)."""
    out = set()
    for c in SCHEMA:
        for k, v in c.items():
            if not k.startswith("@") and (v == "xsd:integer" or (isinstance(v, dict) and v.get("@class") == "xsd:integer")):
                out.add(k)
    return out


# Fields TerminusDB returns as strings that we want as ints (xsd:integer is arbitrary precision). Taken from the
# schema, so a new integer field can't be left out (``hops`` was, and broke forecasts once rumours were passed on).
INT_FIELDS = _integer_fields() | {"start_day", "end_day"}
# Set-valued fields that TerminusDB omits when empty.
SET_FIELDS = {"aliases", "tags", "actors", "targets"}
# Fields holding document links (used for dependency closure / integrity).
LINK_FIELDS = {
    "location", "faction", "headquarters", "parent", "owner", "target", "caused_by",
    "about_event", "from_id", "to_id", "target_id", "agent_id", "fact_or_event_id",
    "source_event", "ended_by_event", "canonical", "actors", "targets", "province", "place", "trade_with",
}
# Provenance links that can be dropped when cherry-picking if their target is absent.
SOFT_LINK_FIELDS = {"caused_by", "source_event", "ended_by_event", "about_event"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text or "unnamed"


def doc_id(doc_type: str, uid: str) -> str:
    return f"{doc_type}/{uid}"


def type_of(doc_id_: str) -> str:
    return doc_id_.split("/", 1)[0]


def stable_uid(prefix: str, *parts: Any, length: int = 10) -> str:
    """Deterministic short uid — keeps mock runs reproducible and diffs readable."""
    h = hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:length]
    return f"{prefix}-{h}"


def normalize(doc: dict[str, Any]) -> dict[str, Any]:
    """Coerce TerminusDB JSON into predictable Python types."""
    out = dict(doc)
    for k in INT_FIELDS:
        if k in out and out[k] is not None and not isinstance(out[k], int):
            try:
                out[k] = int(out[k])
            except (TypeError, ValueError):
                pass
    for k in SET_FIELDS:
        if k in TYPE_FIELDS.get(out.get("@type", ""), set()):
            out.setdefault(k, [])
    return out


def _collect_type_fields() -> dict[str, set[str]]:
    classes = {c["@id"]: c for c in SCHEMA if c.get("@type") == "Class"}

    def fields(cid: str) -> set[str]:
        c = classes[cid]
        own = {k for k in c if not k.startswith("@")}
        for parent in c.get("@inherits", []):
            own |= fields(parent)
        return own

    return {cid: fields(cid) for cid in classes}


TYPE_FIELDS: dict[str, set[str]] = _collect_type_fields()


def clean_for_write(doc: dict[str, Any]) -> dict[str, Any]:
    """Strip None values / unknown fields so the document validates against the schema."""
    allowed = TYPE_FIELDS.get(doc["@type"], set())
    out: dict[str, Any] = {"@type": doc["@type"]}
    for k, v in doc.items():
        if k.startswith("@") or k not in allowed or v is None:
            continue
        if isinstance(v, (list, set, tuple)):
            v = sorted(set(v)) if k in SET_FIELDS else list(v)
        out[k] = v
    return out
