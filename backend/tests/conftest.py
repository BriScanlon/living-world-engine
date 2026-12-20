"""Shared test set-up."""
import os

# Imports in tests would otherwise start drawing parchment tiles in the background (#57 follow-up): tests that want
# it call atlas.parchment.warm directly.
os.environ.setdefault("PARCHMENT_WARM_ZOOM", "0")
os.environ.setdefault("PARCHMENT_WORKERS", "0")  # tiles drawn in the test's own process (test_parchment tries the pool)
# Nor the world round a region (#74: a planet, a couple of minutes): tests/test_outer.py turns it on, at a small size.
os.environ.setdefault("ATLAS_OUTER_WORLD", "false")
os.environ.setdefault("RULES_ON_STARTUP", "false")  # tests/test_rules.py loads them into a throwaway database
os.environ.setdefault("ATLAS_WORLD_BLOCKS", "false")  # nor its blocks (#128): tests call atlas.blockrun directly
