# CLAUDE.md: Living World Engine

Read this first; it is meant to save you reading the codebase. `README.md` is the user-facing manual (features, API
table, demo); this file is what a developer needs to change the system safely.

## What it is

A D&D "living world" simulator plus a virtual tabletop (VTT), MIT, at `github.com/BriScanlon/living-world-engine`
(public). Between sessions the DM pastes what the party did; the engine forks canon into a branch, lets NPCs and
factions act for N in-world days (LangGraph, BDI agents that only reason over what they *know*), and shows a 4-part
DM briefing diff to merge or cherry-pick. A globe atlas (MapLibre, Azgaar worlds) shows territory over time; the VTT
(`vtt/`, formerly the separate repo `BriScanlon/vtt`, now archived) puts battle maps, tokens and fog on a table
screen, with a DM-only screen fed by the engine. Everything runs in **mock mode** (deterministic, no LLM/GPU).

## Services (docker compose, repo root)

| Service | Port (host) | What |
|---|---|---|
| `terminusdb` | 127.0.0.1:6363 | TerminusDB v11.1.14, the graph store (admin / `root`); localhost only, not on the LAN |
| `backend` | 8000 | FastAPI world engine (`backend/`), `/docs` for OpenAPI |
| `frontend` | 5173 | React DM dashboard (`frontend/`), proxies `/api` to backend |
| `vtt` | 8080 | VTT: FastAPI + SQLite + WebSockets, serves its built React app (`/dm`, `/table`) |
| `fmg` | 8070 | Azgaar's Fantasy Map Generator (MIT), self-hosted: `fmg/Dockerfile` builds upstream tag `FMG_REF` |

The backend reaches the VTT at `VTT_URL=http://vtt:8000` and host services (Ollama, ComfyUI) via
`host.docker.internal` (mapped with `host-gateway`). Settings live in `.env` (copy `.env.example`); VTT settings are
prefixed `VTT_` there. Never commit `.env`.

## Repository map

