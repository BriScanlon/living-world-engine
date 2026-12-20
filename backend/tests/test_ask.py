"""Ask on the Session screen (assistant.ask, #245): quick answers without the AI."""
import uuid

import pytest

from assistant.ask import answer, price
from config import Settings
from graph.seed import seed
from graph.store import GraphStore
from graph.world import WorldView
from srd import catalogue

GREYWATER, SELA = "Location/greywater", "Character/sela-marrow"


@pytest.fixture(scope="module")
def w():
    s = Settings(terminusdb_db=f"lwe_test_{uuid.uuid4().hex[:8]}", mock_llm=True)
    st = GraphStore(s)
    try:
        st.ping()
    except Exception:
        pytest.skip("TerminusDB not reachable")
    seed(st, reset=True)
    docs = st.all_documents("main")
    yield WorldView(docs, WorldView(docs).today())
    st._root().delete_database(st.db, team=st.team, force=True)


def test_a_name_or_who_is_gives_the_card_in_brief(w):
    for q in ("Who is Sela Marrow?", "sela", "who's sela marrow"):
        out = answer(w, q, GREYWATER)
        assert out["kind"] == "who" and out["about"]["id"] == SELA, q
    tones = [line["tone"] for line in answer(w, "Sela Marrow")["lines"]]
    assert "secret" in tones  # the DM's line comes with it


def test_what_someone_knows_about_a_place_keeps_to_that_place(w):
    out = answer(w, "What does Sela Marrow know about Greywater Docks?", GREYWATER)
    assert out["kind"] == "knows" and out["title"] == "Sela Marrow knows about Greywater Docks"
    everything = answer(w, "what does sela marrow know", GREYWATER)
    facts = lambda o: [line for line in o["lines"] if line["tone"] in ("fact", "belief") and line["ref"]]  # noqa: E731
    assert len(facts(out)) <= len(facts(everything))


def test_stats_come_from_the_catalogue(w):
    with catalogue.homebrew([]):
        out = answer(w, "ghoul stats")
        assert out["kind"] == "stats" and out["catalogue"] == "srd:ghoul"
        assert any("AC 12" in line["text"] for line in out["lines"])
        assert answer(w, "stat block for a ghoul")["catalogue"] == "srd:ghoul"


def test_prices_match_whole_words_and_plurals(w):
    assert [line["text"] for line in price(w, "ale", None)["lines"]][0].startswith("Ale (mug)")
    assert len(price(w, "ale", None)["lines"]) == 2  # not scale mail, not healer's kit
    assert price(w, "torches", None)["lines"][0]["text"].startswith("Torch")
    assert answer(w, "how much is a riding horse?", GREYWATER)["kind"] == "price"


def test_distances_and_nothing_found(w):
    assert answer(w, "how far to Blackfen Marsh", GREYWATER)["kind"] == "far"
    assert answer(w, "how far from Greywater to Blackfen Marsh")["title"] == "Greywater to Blackfen Marsh"
    assert answer(w, "flibbertigibbet")["kind"] == "none"
