"""LLM (or mock heuristic) extraction of nodes + motivational / epistemic edges from prose."""
from __future__ import annotations

import json
import re
from typing import Literal

from pydantic import BaseModel, Field

from config import get_settings
from ingestion.resolution import EntityResolver

NodeType = Literal["Character", "Faction", "Location", "Item", "Monster"]
EdgeKind = Literal["WANTS", "NEEDS", "FEARS", "CONTROLS", "OWNS", "RELATIONSHIP", "KNOWS", "BELIEVES", "MEMBER_OF", "LOCATED_IN"]


class ExtractedNode(BaseModel):
    name: str
    type: NodeType
    aliases: list[str] = Field(default_factory=list)
    description: str | None = Field(default=None, description=(
        "Everything the TEXT says about it, in a few plain sentences of your own: what it is, looks like, its "
        "history, character, people and what is there. Not one line when the TEXT says more"))
    role: str | None = None
    location_type: str | None = None
    species: str | None = Field(default=None, description="A Character's people (e.g. Elf, or one from CATALOGUE)")


class ExtractedEdge(BaseModel):
    kind: EdgeKind
    source: str = Field(description="Name of the source node (agent)")
    target: str | None = Field(default=None, description="Name of the target node")
    target_text: str | None = Field(default=None, description="Abstract target if no node, e.g. 'wealth'")
    priority: float | None = Field(default=None, ge=0, le=1)
    trust: int | None = Field(default=None, ge=-100, le=100)
    label: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)


class ExtractedEvent(BaseModel):
    name: str = Field(description="A short title, e.g. 'The burning of the Millford Bridge'")
    summary: str
    actors: list[str] = Field(default_factory=list, description="Names of who did it")
    targets: list[str] = Field(default_factory=list, description="Names of who or what it was done to")
    location: str | None = None
    days_ago: int | None = Field(default=None, ge=0, description="Only when the TEXT says how long ago")
    visibility: Literal["public", "secret"] = "public"


class ExtractionResult(BaseModel):
    nodes: list[ExtractedNode] = Field(default_factory=list)
    edges: list[ExtractedEdge] = Field(default_factory=list)
    events: list[ExtractedEvent] = Field(default_factory=list)


SYSTEM = """You extract a knowledge graph from ONE passage of tabletop RPG campaign notes (the TEXT).
Return only what the TEXT itself states. Nodes are things with a proper name:
- Character: one named person or creature with a mind ("Captain Hollis Brand"). Never a role on its own
  ("the captain", "guards", "a wood elf assassin"), never an office or post ("the Harbourmaster", "Warden of
  the Docks": that is the role of whoever holds it), never an idea or a situation.
- Faction: a named organised group (a guild, cult, kingdom, crew, family).
- Location: a named place (a town, building, bridge, road, region).
- Item: a named physical object someone could hold or own (a sword, ledger, crown). Spells, class features,
  abilities, skills, proficiencies, languages and feats are NOT items and not nodes at all.
- Monster: a kind of creature met as a threat ("Marsh Wights", "Giant Rats").
Ideas, situations and conditions ("hunger", "unrest", "peace") are never nodes: when one
is what someone wants, needs or fears, put it in target_text.
Edges (source and target are node names from the TEXT or NAMES):
- WANTS / NEEDS / FEARS (agent -> target node, or target_text) with priority 0..1, only when the TEXT gives the motive
- CONTROLS / OWNS (agent -> place or item; never a person)
- RELATIONSHIP (agent -> agent) with trust -100..100 and a short label (ally, rival, debt, family, employer...)
- KNOWS / BELIEVES (agent -> node it is aware of) with confidence 0..1
- MEMBER_OF (character -> faction), LOCATED_IN (character/item/location -> location)
Give every node a description of all the TEXT tells about it (a few sentences when it says that much), not a
one-line label; leave out what other nodes and edges already say. An agent is a Character or Faction. Do not guess motives or knowledge the TEXT does not give, and leave out what
it only suggests or speculates ("likely", "could", "may", "might", "perhaps", "potentially").
events: things that already HAPPENED at a point in time (a bridge burned, a murder, a battle, a deal struck), named
like a headline ("The burning of Millford Bridge"); never plans, plots, threats, possibilities or ongoing states.
Each with who did it (actors), who or what it was done to (targets), where, and days_ago only when the TEXT says
how long ago in words ("three days ago", "last week"); numbers in brackets are citations, not days. Use names from
the TEXT or NAMES; leave a list empty rather than inventing who.
NAMES lists the campaign's known entities this TEXT seems to refer to, with their types, for naming only: when the
TEXT refers to one (by name, short name, title or nickname, e.g. "the bridge" for "Millford Bridge"), use the
exact name from NAMES and list a new nickname as an alias. Never return an entity from NAMES the TEXT does not refer
to. NOTE (when given) says what the whole note is about: "the subject" means that entity. If the TEXT mentions
nothing new, return empty lists.
CATALOGUE (when given) lists the campaign's own creatures, peoples and treasures that the TEXT names: use those exact
names. A creature is a Monster node, a treasure an Item node, and a people is a Character's species, not a node."""
SHEET = """
This note is a CHARACTER SHEET for the subject. Return the subject (with species and role, e.g. "ranger"), the
people, places and factions the sheet names, and physical items the subject carries. Ignore stats, spells, features,
traits, proficiencies and abilities entirely."""

