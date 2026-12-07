"""Replacing the wizard's invented version of a place with the DM's own lore (graph.lore), and the town plan and key
that follow the lore (atlas.service.place_lore / plan_key, atlas.townplan.lore_features)."""
from __future__ import annotations

from graph.lore import generated_at
from graph.world import WorldView

SETUP, INGEST = "setup/local", None  # the wizard's commits carry a setup/ source; lore is timeless (no source)


def doc(t: str, uid: str, src: str | None = SETUP, **kw) -> dict:
    return {"@id": f"{t}/{uid}", "@type": t, "uid": uid, "name": kw.pop("name", uid.replace("-", " ").title()),
            "in_world_start": 0, "source_session": src, **kw}


def world() -> WorldView:
    docs = [
        doc("Location", "saltmere", "import/azgaar-x", location_type="town", description="A harbour town."),
        doc("Location", "docks", parent="Location/saltmere", location_type="district"),
        doc("Location", "goose-inn", parent="Location/docks", location_type="tavern"),
        doc("Location", "gilded-stage", INGEST, parent="Location/saltmere", location_type="theater",
            description="A grand playhouse in the rich quarter."),
        doc("Faction", "party", is_party=True),
        doc("Character", "tamsin", faction="Faction/party", location="Location/docks"),
        doc("Faction", "gilded-guild", headquarters="Location/docks", description="Merchants who smuggle."),
        doc("Character", "fordmere", faction="Faction/gilded-guild", location="Location/docks", role="guildmaster"),
        doc("Faction", "silk-veils", INGEST, headquarters="Location/gilded-stage",
            description="Performers who double as spies; the city's slums are full of their urchins."),
        doc("Character", "madam-wren", INGEST, faction="Faction/silk-veils",
            location="Location/gilded-stage", role="leader"),
        doc("Goal", "seize-docks", owner="Faction/gilded-guild", target="Location/docks"),
        doc("Rumor", "blood", location="Location/goose-inn", text="Blood over the docks"),
        doc("Event", "arrival", location="Location/goose-inn", summary="The party arrives"),
        {**doc("RelationshipEdge", "r1", from_id="Character/fordmere", target_id="Faction/party", trust=10)},
        {**doc("EpistemicEdge", "k1", agent_id="Character/madam-wren", fact_or_event_id="Character/fordmere")},
    ]
    return WorldView(docs, 10)


def ids(refs) -> set[str]:
    return {d["@id"].split("/", 1)[1] for d in refs}


def test_only_what_the_wizard_invented_ends():
    found = generated_at(world(), "Location/saltmere")
    assert ids(found["places"]) == {"docks", "goose-inn"}  # not the town, not the DM's theater
    assert ids(found["people"]) == {"fordmere"}             # not the party's Tamsin, not Madam Wren
    assert ids(found["factions"]) == {"gilded-guild"}       # not the party, not the Silk Veils
    assert ids(found["goals"]) == {"seize-docks"}
    assert ids(found["rumors"]) == {"blood"}
    assert ids(found["links"]) == {"r1", "k1"}              # links to anything ending end with it
    assert "arrival" not in {d["@id"].split("/", 1)[1] for v in found.values() for d in v}  # events happened


def test_the_plan_and_its_key_follow_the_lore():
    from atlas.service import place_lore, plan_key
    from atlas.townplan import lore_features
    w = world()
    lore = place_lore(w, "Location/saltmere")
    assert "grand playhouse" in lore and "Madam Wren" in lore
    assert lore_features(lore)["shanty"] == ["slums", "urchins"]
    key = plan_key(w, "Location/saltmere")
    assert key[0] == {"id": "Location/docks", "name": "Docks", "kind": "district", "faction": "Gilded Guild",
                      "pin": None}  # districts first
    assert {"id": "Location/gilded-stage", "name": "Gilded Stage", "kind": "theater",
            "faction": "Silk Veils", "pin": None} in key
    assert lore_features("We keep watch; the cult's base is fortified.") == {}  # not walls, not a keep


def test_a_pin_counts_only_on_the_plan_it_was_set_on():
    from atlas.service import plan_key, plan_tag
    docs = list(world().all.values())
    link, other = "https://watabou.github.io/city-generator/?seed=1", "https://watabou.github.io/city-generator/?seed=2"
    docs = [{**d, "plan_pin": f"{plan_tag(link)}:0.25,0.6"} if d["@id"] == "Location/docks" else d for d in docs]
    pins = lambda l: {k["name"]: k["pin"] for k in plan_key(WorldView(docs, 10), "Location/saltmere", link=l)}  # noqa: E731
    assert pins(link)["Docks"] == [0.25, 0.6] and pins(link)["Goose Inn"] is None
    assert pins(other)["Docks"] is None  # a new population or seed draws other streets


def test_the_party_stands_in_what_is_left_when_its_place_ends():
    """The party arrived at the wizard's tavern; once that is replaced it is in the town around it."""
    from atlas import party
    docs = list(world().all.values())
    docs.append(doc("Event", "came", location="Location/goose-inn", actors=["Faction/party"], summary="Arrived"))
    gone = {"Location/goose-inn", "Location/docks"}
    docs = [{**d, "in_world_end": 5} if d["@id"] in gone else d for d in docs]
    assert party.view(WorldView(docs, 3)).where == "Location/goose-inn"   # before: at the tavern
    assert party.view(WorldView(docs, 6)).where == "Location/saltmere"  # after: in the town


def test_on_the_same_day_the_party_is_where_its_members_are():
    """Lore facts all start on day 0: a place the party has merely been to doesn't outrank where its members stand."""
    from atlas import party
    docs = list(world().all.values())
    docs.append({**doc("EpistemicEdge", "been", INGEST, agent_id="Faction/party", kind="KNOWS",
                       fact_or_event_id="Location/gilded-stage")})  # "gilded..." sorts after "docks"
    assert party.view(WorldView(docs, 0)).where == "Location/docks"  # Tamsin's location
