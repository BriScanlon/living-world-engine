"""Battle maps of a whole area at once (#160): the tiles of an area, sent in waves with no two neighbours together,
each wave only once the one before it is linked (so every map paints up to the maps made before it)."""
import math

import pytest

from atlas import batch, tiles

LON, LAT = 10.0, 45.0


def test_the_tiles_round_a_spot_are_a_square_of_them():
    got = batch.around(LON, LAT, 1)
    i0, j0 = tiles.tile_of(LON, LAT)
    assert len(got) == 9 and (i0, j0) in got
    assert {j for _, j in got} == {j0 - 1, j0, j0 + 1}
    assert batch.around(LON, LAT, 0) == [(i0, j0)]


def test_the_tiles_a_town_covers_are_those_its_shape_touches():
    from shapely.geometry import box
    i0, j0 = tiles.tile_of(LON, LAT)
    lon, lat = tiles.centre(i0, j0)
    # a town a little under two tiles wide and one tall, from the middle of one tile
    w, h = 1.8 * tiles.TILE_W / tiles._m_per_deg_lon(lat), 0.4 * tiles.TILE_H / tiles.M_PER_DEG_LAT
    got = set(batch.over(box(lon, lat - h / 2, lon + w, lat + h / 2)))
    assert got == {(i0, j0), (i0 + 1, j0), (i0 + 2, j0)}


def test_no_two_neighbours_are_in_one_wave():
    todo = batch.around(LON, LAT, 2)
    waves = batch.waves(todo, tiles.tile_of(LON, LAT))
    assert len(waves) == 4 and sorted(t for w in waves for t in w) == sorted(todo)
    for w in waves:
        for a in w:
            for b in w:
                assert a == b or max(abs(a[0] - b[0]), abs(a[1] - b[1])) >= 2  # diagonals count as neighbours
    # two tiles of one wave are far enough apart that their padded pictures never meet
    for w in waves:
        for a in w:
            ca = tiles.centre(*a)
            maps = [{"vtt_map_id": f"m{b}", "anchor_lon": tiles.centre(*b)[0], "anchor_lat": tiles.centre(*b)[1],
                     "metres_per_px": tiles.SQUARE_M / 70, "width_px": (tiles.CORE[0] + 2 * tiles.MARGIN) * 70,
                     "height_px": (tiles.CORE[1] + 2 * tiles.MARGIN) * 70} for b in w if b != a]
            assert tiles.neighbours(maps, *ca) == []
    assert waves[0][0] == tiles.tile_of(LON, LAT)  # the spot's own tile first


class _Store:
    def __init__(self, docs):
        self.docs = docs

    def all_documents(self, branch="main"):
        return self.docs


def _map(t, start=1, end=None, kind="battle"):
    lon, lat = tiles.centre(*t)
    return {"@id": f"Map/{t[0]}_{t[1]}", "@type": "Map", "vtt_map_id": f"v{t}", "anchor_lon": lon, "anchor_lat": lat,
            "kind": kind, "in_world_start": start, "in_world_end": end}


def test_tiles_that_have_a_map_are_left_alone_unless_redone(monkeypatch):
    t0 = tiles.tile_of(LON, LAT)
    t1 = (t0[0] + 1, t0[1])
    t2 = (t0[0] - 1, t0[1])
    st = _Store([_map(t0), _map(t1, end=3), _map(t2, kind="overland"),
                 {"@id": "Location/x", "@type": "Location", "name": "X", "in_world_start": 5}])
    assert batch.made(st) == {t0}  # an ended map, or an overland one, isn't the tile's map
    p = batch.plan(st, LON, LAT, radius=1)
    assert p["existing"] == 1 and len(p["tiles"]) == 8 and t0 not in p["tiles"]
    assert len(batch.plan(st, LON, LAT, radius=1, redo=True)["tiles"]) == 9
    with pytest.raises(ValueError):
        batch.plan(st, LON, LAT, radius=4)
    monkeypatch.setattr(batch, "MAX_TILES", 20)
    with pytest.raises(ValueError, match="at most 20"):
        batch.plan(st, LON, LAT, radius=2)


