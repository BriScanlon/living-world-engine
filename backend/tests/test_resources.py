"""Raw materials from the land (atlas.resources): yields by ground, provinces' output, royalties and supply."""
import json

from atlas import resources as r


def test_a_cell_yields_by_its_ground_and_deposits_never_move():
    assert r.cell_yield(0, 0, 30, 4) == {"grain": 40, "livestock": 15}           # grassland
    assert r.cell_yield(0, 0, 30, 6)["timber"] == 20                             # deciduous forest
    hill = r.cell_yield(1.2345, 2.5, 55, 4)
    assert hill["stone"] == r.STONE_GP and hill["grain"] == 40 * r.UPLAND_FARMING
    peak = r.cell_yield(1.2345, 2.5, 80, 4)
    assert "grain" not in peak
    assert r.cell_yield(0, 0, 30, 4, coast=True)["fish"] == r.COAST_FISH
    assert r.cell_yield(0, 0, 30, 4, water=True)["fish"] == r.RIVER_FISH
    # deposits are seeded by place: the same every time, and rarer the richer
    peaks = [r.cell_yield(x / 10, y / 10, 80, 10) for x in range(60) for y in range(60)]
    assert peaks == [r.cell_yield(x / 10, y / 10, 80, 10) for x in range(60) for y in range(60)]
    found = {m: sum(1 for p in peaks if m in p) for m in r.METALS}
    assert found["iron"] > found["copper"] > found["silver"] > found["gold"] > 0
    assert sum(1 for x in range(60) for y in range(60) if "iron" in r.cell_yield(x / 10, y / 10, 30, 4)) == 0  # lowlands


def _atlas(tmp_path):
    sq = lambda x0, x1: {"type": "Polygon", "coordinates": [[[x0, 0], [x1, 0], [x1, 1], [x0, 1], [x0, 0]]]}  # noqa: E731
    fc = lambda fs: {"type": "FeatureCollection", "features": fs}  # noqa: E731
    files = {
        "provinces": [{"type": "Feature", "properties": {"pid": "west"}, "geometry": sq(0, 1)},
                      {"type": "Feature", "properties": {"pid": "east"}, "geometry": sq(1, 2)}],
        "relief": [{"type": "Feature", "properties": {"h": 30 if x < 10 else 80, "b": 6 if x < 10 else 10},
                    "geometry": {"type": "Point", "coordinates": [x / 10 + 0.05, y / 10 + 0.05]}}
                   for x in range(20) for y in range(10)],
        "land": [{"type": "Feature", "properties": {}, "geometry": sq(0, 2)}],
        "burgs": [{"type": "Feature", "properties": {"port": True}, "geometry": {"type": "Point", "coordinates": [0.02, 0.5]}}],
    }
    for k, v in files.items():
        (tmp_path / f"{k}.geojson").write_text(json.dumps(fc(v)))
    return tmp_path


def test_provinces_sum_their_cells_and_the_table_is_cached(tmp_path):
    folder = _atlas(tmp_path)
    table = r.of_atlas(folder)
    west, east = table["west"], table["east"]
    assert west["cells"] == east["cells"] == 100
    assert west["yield"]["timber"] == 100 * 20 and "stone" not in west["yield"]
    assert east["yield"]["stone"] == 100 * r.STONE_GP and "timber" not in east["yield"]
    assert west["yield"]["fish"] >= r.PORT_FISH          # its port, and the coast cells
    assert east["deposits"] and not west["deposits"]
    assert (folder / "resources.json").exists() and r.of_atlas(folder) == table


def test_output_is_worked_by_people_and_fortunes_and_the_holder_takes_royalties():
    rec = {"cells": 10, "yield": {"iron": 100.0, "grain": 400.0}}
    full = r.output(rec, 10 * r.WORKERS_PER_CELL, 1.0)
    assert full == {"iron": 100.0, "grain": 400.0}
    assert r.output(rec, 5 * r.WORKERS_PER_CELL, 1.0) == {"iron": 50.0, "grain": 200.0}
    assert r.output(rec, 10 * r.WORKERS_PER_CELL, 0.2)["iron"] == 20.0     # ruined
    assert r.royalty(full) == 100 * r.ROYALTY["iron"]                    # grain pays the head tax instead
    assert r.known_for(full) == "iron" and r.known_for({"grain": 5.0}) == "grain"
    assert r.summary(full) == ["grain 400", "iron 100"]
    s = r.supply({"iron": 300.0, "grain": 1.0}, 10000)
    assert s["iron"] == "plentiful" and s["grain"] == "scarce" and s["fish"] == "scarce"


def test_shops_follow_local_supply():
    from atlas import shops
    town = {"@id": "Location/x", "name": "Xen", "location_type": "town", "population": 9000, "province": "Province/p"}
    prov = {"@id": "Province/p", "population": 40000}
    plain = shops.sheet(town, prov, 3, 10)
    rich = shops.sheet(town, prov, 3, 10, supply={"iron": "plentiful", "fish": "usual"})
    poor = shops.sheet(town, prov, 3, 10, supply={"iron": "scarce", "fish": "scarce"})

    def smith(sh):
        return next(k for k in sh["kinds"] if k["kind"] == "smithy")["shops"][0]["markup"]
    assert smith(rich) < smith(plain) < smith(poor)
    kinds = lambda sh: {k["kind"] for k in sh["kinds"]}  # noqa: E731
    assert "fishmonger" in kinds(rich) and "fishmonger" not in kinds(poor) and "fishmonger" not in kinds(plain)
    assert rich["supply"]["iron"] == "plentiful" and plain["supply"]["iron"] == "usual"
