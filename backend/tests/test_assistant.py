"""The DM assistant (assistant/): look-ups, changes tried on a draft and saved only as the DM ticks them."""
import time
import uuid

import pytest

from assistant import chat, tools
from assistant.chat import AssistantTurn, ToolCall
from config import Settings
from graph.seed import seed
from graph.store import GraphStore
from graph.world import WorldView

GREYWATER, SELA, HOLLIS = "Location/greywater", "Character/sela-marrow", "Character/captain-hollis-brand"


@pytest.fixture(scope="module")
def store():
    s = Settings(terminusdb_db=f"lwe_test_{uuid.uuid4().hex[:8]}", mock_llm=True)
    st = GraphStore(s)
    try:
        st.ping()
    except Exception:
        pytest.skip("TerminusDB not reachable")
    seed(st, reset=True)
    yield st
    st._root().delete_database(st.db, team=st.team, force=True)


def world(store):
    docs = store.all_documents("main")
    return WorldView(docs, WorldView(docs).today())


def script(monkeypatch, turns):
    """The model, as a list of replies: each is AssistantTurn; ``seen`` keeps the payloads it was given."""
    seen = []

    def ask(payload):
        seen.append(payload)
        return turns.pop(0)
    monkeypatch.setattr(chat, "_ask", ask)
    return seen


def ask(store, c, text):
    chat.send(store, c, text)
    for _ in range(200):
        if c.status != "thinking":
            return c
        time.sleep(0.05)
    raise AssertionError("the assistant never answered")


def test_a_question_is_answered_from_the_cards(store, monkeypatch):
    seen = script(monkeypatch, [
        AssistantTurn(calls=[ToolCall(tool="find", args={"query": "Sela"})]),
        AssistantTurn(calls=[ToolCall(tool="look", args={"id": SELA})]),
        AssistantTurn(reply="Sela Marrow runs the Ashen Guild."),
    ])
    c = ask(store, chat.start(store, "dm"), "Who is Sela?")
    assert c.status == "idle" and c.messages[-1] == {"role": "assistant", "text": "Sela Marrow runs the Ashen Guild."}
    assert seen[1]["steps"][0]["answer"]["result"][0]["id"] == SELA
    card = seen[2]["steps"][1]["answer"]["result"]
    assert card["name"] == "Sela Marrow" and card["type"] == "Character" and "desires" in card
    assert [s["what"] for s in c.messages[0]["steps"]] == ["Looked for “Sela”", "Read the card of sela marrow"]
    assert c.proposals == []


def test_changes_wait_for_the_dm_and_build_on_each_other(store, monkeypatch):
    before = store.log("main", 1)[0]["commit"]
    seen = script(monkeypatch, [
        AssistantTurn(calls=[
            ToolCall(tool="add", args={"type": "Location", "fields": {"name": "The Anvil", "location_type": "shop",
                                                                      "parent": GREYWATER}}),
        ]),
        # the smith goes inside the new smithy: the draft already has it
        AssistantTurn(calls=[
            ToolCall(tool="add", args={"type": "Character", "fields": {"name": "Dorn Ironhand", "species": "dwarf",
                                                                       "location": "Location/x"}}),
            ToolCall(tool="tie", args={"a": HOLLIS, "b": SELA, "trust": -60, "label": "enemy"}),
        ]),
        AssistantTurn(reply="Proposed a smithy and Hollis's grudge."),
    ])
    c = ask(store, chat.start(store, "dm"), "Add a smithy in Greywater; Hollis hates Sela")
    smithy = seen[1]["steps"][0]["answer"]["id"]
    assert smithy.startswith("Location/the-anvil")
    # the made-up place id is refused, as the card would refuse it; the model sees why
    err = seen[2]["steps"][1]["answer"]
    assert not err["ok"] and "location" in err["error"]
    assert [p["summary"] for p in c.proposals] == ["Added The Anvil in Greywater",
                                                   "Edited Captain Hollis Brand: feelings for Sela Marrow"]
    # each proposal names what it touches, so the page can link them to their cards
    assert {"id": smithy, "name": "The Anvil"} in c.proposals[0]["refs"]
    assert {"Captain Hollis Brand", "Sela Marrow"} <= {r["name"] for r in c.proposals[1]["refs"]}
    assert not any(r["id"].split("/")[0].endswith("Edge") for p in c.proposals for r in p["refs"])
    assert store.log("main", 1)[0]["commit"] == before  # nothing in canon yet
    assert smithy not in world(store).all

    # a later message builds on the draft: the smith inside the new smithy
    script(monkeypatch, [
        AssistantTurn(calls=[ToolCall(tool="add", args={"type": "Character", "fields": {
            "name": "Dorn Ironhand", "species": "dwarf", "location": smithy}})]),
        AssistantTurn(reply="And its smith."),
    ])
    ask(store, c, "Who runs it? A dwarf.")
    assert len(c.proposals) == 3 and c.proposals[2]["summary"].startswith("Added Dorn Ironhand in The Anvil")

    # saving only the smithy and the smith: one commit each; the tie is dropped
    out = chat.save(store, c, [1, 3])
    assert out["saved"] == [1, 3] and out["failed"] is None
    assert [p["status"] for p in c.proposals] == ["saved", "skipped", "saved"]
    w = world(store)
    dorn = next(x for x in w.of_type("Character") if x["name"] == "Dorn Ironhand")
    assert dorn["location"] == smithy and w.get(smithy)["parent"] == GREYWATER
    assert not [e for e in w.relationships_of(HOLLIS) if e["to_id"] == SELA and e.get("label") == "enemy"]
    log = [x["message"] for x in store.log("main", 2)]
    assert log == ["[dm] Added Dorn Ironhand in The Anvil", "[dm] Added The Anvil in Greywater"]


