"""The party crossing to another world (graph.crossing): pure, no database."""
from graph import builders as b
from graph.crossing import arrive, cross, leave
from graph.world import WorldView

P = "Faction/the-company"


def _world():
    docs = [
        b.entity("Faction", "The Company", uid="the-company", is_party=True, headquarters="Location/spire"),
        b.entity("Location", "Titan's Spire", uid="spire"),
        b.entity("Location", "Nighthaven", uid="nighthaven"),
        b.entity("Character", "Verkhus", uid="verkhus", faction=P, location="Location/spire"),
        b.entity("Character", "Kit", uid="kit", faction=P, location="Location/spire"),
        b.entity("Character", "Bruni", uid="bruni", faction=P, location="Location/nighthaven"),
        b.entity("Character", "Aleric", uid="aleric", location="Location/nighthaven"),
        b.entity("Item", "Staff of the Fulminating Grove", uid="staff", location="Location/spire"),
        b.control("Character/kit", "OWNS", "Item/staff"),
        b.relationship("Character/kit", "Character/verkhus", 60, "friend"),
        b.relationship("Character/kit", "Character/bruni", 80, "friend"),
        b.relationship("Character/aleric", "Character/kit", 30, "ally"),
        b.knows("Character/kit", "Item/staff"),
        b.knows("Character/kit", "Location/nighthaven"),
        b.knows("Character/aleric", "Character/kit"),
        b.desire("Character/verkhus", "WANTS", target="Character/kit", priority=0.5),
        b.goal("Character/kit", "Master the storm", priority=0.6, segments=4, uid="kit-storm"),
        b.goal("Character/kit", "Free Aleric", priority=0.6, segments=4, target="Character/aleric", uid="kit-aleric"),
    ]
    return WorldView(docs, 10)


def test_those_who_leave_end_in_the_old_world_and_others_remember_them():
    w = _world()
    docs, ev = leave(w, P, ["Character/verkhus", "Character/kit", "Character/bruni"], 10, place="Location/spire")
    by = {d["@id"]: d for d in docs}
    for gone in (P, "Character/verkhus", "Character/kit", "Character/bruni", "Item/staff"):
        assert by[gone]["in_world_end"] == 10 and by[gone]["ended_by_event"] == ev["@id"]
    assert ev["location"] == "Location/spire" and ev["targets"]
    assert "Character/aleric" not in by and "Location/nighthaven" not in by
    ended = {d["@id"] for d in docs if d.get("in_world_end") == 10}
    assert any(d.get("from_id") == "Character/aleric" for d in docs if d["@id"] in ended)  # their tie ends
    assert not any(d.get("agent_id") == "Character/aleric" for d in docs)  # what Aleric knew of Kit stays
    after = WorldView([*w.all.values(), *docs], 11)
    assert after.party is None and after.get("Character/aleric")


def test_some_leaving_leaves_the_party_behind():
    docs, _ = leave(_world(), P, ["Character/bruni"], 10)
    assert P not in {d["@id"] for d in docs}


def test_those_who_arrive_come_with_their_things_and_each_other():
    w = _world()
    docs, ev = arrive(w, P, ["Character/verkhus", "Character/kit"], "Location/neverwinter", 400,
                      items=[{"name": "Key of Law", "holder": "Character/kit", "description": "A humming brass gear."}])
    by = {d["@id"]: d for d in docs}
    assert by["Character/kit"]["location"] == "Location/neverwinter" and by["Character/kit"]["faction"] == P
    assert "headquarters" not in by[P] and "location" not in by["Item/staff"]
    assert all(d["in_world_start"] == 400 for d in docs if d["@type"] != "Event")
    assert "Character/bruni" not in by and "Character/aleric" not in by
    rels = [d for d in docs if d["@type"] == "RelationshipEdge"]
    assert [(r["from_id"], r["to_id"]) for r in rels] == [("Character/kit", "Character/verkhus")]
    know = {(d["agent_id"], d["fact_or_event_id"]) for d in docs if d["@type"] == "EpistemicEdge"}
    assert ("Character/kit", "Item/staff") in know and ("Character/kit", "Location/nighthaven") not in know
    assert any(d["@type"] == "DesireEdge" for d in docs)
    goals = {d["name"] for d in docs if d["@type"] == "Goal"}
    assert goals == {"Master the storm"}  # the one about Aleric stays behind
    key = next(d for d in docs if d.get("name") == "Key of Law")
    assert any(d["@type"] == "ControlEdge" and d["from_id"] == "Character/kit" and d["target_id"] == key["@id"]
               for d in docs)
    assert ev["location"] == "Location/neverwinter" and ev["in_world_start"] == 400
    refs = [v for d in docs for v in d.values() if isinstance(v, str) and v.startswith(("Character/", "Location/"))]
    assert "Location/spire" not in refs and "Location/nighthaven" not in refs


def test_only_the_party_crosses():
    import pytest
    with pytest.raises(ValueError):
        leave(_world(), P, ["Character/aleric"], 10)


class _Store:
    def __init__(self, docs):
        self.docs, self.writes = docs, []

    def all_documents(self, branch, commit=None):
        return list(self.docs)

    def upsert(self, docs, branch, message):
        self.writes.append(message)


def test_a_refused_crossing_writes_neither_world():
    import pytest
    src = _Store(list(_world().all.values()))
    dst = _Store([b.entity("Location", "Neverwinter", uid="neverwinter")])
    with pytest.raises(ValueError):  # Aleric isn't in the party: nothing may arrive before that's found out
        cross(src, dst, P, going=["Character/kit", "Character/aleric"], arriving=["Character/kit"],
              at="Location/neverwinter")
    assert src.writes == [] and dst.writes == []
    cross(src, dst, P, going=["Character/kit"], arriving=["Character/kit"], at="Location/neverwinter")
    assert len(src.writes) == 1 and len(dst.writes) == 1
