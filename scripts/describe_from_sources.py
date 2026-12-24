"""Rewrite a campaign's descriptions from its source files (ingestion/describe.py).

docker compose exec backend python /app/scripts/describe_from_sources.py <campaign db> <file or folder>... \
    [--dry-run] [--limit N] [--skip-longer N] [--id Type/uid ...]
"""
import argparse
import sys
import time

sys.path.insert(0, "/app/backend")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("db")
    ap.add_argument("sources", nargs="+")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--skip-longer", type=int)
    ap.add_argument("--id", action="append", dest="ids")
    a = ap.parse_args()
    from graph.store import store_for
    from ingestion.describe import describe, read_sources
    paras = read_sources(a.sources)
    print(f"{len(paras)} paragraphs", flush=True)
    t = time.time()

    def progress(n: int, total: int, name: str) -> None:
        if n % 10 == 0 or n == total:
            print(f"{n}/{total} {name} ({time.time() - t:.0f} s)", flush=True)

    out = describe(store_for(a.db), paras, ids=a.ids, skip_longer=a.skip_longer, limit=a.limit,
                   dry_run=a.dry_run, progress=progress)
    for i, text in (out.pop("texts", None) or {}).items():
        print(f"\n== {i}\n{text}")
    print(out, flush=True)


if __name__ == "__main__":
    main()
