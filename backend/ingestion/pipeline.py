"""Ingestion orchestration: raw files -> Markdown -> (frontmatter + wikilinks + extraction) -> graph.

Every source file becomes one TerminusDB commit on the target branch, so a bad import can be
inspected with the diff view and simply discarded by ingesting into a scratch branch first (or previewed with
``dry_run``: everything is worked out, nothing written).

Notes add to the world, they never take back the DM's edits: an entity or edge the DM ended stays ended (it is not
linked to or written again), and lore keeps the relationships and owners already there (session notes may change
them). Events in a note are kept, dated by the ingest's day (less ``days_ago`` when the note says so); lore may be
given a day before 0 for the recent past.
"""
from __future__ import annotations

import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import auth
from graph import builders as b
from graph.schema import slugify
from graph.store import GraphStore, get_store
from graph.world import WorldView
from ingestion import audio, documents
from ingestion.catalogue_link import CatalogueLinker
from ingestion.extract import ExtractedEdge, ExtractedEvent, extract, guess_type, is_sheet, tidy_text
from ingestion.markdown import chunk_markdown, parse_markdown, strip_wikilinks
from ingestion.resolution import EntityResolver, is_generic

log = logging.getLogger(__name__)
AGENTISH = ("Character", "Faction")


@dataclass
class Source:
    name: str
    kind: str  # markdown | text | document | audio
    path: str | None = None
    text: str | None = None
    is_session: bool = False


@dataclass
class Job:
    id: str
    branch: str
    status: str = "queued"
    sources: list[str] = field(default_factory=list)
    results: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    dry_run: bool = False
    # a preview's plan, kept to save as reviewed (``commit_reviewed``): per source, the documents it would write; the
    # branch's head when it was read; the campaign it read; and whether it has been saved
    plans: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    base: str | None = None
    read_from: str | None = None  # a preview into a new draft reads canon; saving it makes the draft
    db: str | None = None
    saved: bool = False

    def dump(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if k not in ("plans", "db")}


JOBS: dict[str, Job] = {}



DESCRIPTION_MAX = 6000  # characters: a description past this keeps what it had (agent prompts see a clip anyway)


def _sentences(text: str) -> list[str]:
    return [t.strip() for t in re.split(r"(?<=[.!?])\s+", text.strip()) if t.strip()]


