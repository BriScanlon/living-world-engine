"""Street names in the town's own tongue: the main streets and the roads out of the gates, named the way the culture
the region is modelled on names them.

The style comes from the DM's lore (a realm "based on Rome" names its streets in Latin), else the plan's style
(:attr:`Spec.style` "roman": Latin). A road leaving a gate is named after the town it leads to, as Roman roads were
(Via Ostiensis, to Ostia; London Road; Rue de Paris), else after its direction; the great avenues, the street inside
the walls and the street to the harbour have their own names in each style.
"""
from __future__ import annotations

import math
import re
from typing import Any

STYLES: dict[str, dict[str, Any]] = {
    "latin": {
        "toward": lambda t: f"Via {_latin_adj(t)}",
        "dirs": ["Via Orientalis", "Via Septentrionalis", "Via Occidentalis", "Via Australis"],
        "avenues": ["Decumanus Maximus", "Cardo Maximus"], "ring": "Vicus Murorum", "harbour": "Via Portuensis",
        "main": ["Via Sacra", "Via Lata", "Vicus Longus", "Clivus Publicus", "Vicus Tuscus", "Argiletum"],
    },
    "greek": {
        "toward": lambda t: f"Odos {_title(t)}",
        "dirs": ["Eastern Way", "Northern Way", "Western Way", "Southern Way"],
        "avenues": ["Plateia Megale", "Canopic Way"], "ring": "Odos Teichous", "harbour": "Odos Limenos",
        "main": ["Odos Hiera", "Panathenaic Way", "Odos Agoras", "Stoa Street"],
    },
    "english": {
        "toward": lambda t: f"{_title(t)} Road",
        "dirs": ["East Road", "North Road", "West Road", "South Road"],
        "avenues": ["High Street", "Broad Street"], "ring": "Wall Street", "harbour": "Harbour Street",
        "main": ["Market Street", "Church Lane", "Cheapside", "Fore Street", "King Street", "Bridge Street"],
    },
    "french": {
        "toward": lambda t: f"Rue de {_title(t)}",
        "dirs": ["Rue de l'Est", "Rue du Nord", "Rue de l'Ouest", "Rue du Midi"],
        "avenues": ["Grande Rue", "Rue Royale"], "ring": "Rue des Remparts", "harbour": "Rue du Port",
        "main": ["Rue du Marché", "Rue de l'Église", "Rue des Halles", "Rue Saint-Jacques"],
    },
    "german": {
        "toward": lambda t: f"{_title(t).replace(' ', '')}er Straße",
        "dirs": ["Oststraße", "Nordstraße", "Weststraße", "Südstraße"],
        "avenues": ["Hauptstraße", "Breite Straße"], "ring": "Wallstraße", "harbour": "Hafenstraße",
        "main": ["Marktstraße", "Kirchgasse", "Lange Gasse", "Herrengasse"],
    },
    "norse": {
        "toward": lambda t: f"{_title(t).replace(' ', '')}vegen",
        "dirs": ["Østgata", "Nordgata", "Vestgata", "Sørgata"],
        "avenues": ["Storgata", "Kongensgate"], "ring": "Vollgata", "harbour": "Strandgata",
        "main": ["Torggata", "Kirkegata", "Langgata", "Smedgata"],
    },
    "arabic": {
        "toward": lambda t: f"Darb {_title(t)}",
        "dirs": ["Darb al-Sharq", "Darb al-Shamal", "Darb al-Gharb", "Darb al-Janub"],
        "avenues": ["Shari' al-Azam", "Qasaba"], "ring": "Darb al-Sur", "harbour": "Darb al-Mina",
        "main": ["Suq al-Kabir", "Darb al-Jami'", "Suq al-Attarin", "Darb al-Saghir"],
    },
}
LORE_STYLES = [  # first match wins; the words are what a DM writes about a setting
    ("latin", r"\b(rome|roman|romans|latin|caesar|augustus|legions?|legate|senate|patrician|praetor|imperial rome)\b"),
    ("greek", r"\b(greek|greece|hellen\w*|athen\w*|sparta\w*|byzant\w*|polis|agora|archon)\b"),
    ("arabic", r"\b(arab\w*|persia\w*|sultan\w*|caliph\w*|emir\w*|bazaar|souk|vizier)\b"),
    ("norse", r"\b(norse|viking\w*|nordic|scandinav\w*|jarl\w*|skald)\b"),
    ("french", r"\b(french|france|frankish|gaul\w*|paris)\b"),
    ("german", r"\b(german\w*|teuton\w*|prussia\w*|hanseatic)\b"),
    ("english", r"\b(english|england|london|anglo\w*|saxon\w*|tudor|british)\b"),
]


def style_for(lore: str, plan_style: str = "roman") -> str:
    for style, pat in LORE_STYLES:
        if re.search(pat, lore or "", re.I):
            return style
    return "latin" if plan_style == "roman" else "english"


def _title(name: str) -> str:
    return re.sub(r"\s+(City|Town|Village)$", "", name.strip(), flags=re.I) or name


def _latin_adj(name: str) -> str:
    """A town's name as a Latin road adjective: Ostia -> Ostiensis, Athgal -> Athgalensis, Azure City -> Azurensis."""
    stem = re.sub(r"[^A-Za-z]", "", _title(name).split()[0]) or "Urb"
    stem = re.sub(r"(a|e|o|um|us|is|y)$", "", stem, flags=re.I) or stem
    return stem[0].upper() + stem[1:].lower() + "ensis"


class Namer:
    """Names for one town's streets, none used twice."""

    def __init__(self, style: str, towns: list[tuple[float, float, str]], rng):
        self.s = STYLES.get(style, STYLES["latin"])
        self.towns = towns  # (bearing in radians, metres away, name) of the towns round about
        self.rng = rng
        self.used: set[str] = set()

    def _take(self, name: str) -> str | None:
        if name in self.used:
            return None
        self.used.add(name)
        return name

    def toward(self, bearing: float) -> str:
        """The road out of a gate: after the nearest town that way, else its direction, else any free name."""
        near = [(dist / max(0.2, math.cos(math.remainder(b - bearing, 2 * math.pi))), name) for b, dist, name in self.towns
                if abs(math.remainder(b - bearing, 2 * math.pi)) < math.radians(35)]
        for _, town in sorted(near):
            got = self._take(self.s["toward"](town))
            if got:
                return got
        quarter = int(((bearing % (2 * math.pi)) + math.pi / 4) // (math.pi / 2)) % 4  # east, north, west, south
        return self._take(self.s["dirs"][quarter]) or self.other()

    def avenue(self, i: int) -> str:
        return self._take(self.s["avenues"][i % 2]) or self.other()

    def ring(self) -> str:
        return self._take(self.s["ring"]) or self.other()

    def harbour(self) -> str:
        return self._take(self.s["harbour"]) or self.other()

    def other(self) -> str:
        free = [n for n in self.s["main"] if n not in self.used]
        if free:
            return self._take(free[int(self.rng.integers(len(free)))])
        n = len(self.used)
        return self._take(f"{self.s['main'][0]} {n}") or f"{self.s['main'][0]} {n + 1}"
