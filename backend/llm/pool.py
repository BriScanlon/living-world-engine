"""The Ollama pool (#142): the LLM servers a call may go to.

``LLM_BASE_URL`` (the server's own model) plus the Ollama of every helper machine that is on, online, reports the
call's model (``LLM_MODEL`` or its kind's ``LLM_MODEL_<KIND>``) and answers the engine (checked at most every ``HEALTH_S``). Each attempt of a call takes the
least busy of them (``LLM_CONCURRENCY`` calls at most on each; on a tie, ``LLM_BASE_URL`` first) and gives it back
after; one that fails is left alone for ``COOLDOWN_S``. ``LLM_BASE_URL`` takes a kind's own model
(``LLM_MODEL_<KIND>``) only if its Ollama lists it (or it isn't an Ollama: no ``/api/tags``), so a small model may
live on a helper alone. ``LLM_BASE_URL`` is used even when it failed if there's
nothing else, so a lone server behaves as before. ``LLM_POOL=false`` turns the pool off.
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator

import httpx

from config import get_settings

log = logging.getLogger(__name__)

COOLDOWN_S = 120.0
HEALTH_S = 60.0
WAIT_S = 600.0  # how long a call waits for a free server before it goes over the limit on the least busy

_cv = threading.Condition()
_busy: dict[str, int] = {}
_failed_until: dict[str, float] = {}
_health: dict[str, tuple[float, bool]] = {}
_health_lock = threading.Lock()


@dataclass(frozen=True)
class Endpoint:
    url: str  # OpenAI-compatible base URL (".../v1")
    name: str  # "server" or the helper machine's name
    helper: bool


def serves(models: list[str], model: str) -> bool:
    """Ollama lists "name:tag"; a model asked for without a tag means ":latest"."""
    want = model if ":" in model else model + ":latest"
    return any(m == model or m == want for m in models)


def root(url: str) -> str:
    return url.rstrip("/").removesuffix("/v1")


def healthy(url: str) -> bool:
    """Does this Ollama answer the engine? (cached; a helper's Ollama may listen only on its own machine)"""
    now = time.time()
    with _health_lock:
        hit = _health.get(url)
        if hit and now - hit[0] < HEALTH_S:
            return hit[1]
    try:
        ok = httpx.get(root(url) + "/api/tags", timeout=3.0).status_code == 200
    except httpx.HTTPError:
        ok = False
    with _health_lock:
        _health[url] = (time.time(), ok)
    return ok


_tags: dict[str, tuple[float, list[str] | None]] = {}


def base_serves(model: str) -> bool:
    """Does LLM_BASE_URL have ``model``? LLM_MODEL always counts; another model only if its Ollama lists it. A server
    that isn't an Ollama (no /api/tags) or doesn't answer counts as having it, so calls behave as before."""
    s = get_settings()
    if model == s.llm_model:
        return True
    url = s.llm_base_url
    now = time.time()
    with _health_lock:
        hit = _tags.get(url)
    if not hit or now - hit[0] >= HEALTH_S:
        try:
            r = httpx.get(root(url) + "/api/tags", timeout=3.0)
            names = [m.get("name") or m.get("model") for m in r.json().get("models", [])] if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError, AttributeError):
            names = None
        hit = (time.time(), names)
        with _health_lock:
            _tags[url] = hit
    return hit[1] is None or serves(hit[1], model)


def helper_endpoints(model: str) -> list[Endpoint]:
    import agents
    out = []
    for m in agents.services("ollama"):
        if serves(m.get("models") or [], model) and healthy(m["url"]):
            out.append(Endpoint(m["url"], m["name"], True))
    return out


def endpoints(model: str | None = None) -> list[Endpoint]:
    s = get_settings()
    model = model or s.llm_model
    base = Endpoint(s.llm_base_url, "server", False)
    if not s.llm_pool or s.mock_llm:
        return [base]
    try:
        extra = helper_endpoints(model)
    except Exception:  # noqa: BLE001 - the pool must never stop a call that LLM_BASE_URL could make
        log.exception("Looking for helper machines' Ollama failed")
        extra = []
    extra = [e for e in extra if e.url != base.url]
    if extra and not base_serves(model):
        return extra  # a kind's own model that only helpers have
    return [base] + extra


def available(model: str) -> bool:
    """Can any server take ``model`` now? (LLM_MODEL always: it's LLM_BASE_URL's)"""
    s = get_settings()
    if model == s.llm_model or not s.llm_pool or s.mock_llm or base_serves(model):
        return True
    try:
        return bool(helper_endpoints(model))
    except Exception:  # noqa: BLE001
        return False


def parallelism(model: str | None = None) -> int:
    """How many calls of ``model`` (default LLM_MODEL) the engine may run at once: LLM_CONCURRENCY per server
    that has it."""
    return max(1, get_settings().llm_concurrency) * len(endpoints(model))


@contextmanager
def take(model: str | None = None) -> Iterator[Endpoint]:
    """An endpoint for one attempt, held until the block ends."""
    limit = max(1, get_settings().llm_concurrency)
    eps = endpoints(model)
    deadline = time.monotonic() + WAIT_S
    with _cv:
        while True:
            now = time.time()
            live = [e for e in eps if _failed_until.get(e.url, 0) < now] or eps[:1]  # never nothing: the base
            free = [e for e in live if _busy.get(e.url, 0) < limit]
            if free or time.monotonic() > deadline:
                ep = min(free or live, key=lambda e: (_busy.get(e.url, 0), e.helper))
                break
            _cv.wait(timeout=5.0)
        _busy[ep.url] = _busy.get(ep.url, 0) + 1
    try:
        yield ep
    finally:
        with _cv:
            _busy[ep.url] -= 1
            _cv.notify_all()


def failed(ep: Endpoint, err: Exception) -> None:
    """A transport error or 5xx: leave this one alone for a while (other attempts go elsewhere)."""
    if not ep.helper and len(endpoints()) == 1:
        return  # the only one: retrying it at once is the old behaviour
    with _cv:
        _failed_until[ep.url] = time.time() + COOLDOWN_S
    with _health_lock:
        _health.pop(ep.url, None)
    log.warning("LLM server %s (%s) failed (%s): skipping it for %.0fs", ep.name, ep.url, type(err).__name__, COOLDOWN_S)


def status() -> list[dict[str, Any]]:
    """For the Machines page: each server, busy now, and whether it's being skipped."""
    now = time.time()
    with _cv:
        return [{"url": e.url, "name": e.name, "helper": e.helper, "busy": _busy.get(e.url, 0),
                 "resting": _failed_until.get(e.url, 0) > now} for e in endpoints()]


def reset() -> None:
    with _cv:
        _busy.clear()
        _failed_until.clear()
    with _health_lock:
        _health.clear()
        _tags.clear()
