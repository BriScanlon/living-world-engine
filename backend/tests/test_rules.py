"""The SRD rules (srd.rules): Markdown sections, the rules database loaded at start-up, search, and Ask's answers."""
import shutil
import uuid

import pytest

from assistant import ask
from config import Settings
from graph.store import GraphStore
from graph.world import WorldView
from srd import rules


@pytest.fixture(scope="module")
def secs():
    return rules.sections()


@pytest.fixture(scope="module")
def ix(secs):
    return rules.Index(secs)


def test_every_rules_file_carries_the_attribution():
    files = rules.files()
    assert len(files) >= 12
    for p in files:
        head = p.read_text(encoding="utf-8")[:400]
        assert "System Reference Document 5.2.1" in head and "creativecommons.org/licenses/by/4.0" in head, p.name


def test_sections_keep_their_place_in_the_book(secs):
    assert len(secs) > 1500
    assert len({s["@id"] for s in secs}) == len(secs)  # ids unique and stable (seeded by the heading trail)
    cover = next(s for s in secs if s["trail"] == "Playing the Game > Combat > Cover")
    assert cover["chapter"] == "Playing the Game" and cover["level"] == 3
    assert "Three-Quarters Cover" in cover["text"]
    fireball = next(s for s in secs if s["title"] == "Fireball")
    assert "8d6 Fire damage" in fireball["text"] and "**Casting Time:** Action" in fireball["text"]
    assert [s["order"] for s in secs] == sorted(s["order"] for s in secs)


@pytest.mark.parametrize("q, want", [
    ("how does grappling work", "Grappling"),
    ("rules for cover", "Cover"),
    ("fireball", "Fireball"),
    ("what is the grappled condition", "Grappled [Condition]"),
    ("travel pace", "Travel Pace"),
    ("death saving throws", "Death Saving Throw"),
    ("concentration", "Concentration"),
])
def test_search_finds_the_section_a_dm_wants(ix, q, want):
    assert ix.search(q, 1)[0][1]["title"] == want


def test_stems_join_a_word_s_forms():
    assert rules.stem("grappling") == rules.stem("grappled") == rules.stem("grapple")
    assert rules.words("How does the rule for cover work?") == ["cover"]


def test_ask_answers_rules_questions_and_falls_back_to_the_rules(ix, monkeypatch):
    monkeypatch.setattr(rules, "search", lambda q, limit=5, settings=None: [
        {**d, "score": s} for s, d in ix.search(q, limit)])
    w = WorldView([], 0)
    out = ask.answer(w, "How does grappling work?")
    assert out["kind"] == "rule" and out["title"] == "Grappling"
    assert out["rule"]["trail"].startswith("Rules Glossary") and out["rule"]["also"]
    assert out["rule"]["book"] == rules.BOOK_NAME
    assert ask.answer(w, "What does fireball do?")["title"] == "Fireball"
    assert ask.answer(w, "opportunity attacks")["kind"] == "rule"  # no world match: the rules, if one fits well
    assert ask.answer(w, "zxqv blorp")["kind"] == "none"


def test_no_rules_database_means_no_rules_answers_and_none_made():
    s = Settings(rules_db=f"lwe_test_rules_{uuid.uuid4().hex[:8]}")
    st = GraphStore(s, s.rules_db)
    try:
        st.ping()
    except Exception:
        pytest.skip("TerminusDB not reachable")
    assert rules.search("cover", settings=s) == []
    assert not st.db_exists()


def test_start_up_loads_the_rules_once_and_reloads_changed_files(tmp_path):
    s = Settings(rules_db=f"lwe_test_rules_{uuid.uuid4().hex[:8]}")
    st = GraphStore(s, s.rules_db)
    try:
        st.ping()
    except Exception:
        pytest.skip("TerminusDB not reachable")
    folder = tmp_path / "rules"
    folder.mkdir()
    for p in rules.files()[:2]:  # two chapters keep the test quick
        shutil.copy(p, folder / p.name)
    try:
        first = rules.ensure(s, folder)
        assert first["loaded"] and first["sections"] == len(rules.sections(folder))
        assert rules.ensure(s, folder) == {"loaded": False, "sections": first["sections"]}
        found = rules.search("rules for cover", settings=s)
        assert found and found[0]["trail"] == "Playing the Game > Combat > Cover"

        # a chapter gone and one changed: reloaded, the gone sections removed
        gone = sorted(folder.glob("*.md"))[1]
        gone.unlink()
        p = sorted(folder.glob("*.md"))[0]
        p.write_text(p.read_text(encoding="utf-8") + "\n## House Rule\n\nCritical hits explode.\n", encoding="utf-8")
        again = rules.ensure(s, folder)
        assert again["loaded"] and again["removed"] > 0
        assert rules.search("house rule explode", settings=s)[0]["title"] == "House Rule"
        assert len(st.all_documents("main", doc_type="RuleSection")) == again["sections"]
    finally:
        if st.db_exists():
            st._root().delete_database(st.db, team=st.team, force=True)
        rules._READY.discard(st.db)