def _key(sentence: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", sentence.lower()).strip()


def add_description(old: str | None, new: str | None) -> str | None:
    """A description with what a later passage adds: its sentences not already there (a new description that only
    repeats the old one changes nothing), appended as a new paragraph, while the whole stays under
    ``DESCRIPTION_MAX``. Before, a later passage's description was dropped whenever one was already saved."""
    old, new = (old or "").strip(), (new or "").strip()
    if not new:
        return old or None
    if not old:
        return new[:DESCRIPTION_MAX]
    have = {_key(t) for t in _sentences(old)}
    if _key(new) in _key(old):
        return old
    extra = [t for t in _sentences(new) if _key(t) not in have and _key(t) not in _key(old)]
    if not extra:
        return old
    out = old + "\n\n" + " ".join(extra)
    return out if len(out) <= DESCRIPTION_MAX else old


class GraphBuilder:
    """Accumulates node/edge upserts with entity resolution against an existing branch."""

    def __init__(self, world: WorldView, day: int, session: str | None) -> None:
        self.w = world
        self.day = day
        self.session = session
        # lore is timeless: valid from day 0, or from its own day when that is before 0 (the recent past)
        self.start = day if session else min(0, day)
        self.resolver = EntityResolver(world.all.values())
        self.near: set[str] = set()  # entities this note mentions: short names and titles resolve among them
        self.pending: dict[str, dict[str, Any]] = {}
        self.created: list[str] = []
        self.merged: list[dict[str, str]] = []
        self.edges = 0
        self.events: list[str] = []
        self.linked = 0  # nodes given catalogue fields (srd_ref, challenge, species...)

    def cur(self, i: str) -> dict[str, Any] | None:
        return self.pending.get(i) or self.w.all.get(i)

    def put(self, d: dict[str, Any]) -> None:
        self.pending[d["@id"]] = d

    def put_new(self, d: dict[str, Any]) -> bool:
        """Write a new edge or event unless the DM already ended that very fact (same id): never revive it."""
        old = self.w.all.get(d["@id"])
        if old is not None and old.get("in_world_end") is not None:
            return False
        self.put(d)
        return True

    def find(self, name: str | None, node_type: str | None = None) -> str | None:
        """An existing (or this note's) live entity by name, title or short name; never makes one."""
        if not name or not name.strip():
            return None
        hit = self.resolver.resolve(name, node_type, self.near) if node_type else None
        hit = hit or self.resolver.resolve(name, None, self.near)
        if not hit or self.resolver.is_ended(hit):
            return None
        return hit

    # ------------------------------------------------------------------ nodes
    def node(self, name: str, node_type: str | None = None, *, aliases: list[str] | None = None,
             description: str | None = None, props: dict[str, Any] | None = None, stub: bool = False,
             fill_only: bool = False, named: bool = False) -> str | None:
        """The entity ``name`` refers to, made if new. ``fill_only`` (what a model read from prose) only fills fields
        the entity lacks; a note's own frontmatter may change them. An entity the DM ended is left alone (None)."""
        name = name.strip()
        if not name:
            return None
        if props and isinstance(props.get("location_type"), str):  # a note's "City" is the code's "city"
            props = {**props, "location_type": props["location_type"].strip().lower() or None}
        hit = (self.resolver.resolve(name, node_type, self.near) if node_type else None) \
            or self.resolver.resolve(name, None, self.near)
        if hit and self.resolver.is_ended(hit):
            return None
        if hit:
            self.near.add(hit)
            d = dict(self.cur(hit) or {})
            if not d:
                return None
            changed = False
            # a nickname, not a title or plain noun: "the Captain" and "the Bridge" only resolve inside a note
            new_aliases = [a for a in [name, *(aliases or [])] if a and a != d.get("name") and a not in d.get("aliases", [])
                           and not is_generic(a)]
            if new_aliases:
                d["aliases"] = sorted(set(d.get("aliases", [])) | set(new_aliases))
                changed = True
                for a in new_aliases:
                    uid = "alias-" + slugify(a)
                    self.put({"@type": "Alias", "@id": f"Alias/{uid}", "uid": uid, "surface": a, "canonical": hit})
                    self.merged.append({"surface": a, "canonical": d.get("name", hit)})
                self.resolver.add_entity(hit, d["name"], d["@type"], new_aliases)
            fuller = add_description(d.get("description"), description)
            if fuller != (d.get("description") or None):
                d["description"] = fuller
                changed = True
            for k, v in (props or {}).items():
                if v is not None and d.get(k) != v and not (fill_only and d.get(k) not in (None, "", [])):
                    d[k] = v
                    changed = True
            if changed:
                self.put(d)
            return hit
        node_type = node_type or guess_type(name)
        if node_type in ("Event", "Goal", "Rumor", "Session"):
            return None  # goals need richer structure than notes give; events go through ``event``
        if not (stub or named) and is_generic(name):
            return None  # "the Captain", "Militia": a role, not someone, unless the note names who
        d = b.entity(node_type, name, start=self.start, session=self.session,
                     aliases=aliases or [], description=description, tags=["stub"] if stub else [], **(props or {}))
        if not self.put_new(d):
            return None
        self.created.append(d["@id"])
        self.near.add(d["@id"])
        self.resolver.add_entity(d["@id"], name, node_type, aliases or [])
        return d["@id"]

    # ------------------------------------------------------------------ edges
    def _exists(self, doc_type: str, pred) -> list[dict[str, Any]]:
        ids = {i for i, d in {**self.w.all, **self.pending}.items() if d["@type"] == doc_type}
        return [d for d in (self.cur(i) for i in ids) if d and d.get("in_world_end") is None and pred(d)]

    def edge(self, kind: str, src: str | None, tgt: str | None, *, priority: float | None = None,
             trust: int | None = None, label: str | None = None, confidence: float | None = None,
             target_text: str | None = None, explicit: bool = False) -> None:
        """``explicit``: the DM's own frontmatter, which may change an owner or relationship as session notes do."""
        if not src or (not tgt and not target_text) or src == tgt:
            return
        stype = src.split("/")[0]
        day, sess = self.start, self.session
        may_change = bool(sess) or explicit
        if kind in ("WANTS", "NEEDS", "FEARS"):
            if stype not in AGENTISH or self._exists(
                    "DesireEdge", lambda d: d["from_id"] == src and d["kind"] == kind and d.get("target_id") == tgt
                    and d.get("target_text") == target_text):
                return
            if not self.put_new(b.desire(src, kind, priority=priority or 0.6, target=tgt, text=target_text,
                                         start=day, session=sess)):
                return
        elif kind in ("CONTROLS", "OWNS") and tgt and stype in AGENTISH and not tgt.startswith("Character/"):
            if self._exists("ControlEdge", lambda d: d["target_id"] == tgt and d["kind"] == kind and d["from_id"] == src):
                return
            old = self._exists("ControlEdge", lambda d: d["target_id"] == tgt and d["kind"] == kind)
            if old and not may_change:
                return  # lore doesn't take a place or thing from whoever holds it now; session notes may
            if not self.put_new(b.control(src, kind, tgt, start=day, session=sess)):
                return
            for o in old:
                self.put(b.end(o, day))
        elif kind == "RELATIONSHIP" and tgt and stype in AGENTISH and tgt.split("/")[0] in AGENTISH:
            old = self._exists("RelationshipEdge", lambda d: d["from_id"] == src and d["to_id"] == tgt)
            t = trust if trust is not None else trust_from(label)
            if old and (not may_change or (old[0]["trust_score"] == t and old[0]["label"] == (label or old[0]["label"]))):
                return  # lore keeps the relationship already there (and the DM's label); session notes may change it
            if not self.put_new(b.relationship(src, tgt, t, label or "acquaintance", start=day, session=sess)):
                return
            for o in old:
                self.put(b.end(o, day))
        elif kind in ("KNOWS", "BELIEVES") and tgt and stype in AGENTISH:
            if self._exists("EpistemicEdge", lambda d: d["agent_id"] == src and d["fact_or_event_id"] == tgt):
                return
            if not self.put_new(b.knows(src, tgt, kind=kind, confidence=confidence or (1.0 if kind == "KNOWS" else 0.6),
                                        start=day, session=sess)):
                return
        elif kind == "MEMBER_OF" and tgt and stype == "Character" and tgt.startswith("Faction/"):
            d = dict(self.cur(src))
            d["faction"] = tgt
            self.put(d)
        elif kind == "LOCATED_IN" and tgt and tgt.startswith("Location/"):
            d = dict(self.cur(src))
            d["parent" if stype == "Location" else "location"] = tgt
            self.put(d)
        else:
            return
        self.edges += 1

    def apply_extracted(self, edges: list[ExtractedEdge], types: dict[str, str] | None = None) -> None:
        """Edges between the nodes just extracted (``types``: their names) or entities already known. A name that is
        neither is not made into a node on a guess: a wanted, needed or feared one is kept as words ("hunger"), anything else is dropped. Without ``types`` (mock mode) every name may make a node."""
        for e in edges:
            if types is None:
                src = self.node(e.source)
                tgt = self.node(e.target) if e.target else None
            else:
                src = self.node(e.source, types[e.source], fill_only=True) if e.source in types else self.find(e.source)
                tgt = (self.node(e.target, types[e.target], fill_only=True) if e.target in types
                       else self.find(e.target)) if e.target else None
            text = e.target_text
            if e.target and not tgt and e.kind in ("WANTS", "NEEDS", "FEARS"):
                text = text or e.target
            self.edge(e.kind, src, tgt, priority=e.priority, trust=e.trust, label=e.label,
                      confidence=e.confidence, target_text=text if not tgt else None)

    def event(self, ev: ExtractedEvent) -> str | None:
        """An event the note tells of, on the ingest's day (less ``days_ago``); its actors and targets know of it."""
        actors = [i for i in (self.find(a) for a in ev.actors) if i]
        targets = [i for i in (self.find(t) for t in ev.targets) if i]
        place = self.find(ev.location, "Location") if ev.location else None
        place = place if place and place.startswith("Location/") else None
        day = self.day - (ev.days_ago or 0)
        d = b.event(ev.name.strip() or ev.summary[:60], ev.summary, day=day, event_type="world", actors=actors,
                    targets=targets, location=place, visibility=ev.visibility, session=self.session)
        if d["@id"] in self.pending or not self.put_new(d):
            return None
        self.events.append(d["@id"])
        for who in dict.fromkeys(actors + targets):
            if who.split("/")[0] in AGENTISH and self.put_new(
                    b.knows(who, d["@id"], kind="KNOWS", confidence=1.0, start=day, session=self.session)):
                self.edges += 1
        return d["@id"]


WARM = re.compile(r"\b(trust|ally|allies|friend|love|admire|loyal|serve|sworn|family|kin|respect|protect)", re.I)
COLD = re.compile(r"\b(rival|enem|hate|despise|loathe|distrust|fear|oppos|feud|betray|resent|threat)", re.I)


def trust_from(label: str | None) -> int:
    """A trust score when the model gave a label but no number: "trusts" 40, "rival" -40, else 0."""
    if label and COLD.search(label):
        return -40
    if label and WARM.search(label):
        return 40
    return 0


def _text_for(src: Source) -> tuple[str, str]:
    if src.text is not None:
        return src.text, "inline"
    assert src.path
    if src.kind == "audio":
        return audio.transcribe(src.path), "faster-whisper"
    return documents.to_markdown(src.path)


def ingest_source(store: GraphStore, src: Source, branch: str, day: int | None,
                  dry_run: bool = False) -> dict[str, Any]:
    """Ingest one source inside the campaign's catalogue layer (SRD + its homebrew), so what the notes mention is
    linked to catalogue entries (``ingestion.catalogue_link``). ``dry_run`` works it all out and writes nothing: the
    result's ``preview`` lists what would be written."""
    from srd import catalogue, homebrew
    with catalogue.homebrew(homebrew.overlay_entries(store)):
        return _ingest_source(store, src, branch, day, dry_run)


def _link(gb: "GraphBuilder", linker: CatalogueLinker, doc_id: str | None, names: list[str],
          species: str | None = None) -> None:
    """Add catalogue fields a node lacks: a Monster's or Item's srd_ref (+ challenge/threat, rarity), a character's
    species (canonical when it is a catalogued people). Never overwrites what the node already has."""
    d = gb.cur(doc_id) if doc_id else None
    if not d:
        return
    extra: dict[str, Any] = {}
    for n in [d.get("name"), *names, *d.get("aliases", [])]:
        extra = linker.props_for(d["@type"], n, d) if n else {}
        if extra:
            break
    if species and d["@type"] == "Character" and not d.get("species"):
        extra["species"] = linker.species(species) or species
    if extra:
        gb.put({**d, **extra})
        gb.linked += 1


def _ingest_source(store: GraphStore, src: Source, branch: str, day: int | None,
                   dry_run: bool = False) -> dict[str, Any]:
    world = WorldView.load(store, branch)
    text, converter = _text_for(src)
    gb, chunks = plan_source(world, src, text, day)
    docs = list(gb.pending.values())
    if docs and not dry_run:
        store.upsert(docs, branch, f"[ingest] {src.name}: +{len(gb.created)} nodes, +{gb.edges} edges"
                                   f"{', +' + str(len(gb.events)) + ' events' if gb.events else ''}"
                                   f"{', ' + str(len(gb.merged)) + ' aliases merged' if gb.merged else ''}")
    out = {"source": src.name, "converter": converter, "chunks": chunks, "documents_written": 0 if dry_run else len(docs),
           "created": [{"id": i, "name": (gb.cur(i) or {}).get("name")} for i in gb.created],
           "events": [{"id": i, "name": (gb.cur(i) or {}).get("name"), "day": (gb.cur(i) or {}).get("in_world_start")}
                      for i in gb.events],
           "aliases_merged": gb.merged, "edges": gb.edges, "catalogue_links": gb.linked, "in_world_day": gb.day}
    if dry_run:
        from ingestion.review import names_of, source_lines
        out["preview"] = [{**describe(gb, d), "lines": source_lines(text, names_of(d, lambda i: gb.cur(i) if i else None))}
                          for d in docs]
        out["_docs"] = docs  # kept on the job (``start_job``), not sent
    return out


def describe(gb: "GraphBuilder", d: dict[str, Any]) -> dict[str, Any]:
    """One document a dry run would write, in words: what it is, and whether it is new or a change."""
    name = lambda i: (gb.cur(i) or {}).get("name", i) if i else None  # noqa: E731
    t = d["@type"]
    if t == "DesireEdge":
        text = f'{name(d["from_id"])} {d["kind"].lower()} {name(d.get("target_id")) or d.get("target_text")}'
    elif t == "ControlEdge":
        text = f'{name(d["from_id"])} {d["kind"].lower()} {name(d["target_id"])}'
    elif t == "RelationshipEdge":
        text = f'{name(d["from_id"])} → {name(d["to_id"])}: {d["label"]} ({d["trust_score"]})'
    elif t == "EpistemicEdge":
        text = f'{name(d["agent_id"])} {d["kind"].lower()} {name(d["fact_or_event_id"])}'
    elif t == "Alias":
        text = f'"{d["surface"]}" = {name(d["canonical"])}'
    elif t == "Event":
        text = f'{d["name"]} (day {d["in_world_start"]}): {d.get("summary", "")}'
    else:
        text = d.get("name", d["@id"])
    old = gb.w.all.get(d["@id"])
    change = "new" if old is None else ("ended" if d.get("in_world_end") is not None and old.get("in_world_end") is None
                                        else "changed")
    from ingestion.review import LIST_REFS, REF_FIELDS
    refs = [d[k] for k in REF_FIELDS if isinstance(d.get(k), str)] + [v for k in LIST_REFS for v in d.get(k) or []]
    out = {"type": t, "id": d["@id"], "text": text, "change": change,
           "needs": sorted({r for r in refs if r in gb.pending and r != d["@id"]})}  # new things it goes with
    if t in ("Character", "Faction", "Location", "Item", "Monster"):
        out["name"] = d.get("name")
        out["detail"] = d.get("role") or d.get("location_type") or d.get("item_type") or None
        if d.get("aliases"):
            out["aliases"] = sorted(d["aliases"])
    return out


def plan_source(world: WorldView, src: Source, text: str, day: int | None) -> tuple["GraphBuilder", int]:
    """Everything one source would write (``GraphBuilder.pending``), without writing it; and how many chunks."""
    linker = CatalogueLinker()
    the_day = day if day is not None else world.today()
    note = parse_markdown(text, src.name) if src.kind in ("markdown", "text") else None
    is_session = src.is_session or (note is not None and note.node_type == "Session")
    # Lore is timeless (valid from day 0, or its own earlier day); session notes are stamped with the in-world day.
    gb = GraphBuilder(world, the_day, f"ingest/{slugify(Path(src.name).stem)}" if is_session else None)
    gb.near |= {m.doc_id for m in gb.resolver.find_mentions(strip_wikilinks(text))}
    body = text
    me: str | None = None

    if note and note.node_type and note.node_type not in ("Session", "Event", "Goal", "Rumor"):
        props = dict(note.props)
        props.pop("description", None)
        me = gb.node(note.title, note.node_type, aliases=note.aliases,
                     description=note.props.get("description") or _first_paragraph(note.body), props=props, named=True)
        for k, surface in note.link_props.items():
            tgt = gb.node(surface, {"location": "Location", "headquarters": "Location", "parent": "Location",
                                    "faction": "Faction"}.get(k), stub=True)
            if me and tgt:
                d = dict(gb.cur(me))
                d[k] = tgt
                gb.put(d)
        for kind, surface, default in note.typed_edges:
            tgt = gb.node(surface, stub=True)
            if kind == "RELATIONSHIP":
                gb.edge(kind, me, tgt, trust=default[0], label=default[1], explicit=True)
            elif kind in ("KNOWS", "BELIEVES"):
                gb.edge(kind, me, tgt, confidence=default, explicit=True)
            else:
                gb.edge(kind, me, tgt, priority=default, explicit=True)
        # Body wikilinks are baseline edges: an agent's note referencing X means it knows about X
        for surface in note.wikilinks:
            tgt = gb.node(surface, stub=True)
            if me and me.split("/")[0] in AGENTISH:
                gb.edge("KNOWS", me, tgt)
        body = note.body
    elif note:
        for surface in note.wikilinks:
            gb.node(surface, stub=True)
        body = note.body
        me = gb.find(note.title) if not is_session else None  # "Tamsin.md": a note about someone already known

    sheet = is_sheet(body)
    about = gb.cur(me) if me else None
    hint = None
    if about or sheet or is_session:
        hint = {"about": (about or {}).get("name") or (note.title if note else Path(src.name).stem),
                "type": (about or {}).get("@type") or ("Character" if sheet else None),
                "kind": "session notes" if is_session else "character sheet" if sheet else "lore"}
    chunks = chunk_markdown(tidy_text(strip_wikilinks(body))) if body.strip() else []
    for chunk in chunks:
        result = extract(chunk, gb.resolver, linker, note=hint, subject=me)
        for n in result.nodes:
            nid = gb.node(n.name, n.type, aliases=n.aliases, description=n.description, fill_only=True,
                          props={k: v for k, v in {"role": n.role, "location_type": n.location_type}.items() if v})
            _link(gb, linker, nid, [n.name, *n.aliases], n.species)
        mock = get_settings_mock()
        gb.apply_extracted(result.edges, None if mock else {n.name: n.type for n in result.nodes})
        for ev in result.events:
            gb.event(ev)

    # anything else written from this source (a note's own entity, wikilinked stubs) gets linked too
    for d in list(gb.pending.values()):
        if d.get("@type") in ("Monster", "Item") and not d.get("srd_ref"):
            _link(gb, linker, d["@id"], [])
    return gb, len(chunks)


def get_settings_mock() -> bool:
    from config import get_settings
    return get_settings().mock_llm


def _first_paragraph(body: str) -> str | None:
    for para in body.split("\n\n"):
        p = strip_wikilinks(para.strip())
        if p and not p.startswith("#"):
            return p[:400]
    return None


def start_job(sources: list[Source], branch: str, day: int | None, store: GraphStore | None = None,
              dry_run: bool = False) -> Job:
    job = Job(id=uuid.uuid4().hex[:12], branch=branch, sources=[s.name for s in sources], dry_run=dry_run)
    JOBS[job.id] = job
    store = (store or get_store()).bound()  # pinned to the campaign the job started in

    def work() -> None:
        job.status = "running"
        try:
            read = branch
            if not store.branch_exists(branch):
                if dry_run:
                    read = "main"  # a new draft: read against canon, made when the preview is saved
                else:
                    store.create_branch(branch, "main")
            if dry_run:
                job.db, job.read_from = store.db, read
                job.base = (store.log(read, 1) or [{}])[0].get("commit")
            for s in sources:
                r = ingest_source(store, s, read, day, dry_run)
                if dry_run:
                    job.plans[s.name] = r.pop("_docs", [])
                job.results.append(r)
            job.status = "complete"
        except Exception as e:  # noqa: BLE001
            log.exception("Ingest job failed")
            job.status = "failed"
            job.error = f"{type(e).__name__}: {e}"

    auth.spawn(work, f"ingest-{job.id}")  # as whoever started it
    return job


def commit_reviewed(store: GraphStore, job: Job, review: dict[str, Any], force: bool = False) -> dict[str, Any]:
    """Save what a preview planned, as the DM reviewed it (``ingestion.review.apply``: skip, rename, retype, merge),
    one commit per source. Refuses if the branch has moved since the preview, unless ``force``: the plan was worked
    out against the world as it was then."""
    from ingestion import review as rv
    if not job.dry_run or job.status != "complete":
        raise ValueError("Only a finished preview can be saved")
    if job.saved:
        raise ValueError("This preview has been saved already")
    if store.db != job.db:
        raise ValueError("You've switched worlds since this preview: preview the notes again")
    read = job.read_from or job.branch
    head = (store.log(read, 1) or [{}])[0].get("commit")
    if head != job.base and not force:
        raise LookupError("The world has changed since this preview; preview again, or save anyway")
    if not store.branch_exists(job.branch):
        store.create_branch(job.branch, read)
    world = WorldView.load(store, job.branch)
    written, results = 0, []
    for r in job.results:
        docs = rv.apply(job.plans.get(r["source"], []), world, **{k: review.get(k) for k in ("skip", "rename", "retype", "merge")})
        if docs:
            store.upsert(docs, job.branch, f"[ingest] {r['source']} (reviewed): {len(docs)} documents")
        written += len(docs)
        results.append({"source": r["source"], "documents_written": len(docs)})
    job.saved = True
    return {"written": written, "results": results, "branch": job.branch}
