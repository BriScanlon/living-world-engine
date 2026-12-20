"""World engine <-> virtual tabletop link (with a fake VTT standing in for vtt/)."""
import json
import uuid

import pytest

from atlas.sample_world import generate


class FakeVTT:
    def __init__(self):
        self.pushed: list[str] = []
        self.scenes: list[dict] = []

    def get_map(self, map_id):
        return {"id": map_id, "title": "Tavern Common Room", "width": 3840, "height": 2160, "media_type": "image",
                "thumb_url": f"/media/thumbs/{map_id}.webp", "source": "generated"}

    def map_view(self, map_id):
        return {"mode": "scale", "pxPerSquare": 3840 / 28, "metresPerPx": 1.524 / (3840 / 28)}

    def push_map(self, map_id):
        self.pushed.append(map_id)

    def send_scene(self, scene):
        json.dumps(scene)  # must be serialisable to cross the wire
        self.scenes.append(scene)

    # phase 5: painting, tokens and the session log
    jobs: dict
    token_assets: list
    log: list

    def generate_map(self, description, *, title=None, tags=None, style="", animate=False):
        jid = f"job-{len(self.jobs)}"
        self.jobs[jid] = {"id": jid, "kind": "generate", "status": "running", "progress": 0.4,
                          "input": {"description": description, "title": title, "tags": tags or []},
                          "result_asset_id": None}
        return self.jobs[jid]

    def make_token(self, name, description, tags=None):
        jid = f"job-{len(self.jobs)}"
        self.jobs[jid] = {"id": jid, "kind": "token", "status": "queued", "input": {"name": name, "description": description,
                                                                                     "tags": tags or []}}
        self.token_assets.append({"id": f"tok-{jid}", "title": name, "tags": tags or [], "created_at": len(self.jobs),
                                  "thumb_url": f"/media/thumbs/tok-{jid}.webp"})
        return self.jobs[jid]

    def job(self, job_id):
        return self.jobs[job_id]

    def tokens(self):
        return list(self.token_assets)

    def session_log(self):
        return list(self.log)


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    import os

    from config import Settings, get_settings
    from graph.seed import seed
    from graph.store import GraphStore

    atlas_dir = tmp_path_factory.mktemp("atlas")
    os.environ["ATLAS_DIR"] = str(atlas_dir)
    get_settings.cache_clear()
    st = GraphStore(Settings(terminusdb_db=f"lwe_test_{uuid.uuid4().hex[:8]}", atlas_dir=str(atlas_dir)))
    try:
        st.ping()
    except Exception:
        pytest.skip("TerminusDB not reachable")
    seed(st, reset=True)
    from atlas.service import import_world
    p = atlas_dir / "w.json"
    p.write_text(json.dumps(generate(3)), encoding="utf-8")
    import_world(st, p, slug="vtt-test")  # places Greywater on the planet
    yield st
    st._root().delete_database(st.db, team=st.team, force=True)
    os.environ.pop("ATLAS_DIR", None)
    get_settings.cache_clear()


@pytest.fixture
def vtt(monkeypatch):
    from vtt_link import client
    fake = FakeVTT()
    fake.jobs, fake.token_assets, fake.log = {}, [], []
    for name in ("get_map", "map_view", "push_map", "send_scene", "generate_map", "make_token", "job", "tokens",
                 "session_log"):
        monkeypatch.setattr(client, name, getattr(fake, name))
    return fake


def test_link_map_is_bitemporal_and_true_scale(world, vtt):
    from graph.world import WorldView
    from vtt_link.scene import footprints, link_map, maps_for

    place = "Location/the-drowned-lantern"
    first = link_map(world, place, "map-a", day=10)
    assert abs(first["metres_per_px"] - 1.524 / (3840 / 28)) < 1e-6
    link_map(world, place, "map-b", day=15)  # the tavern is rebuilt: a new map from day 15
    assert [m["vtt_map_id"] for m in maps_for(world, place, day=12)] == ["map-a"]
    assert [m["vtt_map_id"] for m in maps_for(world, place, day=20)] == ["map-b"]
    fp = footprints(WorldView(world.all_documents("main"), 20))
    assert len(fp) == 1 and 42 < fp[0]["width_m"] < 43.5 and len(fp[0]["corners"]) == 4


