"""Settlement sizes (atlas.settlements, the DMG's): a new world's places get populations by them, and a place's type
follows from its population."""
from __future__ import annotations

import pytest

from atlas.settlements import SIZES, kind_for, population_for


def test_a_place_is_the_size_its_people_make_it():
    assert [kind_for(n) for n in (25, 100, 1_500, 12_000, 40_000)] == ["hamlet", "village", "town", "city", "city"]
    assert kind_for(3_000, capital=True) == "capital"            # a capital is a capital, however small
    assert kind_for(150, floor="town") == "town"                  # an atlas's towns stay towns


def test_populations_keep_to_their_range_and_most_places_are_small():
    for kind, (lo, hi) in SIZES.items():
        assert population_for(kind, 0) == lo and population_for(kind, 1) == hi
        assert population_for(kind, -1) == lo and population_for(kind, 2) == hi
        assert kind_for(population_for(kind, 0.5)) in (kind, "city")  # a metropolis that isn't a capital is a city
    assert population_for("town", 0.5) < sum(SIZES["town"]) / 2   # geometric: the middle town is small


@pytest.fixture(scope="module")
def region():
    from atlas.sample_world import generate
    from wizard.builder import REGION_SIZES
    return generate(5, climate="temperate", n_states=5, **REGION_SIZES["small"])


def test_a_generated_world_follows_the_sizes(region):
    burgs = [b for b in region["pack"]["burgs"] if b]
    people = lambda b: int(round(b["population"] * 1000))  # noqa: E731 - Azgaar keeps thousands
    caps = [b for b in burgs if b.get("capital")]
    others = [b for b in burgs if not b.get("capital")]
    assert len(caps) == 5 and all(SIZES["capital"][0] <= people(b) <= SIZES["capital"][1] for b in caps)
    assert all(SIZES["town"][0] <= people(b) <= SIZES["city"][1] for b in others)
    kinds = [kind_for(people(b), floor="town") for b in others]
    assert "city" in kinds and kinds.count("town") > kinds.count("city")  # province seats are cities; most are towns
