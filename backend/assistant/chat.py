"""DM assistant conversations: the model's loop of tool calls, and saving the changes the DM ticked.

A conversation belongs to one user and one world (``db``) and works on today (``day``, fixed when it starts). Each
message from the DM is a *turn*: the model answers with tool calls (:mod:`assistant.tools`) or a reply, up to
``MAX_STEPS`` times; look-ups are answered at once, changes are tried on the conversation's :class:`~tools.Draft` and
become *proposals*. Nothing reaches canon until :func:`save` runs the ticked proposals on the real store, in order, one
``[dm]`` commit each. Like ingest previews, conversations live in memory and are lost when the engine restarts.

The model replies through ``LLMClient.structured`` (kind ``assistant``) with an :class:`AssistantTurn`: a JSON loop
rather than the server's own tool calling, so constrained decoding, retries and the Ollama pool work as for every other
call, and mock mode has a deterministic twin (``llm.mock.assistant``).
"""
from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from assistant import tools
from graph.store import MAIN, GraphStore

log = logging.getLogger(__name__)

MAX_STEPS = 6  # model calls a turn, before it must reply
RESULT_CHARS = 9000  # a tool result, as the model reads it (longest lists shortened first, never cut mid-way)
TEXT_CHARS = 1500  # a long text in a result, when lists alone don't make it fit
EARLIER = 8  # earlier messages of the conversation the model sees
KEPT = 20  # conversations kept per user (the oldest go)


class ToolCall(BaseModel):
    tool: str = Field(description="find | look | add | edit | tie | untie | knows | motive | drop_motive | goal | "
                                  "end_goal | end")
    args: dict[str, Any] = Field(default_factory=dict)


class AssistantTurn(BaseModel):
    calls: list[ToolCall] = Field(default_factory=list, max_length=6)
    reply: str = Field(default="", max_length=3000)


SYSTEM = """You are the DM's assistant for a D&D living-world engine. The DM asks questions about their world or \
asks for changes to it. You work through tools; each of your replies is either tool calls or, when you are done, a \
reply to the DM with no calls.

Every thing in the world has an id like "Character/sela-marrow" or "Location/greywater". Never guess an id: find \
things by name first (find), then use the ids it gives. A new thing's id comes back from its add: when another \
change needs it (someone inside a new place), make the add alone, then use that id in your next reply. look shows a thing's card. Changes you make are proposals: \
the DM reviews and saves them, so make exactly what was asked, no more, and say plainly what you proposed. If \
something is unclear or not found, ask the DM rather than inventing it. Answer questions only from what the tools \
show; write dates as the world names them, never day numbers.

Tools (args as JSON):
- find {query, type?}: things by name (type: Character, Faction, Location, Province, Monster, Item).
- look {id}: a thing's card: fields, holder, ties, motives, knowledge, who and what is there.
- add {type, fields, motive?, members?}: a new thing from today. fields must include name. type and its fields: \
FIELDS. A place inside another: fields.parent; a person, creature or thing: fields.location; references are ids. \
Locals of its place learn of it. motive (a person or faction): {kind: WANTS|NEEDS|FEARS, target?: id, text?, \
priority?: 0..1}. members (a new Faction or Company): ids of people who join it.
- edit {id, changes}: change fields (same names as add; "controller": the Faction or Character id that now holds a \
Location or Province; "location" moves someone).
- tie {a, b, trust: -100..100, label, both?}: how a feels about b from today (label one of LABELS); both: b the same.
- untie {a, b, both?}: a no longer has a particular feeling for b.
- knows {agent, fact, kind: KNOWS|BELIEVES|FORGET}: a person or faction learns of a thing (agents plan only over \
what they know), half-believes it, or forgets it.
- motive {agent, kind: WANTS|NEEDS|FEARS, target?, text?, priority?: 0..1, replace?: desire id}
- drop_motive {id}: a desire (its id from look) no longer holds.
- goal {owner, name, target?, segments?: 1..12, progress?, every?: days a tick, priority?: 0..1, description?, \
goal?: id of one of theirs to change}
- end_goal {goal, status: achieved|failed|abandoned}
- end {id, how, note?}: something ends (how, by type: ENDINGS). Nothing is deleted; it stays in history.

Keep replies short and in plain words."""


