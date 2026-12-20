"""Copy the engine's look (colour tokens, looks, the look picker's list) into the tabletop's frontend (#252).

The two frontends build separately (the tabletop's Docker build sees only vtt/), so the tabletop keeps copies of
frontend/src/theme.css, looks.css and looks.ts. Edit the engine's, then run `python scripts/sync_looks.py`;
backend/tests/test_shared_look.py fails while the copies differ.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = ("theme.css", "looks.css", "looks.ts")
SRC = ROOT / "frontend" / "src"
DST = ROOT / "vtt" / "frontend" / "src"


def main() -> None:
    for name in FILES:
        data = (SRC / name).read_bytes()
        target = DST / name
        if not target.exists() or target.read_bytes() != data:
            target.write_bytes(data)
            print(f"copied {name}")


if __name__ == "__main__":
    main()
