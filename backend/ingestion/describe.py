"""Descriptions from the sources: each named thing's description rewritten from every passage of the DM's notes or
books that mentions it.

Ingestion read a source a chunk at a time and kept the first one-line description it got for a thing, so a world
built from a book knew far less than the book says. ``describe`` gathers, per person, faction, place, thing or
creature, the paragraphs of the sources naming it (its name or an alias, whole words), asks the model for a fuller
description from those alone (kind ``prose``; mock twin ``llm.mock.describe``: the passages' sentences naming it),
and saves them in ``[dm] Descriptions from sources`` commits of ``BATCH`` things each, so a cut-off run keeps what
it wrote and a rerun with ``skip_longer`` goes on where it stopped.
"""
from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable

from pydantic import BaseModel, Field

log = logging.getLogger("lwe")

TYPES = ("Character", "Faction", "Location", "Province", "Item", "Monster")
PASSAGES_MAX = 9000  # characters of passages a call reads (~2.5K tokens), the most telling first
PASSAGE_MAX = 2500  # a paragraph longer than this is cut round the mention
MIN_NAME = 3  # shorter names and aliases match too much
BATCH = 40  # things per commit
SKIP_LONGER = 600  # with skip_longer: descriptions this long are taken as done


class Description(BaseModel):
    text: str = Field(description="The description: one to four short paragraphs of plain prose")


SYSTEM = """You write the description of ONE thing (a person, group, place, object or kind of creature) in a
tabletop RPG campaign's notes, for the Dungeon Master. Use only what PASSAGES and NOW say; never invent. Say what it
is, then what it looks like, its history, character or nature, who and what is there or tied to it, and what it
wants or is known for, in one to four short paragraphs of plain prose, present tense for what is still true. Drop
game statistics (bonuses such as +2, levels, hit points, armour class), page references and rules: name a
magic item without its bonus. Where PASSAGES disagree, prefer the later or more specific one. If they
say little, write little. NOW is its description so far: keep its facts unless PASSAGES contradict them."""


def paragraphs(text: str) -> list[str]:
    """A source's paragraphs: blank-line separated, Markdown headings kept with the text under them."""
    out, head = [], ""
    for block in re.split(r"\n\s*\n", text):
        b = block.strip()
        if not b:
            continue
        if b.startswith("#") and "\n" not in b:
            head = b.lstrip("# ").strip()
            continue
        out.append(f"[{head}] {b}" if head else b)
    return out


def _pattern(names: Iterable[str]) -> re.Pattern | None:
    names = sorted({n.strip() for n in names if n and len(n.strip()) >= MIN_NAME}, key=len, reverse=True)
    if not names:
        return None
    return re.compile(r"(?<![\w'])(?:" + "|".join(re.escape(n) for n in names) + r")(?![\w])")