def _system() -> str:
    from graph import edit
    from graph.ending import ENDINGS
    from graph.ties import LABELS
    fields = "; ".join(f"{t}: {', '.join(k for k in f if k != 'name')}" for t, f in edit.EDITABLE.items()
                       if t != "Event")
    ends = "; ".join(f"{t}: {'|'.join(w)}" for t, w in ENDINGS.items())
    return SYSTEM.replace("FIELDS", fields).replace("LABELS", ", ".join(LABELS)).replace("ENDINGS", ends)


@dataclass
class Conversation:
    id: str
    user: str
    db: str
    day: int
    base: str | None  # canon's head when it started: saving checks it
    messages: list[dict[str, Any]] = field(default_factory=list)  # {role: dm|assistant, text, steps?}
    proposals: list[dict[str, Any]] = field(default_factory=list)  # {n, tool, args, summary, result, status}
    status: str = "idle"  # idle | thinking | error
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    draft: Any = None  # tools.Draft: canon plus the proposals, made on the first message
    store: Any = None  # the real store of the world (the request's), for the draft to read
    lock: threading.Lock = field(default_factory=threading.Lock)

    def dump(self) -> dict[str, Any]:
        return {"id": self.id, "day": self.day, "messages": self.messages, "status": self.status, "error": self.error,
                "proposals": [{k: p[k] for k in ("n", "tool", "summary", "status", "error", "refs") if k in p}
                              for p in self.proposals]}


CONVERSATIONS: dict[str, Conversation] = {}


def start(store: GraphStore, user: str) -> Conversation:
    from graph.world import WorldView
    docs = store.all_documents(MAIN)
    c = Conversation(id=uuid.uuid4().hex[:12], user=user, db=store.db, day=WorldView(docs).today(),
                     base=(store.log(MAIN, 1) or [{}])[0].get("commit"))
    mine = sorted((x for x in CONVERSATIONS.values() if x.user == user), key=lambda x: x.created_at)
    for old in mine[:max(0, len(mine) - KEPT + 1)]:
        CONVERSATIONS.pop(old.id, None)
    CONVERSATIONS[c.id] = c
    return c


def get(cid: str, user: str, db: str) -> Conversation:
    c = CONVERSATIONS.get(cid)
    if not c or c.user != user:
        raise KeyError("Unknown conversation (they are kept until the engine restarts)")
    if c.db != db:
        raise ValueError("That conversation is about another world: open it again, or start a new one")
    return c


def _ask(payload: dict[str, Any]) -> AssistantTurn:
    from config import get_settings
    if get_settings().mock_llm:
        from llm import mock
        return mock.assistant(payload)
    from llm.client import get_llm
    return get_llm().structured(_system(), json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                                AssistantTurn, temperature=0.2, kind="assistant")


def _size(x: Any) -> int:
    return len(json.dumps(x, ensure_ascii=False, separators=(",", ":"), default=str))