MAX_NAMES = 60
_CAPS = re.compile(r"\b[A-Z][\w'’-]+(?:\s+(?:of|the|de|von)?\s*[A-Z][\w'’-]+){0,4}")


def relevant_names(chunk: str, resolver: EntityResolver, limit: int = MAX_NAMES) -> list[str]:
    """Canonical names of known entities this chunk refers to: exact mentions of names and aliases first, then
    fuzzy matches of its capitalised phrases ("the Baron" -> Lord Aldric Vane). Not the whole world."""
    ids: list[str] = [m.doc_id for m in resolver.find_mentions(chunk)]
    for phrase in _CAPS.findall(chunk):
        if phrase not in STOP:
            hit = resolver.resolve(phrase)
            if hit:
                ids.append(hit)
    names: list[str] = []
    for i in ids:
        n = resolver.names.get(i)
        if n and n not in names:
            names.append(n)
    return names[:limit]


def llm_extract(chunk: str, known: list, catalogue: list[dict[str, str]] | None = None,
                note: dict | None = None) -> ExtractionResult:
    from llm.client import get_llm

    payload: dict = {"TEXT": chunk, "NAMES": known[:MAX_NAMES]}
    if note:
        payload["NOTE"] = note
    if catalogue:
        payload["CATALOGUE"] = catalogue
    user = json.dumps(payload)
    system = SYSTEM + (SHEET if note and note.get("kind") == "character sheet" else "")
    return get_llm().structured(system, user, ExtractionResult, temperature=0.1, kind="extract")


# headings (or "Label:" lines) whose lists are a character's rules, not the world: names under them aren't entities
ABILITY_HEADS = re.compile(r"\b(spells?|cantrips?|features?|traits?|abilit(?:y|ies)|proficienc(?:y|ies)|skills?|feats?|"
                           r"languages?|saving throws?|senses|class|fighting styles?)\b", re.I)
SHEET_MARKS = re.compile(r"\b(armou?r class|hit points|proficiency bonus|saving throws?|spell slots?|"
                         r"spell save dc|STR|DEX|CON|INT|WIS|CHA)\b")


CITATION = re.compile(r"\s*\[(?:(?:Summary|Query|Sources?|Ref|Note)\b,?\s*)?[\d\s,;\u2013-]*\]")
TIME_WORDS = re.compile(r"\b(ago|yesterday|last (?:night|week|month|year|season)|earlier this|the other day|"
                        r"days? before|weeks? before)\b", re.I)


