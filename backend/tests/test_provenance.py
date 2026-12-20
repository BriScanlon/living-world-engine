"""Why it happened (#248): the Briefing's reasons and rumour trails (graph.briefing), and where in the notes an ingest
preview's facts came from (ingestion.review). Pure: no database."""
from graph.briefing import intent_for, trail_of, why_of
from graph.world import WorldView
from ingestion.review import apply, names_of, source_lines

DOCS = {
    "Character/vane": {"@type": "Character", "@id": "Character/vane", "name": "Lord Vane"},
    "Location/docks": {"@type": "Location", "@id": "Location/docks", "name": "Greywater Docks"},
    "Location/mill": {"@type": "Location", "@id": "Location/mill", "name": "Millford"},
    "Event/raid": {"@type": "Event", "@id": "Event/raid", "name": "The party burns a warehouse"},
    "Goal/hold": {"@type": "Goal", "@id": "Goal/hold", "name": "Hold the docks"},
    "EpistemicEdge/a": {"@type": "EpistemicEdge", "@id": "EpistemicEdge/a", "agent_id": "Character/vane",
                        "fact_or_event_id": "Location/docks", "kind": "KNOWS", "confidence": 1.0, "in_world_start": 0},
    "EpistemicEdge/b": {"@type": "EpistemicEdge", "@id": "EpistemicEdge/b", "agent_id": "Character/vane",
                        "fact_or_event_id": "Event/raid", "kind": "BELIEVES", "confidence": 0.6, "in_world_start": 12},
    "EpistemicEdge/late": {"@type": "EpistemicEdge", "@id": "EpistemicEdge/late", "agent_id": "Character/vane",
                           "fact_or_event_id": "Location/mill", "kind": "KNOWS", "confidence": 1.0, "in_world_start": 30},
}
name = lambda i: (DOCS.get(i) or {}).get("name", i) if i else None  # noqa: E731
EV = {"@id": "Event/seal", "actors": ["Character/vane"], "targets": ["Location/docks", "Location/mill"],
      "caused_by": "Event/raid", "in_world_start": 13}
INTENTS = [
    {"agent_id": "Character/vane", "action": "observe", "target_id": None, "responding_to": None, "round": 0,
     "reasoning": "Wait and see."},
    {"agent_id": "Character/vane", "action": "fortify", "target_id": "Location/docks", "responding_to": "Event/raid",
     "advances_goal_id": "Goal/hold", "round": 1, "reasoning": "The fire was no accident."},
]


def test_an_event_is_explained_by_its_actors_intent_and_what_they_knew_that_day():
    assert intent_for(EV, INTENTS)["action"] == "fortify"
    why = why_of(EV, INTENTS, DOCS, name)
    assert why["agent"] == {"id": "Character/vane", "name": "Lord Vane"}
    assert why["reasoning"] == "The fire was no accident." and why["goal"]["name"] == "Hold the docks"
    assert why["answering"] == {"id": "Event/raid", "title": "The party burns a warehouse"}
    # the docks (known from day 0) and the raid (believed from day 12); not Millford, learned only on day 30
    assert [(k["name"], k["kind"]) for k in why["knew"]] == [("Greywater Docks", "KNOWS"),
                                                           ("The party burns a warehouse", "BELIEVES")]


def test_an_event_with_no_intent_or_cause_has_no_why():
    assert why_of({"@id": "Event/x", "actors": ["Character/nobody"], "in_world_start": 3}, INTENTS, DOCS, name) is None
    # an intent with no target still explains an event that answers nothing, as before
    assert intent_for({"actors": ["Character/vane"], "targets": []}, INTENTS)["action"] == "observe"


def test_a_passed_on_rumour_shows_the_towns_it_came_through():
    docs = {
        "Rumor/1": {"@id": "Rumor/1", "location": "Location/docks", "in_world_start": 13},
        "Rumor/2": {"@id": "Rumor/2", "location": "Location/mill", "in_world_start": 15, "heard_from": "Rumor/1", "hops": 1},
        "Rumor/3": {"@id": "Rumor/3", "location": "Location/x", "in_world_start": 17, "heard_from": "Rumor/2", "hops": 2},
    }
    assert trail_of(docs["Rumor/1"], docs, name) == []
    trail = trail_of(docs["Rumor/3"], docs, name)
    assert [(t["place"]["name"], t["day"]) for t in trail] == [("Greywater Docks", 13), ("Millford", 15)]
    docs["Rumor/1"]["heard_from"] = "Rumor/3"  # a loop never hangs
    assert len(trail_of(docs["Rumor/3"], docs, name)) == 2


NOTE = """---
type: npc
faction: "[[The Ashen Guild]]"
---
Mother Hesk runs a soup kitchen by the water.
She owes [[Ma Grubb]] money and meets her at the steps.

Ma Grubb keeps the ledger."""


def test_preview_facts_point_at_the_lines_that_name_them():
    hesk = {"@type": "Character", "@id": "Character/hesk", "name": "Mother Hesk", "aliases": ["Hesk"]}
    grubb = {"@type": "Character", "@id": "Character/grubb", "name": "Ma Grubb"}
    docs = {d["@id"]: d for d in (hesk, grubb)}
    edge = {"@type": "RelationshipEdge", "@id": "RelationshipEdge/x", "from_id": "Character/hesk", "to_id": "Character/grubb"}
    assert [n["n"] for n in source_lines(NOTE, names_of(hesk, docs.get))] == [5]
    assert [n["n"] for n in source_lines(NOTE, names_of(grubb, docs.get))] == [6, 8]
    # an edge: the line naming both ends
    assert names_of(edge, docs.get) == ["Mother Hesk", "Ma Grubb"]
    assert [n["n"] for n in source_lines(NOTE, ["Mother Hesk", "Ma Grubb", "Hesk"])] == [5]
    assert source_lines(NOTE, ["Nobody Here"]) == [] and source_lines(NOTE, []) == []
    assert source_lines(NOTE, ["the ashen guild"])[0]["text"] == 'faction: "[[The Ashen Guild]]"'


def test_a_renamed_thing_keeps_the_name_it_was_read_as():
    planned = [{"@type": "Character", "@id": "Character/mother-hesk", "uid": "mother-hesk", "name": "Mother Hesk"}]
    out = apply(planned, WorldView([]), rename={"Character/mother-hesk": "Mother Hesk Varrow"})
    assert out[0]["name"] == "Mother Hesk Varrow" and out[0]["aliases"] == ["Mother Hesk"]
    same = apply(planned, WorldView([]), rename={"Character/mother-hesk": "Mother Hesk"})
    assert "aliases" not in same[0]