def _clip(result: Any) -> Any:
    """A tool result that fits ``RESULT_CHARS``, still whole JSON: the longest lists are halved (saying how many more
    there are, ``<key>_more``), then long texts shortened. Cutting the text mid-way left the model a broken card."""
    if _size(result) <= RESULT_CHARS:
        return result
    if not isinstance(result, dict):
        if isinstance(result, list):
            out = list(result)
            while len(out) > 1 and _size(out) > RESULT_CHARS:
                out = out[: len(out) // 2]
            return out + ([f"…and {len(result) - len(out)} more"] if len(out) < len(result) else [])
        text = str(result)
        return text[:RESULT_CHARS] + "…"
    out = dict(result)
    if isinstance(out.get("result"), (dict, list)):  # a tool's answer: {"ok", "result"}
        inner = _clip(out["result"])
        return {**out, "result": inner} if _size({**out, "result": inner}) <= RESULT_CHARS * 1.1 else inner
    more: dict[str, int] = {}
    while _size(out) > RESULT_CHARS:
        lists = [(len(json.dumps(v, default=str)), k) for k, v in out.items() if isinstance(v, list) and len(v) > 1]
        if not lists:
            break
        _, k = max(lists)
        keep = len(out[k]) // 2
        more[k] = more.get(k, 0) + len(out[k]) - keep
        out[k] = out[k][:keep]
    for k, v in sorted(out.items(), key=lambda kv: -len(str(kv[1]))):
        if _size(out) <= RESULT_CHARS:
            break
        if isinstance(v, str) and len(v) > TEXT_CHARS:
            out[k] = v[:TEXT_CHARS] + "…"
    for k, n in more.items():
        out[f"{k}_more"] = n
    return out


def _refs(c: Conversation, args: dict[str, Any], out: dict[str, Any]) -> list[dict[str, str]]:
    """The things a proposed change touches (its arguments' ids and what it made), named, so the page can link
    each to its card. Edges and anything not in the draft's world are left out."""
    ids: list[str] = []
    for v in [out.get("id"), *args.values()]:
        for i in (v if isinstance(v, list) else [v]):
            if isinstance(i, str) and "/" in i and i not in ids:
                ids.append(i)
    w = c.draft.world(c.day)
    found = []
    for i in ids:
        d = w.get(i)
        if d and not d["@type"].endswith("Edge"):
            found.append({"id": i, "name": d.get("name") or d.get("title") or i})
    return found


def _run(c: Conversation, call: ToolCall) -> dict[str, Any]:
    """One tool call against the conversation's draft: a look-up's answer, or a change tried and kept as a proposal."""
    name, args = call.tool.strip(), dict(call.args)
    try:
        if name in tools.READS:
            w = c.draft.world(c.day)
            return {"ok": True, "result": tools.READS[name](w, **args)}
        if name not in tools.CHANGES:
            return {"ok": False, "error": f"No tool {name!r}"}
        c.draft.messages = []
        out = tools.apply(c.draft, name, args, c.day)
        made = [m.removeprefix("[dm] ") for m in c.draft.messages]
        if not made:
            return {"ok": True, "result": "Already so: nothing to change"}
        p = {"n": len(c.proposals) + 1, "tool": name, "args": args, "summary": "; ".join(made), "status": "proposed",
             "refs": _refs(c, args, out)}
        c.proposals.append(p)
        return {"ok": True, "proposed": p["summary"], **({"id": out["id"]} if out.get("id") else {})}
    except TypeError as e:
        return {"ok": False, "error": f"Wrong arguments for {name}: {e}"}
    except (ValueError, LookupError) as e:
        return {"ok": False, "error": str(e)}


def _payload(c: Conversation, request: str, steps: list[dict[str, Any]], last: bool) -> dict[str, Any]:
    from graph.calendar import Dates
    w = c.draft.world(c.day)
    dates = Dates.of(w)
    out: dict[str, Any] = {"today": c.day}
    if dates and dates.text(c.day):
        out["today_date"] = dates.text(c.day)
    earlier = [{"from": m["role"], "text": m["text"]} for m in c.messages[:-1][-EARLIER:]]
    if earlier:
        out["earlier"] = earlier
    pending = [f"{p['n']}. {p['summary']}" for p in c.proposals if p["status"] == "proposed"]
    if pending:
        out["proposed_so_far"] = pending
    out["request"] = request
    if steps:
        out["steps"] = [{"tool": s["tool"], "args": s["args"], "answer": _clip(s["answer"])} for s in steps]
    if last:
        out["note"] = "No more tool calls: reply to the DM now."
    return out


def turn(c: Conversation, request: str) -> None:
    """Answer one message from the DM (run in a thread; the page polls the conversation)."""
    steps: list[dict[str, Any]] = []
    reply = ""
    try:
        if c.draft is None:
            c.draft = tools.Draft(c.store)
        for i in range(MAX_STEPS + 1):
            t = _ask(_payload(c, request, steps, last=i == MAX_STEPS))
            if not t.calls or i == MAX_STEPS:
                reply = t.reply.strip() or ("I've proposed the changes below." if any(
                    "proposed" in s["answer"] for s in steps) else "I couldn't work that out.")
                break
            for call in t.calls:
                answer = _run(c, call)
                steps.append({"tool": call.tool, "args": call.args, "answer": answer})
                c.messages[-1]["steps"] = [_shown(s) for s in steps]
        c.messages.append({"role": "assistant", "text": reply})
        c.status, c.error = "idle", None
    except Exception as e:  # noqa: BLE001 - shown in the chat; the DM can ask again
        log.exception("Assistant turn failed")
        c.status, c.error = "error", str(e)[:500]


def _shown(step: dict[str, Any]) -> dict[str, Any]:
    """A step as the chat shows it: what was done and whether it worked."""
    a = step["answer"]
    return {"tool": step["tool"], "what": _what(step), "ok": a.get("ok", False),
            **({"error": a["error"]} if a.get("error") else {})}


def _what(step: dict[str, Any]) -> str:
    args = step["args"]
    if step["tool"] == "find":
        return f"Looked for “{args.get('query', '')}”"
    if step["tool"] == "look":
        return f"Read the card of {str(args.get('id', '')).split('/')[-1].replace('-', ' ')}"
    return step["answer"].get("proposed") or step["answer"].get("result") or step["tool"]


def send(store: GraphStore, c: Conversation, text: str) -> None:
    text = (text or "").strip()
    if not text:
        raise ValueError("Say what you'd like")
    with c.lock:
        if c.status == "thinking":
            raise RuntimeError("Still answering the last message")
        c.status, c.error = "thinking", None
    c.store = store
    c.messages.append({"role": "dm", "text": text[:4000]})
    from auth import spawn
    spawn(lambda: turn(c, text), name=f"assistant-{c.id}")


def save(store: GraphStore, c: Conversation, chosen: list[int], force: bool = False) -> dict[str, Any]:
    """Make the chosen proposals in canon, in the order they were proposed, one commit each. Stops at the first that
    no longer works (one it depended on was left out, or the world changed). LookupError (409) when canon moved on
    since the conversation started, unless ``force``."""
    if c.status == "thinking":
        raise RuntimeError("Still answering: save when it's done")
    head = (store.log(MAIN, 1) or [{}])[0].get("commit")
    if head != c.base and not force:
        raise LookupError("The world has changed since this chat began: save anyway?")
    picked = [p for p in c.proposals if p["n"] in set(chosen) and p["status"] == "proposed"]
    if not picked:
        raise ValueError("Tick at least one change to save")
    saved, failed = [], None
    for p in picked:
        try:
            tools.apply(store, p["tool"], p["args"], c.day)
        except (ValueError, LookupError) as e:
            p["status"], p["error"] = "failed", str(e)
            failed = {"n": p["n"], "error": str(e)}
            break
        p["status"] = "saved"
        saved.append(p["n"])
    for p in c.proposals:
        if p["status"] == "proposed" and p["n"] not in set(chosen):
            p["status"] = "skipped"
    # what's left unsaved was tried on top of the saved ones: start the draft again from canon as it now is
    c.draft = tools.Draft(store)
    for p in c.proposals:
        if p["status"] == "proposed":
            try:
                tools.apply(c.draft, p["tool"], p["args"], c.day)
            except (ValueError, LookupError) as e:
                p["status"], p["error"] = "failed", str(e)
    c.base = (store.log(MAIN, 1) or [{}])[0].get("commit")
    return {"saved": saved, "failed": failed, "conversation": c.dump()}
