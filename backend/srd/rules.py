"""The SRD 5.2.1 rules as searchable sections, kept in their own database (``RULES_DB``).

``backend/srd/rules/*.md`` (made from the official PDF by ``scripts/build_srd_rules.py``) are split at every heading
into ``RuleSection`` docs. ``ensure()`` runs at start-up (``main._bootstrap``): it makes the database if missing and
reloads the sections when the files' hash differs from the ``RuleBook``'s, in one ``[setup]`` commit, so every setup
holds the rules and an update to the files reaches it on the next start. ``search(q)`` ranks sections for Ask
(``assistant/ask.py``): BM25 over words cut to rough stems, title words count more and a title that is the question
counts most. Reads go through ``all_documents`` (kept by commit), and the index is kept per commit too.

The System Reference Document 5.2.1 is © Wizards of the Coast LLC, licensed CC-BY-4.0.
"""
from __future__ import annotations

import hashlib
import logging
import math
import re
import threading
from collections import Counter
from pathlib import Path
from typing import Any

from config import Settings, get_settings
from graph.schema import doc_id, stable_uid

log = logging.getLogger(__name__)

RULES_DIR = Path(__file__).parent / "rules"
BOOK = "srd-5.2.1"
BOOK_NAME = "System Reference Document 5.2.1"
LICENCE = ("Material from the System Reference Document 5.2.1 (SRD 5.2.1) by Wizards of the Coast LLC, "
           "https://www.dndbeyond.com/srd, licensed CC-BY-4.0: https://creativecommons.org/licenses/by/4.0/legalcode")
SEP = " > "
STOP = {"a", "an", "the", "of", "for", "to", "in", "on", "at", "about", "and", "or", "is", "are", "be", "do", "does",
        "did", "how", "what", "when", "can", "i", "you", "it", "my", "rule", "rules", "work", "works", "with", "by",
        "if", "that", "this", "as", "from", "into", "s"}
TITLE_WEIGHT = 3.0  # a word in the title counts as this many in the text
EXACT = 8.0  # the question is the title (less stop words)
K1, B = 1.2, 0.75

_HEAD = re.compile(r"^(#{1,6}) (.+)$")
_INDEX: dict[tuple[str, str], "Index"] = {}
_LOCK = threading.Lock()
_READY: set[str] = set()


def stem(word: str) -> str:
    """A rough stem, enough for grapple/grappled/grappling or cover/covers."""
    w = word.lower().strip("'’")
    for suffix in ("ing", "ed", "es", "s", "e"):
        if w.endswith(suffix) and len(w) - len(suffix) >= 4:
            return w[: -len(suffix)]
    return w


def words(text: str) -> list[str]:
    return [stem(w) for w in re.findall(r"[A-Za-z][A-Za-z'’]*", text) if w.lower() not in STOP]


# ---------------------------------------------------------------------------------------------------- the files
def files(folder: Path = RULES_DIR) -> list[Path]:
    return sorted(p for p in folder.glob("*.md") if p.name[:2].isdigit())


def book_hash(folder: Path = RULES_DIR) -> str:
    h = hashlib.sha1()
    for p in files(folder):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest()


def sections(folder: Path = RULES_DIR) -> list[dict[str, Any]]:
    """Every heading with the text under it (up to the next heading of any depth), as RuleSection docs. A heading
    with nothing under it (a chapter's title, "Black Dragons") is kept only in the trails of those below it."""
    out: list[dict[str, Any]] = []
    seen: Counter[str] = Counter()
    for path in files(folder):
        trail: list[str] = []
        level = 0
        body: list[str] = []

        def close() -> None:
            text = "\n".join(body).strip()
            if trail and text:
                key = SEP.join(trail)
                seen[key] += 1
                uid = stable_uid("rule", BOOK, key, seen[key])
                out.append({"@type": "RuleSection", "@id": doc_id("RuleSection", uid), "uid": uid, "book": BOOK,
                            "title": trail[-1], "chapter": trail[0], "trail": key, "level": level,
                            "order": len(out), "text": text})

        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("<!--"):
                continue
            if m := _HEAD.match(line):
                close()
                body = []
                level = len(m.group(1))
                trail = trail[: level - 1] + [""] * max(0, level - 1 - len(trail)) + [m.group(2).strip()]
                trail = [t for t in trail if t] if "" in trail else trail
            else:
                body.append(line)
        close()
    return out


# ---------------------------------------------------------------------------------------------------- the database
class NotLoaded(Exception):
    """The rules database isn't there (yet): start-up makes it."""


