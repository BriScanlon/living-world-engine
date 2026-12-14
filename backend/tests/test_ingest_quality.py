"""What a note writes: the right things linked to the right entities, events kept, and the DM's edits left alone.
Runs the whole planning step (``plan_source``) on a small world with the model's reply faked: no database."""
import pytest

from graph.world import WorldView
from ingestion import extract as ex
from ingestion import pipeline
from ingestion.extract import ExtractedEdge, ExtractedEvent, ExtractedNode, ExtractionResult, ability_names, is_sheet
from ingestion.pipeline import Source, describe, plan_source
from ingestion.resolution import EntityResolver, is_generic


def _doc(t, name, *aliases, end=None, **kw):
    uid = name.lower().replace(" ", "-").replace("'", "")
    return {"@type": t, "@id": f"{t}/{uid}", "uid": uid, "name": name, "aliases": list(aliases),
            "in_world_start": 0, "in_world_end": end, **kw}


BRAND = _doc("Character", "Captain Hollis Brand", role="harbour captain")
TAMSIN = _doc("Character", "Tamsin Reed", role="smuggler")
WENNA = _doc("Character", "Wenna Tull")
GUILD = _doc("Faction", "The Ashen Guild")
VARN = _doc("Faction", "Kingdom of Varn")
BRIDGE = _doc("Location", "Millford Bridge")
GATE = _doc("Location", "Millford Gatehouse")
HUNGER = _doc("Character", "Hunger", end=0)  # an idea a past ingest made into a person; the DM removed it
SAW = {"@type": "EpistemicEdge", "@id": "EpistemicEdge/old", "uid": "old", "agent_id": TAMSIN["@id"],
       "fact_or_event_id": HUNGER["@id"], "kind": "KNOWS", "confidence": 1.0, "in_world_start": 0, "in_world_end": 0}
RIVALS = {"@type": "RelationshipEdge", "@id": "RelationshipEdge/dm", "uid": "dm", "from_id": TAMSIN["@id"],
          "to_id": GUILD["@id"], "trust_score": -60, "label": "sworn enemy", "in_world_start": 0, "in_world_end": None}


@pytest.fixture
def world():
    return WorldView([BRAND, TAMSIN, WENNA, GUILD, VARN, BRIDGE, GATE, HUNGER, SAW, RIVALS])


@pytest.fixture
def model(monkeypatch):
    """The model's reply, set by each test; the real path (grounding included) runs around it."""
    from config import get_settings
    reply = {"result": ExtractionResult(), "sent": []}

    def fake(chunk, known, catalogue=None, note=None):
        reply["sent"].append({"known": known, "note": note})
        return reply["result"]

    monkeypatch.setenv("MOCK_LLM", "false")
    get_settings.cache_clear()
    monkeypatch.setattr(ex, "llm_extract", fake)
    yield reply
    get_settings.cache_clear()


def _plan(world, text, name="note.md", day=None, session=False):
    gb, _ = plan_source(world, Source(name=name, kind="markdown", text=text, is_session=session), text, day)
    return gb


def _written(gb, t):
    return [d for d in gb.pending.values() if d["@type"] == t]


# ------------------------------------------------------------------------------------------------- linking
def test_short_names_titles_and_realms_link_to_what_the_note_means():
    r = EntityResolver([BRAND, TAMSIN, WENNA, GUILD, VARN, BRIDGE, GATE])
    near = [BRIDGE["@id"], BRAND["@id"]]
    assert r.resolve("the Bridge", near=near) == BRIDGE["@id"]
    assert r.resolve("the Captain", near=near) == BRAND["@id"]
    assert r.resolve("Varn") == VARN["@id"]
    assert r.resolve("Tamsin") == TAMSIN["@id"]  # the only character called Tamsin
    # no context: a bare title is nobody, and "Millford" alone fits the bridge and the gatehouse
    assert r.resolve("the Captain") is None
    assert r.resolve("Millford", near=[BRIDGE["@id"], GATE["@id"]]) is None
    assert is_generic("Wood Elf Assassin") and is_generic("the Militia") and not is_generic("Hollis Brand")


