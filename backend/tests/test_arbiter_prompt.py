"""The arbiter fits a 16K context: compact prompts, lean intents, related intents grouped into small calls."""
import json

from simulation import prompts


class StubWorld:
    """Just enough WorldView for grouping and the arbiter prompt."""

    def __init__(self, controllers=None, docs=None):
        self.controllers = controllers or {}
        self.docs = docs or {}

    def controller_of(self, i):
        return self.controllers.get(i)

    def of_type(self, t):
        return []

    def get(self, i):
        return self.docs.get(i)

    def members_of(self, faction_id):
        return []

    @property
    def all(self):
        return self.docs


def _intent(agent, target=None, reasoning="Because the docks are mine by right.", **kw):
    return {"agent_id": agent, "agent_name": agent.split("/")[-1], "action": "seize", "target_id": target,
            "target_name": target and target.split("/")[-1], "resources_spent": 10, "reasoning": reasoning,
            "public_or_secret": "secret", "responding_to": None, "advances_goal_id": None, "round": 0, **kw}


def test_payloads_are_compact_and_intents_lean():
    w = StubWorld(docs={"Character/vane": {"@id": "Character/vane", "@type": "Character", "name": "Vane",
                                           "faction": None, "role": "Baron"}})
    long = "x" * 900
    text = prompts.arbiter_user([_intent("Character/vane", "Location/docks", reasoning=long)], w, 13)
    assert "\n" not in text and ": " not in text  # no indentation, no spaces after separators
    sent = json.loads(text)["intents"][0]
    assert "responding_to" not in sent and "advances_goal_id" not in sent and "round" not in sent
    assert len(sent["reasoning"]) == prompts.REASONING_CHARS and sent["reasoning"].endswith("…")
    entity = json.loads(text)["world"]["entities"][0]
    assert "@type" not in entity and "faction" not in entity  # implied by the id / empty


def test_related_intents_share_a_call_and_calls_stay_small():
    w = StubWorld(controllers={"Location/warehouse": "Faction/guild"})
    clash = [_intent("Faction/vane", "Location/docks"), _intent("Faction/guild-thieves", "Location/docks")]
    owner = [_intent("Character/thief", "Location/warehouse"), _intent("Faction/guild", "Location/market")]
    loners = [_intent(f"Character/npc{i}", f"Location/spot{i}") for i in range(7)]
    calls = prompts.arbiter_groups(clash + owner + loners, w)
    assert all(len(c) <= prompts.MAX_GROUP for c in calls)
    assert sum(len(c) for c in calls) == 11 and len(calls) == 2  # 11 intents, packed into two calls
    where = {i["agent_id"]: n for n, c in enumerate(calls) for i in c}
    assert where["Faction/vane"] == where["Faction/guild-thieves"]  # same target
    assert where["Character/thief"] == where["Faction/guild"]  # the target's controller


def test_a_crowded_clash_is_chunked():
    w = StubWorld()
    calls = prompts.arbiter_groups([_intent(f"Character/a{i}", "Location/docks") for i in range(8)], w)
    assert sorted(len(c) for c in calls) == [2, 6]


def test_schema_outline_replaces_the_schema_in_json_schema_mode(monkeypatch):
    from types import SimpleNamespace

    from config import get_settings
    from llm.client import LLMClient, schema_outline
    from simulation.models import ArbiterResult

    outline = schema_outline(ArbiterResult.model_json_schema())
    assert outline.startswith("{events: [{title: string") and "faction_move|npc_action" in outline
    assert len(outline) < len(json.dumps(ArbiterResult.model_json_schema())) / 3

    seen = {}

    def create(**kw):
        seen["system"] = kw["messages"][0]["content"]
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"events": []}'),
                                                        finish_reason="stop")],
                               usage=SimpleNamespace(completion_tokens=5, prompt_tokens=50))

    for mode, expect_schema in (("json_schema", False), ("json_object", True)):
        monkeypatch.setenv("LLM_JSON_MODE", mode)
        get_settings.cache_clear()
        c = LLMClient()
        c.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        c.structured("Resolve.", "{}", ArbiterResult)
        assert ("$defs" in seen["system"]) is expect_schema
        assert ("shaped: {events:" in seen["system"]) is not expect_schema
    get_settings.cache_clear()