def tidy_text(text: str) -> str:
    """What the model reads: source citations ("[Source, 12, 40]", "[3-5]") dropped, so their numbers aren't taken for
    days or counts, and a table's padding squeezed (wide Markdown tables are mostly spaces and dashes)."""
    text = CITATION.sub("", text)
    out = []
    for line in text.splitlines():
        if line.lstrip().startswith("|"):
            line = re.sub(r"-{3,}", "---", re.sub(r" {2,}", " ", line))
        out.append(line)
    return "\n".join(out)


def is_sheet(text: str) -> bool:
    """Does this read like a character sheet (stats, AC, hit points, spell slots)?"""
    return len(set(m.lower() for m in SHEET_MARKS.findall(text))) >= 3


def ability_names(text: str) -> set[str]:
    """Normalised names listed under a spells/features/traits/proficiencies heading, or after such a label."""
    out: set[str] = set()
    under = False
    for line in text.splitlines():
        t = line.strip()
        head = re.match(r"^(#{1,6}\s+|\*\*|__)?([^:*_#]{2,40}?)(\*\*|__)?\s*:?\s*$", t) if t else None
        if t.startswith("#") or (head and not t.startswith(("-", "*  ", "+"))):
            under = bool(ABILITY_HEADS.search(t))
            continue
        label = re.match(r"^[-*+]?\s*\**([^:*]{2,40}?)\**\s*:\s*(.+)$", t)
        if label and ABILITY_HEADS.search(label.group(1)):
            out |= {_words(x) for x in re.split(r"[,;]", label.group(2)) if x.strip()}
            continue
        if under and t:
            item = re.sub(r"^[-*+\d.)\s]+", "", t)
            name = re.split(r"\s*[:(\u2014\u2013-]\s", item, maxsplit=1)[0].strip("*_ ")
            if name:
                out.add(_words(name))
    return {n for n in out if n}


