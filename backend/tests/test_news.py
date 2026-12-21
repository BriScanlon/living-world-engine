"""News on the move (simulation.news): rumours passed on town to town, and letters carried by courier."""
import pytest

from atlas.travel import Travel
from graph import builders as b
from graph.world import WorldView
from simulation import news
from simulation.mutations import Mutator

# five towns in a row along the equator, ~55 km apart (a couple of days' news), and a far one
TOWNS = {f"Location/t{i}": (i * 0.5, 0.0) for i in range(5)} | {"Location/far": (20.0, 0.0)}


def _world(extra=(), day=10):
    docs = [b.entity("Location", k.split("/")[1], location_type="town", lon=x, lat=y) for k, (x, y) in TOWNS.items()]
    docs += [b.entity("Character", f"Local {k}", uid=f"local-{k.split('/')[1]}", location=k) for k in TOWNS]
    docs.append(b.event("Fire at the mill", "The mill burned.", day=8, event_type="world",
                        location="Location/t0", uid="fire"))
    docs += list(extra)
    return WorldView(docs, day)


def _rumor(at, day, uid, **more):
    d = b.rumor("The mill burned down!", "Did you hear?", location=at, accuracy="True", day=day,
                about_event="Event/fire", salt=uid)
    return {**d, **more}


def _pass_on(w, hi=10, seed=1, rnd=0, fresh=(), lo=None):
    m = Mutator(w, "test", ("t", rnd))
    for d in fresh:
        m.put(d)
    out = news.onward(m, w, Travel(w), [d["@id"] for d in fresh], hi - 2 if lo is None else lo, hi, seed, rnd,
                      "test")
    return m, [m.cur(i) for i in out]


def test_a_rumour_is_passed_on_to_the_nearest_towns_that_havent_heard():
    first = _rumor("Location/t0", 8, "a")
    w = _world([first])
    m, kids = _pass_on(w)
    assert sorted(k["location"] for k in kids) == ["Location/t1", "Location/t2"]
    for k in kids:
        assert k["heard_from"] == first["@id"] and k["hops"] == 1 and k["in_world_start"] > 8
        assert k["about_event"] == "Event/fire" and k["text"] == first["text"]
    near = next(k for k in kids if k["location"] == "Location/t1")
    # its locals half-believe it, and the event, from the day it arrives
    learned = [d for d in m.docs() if d["@type"] == "EpistemicEdge" and d["agent_id"] == "Character/local-t1"]
    assert {d["fact_or_event_id"] for d in learned} == {near["@id"], "Event/fire"}
    assert all(d["kind"] == "BELIEVES" and d["in_world_start"] == near["in_world_start"] for d in learned)
    # nobody far off hears it yet
    assert not any(d.get("agent_id") == "Character/local-far" for d in m.docs())

    # next round: the passed-on ones are passed on again, outward only; the first isn't told twice
    w2 = _world([first, *kids], day=max(k["in_world_start"] for k in kids))
    _, grand = _pass_on(w2, hi=w2.day, rnd=1)
    assert {g["location"] for g in grand} <= {"Location/t3", "Location/t4", "Location/far"}
    assert all(g["hops"] == 2 and g["heard_from"] in {k["@id"] for k in kids} for g in grand)
    assert "Location/t3" in {g["location"] for g in grand}


def test_old_news_sets_out_no_earlier_than_the_round():
    old = _rumor("Location/t0", 2, "before")
    _, kids = _pass_on(_world([old], day=10), lo=9, hi=10)
    days = Travel(_world()).days("Location/t0", "Location/t1", "rumor")
    near = next(k for k in kids if k["location"] == "Location/t1")
    assert near["in_world_start"] == 9 + max(1, days)


def test_rumours_heard_later_wait_and_old_or_well_travelled_news_stops():
    late = _rumor("Location/t0", 12, "late")  # not heard yet by the round's end
    assert _pass_on(_world([late], day=12), hi=11)[1] == []
    tired = _rumor("Location/t0", 8, "tired", hops=news.MAX_HOPS)
    assert _pass_on(_world([tired]))[1] == []
    old = _rumor("Location/t0", 8, "old")
    assert _pass_on(_world([old], day=8 + news.STALE_DAYS + 1), hi=8 + news.STALE_DAYS + 1)[1] == []


def test_this_rounds_own_rumours_are_passed_on_too_and_tales_grow_in_the_telling(monkeypatch):
    first = _rumor("Location/t0", 8, "fresh")
    _, kids = _pass_on(_world(), fresh=[first])
    assert len(kids) == 2
    monkeypatch.setitem(news.GARBLE, "True", ("Exaggerated", 1.0))
    _, kids = _pass_on(_world(), fresh=[first])
    assert {k["accuracy"] for k in kids} == {"Exaggerated"}


def _letter_world(spy_trust=None, day=10):
    docs = [
        b.entity("Faction", "Crown", uid="crown", headquarters="Location/t0"),
        b.entity("Faction", "Guild", uid="guild", headquarters="Location/far"),
        b.entity("Character", "Queen", uid="queen", location="Location/t0", faction="Faction/crown"),
        b.entity("Character", "Envoy", uid="envoy", location="Location/t4"),
        b.entity("Company", "Eyes", uid="eyes", company_kind="spies", faction="Faction/guild", location="Location/t4"),
    ]
    if spy_trust is not None:
        docs.append(b.relationship("Faction/guild", "Faction/crown", spy_trust, "ally"))
    return _world(docs, day)