def test_a_real_model_forecast_calls_the_arbiter_per_group(tmp_path, monkeypatch):
    """A whole non-mock forecast with a fake model: the arbiter is called once per group, never with more than
    MAX_GROUP intents, and every intent is resolved."""
    import uuid

    import pytest

    from config import Settings
    from graph.seed import DEMO_SESSION_SUMMARY, seed
    from graph.store import GraphStore
    from llm import client as llm_client
    from simulation.engine import branch_name, run_sync
    from simulation.models import (AgentIntentLLM, ArbiterResult, ForecastRequest, RumorBatch, SessionDelta,
                                   WorldEventDraft)
    from simulation.runs import registry

    st = GraphStore(Settings(terminusdb_db=f"lwe_test_{uuid.uuid4().hex[:8]}", mock_llm=False, llm_concurrency=2))
    try:
        st.ping()
    except Exception:
        pytest.skip("TerminusDB not reachable")
    seed(st, reset=True)
    monkeypatch.setattr(registry, "_dir", tmp_path)
    registry.reload()
    arbiter_calls = []

    class FakeLLM:
        def structured(self, system, user, schema, **kw):
            if schema is SessionDelta:
                return SessionDelta()
            if schema is AgentIntentLLM:
                you = json.loads(user)["you"]
                target = next((k["id"] for k in you.get("known_world", []) if k["id"].startswith("Location/")), None)
                return AgentIntentLLM(action="observe", target_id=target, reasoning="Watching the town.")
            if schema is ArbiterResult:
                group = json.loads(user)["intents"]
                arbiter_calls.append(len(group))
                return ArbiterResult(events=[WorldEventDraft(title=f"{i['agent_name']} watches", summary="Quietly.",
                                                             day=json.loads(user)["day"], actor_ids=[i["agent_id"]],
                                                             visibility="secret") for i in group])
            return RumorBatch(rumors=[])

    monkeypatch.setattr(llm_client, "get_llm", lambda: FakeLLM())
    monkeypatch.setattr(prompts, "MAX_GROUP", 1)  # an empty session wakes few NPCs: one intent per call shows the split
    try:
        req = ForecastRequest(session_number=50, start_day=10, end_day=11, forecast_days=3,
                              session_summary=DEMO_SESSION_SUMMARY)
        run = registry.create(branch_name(50), req.model_dump(), campaign=st.db)
        final = run_sync(run, store=st, settings=st.s)
        intents = len(final["all_intents"])
        assert run.status == "complete" and intents >= 2
        assert len(arbiter_calls) == intents and max(arbiter_calls) == 1  # one call per (one-intent) group
        assert sum(arbiter_calls) == intents  # every intent reached the arbiter exactly once
        assert sum(1 for r in final["event_reports"] if r["title"].endswith("watches")) == intents
    finally:
        st._root().delete_database(st.db, team=st.team, force=True)
        registry.reload()


def test_a_big_worlds_session_catalogue_keeps_what_the_notes_name_and_stays_small():
    from graph.world import WorldView

    def doc(t, uid, name, **kw):
        return {"@id": f"{t}/{uid}", "@type": t, "name": name, "in_world_start": 0, "in_world_end": None, **kw}

    docs = [doc("Faction", "party", "The Company", is_party=True),
            doc("Character", "bruni", "Bruni", faction="Faction/party", location="Location/nighthaven"),
            doc("Location", "nighthaven", "Nighthaven", location_type="city"),
            doc("Location", "curtain", "The Velvet Curtain", parent="Location/nighthaven"),
            doc("Character", "sable", "Mistress Sable", location="Location/curtain", faction="Faction/masks"),
            doc("Faction", "masks", "The Velvet Masks"),
            doc("Faction", "cult", "The Cult of the Abyss")]
    docs += [doc("Location", f"far-{i}", f"Farplace {i}") for i in range(400)]
    w = WorldView(docs, 1)
    summary = "Cultists of the Abyss attacked the theatre; the party and Velvet Mask members held it."
    cat = prompts.catalogue_for(w, summary)
    ids = {c["id"] for c in cat}
    assert {"Faction/party", "Character/bruni", "Location/nighthaven", "Location/curtain", "Character/sable",
            "Faction/masks", "Faction/cult"} <= ids
    assert len(cat) <= prompts.CATALOGUE_MAX and not any(i.startswith("Location/far-") for i in ids)
    small = WorldView(docs[:7], 1)
    assert len(prompts.catalogue_for(small, summary)) == len(prompts.catalogue(small))  # small worlds go whole