def store(settings: Settings | None = None, create: bool = True):
    """The rules database (made with the schema on first use; its description keeps it off the campaign list).
    ``create=False`` (searching) raises NotLoaded instead of making it."""
    from graph.store import GraphStore
    s = settings or get_settings()
    st = GraphStore(s, s.rules_db)
    if st.db not in _READY:
        if not st.db_exists():
            if not create:
                raise NotLoaded(st.db)
            st._root().create_database(st.db, team=st.team, label="SRD rules",
                                       description="Living World Engine rules library (SRD 5.2.1)")
        st.apply_schema()
        _READY.add(st.db)
    return st


def ensure(settings: Settings | None = None, folder: Path = RULES_DIR) -> dict[str, Any]:
    """Load the rules into the rules database unless it already holds these files. Returns what it did."""
    if not files(folder):
        return {"loaded": False, "reason": "no rules files"}
    st = store(settings)
    want = book_hash(folder)
    book_id = doc_id("RuleBook", BOOK)
    have = st.get(book_id)
    if have and have.get("hash") == want:
        return {"loaded": False, "sections": int(have.get("sections") or 0)}
    docs = sections(folder)
    keep = {d["@id"] for d in docs}
    stale = [d["@id"] for d in st.all_documents("main", doc_type="RuleSection") if d["@id"] not in keep]
    book = {"@type": "RuleBook", "@id": book_id, "uid": BOOK, "name": BOOK_NAME, "hash": want,
            "sections": len(docs), "licence": LICENCE}
    st.upsert(docs + [book], "main", f"[setup] {BOOK_NAME}: {len(docs)} rules sections")
    if stale:
        st.delete(stale, "main", f"[setup] {BOOK_NAME}: {len(stale)} old sections gone")
    log.info("Loaded %s rules sections into %s", len(docs), st.db)
    return {"loaded": True, "sections": len(docs), "removed": len(stale)}


def ensure_in_background(settings: Settings | None = None) -> threading.Thread:
    """Start-up: load the rules without holding the server up (they don't touch any world)."""
    def run() -> None:
        try:
            ensure(settings)
        except Exception:  # noqa: BLE001 - Ask still works without the rules
            log.warning("Couldn't load the SRD rules", exc_info=True)
    t = threading.Thread(target=run, name="srd-rules", daemon=True)
    t.start()
    return t


# ---------------------------------------------------------------------------------------------------- search
class Index:
    """BM25 over sections (title words weigh TITLE_WEIGHT)."""

    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self.docs = sorted(docs, key=lambda d: d.get("order", 0))
        self.tf: list[Counter[str]] = []
        self.titles: list[str] = []
        self.df: Counter[str] = Counter()
        for d in self.docs:
            tf = Counter(words(d.get("text", "")))
            for w in words(d["title"]):
                tf[w] += TITLE_WEIGHT
            self.tf.append(tf)
            self.titles.append(" ".join(words(d["title"])))
            self.df.update(tf.keys())
        self.avg = sum(sum(t.values()) for t in self.tf) / max(1, len(self.tf))

    def search(self, q: str, limit: int = 5) -> list[tuple[float, dict[str, Any]]]:
        terms = list(dict.fromkeys(words(q)))
        if not terms:
            return []
        n = len(self.docs)
        whole = " ".join(words(q))
        scored = []
        for i, tf in enumerate(self.tf):
            length = sum(tf.values())
            s = 0.0
            for t in terms:
                f = tf.get(t)
                if f:
                    idf = math.log(1 + (n - self.df[t] + 0.5) / (self.df[t] + 0.5))
                    s += idf * f * (K1 + 1) / (f + K1 * (1 - B + B * length / self.avg))
            if s and self.titles[i] == whole:
                s += EXACT * len(terms)
            if s:
                scored.append((s, i))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [(round(s, 3), self.docs[i]) for s, i in scored[:limit]]


def index(settings: Settings | None = None) -> Index:
    st = store(settings, create=False)
    head = st.head("main") or ""
    key = (st.db, head)
    with _LOCK:
        if key in _INDEX:
            return _INDEX[key]
    built = Index(st.all_documents("main", doc_type="RuleSection"))
    with _LOCK:
        _INDEX.clear()
        _INDEX[key] = built
    return built


def search(q: str, limit: int = 5, settings: Settings | None = None) -> list[dict[str, Any]]:
    """The best sections for ``q``, each with its ``score``; [] if the rules aren't loaded or can't be read."""
    try:
        found = index(settings).search(q, limit)
    except NotLoaded:
        return []
    except Exception:  # noqa: BLE001 - the rules can't be read: no rules answers
        log.warning("Couldn't search the rules", exc_info=True)
        return []
    return [{**d, "score": s} for s, d in found]