```
backend/
  main.py, config.py (pydantic Settings from env), api/routes.py (all REST routes, one file)
  graph/    schema.py (TerminusDB classes), store.py (GraphStore: branches, diff, merge, cherry-pick, campaigns),
            clock.py (today: the party's day, `WorldClock/main`), countdowns.py (`Countdown` nodes: due_day, actors,
            status coming|due|happened|failed|called_off; `known_ids` adds those its actors' side take part in,
            `agent_context` `coming_up`; `select_active_agents` wakes actors `SOON_DAYS` ahead, `world_arbiter` writes
            the day's event and sets `due`; the DM `settle`s it; frontend `views/ComingUp.tsx` on Play), calendar.py (the world's calendar: `Calendar/main` meta doc, `date_of(cal, day, realm)`, `anchor`; `realms` =
            per-Faction month/festival/era names; `Dates.of(world)` -> `text(day, who)` in who's realm's names (own,
            faction's, holder of where it is), used by every forecast prompt builder (`dates=`); same arithmetic in
            frontend/src/calendar.tsx: `useCalendar`, `Day`, `dayText`),
            world.py (WorldView: temporal + epistemic views), builders.py (doc constructors: entity, event, knows,
            relationship, end), briefing.py (4-part diff), seed.py (Greywater demo)
  simulation/ engine.py (LangGraph graph + nodes), dungeons.py (lairs raid, scatter, restock), models.py (Pydantic I/O for every LLM call), prompts.py,
            news.py (no LLM: `onward` passes rumours heard by `hi` to the `ONWARD` nearest unheard settlements,
            `heard_from`/`hops` on the Rumor, garbled by `GARBLE`, capped by `MAX_HOPS`/`HEARD_MAX`/`STALE_DAYS`,
            never dated before `lo`; called at the end of `propagate_rumors`. `send_letters`: `send_letter` intents
            (`message`, `about_id`; split off before the arbiter, run after `economy.step`) -> secret `letter` Event
            at the recipient's place on arrival (horse days), sender knows at `lo`, recipient on arrival unless
            `STOLEN`; `spies.watching` rings at either end may `INTERCEPT`),
            mutations.py (Mutator: applies WorldEventDrafts as docs), runs.py (run registry on disk, SSE),
            strength.py (battle strength from challenge ratings: Forces.side/lair/contest)
  llm/      client.py (OpenAI-compatible structured client), mock.py (deterministic stand-ins for every call)
  ingestion/ markdown (Obsidian), documents (pypdf/docling), audio (whisper), extract.py (LLM -> graph: nodes, edges,
            events; `ground` drops roles, ideas and sheet abilities), review.py (a preview as the DM corrected it), describe.py (descriptions rewritten from every source paragraph naming a thing, kind `prose`, `[dm] Descriptions from sources`; `scripts/describe_from_sources.py`; `pipeline.add_description` appends what later passages add; agent prompts `world.clip` them to `BRIEF_CHARS`/`SELF_CHARS`), resolution.py (aliases, realms, short names
            and titles among the note's own entities via `near`), pipeline.py (`plan_source` = everything a note
            would write, `dry_run`; never revives what the DM ended, `put_new`), catalogue_link.py (mentions ->
            SRD/homebrew srd_ref, challenge, species)
  atlas/    azgaar.py (Full JSON importer -> GeoJSON + PMTiles), sample_world.py (generated planet or region; `mesh="voronoi"` uses `atlas/worldgen/`),
            picture.py (a region from a picture of a map: terrain kinds -> generate's hooks `adjust_heights/_rain/_biomes/_polities`,
            `lake_min_cells`; named realms/places/rivers; `scripts/world_from_picture.py` reads painted maps' colours),
            sketch.py (the wizard's "From a picture of my own map", source `sketch`: `guess_corners` (plain paper, then
            what's unlike the desk inside its bounds; a scan = the whole picture), `flatten` (QUAD warp, `FLAT_PX`), `read`
            (`paper_white` evens out the light, stroke hues `HUES` -> kinds, grey shading density -> mountains, dark blue
            ink -> rivers, specks dropped; a `GRID_PX` grid), `build` (Picture + generate; every named place a town, its
            lands a province), `preview`; routes `/api/wizard/sketch...` keep files in `uploads/sketches/<id>/`, the made
            region is an ordinary `uploads/<upload_id>.json` (`wizard.builder.UPLOADED`); editor `views/SketchMap.tsx`),
            worldgen/ (native generation, epic #45: mesh.py Voronoi cells, terrain.py heightmap + plates,
            water.py priority-flood lakes, drainage, rivers + tributaries, harbours, climate.py temperature,
            wind-borne rain with rain shadows, Whittaker biomes, polities.py habitability, cultures, realms,
            towns + ports, balanced provinces, routes.py roads/trails/highways and sea lanes),
            service.py (atlas_state, place_detail), party.py (party knowledge/fog), party_map.py (overland image), cartography.py (its drawn look),
            travel.py (routes, roads, sea, paces; water only from harbour to harbour: `harbours` = atlas port burgs + `is_harbour` places, `BOARD_DAYS`, `STRANDED_DAYS`, `afloat`; `harbours=None` = any shore, as old tests expect; call `Travel.route`), terrain.py (pace by ground: `slowdown` per relief cell by biome and height; `route` = scipy Dijkstra over relief cells + road junctions, `Route.effort_km`; the straight line is always a candidate), local.py (zoom-in maps of any spot), tiles.py (the battle-map tile grid: maps snap to it and paint up to their neighbours),
            buildings.py (what each building of a town plan is: temple, inn, smithy, mill...; stored in the globe plan),
            batch.py (battle maps of a whole area in waves across the farm, #160)
  wizard/   spec.py, builder.py (World Builder's Guidebook-style new-world wizard, one commit per step),
            prose.py (real model rewrites template descriptions in a 6th `[setup] prose` commit; public facts only)
            own setting (`world.own_setting`): only the map's realms/provinces/towns, no invented people or history;
            `world.calendar` `plain`|`harptos` (`calendar.PRESETS`) + `year`: day 0 is the year's first day
  srd/      rules/*.md (SRD 5.2.1 as Markdown, one file a chapter, made by scripts/build_srd_rules.py from the PDF) +
            rules.py (split at every heading into `RuleSection` docs in their own database `RULES_DB`; `ensure` at
            start-up in a thread, reloading only when the files' hash differs from the `RuleBook`'s; `search` = BM25
            on rough stems, kept per commit; never creates the database), srd_5_2_1.json (generated, CC-BY-4.0) + catalogue.py (lookups, biome bestiary, NPC templates,
            homebrew layer) + homebrew.py (DM's own creatures/peoples/items/spells: library, import/export, world copies; spells:
            `catalogue.spell`/`spell_line`, Ask's `ask.spell` before the rules)
  vtt_link/ client.py (HTTP to the VTT), scene.py (Map links, footprints, DM scenes), session.py (map briefs,
            paint jobs, portrait tokens, session log -> forecast)
  simulation/economy.py prosperity, taxes, per-day upkeep, caravans, selling loot (docs/economy.md); atlas/shops.py shop sheets;
            atlas/resources.py raw materials per province from the land (yields, deposits, royalties, supply)
  dungeon/  kinds.py (kinds, XP budgets, traps, hoards), layout.py (levels of rooms + ways, seeded), stock.py (denizens
            by budget, traps, treasure), maps.py (a level -> Map Studio document), service.py (suggest, plan, save via
            found(), to_vtt: studio docs + hidden tokens; plan in <atlas>/dungeons/<uid>.json)
  assistant/ the DM assistant (page `#/assistant`, header nav, `views/Assistant.tsx`): tools.py (`find`/`look` read-only; changes =
            the cards' own functions (graph.edit/ties/motives/ending) run on a `Draft`, an in-memory stand-in for the
            store over main that keeps writes, so they're checked and build on each other; `apply` reruns one on the
            real store), chat.py (per-user `Conversation` in memory: `turn` = up to `MAX_STEPS` `structured(...,
            AssistantTurn, kind="assistant")` calls of tool calls or a reply (a JSON loop, not server tool calling),
            changes become `proposals`; `save` runs the chosen ones in order, one [dm] commit each, stops at the first
            that fails, 409 if main's head moved unless `force`); mock twin `llm.mock.assistant` (find + look only)
  graph/crossing.py the party crosses to another world (campaign): `leave` ends them there, `arrive` copies them in
            (their things, ties, knowledge of each other, wants, goals), `cross` does both, new world first
  jobs.py   the job tray: long jobs per user (in memory), each watched in its own thread until it ends
  agents.py helper machines (epic #137): join codes, keys (hashed, `<data>/agents.json`), offers and leases;
            helper/ the helper itself (`python -m helper`: lease, build in spawned processes, send back)
  tests/    pytest; integration tests need a reachable TerminusDB (skip otherwise)
frontend/src/ App.tsx (header, world menu, Play/World/Codex/Library, ＋ New quick capture), route.ts (hash routes), api.ts (all types + calls),
            ui.tsx, JobTray.tsx, views/{Session (#245: graph/tonight.py; the table in its middle is an iframe of the VTT's `/dm/embed` =
            `dm/EmbedPage.tsx`, which posts its height to the parent; `display.blackout` blacks out the table, with `display.card`
            words on it ("Between scenes"); Map Studio maps list their rooms there and in the DM panel `rooms` (`dm/Rooms.tsx`); Ask = `assistant/ask.py`, regex shapes then name search then the rules, no LLM), Play (Forecaster + Briefing), Atlas, History (canon undo), Ingest, Homebrew,
            NewWorld}.tsx, MapKey.tsx (the atlas key: colours copied from the atlas's layers, change them together)  (Atlas.tsx = the page: state, controls, side lists;
            views/atlas/: useAtlasMap.ts (globe + layer effects), mapLayers.ts (layer helpers, constants, town plans' layers), PlaceCard.tsx
            (the open card) + CardParts, Spot (right-click menu, add/move pins), FoundWizard, AtPlace, Ties, EditDoc, TownPlans, LocalMaps, Search)
vtt/        backend/app/{main.py (routes + /ws), state.py (TableService: table state, fog, view, tokens, scene,
            session log), tokens.py, db.py (SQLite), hub.py (WS fan-out by role), pipeline/ (jobs, flows, comfy, llm)}
            frontend/src/{table/TablePage.tsx, dm/*.tsx panels, components/*Layer|Canvas, lib/sync.ts (WS state)}
battlemap/  the battle-map worker (own service, not in compose: needs Blender + ComfyUI on a GPU PC): worker.py (FastAPI
            job queue), prep.py (plan -> window JSON), condition.py (pristine/kept/worn/overgrown from words; dry/warm/temperate/wet/cold climates; BUILDINGS; PEOPLES, CULTURES, DISTRICTS),
            blender/build.py (exec-chains scene3.py -> scene.py -> render.py), paint.py (ComfyUI tile painter),
            grade.py, furnish.py, scripts/ (fetch_assets.py, setup_comfyui.ps1/.sh), workflows/paint_tile_api.json
scripts/    seed_demo_world.py, import_azgaar.py, build_srd_catalogue.py, llm_smoke.py (each LLM call once),
            forecast_check.py (a whole forecast on the real model, timed per step and per call type),
            move_demo_to_region.py (move an existing demo off the old planet map)
docs/       azgaar-field-guide.md (how to make/export an Azgaar world), worldgen.md (native generation, knobs)
```

## Core model and invariants (break these and things go subtly wrong)

- **Bi-temporal documents.** Every node/edge has `in_world_start` / `in_world_end` (valid time, in-world days) plus
  TerminusDB commit history (transaction time). Never delete facts: end them with `builders.end(doc, day)` and add a
  new doc. `WorldView(docs, day)` filters to what is active on that day; `w.max_day()` is "now" on a branch.
- **Today vs the last day** (`graph/clock.py`): `w.max_day()` is the last day canon holds facts for, which a merged
  forecast pushes past the table (events still to come); `w.today()` is the party's day (`WorldClock/main` meta doc,
  else `max_day`). DM-write and view defaults use `today()` (edit, ties, found, companies, local, dungeons...); canon's
  atlas opens on it (`atlas_state` `today`); `/meta` `current_day` is it. `after_session(store, run)` moves it on to
  the session's `end_day` (never back) after a merge or cherry-pick into main; `PUT /api/world/today` and the calendar
  dialog set it. Forecast branches still use `max_day`.
- **Whereabouts** (`graph/presence.py`): an entity's `location` is where it is *now*; each earlier stay is a closed
  `PresenceEdge` (`who`, `place`, start, end; `schema.HISTORY_TYPES`, not in `EDGE_TYPES`). `WorldView(docs, day)`
  puts movers where a stay covering `day` says (`_where_they_were`, copies in `docs` and `all`); `w.saved(id)` is the
  doc as stored: **write back `saved`, never a past day's view** (`edit.edit`, `ending`, the Mutator do). `plan_move`
  (pure) changes the stay covering the day: the latest one closes it and sets `location`, an earlier one is split.
  Forecast: `Mutator.move` (not within one settlement unless asked), actors arrive at the event's place, `draft.moves`,
  verb `travel`, party members follow the party's actions; briefing `shifts.moves`; cards `whereabouts`; the Atlas
  reloads the open card when the day/view changes and `travelNext` waits for the map (`ready`).
- **Companies** (`graph/companies.py`): `Company` (kind in `COMPANY_KINDS`, faction, leader, `troops` of `srd_ref`,
  location); Characters join with `company`. `march` writes a `JourneyEdge` (`HISTORY_TYPES`; who, from/to, pace,
  `route` JSON path, km) from the day to arrival and moves the doc (and members with it in that settlement) at once
  with `plan_move`; a view of a day inside a journey drops `location` and sets `on_road` (`on_road(j, day)`: position
  at midday, `ahead`/`behind`), which `travel.coords`/`service._coords` use. `max_day` ignores JourneyEdge ends.
  `strength.Forces.side` adds companies with a location (a faction musters all of its own). `atlas_state`
  `companies`/`marches`; Codex `companies`; card `on_road`, `strength`; route `POST /world/march`.
  Forecasts (`simulation/warfare.py`, called from `world_arbiter` on its Mutator): `send_armies` (a faction's hostile
  or army-paced draft takes its nearest idle `FIGHTERS` company: `march` from `lo`, the draft's day = arrival, the
  company joins `actor_ids`), `battle` (after each applied event: `LOSS` won/lost, the loser's companies `march` to
  their faction's seat), `recruit`, then `intercepts` (hostile pairs within `INTERCEPT_KM`, checked `STEPS` times a
  day, the stronger wins, a `conflict` event) and `upkeep` (per day: `economy.SOLDIER_GP_DAY` a trooper, income in first;
  `DESERT`; caravans pay none). `warfare.march` also writes
  sightings (`SIGHT_KM`). `Mutator.move` never moves a Company: companies only march. Node `_data.companies`;
  briefing `shifts.companies`.
  Spies (`simulation/spies.py`, after `intercepts` each round): `watching` = `spies` companies standing in a
  settlement; `report` makes the faction KNOW each of the round's events there (not its own) at event day + horse days
  to its seat (members at once); `hunt` rolls `rng_for(seed, round, "spies", id)` against `CATCH` (+busy, or
  `CATCH_KNOWN` if the holder (`_holder`: settlement's or its province's controller's side) knows the ring): an event,
  the company ended, members lose `company`, holder KNOWS ring + faction, trust `SOURED`. Spies don't fight
  (`intercepts`, `Forces.side`); the card has `watching`.
  Adventurers (`simulation/quests.py`, `adventure` before `intercepts`): an idle `adventurers` company standing at a
  lair (`lairs`: places with living monsters) fights at `lo + 1`; else `choose` (known via faction, members and the
  town's characters' `known_ids`; strength <= `BRAVE` x its own; <= `QUEST_DAYS` on foot; feared ones x `BOUNTY`)
  and `march`, fighting on arrival if within the round. `fight`: p = logistic((mine - theirs) / `SPREAD`), seeded
  roll; won = monsters `killed_ids`, items there OWNS to the leader; lost = losses, `DEATH` chance of the weakest
  member dying, march home.
- **Reads are kept by commit** (`GraphStore.all_documents`): a branch read asks for its head (~0.03 s) and gives a
  copy (JSON text in `_DOCS`, `DOCS_KEPT` entries, shared by every store/request) of what was read at that commit,
  fetching (`_fetch`, the document API at `commit/<id>`, not the client library: 0.5 s quicker) only when something
  was saved since. Orelin's 3,859 docs took ~1.6 s on every request; now ~0.04 s. Callers may change their copy.
  `main.SlowLog` logs `slow request <method> <path> <s>` past `SLOW_S` (1 s): grep the backend's logs for what to
  speed up next. The Atlas's automatic load skips a request it already has (`loadedFor`): opening on today used to
  fetch the state three times.
- **Branches.** TerminusDB branch ids can't contain `/`: `forecast/session-14-…` is stored as
  `forecast--session-14-…` (`to_branch_id`); API and UI use the slash form. `main` is canon.
- **Campaigns** = one TerminusDB database each (`campaign_<slug>_<n>`); the active one is remembered in
  `<data>/active_campaign.txt`; use `graph.store.get_store()` in request code. The Greywater demo is `living_world`.
- **Multi-user** (`AUTH_MODE=header`, `docker-compose.multiuser.yml`): `auth.py` reads the user from the proxy's
  headers (`X-authentik-username`, groups; `X-LWE-Proxy-Key` must match `AUTH_PROXY_SECRET`); `main.UserMiddleware`
  (pure ASGI) sets `auth.current()` and a per-request store (`store_for(access.active_for(user))`), so `get_store()`
  is the user's open world, and refuses non-GETs on a world they can't write (except `OWN_CHECKS` routes, which check
  for themselves). `graph/access.py` (`access.json`): owner / shared / admin / demo (read-only) / none. Start threads
  for long jobs with `auth.spawn` (copies the context: same user, same world), never bare `threading.Thread`, if they
  call `get_store()`, `homebrew.library()` (per user: `homebrew_library_<user>`) or the VTT. `vtt_link.client` sends
  `X-LWE-Table` + `X-LWE-Engine-Key`; the VTT gateway (`vtt/backend/gateway`) runs one `app.main` process per user
  (`/data/tables/<user>`) and a no-sign-in screen listener (:8001, `/join/<key>` cookie, table role only).
  `AUTH_MODE=none` = one admin `local`: single-DM behaviour, no `access.json`.
- **Writes** go through `store.upsert(docs, branch, message)`; commit messages are prefixed (`[forecast]`,
  `[vtt]`, `[party]`, `[atlas]`, `[setup]`). Ids are deterministic: `graph.schema.stable_uid(prefix, *parts)` and
  `graph.schema.doc_id(type, uid)` (`"Location/the-drowned-lantern"`).
- **Epistemic rule.** Agents (Characters, Factions) may only reason over `WorldView.known_ids(agent)`: their
  KNOWS/BELIEVES `EpistemicEdge`s plus location, controls, relationships, goals. `agent_context()` is the only
  slice an agent prompt sees. Knowledge spreads via event witnesses and rumors.
- **The party** is the Faction with `is_party=True` (+ member Characters). The atlas **Party view** applies the same
  rule to the players: visited (KNOWS marks on Locations, places of events the party acted in, members' locations,
  and their parents) / heard of (anything else known) / fog. DM marks are EpistemicEdges from the slider's day.
- **Geography.** Locations/Provinces carry lon/lat on the campaign planet (Earth-sized radius). Buildings sit a few
  km off their town only so markers don't overlap: **travel treats places in one settlement as no journey**.
  `atlas.travel.coords()` resolves anything to a position (parent, location, headquarters, province, faction land).
- **Maps.** A VTT battle map linked to a place is a bi-temporal `Map` doc (`vtt_map_id`, `metres_per_px`,
  anchor lon/lat; `source` = the tabletop asset's, `generated`/`battlemap` = `painted`: the card shows the AI badge); a new link ends the previous one that day. AI maps are 140 ft = 28 five-foot squares across, so
  footprints are ~43 m and only visible at globe zoom 11+ (raster layers `fp-<id>`).
- **Long jobs and the job tray** (`jobs.py`): a route that starts a VTT painting, town plan, own plan, portraits or
  plan redraw calls `jobs.track(..., poll=...)` (`_track_vtt` in `routes.py`); the watcher thread polls until the job
  ends. For VTT jobs the poll is `session.collect`, which links the finished map, so maps land even if no page polls;
  `collect` takes a lock per VTT job because the page and the watcher may both call it. `GET /api/jobs` adds the
  campaign's forecast runs (`simulation.runs`) and `jobs.tabletop` (#251): the VTT's own `GET /api/jobs` as
  `kind: "tabletop"` entries, less those an engine job tracks (`ref`, or `refs`: portraits, a battle-map batch), hidden
  per user on dismiss; a finished one tagged `lwe:<place>` (and `lwe-world:<db>` matching, or none) is `collect`ed
  (linked) once per process, only when the user can write the world. Portraits: `jobs.vtt_jobs(on_done=)` calls
  `scene.resend_if_shown` (the VTT's `GET /api/scene` names the same place: sent again with the same branch, day, map).
  `/api/jobs` is in `main.OWN_CHECKS` (allowed on read-only worlds).
  Frontend: `JobTray.tsx` (polls 3 s while running, else 30 s, and on `WROTE_EVENT`, which `req` fires after every
  successful non-GET), `friendly()`/`ApiError` in `api.ts`. Atlas writes go through `await confirmWrite(what)` (async, in
  `views/cardParts.tsx`, set by the Atlas each render): it `ask()`s first when the day slider is before today.
- **Engine -> VTT is push-only.** The VTT never calls the engine (its *Open in the World atlas* links are plain
  links: `ENGINE_PUBLIC_URL` -> `/api/config` `engineUrl`, `vtt/frontend/src/lib/engine.ts`). Scenes (`POST /api/scene`) and the session log
  are **DM-socket only**; hidden tokens never reach `role=table` sockets (per-role `tokens` message). Token pictures
  are looked up from the VTT asset library, never trusted from clients.
- **Homebrew** entries are `CatalogueEntry` docs (meta type; `home:<uid>`, SRD-shaped JSON in `data`). The library
  is its own database (`HOMEBREW_DB`, not listed as a campaign); the wizard copies it into each new world, and
  `homebrew.overlay_entries(store)` = the campaign's copies, then the library. Code that resolves `srd_ref` or picks
  from the catalogue must run inside `with catalogue.homebrew(entries):` (a ContextVar; set it inside worker
  threads): `data()` then puts homebrew first and drops SRD entries it `overrides`. `srd_ref` holds `home:` ids too
  (the design doc's rename to `catalogue_ref` was not done).
- **Overland party map** (`atlas/party_map.py`) is rendered server-side with Pillow/shapely, uploaded to the VTT
  tagged `lwe-overland:<db>` (shown "contain", no battle grid), replaces older ones, and redraws itself after a
  party-knowledge mark while it is on the table. Its look comes from `atlas/cartography.py` (pixel-space helpers:
  `smooth` = morphological close/open at the cell size + Chaikin + a *position-seeded* wobble, so shared edges bend
  alike; washes, ripples, tapered rivers, parchment; serif = DejaVu Serif from `fonts-dejavu-core`). Everything is
  seeded from the atlas slug, so redraws are identical. `relief.geojson` (one point per land cell: `h`, `b`) is
  written on import but kept out of `LAYERS`/tiles and the WorldAtlas layer list.
- **Terrain symbols** (#55, `atlas/symbols.py`): `kinds_for(h, b)` maps a relief cell to symbol kinds and densities
  (mountain h>=66, hill 50-66, downs 40-50 on open ground, forests/ground by biome); `place` scatters them per cell (inside
  the cell's own area: nearer it than any other cell) at fixed pixel sizes (`SIZE`, `SPACING`; capped by `budget`), keeping off the `avoid` mask (rivers, roads, towns)
  and inside the land mask; `cliffs` and `crossings` add coast hachures and bridges/fords. The party map (symbols at `SYMBOL_SCALE` 0.6) builds the
  avoid mask, draws symbols, then rivers and roads over them. Unknown fog is alpha 253 so no ink shows through.
- **Places and furniture** (#56): `emblems.emblem_for(kind, name)` (settlement rank, then type, then name keywords)
  and `emblems.draw`; `frame.Labels` places text at the first candidate that overlaps nothing (placed labels and
  `reserve`d boxes), else leaves it off. The party map lays out everything *before* drawing the world (so terrain
  symbols avoid the lettering): furniture boxes, place symbols (`_lay_out_places`; only capitals, cities, landmarks
  and the party's place reserve a box; symbol and font scale by median town spacing), province names, then realm
  names on their own faint layer. Fog is parchment (`FOG`), aged together with the map; `neatline` paints the margin.
- **Parchment atlas tiles** (#57, `atlas/parchment.py`): `render_tile(slug, z, x, y, style)` draws through
  `party_map.draw_world` (shared with the party map) with a `MercatorTile` projection, `SS=4` at 1024 px then scaled to
  512 (served as 256 css px); seamless because `cell_px` is fixed per zoom, `wobble=False`, `budget` unlimited and
  `keep` = tile + a band both neighbours draw. Cache `<atlas>/<slug>/parchment/<VERSION>/<style>/z/x/y.webp` (written whole: `.part` + `os.replace`), removed by
  `import_world`. Frontend: raster source `parchment` (z3-15) above `biomes`, toggled by `look`; it hides biomes,
  rivers, roads and sea lanes and recolours `label-*` to ink. `waters.geojson` is served and lettered (`label-water`).
- **Drawn ahead, once:** `warm_plan` = the region's land tiles (up to `parchment_warm_zoom`), then the world round
  the region's (`tiles_over_land(outer=True)`, `outer/land.geojson` copied +-360) up to `OUTER_WARM_ZOOM` 6, at
  most `OUTER_WARM_TILES` (zoomed-out views were mostly these, 3-8 s each when first looked at). `render_tile` draws a
  tile once at a time (`_drawing`: a second request for it waits, `DRAW_WAIT_S`). Start-up draws every world on
  disk (`warm_all`, the default campaign's first, one after another; it used to be the default campaign's only).
  Bridges and fords from `BRIDGES_FROM` (tile zoom 8; party map: `SHOW_TOWN_SYMBOLS`): far out they crowded the land.
  `_forget_far_bridges` drops a world's older tiles below that once (marker `BRIDGES_REDRAWN`), keeping `VERSION`.
- **Level of detail:** `party_map.closeness(places, proj)` = median town spacing / 40 base px; thresholds
  `SHOW_TOWN_NAMES` (0.75), `SHOW_TOWN_SYMBOLS` (0.5), `SHOW_PROVINCES`/`SHOW_BAYS` (0.6), `SHOW_LAKES` (0.75); terrain
  `density` = closeness clamped to 0.45-1 (`symbols.place(density=)`). Tiles: `parchment.terrain_density(z)`,
  `TOWN_SYMBOLS_FROM` 8 (tile zooms run ~1 ahead of the globe's), cache path includes `VERSION` (bump it when the drawing changes). Atlas label `minzoom`s in
  `Atlas.tsx` (towns 6.5, cities 5, local 9, provinces 6, `label-water` 3, `label-water-small` 5.5).
- **Drawing ahead** (`parchment.warm_in_background(slug, style)`): one daemon thread per atlas folder + `VERSION` +
  look draws `warm_plan` (tiles over land, `tiles_over_land`, zoom by zoom up to `parchment_warm_zoom` 8, whole zooms
  up to `parchment_warm_tiles`), skipping cached tiles and deleting other `VERSION` folders. `colour` is started by
  `import_world` (after `forget_warm`), the wizard's `_build_world` and `main._warm_parchment` at start-up; the tile
  route starts the look it was asked for (a no-op once running or finished). Viewers' `render_tile` calls bump `_asked` and the warmer waits for 0.
  `tests/conftest.py` sets `PARCHMENT_WARM_ZOOM=0` so test imports don't start threads; tests call `warm` directly.
- **Villages** (#72, `atlas/villages.py`): `find_villages(layers, seed)` from relief/burgs/roads/rivers/land (km frame,
  candidates per cell by `BIOME_HAB` x height x "settled" (`cartography.value_noise`, `SETTLED_OCTAVES` 60/20 km),
  greedy best-first, each spot with its own room (`SPACING_KM` 8 scaled by land, settledness, road/river x0.75, near a
  town x0.7, random 0.7-1.3; two spots need `(room_a + room_b) / 2`), `TOWN_CLEAR_KM` 4, then hamlets beside villages
  (`HAMLETS_NEAR`, `HAMLET_KM`, `MIN_GAP_KM`); over `MAX_VILLAGES` 16000 every room is stretched); names = `syllables()` of the 6 nearest towns recombined
  (`make_name`, unique, never a town's). Seed is `seed_of("villages", slug)` both in `AzgaarWorld.layers` and in
  `ensure_villages(folder, slug)` (backfill for older atlases, called by the files route and `parchment._region`), so
  they match. Not in `LAYERS` (not tiled, not graph docs): the globe loads `villages.geojson` as its own source
  (`villages` circles, `label-village`/`label-hamlet`; hidden in the party view); parchment draws them from tile zoom
  `VILLAGES_FROM` 10. nginx gzips GeoJSON.
- **Tile speed** (#72): `party_map._features`/`_shapes` cache each layer's parsed features and built shapes per file
  version (`st_mtime_ns`, so a re-import is re-read); `draw_world` skips features whose bounds miss the frame. A tile
  is ~0.5-1.2 s after the first one of a world (~5 s to load). `symbols.place` scatters a cell's spots over +-`SPREAD`
  cells (numpy, seeded per cell) and keeps only those nearest that cell (grid buckets), so terrains meet along cell
  edges: close in, a cell is wider than a tile and the old squares showed as a patchwork. `PATCHY` kinds (woods, open
  ground) are thinned by `patchiness()` = value noise in cell units at the *map* position (`place(origin=)`: tiles
  pass `proj.ox/oy`), so cover has glades and clumps yet tiles agree. Tiles use one `cell_px` per zoom (region's
  middle latitude): per-tile latitude made rows of tiles disagree. Parchment `VERSION` v7.
- **Tile drawing speed:** tiles are drawn in `parchment_workers` (3) spawned processes (`_drawn`; a tile is pure
  Python drawing, so threads took turns; 0 = inline, as in tests); a worker only looks for the outer world
  (`_draw(start_outer=False)`), the server starts it. Close in, where a cell's square of candidate spots is wider than
  `symbols.BLOCKS_FROM`, `symbols._block_spots` scatters them per `BLOCK_PX` block of the map (seeded by cell and block),
  only for blocks in the frame (zoom 13 went from 2.9 s to 0.7 s a tile). From `PLANS_FROM` (12) a town with a plan on
  the globe (`towns/*.geojson`) gets clear ground (`avoid_shapes`) and no symbol; `townmap.place_on_globe` drops the
  cached tiles round it (`forget_plan_tiles`). Parchment `VERSION` v14, `MAX_ZOOM` 15. The world round a region keeps out of its map frame (`region_frame`, from `source.full.json`) and a `HARD_RING_KM` off its coast, is `SEA_SHARE` 0.70 sea, and carries `outer.VERSION`: an older one is made again (`made()`).
- **The rest of the world** (#74, `atlas/outer.py`): `generate_world` runs `sample_world.generate` (Voronoi) as a
  planet-sized region (`PLANET_KM` 360 x 160 deg, `CELL_KM` 100, `centre` = the region's longitude, `syllables` =
  `outer.SYLLABLES`, `province_km2`, `town_spacing_km`, `river_threshold` `RIVER_CELLS`, `edge_falloff` 0,
  `noise_scale` `NOISE_SCALE` 7: terrain noise and plates at a region's scale in km) with `adjust_heights=Carve`:
  `ring_km` = distance from the region's coast (900 samples, 0 on its land) + noise; sea within `RING_KM` 900, the
  ocean opened on some sides (`OPEN_KM`), land raised at `NEIGHBOURS_KM` until `NEAR_LAND_SHARE` 0.15 of the band is
  land. Those generator parameters all default to the old behaviour (a region and the hex planet hash the same).
  `build` writes `outer/` (`FILES` layers via `AzgaarWorld.layers(extras=False, coast_points=COAST_POINTS)`, land,
  biomes and rivers simplified to `SIMPLIFY_DEG`, provinces empty; `labels.geojson`; `tiles.pmtiles`; `meta.json`
  with `cell_km`); a planet map gets a `{"none": ...}` marker. `ensure(folder, slug, wait=)` (lock per folder; off
  when `atlas_outer_world` is false, as in tests: `test_outer.py` shrinks the planet), `ready()`. Callers:
  `parchment.warm` (waits), `_draw` (starts it; tiles drawn before it's ready aren't cached: `_draw` returns
  `(data, final)`), `atlas_state` (`atlas.outer`), route `/api/atlas/files/{slug}/outer/{name}`; `import_world` removes
  it. `draw_world(outer={"dir", "cell_px", "cell_km_deg"})` reads its layers via `_shapes(Path)` and scatters its
  relief in a second `symbols.place` at its own cell size; its burgs are drawn like the region's. Lakes are split
  from land before clipping (`_land_parts`) and drawn on their own, so a lake the frame cuts isn't drawn as sea.
  Globe: an `outer-base` PMTiles source added once `atlas.outer` is true (polls every 30 s until then), layers
  `outer-land/-biomes/-rivers/-roads` under `parchment`, `outer-towns`, `label-outer-town`, `party-fog-outer`, and
  `outer-labels` (`label-water-ocean`, `label-outer-land`). Generator speed-ups for planet sizes: numpy in
  `routes.plan` (joining a landmass's networks), `polities.build` (town spacing) and `_balanced_seeds`. Parchment
  `VERSION` v12.
- **Shaped lands** (`atlas/shaped.py`, `<atlas>/lands.json`, `FILE`): the DM's own countries beyond the region,
  each a box (`centre`, `size_km`; `Land.uv`/`lonlat`, box units -1..1, v north) with `mountains`/`river`/`coast`/
  `highlands`/`dry`/`desert`/`peaks`/`rain`/`states`/`places`/`syllables`. `Shaper(lands, seed, clear)` is passed
  through `sample_world.generate`'s hooks: `adjust_heights` (`heights`, blended by the feathered `weight` x
  `clear` = the region's sea ring from `Carve.ring_km`; the coast's sea reaches `sea_km` past the box),
  `adjust_rain` (new: after precipitation, before hydrology; the land's `rain` replaces the belt's) and
  `adjust_world` (new: on the finished raw; `name_world` adds realms + cultures, renames towns in the land's tongue,
  moves the nearest town within `PLACE_KM` to each place else makes one, sets capitals, names the valley's river
  `named: True`; reserved place names aren't reused). `outer.generate_world(lands=)`, `outer.build` writes
  `meta["lands"] = shaped.stamp(...)` (sha1, None with no file) and `made()` compares it, so editing the file remakes
  `outer/`; `blocks.from_world(carve=)` puts `{"stamp", "names", "places"}` in `frame.json` meta (`load` refuses a
  frame whose stamp differs) and keeps `named` rivers; `blockgen` names towns of a land's cultures in its tongue,
  puts the notes' places (and capitals) on their cells (`kind: "port"` = a port) and gives a block river near a named
  frame river its name. No file = everything byte-identical to before. Tests: `tests/test_shaped.py`.
- **The world in blocks** (epic #128; phase 1 #129, `atlas/blocks.py`): the planet detailed at the region's ~20 km
  cells in `BLOCK_KM` (2000) blocks, because `AzgaarWorld.layers` on a whole planet is ~quadratic (shapely ops against
  planet-wide shapes: 219 s at 100 km cells, 1,544 s at 60 km). `ensure_frame(folder, slug)` reruns
  `outer.generate_world` (same seed, same planet as `outer/`, ~15 s) and saves `outer/frame.npz` (per-cell `ARRAYS`)
  + `frame.json` (big rivers, `TRUNK` routes, states, capitals, blocks; `FRAME_VERSION`); `outer.build`/`import_world`
  removing `outer/` drop it too. Grid: `block_grid(centre_lon)` equal-area rows of `BLOCK_KM` over +-`LAT_MAX`, ids
  `"<col>_<row>"`, `block_index` vectorised; `Block.kind` land | sea | region (touches the region's map frame; it may
  still hold land outside it, `land_cells`, which blocks must detail).
  Phase 2 #130, `atlas/blockgen.py`: `build_block(folder, slug, frame, id)` -> `outer/blocks/<id>/` (`LAYER_FILES` +
  `meta.json`, `BLOCK_VERSION`; timing only logged/returned so rebuilds are byte-identical). `generate_block` makes an
  Azgaar-shaped raw over `area_of(block)` (square + `MARGIN_KM`) from worldgen pieces, not `sample_world.generate`:
  `Field` (cKDTree over the frame: `smooth` Gaussian of coarse values, `height` + `DETAIL` noise via
  `value_noise3`, `rain`, `polity` = nearest coarse land cell to a noise-shifted point), `carve_rivers`
  (`river_course` = frame river densified + meander noise; floor = cumulative min, inflow = frame flux x cell-area
  ratio where it enters), `hydrology(lake_min_cells=10**9)` (local lakes disagreed across edges), towns spaced by
  `room` from habitability (a per-block quota made seams), distances on `_to_plane` (orthographic, km). The area's
  edge cells are written as sea: a land outline along the frame is one long straight segment and `detailed_coast`
  displaces in proportion to segment length (it cut hundreds of km into blocks). `clip_layers` to `keep_shape`
  (square less the region's frame). Full-size: ~19k cells, 40-75 s (layers ~85%), ~0.6 GB a block.
  Phase 3 #131, `atlas/blockrun.py`: `build_all(folder, slug, workers=, stop=, limit=, status=, on_block=)` builds
  `order(frame)` (blocks with `land_cells`, region blocks first, then by distance to the region's centre) less
  `pending`'s made ones, clearing `*.part`; workers are spawned processes (`_build_one` reloads the frame from disk;
  `os.nice(10)`), at most `workers` in flight. `start(folder, slug)` = daemon thread per folder, keyed by frame +
  block versions, only when `atlas_world_blocks` and `outer.made` and not a planet marker (`outer.build` replaces
  `outer/`, blocks included). Started by `main._world_blocks` -> `start_all()` (every atlas folder on disk, so every
  user's worlds), `service._outer_ready` (atlas opened) and `outer.ensure`'s background thread when it finishes;
  `forget` on import. `/api/jobs` adds a `kind: "world"` entry per atlas of the open world (`_world_block_jobs`;
  JobTray shows no remove button for it). Tests use `workers=0`: spawned workers don't see monkeypatched settings
  (and on Windows a spawned pool needs a real `__main__` file, not stdin).
  Phase 4 #132: `build_block` also writes `tiles.pmtiles` (`TILE_LAYERS`, `service.build_tiles(folder, layers)`;
  `BLOCK_VERSION` 2; tests skip it in byte-identical checks). `blockrun.publish` tile-joins made blocks into
  `outer/detail.pmtiles` + `outer/detail.json` (`v`, `blocks`, `tiles`, `mask` = their `keep_of` squares), at most
  every `max(PUBLISH_EVERY_S, 3 x last join)` and at the end; `atlas_state.atlas.outer_detail` (`_outer_detail`).
  Globe (`Atlas.tsx`, effect after the outer world's): `outer-detail-sea` over the coarse layers inside the mask,
  `detail-*` layers, `party-fog-detail`, coarse towns filtered `!within mask`; reloads every 60 s while `building`.
  Parchment: `blockrun.blocks_at(folder, rect)` -> made blocks, `cut`, `pending` (a tile touching an unmade land
  block isn't `final`, so isn't cached); `draw_world(outer={"blocks", "cut"})` cuts the squares out of the coarse
  shapes and keeps each world's terrain symbols to its side by where they stand. **Symbols are seeded by stable
  cell ids** (`_relief_px(ids=True)`, `symbols.place(ids=)`; blocks `_block_key * 1e7 + index`): seeding by index
  into a per-tile selection of cells (the coarse world did) gave seams. Parchment `VERSION` = `v15-b<BLOCK_VERSION>`.
  Helpers (#138): `build_all(helpers=True)` (as `start` runs it) also `agents.offer`s its queue: helpers `take` from
  the far end, local workers from the near end (`near()` re-checks `block_made`); a helper's tar goes through
  `blockrun.receive` (only block files, id + version checked, tiles made here if missing); leases not renewed in
  `agents.LEASE_S` go back (`give_back`); the build waits for leases out before ending and `withdraw`s its offer.
  `ensure_frame` returns the frame *as saved* (`load`): bounds are rounded to 6 places on disk, and an in-memory
  frame built blocks a hair different from workers/helpers reading the file. Agent routes skip `UserMiddleware`
  (`main.AGENT_PATHS`); `/api/machines` is in `OWN_CHECKS` and checks `auth.current().admin`. Machines page
  (#139): `views/Machines.tsx`, route `#/machines`, linked from `StatusMenu` for admins; `/api/machines` also gives
  `engine_url` (`agent_public_url`) and `versions` (a machine on other versions shows "needs update").
  Linux installer (#140): `helper/install.sh` / `uninstall.sh` served by `/api/agents/install.sh` with `@ENGINE@`
  filled in (LF only: `.gitattributes`); it unpacks `/api/agents/package.tar.gz` (`helper/package.py`: the backend
  less tests and caches, fixed mtimes; `code_version` = its fingerprint, sent in `versions()["code"]`, "older code" on
  the page) into `/opt/lwe-helper/app`, a venv of `requirements-helper.txt`, joins with `--join-only`, and writes a
  systemd unit (`LWE_HELPER_CONFIG` = settings path). The helper's code must not import the graph store, FastAPI or
  AI clients (`test_a_helper_needs_only_its_own_requirements`): that's why `build_tiles` lives in
  `atlas/vector_tiles.py` (re-exported by `atlas.service`).
  Windows (#141): `helper/msi.py` builds an .msi with `wixl` (apt `wixl` in the backend image; WiX 3 dialect, and
  wixl has no `Directory=` on custom actions, so powershell.exe runs through the `POWERSHELL` property: type 50,
  deferred, `Impersonate="no"`) holding `install.ps1`/`uninstall.ps1` (UTF-8 BOM + CRLF for PowerShell 5.1);
  `ENGINE`/`JOIN` properties baked in (`JOIN` " " when none: the script trims it). `install.ps1`: own Python
  `$PythonVersion` (python.org's NuGet zip, `python.exe` Authenticode-checked: Python's own installer can't run inside
  the .msi's installation, Windows runs one at a time), `package.tar.gz`, venv, join,
  icacls (LocalService), scheduled task "LWE Helper" (`--log` to `%ProgramData%\LivingWorldHelper\logs`). Route
  `/api/machines/helper.msi?code=` (admins). Learned on a real install: custom actions use `Sequence=` numbers
  (wixl put `Before="RemoveFiles"` ahead of `InstallInitialize` once `MajorUpgrade` was there: error 2762); keep
  `msi.VERSION` at 1.0.0 (`AllowSameVersionUpgrades`: wixl then writes no row for older versions); `icacls /T` with
  `(OI)(CI)` left files with an empty ACL, so grant on folders and `/reset` what's inside; a folder moved from the temp
  folder keeps its ACL (the Python one is reset every run); a repair/upgrade re-runs install.ps1 with a used code, so
  it skips the join when `helper.json` exists.
  Ollama pool (#142, `llm/pool.py`): helpers add `capabilities.ollama` = `{url: http://<lan ip>:<port>/v1, models}`
  to every lease poll (`helper.run.ollama`, looked at every `SERVICE_S`; `--no-ollama`); `agents.services(kind)` =
  enabled, online machines' reports (http(s) urls only). `pool.endpoints()` = `LLM_BASE_URL` + helpers serving
  `LLM_MODEL` (`serves`: no tag means `:latest`) that pass `healthy` (GET `/api/tags` from the engine, cached
  `HEALTH_S`); off in mock mode or `LLM_POOL=false`. `LLMClient.structured` takes one per attempt (`pool.take`: least
  busy under `LLM_CONCURRENCY`, ties to the base), `pool.failed` rests it `COOLDOWN_S`; `self.client` stays the base's
  client (tests fake it), helpers get `_helpers[url]`. Thread pools in `simulation/engine.py` and the wizard's prose
  use `pool.parallelism()` = `LLM_CONCURRENCY` x servers.
  ComfyUI pool (#143): helpers add `capabilities.comfyui` = `{url, gpu, vram_gb, models: {folder: [files]} | None}`
  (`helper.run.comfyui`; `--no-comfyui`). `vtt_link/comfy_pool.py`: a thread (`start`, from `main._world_blocks`)
  pushes reachable ones (`GET /system_stats` from the engine) to the VTT's `PUT /api/comfy-pool` when the list changes
  (and every `REFRESH_S`); the gateway answers that route itself (engine key only) and writes `DATA_DIR/comfy_pool.json`,
  which every table process reads (`COMFY_POOL_FILE`). VTT `app/pipeline/comfy_pool.pick(base, graph)`: `needs(graph)`
  (model inputs -> folders), `fits`, shortest ComfyUI `/queue`, the configured URL on a tie or when nothing answers;
  used by `flows.comfy_image`/`comfy_loop` and per picture in `studio/packs.paint`. Battle maps: the VTT adds `comfy` to
  the worker request and `battlemap/comfy_pick.pick` chooses (with no pool the old `paint.reachable(COMFY_URL)` check).
  `/api/machines` deep-copies capabilities before annotating them (they are the stored reports the pools read).
  Battle-map farm (#158): helpers add `capabilities.battlemap` = `{url, key, ok, lanes, blender, assets, comfy}`
  (`helper.run.battlemap`: the local worker's `/health`; `battlemap_port`/`battlemap_key` from env or helper.json;
  `--no-battlemap`). `vtt_link/battlemap_pool.py` pushes reachable ones with their keys to `PUT /api/battlemap-pool`
  (gateway: engine key, `DATA_DIR/battlemap_pool.json`, `BATTLEMAP_POOL_FILE` per table); `/api/machines` drops the
  key. VTT `pipeline/battlemap_pool.pick()`: configured `BATTLEMAP_URL` + pool, least `active`/`lanes` from each
  `/health` (worker's `active` = queued + running jobs), configured on a tie; `battlemaps.render` picks and POSTs
  under one lock, then polls that worker. `JobManager` runs battle maps outside the GPU queue (`_farm_one`, up to
  `BATTLEMAP_AT_ONCE`).
  Helpers run the worker (#159): `helper/package.py` `entries()` adds `battlemap/` (beside the backend on the engine,
  inside `app/` on a helper; the image copies it to `/app/battlemap`); `helper.run.WorkerKeeper` starts
  `uvicorn battlemap.worker:app` when helper.json has `battlemap_blender` (+ `battlemap_assets`, `_work`, `_key`,
  `_port`), restarts it after `RESTART_S`, stops it before exiting (so an update can swap the code); before an update
  `drain(say)` leaves the farm (`SHARE["battlemap"]` off, `say_updating` every `CHECK_S`) and waits until the worker's
  `active` has been 0 for `QUIET_S` (at most `DRAIN_S`). Blender: `render.gpu()` tries OPTIX, CUDA, HIP, ONEAPI
  (`DEVICE`), `denoise_on_card` tries OptiX (bl_rna's static enum never lists it) and falls back to OIDN. The worker
  runs `blender/device.py` once at start-up (`_probe_device`; `BATTLEMAP_PROBE=0` skips it): `/health` `gpu`
  true/false/null + `device`; the helper reports `farm` = gpu, or no gpu and `battlemap_cpu` in helper.json (a worker
  without the field joins as before), and the engine's `battlemap_pool.workers()` skips `farm: false`. Installers:
  `install.sh --battlemap [--battlemap-port N]`, `install.ps1 -Battlemap/-BattlemapPort` (Blender `BLENDER_VERSION`
  pinned sha256, Windows Authenticode; `fetch_assets.py`; firewall rule "LWE Helper battle maps"), .msi property
  `BATTLEMAPPORT` (`?battlemap=true`). `helper.launch` reinstalls `battlemap/requirements.txt` when it changed on such
  a machine.
  Many maps at once (#160, `atlas/batch.py`): `plan(area="around"|"town", radius, redo)` = tiles (`around`: a
  square, each row's column found under the spot's longitude since columns shift between bands; `town_tiles`: tiles
  the town plan's `_built_up` shape touches via `over`) less `made` (current battle `Map`s within `SAME_TILE_M` of a
  tile centre), at most `MAX_TILES`; `waves` = parity classes `WAVE_ORDER` of (i, j), so no two tiles of a wave touch
  (diagonals included) and their padded frames never meet. `Batch.poll` (the tray watcher calls it): `collect`s the
  wave's VTT jobs; once none are running it `render_here`s the next wave's tile centres (ValueError = skipped, a VTT
  error = failed), so `tiles.neighbours` of a later wave reads the earlier waves' linked Maps. `jobs.track(...,
  give_up_s=, stoppable=, on_start=)`: `POST /api/jobs/{id}/stop` sets `job["stop"]`; the batch starts no more waves.
  Route `POST /api/atlas/local-maps` (`preview`); frontend `AreaMaps` in `Atlas.tsx`, tray Stop in `JobTray.tsx`.
  Uses: `agents.USES` (cpu, ollama, comfyui, battlemap), per machine `uses` in `agents.json` (all on by default, `uses_of`);
  `lease` drops job kinds whose use (`JOB_USE`) is off, `services(kind)` skips machines with that use off, and
  `set_uses` (PATCH `/api/machines/{id}` `{"uses": {...}}`) expires its leases of a use switched off.
  Self-update (#144): the installers' services run `python -m helper.launch` (stdlib only; `layout()` = `<prefix>/app`
  beside `<prefix>/venv`, else it just runs the helper). It `chdir`s to the prefix and runs `python -m helper` as a child
  (`PYTHONPATH=app`, `LWE_HELPER_LAUNCHER=1`, `LWE_HELPER_UPDATE_ERROR`): on exit `UPDATE` (75) it downloads the
  package into `app.new`, pip only if `requirements-helper.txt` changed, renames `app` -> `app.old` -> gone; a failure
  writes `update-error.json` (the helper reports it and waits `UPDATE_RETRY_S`). The lease route sends
  `X-LWE-Code-Version`; `Helper.wants_update()` (launched, other code, no fresh error) sets `stop` so jobs in hand
  finish, then `say_updating` and exit 75. Windows grants LocalService modify on the prefix for this.
  Every helper updates: `run.main` hands over to `launch.main(_without_join(argv))` unless `--once`, `--join-only`,
  `--no-update`, `LWE_HELPER_NO_UPDATE=1` or already launched; outside an installer layout `launch.managed()` =
  `<settings>/code/app` (first start fetches it with `update`, comparing requirements with the running copy; no engine:
  `run.main([... "--no-update"])`). `launch.config_file` must match `run.config_path`.
- **Party map styles** (#57): `party_map.STYLES` (`colour`, `ink`) are palettes for the world section; setting
  `party_map_style`; `render(..., style=)`, `to_table(..., style=)` tags the VTT map `lwe-style:<style>` and
  `refresh_if_shown` redraws in it. Realm names use `frame.Labels.add_along` (per-letter positions, angles and boxes;
  `inside` keeps 85% of letters on the realm), trying the realm's axis (from its minimum rotated rectangle, clamped to
  ±35°), flatter angles and three sizes.
- **Named waters** (#57, `atlas/waters.py: find_waters`, run in `AzgaarWorld.layers` on the coast simplified to
  0.02 deg): opening radius `R = 4%` of the map's short side; layer `waters.geojson` holds each water's simplified
  shape with `name`, `kind`, `label` (polylabel) and `width_km`; not tiled, not in the WorldAtlas layer list. The party
  map letters a water on the part of it inside the known area (`known_waters`), slanted (`frame.SLANT`, a shear:
  DejaVu Serif has no italic face).
- **Detailed coasts** (#62, `AzgaarWorld.layers(detail=True)`, setting `atlas_coast_detail`): `land.geojson` is the
  smoothed cell coast + midpoint-displacement detail (`cartography.detailed_coast`, km frame, seeded by map position,
  ~100 m segments, budget 70 points per land cell up to 400k), marked `properties.detail = "fractal"`; provinces and
  biomes are `allocate`d to it (clipped, gaps to the nearest plain cell shape), rivers cut/extended to it
  (`river_to_coast`), towns kept on land, inland ports get an estuary (`harbours`). The party map uses a detailed coast
  as is (clipped + thinned to the pixel) and only smooths old cell coasts. Layers are ~5 MB each for a medium region;
  tiles ~1.2 MB.

## Battle maps from town plans (`battlemap/`)

Atlas right-click/long-press menu *✦ Local map here…* (`SpotMenu` -> `LocalPaint` with the spot as `at`, a pin there;
no crosshair or bottom button any more; *⚔️ Battle map here* sets `at.battle`: `paint(true)` as soon as the brief says
it can be built, else the reason), then *✦ Battle map here* (inside a town whose plan is on the globe: `atlas.local.globe_plan` finds
`<atlas>/towns/<uid>.geojson`) -> `POST /api/atlas/local-map` with `renderer` auto|plan|paint (`plan_renderable`:
a plan there and `client.battlemap_health()["ok"]`) -> `local.render_here` (the spot's place via `_spot_place`,
`map_brief` tags/words, land clipped to ~2 km round the spot) -> `client.render_battlemap` -> VTT
`POST /api/battlemaps` (plan written to `uploads/*.battlemap.json`, not the job row) -> job kind `battlemap`
(`pipeline/battlemaps.py`: POST/poll/GET the worker at `BATTLEMAP_URL`, `register_asset(source="battlemap")`,
`db.set_view` scale at the worker's `px_per_square`, 70) -> `session.collect` links it like a painting. The worker
runs jobs in two lanes (render: prep + Blender; paint: paint + furnish; one lane when ComfyUI is local or
`BATTLEMAP_LANES=1`), each one job at a time: `prep.prepare` (`at` = feature, `X,Y` m, or `lonlat:`), Blender subprocess, `grade`,
`paint.paint` only if `paint.reachable(COMFY_URL)` (else `painted: false`), `furnish` if titled. No grid is ever
drawn (the table draws its own). Who builds: `Faction.building_style` (`edit.BUILDING_STYLES` = the worker's
`condition.PEOPLES`, a test checks) of the place's, its town's or province's holder, else a faction seated there
(`local.people_of`) goes as `people`; else the worker's `PEOPLE_WORDS` (elves before arcane; grey/silver/moon elf =
`moon_elf`, sun/gold/high = `high_elf`). Condition words live in `condition.WORDS`, read only from DM-written text (the
town's description, a non-spot place's, the request's: a spot's generated brief says "these wilds");
`local.climate_of` maps the biome to `climate` (`CLIMATE_OF_BIOME`) and `condition.get(level, climate)` scales
moss/ivy/weeds and adds `dust` (build.py `parched()` fades grass, tufts and bushes to straw, `bleached()` greys the
thatch, grime goes to `DUST`; `prep.drifts` lays sand at house/wall feet and over paving when dry and worn or worse); `condition.buildings(climate)`
gives the roof mix (town/village weights over clay, slate, thatch, shingle, turf, flat), wall kinds and painter words:
build.py makes those materials (`flat` = `house(..., flat=True)`, earth roof sunk behind a parapet, no chimney; barns
never flat) and paint.py adds the words (and `avoid`); `BUILDINGS[c]["style"]` shapes them: `STYLE` in build.py
drives `house_rect`/`house` (pitch, eaves, height, chimney or `SOOT` smoke hole, dormers, `crossed` gable boards
tilted about x), `dome()`, `roof_terrace()` with `terrace_kit()`, and the temple (`walls`, `roof`, `crown`); the first
part of a house carries `roof_z`. `pbr(..., mossy=)` scales the moss: thatch is 0.25 (greened thatch painted as turf); `build.py` wraps `render.py`'s `pbr` to
scale grime and green it with moss, and adds `ivy()`; `paint.py` adds `say`/`avoid` to the prompt. Prompts are built
from the window's layers (`paint.run`): a generic "cobblestones" prompt paved village grass and turned trees to
boulders. Blender scripts take the code folder as argv[0] and textures/models from `BATTLEMAP_ASSETS`.
Tiles agree where they overlap only if everything is seeded by world position: a map laid on the globe (`at=lonlat:`)
gets `window["world"]` (`prep.world_at`: metres from the corner of its 0.25 deg band, as `atlas.tiles`), and prep's
`scatter`/graves and build.py's `CX, CY` seed from it (open country's plan is anchored at its own spot, so the plan's
frame differs per tile); `build.world_textures` adds object location + `world` to every `TexCoord.Object` before the
render (shader noise read round the map's middle gave each tile its own grass, and the painter followed). The painter
paints from the render alone, then `paint.join_neighbours` joins the neighbours' paint (`keep` over `RAMP` 210 px,
`by_house`) with `blend`, a Laplacian pyramid: fine levels switch along a wavy line (`WOBBLE`), the coarsest follows the
fade. Tried and dropped: laying their paint into the render first (drawn as a path), a plain fade (hazy strip),
holding their paint with `SetLatentNoiseMask` and repainting the band (kept the haze, or lined it with stones). The globe's footprint URLs carry `?maps=<hash of map ids>` so a tile's margin is refetched.
Strongholds: `local.strongholds_near` (places named by `STRONGHOLD_WORDS` within `STRONGHOLD_KM`, seeded by place id) adds `landmarks` points of kind watchtower/keep/fort; `prep.strongholds` sites them (`STRONGHOLDS` sizes), build.py `build_strongholds`. `local._spot_plan`: the town's globe plan + `atlas_ways` (atlas roads by `group` -> `ROAD_WIDTH_M`, rivers
`RIVER_WIDTH_M`, sea routes skipped, clipped to `REACH_DEG` and off `_built_up`), else `wild_plan` (open country:
needs a road or river through and a `TREES_PER_HA` biome); `look["renderable"]` tells the panel. The worker keeps a
`clean` copy (before `furnish`), the VTT stores it as the asset's still (so the thumbnail too), and the globe draws
`/api/atlas/footprint/{id}` (`atlas/footprint.py`: alpha feathered with seeded noise, cached per user under
`<atlas_dir>/../footprints/`, bump `VERSION` when the look changes). Footprint layers are moved back under
`footprint-line` on every redraw: a town plan redrawn after a save is inserted there too and hid them. Pictures load only from `FOOTPRINTS_FROM` (12) for maps on or near the view, at most `FOOTPRINTS_AT_ONCE` 60 (`syncFootprints`, on `moveend`; on screen first, then ones already loaded, so a pan doesn't swap pictures out): all of a world's at once crashed an iPhone's tab. Phones (`pointer: coarse`) load them at `?px=512` (`routes.FOOTPRINT_SIZES`, cached beside the full one).

## Adding places on the map

Map presets (#247, `PRESETS` in `Atlas.tsx`): Political, Trade and fortunes (Fortunes | Resources), Armies (`armiesOn`:
realms faded, events hidden, companies bigger, in `useAtlasMap`'s look effect), Party's eye (= party view); the key names
the preset. *＋ Here…* (bottom right, DM view) opens `SpotMenu` at the map's middle. Card tabs (`cardTabs`) are fixed per
kind of card; one that doesn't apply is greyed with its reason (`off`).
Right-click (`contextmenu`, ignored after a right-drag) or a 550 ms one-finger long-press on the globe opens `SpotMenu`
(DM view only; `quietUntil` swallows the click the lifted finger makes). `AddHere` drops a draggable `maplibregl.Marker`
(`useDragPin`), asks `GET /api/atlas/spot` (`atlas.local.spot`: province, `settlement_at`, the district and the building
within `BUILDING_SNAP_M` from the town's globe plan, `inside` innermost first: a district Location of the same name,
then the town) and posts `/api/world/add` with `lon`/`lat` (`graph.edit` `FLOAT` fields on Location; the uid is seeded
by the spot when there is no parent; the route fills `province` from the map) and `locals_know` (`edit._locals`:
characters in the place or anything inside it, factions based there or holding it, get a KNOWS). Places with their own
spot carry `spot: true` in `atlas_state` and get a kind icon (`place-icons`, from `PLACE_ICONS_FROM` 13; emoji drawn on
a canvas by `addPlaceIcons`, since the bundled glyphs have none). `MovePin` edits `lon`/`lat`; the Edit sheet hides them;
settlements (`NOT_MOVED`) have no Move. Not done yet: a place's pin on the VTT town plan isn't worked out from its spot.
Settlements and strongholds (`SETTLE_CHIPS`, `HELD_KINDS`): `graph.edit.add` takes `controller` for HOLDABLE types (a
ControlEdge from the day; the holder knows of it with `locals_know`) and fills `population` from `edit.POPULATION`;
`spot` also gives the province's `holder` and `coast_km`. `atlas/added.py` `sync` (called by the add/edit/end routes on
main for Locations, merges and cherry-picks into main, undos, ingest saves) writes `<atlas>/added.geojson`: settlements
and strongholds with their own spot, no parent, not in `burgs` (by uid, or within `SAME_DEG` of a burg), plus `gone`
features (`added.gone`: burgs whose `Location/<uid>` is ended or no longer a `DRAWN` kind, which `_region` leaves out)
and `parchment.forget_tiles` round what changed; `parchment._region`
(keyed by land + added mtimes) draws towns/cities/capitals with the burgs and villages, castles and towers
(`STRONGHOLD_EMBLEM`) with the village dots. `local.STRONGHOLD_TYPES` makes a castle/fort/tower a battle-map
stronghold by its kind. *More details…* (`FoundWizard`, 5 steps, portalled to the body) posts `/api/world/found`:
`graph/found.py` `found` builds every doc with `edit.build` (what `add` saves, unsaved) against a WorldView it `_put`s
each new doc into, so later docs can sit in earlier ones; `at` indexes the named places; one `[dm] Founded ...` commit.

People, creatures and things (step B): `AtPlace` lists on a DM Location card (`place_detail` `people`/`monsters`/`items`,
each with `here`: at the place itself, not a place inside it; only one level down) with `LinkOrCreate`: `/world/names`
(now with `at`, where it is) to move someone here (`editDoc` `location`), `/catalogue/search` (`catalogue.search`
inside `catalogue.homebrew(overlay_entries)`) for a bestiary/catalogue entry, or `NewAtPlace` -> `/world/add`.
`graph.edit` `CATALOGUE` fields (`srd_ref` on Character, Monster, Item) are checked with `catalogue.by_id` under the
campaign's homebrew (`_catalogue`); a Monster's `challenge` defaults to the entry's `cr`. The edit sheet uses
`RefPicker` (searchable) for refs and `CataloguePicker` for `srd_ref`. The same name twice in one place is refused.
`/world/add` with `locals_know` for a Character/Monster/Item: `edit._locals` of its `location` plus a person's
`faction` get a KNOWS; `motive` (`{kind, target, text, priority}`, `edit.first_motive`) adds its first DesireEdge in the
same `[dm] Added <name> in <where>` commit (`NewAtPlace`: faction, *What drives them*, *Known in …*).
Factions: `add(type="Faction", members=[...])` sets those people's `faction` in the same commit; `locals_know` =
`_locals(headquarters)`; a name already used by a faction is refused. `views/NewFaction.tsx`: `NewFactionDialog`,
`askNewFaction` (renders into its own root, resolves to the new `NamedDoc` or null) and `newFaction(branch, day)` for
`RefPicker`'s `create` prop (*＋ New <label> “typed”*, picks what it made); used by the Realms panel, `NewAtPlace`,
`AddHere`/`FoundWizard` holders and edit-sheet refs that take a Faction. `Motives.tsx` exports `MotiveLine`,
`motiveOf`, `NO_MOTIVE` for first motives.

Ties and knowledge (step C, `graph/ties.py`): `set_tie`/`end_tie` end the active `RelationshipEdge`s a->b (and b->a
with `both`) on the day and add the new one; `set_knows` the same for `EpistemicEdge` (KNOWS 1.0, BELIEVES 0.6, None
forgets). Commits are `[dm] Edited <name>: ...` so `last_edit`/undo-edit work. `ties.knowledge` adds `knows` (an
agent's marks of things, not events; capped `KNOWN_SHOWN`) and `known_by` to every DM card (`_about`); the card's
`ties` tab (Ties for agents, Who knows for the rest) shows `TiesEditor`/`KnowsEditor`, and About shows relationships
only in the party view. `AtPlace` rows are `draggable` (`DRAG_DOC`); the map's wrapper `dropOnMap` finds the place
marker under the drop (`places`/`place-icons`) and edits `location`.

Ingest review (`ingestion/review.py`, `pipeline.commit_reviewed`, `POST /api/ingest/jobs/{id}/save`): a dry run keeps
its planned docs on the in-memory `Job` (`plans`, `base` = branch head, `db`, `read_from`: canon when the draft is new;
`dump()` hides them), and `describe` rows carry `needs` (new things a doc references) and `name`/`detail` for nodes.
`review.apply` skips (a skipped node takes docs whose required refs point at it), renames, retypes (new id
`doc_id(type, uid)`, keeps the new class's fields, drops typed fields that no longer fit) and merges into existing
nodes (refs moved, name added to `aliases`); refuses changes to non-new things. Saving checks `base` (409, `force`).
Previews are lost on restart.

Quick capture (`views/QuickCapture.tsx`, header **＋ New** or the palette's *Jot down*, only on writable worlds): an ingest
dry run of the text into `main` (`Quick note.md`, `is_session` = *This just happened*), then Ingest's exported `Review`.
No backend of its own. The Codex reloads on `WROTE_EVENT`.

Command palette (#249, `frontend/src/Palette.tsx`, Ctrl/⌘+K in `App.tsx`, header search box / phone icon opens it with
what was typed): items `{group, label, hint, words, run}`, ranked by `score` (word starts, then letters in order);
strong command matches, then `api.searchAtlas` hits on canon (`#/world/place/<id>`), then weaker ones, then *Jot down*
(opens QuickCapture with the text). Write actions only when `writable`; add new actions there, only ones that exist.

Search and travel: `atlas/search.search(w, q, view=)` covers Location, Province, Faction, Character, Monster, Item
(`where` = location/parent/headquarters/province name; party view: Locations with `pv.place_state`); every card has
`at` (`travel.coords`). `Atlas.tsx`: `MapSearch` in both views; `zoomFor(type, kind)`, `travelTo` (skips when already in
view and close enough); `travelNext` makes cards opened by a route change or `follow` fly once loaded.

Codex (`graph/codex.py`, `GET /api/world/codex`, `views/Codex.tsx`, route `#/codex/<tab>`, header nav): rows per kind
from one WorldView; `known_by` counts agents that may reason over a thing the way `known_ids` does (marks, ties, desire
targets, holdings, own faction/place/seat), from the edges at once. The page flags *unknown* (no knowers) and *idle*
(no motives or goals), opens rows in a side panel (`CardView mode="panel"`, from `lg`; narrower: the card page), and makes new things via `NewAtPlace` (moved to `views/NewAtPlace.tsx`),
`askNewFaction`, or `NewInside` (a place with a `parent`). It `setConfirmWrite(() => true)`: it always writes on the
latest day.

Card page (#250, `views/CardPage.tsx`, route `#/card/<id>?day=&forecast=&view=party`): `CardView` loads `api.place` and
draws the atlas's `PlaceCard` with `layout="page"` (no phone sheet); PlaceCard needs no map (`mapRef`/`setMoving`
optional: no Move without them; `onShowOnMap` -> `#/world/place/<id>`). Kind constants live in `atlas/kinds.ts`
(re-exported by `mapLayers.ts`) so the card's chunk has no MapLibre. `CardLink` opens the card page (`map` for the
World page). End… shows its notice as a toast with Undo; the page asks before writes to a past day like the atlas.

Endings (`graph/ending.py`): `end_doc(id, how)` with `ENDINGS` per type (the card gets `endings` from `_about`; none
for the party): `builders.end` on the doc (a Location: and every place inside it), its RelationshipEdges both ways,
its DesireEdges, ControlEdges it holds or is the target of, its own EpistemicEdges (others' knowledge of it stays);
active goals end `abandoned`; a faction's members lose `faction` (in place); a place's people, creatures and things
move to its `parent`. `record` adds an Event (`event_type` `dm_ending`, targets it). Commit `[dm] Edited <name>: <how>`,
so `/world/undo-edit` takes it back; the route returns the `commit` for the notice's Undo (`views/EndIt.tsx`).

Motives (`graph/motives.py`): `set_desire` (WANTS/NEEDS/FEARS a target and/or `target_text`, priority 0..1; `replace`
ends the desire it takes the place of, and the same motive at another strength is ended too; an edge made the same
day is overwritten, since its uid has no priority) and `end_desire`; `set_goal` makes a `Goal` (uid seeded by owner,
name, day; progress kept below `segments`: a full clock is `end_goal(..., "achieved")`) or edits one in place, like the
forecast's `mutations` do; `end_goal` sets `status` and closes it. `motives(w, d)` gives the card `desires` (with ids)
and `goals` (with `every`, `priority`, `description`). Frontend `views/Motives.tsx` (`MotivesEditor`, `Clock`), the
card's `motives` tab (DM view, agents); History shows goals only in the party view. `views/cardParts.tsx` holds what
cards outside `Atlas.tsx` share: `confirmWrite`/`setConfirmWrite`, `RefPicker`, `Follow`, and `CardLink`
(a name anywhere outside the atlas as a plain `#/world/place/<id>?forecast=&day=` link: the Briefing (`L`/`Who`, on its
forecast, events as of their day), Coming up, Assistant proposals (`refs`: what a change touches, `chat._refs`) and
the undo preview (`docs`)).

## Economy (`simulation/economy.py`, `atlas/shops.py`; design in `docs/economy.md`)

`economy.ledger(w)` (pure, a WorldView) = each settlement's and province's band and taxes a day and each non-party
faction's purse (treasury gp, income, wages, net, `days_left`); used by `codex` (factions/places columns), the
faction card (`_about` `purse`, `PurseLine` in `Atlas.tsx`) and `atlas_state` (`fortunes` on places and provinces,
DM view only; the **Fortunes** switch recolours them with `FORTUNE_COLORS`, MapKey shows the bands).
Phase 1, no goods. `Location.prosperity`/`Province.prosperity` 0-100 (missing = `BASELINE` 60; `band`: ruined <20,
poor <45, steady <75, thriving). In `world_arbiter`: `economy.set_out` (before `quests.adventure`: idle caravans with
`trade_with` march between their faction's seat and that place, note `TRADE_NOTE`), then `economy.step` replaces the
old upkeep call: `trips` (trade legs ending in the round: `takings` = `gp_between` the two ends' populations to the
caravan's faction, `TRADE` prosperity to both ends; a leg with `ended_by_event` was plundered: takings to the
`intercept` winner's faction), `shocks` (a `conflict` event at a place `-FOUGHT_OVER`, a control change `-TAKEN`),
`fortunes` (`drift` towards the baseline, then the shocks; a band change is a `world` Event with local witnesses, so it
rumours), `taxes` (population x `TAX_GP_PER_HEAD_DAY` x `RATE[band]` x days to the holder's side: `_holders` counts
this round's control changes, a town's own holder else its province's; the countryside is `Province.population`),
x `BURDENS[tax_burden]` rate, plus `Faction.other_income` a day in `step`), then `warfare.upkeep(lo, hi, income=)`
(`wage_of(c)` = `Company.wage` else `SOLDIER_GP_DAY`, a trooper a day). **Money is gold**: `Faction.treasury` (gp);
`resources` is its `means` (0-100, `MEANS_DB` 20 x log10(1 + gp/100): 9k gp 39, 100k 60, 3M 90), written with it by
`purse(gp)`, so prompts, the mock arbiter and battles keep their 0-100 scale. `treasury_of(f)` = treasury, else
`gp_of_means(resources)`, else `START_DAYS` of income (no migration: old worlds' treasuries appear on first write).
A forecast's `resource_changes` go through `shift_means` (a point = the same share of any purse). `tax_burden`
(light/normal/heavy/war: tax x0.5/1/1.5/2) also moves the target its places `drift` to (+5/0/-10/-25). Caravans left `Forces.side` musters. Agents see `fortunes` on places they know or hold.
Briefing `shifts.prosperity` and `shifts.trade` (Briefing "Trade & fortunes"). `economy.sell` (`POST /api/world/sell`):
refused past `liquidity` (population x `LIQUIDITY_GP` x rate, less sale Events of the last `LIQUIDITY_DAYS`; the gold
is in the event's tags, `gp:<n>`), `SOLD` prosperity, the holder's `TOLL`. Shops (`atlas/shops.py`, card tab *Shops*,
`views/Shops.tsx`): `sheet` = counts per kind from `SHOPS` support values over `catchment` (own people + a share of the
province's countryside, at most `COUNTRYSIDE_SHARE` x; temples 1 per 1,500; magic shops x `MAGIC[holder's
Faction.magic]`: open 1, distrusted 0.25, shunned 0, via `magic_of` = `spies._holder`), at least one per plan building
of that kind (`plan_buildings`; `SHOPS`' third field = the building kinds). `counts_for(w, place)` = the counts without
plan floors: `session.plan_on_globe` -> `townmap.place_on_globe(shops=)` and `local`'s `ensure` pass them to
`buildings.assign(shops=)`, which places that many taverns/inns/temples/smithies and turns houses into `SHOP_KINDS`
(livery for stables; `fill=True` takes any free house when the good spots run out), so the plan shows the Shops tab
(`buildings.VERSION` 5 re-assigns older plans). Trades and shops are `walled`: inside the walls' convex hull (a port's
walls stop at the sea) first, any house there next, outside only once it's full; plans' `roads` are the highways,
which run on through the gates and suburbs, so "on a road" alone put shops outside the gates. Our own city plans
(`atlas/citygen`) take district names from the town's `district` Locations (direct children only) by what they say
(`plan.ROLE_WORDS`: harbour, forum/market, palace/noble, arena, baths, circus, slums furthest from the palace) and
great buildings' names from places inside (`world.landmark_names`: Palace of the Sun, a hall described as an
amphitheater, the first temple); streets and houses don't change with the names. Layout `citadel` (`citygen/citadel.py`,
`plan.generate` hands over to it): `ring_count` walled rings (the outline scaled towards the centre: buffering inward
lost a wobbly outline's narrow parts), staggered gates (`GATE_TURN`), houses along ring lanes by `RANKS`, keep +
temple at the heart, a walled foreign quarter outside the main gate, districts with `level`; `world.spec_for` picks
it when no layout is asked and `local.people_of` is in `CITADEL_LAYOUT` (`volcanic_citadel`). Watabou's plan `size` = `SIZE_K` x people ^ `SIZE_EXP` (townplan.py,
fitted to ~6-7 people a building; Azgaar's formula gave 26), the first `SHOWN` with keeper and stock seeded by place (stock by `day // 7`), prices from the
catalogue else `PRICES` x the band's `economy.PRICES`; `real` founds one via `graph.found.found` (a `shop` Location,
keeper as ruler, workers, stock Items).
Raw materials (`atlas/resources.py`, phase 2 step 1): `build(folder)` sums every relief cell's `cell_yield(lon, lat, h, b,
coast, water)` (`BIOME_YIELD`, `STONE_GP` and `DEPOSITS` from `HILLS`/`MOUNTAINS`, seeded by `_seed(lon, lat, metal)`;
`COAST_FISH`/`RIVER_FISH` by distance to the land outline / rivers and lakes, `PORT_FISH` a port burg) into its province
(`provinces.geojson` `pid` = `Province.uid`), vectorised (`shapely.contains_xy`, cKDTree); `of_atlas` caches it in
`<atlas>/resources.json` keyed by the layers' mtimes + `VERSION`. `economy.production(w, provinces)` = `output(rec, people,
RATE[band])` (worked share = people / (cells x `WORKERS_PER_CELL`)) + `workings` (Locations of a `WORKINGS` kind with
`produces`, `WORKING_GP`, found up their parents to a province); empty without an atlas. `economy.royalties` (in `step`,
`ROYALTY` by material) to the province's holder; `ledger` puts `output`/`royalty_gp_day`/`known_for` on provinces and
`royalties_gp_day`/`output` on factions (income includes them); `output_of` is the Province card's `output`;
`WorldView._output()` (cached per view) gives agents `produces` on provinces they know and hold. Shops: `supply_at` ->
`resources.supply` (plentiful/usual/scarce by `PER_THOUSAND` gp a day a 1,000 people, towns included) -> `MADE_OF` kinds'
`SUPPLY` price and stock factors; `fishmonger` (last in `SHOPS`, so other kinds' seeded counts didn't move) only where fish
isn't scarce; no atlas = no supply data (usual prices, no fishmonger). Atlas `RESOURCE_COLORS` (`MATERIALS` lives in
`MapKey.tsx`), `OutputLine`, `WORKINGS` kinds in `AddHere` with a *Produces* picker.
Goods on the move (phase 2 step 2, `economy.py`): a trade leg's load lives in its JourneyEdge `note` (`"Trading to X with
grain worth 600 gp"`, `cargo_of`; no schema field). `set_out(m, trav, lo, hosts, world)`: `supplies(w, day, journeys,
get)` = per province `made`, `supply` (with `delivered`: loads arrived within `IMPORT_DAYS`, scarce -> usual) and
`imported`; `pick_cargo(origin, dest)` (a `PER_THOUSAND` material plentiful there and not at dest, scarce first; else
`LUXURIES` the dest doesn't make; `LOAD_GP`/`LOAD_DAYS`); a caravan without `trade_with` at home takes `market_for`
(nearest `MARKETS` settlements in other provinces, not `_hostile`, within `TRADE_DAYS`, best pay a day), and away from
home heads home. `trips` adds `CARGO_MARGIN` x load; plundered: the load to the winner and `to`/`cargo` on the host,
then `shortages` (dest province scarce in it -> `world` event "X runs short in P", `-SHORT`). `raids(m, reports)`:
a report whose `action` (now on arbiter reports) is in `RAID_ACTIONS` and targets/sits at a working tags the Event
`raid`; `resources.idle(w, day)` / `workings_in(w, province, day)` leave raided workings out for `IDLE_DAYS`
(`production(w, provinces, day)`); `royalties` pays a working's share to its own holder (ControlEdge) if not the
province's. Mock agent section 2b raids known enemy workings; `brief()` gives workings `produces`; `shops.supply_at`
counts deliveries. Briefing trade rows carry `cargo`/`load`.
Treasure and magic (`simulation/treasure.py`): `quests.fight` won -> `seized(world, lair, side, loot)` (the lair's
`spies._holder` with `magic` shunned and not the finders' side takes `is_magic` items: OWNS in the same event) and
`bring_home` (`hoard_gp` = `dungeon.kinds.HOARD_COINS[tier_of(mons)]` seeded; `TROVE` to the holder; `spent` =
min(rest, `economy.liquidity`) in `nearest_town` as a `sale` Event tagged `hoard` + `gp:`; host kind `hoard`).
`economy.step` adds hoard income (faction and holder), `SOLD` for each spent hoard, `fortunes(..., menace)` with
`treasure.menace(m, trav, day)` (settlements within `LAIR_KM` of `quests.lairs` outside settlements and not `AMBIENT` wilds, lower their target by `LAIR_WEIGH`
each, `LAIR_MAX`), and `trips(..., trav, seed, round_no)` asks `treasure.ambushed` (route within `AMBUSH_KM` of a lair,
seeded `AMBUSH`; the same lairs): a `plundered` host with `lair`, a `conflict` Event, and the
JourneyEdge `ended_by_event` so `delivered` leaves the load out. `treasure.boom(w, place, day)` (`BOOM_MAX` x sold
lately / liquidity cap) goes into `shops.sheet(boom=)` (`boom`, `price_change`). `economy.sell(magic=, black_market=)`:
`treasure.attitude` shunned refuses unless black market (secret Event tagged `black market`, no lift or toll, `CAUGHT`
seeded by the sale's salt -> the holder KNOWS it). Shops tab: *It's magic* / *On the black market*.
Living dungeons (`simulation/dungeons.py`, `live` in `world_arbiter` after `spies.hunt`, before `economy.step`, inside
the homebrew layer): `scatter` (a report's dead Monster that out-ranked, by CR, every other monster of its lair alive
at `lo` -> the lair's survivors ended, `world` Event), `raid` (`treasure._lair_spots` lairs that are `raiders`: dungeon
`tags` kind in `RAIDERS`, else monster names from those kinds or `RAIDER_WORDS`; `RAID` seeded; nearest settlement within `RAID_KM`;
`defence` = companies there + `MILITIA`; `quests.SPREAD` logistic; won -> `conflict` at the town + holder FEARS via
`new_desires`; lost -> weakest monster killed), `restock` (`location_type` dungeon with no living monsters, ended
ones `RESTOCK_DAYS` old, `RESTOCK` seeded, `stock.group` of its kind at `RESTOCK_SHARE` x their XP, in its rooms).
Host kinds `lair_raid`, `scattered`, `restocked`.

## Dungeons (`backend/dungeon/`)

Atlas right-click *⛏ Dungeon here…* -> `views/DungeonWizard.tsx` (5 steps) -> `GET /api/dungeons/suggest`,
`POST /api/dungeons/plan` (pure: `service.plan(spec)`; the same spec + `seed` is the same dungeon, so the preview is
what `POST /api/dungeons` saves). `layout.make(seed, kind, levels, rooms)`: rooms placed `GAP` apart, Prim tree +
`LOOPS` (some `SECRET`), roles by distance from the way in (far end = stairs down / boss), `hidden` = reached only by
a secret way; the next level's stairs up are placed at the stairs down. `stock.stock` (inside `catalogue.homebrew`):
`group` fills a room's XP budget with the `GROUP` multiplier. `service.save` uses `graph.found.found` (which gained
`things`, `known_inside`, `known_from`); room Locations are `location_type: room`, children of the dungeon.
`maps.level_document` names each room `room_name` ("3. Guard post"; corridors unnamed): the VTT's
`studio/rooms.py` lists named rooms for one-click fog (walls grown by `thickness`, fractions of the picture). Layer order matters (DM-only `secret` first, then corridors, then rooms: a room's floor covers
the corridor ends that reach `REACH` into it, and its door cut opens onto them). `to_vtt` reuses `studio_id`s on a
redraw and lays out tokens from the world's Monsters in each room (`tokens_for`), so the map follows what happened
there. VTT: `PUT /api/maps/{id}/tokens` (`TableService.set_map_tokens`), dungeon stamps in `studio/stamps.py`.

Flavours (`dungeon/flavours.py`): `MAKERS`, `AGES` (years, `condition`, `broken` trap chance, `coins`/`magic` hoard
boosts, `remain` = guardians' share, map `rubble`), `STYLES` (kinds, `biomes`, `coast`, rooms, `guardians`, `bosses`,
`traps`, floor/base, `names` lead words + syllables, `people`, hooks). `definition(kind, style, biome)` = the kind's
dict merged with the flavour (a dragon's `bosses` by `DRAGON_COLOUR[biome]`); `layout.make(..., d)`, `stock.stock(...,
d=, age=, maker=)` (`_aged`: guardians, broken/`warded` traps, richer hoards; legendary kinds' masters sit on a `hoard`)
and `maps.level_document` (floor/base, rubble) read it. `service.plan` takes `style`/`maker`/`age`/`makers_name`/`biome`
(defaults `DEFAULT_MAKER`/`DEFAULT_AGE`) and returns `history`, `years`, `legendary`; a vault whose lich is too strong
gets `absent_master` + a phylactery. `suggest` gives each kind its `styles` for the spot (`styles_for`), names and
hooks per flavour; tags gain style and age. `stock.pool` fills a missing catalogue `xp` from the CR.

Across a world (`dungeon/placing.py`): `choose(w, atlas_dir, count=, legendary=, band=, lost=, seed=, start_town=)`
(pure: `_spots` per province via `atlas.local.look`, on land, no settlement, `TOWN_CLEAR_KM`, `MIN_APART_KM` from each
other and existing dungeons; kind from `suggest_kinds`, flavour `styles_for` 85%, `LOST_SHARE` of built makers ->
`lost` with `makers_name`; legendary dragon/vault first, far from `start_town`, `LEGEND_LEVELS` above the band) and
`place` (preview, else `service.save_many`: `found(..., w=shared, write=False)` per dungeon, a `<name> is made` Event
`years` back, legendary -> BELIEVES for every non-party Faction, one upsert, plan files after it; `place` holds the
homebrew layer for the whole save and `edit._catalogue` reuses an active one: `catalogue.layered()`). Taken names
get another `name_for` (`RENAME_TRIES`) before a numeral. `layout._place` checks rooms by bounding boxes (exact for
two rectangles) and turns down a cave whose `BLOB_CORE` disc can't fit before drawing it: same layouts, ~20x faster.
The Codex's places leave out `room`s. Wizard: History
fields `dungeons`/`legendary_lairs`/`lost_people`, a `[setup] Dungeons: N across the world` commit after step 5
(summary `dungeons`). Route `POST /api/dungeons/across`; frontend `views/WorldDungeons.tsx` from the Codex's Places tab.

## Map Studio (VTT, epic #76; phases #77-#84)

`vtt/backend/app/studio/`: `document.py` (pydantic `Document`: squares, `px_per_square` 140, `base`, `layers` of
kinds terrain/water/paths/structures/objects/lighting/notes, `dm_only`; positions in squares), `materials.py`
(seamless 512 px procedural tiles, wrapped noise/Voronoi/scatter, cached at `DATA_DIR/studio/materials/<VERSION>`;
bump `VERSION` when a material changes; a test checks every tile's edges match), `stamps.py` (procedural top-down
stamps + `shadow`), `render.py` (`Renderer`: per-splat boxes, ragged edges = coverage blurred over a band as wide as
`edge` then pushed by `map_noise` in squares and re-sharpened to `soft`; water depth/foam/bank; Chaikin paths; rooms
with walls and doors cut from the nearest segment; `for_table` drops DM-only layers and notes), `service.py`
(masks under `DATA_DIR/studio/<id>/masks`, `preview`, `export` -> `register_asset(source="studio")` + `db.set_view`
`{"mode": "scale", "pxPerSquare": px_per_square}`, a new file name per export). Table `studio_docs`; routes
`/api/studio...` in `main.py`. Exit test: `tests/test_studio.py::test_squares_land_exactly_on_the_pixels`. Frontend:
`lib/mapView.gridFor` anchors a square grid to a `studio:`-tagged map shown at `mode: "scale"` (TablePage, FogEditor).

Asset packs (#78, `studio/packs.py`): `THEMES` (materials: what; objects/decals: what, size in squares, turnable),
`create` writes `DATA_DIR/studio/packs/<id>/manifest.json` (assets -> variants with seed, status pending/kept/rejected,
file, thumb), `paint` (job kind `studio_pack` in `pipeline/jobs.py`; ComfyUI `flux_graph` with
`settings.flux_checkpoint`, objects on a magenta key cut by `key_out`: corner hue + darker purple shadows, flood-filled
from the border; mock: `_mock_picture` from the code art) merges into the manifest after each picture under `_lock`.
`art(pack)` (lru by manifest mtime) = painted, not rejected variants; the renderer uses it when `Document.pack` is set:
`texture` -> `bombed` (seeded texture bombing of patches from anywhere in the pictures; #79: only each patch's
high-pass detail is blended, `acc / sqrt(sum w^2)` variance-preserving, over a broad colour from the pictures' means
wandering with `map_noise`; `KEEP_DIRECTION` half-turns only), `stamp` -> `object_image` (size in squares, seeded
variant/turn/size; decals cast no shadow). Keys: `key_for` (magenta if `PLANT_WORDS`, else green; stored per asset and
per variant), `key_out` (corner hue + `_keyish` = leaning the key's chroma way), `quality` (residue of bright key
colour against `_KEY_RGB[key]`, never the picture's corners, which can be off-tint; fill; `check: 2`, and `audit`
re-checks older results), `paint` tries up to `TRIES` seeds per object and keeps the cleanest; `audit` (flags, never `kept`),
`reroll_many` (refreshes `what`/`key` from the theme).

Bought packs (#79, `studio/importer.py`): `import_zip(zip, title, px_per_square)` -> the same manifest (theme
`imported`, assets marked `imported`: `audit` skips them, there's no key colour), `classify` (opaque and >= ~2 squares
-> material; transparent -> object, or decal by `DECAL_WORDS`), `asset_name` (variants share a name less a trailing
number/letter), size = trimmed picture px / px_per_square, `FIXED_WORDS` don't turn, stored at <= `KEEP_PPS`. Route
`POST /api/studio/packs/import` (multipart, streamed to `uploads/`, deleted after). `Document.pack` may be a list:
`packs.art_many` (first pack with an asset wins).

Blending renderer (#79, `render.py`): `paint(..., fringe=)` (`FRINGE` by material, `Splat.fringe` overrides: the
under-layer creeps back over the edge band, darker rim); rooms shade the floor at the walls and cast an outside
shadow; `stamp` adds a contact shadow; `objects(layer)` = scatters expanded by `scatter()` (`Scatter` in
`document.py`, Poisson on a 4-per-square grid, clump/edge/near_objects weights, `MAX_SCATTERED`), decals first, then
standing things sorted by `y`. Item seeds stay by document index, so give items `seed`s if their order may change.
Pack tests force `studio_mock` with `object.__setattr__(settings, ...)`: the container's `.env` may set
`VTT_STUDIO_MOCK=false`, and an earlier test module loads the (frozen) settings first. `docker compose cp` into the
container needs `docker compose restart vtt` before the running server sees it. Settings `STUDIO_MOCK` (follows `MOCK_AI_PIPELINE`), `FLUX_CHECKPOINT`. Routes
`/api/studio/themes|packs...` are declared before `/api/studio/{doc_id}`. DM panel `dm/StudioPacks.tsx` (panel id
`packs`; sync message `studio_pack` bumps `packsVersion`).

## The forecast pipeline (simulation/engine.py)

`fork_canon -> apply_session_delta -> [select_active_agents -> run_agent_turns -> world_arbiter -> propagate_rumors]
x rounds -> finalize`. Rounds cover `ROUND_LENGTH_DAYS` each up to `MAX_ROUNDS`; activation is goal clocks plus
`ACTIVATION_HOPS` hops from what changed. Each node commits to the forecast branch (the branch log is the audit
trail).

**Durable runs** (`simulation/runs.py`): every run is a JSON file in `RUNS_DIR` (default `runs/` beside the atlas
folder) holding its request, campaign, status, events, result and a checkpoint: the merged `SimState` after the last
finished node plus the next node (`node()` wrapper writes it; `ADDITIVE` keys are appended like LangGraph's
reducers). On start-up, `queued`/`running` runs become `interrupted`. `resume_forecast(id)` (`POST
/api/forecasts/{id}/resume`) restarts the graph at the checkpoint's next node through a conditional START edge
(`resume_at`), on the run's own campaign. Re-running a cut-off node is safe because writes use deterministic ids.
Several processes share the run files (backend, `forecast_check.py` via `docker compose exec`), so runs have an
`owner` (host, pid, boot nonce) and a `heartbeat_at` refreshed every 15 s by a thread while running: a process never
writes to another live process's run, re-reads it from disk when looked at, and marks it `interrupted` only after
90 s without a heartbeat. `registry.claim()` (lock file) takes a run over before resuming; `RunBusy` -> HTTP 409.
Branch controls (merge, cherry-pick, discard, re-run) refuse a branch with an active run (`_not_while_running`).
A new node must be added to `NEXT`/`_next_node`, or resumes will route wrongly. Travel: an actor acting on a far place arrives `lo + travel days` (`journey_pace`: chosen
from the intent's action, not the event type: people walk, factions march only to attack/seize/fortify abroad,
ride otherwise, and need no journey at home; summary gets "(A march|ride|journey of N days.)"); rumors land at `event day + news travel days`, and
locals believe from then. Events/rumors may land after the window (future-dated); out-of-window events spawn no
rumors. Goals that take a place or item (`takes_control`) are finished only by an event that wins the owner the
target, or once it's held (`capped_goal_progress`): off-screen ticks stop one segment short.

## LLM

- `llm/client.py`: OpenAI SDK against `LLM_BASE_URL` (Ollama/vLLM/LM Studio/OpenAI). `structured(system, user,
  PydanticModel, kind=)` validates against the model; `kind` (`config.LLM_KINDS`: session, agent, arbiter, rumors,
  extract, prose, assistant; every call site passes one, a test checks) picks `settings.model_for(kind)` = `LLM_MODEL_<KIND>`
  else `LLM_MODEL`, and the pool (`pool.take(model)`, `parallelism(model)`) looks for servers with that model: `LLM_BASE_URL` only
  when `base_serves` (LLM_MODEL, its Ollama `/api/tags` lists it, or no tags to read), so a small model can live on a
  helper alone; `pool.available(model)` false (no server has it now) = the call falls back to `LLM_MODEL`. `LLM_MAX_RETRIES` is the only retry policy (SDK `max_retries=0`):
  invalid JSON is corrected in conversation, a reply cut off at `LLM_MAX_TOKENS` is retried fresh, timeouts/5xx
  retry, other 4xx raise; every attempt is logged (time, finish reason, tokens). `LLM_JSON_MODE`: `json_object` |
  `json_schema` (use this with Ollama: constrained decoding) | `none`. `LLM_REASONING_EFFORT` (`none`..`high`) is
  sent as `reasoning_effort` when set; `none` stops a reasoning model (qwen3.8) thinking before its JSON. In
  `json_schema` mode the system prompt carries `schema_outline()` (~1K chars) instead of the full schema (~5K). A
  `length` finish well short of `LLM_MAX_TOKENS` means the **context window** ran out: it raises at once, naming the
  prompt size (`LLM_CONTEXT_TOKENS`, if set, also warns before sending).
- **Prompts** (`simulation/prompts.py`) are compact JSON (`_dump`). The arbiter is called per group from
  `arbiter_groups()`: intents sharing an agent, target or the target's controller are resolved together, unrelated
  groups are packed into calls of at most `MAX_GROUP` (6) intents, run in parallel up to `LLM_CONCURRENCY`; intents
  reach it through `brief_intent()` (no empty fields, reasoning capped at 200 chars). Mock mode calls
  `mock.arbiter` once per round as before.
- **Battle strength** (`simulation/strength.py`): hostile intents (seize/steal/sabotage/attack) get attacker and
  defender forces, strength = `10*log2(1+XP/100)` over SRD encounter XP by CR (own `challenge` > `srd_ref` >
  Monster `threat` > NPC role via `ROLE_TEMPLATES`/`ROLE_WORDS` > level/2 > commoner). The mock arbiter adds it to
  `_power`; `arbiter_user` adds a `forces` list. `world_arbiter` builds prompts on the main thread inside the
  homebrew layer (ContextVars don't reach the pool's threads), so homebrew CRs count.
- Call sites, each with a mock twin in `llm/mock.py`: session delta, agent intent, arbiter, rumors
  (`simulation/engine.py`), lore extraction (`ingestion/extract.py`), wizard prose, the DM assistant (`assistant/chat.py`). The VTT has its own optional LLM (prompt
  expansion) behind `VTT_MOCK_AI_PIPELINE`.
- **Status: whole forecasts run on the real model** (24K context, before the #26 arbiter split; the split is
  not yet checked on 16K). `scripts/llm_smoke.py` checks all five calls
  (`docker compose exec backend python /app/scripts/llm_smoke.py [json_schema|json_object|none] [calls…]`). First
  run on a 7900 XT (20 GB) with native Windows ROCm Ollama, `qwen2.5:14b-instruct`, 32K context, `json_schema`:
  4/5 pass in 3 to 8 s each; extraction copies the KNOWN ENTITIES list (issue #13). The user has since moved that
  PC to `qwen3.8:27b-16k` (qwen3.8:27b at a 16K context, since 32K won't fit in 20 GB; reasoning model: set
  `LLM_REASONING_EFFORT=none`). A native
  Anthropic SDK backend was discussed but not built (it would be a second client chosen by a setting).
- First full forecasts (#24): before the arbiter split, its single prompt was ~13K tokens and failed a 16K
  context; `OLLAMA_KV_CACHE_TYPE=q8_0` breaks Ollama's JSON-schema grammar (empty replies, HTTP 200).
- **Ollama setup that matters:** `OLLAMA_CONTEXT_LENGTH` of 8192 or more (the default 4096 silently truncates the
  ~4.8K session-notes prompt); `ollama ps` must say `100% GPU` (another resident model drops it to <1 tok/s); on
  Windows + AMD run Ollama natively, since Docker Desktop/WSL2 exposes only `/dev/dxg`, which `ollama:rocm` can't use.

## Running and testing

```bash
docker compose up --build                       # everything, mock mode, Greywater + the demo region on first start
cd backend && python -m pytest -q               # 113 tests; needs TerminusDB on :6363 (integration ones skip otherwise)
cd vtt/backend && python -m pytest -q           # 34 tests, self-contained (temp DATA_DIR, mock pipeline)
python -m pytest -q battlemap/tests             # battle-map worker: prep, condition, job API (Blender/ComfyUI stubbed)
cd frontend && npx tsc --noEmit -p .            # and the same in vtt/frontend; `npm run build` for the VTT dist
```

- Tests that need a world use a module fixture: a throwaway `lwe_test_<hex>` DB, `seed(st, reset=True)`, then
  `import_world()` of `atlas.sample_world.generate(3)` into a tmp `ATLAS_DIR` (places Greywater on the planet);
  VTT calls are faked by monkeypatching functions on `vtt_link.client`. Copy an existing test file's fixture.
- Local dev without Docker on the original Windows PC used: backend `uvicorn main:app --port 8200` with
  `TERMINUSDB_DB=lwe_dev ATLAS_DIR=../.data-dev/atlas`, VTT backend on 8090 (`DATA_DIR` in a temp dir), frontend
  via `.claude/launch.json` on 5174 with `VITE_API_PROXY=http://127.0.0.1:8200` (8000/5173 were taken there).
- Demo world ids worth knowing: `Location/greywater`, `Location/the-drowned-lantern`, `Location/vane-manor`,
  `Location/greywater-docks`, `Location/blackfen-marsh`; party "The Lantern Company"; NPCs Lord Aldric Vane,
  Sela Marrow (Ashen Guild), Captain Hollis Brand, Wenna Tull, Brother Callum. Canon is day 10.

## Gotchas learned the hard way

- Running the tests **inside the backend container** inherits `.env` through compose's `env_file`: `MOCK_LLM=false`,
  `LLM_MAX_TOKENS` etc. make `test_llm_client` and `test_durable_runs` fail (and call the real model). Clear them:
  `env -u MOCK_LLM -u LLM_MAX_TOKENS -u LLM_MODEL -u LLM_REASONING_EFFORT -u LLM_CONCURRENCY -u LLM_JSON_MODE python -m pytest -q`
  (pytest isn't in the image: `pip install pytest` first).
- On the original Windows PC, application control blocks `.exe` launchers in the venv and node_modules: run
  `python -m pytest`, not `pytest`; `gh` and Docker live in WSL. Git Bash mangles `/mnt/...` paths and some long
  heredocs: write patch scripts to a file and run them.
- **Self-hosted Azgaar (`fmg/`)**: built from the upstream repo at a pinned tag with `vite build --mode electron`
  (relative base, no Google Analytics; upstream's own Dockerfile misses `scripts/` and `docs/`). Its CSP needs
  `'unsafe-eval'` (the generation step "goods" evaluates code). v1.157's Full JSON has every field the importer
  reads; its default map is the whole globe with ~900 burgs, so ask for smaller maps for campaigns.
- **Atlas labels** are symbol layers (`label-*` in `Atlas.tsx`) using glyphs from `/fonts/{fontstack}/{range}.pbf`
  (`frontend/public/fonts`, 3 Noto Sans faces x 3 ranges). A name using characters outside those ranges needs that range
  copied from the pinned commit in `public/fonts/README.md`; nginx returns 404 (not index.html) for a missing one.
  Don't go back to HTML `Marker`s for labels: on the globe they fade to `opacityWhenCovered` (0.2) instead of hiding.
- The Chrome extension may drive a browser on **another machine**: `localhost` then fails; use the LAN IP
  (`http://192.168.4.99:5173`). Screenshots of the WebGL globe can time out; `javascript_tool` still works.
- Browser-pane testing of the atlas: a hidden pane has no `requestAnimationFrame`, so inject
  `window.requestAnimationFrame = cb => setTimeout(() => cb(performance.now()), 16)` before opening the atlas, and
  open it with the nav button (the app reads the hash only on load; navigating to a new hash does not reload).
  `window.__atlasMap` is the MapLibre map in dev.
- React StrictMode runs effects twice: a "mounted" ref must be set to true inside the effect, not only cleared in
  cleanup (this broke the paint-polling loop once). Atlas hot reload can leave MapLibre in a "Style is not done
  loading" crash; reload the page.
- MapLibre GeoJSON sources fetch in a worker: use absolute URLs (`location.origin + …`).
- **Battle-map Blender scripts: avoid `bpy.ops` for anything made many times.** Every operator call updates the whole
  scene before and after it, so with ~1,500 objects each call cost ~0.06 s: 2,000 `primitive_*_add` calls were two of
  the three minutes of a tile's build. `render.mesh_object` makes a mesh with bmesh instead (`box`, `cyl`, `blob` use it).
  Note `transform_apply(scale=True)` also applies location and rotation (they default to on), so the old `box` baked
  its place and turn into the mesh with the object at the origin; the bmesh `box` does the same, and textures in object
  space depend on it.
- **TerminusDB reads back** integers as text (`schema.normalize` converts every `xsd:integer` field, taken from the
  schema: `hops` was missed once and failed forecasts) and a lone `@inherits` as a string, not a list (`_schema_eq`
  allows for it; before, every start-up re-committed the schema, moving canon). A merge onto a moved canon is
  `store.three_way` in Python, one commit (TerminusDB's `apply` took 199 s for a 2,466-document forecast; this ~2 s);
  merge, cherry-pick and discard routes go through `routes._closing`: 409 while one is under way, 410 once the branch
  is gone ("already merged" when canon's log has its merge), which the Briefing shows as done.
- Git Bash rewrites `/app/...` in `docker compose exec backend python /app/...`: prefix `MSYS_NO_PATHCONV=1`.
- Generated worlds (wizard and the demo, `DEMO_REGION`) are **regions** (`generate(..., region_km=, cell_km=,
  max_towns=, mesh="voronoi")`): ~20k km2 provinces, towns a day or two apart. `generate(seed)` with no region is the
  old hex **planet** (coarse, India-sized provinces), kept only for older tests; its output must stay byte-identical.
- `atlas_state(day=None)` means "max day on the branch", so ended facts drop out.
- A new schema field reaches every user's world only through `main._bootstrap` (multi-user applies the schema to
  every campaign at start-up); before that fix, writes of a new field to a user's world failed "Schema check failure".
  Existing forecast branches keep the schema they were made with.
- Town plans on the globe (`atlas/townmap.py`) depend on driving Watabou's in-canvas menu (`plans.MENU_*`, CSS px
  from the top-right of a 1600 x 900 window): if Watabou moves it, saving still works (the picture), only the
  geometry is missing. At 1.5x a 2430 px square, the software renderer drops the plan's sea.

## Conventions

- **Looks** (`frontend/src/looks.ts` + `looks.css`): `data-look` on <html> (localStorage `lwe-look`, set before the
  first render in `main.tsx`; picker `LookPicker` in `JobTray.tsx`'s status menu) overrides the `@theme` variables:
  the ink scale (950 = page ... 100 = text; light looks run it the other way), ember, fonts, and in light looks the
  status colours (emerald/rose/amber/sky/violet -300 are dark there). So draw with `ink-*`/`ember-*`/those shades, never
  raw hex or `white`/`black` text, or a look won't reach it. `ink-500` is not defined (it inherits). The tokens live in
  `theme.css` (imported by index.css). **The tabletop shares them** (#252): `vtt/frontend/src/{theme.css,looks.css,
  looks.ts}` are copies made by `python scripts/sync_looks.py` (`tests/test_shared_look.py` checks); its `main.tsx`
  applies `?look=` (the engine's `looks.withLook(url)`, used by Session.tsx), `dm/ui.tsx` is the engine's kit
  (`LookPicker` in the DM header), `dialogs.tsx` has `ask`/`askText` (no `window.confirm`/`prompt`), `icons.tsx`
  Lucide, `brand.tsx` the lantern + "Living World Engine". The table's map overlays (`bg-black/*`) stay dark.
- **Wizards** (`frontend/src/wizard.tsx`, #252): `Steps` (jump to any step up to `reached`, ticks by `done`), `Knob`
  (named sizes; null = custom), `SummaryRow` (a line that goes back to its step). DungeonWizard re-plans on every change
  (debounced `dungeonPlan`, stale answers dropped) beside each step, `SIZES` knob; FoundWizard's places have stable
  `key`s (people/creatures point at them, `reindex` at save) and the `FILL` knob adds/removes `auto` places only;
  NewWorld keeps `touched` fields across a focus change. Wizards `ask` before closing once something was chosen.
- **Icons and dialogs** (#238, #244): icons are `src/icons.tsx`: `<Icon of={Plus} />` (Lucide, for actions) and
  `<GameIcon name="castle" />` (game-icons.net, CC BY 3.0, for world things; only the names in
  `frontend/scripts/build_game_icons.mjs` ship, in the generated `src/gameIcons.ts`: add one there and rerun it). No emoji
  or Unicode symbols as icons (arrows in running text are fine). Overlays use `src/dialogs.tsx`: `Dialog` (Radix: focus
  trap, Escape, one `z-50` layer), `await ask({title, body, yes, danger})` instead of `window.confirm`, `toast(text,
  {undo})` instead of `alert` (`<Toaster />` is in App). `AiBadge` (ui.tsx) marks what a model made.
  `Modal` (centred, the caller's own header/footer: wizards) and `Sheet` (right edge: the edit form) share `Dialog`'s
  focus trap; `useStay` keeps a lower dialog open under `ask()`/`askNewFaction`, which render in their own React roots.
- **UI words** (epic #253): DM-facing text says **tabletop** (the VTT app), **the table** (players' screen),
  **canon**, **forecast**, **rumours** (British spelling in text; code ids stay `rumor`), **factions**; never
  "BDI", "TerminusDB", "epistemic", "docs" or "VTT" on a DM screen (admin pages may name settings).

- **Phones** (#261): below `md` the header is one row and `App.tsx` draws a fixed bottom tab bar (`ICONS`); `--tabbar`
  (index.css: its height + `safe-area-inset-bottom`, 0 from `md`) is what fixed sheets sit above (`bottom-[var(--tabbar)]`)
  and `main` pads by. `.tap` (on `Button`), `[role=tab]` and selects are >= 40px on `pointer: coarse`; fields are 16px
  below `md` (iOS zooms otherwise). `viewport-fit=cover` + `env(safe-area-inset-*)`. Check a page at 390 px wide for
  sideways scroll (nothing wider than the screen outside an `overflow-x-auto` box).
- Python 3.11, type hints, Pydantic for every LLM I/O and API body; routes stay in `api/routes.py` with lazy
  imports of heavier modules. Frontend: React + TypeScript + Tailwind, all API types and calls in `api.ts`.
- Each feature: tests, README section (+ API table row + layout line), a feature branch, one PR into `main` on
  `BriScanlon/living-world-engine`. Commit messages end with a `Co-Authored-By:` line for the assistant; PR bodies
  end with the Claude Code attribution line.
- Keep mock mode working for every new LLM call (add a deterministic twin in `llm/mock.py`).
- The design doc with phases, status and future epics is a Claude artifact:
  `https://claude.ai/artifact/AbrrzUUhNba6zc2wuk8MwU` (World Atlas: Living World Engine × VTT, Design).

## Status (2026-11-27)

Done and merged: engine core (forecast, briefing, merge/cherry-pick, time travel, ingestion), World Atlas (globe,
Azgaar import, PMTiles), new-world wizard + SRD 5.2.1, VTT link (map footprints, DM scenes), world-aware AI maps,
portrait tokens, session log -> forecast, tokens on the table, party fog of war, party overland map on the table,
travel times (roads, sea, SRD paces) in forecasts and atlas, zoom-in maps of any spot, durable forecast runs
(survive restarts, resume). All six design phases done.

Real model: forecasts run end to end on the GPU PC (`qwen3.8:27b-24k`, flash attention, `LLM_MAX_TOKENS=8192`,
`forecast_check.py --days 9` passes in ~10 min). Fixed from those runs: #12–#16 (client, extraction, docs), #23
(a live run resumed twice), #24 (arbiter context; grouped arbiter calls), #30 (goal clocks handing over lost
conquests), #31 (diplomacy timed as army marches).

Native world generation (epic #45) is done: phases #38-#44, `backend/atlas/worldgen/`, `docs/worldgen.md`. Wizard
worlds and the first-run demo are generated regions; the demo moved there with `scripts/move_demo_to_region.py`.

Backlog: none open. Done since: villages and hamlets (#72), the rest of the world around a region (#74).
Done since: the homebrew catalogue epic (library, overlay, wizard, editor); battle strength from challenge ratings;
"Open in VTT" from the briefing (`place` on each event/rumor, `to-table` with `mark_visited: false`); LLM-written
wizard prose (`wizard/prose.py`); globe labels as symbol layers with bundled glyphs (`frontend/public/fonts`); ingestion links to the catalogue
(`ingestion/catalogue_link.py`: SRD + homebrew `srd_ref`, challenge/threat, species).