INTENT = {"agent_id": "Character/queen", "action": "send_letter", "target_id": "Character/envoy",
          "message": "Come home at once.", "about_id": "Event/fire", "reasoning": "She needs him."}


def _send(w, intents=(INTENT,), lo=10):
    m = Mutator(w, "test", ("t", 0))
    reps = news.send_letters(m, w, Travel(w), list(intents), lo, 1, 0)
    return m, reps


def _knows(m, who, fact):
    return [d for d in m.docs() if d["@type"] == "EpistemicEdge" and d["agent_id"] == who
            and d["fact_or_event_id"] == fact]


def test_a_letter_takes_a_couriers_ride_and_tells_its_reader(monkeypatch):
    monkeypatch.setattr(news, "INTERCEPT", 0.0)
    w = _letter_world()
    m, [rep] = _send(w)
    ev = m.cur(rep["event"])
    days = Travel(w).days("Location/t0", "Location/t4", "horse")
    assert days >= 1 and ev["in_world_start"] == 10 + days == rep["day"]
    assert ev["event_type"] == "letter" and ev["visibility"] == "secret" and ev["location"] == "Location/t4"
    assert ev["actors"] == ["Character/queen"] and ev["targets"] == ["Character/envoy"]
    assert "Come home at once." in ev["summary"]
    assert _knows(m, "Character/queen", ev["@id"])[0]["in_world_start"] == 10
    assert _knows(m, "Character/envoy", ev["@id"])[0]["in_world_start"] == 10 + days
    assert _knows(m, "Character/envoy", "Event/fire")  # and of what it tells
    # nobody else moves: the sender stays home
    assert not [d for d in m.docs() if d["@type"] == "PresenceEdge"]


def test_spies_in_its_town_may_read_or_keep_a_letter(monkeypatch):
    monkeypatch.setattr(news, "INTERCEPT", 1.0)
    monkeypatch.setattr(news, "STOLEN", 0.0)
    m, [rep] = _send(_letter_world())
    assert rep["letter"]["intercepted_by"] == ["Faction/guild"] and not rep["letter"]["stolen"]
    assert _knows(m, "Faction/guild", rep["event"]) and _knows(m, "Faction/guild", "Event/fire")
    assert _knows(m, "Character/envoy", rep["event"])  # read on the way, still delivered
    assert "Read on the way by Guild's spies" in m.cur(rep["event"])["summary"]

    monkeypatch.setattr(news, "STOLEN", 1.0)
    m, [rep] = _send(_letter_world())
    assert rep["letter"]["stolen"] and not _knows(m, "Character/envoy", rep["event"])
    assert _knows(m, "Faction/guild", rep["event"])

    # a friend of the sender's side leaves it alone
    m, [rep] = _send(_letter_world(spy_trust=80))
    assert rep["letter"]["intercepted_by"] == [] and _knows(m, "Character/envoy", rep["event"])


def test_letters_go_only_to_people_and_factions():
    for bad in ("Location/t4", "Character/queen", "Character/nobody"):
        assert _send(_letter_world(), [{**INTENT, "target_id": bad}])[1] == []


def test_an_intent_to_write_to_a_place_is_downgraded():
    from simulation.engine import _validate_intent
    from simulation.models import AgentIntentLLM
    w = _letter_world(day=10)
    raw = AgentIntentLLM(action="send_letter", target_id="Location/t4", reasoning="x", message="hi")
    monkey = w.known_ids  # the queen knows her own town
    intent, violation = _validate_intent(raw, "Character/queen", w, 0)
    assert intent.action == "observe" and intent.message is None and violation
    ok = AgentIntentLLM(action="send_letter", target_id="Character/envoy", reasoning="x", message="hi",
                        about_id="Event/nothing")
    w.known_ids = lambda a: monkey(a) | {"Character/envoy"}
    intent, _ = _validate_intent(ok, "Character/queen", w, 0)
    assert intent.action == "send_letter" and intent.message == "hi" and intent.about_id is None


@pytest.mark.parametrize("action", ["negotiate", "attack"])
def test_other_actions_carry_no_letter(action):
    from simulation.engine import _validate_intent
    from simulation.models import AgentIntentLLM
    w = _letter_world()
    raw = AgentIntentLLM(action=action, target_id=None, reasoning="x", message="stray", about_id="Event/fire")
    intent, _ = _validate_intent(raw, "Character/queen", w, 0)
    assert intent.message is None and intent.about_id is None


def test_hops_read_back_from_the_store_as_text_still_count():
    """TerminusDB returns integers as text: `normalize` must turn every schema integer back into a number (a passed-on
    rumour's ``"hops": "1"`` broke the next round's ``onward``)."""
    from graph.schema import INT_FIELDS, normalize
    assert {"hops", "in_world_start", "due_day"} <= INT_FIELDS
    rumour = normalize({"@type": "Rumor", "@id": "Rumor/r", "hops": "1", "in_world_start": "12"})
    assert rumour["hops"] == 1 and rumour["in_world_start"] == 12