def test_a_note_links_its_short_names_and_makes_no_people_from_roles_or_ideas(world, model):
    model["result"] = ExtractionResult(
        nodes=[ExtractedNode(name="Bridge", type="Location"), ExtractedNode(name="Captain", type="Character"),
               ExtractedNode(name="Wood Elf Assassin", type="Character"),
               ExtractedNode(name="Grella Vint", type="Character", role="tollmaster")],
        edges=[ExtractedEdge(kind="WANTS", source="Grella Vint", target="Peace"),
               ExtractedEdge(kind="FEARS", source="Varn", target="Hunger"),
               ExtractedEdge(kind="RELATIONSHIP", source="Grella Vint", target="Captain", trust=40, label="reports to"),
               ExtractedEdge(kind="CONTROLS", source="Grella Vint", target="Peace")])
    gb = _plan(world, "Since Millford Bridge burned, Captain Hollis Brand holds the bridge. Grella Vint, the "
                      "tollmaster, wants peace and reports to the Captain. Varn fears hunger. A wood elf assassin "
                      "watches the Bridge.")
    assert [d["name"] for d in _written(gb, "Character")] == ["Grella Vint"]
    assert not _written(gb, "Location")  # "Bridge" is the Millford Bridge, not a new place
    desires = {(d["from_id"], d.get("target_id"), d.get("target_text")) for d in _written(gb, "DesireEdge")}
    assert desires == {("Character/grella-vint", None, "Peace"), (VARN["@id"], None, "Hunger")}  # words, not people
    rel = _written(gb, "RelationshipEdge")
    assert [(d["from_id"], d["to_id"]) for d in rel] == [("Character/grella-vint", BRAND["@id"])]
    assert not _written(gb, "ControlEdge")  # an idea can't be held


# ----------------------------------------------------------------------------------- the DM's edits stand
def test_what_the_dm_removed_stays_removed_and_lore_keeps_their_labels(world, model):
    model["result"] = ExtractionResult(
        edges=[ExtractedEdge(kind="KNOWS", source="Tamsin Reed", target="Hunger"),
               ExtractedEdge(kind="RELATIONSHIP", source="Tamsin Reed", target="The Ashen Guild", trust=-20,
                             label="oppose")])
    gb = _plan(world, "Tamsin Reed knows about Hunger and opposes the Ashen Guild.")
    assert HUNGER["@id"] not in gb.pending and SAW["@id"] not in gb.pending
    assert not _written(gb, "EpistemicEdge") and not _written(gb, "RelationshipEdge")
    # session notes may change a relationship
    gb = _plan(world, "Tamsin Reed now merely opposes the Ashen Guild.", session=True, day=3)
    rel = _written(gb, "RelationshipEdge")
    assert {(d["label"], d.get("in_world_end")) for d in rel} == {("oppose", None), ("sworn enemy", 3)}


def test_the_model_only_fills_what_an_entity_lacks(world, model):
    model["result"] = ExtractionResult(nodes=[ExtractedNode(name="Captain Hollis Brand", type="Character",
                                                            role="militia captain", species="Human")])
    gb = _plan(world, "Captain Hollis Brand drills the militia.")
    assert gb.cur(BRAND["@id"])["role"] == "harbour captain"


# ---------------------------------------------------------------------------------------------- events
def test_events_are_kept_dated_and_known_by_those_in_them(world, model):
    model["result"] = ExtractionResult(events=[
        ExtractedEvent(name="The burning of Millford Bridge", summary="The Ashen Guild burned the bridge.",
                       actors=["The Ashen Guild"], targets=["Millford Bridge"], location="Millford Bridge", days_ago=2),
        ExtractedEvent(name="A deal", summary="Someone struck a deal.", actors=["Nobody We Know"])])
    gb = _plan(world, "Two days ago the Ashen Guild burned Millford Bridge. Someone struck a deal.", day=-3)
    burned, deal = sorted(_written(gb, "Event"), key=lambda d: d["name"])[::-1]
    assert burned["in_world_start"] == -5 and burned["actors"] == [GUILD["@id"]]
    assert burned["targets"] == [BRIDGE["@id"]] and burned["location"] == BRIDGE["@id"]
    assert deal["in_world_start"] == -3 and deal["actors"] == []  # no one invented
    knows = [(d["agent_id"], d["fact_or_event_id"]) for d in _written(gb, "EpistemicEdge")]
    assert knows == [(GUILD["@id"], burned["@id"])]
    row = describe(gb, burned)
    assert {k: row[k] for k in ("type", "id", "change", "text")} == {
        "type": "Event", "id": burned["@id"], "change": "new",
        "text": "The burning of Millford Bridge (day -5): The Ashen Guild burned the bridge."}
    assert set(row["needs"]) <= set(gb.pending)  # the new things it goes with, for the review's unticking


def test_lore_from_before_day_0_starts_then(world, model):
    model["result"] = ExtractionResult(nodes=[ExtractedNode(name="Grella Vint", type="Character")])
    gb = _plan(world, "Grella Vint came to Millford.", day=-4)
    assert gb.cur("Character/grella-vint")["in_world_start"] == -4
    gb = _plan(world, "Grella Vint came to Millford.", day=6)
    assert gb.cur("Character/grella-vint")["in_world_start"] == 0  # lore after day 0 is still timeless


# ------------------------------------------------------------------------------------- character sheets
SHEET = """# Tamsin Reed
Level 5 rogue. Armor Class 15, Hit Points 38, Proficiency Bonus +3.
STR 10 DEX 18 CON 12 INT 13 WIS 11 CHA 14

## Features
- Sneak Attack: 3d6 once a turn
- Cunning Action
- Uncanny Dodge

**Spells:** Mage Hand, Minor Illusion
**Languages:** Common, Thieves' Cant

## Gear
She carries the Saltglass Lantern and owes Wenna Tull money.
"""