def test_to_table_pushes_the_current_map_and_a_dm_scene(world, vtt):
    from vtt_link.scene import to_table

    out = to_table(world, "Location/the-drowned-lantern", day=20)
    assert vtt.pushed[-1] == "map-b"
    scene = vtt.scenes[-1]
    assert scene["place"]["name"] == "The Drowned Lantern" and scene["holder"] == "Wenna Tull"
    assert scene["realm"]  # the imported realm whose province holds Greywater
    assert any(p["name"] == "Wenna Tull" and p["wants"] for p in scene["people"])
    assert scene["rumors"] and out["scene"]["people"] >= 1


def test_scene_without_a_map_still_reaches_the_dm(world, vtt):
    from vtt_link.scene import to_table

    out = to_table(world, "Location/vane-manor", day=20)
    assert out["map"] is None and not vtt.pushed
    assert vtt.scenes[-1]["people"][0]["name"] == "Lord Aldric Vane"


def test_map_brief_reflects_the_world_on_that_day(world, vtt):
    from graph import builders as b
    from vtt_link.session import map_brief

    place = "Location/the-drowned-lantern"
    world.upsert([b.event("Fire in the cellar", "A fire gutted the Drowned Lantern's cellar", day=21,
                          event_type="npc_action", location=place),
                  b.event("Hidden stash", "Smugglers hid crates under the floor", day=21, event_type="npc_action",
                          location=place, visibility="secret")], "main", "test events")
    before, after = map_brief(world, place, day=20), map_brief(world, place, day=22)
    assert "fire" not in before["description"].lower()
    assert "A fire gutted the Drowned Lantern's cellar" in after["description"]
    assert "Smugglers" not in after["description"]  # secrets never reach the players' table
    assert after["title"] == "The Drowned Lantern, day 22" and len(after["description"]) <= 600
    assert after["tags"] == [f"lwe:{place}", "lwe-day:22", "lwe-branch:main", f"lwe-world:{world.db}"]


def test_painted_map_links_from_its_day_once(world, vtt):
    from vtt_link.scene import maps_for
    from vtt_link.session import collect, paint_map

    place = "Location/the-drowned-lantern"
    out = paint_map(world, place, day=22)
    assert collect(world, out["job"])["linked"] is None  # still painting
    vtt.jobs[out["job"]].update(status="done", result_asset_id="map-burned")
    first = collect(world, out["job"])
    assert first["linked"]["day"] == 22
    again = collect(world, out["job"])
    assert again["linked"]["map"] == first["linked"]["map"]  # polling twice doesn't link twice
    assert [m["vtt_map_id"] for m in maps_for(world, place, day=21)] == ["map-b"]  # the old map still holds before
    assert [m["vtt_map_id"] for m in maps_for(world, place, day=22)] == ["map-burned"]
    assert maps_for(world, place, day=22)[0]["painted"]  # the tabletop says a model made it: the card marks it AI


def test_tokens_once_per_person_and_portraits_in_the_scene(world, vtt):
    from vtt_link.scene import to_table
    from vtt_link.session import paint_tokens

    place = "Location/the-drowned-lantern"
    first = paint_tokens(world, place, day=22)
    assert any(q["name"] == "Wenna Tull" for q in first["queued"])
    assert "Wenna Tull" in paint_tokens(world, place, day=22)["already"]
    to_table(world, place, day=22)
    wenna = next(p for p in vtt.scenes[-1]["people"] if p["name"] == "Wenna Tull")
    assert wenna["portrait"].startswith("/media/thumbs/tok-") and wenna["portrait_id"].startswith("tok-")