def test_rumors_find_their_event_and_place_by_name_when_an_id_is_off():
    from graph.world import WorldView
    from simulation.engine import _rumor_event, _rumor_venue

    def doc(t, uid, name, **kw):
        return {"@id": f"{t}/{uid}", "@type": t, "name": name, "in_world_start": 0, "in_world_end": None, **kw}

    ev = doc("Event", "evt-1", "Defence of the Velvet Curtain", location="Location/curtain")
    w = WorldView([doc("Location", "nighthaven", "Nighthaven"), doc("Location", "curtain", "The Velvet Curtain"),
                   doc("Event", "evt-2", "Something else"), ev], 1)
    events = [w.get("Event/evt-1"), w.get("Event/evt-2")]
    assert _rumor_event(w, "Event/evt-1", events)["@id"] == "Event/evt-1"
    assert _rumor_event(w, "evt-1", events)["@id"] == "Event/evt-1"
    assert _rumor_event(w, "Defence of the Velvet Curtain", events)["@id"] == "Event/evt-1"
    assert _rumor_event(w, "Event/nope", events) is None
    assert _rumor_venue(w, "Location/nighthaven", ev)["name"] == "Nighthaven"
    assert _rumor_venue(w, "Nighthaven", ev)["name"] == "Nighthaven"
    assert _rumor_venue(w, "Location/made-up", ev)["name"] == "The Velvet Curtain"  # the event's own place


def test_an_event_or_a_move_given_a_province_lands_in_its_chief_settlement():
    from graph.world import WorldView
    from simulation.models import WorldEventDraft
    from simulation.mutations import Mutator

    def doc(t, uid, name, **kw):
        return {"@id": f"{t}/{uid}", "@type": t, "name": name, "in_world_start": 0, "in_world_end": None, **kw}

    w = WorldView([doc("Province", "athal", "Athal County"), doc("Faction", "vindor", "Vindor"),
                   doc("Location", "hamlet", "Little", province="Province/athal", location_type="hamlet"),
                   doc("Location", "town", "Athrenmar", province="Province/athal", location_type="town", population=8560),
                   doc("Location", "bare", "Nowhere Province", location_type="town")], 2)
    m = Mutator(w, "forecast/session-1", 1)
    assert m.place("Province/athal") == "Location/town" and m.place("Location/hamlet") == "Location/hamlet"
    assert m.place("Faction/vindor") is None and m.place(None) is None
    draft = WorldEventDraft(title="Vindor mobilises", summary="Troops gather in Athal County.", day=2,
                            event_type="faction_move", actor_ids=["Faction/vindor"], location_id="Province/athal",
                            visibility="public")
    m.apply_event(draft, 0, caused_by_ok=set())
    ev = next(d for d in m.pending.values() if d["@type"] == "Event")
    assert ev["location"] == "Location/town"  # never a Province: the schema refuses it


def test_news_still_on_its_way_does_not_move_now():
    from graph.world import WorldView

    def doc(t, uid, **kw):
        return {"@id": f"{t}/{uid}", "@type": t, "name": uid, "in_world_end": None, **kw}

    w = WorldView([doc("Event", "e", in_world_start=2), doc("Rumor", "r", in_world_start=78),
                   doc("EpistemicEdge", "k", in_world_start=40)])
    assert w.max_day() == 2  # the rumor is heard on day 78, but day 2 is still "now"
    assert WorldView(w.all.values(), 78).get("Rumor/r")  # and it is there once that day comes


def test_rumors_are_heard_nearest_where_it_happened():
    import json as _json

    from graph.world import WorldView
    from simulation.engine import rumor_venues

    def doc(t, uid, **kw):
        return {"@id": f"{t}/{uid}", "@type": t, "name": uid, "in_world_start": 0, "in_world_end": None, **kw}

    places = {"here": (0, 0), "next": (0.1, 0), "near": (0, 0.2), "close": (0.3, 0), "far": (20, 5)}
    w = WorldView([doc("Location", k, location_type="town", lon=x, lat=y) for k, (x, y) in places.items()]
                  + [doc("Event", "e", location="Location/here", visibility="public")], 1)

    class Trav:
        def coords(self, i):
            d = w.get(i)
            return (d["lon"], d["lat"]) if d and "lon" in d else None

    near = rumor_venues(w, Trav(), [w.get("Event/e")], k=3)
    assert near["Event/e"] == ["Location/here", "Location/next", "Location/near"]
    payload = _json.loads(prompts.rumor_user([w.get("Event/e")], w, near))
    assert payload["events"][0]["heard_at"] == near["Event/e"]
    assert "Location/far" not in {v["id"] for v in payload["venues"]}