def test_saving_stops_when_what_a_change_needs_was_left_out(store, monkeypatch):
    seen = []
    turns = [AssistantTurn(calls=[ToolCall(tool="add", args={"type": "Location", "fields": {
        "name": "Mill House", "location_type": "building", "parent": GREYWATER}})]),
             AssistantTurn(calls=[ToolCall(tool="knows", args={"agent": SELA, "fact": "NEW", "kind": "BELIEVES"})]),
             AssistantTurn(reply="ok")]

    def ask_(payload):  # the model uses the id the add gave back
        seen.append(payload)
        t = turns.pop(0)
        for call in t.calls:
            if call.args.get("fact") == "NEW":
                call.args["fact"] = payload["steps"][0]["answer"]["id"]
        return t
    monkeypatch.setattr(chat, "_ask", ask_)
    c = chat.start(store, "dm")
    ask(store, c, "Sela only half-believes in the new mill house")
    assert len(c.proposals) == 2
    out = chat.save(store, c, [2])  # her knowing of a place that was never made
    assert out["saved"] == [] and out["failed"]["n"] == 2
    assert c.proposals[0]["status"] == "skipped" and c.proposals[1]["status"] == "failed"


def test_a_world_that_moved_on_is_saved_only_when_asked(store, monkeypatch):
    script(monkeypatch, [AssistantTurn(calls=[ToolCall(tool="tie", args={"a": SELA, "b": HOLLIS, "trust": 20,
                                                                          "label": "rival"})]),
                         AssistantTurn(reply="ok")])
    c = ask(store, chat.start(store, "dm"), "Sela respects Hollis a little")
    from graph.edit import edit
    edit(store, HOLLIS, {"description": "Grizzled."})  # the DM edits a card meanwhile
    with pytest.raises(LookupError):
        chat.save(store, c, [1])
    assert chat.save(store, c, [1], force=True)["saved"] == [1]


def test_conversations_are_their_owners_and_their_worlds(store):
    c = chat.start(store, "alice")
    with pytest.raises(KeyError):
        chat.get(c.id, "bob", store.db)
    with pytest.raises(ValueError):
        chat.get(c.id, "alice", "another_world")


def test_mock_mode_looks_names_up(store):
    c = ask(store, chat.start(store, "dm"), "What does Sela Marrow want?")
    assert c.status == "idle" and "Sela Marrow (character" in c.messages[-1]["text"] and c.proposals == []


def test_the_draft_never_writes_to_canon(store):
    d = tools.Draft(store)
    before = store.log("main", 1)[0]["commit"]
    tools.apply(d, "edit", {"id": SELA, "changes": {"description": "Changed in the draft."}}, d.world().day)
    assert d.get(SELA)["description"] == "Changed in the draft."
    assert store.get(SELA)["description"] != "Changed in the draft."
    assert store.log("main", 1)[0]["commit"] == before


def test_the_routes(store, monkeypatch):
    from fastapi import HTTPException

    from api import routes
    monkeypatch.setattr(routes, "_store", lambda: store)
    script(monkeypatch, [AssistantTurn(calls=[ToolCall(tool="edit", args={"id": SELA, "changes": {
        "description": "Smells of ash."}})]), AssistantTurn(reply="Done.")])
    c = routes.assistant_start()
    routes.assistant_send(c["id"], routes.AssistantMessage(text="Sela smells of ash"))
    for _ in range(200):
        c = routes.assistant_get(c["id"])
        if c["status"] != "thinking":
            break
        time.sleep(0.05)
    assert c["proposals"][0]["summary"] == "Edited Sela Marrow: description" and "args" not in c["proposals"][0]
    assert c["proposals"][0]["refs"][0]["name"] == "Sela Marrow"
    with pytest.raises(HTTPException) as e:
        routes.assistant_save(c["id"], routes.AssistantSave(chosen=[]))
    assert e.value.status_code == 400
    assert routes.assistant_save(c["id"], routes.AssistantSave(chosen=[1]))["saved"] == [1]
    assert store.get(SELA)["description"] == "Smells of ash."
    with pytest.raises(HTTPException) as e:
        routes.assistant_get("nope")
    assert e.value.status_code == 404


def test_a_long_card_is_shortened_whole_not_cut_mid_way():
    import json
    from assistant.chat import RESULT_CHARS, _clip, _size
    card = {"ok": True, "result": {"id": "Character/x", "name": "X", "description": "words " * 400,
                                   "knows_of": [{"id": f"Location/p{i}", "name": f"Place {i}"} for i in range(200)],
                                   "feels": [{"about": {"id": "Faction/f", "name": "F"}, "trust": 0.5}] * 60}}
    out = _clip(card)
    assert _size(out) <= RESULT_CHARS
    json.loads(json.dumps(out))  # still whole
    r = out["result"]
    assert r["description"] == card["result"]["description"]  # lists give way before the text
    assert r["knows_of_more"] == 200 - len(r["knows_of"]) and r["knows_of"][0]["id"] == "Location/p0"
    small = {"ok": True, "result": {"id": "Character/y", "name": "Y"}}
    assert _clip(small) == small
