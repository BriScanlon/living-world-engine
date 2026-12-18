"""The OpenAI-compatible client: length caps, reasoning effort, and the one retry policy (no network)."""
from types import SimpleNamespace

import pytest
from pydantic import BaseModel


class Reply(BaseModel):
    answer: str


def _resp(content: str, finish: str = "stop", tokens: int = 10):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason=finish)],
                           usage=SimpleNamespace(completion_tokens=tokens))


class FakeCompletions:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def create(self, **kw):
        self.calls.append({**kw, "messages": list(kw["messages"])})
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


@pytest.fixture
def make_client(monkeypatch):
    from config import get_settings
    from llm import client as mod

    def build(script, **env):
        for k, v in {"LLM_MAX_RETRIES": "2", **env}.items():
            monkeypatch.setenv(k, v)
        get_settings.cache_clear()
        c = mod.LLMClient()
        fake = FakeCompletions(script)
        c.client = SimpleNamespace(chat=SimpleNamespace(completions=fake))
        return c, fake

    yield build
    get_settings.cache_clear()


def test_sdk_retries_are_off_and_max_tokens_is_sent(make_client):
    c, fake = make_client([_resp('{"answer": "yes"}')], LLM_MAX_TOKENS="2048")
    from llm.client import LLMClient
    assert LLMClient().client.max_retries == 0  # the SDK never resends behind our back
    assert c.structured("sys", "user", Reply).answer == "yes"
    assert fake.calls[0]["max_tokens"] == 2048
    assert "reasoning_effort" not in fake.calls[0]  # not sent unless configured


def test_reasoning_effort_is_sent_when_set(make_client):
    c, fake = make_client([_resp('{"answer": "ok"}')], LLM_REASONING_EFFORT="none")
    c.structured("sys", "user", Reply)
    assert fake.calls[0]["reasoning_effort"] == "none"


def test_a_cut_off_reply_is_retried_fresh_not_appended(make_client):
    c, fake = make_client([_resp('{"answer": "loo', finish="length", tokens=4096), _resp('{"answer": "done"}')])
    assert c.structured("sys", "user", Reply).answer == "done"
    assert len(fake.calls[1]["messages"]) == 2  # same prompt again, the truncated JSON wasn't fed back


def test_every_reply_cut_off_names_the_setting(make_client):
    from llm.client import LLMError
    c, _ = make_client([_resp("{", finish="length", tokens=64)] * 3, LLM_MAX_TOKENS="64")
    with pytest.raises(LLMError, match="LLM_MAX_TOKENS=64"):
        c.structured("sys", "user", Reply)


def test_invalid_json_is_corrected_in_conversation(make_client):
    c, fake = make_client([_resp('{"wrong": 1}'), _resp('{"answer": "fixed"}')])
    assert c.structured("sys", "user", Reply).answer == "fixed"
    assert len(fake.calls[1]["messages"]) == 4 and "did not validate" in fake.calls[1]["messages"][-1]["content"]


def test_timeouts_and_server_errors_retry_but_client_errors_do_not(make_client):
    import httpx
    import openai
    req = httpx.Request("POST", "http://x/v1/chat/completions")
    c, fake = make_client([openai.APITimeoutError(request=req),
                           openai.InternalServerError("boom", response=httpx.Response(500, request=req), body=None),
                           _resp('{"answer": "third time"}')])
    assert c.structured("sys", "user", Reply).answer == "third time" and len(fake.calls) == 3

    c, fake = make_client([openai.NotFoundError("no such model", response=httpx.Response(404, request=req), body=None),
                           _resp('{"answer": "never"}')])
    with pytest.raises(openai.NotFoundError):
        c.structured("sys", "user", Reply)
    assert len(fake.calls) == 1


def test_a_context_window_cut_off_says_so_and_stops(make_client):
    """Stopped well short of max_tokens: the context ran out. Retrying the same prompt can't help (#24)."""
    from llm.client import LLMError
    resp = _resp('{"answer": "lo', finish="length", tokens=3308)
    resp.usage.prompt_tokens = 13075
    c, fake = make_client([resp, _resp('{"answer": "never"}')], LLM_MAX_TOKENS="8192")
    with pytest.raises(LLMError, match=r"context window, not LLM_MAX_TOKENS: the prompt \(13075 tokens\) "
                                       r"left room for only 3308"):
        c.structured("sys", "user", Reply)
    assert len(fake.calls) == 1


def test_helper_machines_ollama_shares_the_calls(make_client, monkeypatch):
    """#142: a helper's Ollama is used when the server's is busy or failing; a failing one is rested."""
    import httpx
    import openai
    from llm import pool
    pool.reset()
    helper = pool.Endpoint("http://10.0.0.9:11434/v1", "gpu-box", True)
    monkeypatch.setattr(pool, "helper_endpoints", lambda model: [helper])
    c, server = make_client([openai.APIConnectionError(request=httpx.Request("POST", "http://server/v1"))],
                            MOCK_LLM="false", LLM_CONCURRENCY="1")
    remote = FakeCompletions([_resp('{"answer": "from the helper"}'), _resp('{"answer": "again"}')])
    c._helpers[helper.url] = SimpleNamespace(chat=SimpleNamespace(completions=remote))
    assert [e.name for e in pool.endpoints()] == ["server", "gpu-box"] and pool.parallelism() == 2
    # the server is tried first (a tie goes to it), fails, rests; the retry goes to the helper
    assert c.structured("s", "u", Reply).answer == "from the helper"
    assert len(server.calls) == 1 and len(remote.calls) == 1
    assert [s["resting"] for s in pool.status()] == [True, False]
    assert c.structured("s", "u", Reply).answer == "again" and len(server.calls) == 1  # still resting
    # least busy: while the server holds a call (limit 1), the next goes to the helper
    pool.reset()
    with pool.take() as first:
        with pool.take() as second:
            assert (first.name, second.name) == ("server", "gpu-box")
    pool.reset()