def _words(s: str) -> str:
    """Lower-case words separated by single spaces (punctuation and line breaks become spaces, not glue)."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s.lower()).split())


def _in_text(name: str, text: str) -> bool:
    """Does the name occur in the text as whole words? A plural counts ("Marsh Wights" grounds "Marsh Wight")."""
    from ingestion.resolution import strip_honorifics
    t = f" {_words(text)} "
    return any(re.search(rf" {re.escape(k)}(?:s|es)? ", t) for k in {_words(name), _words(strip_honorifics(name))}
               if len(k) > 2)


def ground(result: ExtractionResult, chunk: str, resolver: EntityResolver,
           subject: str | None = None) -> ExtractionResult:
    """Keep only what the chunk refers to. A node stays if its name or an alias occurs in the chunk, or it is a
    known entity the chunk mentions (or the note's ``subject``); an edge stays if its source does and its target does
    or is any known entity. Stops a model that copies the NAMES list (or invents) from writing those entities into
    the graph. Also drops what is never an entity: a role with no name ("the Captain"), and anything listed under a
    sheet's spells/features/traits ("Cure Wounds")."""
    from ingestion.resolution import is_generic
    mentioned = {m.doc_id for m in resolver.find_mentions(chunk)}
    if subject:
        mentioned.add(subject)
    rules = ability_names(chunk)

    def grounded(name: str | None, aliases: list[str] = ()) -> bool:
        if not name:
            return False
        if any(_in_text(s, chunk) for s in (name, *aliases)):
            return True
        hit = resolver.resolve(name)
        return bool(hit and hit in mentioned)

    def entity(name: str) -> bool:
        known = resolver.resolve(name, near=mentioned) is not None  # "the Captain" when the chunk names one
        office = bool(re.search(r"[/()]", name))  # "Warden/Exciseman", "Keeper (Warden of the Docks)": a post
        return known or (_words(name) not in rules and not is_generic(name) and not office)

    nodes = [n for n in result.nodes if grounded(n.name, n.aliases) and entity(n.name)]
    kept = {n.name for n in nodes}
    dropped = {n.name for n in result.nodes} - kept
    edges = []
    for e in result.edges:
        src_ok = e.source not in dropped and (e.source in kept or grounded(e.source)) and entity(e.source)
        tgt_ok = (e.target is None and bool(e.target_text)) or (e.target is not None and e.target not in dropped and (
            e.target in kept or grounded(e.target) or resolver.resolve(e.target) is not None) and entity(e.target))
        if src_ok and tgt_ok:
            edges.append(e)
    named = lambda xs: [x for x in xs if x not in dropped and (x in kept or grounded(x))]  # noqa: E731
    timed = bool(TIME_WORDS.search(chunk))  # how long ago only when the text says so in words
    events = [ev.model_copy(update={"actors": named(ev.actors), "targets": named(ev.targets),
                                    "location": (named([ev.location]) or [None])[0] if ev.location else None,
                                    "days_ago": ev.days_ago if timed else None})
              for ev in result.events if ev.summary.strip() and len(ev.name.split()) >= 2]
    return ExtractionResult(nodes=nodes, edges=edges, events=events)


# --------------------------------------------------------------------------- mock heuristic
FACTION_WORDS = r"(?:Guild|House|Order|Company|Brotherhood|Sisterhood|Cult|Clan|Syndicate|Circle|Legion|Watch|Church|Council)"
PLACE_WORDS = r"(?:Tavern|Inn|Keep|Manor|Docks|Village|City|Town|Tower|Temple|Shrine|Marsh|Forest|Castle|Harbour|Harbor|Market|Quarter|Hall|Mine|Caves?)"
ITEM_WORDS = r"(?:Sword|Blade|Ledger|Crown|Ring|Amulet|Seal|Tome|Book|Staff|Key|Map|Orb|Chalice|Dagger|Shield|Bell)"
MONSTER_WORDS = r"(?:Dragon|Hag|Troll|Wyrm|Beast|Ghoul|Lich|Wraith|Ogre|Giant)"
ADV = r"(?:,?\s+(?:now|still|secretly|openly|deeply|also|quietly|desperately))?"
PROPER = r"((?:[A-Z][\w'’-]+)(?:\s+(?:of|the|de|von)?\s*[A-Z][\w'’-]+){0,4})"

PATTERNS: list[tuple[str, str, dict]] = [
    (rf"{PROPER}{ADV},?\s+(?:desperately\s+)?(?:wants|desires|covets|seeks|craves)\s+(?:to\s+\w+\s+)?(?:the\s+)?{PROPER}", "WANTS", {"priority": 0.7}),
    (rf"{PROPER}{ADV},?\s+(?:needs|requires|must have)\s+(?:to\s+\w+\s+)?(?:the\s+)?{PROPER}", "NEEDS", {"priority": 0.75}),
    (rf"{PROPER}{ADV},?\s+(?:fears|dreads|is afraid of|is terrified of)\s+(?:the\s+)?{PROPER}", "FEARS", {"priority": 0.6}),
    (rf"{PROPER}{ADV},?\s+(?:controls|rules|runs|governs|holds)\s+(?:the\s+)?{PROPER}", "CONTROLS", {}),
    (rf"{PROPER}{ADV},?\s+(?:owns|possesses|carries|keeps)\s+(?:the\s+)?{PROPER}", "OWNS", {}),
    (rf"{PROPER}{ADV},?\s+(?:hates|despises|loathes|distrusts)\s+(?:the\s+)?{PROPER}", "RELATIONSHIP", {"trust": -50, "label": "rival"}),
    (rf"{PROPER}{ADV},?\s+(?:trusts|loves|admires|is allied with|serves)\s+(?:the\s+)?{PROPER}", "RELATIONSHIP", {"trust": 45, "label": "ally"}),
    (rf"{PROPER}\s+owes\s+(?:a\s+debt\s+to\s+)?(?:the\s+)?{PROPER}", "RELATIONSHIP", {"trust": -10, "label": "debt"}),
    (rf"{PROPER}{ADV},?\s+(?:knows about|knows of|knows that|has learned of|discovered)\s+(?:the\s+)?{PROPER}", "KNOWS", {"confidence": 1.0}),
    (rf"{PROPER}{ADV},?\s+(?:believes|suspects|has heard)\s+(?:that\s+)?(?:the\s+)?{PROPER}", "BELIEVES", {"confidence": 0.6}),
    (rf"{PROPER},?\s+(?:a|an|the)?\s*(?:member|agent|leader|head|captain|guildmistress|guildmaster) of\s+(?:the\s+)?{PROPER}", "MEMBER_OF", {}),
]
STOP = {"The", "A", "An", "He", "She", "They", "It", "His", "Her", "Their", "When", "If", "But", "And", "In", "On"}


def guess_type(name: str) -> str:
    if re.search(rf"\b{FACTION_WORDS}\b", name):
        return "Faction"
    # Judge by the head noun: "Customs Seal of Greywater" -> "Seal", "Crown Envoy" -> "Envoy"
    words = re.sub(r"\s+of\s+.*$", "", name).split()
    head = words[-1] if words else name
    if re.fullmatch(PLACE_WORDS, head):
        return "Location"
    if re.fullmatch(ITEM_WORDS, head):
        return "Item"
    if re.fullmatch(MONSTER_WORDS, head):
        return "Monster"
    return "Character"


def mock_extract(chunk: str, resolver: EntityResolver, linker=None) -> ExtractionResult:
    nodes: dict[str, ExtractedNode] = {}
    edges: list[ExtractedEdge] = []

    def ensure(surface: str) -> str | None:
        surface = surface.strip(" .,;:'\"")
        if not surface or surface in STOP:
            return None
        hit = resolver.resolve(surface)
        if hit:
            return resolver.names.get(hit, surface)
        if surface not in nodes:
            nodes[surface] = ExtractedNode(name=surface, type=guess_type(surface))  # type: ignore[arg-type]
        return surface

    for sentence in re.split(r"(?<=[.!?])\s+|\n+", chunk):
        for pattern, kind, extra in PATTERNS:
            for m in re.finditer(pattern, sentence):
                a, b = ensure(m.group(1)), ensure(m.group(2))
                if a and b and a != b:
                    edges.append(ExtractedEdge(kind=kind, source=a, target=b, **extra))  # type: ignore[arg-type]
    if linker is not None:  # the campaign's own catalogue: creatures and treasures by name, peoples by "X, a Mirefolk"
        for name, node_type in linker.mentions(chunk):
            hit = resolver.resolve(name)
            canonical = resolver.names.get(hit, name) if hit else name
            known = nodes.get(canonical)  # a pattern may have guessed it was a person: the catalogue knows better
            nodes[canonical] = (known.model_copy(update={"type": node_type}) if known
                                else ExtractedNode(name=canonical, type=node_type))  # type: ignore[arg-type]
        for person, species in linker.peoples(chunk):
            who = ensure(person)
            if who:
                node = nodes.get(who) or ExtractedNode(name=who, type="Character")
                nodes[who] = node.model_copy(update={"species": species})
    return ExtractionResult(nodes=list(nodes.values()), edges=edges)


def extract(chunk: str, resolver: EntityResolver, linker=None, note: dict | None = None,
            subject: str | None = None) -> ExtractionResult:
    """Extract a chunk. ``linker`` (an ``ingestion.catalogue_link.CatalogueLinker``) adds the campaign's own
    catalogue: hints for the model, or name and people scans in mock mode. ``note`` tells the model what the whole
    note is (``{"about": name, "type": ..., "kind": "lore" | "session notes" | "character sheet"}``) and ``subject`` is
    that entity's id, if it is known."""
    if get_settings().mock_llm:
        return mock_extract(chunk, resolver, linker)  # works from the text alone, so nothing to ground
    hints = linker.hints(chunk) if linker is not None else None
    names = relevant_names(chunk, resolver)
    if subject and resolver.names.get(subject) and resolver.names[subject] not in names:
        names.insert(0, resolver.names[subject])
    known = [{"name": n, "type": resolver.types.get(resolver.resolve(n) or "", "")} for n in names]
    out = llm_extract(chunk, known, hints, note) if (hints or note) else llm_extract(chunk, known)
    return ground(out, chunk, resolver, subject)