def test_session_log_becomes_the_next_forecast_summary(vtt):
    from vtt_link.session import from_table

    assert from_table()["summary"] == ""
    vtt.log.extend([
        {"id": 1, "kind": "map", "text": "Map on the table: Docks", "meta": {}},
        {"id": 2, "kind": "scene", "text": "Scene: The Docks (day 14)", "meta": {"day": 14}},
        {"id": 3, "kind": "note", "text": "The party torched the Guild warehouse.", "meta": {}},
        {"id": 4, "kind": "scene", "text": "Scene: Vane Manor (day 15, forecast--x)", "meta": {"day": 15}},
    ])
    out = from_table()
    assert out["summary"].splitlines()[1:] == ["- The party went to The Docks.",
                                               "- The party torched the Guild warehouse.",
                                               "- The party went to Vane Manor."]
    assert (out["start_day"], out["end_day"], out["notes"]) == (14, 15, 1)


def test_open_in_vtt_from_the_briefing(world, vtt):
    """Each briefing event knows where it happened and whether a battle map is linked there; opening it puts that
    place on the VTT as it stands on the forecast branch, without marking the party's map."""
    from graph import builders as b
    from graph.briefing import build_briefing
    from vtt_link.scene import link_map, to_table

    br = f"forecast/vtt-brief-{uuid.uuid4().hex[:6]}"
    world.create_branch(br)
    link_map(world, "Location/greywater-docks", "map-docks", branch=br, day=10)
    world.upsert([
        b.event("Smugglers at the docks", "Crates go missing.", day=11, event_type="npc_action",
                actors=["Character/sela-marrow"], location="Location/greywater-docks"),
        b.event("A threat delivered", "A note under the door.", day=12, event_type="npc_action",
                actors=["Character/sela-marrow"], targets=["Character/lord-aldric-vane"]),  # no location: where he is
    ], br, "[forecast] test events")
    brief = build_briefing(world, "main", br)
    by = {e["title"]: e["place"] for e in brief["offscreen"]}
    assert by["Smugglers at the docks"] == {"id": "Location/greywater-docks", "name": "Greywater Docks", "maps": 1}
    assert by["A threat delivered"]["id"] == "Location/vane-manor" and by["A threat delivered"]["maps"] == 0

    before = len(world.all_documents(br))
    out = to_table(world, "Location/greywater-docks", br, 11, mark_visited=False)
    assert out["map"]["vtt_map_id"] == "map-docks" and vtt.pushed[-1] == "map-docks"
    assert vtt.scenes[-1]["branch"] == br and vtt.scenes[-1]["day"] == 11
    assert not out["visited"] and len(world.all_documents(br)) == before  # a preview writes nothing
    world.delete_branch(br)


def test_a_town_plan_links_beside_the_battle_map(world, vtt, monkeypatch):
    """Saving a town plan (Watabou, rendered by the VTT) links it as the place's town map: it doesn't end the
    place's battle map, and gets no footprint (its scale isn't the AI paintings')."""
    from graph.world import WorldView
    from vtt_link import client
    from vtt_link.scene import footprints, link_map, maps_for
    from vtt_link.session import collect, save_town_plan

    saved = {}

    def save_plan(url, *, title, tags=None, push=False, legend=None):
        jid = f"job-{len(vtt.jobs)}"
        saved.update(url=url, title=title, push=push)
        vtt.jobs[jid] = {"id": jid, "kind": "plan", "status": "running", "input": {"url": url, "tags": tags or []},
                         "result_asset_id": None}
        return vtt.jobs[jid]

    real_view = vtt.map_view
    monkeypatch.setattr(client, "save_plan", save_plan)
    monkeypatch.setattr(client, "map_view", lambda m: {"mode": "contain", "metresPerPx": 0.0148} if m.startswith("plan-") else real_view(m))

    town = "Location/greywater"
    link_map(world, town, "battle-docks", day=30)
    out = save_town_plan(world, town, day=31, push=True)
    assert saved["url"].startswith("https://watabou.github.io/") and saved["push"] is True
    assert saved["title"].startswith("Greywater")
    vtt.jobs[out["job"]].update(status="done", result_asset_id="plan-greywater")
    linked = collect(world, out["job"])["linked"]
    assert linked["day"] == 31 and linked["metres_per_px"] is None
    maps = {m["vtt_map_id"]: m["kind"] for m in maps_for(world, town, day=31)}
    assert maps == {"battle-docks": "battle", "plan-greywater": "town"}
    fp = {f["vtt_map_id"] for f in footprints(WorldView(world.all_documents("main"), 31))}
    assert "plan-greywater" not in fp and "battle-docks" in fp
    try:
        save_town_plan(world, "Location/the-drowned-lantern", day=31)
        raise AssertionError("a tavern has no town plan")
    except ValueError:
        pass


