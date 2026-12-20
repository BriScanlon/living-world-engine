"""The tabletop draws with the engine's look (#252): its copies of the theme, looks and look list match."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FILES = ("theme.css", "looks.css", "looks.ts")


@pytest.mark.parametrize("name", FILES)
def test_the_tabletop_has_the_engines_look(name):
    engine, table = ROOT / "frontend" / "src" / name, ROOT / "vtt" / "frontend" / "src" / name
    if not engine.exists() or not table.exists():
        pytest.skip("the frontends aren't here (a backend-only image)")
    assert engine.read_bytes() == table.read_bytes(), f"run python scripts/sync_looks.py: {name} differs"