def test_the_pool_knows_ollama_tags_and_stays_out_of_mock_mode(monkeypatch):
    from config import get_settings
    from llm import pool
    assert pool.serves(["qwen3:8b", "llama3:latest"], "llama3") and pool.serves(["qwen3:8b"], "qwen3:8b")
    assert not pool.serves(["qwen3:8b"], "qwen3:14b") and not pool.serves(["qwen3:8b"], "qwen3")
    monkeypatch.setattr(pool, "helper_endpoints", lambda model: [pool.Endpoint("http://h/v1", "h", True)])
    get_settings.cache_clear()
    monkeypatch.setenv("MOCK_LLM", "true")
    assert [e.name for e in pool.endpoints()] == ["server"]
    monkeypatch.setenv("MOCK_LLM", "false")
    monkeypatch.setenv("LLM_POOL", "false")
    get_settings.cache_clear()
    assert [e.name for e in pool.endpoints()] == ["server"]
    get_settings.cache_clear()


def test_each_kind_of_call_can_have_its_own_model(make_client, monkeypatch):
    """LLM_MODEL_<KIND> picks the model for that kind of call (and the pool looks for servers with it); blank = LLM_MODEL."""
    from config import LLM_KINDS, get_settings
    from llm import pool
    pool.reset()
    asked = []
    monkeypatch.setattr(pool, "helper_endpoints", lambda model: asked.append(model) or [])
    monkeypatch.setattr(pool, "base_serves", lambda model: True)  # the server has both
    c, fake = make_client([_resp('{"answer": "a"}'), _resp('{"answer": "b"}'), _resp('{"answer": "c"}')],
                          MOCK_LLM="false", LLM_MODEL="big:27b", LLM_MODEL_RUMORS="small:8b", LLM_MODEL_AGENT="")
    c.structured("s", "u", Reply, kind="rumors")
    c.structured("s", "u", Reply, kind="agent")
    c.structured("s", "u", Reply)
    assert [x["model"] for x in fake.calls] == ["small:8b", "big:27b", "big:27b"]
    assert asked[-3:] == ["small:8b", "big:27b", "big:27b"]
    s = get_settings()
    assert set(s.llm_models()) == set(LLM_KINDS) and s.llm_models()["rumors"] == "small:8b"
    with pytest.raises(ValueError):
        c.structured("s", "u", Reply, kind="gossip")
    pool.reset()


def test_the_engine_tags_each_call_with_its_kind():
    """Every structured call in the engine, ingestion and wizard names its kind, so its model setting applies."""
    import re
    from pathlib import Path
    from config import LLM_KINDS
    root = Path(__file__).resolve().parents[1]
    seen = set()
    for f in ("simulation/engine.py", "ingestion/extract.py", "wizard/builder.py", "assistant/chat.py"):
        text = (root / f).read_text(encoding="utf-8")
        calls = re.findall(r"\.structured\((.*?)\)(?:\.events)?\n", text, re.S)
        assert calls, f
        for call in calls:
            kind = re.search(r'kind="(\w+)"', call)
            assert kind, f"{f}: a structured call without kind: {call[:80]}"
            seen.add(kind.group(1))
    assert seen == set(LLM_KINDS)


def test_a_small_model_on_a_helper_alone(make_client, monkeypatch):
    """A kind's model the server's Ollama doesn't have goes only to helpers that have it; with none on, the call
    falls back to LLM_MODEL on the server instead of failing."""
    import httpx
    from llm import pool
    pool.reset()
    tags = SimpleNamespace(status_code=200, json=lambda: {"models": [{"name": "big:27b"}]})
    monkeypatch.setattr(pool.httpx, "get", lambda url, timeout: tags)
    helper = pool.Endpoint("http://10.0.0.9:11434/v1", "gpu-box", True)
    on = [helper]
    monkeypatch.setattr(pool, "helper_endpoints", lambda model: list(on) if model == "small:8b" else [])
    c, server = make_client([_resp('{"answer": "big"}')], MOCK_LLM="false", LLM_MODEL="big:27b",
                            LLM_MODEL_RUMORS="small:8b")
    remote = FakeCompletions([_resp('{"answer": "small"}')])
    c._helpers[helper.url] = SimpleNamespace(chat=SimpleNamespace(completions=remote))
    assert not pool.base_serves("small:8b") and pool.base_serves("big:27b")
    assert pool.endpoints("small:8b") == [helper] and pool.parallelism("small:8b") == pool.parallelism()
    assert c.structured("s", "u", Reply, kind="rumors").answer == "small"
    assert remote.calls[0]["model"] == "small:8b" and not server.calls
    on.clear()  # the helper is switched off
    assert not pool.available("small:8b")
    assert c.structured("s", "u", Reply, kind="rumors").answer == "big"
    assert server.calls[0]["model"] == "big:27b"
    # a server that isn't an Ollama (no /api/tags) is taken to have every model, as before
    pool.reset()
    monkeypatch.setattr(pool.httpx, "get", lambda url, timeout: (_ for _ in ()).throw(httpx.ConnectError("no")))
    assert pool.base_serves("small:8b")
    pool.reset()