def test_a_batch_sends_a_wave_only_once_the_last_is_linked(monkeypatch):
    """Each wave's maps are started together; the next wave waits until all of them have ended, so its maps are
    painted to match them. A tile with nothing to build is skipped, a failed map doesn't end the batch, and Stop lets
    the maps in hand finish but starts no more."""
    from atlas import local
    from vtt_link import client, session
    todo = batch.around(LON, LAT, 1)
    plan = {"name": None, "tiles": todo, "waves": batch.waves(todo, tiles.tile_of(LON, LAT)), "existing": 0}
    nothing = plan["waves"][3][0]  # one tile of the last wave has nothing to build
    broken = plan["waves"][1][0]   # one map of the second wave fails
    started, state = [], {}

    def render_here(store, lon, lat, **kw):
        t = tiles.tile_of(lon, lat)
        assert math.hypot(*tiles.offset_m(tiles.centre(*t), (lon, lat))) < 0.01  # the tile's own centre
        if t == nothing:
            raise ValueError("Nothing here to build a battle map from")
        started.append(t)
        state[f"j{t}"] = "running"
        return {"job": f"j{t}", "place": "Location/x", "name": "x"}

    def collect(store, jid):
        s = state[jid]
        return {"status": s, "linked": {"place": "Location/x"} if s == "done" else None,
                "error": "Blender failed" if s == "error" else None}
    monkeypatch.setattr(local, "render_here", render_here)
    monkeypatch.setattr(session, "collect", collect)
    b = batch.Batch(None, plan, condition="worn")
    r = b.poll()
    assert set(started) == set(plan["waves"][0]) and r["status"] == "running" and "Wave 1 of 4" in r["message"]
    assert b.poll()["status"] == "running" and len(started) == len(plan["waves"][0])  # nothing more till it's done
    for t in plan["waves"][0][:-1]:
        state[f"j{t}"] = "done"
    b.poll()
    assert len(started) == len(plan["waves"][0])  # one still out
    state[f"j{plan['waves'][0][-1]}"] = "done"
    r = b.poll()
    assert set(started[len(plan["waves"][0]):]) == set(plan["waves"][1]) and "Wave 2 of 4" in r["message"]
    for t in plan["waves"][1]:
        state[f"j{t}"] = "error" if t == broken else "done"
    b.poll()
    assert set(plan["waves"][2]) <= set(started)
    b.job = {"stop": True}  # Stop: wave 3's maps finish, wave 4 is never sent
    for t in plan["waves"][2]:
        state[f"j{t}"] = "done"
    r = b.poll()
    assert not set(plan["waves"][3]) & set(started)
    assert r["status"] == "done" and "stopped" in r["message"] and "1 failed" in r["message"]
    assert len(b.made) == len(plan["waves"][0]) + len(plan["waves"][1]) - 1 + len(plan["waves"][2])

    # without Stop, the last wave goes out too and the empty tile is skipped
    started.clear()
    state.clear()
    b = batch.Batch(None, plan)
    for _ in range(4):
        b.poll()
        for jid in list(state):
            state[jid] = "done"
    r = b.poll()
    assert r["status"] == "done" and "8 of 9 made" in r["message"] and "1 with nothing to build" in r["message"]
    assert nothing not in started

    # a batch whose every map fails, failed (the VTT's refusal is what the tray shows)
    def refused(store, lon, lat, **kw):
        raise client.VTTError("The tabletop has no battle-map worker")
    monkeypatch.setattr(local, "render_here", refused)
    b = batch.Batch(None, plan)
    r = b.poll()
    assert r["status"] == "failed" and "no battle-map worker" in r["error"]


def test_a_stoppable_job_can_be_stopped_and_waits_its_own_time(monkeypatch):
    import jobs
    monkeypatch.setattr(jobs, "_user", lambda: "dm")
    monkeypatch.setattr(jobs, "_campaign", lambda: None)
    kept = []
    j = jobs.track("battlemaps", "Battle maps", give_up_s=99, stoppable=True, on_start=kept.append)
    plain = jobs.track("paint", "A painting")
    assert kept == [j] and j["give_up_s"] == 99
    assert not jobs.stop(plain["id"]) and jobs.stop(j["id"]) and j["stop"]
    jobs.dismiss(j["id"])
    jobs.dismiss(plain["id"])
