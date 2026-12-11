"""Lightweight entity resolution: alias table + fuzzy matching.

"The Baron", "Lord Vane" and "Baron Vane" all resolve to ``Character/lord-aldric-vane``:
1. exact (case-insensitive) hit in the alias table (node names, ``aliases`` fields and
   ``Alias`` documents);
2. the same after stripping honorifics / articles ("Lord", "Captain", "the" ...);
3. the same after stripping a realm's prefix ("Kingdom of Varn" -> "Varn");
4. rapidfuzz token-sort ratio over all surface forms, above a threshold;
5. with ``near`` (the entities the same note mentions): a short name or bare title that only one of them fits
   ("the Bridge" -> Millford Bridge, "the Captain" -> Captain Hollis Brand); and a first name only one
   character in the world has ("Tamsin" -> Tamsin Reed).
Entities that have ended (removed by the DM, dead, destroyed) still resolve, so a note can't make them again;
``is_ended`` tells the caller not to link to them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from rapidfuzz import fuzz, process

HONORIFICS = {
    "the", "lord", "lady", "sir", "dame", "baron", "baroness", "captain", "capt", "brother",
    "sister", "father", "mother", "master", "mistress", "old", "king", "queen", "prince",
    "princess", "duke", "duchess", "count", "countess", "guildmistress", "guildmaster", "high",
}
RESOLVABLE = ("Character", "Faction", "Location", "Item", "Monster")
REALMS = re.compile(r"^(?:the\s+)?(?:kingdom|empire|duchy|grand duchy|county|barony|principality|realm|republic|"
                    r"city|town|village|free city|city-state|province|march|shire|isle|island|land)s?\s+of\s+", re.I)
# a name made only of these is a role or a plain noun, not someone or somewhere: "the Captain", "Wood Elf Assassin"
ROLE_WORDS = {
    "guard", "guards", "militia", "soldier", "soldiers", "watchman", "watchmen", "merchant", "merchants", "priest",
    "priestess", "assassin", "assassins", "thief", "thieves", "bandit", "bandits", "slaver", "slavers", "sailor",
    "sailors", "smuggler", "smugglers", "noble", "nobles", "officer", "sergeant", "commander", "general", "knight",
    "knights", "tollmaster", "innkeeper", "barkeep", "bartender", "blacksmith", "smith", "farmer", "farmers",
    "villager", "villagers", "townsfolk", "locals", "stranger", "strangers", "traveller", "travellers", "traveler",
    "mercenary", "mercenaries", "cultist", "cultists", "envoy", "emissary", "messenger", "scout", "scouts", "spy",
    "spies", "agent", "agents", "leader", "boss", "chief", "crew", "group", "gang",
    "band", "party", "company", "army", "patrol", "men", "man", "woman", "women", "folk", "people", "child",
    "children", "wood", "dark", "elf", "elves", "dwarf", "dwarves", "human", "humans", "halfling", "gnome",
    "orc", "orcs", "goblin", "goblins", "half-elf", "half-orc", "tiefling", "dragonborn", "aasimar", "bridge",
    "gate", "gatehouse", "tower", "inn", "tavern", "road", "river", "town", "city", "village", "market", "docks",
    "temple", "castle", "keep", "camp", "a", "an", "young", "western", "eastern", "northern", "southern",
    # offices and posts: "the Harbourmaster", "the Steward", "Warden of the Docks"
    "treasurer", "scholar", "librarian", "scribe", "steward", "chancellor", "minister", "advisor", "adviser",
    "chamberlain", "marshal", "magistrate", "judge", "herald", "harbourmaster", "warden", "court", "royal", "of",
    "heir", "prince", "princess", "queen", "king",
}


def strip_honorifics(s: str) -> str:
    words = [w for w in re.split(r"\s+", s.strip()) if w]
    while len(words) > 1 and words[0].lower().strip(".,") in HONORIFICS:
        words = words[1:]
    return " ".join(words)


def norm(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]+", "", s.lower()).split())


def strip_realm(s: str) -> str:
    return REALMS.sub("", s.strip())


def is_generic(name: str) -> bool:
    """A role or a plain noun, not a name: every word is a title, role, people or common place word."""
    words = [w.strip(".,'\"") for w in re.split(r"\s+", name.lower()) if w.strip(".,'\"")]
    return bool(words) and all(w in HONORIFICS or w in ROLE_WORDS for w in words)


@dataclass
class Mention:
    doc_id: str
    surface: str
    start: int
    end: int


class EntityResolver:
    def __init__(self, docs: Iterable[dict], threshold: int = 86) -> None:
        self.threshold = threshold
        self.surfaces: dict[str, str] = {}   # normalized surface -> doc id
        self.types: dict[str, str] = {}
        self.names: dict[str, str] = {}
        self.ended: set[str] = set()
        aliases = []
        for d in docs:
            if d["@type"] in RESOLVABLE:
                if d.get("in_world_end") is not None:
                    self.ended.add(d["@id"])
                self.types[d["@id"]] = d["@type"]
                self.names[d["@id"]] = d.get("name", d["@id"])
                for s in [d.get("name", ""), *d.get("aliases", [])]:
                    self._add(s, d["@id"])
            elif d["@type"] == "Alias":
                aliases.append(d)
        for a in aliases:
            self._add(a["surface"], a["canonical"])

    def _add(self, surface: str, doc_id: str) -> None:
        if not surface:
            return
        self.surfaces.setdefault(norm(surface), doc_id)
        for short in (norm(strip_honorifics(surface)), norm(strip_realm(surface))):
            if short and len(short) > 2 and not is_generic(short):
                self.surfaces.setdefault(short, doc_id)

    def add_entity(self, doc_id: str, name: str, doc_type: str, aliases: Iterable[str] = ()) -> None:
        self.types[doc_id] = doc_type
        self.names[doc_id] = name
        for s in [name, *aliases]:
            self._add(s, doc_id)

    # ------------------------------------------------------------------ resolve
    def is_ended(self, doc_id: str | None) -> bool:
        return doc_id in self.ended

    def resolve(self, surface: str, doc_type: str | None = None, near: Iterable[str] = ()) -> str | None:
        for key in (norm(surface), norm(strip_honorifics(surface)), norm(strip_realm(surface))):
            hit = self.surfaces.get(key)
            if hit and (doc_type is None or self.types.get(hit) == doc_type):
                return hit
        hit = self._short_form(surface, [i for i in near if i in self.names], doc_type)
        if hit:
            return hit
        if is_generic(surface):
            return None  # "the Captain" is nobody in particular unless the note names one
        choices = {k: v for k, v in self.surfaces.items()
                   if doc_type is None or self.types.get(v) == doc_type}
        if not choices:
            return None
        best = process.extractOne(norm(strip_honorifics(surface)), list(choices), scorer=fuzz.token_sort_ratio)
        if best and best[1] >= self.threshold:
            return choices[best[0]]
        return self._first_name(surface, doc_type)

    def _forms(self, doc_id: str) -> list[list[str]]:
        return [s.split() for s, i in self.surfaces.items() if i == doc_id]

    def _short_form(self, surface: str, near: list[str], doc_type: str | None) -> str | None:
        """A bare title or the last (or first) words of a name that only one of the note's entities fits:
        "the Bridge", "the Captain", "the Gatehouse"."""
        words = norm(re.sub(r"^(the|a|an)\s+", "", surface.strip(), flags=re.I)).split()
        if not words or len(words) > 3:
            return None
        fits = {i for i in near if (doc_type is None or self.types.get(i) == doc_type)
                and any(len(f) > len(words) and (f[-len(words):] == words or f[:len(words)] == words)
                        for f in self._forms(i))}
        return fits.pop() if len(fits) == 1 else None

    def _first_name(self, surface: str, doc_type: str | None) -> str | None:
        """"Tamsin" -> the one character whose name starts with Tamsin (never when two do)."""
        if doc_type not in (None, "Character"):
            return None
        word = norm(strip_honorifics(surface))
        if " " in word or len(word) < 4 or word in ROLE_WORDS:
            return None
        fits = {i for i, t in self.types.items() if t == "Character" and i not in self.ended
                and norm(self.names[i]).split()[:1] == [word]}
        return fits.pop() if len(fits) == 1 else None

    def find_mentions(self, text: str) -> list[Mention]:
        """Longest-first, non-overlapping mentions of known surface forms in free text."""
        lowered = text.lower()
        taken: list[tuple[int, int]] = []
        out: list[Mention] = []
        for surface in sorted(self.surfaces, key=len, reverse=True):
            if len(surface) < 3:
                continue
            for m in re.finditer(rf"(?<![a-z0-9]){re.escape(surface)}(?![a-z0-9])", lowered):
                s, e = m.span()
                if any(s < te and e > ts for ts, te in taken):
                    continue
                taken.append((s, e))
                out.append(Mention(self.surfaces[surface], text[s:e], s, e))
        return sorted(out, key=lambda m: m.start)
