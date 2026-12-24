"""Fuller descriptions: ingestion adds what later passages say, agents see a clip, and descriptions are rewritten
from every passage of the sources naming a thing."""
from graph.world import WorldView, clip
from ingestion.describe import Description, describe, paragraphs, passages
from ingestion.pipeline import DESCRIPTION_MAX, add_description
from llm import mock


def test_a_later_passage_adds_to_a_description_instead_of_being_dropped():
    d = add_description(None, "A port town on the marsh.")
    assert d == "A port town on the marsh."
    d = add_description(d, "A port town on the marsh. Its docks rot in the fog.")
    assert d == "A port town on the marsh.\n\nIts docks rot in the fog."
    assert add_description(d, "its docks rot in the fog") == d  # nothing new
    assert add_description(d, "") == d
    assert add_description("x" * (DESCRIPTION_MAX - 5), "Something more to say.") == "x" * (DESCRIPTION_MAX - 5)


def test_agents_see_a_clipped_description():
    long = "First sentence here. " * 40
    assert clip(long, 300).endswith(".") and len(clip(long, 300)) <= 300
    assert clip("short", 300) == "short"
    assert clip("word " * 200, 50).endswith("…")
    docs = [{"@id": "Character/a", "@type": "Character", "name": "A", "description": long * 3, "location": "Location/x"},
            {"@id": "Location/x", "@type": "Location", "name": "X", "description": long}]
    ctx = WorldView(docs, 1).agent_context("Character/a")
    assert len(ctx["self"]["description"]) <= 1500
    assert all(len(k.get("description") or "") <= 300 for k in ctx["known_world"])


def test_passages_name_the_thing_as_a_whole_word_most_mentions_first():
    paras = paragraphs("# The marsh\n\nGreywater sits on the marsh. Greywater floods.\n\nThe Greywaterman is not it."
                       "\n\nVane rules from Vane Manor, west of Greywater.\n\nNothing here.")
    found = passages(paras, ["Greywater"])
    assert found[0].startswith("[The marsh] Greywater sits") and len(found) == 2
    under = passages(paragraphs("# Greywater\n\nIt floods each spring."), ["Greywater"])
    assert under == ["[Greywater] It floods each spring."]  # under its own heading, a paragraph is about it
    assert passages(paras, ["Gw"]) == []  # too short a name to match safely


class FakeStore:
    def __init__(self, docs):
        self.docs, self.saved = docs, []

    def all_documents(self, branch):
        return [dict(d) for d in self.docs]

    def upsert(self, docs, branch, message):
        self.saved.append((message, docs))
        return len(docs)


def test_descriptions_are_rewritten_from_the_sources_and_saved_in_batches():
    st = FakeStore([
        {"@id": "Location/greywater", "@type": "Location", "name": "Greywater", "description": "A town."},
        {"@id": "Character/vane", "@type": "Character", "name": "Lord Aldric Vane", "aliases": ["Vane"],
         "description": "A lord."},
        {"@id": "Item/lost", "@type": "Item", "name": "The Lost Crown"},
    ])
    paras = paragraphs("Greywater is a fog-bound port of five thousand souls on the marsh's edge.\n\n"
                       "Vane rules it from Vane Manor and owes the Ashen Guild more than he can pay.")
    out = describe(st, paras, resolve=lambda s, u: mock.describe(u), workers=1)
    assert out["things"] == 2 and out["written"] == 2  # the crown isn't in the sources
    (msg, docs), = st.saved
    assert msg.startswith("[dm] Descriptions from sources")
    by = {d["@id"]: d["description"] for d in docs}
    assert by["Location/greywater"].startswith("A town. Greywater is a fog-bound port")
    assert "owes the Ashen Guild" in by["Character/vane"]


def test_a_reply_that_loses_most_of_the_description_is_not_saved():
    st = FakeStore([{"@id": "Location/greywater", "@type": "Location", "name": "Greywater", "description": "x" * 400}])
    out = describe(st, ["Greywater floods."], resolve=lambda s, u: Description(text="Greywater is wet, in short."),
                   workers=1)
    assert out["written"] == 0 and not st.saved


def test_mock_mode_describes_without_a_model(monkeypatch):
    from config import get_settings
    from ingestion.describe import default_resolve
    monkeypatch.setattr(get_settings(), "mock_llm", True, raising=False)
    st = FakeStore([{"@id": "Location/greywater", "@type": "Location", "name": "Greywater"}])
    out = describe(st, ["Greywater floods every spring, and the docks rot."], resolve=default_resolve(), workers=1)
    assert out["written"] == 1