def test_portraits_resend_the_scene_on_the_table(world, vtt, monkeypatch):
    """#251: when portraits are painted, the scene on the tabletop is sent again (if it's still that place's)."""
    from vtt_link import client
    from vtt_link.scene import resend_if_shown, to_table

    monkeypatch.setattr(client, "scene", lambda: vtt.scenes[-1] if vtt.scenes else None)
    place = "Location/the-drowned-lantern"
    to_table(world, place, day=22, mark_visited=False)
    sent = len(vtt.scenes)
    assert resend_if_shown(world, place)
    assert len(vtt.scenes) == sent + 1 and vtt.scenes[-1]["day"] == 22
    assert vtt.scenes[-1]["map"] == vtt.scenes[-2]["map"]  # the same map
    assert not resend_if_shown(world, "Location/vane-manor")  # another place is showing: left alone
    assert len(vtt.scenes) == sent + 1


def test_the_job_tray_lists_the_tabletops_jobs_and_links_place_maps(world, vtt, monkeypatch):
    """#251: one job list. Jobs started on the tabletop show in the tray; a finished map of one of this world's places
    is linked to it (the engine owns maps tied to places); jobs the engine tracks itself aren't listed twice."""
    import time

    import jobs
    from vtt_link import client
    from vtt_link.scene import maps_for

    place = "Location/greywater-docks"
    now = time.time()
    rows = [
        {"id": "t-map", "kind": "generate", "status": "done", "result_asset_id": "map-from-table", "progress": 1,
         "input": {"title": "Docks at dusk", "tags": [f"lwe:{place}", "lwe-day:23", "lwe-branch:main",
                                                      f"lwe-world:{world.db}"]},
         "created_at": now - 60, "updated_at": now - 5},
        {"id": "t-other", "kind": "generate", "status": "done", "result_asset_id": "map-elsewhere",
         "input": {"title": "Another world's", "tags": [f"lwe:{place}", "lwe-world:some_other_world"]},
         "created_at": now - 50, "updated_at": now - 5},
        {"id": "t-tok", "kind": "token", "status": "running", "progress": 0.5, "message": "Painting",
         "input": {"name": "Wenna Tull", "tags": ["lwe:Character/wenna-tull"]}, "created_at": now - 30,
         "updated_at": now},
        {"id": "t-ours", "kind": "generate", "status": "running", "input": {"title": "Tracked"},
         "created_at": now - 20, "updated_at": now},
        {"id": "t-old", "kind": "generate", "status": "done", "input": {"title": "Last week"},
         "created_at": now - 9 * 86400, "updated_at": now - 9 * 86400},
    ]
    vtt.jobs.update({r["id"]: r for r in rows})
    monkeypatch.setattr(client, "configured", lambda: True)
    monkeypatch.setattr(client, "jobs", lambda timeout=2.0: rows)
    monkeypatch.setattr(jobs, "_campaign", lambda: world.db)
    jobs.track("paint", "Tracked", ref="t-ours")

    tray = {j["ref"]: j for j in jobs.tabletop(world, now)}
    assert set(tray) == {"t-map", "t-other", "t-tok"}
    assert tray["t-map"]["kind"] == "tabletop" and tray["t-map"]["title"] == "Map: Docks at dusk"
    assert tray["t-map"]["place"] == place and tray["t-map"]["message"] == "Linked to its place"
    assert tray["t-tok"]["status"] == "running" and tray["t-tok"]["place"] is None
    assert [m["vtt_map_id"] for m in maps_for(world, place, day=23)][0] == "map-from-table"
    assert "map-elsewhere" not in [m["vtt_map_id"] for m in maps_for(world, place, day=23)]

    assert jobs.hide_tabletop("tabletop-t-tok")
    assert {j["ref"] for j in jobs.tabletop(world, now)} == {"t-map", "t-other"}
    jobs.clear_finished()  # "Clear finished" takes the finished tabletop ones off too
    assert jobs.tabletop(world, now) == []