def test_a_character_sheet_is_read_as_one_character(world, model):
    assert is_sheet(SHEET) and not is_sheet("Tamsin Reed wants the Saltglass Lantern.")
    assert {"sneak attack", "cunning action", "uncanny dodge", "mage hand", "minor illusion",
            "common", "thieves cant"} <= ability_names(SHEET)
    model["result"] = ExtractionResult(
        nodes=[ExtractedNode(name="Tamsin Reed", type="Character", species="Human", role="rogue"),
               ExtractedNode(name="Sneak Attack", type="Item"), ExtractedNode(name="Mage Hand", type="Item"),
               ExtractedNode(name="Saltglass Lantern", type="Item")],
        edges=[ExtractedEdge(kind="OWNS", source="Tamsin Reed", target="Saltglass Lantern"),
               ExtractedEdge(kind="OWNS", source="Tamsin Reed", target="Cunning Action"),
               ExtractedEdge(kind="RELATIONSHIP", source="Tamsin Reed", target="Wenna Tull", trust=-10, label="debt")])
    gb = _plan(world, SHEET, name="Tamsin.md")
    assert model["sent"][0]["note"] == {"about": "Tamsin Reed", "type": "Character", "kind": "character sheet"}
    assert [d["name"] for d in _written(gb, "Item")] == ["Saltglass Lantern"]
    owns = [(d["from_id"], d["target_id"]) for d in _written(gb, "ControlEdge")]
    assert owns == [(TAMSIN["@id"], "Item/saltglass-lantern")]
    assert gb.cur(TAMSIN["@id"])["species"] == "Human"
    assert "SHEET" not in pipeline.__dict__  # the sheet prompt lives with the model call


def test_the_sheet_prompt_and_note_reach_the_model(monkeypatch):
    seen = {}

    class Fake:
        def structured(self, system, user, schema, **kw):
            seen["system"], seen["user"] = system, user
            return schema()

    from llm import client
    monkeypatch.setattr(client, "get_llm", lambda: Fake())
    ex.llm_extract("text", [{"name": "Tamsin Reed", "type": "Character"}], None,
                   {"about": "Tamsin Reed", "kind": "character sheet"})
    assert "CHARACTER SHEET" in seen["system"] and '"NOTE"' in seen["user"]
    ex.llm_extract("text", [])
    assert "CHARACTER SHEET" not in seen["system"] and '"NOTE"' not in seen["user"]


def test_a_relationship_label_without_a_number_still_says_how_warm():
    from ingestion.pipeline import trust_from
    assert trust_from("trusts") == 40 and trust_from("sworn to") == 40
    assert trust_from("rival") == -40 and trust_from("distrusts") == -40 and trust_from("opposes") == -40
    assert trust_from("employer") == 0 and trust_from(None) == 0


# ------------------------------------------------------------------------- research notes: citations, offices
NOTE = """The docks are lawless [Source, 12, 40, 41] and the Steward takes bribes [3-5]. The Ashen Guild burned the
Millford Bridge [Source, 77, 80]. The Guild could perhaps buy the watch [9, 10].

| Dock Post            | Duties                          |
| -------------------- | ------------------------------- |
| **Harbour Warden/Exciseman**   | Collects the tolls.   |
"""


def test_citations_are_not_days_and_tables_lose_their_padding():
    t = ex.tidy_text(NOTE)
    assert "[" not in t.replace("[[", "") and "77" not in t and "3-5" not in t
    assert "| Dock Post | Duties |" in t and "| --- | --- |" in t
    assert ex.tidy_text("Seen [here](http://x) and [[Tamsin Reed]].") == "Seen [here](http://x) and [[Tamsin Reed]]."


def test_offices_plans_and_untimed_days_are_dropped(world, model):
    model["result"] = ExtractionResult(
        nodes=[ExtractedNode(name="Harbour Warden/Exciseman", type="Character"),
               ExtractedNode(name="Keeper Hollow (Warden of the Docks)", type="Character"),
               ExtractedNode(name="Warden of the Docks", type="Character")],
        edges=[ExtractedEdge(kind="CONTROLS", source="The Ashen Guild", target="Captain Hollis Brand")],
        events=[ExtractedEvent(name="The burning of Millford Bridge", summary="The Guild burned the bridge.",
                               actors=["The Ashen Guild"], days_ago=77),
                ExtractedEvent(name="elimination", summary="The guard may be eliminated.")])
    gb = _plan(world, NOTE + "Captain Hollis Brand serves the Ashen Guild. A Warden of the Docks keeps watch.")
    assert not _written(gb, "Character") and not _written(gb, "ControlEdge")
    (burned,) = _written(gb, "Event")
    assert burned["in_world_start"] == 0  # "[Source, 77, 80]" is a citation, not 77 days ago