def passages(paras: list[str], names: Iterable[str], limit: int = PASSAGES_MAX) -> list[str]:
    """The paragraphs naming any of ``names`` (case as written: names are proper nouns), most mentions first, then
    in reading order, up to ``limit`` characters; a long one is cut round its first mention."""
    pat = _pattern(names)
    if not pat:
        return []
    hits = []
    for i, p in enumerate(paras):
        found = list(pat.finditer(p))
        if found:
            if len(p) > PASSAGE_MAX:
                at = max(0, found[0].start() - PASSAGE_MAX // 3)
                p = ("…" if at else "") + p[at:at + PASSAGE_MAX] + "…"
            hits.append((-len(found), i, p))
    chosen, size = [], 0
    for _, i, p in sorted(hits):
        if size + len(p) > limit:
            continue
        chosen.append((i, p))
        size += len(p)
    return [p for _, p in sorted(chosen)]


def read_sources(paths: Iterable[str | Path]) -> list[str]:
    """Every paragraph of the given Markdown/text files (folders: their ``*.md`` and ``*.txt``, sorted)."""
    files: list[Path] = []
    for p in map(Path, paths):
        files += sorted([*p.glob("*.md"), *p.glob("*.txt")]) if p.is_dir() else [p]
    out: list[str] = []
    for f in files:
        out += paragraphs(f.read_text(encoding="utf-8", errors="replace"))
    return out


def user_prompt(doc: dict[str, Any], found: list[str]) -> str:
    import json
    kind = doc.get("location_type") or doc.get("role") or doc["@type"]
    return json.dumps({"name": doc.get("name"), "kind": kind, "also_called": doc.get("aliases") or [],
                       "NOW": doc.get("description") or "", "PASSAGES": found}, ensure_ascii=False)


def default_resolve() -> Callable[[str, str], Description]:
    from config import get_settings
    if get_settings().mock_llm:
        from llm import mock
        return lambda system, user: mock.describe(user)
    from llm.client import get_llm
    return lambda system, user: get_llm().structured(system, user, Description, temperature=0.3, kind="prose")


def plan(w, paras: list[str], *, ids: Iterable[str] | None = None, skip_longer: int | None = None,
         types: Iterable[str] = TYPES) -> list[tuple[dict[str, Any], list[str]]]:
    """(doc as saved, its passages) for each thing the sources mention, the most mentioned first."""
    wanted = set(ids) if ids else None
    out = []
    for d in w.of_type(*types):
        if wanted is not None and d["@id"] not in wanted:
            continue
        if skip_longer and len(d.get("description") or "") >= skip_longer:
            continue
        found = passages(paras, [d.get("name") or "", *(d.get("aliases") or [])])
        if found:
            out.append((w.saved(d["@id"]) or d, found))
    out.sort(key=lambda x: -sum(map(len, x[1])))
    return out


def usable(text: str | None, doc: dict[str, Any]) -> str | None:
    text = (text or "").strip()
    if len(text) < 40 or len(text) < len((doc.get("description") or "").strip()) // 2:
        return None  # a reply much shorter than what's there lost facts
    return text


def describe(store, paras: list[str], *, branch: str = "main", ids: Iterable[str] | None = None,
             skip_longer: int | None = None, limit: int | None = None, dry_run: bool = False,
             resolve: Callable[[str, str], Description] | None = None, workers: int | None = None,
             progress: Callable[[int, int, str], None] | None = None) -> dict[str, Any]:
    """Rewrite descriptions from ``paras`` (``read_sources``); see the module doc. Returns counts and, with
    ``dry_run``, the new texts by id instead of saving them."""
    from graph.world import WorldView
    w = WorldView(store.all_documents(branch), None)
    todo = plan(w, paras, ids=ids, skip_longer=skip_longer)[:limit or None]
    resolve = resolve or default_resolve()
    if workers is None:
        from llm import pool
        workers = pool.parallelism("prose")
    stats: dict[str, Any] = {"things": len(todo), "written": 0, "kept": 0, "failed": 0, "commits": 0}
    texts: dict[str, str] = {}

    def one(item: tuple[dict[str, Any], list[str]]) -> tuple[str, str | None, bool]:
        doc, found = item
        try:
            return doc["@id"], usable(resolve(SYSTEM, user_prompt(doc, found)).text, doc), False
        except Exception:  # noqa: BLE001 - one thing failing keeps its old description
            log.warning("Couldn't describe %s", doc["@id"], exc_info=True)
            return doc["@id"], None, True

    pending: list[dict[str, Any]] = []
    by_id = {d["@id"]: d for d, _ in todo}

    def flush() -> None:
        if pending and not dry_run:
            store.upsert(list(pending), branch, f"[dm] Descriptions from sources: {len(pending)} things")
            stats["commits"] += 1
        pending.clear()

    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        for n, (i, text, failed) in enumerate(ex.map(one, todo), 1):
            stats["failed"] += failed
            if text and text != (by_id[i].get("description") or ""):
                texts[i] = text
                stats["written"] += 1
                pending.append({**by_id[i], "description": text})
            else:
                stats["kept"] += not failed
            if len(pending) >= BATCH:
                flush()
            if progress:
                progress(n, len(todo), by_id[i].get("name") or i)
    flush()
    if dry_run:
        stats["texts"] = texts
    return stats
