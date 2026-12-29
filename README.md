# 🕯️ Living World Engine

An open-source (MIT) **living world engine for tabletop RPGs**. It ingests your campaign lore into a
version-controlled, **bi-temporal knowledge graph** (TerminusDB), forks the world at the end of each
session, lets NPCs and factions act on their own desires, needs, fears and *beliefs* in a
**LangGraph multi-agent simulation**, and hands the DM a 4-part forecast briefing with full
branching, diffing, cherry-picking, merging and time-travel.

```
 Session notes ──► fork main ──► apply party actions ──► ┌─ activation radius (2 hops + goal clocks) ─┐
                     (branch)       (events, trust,       │  agent turns (BDI, KNOWS-only context)     │ × rounds
                                     knowledge)           │  world arbiter (resolve clashes → events)  │
                                                          └─ rumors (public/leaked → taverns)  ────────┘
                                                                          │
              DM Briefing ◄── diff main vs forecast/session-N ◄── finalize report
     merge to canon · cherry-pick events · discard & re-run · time-travel any branch/day/commit
```

Everything runs on a laptop with **`MOCK_LLM=true`** (deterministic, rule-based BDI agents — no GPU),
or against any **OpenAI-compatible** endpoint (Ollama, vLLM, LM Studio, OpenAI…) on your LAN.

---

## Quick start

Requirements: Docker with Compose v2.

```bash
cp .env.example .env          # defaults: MOCK_LLM=true, demo world seeded on first start
docker compose up --build
```

| What | URL |
|---|---|
| DM dashboard | http://localhost:5173 |
| Backend API (OpenAPI docs) | http://localhost:8000/docs |
| Virtual tabletop: DM screen · player table | http://localhost:8080/dm · http://localhost:8080/table |
| Map generator (self-hosted Azgaar, MIT) | http://localhost:8070 |
| TerminusDB dashboard (admin / `root`; this machine only) | http://localhost:6363 |

On first start the backend creates the `living_world` database, applies the schema and seeds
**Greywater**, a small harbour town (see [Demo world](#demo-world)). Then:

1. **Play** → *Use demo summary* → **Run Forecast**. Watch each step of the forecast run live.
2. **Read the briefing →** read the four sections; tick events and **Merge ticked**, or **Merge all** into canon.
3. **World** → spin the globe; pick the forecast under *Showing* (or **Show on the map** in the briefing), tick
   *Compare with canon* and press ▶ to watch provinces change hands day by day. Switch to **Party view** to see only
   what the party knows.
4. **Canon history and undo** (the world menu in the header) → every save to canon; **Undo to here** puts canon
   back as it was after one.
5. **Library** → **Ingest** Obsidian notes / PDFs / Word docs (try the files in `sample_data/`).
6. **✦ New world…** (the world menu) → answer (or roll) five Guidebook-style steps and build a fresh campaign world;
   switch between worlds from the same menu.
7. **On the table** → open the VTT's DM screen, generate or import a battle map, then in the atlas open a place,
   link the map under *On the table* and press **Send scene to the VTT**: the map goes on the table and the DM screen's
   **World** panel shows who is there, tensions, rumors and SRD stat lines. **✦ Paint it as it is** has the VTT
   paint the place as it stands on that day; **Portraits** paints a token for everyone there.
8. **After play** → the VTT's **Session Log** has your notes plus the places you visited; in **Play**
   press **From the table** to pull it into the next forecast's summary.

Ports already in use? Override `FRONTEND_PORT`, `BACKEND_PORT`, `TERMINUSDB_PORT` in `.env`.

**Across the LAN:** the dashboard, API and VTT listen on every interface, so other devices use this machine's
address (`http://<lan-ip>:5173`, `http://<lan-ip>:8080/dm` · `/table`). There is no login, so do this on a trusted
network only. TerminusDB is bound to `127.0.0.1`: it holds the whole world behind a default password, and only
the backend (over the compose network) and local tools need it.

Re-seed from scratch (deletes all branches):

```bash
docker compose exec backend python /app/scripts/seed_demo_world.py --reset
```

### Using a real LLM

```ini
# .env
MOCK_LLM=false
LLM_BASE_URL=http://host.docker.internal:11434/v1   # Ollama on the Docker host (or http://<lan-ip>:11434/v1)
LLM_API_KEY=ollama
LLM_MODEL=llama3.1:8b                               # anything that follows JSON instructions well
LLM_JSON_MODE=json_object                           # json_schema for vLLM/OpenAI strict schemas; none to disable
```

`docker compose up -d --build backend` to apply. Every LLM call returns a validated Pydantic object;
invalid JSON is re-prompted with the validation error (`LLM_MAX_RETRIES`). Agent turns run in
parallel (`LLM_CONCURRENCY`).

### Optional heavy ingestion extras

| Feature | Enable | Without it |
|---|---|---|
| `docling` (high-fidelity PDF/DOCX/PPTX → Markdown) | `INSTALL_DOCLING=true` | PDF via `pypdf`, DOCX via `python-docx` |
| `faster-whisper` (local audio transcription) | `INSTALL_WHISPER=true`, `WHISPER_MODEL=base` | audio uploads are rejected |

These are build args (docling pulls in PyTorch, ~2 GB): set them in `.env`, then `docker compose build backend`.

### Multi-user (behind Traefik + authentik)

`docker-compose.multiuser.yml` runs the engine for several DMs behind a reverse proxy with forward auth (authentik's
proxy outpost, or anything else that passes the username in a header):

```bash
# .env: LWE_WORLD_HOST, LWE_TABLE_HOST, LWE_SCREEN_HOST, LWE_MAPGEN_HOST, LWE_PROXY_SECRET, VTT_ENGINE_KEY (see .env.example)
docker compose -f docker-compose.yml -f docker-compose.multiuser.yml up -d --build
```

* **Your worlds are yours.** Each world (TerminusDB database) has an owner: whoever built it in the wizard or copied it.
  The owner can **share** it with other users as co-DMs (they can open and change it); members of `AUTH_ADMIN_GROUP`
  see and change everything. Worlds made before multi-user mode belong to nobody, so only admins see them until an
  admin shares them. Who owns what, and which world each person has open, is kept in `access.json` beside the atlas
  folder.
* **The Greywater demo is read-only** for everyone but admins: **✦ Make my own copy** clones it (history included).
* **Each user has their own open world, homebrew library and tabletop.** Forecasts, ingestion and wizard builds keep
  running as whoever started them, on the world they started on.
* **One tabletop per DM.** The VTT runs behind a gateway (`vtt/backend/gateway`, `python -m gateway`) that starts a
  separate VTT process per user, with its own data folder (`/data/tables/<user>`), on first use, and stops it after
  `VTT_IDLE_MINUTES` without use. The DM screen is on `LWE_TABLE_HOST`, behind sign-in. The players' display is on
  `LWE_SCREEN_HOST`, with no sign-in: **🔗 Player screen link** on the DM screen copies a private link that opens your
  table there, and **↻** replaces it, so old links stop working. The screen host serves only the table page, its media and a
  `role=table` socket, so hidden tokens and the DM's scene never reach it.
* **Trust.** Only the proxy may say who someone is: it adds `X-LWE-Proxy-Key` (`LWE_PROXY_SECRET`), and the backend
  and the VTT gateway refuse requests without it. The engine names a table to the gateway with `VTT_ENGINE_KEY`.
  Nothing is published on host ports except TerminusDB on the host's localhost, as in the base file.

With `AUTH_MODE=none` (the default, plain `docker compose up`) there is one implicit admin and everything works as a
single-DM install.

---

## How it works

### 1. Bi-temporal, motivational graph (`backend/graph/schema.py`)

Two independent time axes:

* **Transaction time** — TerminusDB commits. Every write (seed, ingest, each simulation step, merge,
  cherry-pick) is a commit on a branch, so you can diff, branch, merge and read the DB *as it was
  recorded* at any commit.
* **Valid (in-world) time** — every node and edge has `in_world_start` / `in_world_end` (campaign
  day integers) plus `source_session`. Facts are **never deleted**: when Vane's trust in the party
  drops, the old `RelationshipEdge` gets `in_world_end` + `ended_by_event` and a new edge starts.
  A snapshot at day *D* keeps docs with `start ≤ D < end`.

| Kind | Types |
|---|---|
| Nodes | `Character`, `Faction`, `Location`, `Item`, `Monster`, `Event`, `Rumor`, `Goal` (all inherit `Entity`) |
| `DesireEdge` | `from_id` → `target_id` / `target_text`, `kind` WANTS·NEEDS·FEARS, `priority` 0–1 |
| `ControlEdge` | `from_id` → `target_id`, `kind` CONTROLS·OWNS |
| `RelationshipEdge` | `from_id` → `to_id`, `trust_score` −100…+100, `label` (ally, rival, debt…) |
| `EpistemicEdge` | `agent_id` → `fact_or_event_id`, `kind` KNOWS·BELIEVES, `confidence` 0–1 |
| Meta | `Alias` (entity-resolution table), `ForecastRun` (inputs + report of each forecast) |

Edges carry `source_event` / `ended_by_event` provenance links, which is what makes cherry-picking an
event *together with its consequences* possible. `Goal`s are progress clocks
(`clock_progress/clock_segments`, ticking every `ticks_every_days`).

**Epistemic rule.** An agent's prompt is built by `WorldView.agent_context()` and contains only:
itself, its desires, goals, holdings, relationships, and nodes it is linked to via `KNOWS`/`BELIEVES`
(own or its faction's). Intents that target anything else are downgraded to `observe` and reported as
*epistemic violations* in the briefing. Secret acts are only *suspected* (`BELIEVES 0.5`) by victims
until they investigate; rumors spread `BELIEVES` edges to locals.

### 2. Ingestion (`backend/ingestion/`)

| Input | Path |
|---|---|
| Obsidian / Markdown | YAML frontmatter → node properties (`type`, `aliases`, `faction`, `location`, `wants`, `needs`, `fears`, `controls`, `owns`, `allies`, `rivals`, `enemies`, `knows`…); `[[Wikilinks]]` → baseline edges (an agent's note linking `[[X]]` ⇒ it KNOWS X; unknown links become stub nodes) |
| PDF / Word / HTML | `docling` → Markdown (fallback `pypdf` / `python-docx`), chunked by heading |
| Session notes / audio | text, or `faster-whisper` transcript; facts stamped with the in-world day |
| Extraction | LLM → `{nodes, edges, events}`: only what the text states (no guessed motives). Nodes are named things; a role on its own ("the captain", "guards") or an idea ("hunger", "unrest") is never a node, and a wanted or feared idea is kept as words. Spells, features and traits are never items: a **character sheet** (stats, AC, hit points) is read as one character with species, role and gear. Mock mode uses pattern heuristics ("X fears Y", "X owes Y"…) |
| Entity resolution | alias table + honorific and realm stripping + `rapidfuzz` — "The Baron", "Lord Vane", "Baron Vane" → `Character/lord-aldric-vane`, "Varn" → the Kingdom of Varn; inside one note, a short name or title only one of its entities fits ("the bridge", "the Captain") links to it, and a first name only one character has links to them. A note titled with a known entity's name (`Tamsin Reed.md`) is about them. New nicknames are saved as `Alias` docs (titles and plain nouns are not) |
| Events | what happened (who, to whom, where) becomes an `Event` on the ingest's day, less "N days ago" when the text says so; those in it know of it. Give **a day below 0** for the recent past, before the campaign's day 0 |
| Descriptions | each named thing gets a description of everything the passage says about it, not a one-line label; when later notes mention something already known, the sentences they add are appended to its description (up to 6,000 characters). Forecast prompts see the first 300 characters of a known thing's description and 1,500 of an agent's own |
| Your edits stand | a note never brings back what the DM ended (a removed entity, edge or event stays removed and isn't linked to), the model only fills fields an entity lacks, and lore keeps existing relationships and owners (session notes and a note's own frontmatter may change them) |
| Catalogue links | inside the campaign's homebrew layer: a creature or treasure that matches an SRD or **homebrew** entry gets its `srd_ref` (a creature also its challenge rating and threat, so it counts in battle strength), and a character's people becomes its `species` ("Ysolde, a Mirefolk smuggler", "two Marsh Wights", "the trolls" all match; homebrew wins over the SRD). The model is told which homebrew names the passage uses; mock mode finds them by name |

Each file is one commit. **Preview** (`dry_run`) reads the notes and lists what they would add or change without
writing anything, as a list to check: untick what's wrong (edges, events and aliases that need it go too), fix a new
thing's name, change what kind of thing it is (a person read as a place), or pick who it already is in the world (it
merges there: references move, its name becomes an alias). **Save** writes exactly that list, without reading the
notes again (`POST /api/ingest/jobs/{id}/save`; refused with 409 if the world changed since, *Save anyway* forces it).
A preview into a new draft name reads canon and makes the draft when saved. Or ingest into a scratch branch (e.g.
`ingest-session-15`), review it in the map (or Library → Ingest's drafts), then merge.

**Descriptions from the sources** (`ingestion/describe.py`): for a world ingested before descriptions were kept in
full, or from a long book, rewrite every person's, faction's, place's, thing's and creature's description from all the
paragraphs of the source files that name it (name or alias, whole words; everything under a heading with its name), the
most telling first, up to ~9,000 characters a call. The model writes one to four paragraphs from those passages and
the description so far, inventing nothing (mock mode: the passages' sentences naming it). Saved as `[dm] Descriptions
from sources` commits of 40 things, so a cut-off run keeps its work; `--skip-longer 600` carries on from there. A reply
much shorter than what was there is not saved.
`docker compose exec backend python /app/scripts/describe_from_sources.py <campaign db> <files or folders> [--dry-run]
[--limit N] [--id Type/uid]`.

**Read and check** is the Ingest page's main button (saving without checking is the small link beside it). Each fact
in the list shows the line of the note it came from (`lines`: the lines naming most of what it's about; extraction
doesn't say which line it read, so it's a match by name), and a **Cast** lists the people and creatures named, new or
known, with names the notes matched to someone already in the world. A new thing renamed in the review keeps the name
it was read as as an alias, so the next notes that call it that find it (`ingestion/review.py`).

### 3. Simulation (`backend/simulation/engine.py`)

A compiled LangGraph `StateGraph`:

1. **`fork_canon`** — branch `main` → `forecast/session-{N}-{timestamp}` (records the fork commit).
2. **`apply_session_delta`** — the summary becomes party-action `Event`s, item transfers, deaths,
   trust shifts and `KNOWS`/`BELIEVES` for participants, victims and witnesses.
3. **`select_active_agents`** — wakes Characters/Factions within **2 hops** (`ACTIVATION_HOPS`) of
   affected nodes (via relationship/control/desire/membership/location links), plus any agent whose
   high-priority goal clock ticks during the round.
4. **`run_agent_turns`** — BDI: each agent sees only its epistemic context and returns an
   `AgentIntent {action, target_id, resources_spent, reasoning, public_or_secret}`.
5. **`world_arbiter`** — resolves simultaneous intents (contests by resources/influence, fighting
   strength, relationships), emits `WorldEvent`s with relationship shifts, control changes, goal progress,
   new goals/fears, deaths, and knowledge gained; completed goal clocks fire consequences.
   A clock whose goal takes a place or an item (conquest, seizure, theft) stops one segment short until its
   owner actually wins the target: time and failed attempts bring it to the brink, only a victory finishes it,
   so a goal never hands over what the arbiter ruled lost (or what an army hasn't yet reached).

   **Battle strength.** Attacks, seizures, thefts and sabotage weigh who actually fights
   (`simulation/strength.py`). Each side's people and creatures get a challenge rating from their own
   `challenge`, their `srd_ref` stat block (SRD or homebrew), a creature's `threat`, an NPC's role
   ("Captain of the Watch" fights as a Guard Captain, a "Baron" as a Noble) or level, else a commoner. A side's
   strength is `10 × log2(1 + XP/100)` over the SRD encounter XP of its units: a goblin is about 6, an ogre 25, a
   troll 42, an adult dragon 75. The attacker brings its faction's people in the same settlement (a faction acting as a whole
   musters everyone); the defender is the holder or rival with its people there, plus every creature at the place:
   a lair always defends itself. The mock arbiter adds strength to its dice ("…and was beaten back. (Old Tam
   (CR 0) against Troll (CR 5), Bog Rats x8 (CR 1/8).)"); the real arbiter gets the same `forces` in its prompt
   and is told to weigh them heavily.
6. **`propagate_rumors`** — public/leaked events become `Rumor`s in taverns/settlements with
   `accuracy` (True / Exaggerated / False) and a ready-to-read line of dialogue.
   **News travels on** (`simulation/news.py`): every rumour heard by the round's end, this forecast's or canon's, is
   carried by travellers to the two nearest settlements that haven't heard of that event yet, arriving after a
   rumour's journey by road and sea lane (never before the round began). Each retelling may grow wilder (True →
   Exaggerated → False), and the locals half-believe it, so a far town acts on old, garbled news days later. It goes
   at most 3 tellings from the first, to at most 12 settlements an event, and stops once the event is a month old.
   No extra model calls. The briefing marks these rumours *passed on*.
   **Letters**: an agent may `send_letter` to a person or faction it knows, with the letter's words and what it tells
   of. Letters skip the arbiter. A courier rides from sender to recipient, and the letter becomes a secret `letter`
   event (✉ in the briefing) on the day it arrives at the recipient's place. The recipient knows of it, and of what
   it tells of, from that day. A spy ring of another faction (not a firm friend of the sender's side) in the sender's
   or the recipient's town may read it on the way (40%): its faction learns of it a rider's journey later, and 30% of
   the time it is kept and never arrives.

Steps 3–6 loop once per round (`ROUND_LENGTH_DAYS`, max `MAX_ROUNDS`) across the forecast window,
so round-1 events become round-2 knowledge and motives: genuine ripples. Each step commits to the
forecast branch, so the branch log is an audit trail of the simulation.

### 4. World Atlas (`backend/atlas/`, `frontend/src/views/Atlas.tsx`)

A MapLibre GL **globe** of the campaign planet that shows the simulation for any branch and in-world day.

* **Key** (`views/MapKey.tsx`): the **🗝 Key** button in the map's bottom-left corner opens a panel explaining the
  dots, lines, colours and pictures on the globe: places by size, villages, the place pictures, highways, roads,
  trails, sea lanes and rivers, biomes and realm tints, events by kind and rumours, companies and their marches, the
  party's fog, and overland pace by ground. It follows the look (data or parchment) and the view (DM or party), and
  remembers whether it was open.

* **World source:** [Azgaar's Fantasy Map Generator](https://github.com/Azgaar/Fantasy-Map-Generator) (MIT). Step-by-step: [docs/azgaar-field-guide.md](docs/azgaar-field-guide.md).
  Export with *Export → Export to JSON → **Full*** (Save keeps a separate `.map` for editing in Azgaar), then
  `python scripts/import_azgaar.py MyWorld_Full.json [--branch import-1] [--place-greywater]`
  or `POST /api/atlas/import`. Coordinates use Azgaar's own projection (`lonW + x/width·lonT`, `latN − y/height·latT`).
* **What the import creates:** realms → `Faction`s (colour, treasury, influence from size), provinces → `Province`
  + a bi-temporal `CONTROLS` edge, burgs → `Location`s with `lon`/`lat`, diplomacy → trust, plus border claims
  (WANTS), war goals with clocks and knowledge of neighbours — so imported realms act in forecasts and **borders move**.
* **Static layers** (land, biomes, provinces, rivers, roads, burgs) are dissolved from Azgaar's cells with Shapely and
  written as GeoJSON; inside Docker **tippecanoe** packs them into one **PMTiles** file served with HTTP range requests.
  Without tippecanoe the atlas loads the GeoJSON directly.
* **Live layers** come from `GET /api/atlas?branch=&day=&compare=`: province controllers (applied with MapLibre
  feature-state, so dragging the day slider recolours borders without re-tiling), places with who is there,
  events of the last 30 days (ringed when new on the branch), and tavern rumors. `GET /api/atlas/place/{id}` gives
  a place's holder, people, history and rumors.
* **Town plans** (`backend/atlas/townplan.py`): a settlement's panel (a village dot on the globe's too) shows its
  street plan from Watabou's free [Medieval Fantasy City Generator](https://watabou.github.io/city-generator/), villages
  and hamlets included: only that generator exports the geometry that lays a saved plan on the globe and lets battle
  maps be built from its streets, so a village's local map is made the way a town's is. It is linked as Azgaar's burg
  editor links towns: size from population (bigger than Azgaar's, so a town has a house for each household: about
  1,400 buildings for 9,000 people), river, coast, walls, citadel, plaza,
  temple and shanty town, and a fixed seed, so a place always gets the same plan. An Azgaar import keeps each burg's
  own features, MFCG seed and custom link (in `burgs.geojson`); other places get them by Azgaar's rules, seeded from
  the place. Plans are drawn on Watabou's site (an embedded preview plus "Open full size"). The
  party view shows the plan of places the party has been to. **Show on the table** / **Save to library**
  (`POST /api/places/{id}/town-plan`) has the VTT render the plan in headless Chromium (`vtt/backend/app/pipeline/plans.py`,
  job kind `plan`: the full plan with names, compass and scale bar at 2880 x 1620, the generator's Menu button painted
  over; only `https://watabou.github.io/` links), saves it to the DM's map library (tag `lwe-plan`, shown whole on the
  table, no battle grid), and links it to the place as its `town` map. A town map sits beside the place's battle
  map (a new link only ends a map of the same kind) and has no footprint on the globe. **Local map here** (the map's
  right-click menu) uses the plan too when the spot is on a settlement (a town within its reach, which grows with its size, or a
  village dot): `POST /api/atlas/local-plan`. A village dot is added to the world as a `village`/`hamlet` Location
  first (`townplan.village_doc`, so its pop-up link, `GET /api/atlas/village-plan`, and the saved plan are the same).
  Anywhere else it is still painted from the world around it.
  * **What each building is** (`backend/atlas/buildings.py`): a plan laid on the globe has its buildings given kinds,
    from where each stands and the town's size, rank and lore: a temple (towns of 2,000 or more, or lore naming one)
    and a guildhall front the main square, a village has a chapel; inns stand by the gates on the roads in, each with
    its stables; taverns along the streets; smithies on the roads in; warehouses by the piers; a watermill by the water
    or a windmill on the edge; barns round a village; a bathhouse near the square of a town of 3,000 or more; a
    brewery, granaries, a tannery by the water (else on the edge) and potters' kilns on the edge; a playhouse out on
    the edge of a town of 5,000 or more and a fighting pit in one of 3,000 or more (or any town whose lore names a
    theatre, players, an arena, pit fights or bear-baiting), each on a broad footprint. Seeded by the town, stored in the plan (`buildings` features
    grouped by `kind`, plus `building-label` points), so every battle map of the town agrees. Plans saved before this
    are given kinds the first time a battle map is made there (`buildings.ensure`). The globe tints buildings by kind
    and names the special ones from zoom 16; the battle-map worker builds by kind (a temple as the climate builds its
    church, with a churchyard of graves round it; a tower mill; the smithy, inn, tavern, guildhall, bathhouse, brewery
    and granary cut open, roofless, to show their insides; a tannery's dye vats, a potter's kilns; a playhouse's galleried ring round its yard and stage, a fighting pit's
    benches stepping down to its sanded pit) and names them on
    the map with small parchment tags.
  * **Strongholds** (`atlas.local.strongholds_near`): a place named a watchtower, keep (castle, citadel...) or fort
    (stockade, outpost...) is built whole on its battle map, and on the maps next door where it reaches onto them; a
    new map made under such a name builds one too. Open country with no road through can then be mapped. The worker
    sites it clear of the road with its gate turned to it and a track out (`prep.strongholds`): a round watchtower
    with a beacon on its crenellated top, a stair to its door, a lean-to and a paddock; a square keep with corner
    turrets, twin lead roofs and a forebuilding at the back of a walled bailey, a hall and stables in it; a palisade
    of sharpened stakes inside a ditch, timber towers at its corners and over its gate, a longhouse, a storehouse and a
    fire pit inside.
  * **Settlement sizes** (`backend/atlas/settlements.py`, the Dungeon Master's Guide's): hamlet 20-60, village
    61-200, town 201-5,000, city 5,001-25,000, capital 25,001-60,000. A generated world's realm capitals get capital
    sizes, its province seats city sizes and its other towns town sizes (the better the land, the bigger; most towns
    small), village and hamlet dots get theirs when they become places, and an imported town is a town or a city by
    its population (`kind_for`). The population sizes every plan drawn of the place.
  * **Following the lore**: the place's own population wins over the import's (features are decided again for a
    town that has grown or shrunk), and words in its lore turn features on (`townplan.LORE`: markets -> a square,
    a priestess -> a temple, slums or urchins -> a shanty town; the panel says which words did it).
  * **A key and pins**: a saved plan gets a numbered key of the town's places down its right side (with each one's
    kind and who is based there). **📍 Pin places** opens the bare plan (`GET/POST /api/places/{id}/plan-pins`):
    pick a place, click where it is; the VTT redraws the library map's pins and key without rendering again
    (`POST /api/plans/{asset}/key` on the VTT; the table follows). A pin (`Location.plan_pin`) belongs to the plan
    it was set on (`service.plan_tag` of its link): a new population or seed draws other streets, so old pins drop.
  * **Big cities** that run off the 16:9 frame are drawn again in a square, then an upright, window
    (`plans.REFRAMES`, a fresh load each: resizing a drawn page loses its sea, and it ignores a scripted wheel).
  * **On the globe at true scale** (`backend/atlas/townmap.py`): saving a City Generator plan also takes its own
    "Export as JSON" (buildings, walls, roads, greens, squares, piers, water and named districts, in metres) through
    its menu; linking the plan places it round the town, turned so its sea faces the atlas's sea and slid so the two
    shores meet (`townmap.fit`), in `<atlas>/towns/<uid>.geojson` (`atlas_state.towns`,
    `POST /api/places/{id}/plan-on-globe` to place it again). The globe draws it with level of detail: districts and
    their names from zoom 11, buildings from 12, each outlined from 15.5, walls and roads at their width in metres.
    Piers must reach the atlas's sea (`townmap.docks_at_sea`): the fit weighs piers at the shore with buildings on
    land, and a pier left on dry land is dropped. Close in, the districts are the town's street-coloured ground; on
    the parchment and ink looks the plan is inked, and the tiles under it have clear ground (no woods, no symbol).
  * **Our own plans** (`backend/atlas/citygen/`): **Draw our own plan** in a town's panel lays the town out where it
    stands on the atlas with our own generator, in a street layout the DM picks: *Grown* (old Rome, London),
    *Planned* (a founded Roman colony), *Grid* (Alexandria) or *Ringed citadel* (below); by default, its people's own. The spec comes from the world (`citygen/world.py`):
    its population; walls for a capital, a city of 20,000 or more, or lore naming them; wharves for a coastal port
    (more for "a great port"); a forum and temple, a palace for a capital or a court in the lore, baths, an
    amphitheatre and a circus by size or lore; and the names of its districts, wards and quarters. It is generated
    and drawn in the background (`POST /api/places/{id}/own-plan`, poll `GET /api/own-plans/{job}`; about a minute
    for a large city), uploaded to the VTT library like a rendered plan (`POST /api/plans/upload` on the VTT), linked
    as the town's plan from the slider's day and laid on the globe as generated (no turn or slide), with its great
    buildings named, its wall towers and aqueducts. The same town and layout always give the same city.
    **Street names** (`citygen/streets.py`) are in the tongue of the culture the region is modelled on, read from the
    lore of the town, its realm and the realm's seat (Rome or legions -> Latin; also Greek, Arabic, Norse, French,
    German, English; Latin by default): each road out of a gate is named after the nearest town that way (Via
    Ostiensis to Ostia, London Road) from the country to the forum, the great avenues and the street inside the walls
    have their own names. They are lettered along the streets on the plan and on the globe (from zoom 14.5).
    **Ringed citadels** (`citygen/citadel.py`, layout `citadel`): a proud, secluded people's mountain hold (Orelin's
    grey elves). Unless the DM picks a layout, a town whose holder (or province's holder, or a faction seated there)
    has the building style *Volcanic citadel* gets one. The town is cut into 2 to 4 walled rings by size (under
    3,000 people, under 15,000, more), each a step up in rank: close-set houses along terrace lanes in the lower ring,
    fewer and larger houses with gardens higher up, and the citadel at the heart with its keep (named like a palace),
    a temple and its court. Each ring's gate is turned from the one below, so the way up winds round; the outer wall
    has one gate where the main road comes in (two for 20,000 or more). Outsiders stop at a small walled **Foreign
    Quarter** with its market by the main gate, outside the walls. No sprawl at the gates, tombs or aqueduct. The
    DM's district names go to the rings from the bottom up, then the citadel; each district carries its `level`
    (0 = the foreign quarter, up to the citadel).
* **The DM's own lore over the wizard's** (`backend/graph/lore.py`): **Replace the wizard's version of this
  place…** in a town's panel lists what the New World wizard invented there (its districts, notables, factions based
  there, their goals, rumors and links) and, on confirmation, ends it from the slider's day
  (`POST /api/places/{id}/replace-generated`, `dry_run` first), so ingested campaign notes stand alone. The party,
  the DM's own additions and past events stay; nothing is deleted. A party standing in a place that has ended is in
  the nearest place round it that still stands, and on the same day where it acted beats where its members are beats
  a place only marked visited (`atlas/party.py`).
* **Labels** are real MapLibre symbol layers with glyphs bundled in `frontend/public/fonts` (Noto Sans, OFL; no
  glyph server): continents and capitals on the whole globe, cities from zoom 3, towns from 4.5, taverns, manors and
  other local places from 8, and province names (one per province, at its centre) from 3.2. They collide instead of
  piling up, with the party's start town first, then capitals, cities, towns. Labels on the **far side of the globe
  are not drawn**. In the party view only provinces the party knows are named (heard-of ones fainter).
* **First run:** with `ATLAS_SAMPLE_ON_STARTUP=true` the backend generates the demo region, *Thessaly Reach* (a medium
  temperate region of continents from the native generator, written in Azgaar's Full JSON format; see
  [docs/worldgen.md](docs/worldgen.md)), imports it, and places Greywater on a port town as a vassal of the local
  realm. An existing demo on the old whole-planet sample moves with
  `docker compose exec backend python /app/scripts/move_demo_to_region.py [--dry-run]`.

### 5. New-world wizard and campaigns (`backend/wizard/`, `frontend/src/views/NewWorld.tsx`)

**✦ New World** builds a complete campaign world in a few seconds, asking questions in the decision order of the
AD&D *World Builder's Guidebook* (the order only; wording, options and tables are the engine's own):

| Step | You choose | The engine creates (one `[setup]` commit each) |
| --- | --- | --- |
| Approach & focus | Planet-in, Kingdom-first, Local-out or Literary; a campaign focus (seafaring, court intrigue, frontier, dying world, holy war…) that pre-fills every step | — |
| 1 World | name, seed, climate band, detail (small / medium / large region), or *use my Azgaar export*, or *from a picture of my own map* | a **campaign region** on the globe (about 1,500, 2,500 or 4,000 km across, placed at a latitude that fits the climate) and its atlas layers (PMTiles in Docker) |
| 2 Continents | shape of the land | named continents and islands |
| 3 Kingdoms | realms, how hostile, cultures and naming style, peoples (SRD species), religions | realms, provinces, towns, diplomacy, border claims and war goals; a ruler per realm; churches, cults and their gods |
| 4 Local area | starting town, tavern, the local power struggle, notable NPCs, party name, rarity of a contested magic item | two rival local factions, NPCs with conflicting WANTS / NEEDS / FEARS, debts and secrets, goal clocks, an SRD magic item both sides want, the party, opening rumors |
| 5 History | years of history, ages, a defining catastrophe, a hero's saga, monster density, party level band | founding and wars (negative in-world days), the catastrophe and its lair, a legendary hero, SRD monsters in every province's wilds |

**Prose by the model.** With a real model (`MOCK_LLM=false`) and *Have the model write descriptions* ticked (the
default, under History), a last pass has the model rewrite the template descriptions of the most table-relevant
things: the starting town's places, factions, notables and treasure first, then realms, faiths, rulers, gods, the
hero and the history's events (up to 96, in batches of 12, `LLM_CONCURRENCY` at a time), in one extra
`[setup] prose` commit. Provinces, wilds and monsters keep their short templates. The model is shown public facts
only (never desires, relationships or goals) and told to keep every name, invent nothing named and write only what
is commonly known, because agents read the descriptions of what they know. Anything unusable, and any batch that
fails, keeps its template: a world always builds. On qwen3.8:27b (7900 XT) a small world's 57 descriptions take
about a minute and a half. Mock mode leaves the templates alone.

**Terrain.** Generated regions use the native generator (`backend/atlas/worldgen/`, epic #45): a Voronoi mesh
(~11,500 cells for a medium region) and a heightmap whose mountain ranges follow tectonic-plate boundaries, with
coasts drawn by fractal noise. *Continents* gives two or three landmasses with open sea between them, *pangea* one
great landmass, *islands* and *archipelago* many islands; land share follows the shape. Water drains properly: basins
are filled or become lakes, every cell flows to its lowest neighbour, and rivers (40-odd on a medium continent, with
tributaries) run downhill to the sea or a lake. Coastal cells get a harbour rating (sheltered coves, river mouths)
for ports. Climate follows the region's latitude and land: it cools toward the poles and up mountains, prevailing
winds (trade winds, westerlies) carry sea air inland and rain it out on the way up a range, leaving a rain shadow
beyond, and the rain feeds the rivers. Biomes come from temperature and rain (a temperate region gets forests on
its wet coasts and grassland or steppe in the lee of its mountains, a tropical one savanna, rainforest and desert,
with ice only on its highest peaks). Peoples and polities follow the land: cultures grow from habitable spots and
are divided by mountains and sea, realms expand from capitals at a cost that rises over mountains, across rivers and
into another people's land (so borders follow ridges, rivers and cultures; only glaciers stay wild), towns go where
people would live (good land, rivers, sheltered harbours, which become the ports), and provinces are even
county-sized patches, each with a town. Roads join neighbouring towns (a spanning tree of least-cost paths that keep
to valleys and passes, merging into trunks), trails cut long detours, highways join neighbouring capitals, and sea
lanes link ports across water, which travel sails at ship speed. A medium region generates in about a second.

**Your own maps.** *Map source: Use my Azgaar export* uploads a Full JSON from Azgaar's Fantasy Map Generator,
which runs **self-hosted** as the `fmg` service (http://localhost:8070, a pinned upstream tag; see
[fmg/README.md](fmg/README.md)); the wizard links to it. Make it a region rather than a planet (*Map size*,
*Burgs number*): Azgaar's default map spans the globe with ~900 burgs, the same year-long journeys and too many
documents for the engine.

**Your own drawn map.** *Map source: From a picture of my own map* takes a photo or scan of a map you drew or
painted (coloured pencil, paint or ink) and makes the region from it, in four steps on the wizard's World card:

1. **Upload** the picture. The wizard finds the page on the desk and puts a handle on each of its corners.
2. **Corners**: drag them onto your map's corners, leaving out the desk and any binding; *Read the map* squares the
   page up and makes a first guess at its ground (about ten seconds): sea from blue strokes, tundra from pale cyan,
   grassland, sand, forest from drawn trees, mountains from grey shading, rivers from dark blue ink.
3. **Paint**: the guess lies over your drawing (a slider fades between them). Fix it with the brushes (sea, ice,
   desert, scrub, hills, grassland, forest, mountains, swamp, jungle, tundra), draw or rub out rivers, and with *Add
   places* tap where each capital, city, town or castle is and name it. Add your realms, each with a colour and a
   capital among the places; every place is a town whose lands become its province. With no realms the generator
   makes its own.
4. **Make the map** with its height top to bottom (miles or km): the region is generated (heights, rain, rivers along
   yours, climate) and drawn so you can check it, then *Build this world* runs the other steps as usual.

No model is needed: the reading is image processing (`atlas/sketch.py`), the land is `atlas/picture.py`'s.

**A world from a picture of a map, by hand.** `scripts/world_from_picture.py map.jpg spec.json out.json` turns a painted
map (a published setting's, a hand-drawn one) into the same Full JSON: its colours are read as sea, ice, desert,
scrub, hills, grass, forest and mountains (`--kinds kinds.png` shows the guess), heights, rain and land cover follow
them, and `spec.json` names the realms (capital, reach in km) and places (where they are in the picture) and rivers by
their mouths (`atlas/picture.py`). Upload the result with *Use my Azgaar export*.

**Your own setting.** *My own setting* builds only what the map has (its realms, provinces and towns): no invented
rulers, faiths, gods, starting town, party, history or dungeons, so a published setting's people and lore can come in
through Ingest and the Codex. *Calendar* starts the world on the first day of a year (*a plain year*, or *the
Calendar of Harptos* with Dalereckoning years; *Year of the first day*).

**The party leaves for another world.** `graph/crossing.py` `cross(src, dst, party, going=, arriving=, at=)` ends the
party, those who left and what they own in the world they left (an event says where they were last seen; that
world's forecasts go on without them) and puts copies in the new world at `at` from its today: the party, those who
came through, their things, their ties to one another, what they knew of each other, their wants and goals, and any
new `items` they bring. What they knew of the old world stays there; ids stay the same.

**Scale.** A generated world is a region, not a planet: provinces of about 20,000 km² (10–40k), towns 45–65 km
apart (a day or two on foot), highways between neighbouring capitals (one to three weeks), up to 100 / 200 / 320
towns and 60 wilds, so even a large region stays within about 1,500 graph documents. The rest of the globe is sea
beyond the maps. How each stage works, and its knobs: [docs/worldgen.md](docs/worldgen.md).

Every 🎲 rolls a field; *Surprise me* rolls a whole step. The approach changes the order you answer in; the world is
always built planet-first because a town needs a planet to sit on.

**Campaigns.** Each world is its own TerminusDB database, so worlds never mix. Switch between them from the menu in the
header (`GET /api/campaigns`, `POST /api/campaigns/active`); the choice is remembered across restarts, and running
forecasts and imports keep writing to the campaign they started in. The Greywater demo stays the default campaign.

### 6. SRD 5.2.1 content (`backend/srd/`)

A read-only catalogue built from the System Reference Document 5.2.1 by `scripts/build_srd_catalogue.py`: 328 monster
and animal stat blocks, 259 magic items, 9 species, 12 classes, 4 backgrounds and price lines. The wizard uses it for
NPC species, classes and stat-block templates (`srd_ref`), each biome's bestiary within a challenge-rating window, and
the contested magic item. See [backend/srd/README.md](backend/srd/README.md).

**The rules** (`backend/srd/rules/`, `srd/rules.py`): the whole SRD 5.2.1 as Markdown, one file a chapter
(`python -I scripts/build_srd_rules.py SRD_CC_v5.2.1.pdf` rebuilds them from the official PDF; headings come from its
bookmarks and fonts, stat blocks and spells keep their labels; tables read as plain lines). Every start-up loads them
into their own database (`RULES_DB`, default `srd_rules`, shared by every world and user) when the files have changed,
about 2,000 sections, one per heading. The Session screen's **Ask** searches them: *rules for cover*, *how does
grappling work*, *what does fireball do*, or a spell or condition's name.

**Homebrew** (`backend/srd/homebrew.py`, the **Homebrew** tab): your own creatures, peoples, treasures and spells, shaped like
SRD entries (ids `home:<name>`). Make one from blank or start from an SRD entry (search, pick, rename, change);
export and import the library as JSON to share it. Entries live in a homebrew library database (`HOMEBREW_DB`) and are
layered over the SRD: every lookup sees them first, and one can **replace** an SRD entry outright. The wizard builds
with them and gives each new world its own copy:

* a creature appears in the wilds of the biomes it lists (any biome if none), ahead of SRD fauna;
* every homebrew people joins at least one culture, and lives in the starting town (unless the world is human-led);
* a treasure can become the contested item (homebrew first, at the chosen rarity).

A **spell** has a level (0 for a cantrip), school, casting time, range, components, duration, concentration, ritual,
the classes whose lists hold it, and what it does (a blank line between paragraphs). The SRD's own spells are in the
rules, so there is nothing to start from; **Ask** on the Session screen answers with your spells first ("spell
moon blade", "how does moon blade work", or just its name), then the rules.

Worlds keep the homebrew they were built with; *Copy the library into this world* refreshes the current campaign's
copies. Scenes sent to the VTT show homebrew stat lines, and zoom-in map briefs name homebrew fauna. Entries started
from an SRD entry record it (`derived_from`) and keep its CC-BY attribution; your own entries need none.

### 7. DM dashboard (`frontend/`)

* **Session Forecaster** — session #, start/end day, days until next session, summary (paste,
  upload, or transcribe audio); live per-node progress via server-sent events.
* **DM Briefing** (`main` vs forecast diff):
  1. *Direct Ripple Effects* — Party action → affected nodes → NPC reaction trees, with reasoning.
  2. *Off-Screen Events* — chronological log; tick to cherry-pick.
  3. *Relationship & Motivation Shifts* — trust before → after (with causes), goal clocks, new
     WANTS/NEEDS/FEARS, control changes, treasury, casualties, what each agent learned.
  4. *Tavern Rumors & Hooks* — filter by location and accuracy; copy dialogue.
  Plus agent intents/activation trace and the raw TerminusDB JSON patch.
  **Why it happened** (`graph/briefing.py` `why_of`, `trail_of`): every event shows, inline, who chose it, the action,
  the goal it served, what it answered, their reasoning, and what they knew or believed that day of the things they
  acted on (and since when); a passed-on rumour shows the towns it came through (`heard_from`). Ticked off-screen
  events are kept per forecast across reloads (localStorage) with **all / none** for the list and each day; on
  **Discard & Re-run** the events left unticked are remembered (by title and actors, per session and canon save) and
  the re-run hides look-alikes behind *Show them*.
* **Branch controls** — Merge to Canon, Cherry-Pick, Discard & Re-run (fresh seed), Discard.
* **Unfinished forecasts** — runs are kept on disk, so a forecast survives a backend restart: one cut off by a
  restart shows as *interrupted* (one stopped by an error, such as a model timeout, as *failed*) and **▶ Resume**
  continues it after its last finished step, on the same branch. Real models make forecasts take minutes, so this
  matters once `MOCK_LLM=false`. A forecast another process is running (such as `scripts/forecast_check.py`) shows
  as *running elsewhere* with **Watch** instead: each run has an owner and a heartbeat, and only a run whose process
  has gone quiet (no heartbeat for 90 s) can be resumed. Merge, cherry-pick, discard and re-run refuse a branch whose
  forecast is still running.
* **Session** (`#/session`, #245) — the page to run a game night from: where the party is today (where the world says,
  or *Somewhere else…*), **Who's here** with one line only you see (their top goal, a secret they were part of in the
  last 30 days, or what they most want), creatures and rumours there, **the table itself** in the middle (the
  tabletop's `/dm/embed` page: what the players see, fog brush and shapes, tokens, pan and zoom, and **Blackout**,
  which turns the players' screen black), **Maps of here**: the maps of the place and the places holding it, one
  press puts one on the table, **Ask** under the table (instant, no AI: *who is X* or just a name, *what does X know
  (about Y)* with beliefs set apart, *stats for X*, *price of X* by the place's fortunes, *how far (from A) to B* on
  foot, riding and marching, *rules for X* / *how does X work* / a spell's name from the SRD rules; answers stack on the right, names open their cards, nothing found offers the
  assistant with the question filled in), and **What just happened?**: every line goes into tonight's log
  on the tabletop (what the next forecast reads); tick *Also add it to canon now* to send it through the quick-note
  review too. Coming up sits beside it. On a phone it's a remote: tabs **Ask**, **Table** (with Blackout), **Here**
  and **Log** under the place's name, one at a time (the table stays connected while you switch).
* **Navigation** — six pages in the header: **Session**, **Play** (Forecast → Briefing → Merge, with *Your forecasts* listed at
  the top), **World** (the atlas), **Codex** (the world as lists), **Library** (Ingest, Homebrew) and **Assistant**;
  **＋ New** for a quick note; the search box (**Ctrl/⌘+K** anywhere) opens the command palette; **🎲 Tabletop ↗** opens your tabletop's DM page. The world menu holds
  switch world, New world, Make my own copy, Share, the calendar and **Canon history and undo**; **Machines** is in
  the status menu (admins). Every screen and every opened card has its own link (`frontend/src/route.ts`:
  `#/play/<forecast>`, `#/world/place/<id>?day=&forecast=&look=`, `#/card/<id>?day=&forecast=&view=party` (a card on
  its own page, without the globe: quick on a phone, with **Show on the map**), `#/codex/<tab>`, `#/library/…`, `#/history`,
  `#/assistant`, `#/machines`; the old one-word hashes still work), and every name in the Briefing, Coming up, the
  Assistant's proposals, the Session screen and the undo preview opens its card (on the card's own page), so a place can be bookmarked or shared and the browser's Back
  steps back through opened cards. Today isn't written into a link, so a bookmark follows the world as it moves on.
  Labels say **canon** (main) and **forecast** (a forecast branch). Words used everywhere: **tabletop** (the VTT
  app), **the table** (the players' screen), **canon**, **forecast**, **rumours**, **factions**; no database or
  agent-model terms on DM screens (the Briefing's tabs: *What the party caused*, *Off-screen*, *What changed*,
  *Rumours and hooks*, *Why they did it*, *Technical diff*).
* **Look** — the status menu's *Look* picks the app's colours and fonts, kept in this browser: **Classic** (as it always
  was), **Lantern** (dark and warm), **Parchment** (ink on paper), **Slate** (dark and plain, gold accent) and
  **Daylight** (light, for reading and prep). The map keeps its own Data / Parchment / Ink switch. Fonts are bundled
  open-licence faces (Cinzel, IM Fell English SC, Inter; SIL OFL) from `@fontsource`, so nothing loads from outside.
  The tabletop (`vtt/`) is drawn with the same tokens, looks, buttons, dialogs and icons, as **Living World Engine ·
  Tabletop**: its DM screen has its own *Look* picker, and screens the engine opens (the Session screen's table, the
  tabletop link) carry the engine's look (`?look=`). `frontend/src/theme.css`, `looks.css` and `looks.ts` are copied
  into `vtt/frontend/src` by `python scripts/sync_looks.py` (a test fails while the copies differ).
* **Wizards that don't trap you** (#252) — the new-world, dungeon and *More details…* (found a place) wizards keep
  every entry when you go back, let you jump to any step you've reached from their step bar (ticked once filled in),
  and show what you're making beside every step: each summary line goes back to its step. The dungeon wizard redraws
  its plan as you choose (a sketch of the first level and its XP) and has a **Size** knob (small 1 x 5 rooms ... huge
  4 x 14); founding a place has a **How much inside** knob (bare, a few, usual, busy: the usual places for its kind).
  Changing the new world's campaign focus keeps what you set yourself. Closing a wizard you've filled in asks first.
* **Canon history and undo** — every save to canon, newest first (the engine's own schema saves hidden unless asked
  for). **Undo to here…** first lists what would change back and which saves it takes back, then puts canon back as
  it was after that save with ONE new commit (`GraphStore.restore`: TerminusDB's patch from the head to that commit,
  applied on top; `POST /api/canon/undo`). Nothing is rewound: the later saves stay in the history, so an undo is
  undone the same way. Refused while a forecast is running.
* **On a phone** — the pages sit in a tab bar along the bottom, and the header is one row. A card on the map opens as a
  sheet over the map's foot: tap its handle to fill the screen. The Codex shows cards in place of the table. Fields don't
  zoom, and the notch and home bar are kept clear. Safari's *Share → Add to Home Screen* adds it as a full-screen app
  (`public/manifest.webmanifest`, `apple-touch-icon.png`).
* **Drafts** — notes ingested into a draft of their own (Library → Ingest → *a new draft to review first*) are listed
  under the form with **Show on the map**, **Merge into canon** and **Discard**.
* **Detail cards and edits** (atlas side panel) — every name in a card opens its own card (the realm holding a
  place, people, creatures, places, events), with **← Back**, and each card shows what it is tied to (a person's
  place, realm, ties and goals; a realm's seat, lands and members). **Edit** changes its fields in place as one
  `[dm]` commit (`graph/edit.py`); a new holder for a province or place ends the old one's hold on the day shown,
  so borders over time stay right.
* **Finding things on the map** — a search box over the globe (**/** focuses it) finds places, provinces, realms,
  people, creatures and things by name or another name (whole name, then its start, then the start of a word, then
  anywhere), each shown with where it is ("seal · Greywater Docks"); `atlas/search.py`, `GET /api/atlas/search?q=`.
  Picking one flies there and opens the card (a realm shows its lands; a person or thing, the place they're in). In the
  party view it finds only places the party knows. A card opened from anywhere else (a Codex row, a briefing or tray
  link, a name in another card) takes the map there too, unless it's already in view (`PlaceDetail.at`). A line
  over the map says what more there is to see by zooming in: a town plan's streets, its street names, a local map.
  On wide screens the side panel scrolls on its own beside the map.
* **Card tabs** — a card opens on **About** (what it is, who holds it, links; a person's or realm's **wants, needs and
  fears** and **how it feels** about others and **how others feel** about it, as trust bars, strongest first; who's
  here, creatures, rumours, travel), with **Places** (inside it, Add a place), **History** (events, goals),
  **Maps & tabletop** (town plan, our own plan, linked maps, painting, the scene) and **DM tools** (party knowledge,
  and *Replace the wizard's version* behind typing the place's name) shown only when they have something.
  **Edit** opens as its own sheet with Save and Cancel always in view (Esc cancels). A card shows your newest edit to
  it with **Undo**, which takes back just that edit as a new save (`POST /api/world/undo-edit`, `GraphStore.revert`:
  the patch from that commit back to the one before, applied on top; refused if it was changed again since, when
  canon history's Undo to here is the way).
* **Places inside places** — **＋ Add a place in …** on a place's card adds a district, street, tavern, hideout… inside
  it (`POST /api/world/add`, `graph.edit.add`), from the day shown; it has no position of its own (it is where its
  town is) and takes its town's province. Edit a place's *Inside* to move it into a district. Districts, wards and
  quarters name the districts of the town's own plan and appear in a saved plan's key.
* **Add a place here** — right-click the globe (long-press on a phone) for a small menu: **＋ Add a place here**,
  **⚔️ Battle map here** (starts one straight away where one can be built: from a town's plan on the globe, or from
  the atlas out in the country) or **✦ Local map here…** (everything that can be made there, see *Zoom-in maps*). Adding drops a pin you can drag and asks for a name and a kind (buttons with icons: tavern,
  inn, temple, shrine, smithy… or any other); `GET /api/atlas/spot` says which town and district the pin is in and
  what building is under it (the kind its town plan gave it), so *Inside* and *Kind* are filled in for you. The place
  stands at its own spot (`lon`/`lat`), and **The locals know about it** (on by default) gives the town's people and
  factions a KNOWS of it, so forecasts can use it. Places with a spot show their kind's icon from zoom 13; **Move**
  on a place's card drags its pin again (not for towns and villages: their plans and maps are laid where they stand).
* **New towns, villages and castles** — *Add a place here* also founds a settlement or stronghold (the amber
  buttons: hamlet, village, town, city, capital, castle, fort, tower): it stands on its own, with **People** (a guess
  by kind if left empty), **Held by** (the province's holder to start with: a ControlEdge from that day), **A port**
  (ticked near the coast: its town plan gets a harbour) and *Whoever holds it knows about it*. It gets a town plan
  link like any settlement, a pin dropped in it later lands inside it, a castle, fort or tower is built on battle maps
  round it (`STRONGHOLD_TYPES`), and the parchment map draws it (`atlas/added.py` writes `added.geojson` from canon
  and drops the cached tiles round it; the other way, a town of the map's own that canon ends or makes a landmark
  stops being drawn there). **More details…** opens a wizard to found it whole, in one save: the place;
  who holds it and its ruler (someone new, with a title by kind, or someone already in the world); places inside it
  (suggested by kind, with names); people (one to run each place, with the usual role) and creatures (from the
  bestiary); anyone already in the world to move there; and who knows of it (the locals and holder, and whether the
  players have heard of it or been there). `POST /api/world/found` (`graph/found.py`).
* **Dungeons** (`backend/dungeon/`) — right-click the globe, **⛏ Dungeon here…**: a wizard of five steps. **Kind**
  (a creature's lair, goblin warren, bandit hideout, crypt or barrow, cult's sunken temple, abandoned mine, wizard's
  tower; the ones that suit the spot's biome and nearness to a town come first, each with a name); **Denizens** (whose
  lair it is: a new master fitted to a hard fight for the party, or a creature of the world nearby that moves into the
  deepest room; who else lives there, from the bestiary and your homebrew, only what the party can face); **Size** (1-4
  levels, 3-15 rooms a level, the party's level and number, from the party's members); **Story** (a hook to pick or
  write; whether the nearest town knows the way in, and the party); **Preview** of every level (a sketch with the
  stairs, traps and secret ways, and the DM's key of every room; *Another layout* rerolls the seed). Layouts are built
  rooms joined by corridors and doors, or rough caves joined by passages, with loops, some secret; a room reached only
  by a secret way is hidden; each level's stairs up sit under the stairs down of the level above. Rooms are stocked by
  the 2024 encounter budgets (harder deeper down; a master with its followers, a treasure vault with a hoard of the
  party's tier), traps with DCs and damage by tier, coins, magic items and secrets (`dungeon/kinds.py`,
  `layout.py`, `stock.py`). **Make it** writes it in one `[dm] Founded` commit: the dungeon (`location_type`
  `dungeon`), a place per room (its key as the description), its denizens and treasure as creatures and things in
  their rooms, and the way in known to the nearby town (not the rooms); the plan is kept in `<atlas>/dungeons/`.
  Each level becomes a Map Studio document (`dungeon/maps.py`: floors, walls, doors, furniture by room role, braziers'
  light; secret ways, hidden rooms, trap marks and room numbers on DM-only layers, a secret door drawn as wall on the
  table), exported to the VTT library with the denizens laid out on it as hidden tokens (`PUT /api/maps/{id}/tokens`
  on the VTT), in the job tray. The dungeon's card shows each level's sketch and key, **▶ on the table** (under fog)
  and **↻ Redraw** (tokens are whoever is in each room in the world now: the slain are gone).
* **Economy, phase 1** (`docs/economy.md`) — every town, city and province has a **prosperity** (ruined, poor,
  steady, thriving). In a forecast, fighting at a place and a change of holder knock it down, it recovers a little
  each day, and caravans arriving lift it; a town changing fortunes is news (an event that spreads as a rumour).
  Whoever holds a place takes its **taxes** every day (by its people and fortunes, and the holder's **tax burden**:
  light, normal, heavy or war footing, where heavier means more gold and poorer places), plus any **other income**
  (mines, tribute, tolls) set on the faction; treasuries are real gold (a faction's means, 0-100 for battles and
  prompts, follow on a log scale), and companies cost their faction
  wages every day (each company's own wage: 0.2 gp a trooper untrained by default, 2 gp trained; unpaid, they
  desert), so a realm at war spends its savings and one at peace saves. A **caravan**
  given a town to *trade with* (its card's edit sheet) shuttles between its faction's seat and that town, earning its
  faction gold each trip; a caravan caught on the road by enemies is plundered. The briefing's **Trade & fortunes**
  lists towns that changed fortunes and every caravan trip. A settlement's card has a **Shops** tab: how many taverns,
  smiths, inns, temples, apothecaries and the rest a place of its size supports (medieval support values: a tavern
  for every 400 people, a temple for every 1,500), the first few with their keeper and this week's stock at SRD prices, dearer and barer
  in a poor town; **Make it real** adds one to the world (keeper, staff, stock). **The party sells loot here**
  records a sale, as much as the town can pay this month; it lifts the town, and its holder takes a cut. A town plan
  drawn after this shows every one of those shops: its houses become the tailors, bakers, livery stables and the rest,
  labelled on the globe and on battle maps. A faction's **Magic** (edit sheet: open, distrusted or shunned) sets the
  magic shops in the places it holds: the usual number, a quarter, or none.
  **Seeing it:** the atlas's **Fortunes** switch (DM view) colours towns and provinces by their fortunes (the Key
  explains the colours); a faction's card shows its **treasury**, taxes in and wages out a day, and how long it
  lasts if it's losing money; the Codex adds **Treasury** and **gp a day** to Factions and **Fortunes** and
  **Taxes** to Places (`simulation.economy.ledger`, the same rules as a forecast round).
* **Raw materials** (`backend/atlas/resources.py`, economy phase 2, step 1) — every province produces from its own
  land, read from the atlas with no entry by hand: **timber** from forests, **grain** and **livestock** from open and
  farmed land, **stone** from hills and mountains, ore deposits there (**iron** and stone common, **copper** and **tin**
  less so, **silver** rare, **gold** and **gems** very rare; seeded by place, so they never move), and **fish** on the
  coast, rivers and lakes and from its ports. Output is worked by the province's people and scaled by its fortunes (a
  ruined province makes little). Its holder takes a **royalty** every day of a forecast: a fifth of metals and gems, a
  twentieth of timber, stone and fish (grain and livestock already pay the head tax). Mark a **mine, quarry, lumber
  camp, fishery or farm** on the map (*Add a place here*, with what it *produces*) to add 200 gp a day of it: worth
  seizing or raiding. **Shops follow local supply**: a smithy in an iron province is cheaper and fuller, one far from
  any dearer and thinner, and a town only has a **fishmonger** where fish is landed (the Shops tab says what's
  plentiful or scarce). Agents see what the provinces they know of and hold produce. **Seeing it:** a province's card
  shows what it produces a day, its holder's royalty and its deposits; a faction's money line adds royalties and what
  its lands produce; the atlas's **Resources** switch (DM view) colours provinces by what they're known for (the Key
  lists the colours); the Codex's Factions add *Its lands produce*. The table is built once per atlas into
  `resources.json` (about 1.5 s) and rebuilt when the atlas changes.
* **Goods on the move** (`backend/simulation/economy.py`, economy phase 2, step 2) — caravans now carry loads. Each
  leg takes what its province has plenty of and the other end lacks (grain to a hungry town first), else silver, gold
  or gems the other end doesn't make: up to 600 gp, which earns its faction a quarter on top of the trip's takings.
  A load keeps the province it reaches supplied for 30 days, so its shops aren't short of it. A caravan with no town
  to *trade with* finds its own market: the best-paying town in another province within 12 days' walk, not one
  held by an enemy, and comes home between trips. Plundered, the whole load is the raiders'; if the town was short
  of it, it **runs short** (an event the locals see, a knock to its fortunes, and dearer prices). **Raids on
  mines:** a seize, sabotage, attack or theft aimed at a mine, quarry, lumber camp, fishery or farm stops it for 30
  days (the event is tagged *raid*), and agents who know of one held by an enemy may go after it. A working held by
  someone other than its province's holder (seized, say) pays the royalty to them. The briefing's **Trade &
  fortunes** shows what each caravan carried.
* **Treasure and magic** (`backend/simulation/treasure.py`) — an NPC adventuring company that clears a lair brings
  its **hoard** home: coin by the strongest monster's challenge (the dungeon builder's hoard sizes). The land's holder
  takes a fifth (**treasure-trove law**), the rest goes to the company's faction, and it's spent in the nearest town
  as far as that town can pay, which lifts it like a sale. **Boom towns:** coin from loot spent in a town over the
  last 30 days, the party's sales included, puts its shop prices up, by as much as 25% once it has taken all it can
  pay (the Shops tab says *loot money: +N%*). **Magic where it's shunned:** a holder whose *Magic* is *shunned*
  seizes the magic items adventurers find on its land, and the party can't sell magic openly there. Tick *It's magic*
  and *On the black market* on the Shops tab's sale: a secret sale with no lift for the town and no cut for the
  holder, and a one-in-four chance the holder hears of it. **Lairs** with living monsters (out in the country: not a town's own sewers, nor a province's wilds) weigh on every settlement
  within 25 km: their fortunes settle 5 lower for each (15 at most) until the lair is cleared, so clearing the
  Blackfen lets Greywater thrive. A caravan whose road passes within 10 km of a lair is set on 30% of the time
  (an event); it loses its load and takings, and a town short of what it carried runs short.
* **Dungeon flavours** (`backend/dungeon/flavours.py`) — the dungeon wizard's first step also asks **Flavour**,
  **Made by** and **Age**. Kinds now include a royal tomb, delvers' halls, ruins of a lost city, and two
  **legendary** lairs: a lich's vault and a dragon's lair. Flavours suit the land and are offered first where they fit:
  *sun-kings' tombs* (sealed pyramids in the sand: mummies, a mummy lord or sphinx, sand-falls and curses), *frost
  barrows* (jarls' howes and ship-burials: wights, winter wolves), *serpent temples* (jungle step-temples: snakes,
  nagas), *delvers' halls* (forges and rune-gates: animated guardians and golems), *drowned and sunken* (marsh and
  shallows: hags, merrow), *sea caves*, *fey-haunted ruins* and *hill-forts and barrows*. Each brings its own rooms,
  guardians, masters, traps, floor and ground on the map, names in its own tongue (*The Howe of Valdvald*) and hooks.
  **Made by** its denizens, a lost civilisation, an old realm, a faith, delvers or a mage: anyone but the denizens may
  have left guardians in some rooms. **Age** (recent, old, ancient, older than history) sets its state (kept, worn,
  ruined, half-collapsed: more rubble on the map), breaks old traps (a sealed tomb's only grow deadlier, +2 DC) and
  makes its hoard richer. The plan's history line reads like *Made by the sun-kings of Amuamu some 2,100 years ago.
  It is ruined…*. A lich too strong for the party is away, with its phylactery hidden in the deepest vault; a dragon's
  colour follows its land (blue in desert, white in the cold, black in marsh…) and its age the party's level, asleep
  on a real hoard. Dragons raid like goblins do.
* **Dungeons across the world** (`backend/dungeon/placing.py`) — the world wizard's History step has **Dungeons
  across the world** (none, a few, some: about one for every two provinces, many), **Legendary lairs** (0-3) and **A
  lost civilisation** (blank: named for you). For a world you already have, the Codex's Places tab has **⛏ Dungeons
  across the world…**, with the same choices and the party's levels, a **Preview** of every one (kind, flavour, age,
  province, nearest town, level) and **Place them**: one `[dm]` commit, so History can take them all back. Spots are
  on land, outside towns, 15 km or more from each other and from dungeons already there, one a province; the kind and
  flavour suit the land (a sun-kings' tomb in the desert, a frost barrow in the tundra), and about a third of the
  built ones are the lost civilisation's, in their land's own style. Legendary lairs (a dragon's lair, a lich's vault)
  go far from the party's town, made for a party six levels above the band, and every realm has heard the legend.
  Each dungeon gets a founding event in the world's past and its nearest town knows the way in.
* **Living dungeons** (`backend/simulation/dungeons.py`) — lairs act between sessions. **Raids:** a goblin warren,
  bandit hideout or beast's den (or creatures of those kinds, orcs, gnolls, giants and the like, wherever they lair) may fall on the nearest settlement
  within 25 km, a one-in-four chance a round. The town is defended by the companies standing in it and its own people
  (a guard for every 50). Beaten, it suffers a raid (a fight at the town, so its fortunes take the knock) and its holder
  comes to **fear** the lair, which sends adventurers there sooner; holding, it drives the raiders off and cuts down
  their weakest band. Crypts, temples, towers and mines don't raid. **The master falls:** when a lair's strongest
  creature is slain, by anyone, the weaker ones left scatter into the wilds and the lair is empty. **Restocking:** a
  dungeon emptied a month ago or more may get new tenants (30% a round), creatures of its kind worth three quarters
  of what it lost, in its rooms; a dungeon the DM made empty stays empty. Each is an event in the briefing.
* **People, creatures and things at a place** — a place's card lists **Who's here**, **Creatures** and **Things**,
  each with **＋ Add**: one box finds someone already in the world (moved here from the day shown, with where they are
  now), an entry from the bestiary or item catalogue (`GET /api/catalogue/search`: your homebrew first, then the SRD;
  a creature gets its challenge rating from it, and *How many*), or makes someone new (a person's role, species,
  faction and *What drives them*: one want, need or fear to start; a thing's kind and rarity). *Known in …* (on by
  default for people) has the place's people and factions, and the person's own faction, know of them, so forecasts
  can use them at once. The edit sheet's choices (where someone is, their faction, a place's *Inside*) are
  searchable boxes, and a person, creature or item can be given a stat block (`srd_ref`) from the catalogue.
* **Ties and knowledge** — a person's or faction's card has a **Ties** tab: how they feel about others and how others
  feel about them, each with ✎ (a label such as friend, rival, liege, and a trust slider from −100 to +100), **＋ A
  tie** (and *they feel the same*), and **End the tie** (`POST /api/world/tie`); **What … knows of**, with ＋ (knows, or
  only believes) and ✕ to forget (`POST /api/world/knows`). Every other card has **Who knows**. Forecasts only use
  what an agent knows, so this is how a new place or person enters their plans. Changes end the old fact on the day
  shown and start the new one (the past keeps its feelings), and the card's Undo takes them back.
* **New factions** — **＋ New faction** on the Realms panel, or *＋ New faction “…”* in any faction box (a person's
  faction, a place's *Held by*): a name, what they are, a seat, members (their faction changes from the day), one want,
  need or fear, a colour and whether they are a major power; *Known round its seat* has the people and factions there
  know of it (`POST /api/world/add` with `type: "Faction"`, `members`, `motive`). Two factions can't share a name.
* **Command palette** — **Ctrl/⌘+K**, the header's search box or the search icon on a phone. *Go to* any page,
  forecast or world, or any place, realm, person, creature or thing by name; *Do* a quick note (with what you typed),
  start a forecast, add a faction, open the calendar, start a new world, open your tabletop or switch the look. Arrows
  move, Enter opens, Esc closes. On a read-only world it only goes places.
* **Jot it down** — **＋ New** in the header (or *Jot down* in the command palette) takes a sentence or two ("Captain Brand hired a
  sellsword named Garrick Thorne to watch the docks"), reads it like a note, and shows the ingest review's checklist:
  untick, rename, change the kind, or pick who it already is, then **Save** to canon. *This just happened* dates it today
  as session notes; otherwise it's lore. Ctrl+Enter reads it; the Codex updates as soon as it's saved.
* **Assistant** — the header's **Assistant** page (`#/assistant`) is a chat about the open world, on its today. Ask
  ("What does Sela Marrow want, and who does she trust?") and it answers from the cards; tell it what to change ("Add a
  smithy in Greywater run by a dwarf called Dorn, and have Sela distrust him") and it proposes the changes: places,
  people, creatures, things and factions, edits (moving someone, who holds a place), ties, who knows what, motives,
  goals and endings. Nothing is written until you tick changes in the column beside the chat and **Save**: each is then made the way
  its card makes it, in order, one `[dm]` commit each, so the card's Undo takes it back. Unticked ones are dropped; if
  one you kept needs one you dropped (the smith in the smithy), saving stops there and says why. The proposals are
  checked as they are made (on a copy of the world in memory, so later ones build on earlier ones), and the model sees
  any refusal and can try again. Saving is refused if canon changed since the chat began (*Save anyway* checks each
  change again as it is made). The model is `LLM_MODEL` (or `LLM_MODEL_ASSISTANT`); in mock mode it only looks up the
  names you write. Chats are kept until the engine restarts. It answers only on worlds you can change.
* **Codex** — the header's **Codex** lists the world without the map: **People** (role, where, faction, what drives
  them, goals, how many know of them), **Factions** (seat, members, holdings), **Places** (kind, inside, held by,
  population) and **Creatures & things**. Search, filter (faction, where, kind), sort by any column, tick *Needs
  attention* for people and factions nobody knows of (forecasts can't use them) or that nothing drives; click a row to
  open its card in a side panel (wide screens; *Open on its own page* there) or on its own page (phones), and
  **Show on the map** from the card. **＋ New** makes a person, creature or thing at a place, a place inside another, or a faction
  (`GET /api/world/codex?kind=people|factions|places|things&branch=&day=`).
* **Calendar** — the world menu's **📅 Calendar…** names the engine's days. Start from a year of 365 days (twelve
  months of 30 and five festival days: the Midwinter Solstice opens the year, then the equinoxes, Midsummer and Harvest
  Home) and make it yours: rename months (with an optional folk name), change their length, add, move or remove
  festival days, and say which date a day is (*Day 10 is 19 Weeping Fog, 1493 AR*; leave the year empty if your world
  doesn't count them). The time slider, the map's caption, event pop-ups, the Codex and the briefing then show dates
  ("Party action · 20 Weeping Fog"), with the day number on hover. One `[dm] Calendar` save on canon, stored with the
  world; *Remove calendar* goes back to plain day numbers (`GET`/`PUT`/`DELETE /api/world/calendar`).
* **Dates in forecasts, in each realm's words** — with a calendar, the forecast's AI calls see dates beside the day
  numbers: an agent's today and what it knows happened or is coming ("the Midwinter Solstice", "19 Nebulis"), the
  arbiter's round, each rumoured event and the session's days, and the prompts ask for dates, not day numbers, in what
  the model writes. *Names by realm* in the Calendar dialog lets a realm (any faction) call the months, festivals and
  era its own way: same days, other words. Each agent sees dates in its realm's names: its own (a faction with names),
  its faction's, else those of whoever holds where it is (the place, its parents, its province); otherwise the
  calendar's. Rumours use the names of the realm where the event happened, the arbiter the calendar's own.
* **Today** — each world keeps the party's day apart from canon's last day: a forecast taken into canon brings the
  world's moves past the session (an envoy arriving in ten days, news on its way), but today stays where the table is.
  Taking in a session's forecast moves today on to the session's last day; the atlas opens on today, new places,
  people and edits are dated from it, and the time slider still runs on to what's still to come. Slide to another day
  and **Make this today** moves it (or set it in the Calendar dialog); **Back to today** returns
  (`PUT /api/world/today`).
* **Coming up** — countdowns on the Play page: something set for a coming day (a ritual at the solstice, a wedding,
  a fleet's sailing), shown as "in 6 days" with its date. Those *taking part* know of it, and so do others you name;
  agents see what they know is coming, with the days left, and the forecast wakes those taking part when the day is
  within two weeks. A forecast that reaches the day records it as an event there (seen by everyone nearby, or secret),
  and the countdown is *due*: you say how it went (*It happened*, *It failed*, *Called off*, with what came of it),
  which ends it (`GET`/`POST /api/world/countdowns`).
* **Whereabouts** — people, creatures and things keep a dated history of where they were. Moving someone (the edit
  sheet, dragging them onto a marker, a place ending) on a day keeps where they were before as a stay ending that day;
  move them on an earlier day and only that stay changes. On the time slider everything that depends on where they are
  (the card, *Who's here*, travel times, what locals know, battle strength) shows where they were that day, and the
  card lists their **Whereabouts**. In forecasts, people who act at a place in another town **end up there** (and set
  out from there next time), the arbiter can send others elsewhere (`moves`: fleeing, going home, a prisoner taken),
  agents may choose to **travel**, and the party's members go where the party acted. The briefing lists **Who went
  where**. (`graph/presence.py`, `PresenceEdge`.)
* **Companies** — armies, war bands, adventuring parties, caravans and spy rings: a faction, a leader, named members
  and rank and file (*troops*, guards unless the company has a catalogue entry). Make one on the Codex's **Companies**
  tab; its card says what it serves, who leads it and its battle **strength**. **March…** sends a company (its people
  go with it) or a person to a place along the roads at its pace (armies slowest, spies mounted): it is **on the road**
  from that day until it arrives, drawn on the globe part way along with the way ahead dashed in its faction's colour,
  and turning it about on the road starts the new march from where it has got to. A company counts in battle where
  it stands (and a faction musters all of its own), never while on the road. A march due to arrive later doesn't move
  the branch's "now". (`graph/companies.py`, `Company`, `JourneyEdge`.)
* **Companies in forecasts** — when a faction attacks or seizes somewhere far off, its nearest idle army or war band
  marches there (setting out at the round's start), and the fight waits for it to arrive. Battles cost both sides men
  (the loser more) and send the loser's companies back to their faction's seat. Hostile companies (factions at trust
  -30 or worse) that come within 15 km of each other, one of them on the road, fight there: the stronger routs the
  other. Each round a faction pays a resource point per 100 troops; one that can't pay loses men to desertion.
  Recruiting fills out the faction's company. Towns along a march see it pass: their people and holders learn of the
  company from the day it goes by. The briefing lists **Companies**: troops before and after, and every march.
  (`simulation/warfare.py`.)
* **Spies** — a company of kind *spies* in a town watches it. Every event there, secret ones too, reaches its faction
  as soon as a rider could carry the news to its seat (its own people know at once), so that faction's agents can act
  on what their spies saw. Each round the town's holder may catch them: 8% in a quiet town, up to 20% more the busier
  it was, 50% if the holder already knows of them. Caught, the ring ends, its people go free of it, the holder learns
  who sent it, and its trust in that faction drops by 20. Make a ring on the Codex's Companies tab (nobody in the town
  is told of it) or march one in; its card says which town it watches and how late its news is.
  (`simulation/spies.py`.)
* **Adventuring parties** — a company of kind *adventurers* with nothing to do picks a lair: somewhere monsters live
  that it (its people, its faction, or the talk of the town it stands in) knows of, at most 12 days away on foot and
  not much stronger than itself, sooner one somebody **fears** (a bounty on it). It marches there and fights on
  arrival. Won: the monsters are slain and anything lying there is its leader's. Lost: it loses men, perhaps one of
  its own, and falls back to its faction's seat. The chance follows the two sides' strengths; the roll is seeded.
  (`simulation/quests.py`.)
* **Ending things** — **End…** on a DM card: a person *dies*, *leaves for good* or *vanishes*; a faction *disbands* or
  is *destroyed*; a place is *destroyed* or *abandoned* (with the places inside it; people and things there move out to
  the place it was part of); a creature is *slain* or *moves on*; a thing is *destroyed* or *lost*. From the day shown it
  is gone with its ties, motives, holdings and goals (earlier days keep it), optionally recorded as an event on the day
  with a note. A notice offers **Undo** (`POST /api/world/end`: `{id, how, note, record, branch, day}`).
* **Motives** — a person's or faction's card has a **Motives** tab: what they **want**, **need** and **fear** (someone
  or something in the world, or a few words, and how much), and their **goals**, each with a progress clock (segments,
  how many are done, how often it ticks off-screen) and what it is aimed at. ✎ changes one; *No longer* ends a motive,
  and a goal ends as *Achieved*, *Failed* or *Abandoned* (`POST /api/world/desire`, `POST /api/world/goal`). These are
  what forecasts plan from, so this is how you set an NPC's agenda; a motive's target counts as known to them.
* **Drag to move** — on a desktop, drag someone from a place's *Who's here* (or a creature or thing) onto another
  place's marker on the map to move them there.
* **Where a change lands** — every atlas card (and the Local map panel) says where its changes save: *canon* or a
  forecast, from which day. With the day slider in the past the line turns amber with **Jump to today**, and every
  change (an edit, an added place, a party mark, a map linked or painted, a plan saved) asks first, since it rewrites
  the world from that day on.
* **Job tray** (header) — paintings, town plans, our own plans, portraits and redrawn plans the DM started, and the
  world's forecasts from the last day: running (with progress), done (**Open** goes to the place, or the briefing)
  or failed (in plain words, **Details** for the server's own). The server keeps the list (`backend/jobs.py`,
  `GET /api/jobs`, per user, in memory) and watches each job in a thread of its own until it ends; for a VTT painting
  or plan that watcher is what links the finished map to its place, so a job started from a card closed before it
  finished still lands. Jobs started on the tabletop itself (a map, a portrait, a Map Studio pack) are listed too
  ("on your tabletop"; #251): one job list for both apps. The engine owns every map tied to a place, so a finished
  tabletop map tagged with one of this world's places is linked to it here, even if no watcher saw it end.
  **Status** (header) holds who is signed in and the database, model and tabletop, with a red
  dot when something is down.
* **Plain errors** — the commonest failures read as what to do (the tabletop needs updating or isn't answering, the
  AI model isn't answering, the world is read-only) instead of the raw server text (`friendly()` in `api.ts`; the
  raw text is in the browser console).

### 8. Party view: fog of war on the atlas (`backend/atlas/party.py`)

The atlas's **Party view** applies the agents' epistemic rule to the players: the party faction and its members see
only what they know, on that branch and day.

* **Visited** places: KNOWS marks, places where the party took part in an event, where a member is, and everything
  that contains them. Their province is clear and shows who holds it.
* **Heard-of** places: anything else the party legally knows (BELIEVES marks, events it knows of, goals and
  relationships). Name only; its province is half-fogged with no holder.
* Everything else is fog. Events are the ones the party knows or took part in; rumors are the ones it knows plus
  tavern talk where it is now, never with their accuracy. Comparing branches is off.
* In the DM view each place has **Party knowledge: Been there / Heard of / Unknown**. Marks are bi-temporal
  EpistemicEdges from the slider's day, so earlier days keep their fog. *Send scene to the VTT* marks the place
  visited (the table is where the party is).
* **Party map on the table** (`backend/atlas/party_map.py`): in Party view, *▶ Party map on the table* draws the
  party's view as an overland map (parchment, rivers, roads, soft fog over land and sea, names of what they know, a
  "you are here" ring) and shows it on the players' table, fitted to the screen with the battle grid hidden. While
  it is up, every *Party knowledge* mark redraws it; older party maps of the same world are removed from the VTT
  library. *preview* opens the image.
  It is drawn in a cartographer's style (`backend/atlas/cartography.py`, epic #58): coasts with the cell zigzag
  smoothed out and inked, ripple lines and a pale band of shallows along them, biomes and the holding realm laid on
  as soft painted washes, dotted province borders, rivers that widen towards the sea, serif lettering, and an aged
  parchment finish. The importer keeps a `relief.geojson` layer (height and biome per land cell) for terrain symbols;
  a world imported before it was added draws without it until re-imported.
* **Terrain symbols** (#55, `backend/atlas/symbols.py`), in the hand-inked tradition of classic fantasy maps (our own
  drawings, made in code, in ink on the paper like Tolkien's: no coloured fills): jagged mountains, often with a
  lower second summit, chained into ranges with fine strokes down their shadowed slopes (snow-capped on the heights
  and ice), dome hills, downs on
  open rises, broadleaf and pine forests, jungle and palms, marsh reeds over standing water, grass tufts, savanna
  trees, heath, desert stipple and dunes, cracked wastes, ice, cliff hachures along high coasts, and bridges and
  fords where roads and trails cross rivers. They are placed from the relief layer at a fixed size (density follows
  area, not zoom), kept off water, roads, rivers and towns, drawn back to front, and hidden by the fog like the rest.
* **Places, lettering and the frame** (#56, `backend/atlas/emblems.py`, `frame.py`): settlements are drawn by rank (a
  castle for a capital, a walled city, a cluster of houses for a town, cottages for a village, an anchor at a port)
  and landmarks by type or name (ruins, towers, temples and abbeys, barrows, standing stones, caves and mines,
  lighthouses, inns, manors, crossed swords where a battle the party knows of was fought); buildings within 25 km
  of a town are listed under it. Labels never overlap: the party's place first, then capitals, towns and provinces
  (kept inside their province); realm names are lettered large, spaced and faint across their land. On a crowded
  map symbols and lettering shrink to fit. A double-ruled frame with a graticule border, a compass rose, a scroll
  cartouche and a scale bar in km and miles finish it; the unknown is blank, unexplored parchment (places only
  heard of drawn faded) and the terrain symbols keep clear of the lettering.
* **Less busy far out:** names appear as you zoom in. On the globe: capitals always, cities from zoom 5, towns from
  6.5, local places from 9, provinces from 6, seas and gulfs from 3, bays, straits and lakes from 5.5; parchment tiles
  draw towns from about zoom 7 and thin the terrain far out. On the party map, by how close-in it is (how far apart its
  towns are drawn): far out only capitals, cities, landmarks, the party's place, realms and seas are named, lesser
  towns are dots and the terrain is thinner; closer in, town, province, bay and lake names and building lists appear.
* **Parchment atlas** (#57, `backend/atlas/parchment.py`): the atlas's *look* switch (beside DM / Party view)
  switches the globe from data colours to **parchment** or **parchment (ink)** from regional zoom (3+): the party map's
  drawn look as Web Mercator raster tiles (coast, ripples, terrain symbols, rivers, roads, bridges, castles and
  towns) under the atlas's own realm colours, borders, fog, markers and lettering (in ink on paper), with sea and lake
  names. Tiles meet seamlessly (fixed cell size per zoom, no wobble or thinning, a margin both neighbours draw alike),
  take ~1 s each the first time and are cached under the atlas folder (cleared on re-import).
* **Parchment drawn ahead:** so zooming doesn't wait on that second per tile, every tile over land up to tile zoom 8
  (about zoom 7 on the globe: a few hundred tiles per look for a medium region, the far zooms first) is
  drawn in a background thread: the Parchment look after an import or a new wizard world and at start-up for the active
  campaign, either look once a world's tiles in it are first asked for (so Ink is drawn only if someone uses it). It
  pauses while a viewer's own tiles are drawing; closer zooms are still drawn when asked for. A medium region takes
  ~5-10 minutes per look the first time, a large one ~20; restarts skip what is cached. Settings: `PARCHMENT_WARM_ZOOM` (8; below 3 turns it off) and `PARCHMENT_WARM_TILES` (at most 1500
  per look, whole zooms only); progress per look is `atlas.parchment_warm` in `GET /api/atlas`.
  Tiles are drawn by `PARCHMENT_WORKERS` (3) processes side by side, down to tile zoom 15 (street level, under town
  plans, which get clear ground).
* **The rest of the world** (#74, `backend/atlas/outer.py`): a region no longer sits alone on an empty globe. Around
  it the atlas makes a low-detail version of the region's own world, with the same generator: a planet of ~100 km
  cells (the region's are ~20 km) with the same mountain chains, lakes, rivers with tributaries, rain shadows and
  biomes, realms, towns, ports and roads, and the same fractal coast detail, so on the globe and on parchment it
  reads as one map drawn with a broader brush. Its towns, rivers and lands have names in tongues foreign to the
  region, and the large lands and the oceans are named far out. Round the region's own coast the sea is kept open
  (ragged, opening to the ocean on some sides), and land is raised across the water until at least 15% of the band
  beyond is land, so the region has neighbours; the map is centred on the region, so its seam is on the far side of
  the planet. Map only, like the villages: forecasts, travel and the party know nothing of it; the party view fogs
  it. On the globe (DM view) it shows in the data colours (land, biomes, rivers, roads, towns and their names from
  about zoom 6), and parchment tiles draw it everywhere in the same hand as the region (its towns from the same zoom
  as the region's). It takes about two minutes to make, once, in the background (the parchment warmer, or the first
  time the atlas asks), into `<atlas>/<slug>/outer/` (layers ~6 MB, vector tiles ~16 MB); until then the region
  shows alone. A planet-sized map (Azgaar's whole-world maps) gets none. Setting `ATLAS_OUTER_WORLD` (on).
  **Lands from the DM's notes** (`backend/atlas/shaped.py`): a land beyond the region that the DM has written about
  can be laid out as the notes say, by putting `<atlas>/<slug>/lands.json` beside the world (`{"lands": [...]}`).
  Each land is a box (`centre` lon/lat, `size_km`) drawn into the world's heights and rain: a mountain wall on one
  side (`mountains`: `side`, `depth`, `gap` for a pass round its end, peaks high enough for snow), a named `river`
  down a valley to its mouth, a `coast` with islands and open sea past it (`sea_km`), `highlands`, a `dry` side
  (steppe), a `desert` side, single `peaks`, and its own `rain` (1 = the world's land average, whatever latitude it
  sits at). Its `states` become realms with their full names and capitals (`where: "mountains"` for one in the
  range), its towns are named in its own `syllables` (a state may have its own), and its `places` (at box
  positions -1..1) take the nearest town or get a new one. The region's own sea always wins over a land. Changing
  the file makes the world round the region, its frame and its blocks again (the file's stamp is kept in their
  metadata); the detailed blocks keep its names, places and river. Map only, like the rest of the world.
  **At the region's detail, in blocks** (epic #128, in progress): the whole planet is to be detailed like the region
  (~20 km cells, provinces, villages) in blocks of about 2,000 km, made one at a time and written to disk, since the
  map layers of a planet in one piece grow with the square of its cells. Every block follows one **frame**
  (`backend/atlas/blocks.py`, #129): the coarse pass itself (per cell height, biome, realm, culture and flux; the big
  rivers, trunk roads and sea lanes; the realms and their capitals) and an equal-area block grid, each block marked
  land, sea or touching the region's own map. It is made on demand in ~15 s into `outer/frame.npz` + `frame.json`
  (~1 MB).
  **A block** (`backend/atlas/blockgen.py`, #130) is made like a small region (~19,000 cells of 20 km over its square
  and a 300 km margin, clipped back) in ~40-75 s and ~0.6 GB, into `outer/blocks/<id>/` (the region's layers, villages
  and named waters included). Neighbours never see each other, so what must meet at an edge comes from planet-wide
  functions: heights (the frame's, smoothed, plus noise on the sphere), the frame's big rivers carved in as meandering
  valleys that bring their water with them, rain, realms and peoples (each realm keeps its id, name and colour), and
  the trunk roads; towns are spaced by the land at each spot (45 km on the best), not by a quota per block. Lakes are
  the frame's. Known seams: provinces stop at a block's edge, and towns near one don't see the neighbour's.
  **Every block is built in the background** (`backend/atlas/blockrun.py`, #131): nearest the region first, in
  `ATLAS_BLOCK_WORKERS` (4) low-priority processes, once the coarse world round the region is made; at start-up for
  every world on disk and whenever the atlas is opened. Blocks already made are skipped and half-written ones cleared,
  so a restart carries on where it stopped. The job tray shows "Detailing the world map: N of M areas". A full planet
  is ~100 land blocks, about 25 minutes on four workers (6-core server). Setting `ATLAS_WORLD_BLOCKS` (on).
  **The globe and the parchment draw the blocks as they land** (#132): each block carries its own vector tiles, joined
  into `outer/detail.pmtiles` (with `outer/detail.json`: the built squares) a minute or so apart; the globe covers the
  coarse world there and shows the blocks' land, rivers, roads, towns and villages at the zooms the region's own
  appear (hidden behind the fog in the party view). Parchment tiles draw a built block's terrain, towns and villages
  at the region's density; a tile touching a land block not built yet is drawn from the coarse world and not kept,
  so it is drawn again once the block lands.
* **Villages and hamlets** (#72, `backend/atlas/villages.py`): the small places between the towns, on the map only
  (they aren't graph documents, so forecasts don't know or pay for them). Made from the atlas layers (relief cells,
  towns, roads, rivers, coast), and not as a lattice: settlement comes in patches (busy vales, empty wilds, from
  smooth noise over ~60 and ~20 km), crowds along roads and rivers and round the towns, and some villages have a
  hamlet or two 1.5-3.5 km off. Each place keeps its own room (about 8 km on good, settled land, more in poor or wild
  country, with some randomness), none within 4 km of a town (a land too big for 16,000 gets them all a little
  roomier). Each
  is named from pieces of the nearest towns' names, so it sounds like its people ("Brinstead" and "Thorpmere" give
  "Brinmere"); the better-placed 40% are villages, the rest hamlets. On the globe (DM view): dots from zoom 8.5,
  village names from 9.5, hamlet names from 10.5; click one for its name and nearest town. Parchment tiles draw a
  small village symbol (in a clearing, in woods) and an ink dot per hamlet from about zoom 9. Written as
  `villages.geojson` on import; an atlas imported before this gets its villages the first time they're asked for.
  Close-in parchment tiles also got faster (each world's layers are read once, not per tile: ~1 s a tile at zoom 10-11
  instead of 3-6) and lost a patchwork: terrain symbols now keep to their own cell's shape, so a forest meets the next
  terrain along the cell edge rather than in squares. Woods have glades and thick stands and open ground goes in
  clumps (smooth noise at the map position, so tiles agree), and tiles above and below each other no longer show a
  seam (every tile of a zoom now uses one cell size, at the region's middle latitude).
* **Two looks, and curved realm names** (#57): the party map comes in `colour` (biome and realm washes) or `ink`
  (paper and ink only, like Tolkien's maps: a paper sea with inked ripples, no colour at all). Pick it next to *Party
  map on the table* (or `?style=` / `"style"` on the API); the default is the `PARTY_MAP_STYLE` setting, and a map on
  the table redraws in the style it was put up in. Realm names are lettered letter by letter along a gentle arc
  following the realm's long axis, kept on the realm's own land.
* **Named waters** (#57, `backend/atlas/waters.py`): on import the open sea, its gulfs, bays and straits (water that a
  morphological opening separates from the open sea; a strait meets it twice) and lakes are found and named from the
  land around them (*the Thessaly Sea*, *the Mordra Strait*, *the Bay of Brinstead*, *Lake Holmford*) into
  `waters.geojson`. The party map letters the waters the party knows in slanted, spaced sea-blue capitals, on the
  stretch it knows and sized to the room there.
* **Coastlines with detail as you zoom in** (#62): on import the coast loses its cell zigzag and gains fractal coves
  and headlands down to ~100 m (rougher on high, rocky coasts; lake shores too), so the globe shows more of them the
  closer you look (the tiles carry what each zoom can show) and the party and zoom-in maps use the same coast. Towns
  stay on land, ports the smoothing left inland get a narrow estuary to the water, provinces and biomes are fitted to
  the new coast and rivers end on it. Adds ~5-7 s to an import; `ATLAS_COAST_DETAIL=false` keeps the plain cell
  coast. Existing worlds get it when re-imported.

### 9. Travel times (`backend/atlas/travel.py`)

Distance now matters in the world:

* **Routes** follow the ground and the roads (`atlas/terrain.py`): every land cell of the atlas's relief has a pace
  of its own, as a share of road pace: open meadow, grassland and savanna about three quarters; hills, woods and
  desert half (the SRD's difficult terrain); rainforest, taiga and fen a third to two fifths; mountains and ice a
  quarter. The quickest way through the cells and the road network is taken (sea lanes, route group `searoutes`, are
  sailed at ship speed), so a march goes round a range or through its pass instead of over the top, and takes a road
  whenever that's quicker. An atlas without relief keeps the old flat rate (half pace off-road, 25% longer than the
  straight line). Places in the same town are no journey.
* **Water is crossed from a harbour.** A ship sails from one of the harbours nearest the start to one of those nearest
  the end (the atlas's port towns, and any place tagged `port` or `ferry` or of a harbour kind: docks, wharf, pier,
  ferry…), after half a day's wait for a sailing; a straight harbour-to-harbour line has to be mostly water. Where no
  harbour serves a shore, a boat has to be found: three days' wait. So a destroyed bridge with no ferry makes people
  go round, and tagging a landing `ferry` opens the crossing again. A company turned about at sea sails on.
* **Paces** follow the SRD's overland travel: 24 miles a day on foot, 30 on horseback, 12 for an army, news at 30 with
  riders and merchants; ships make 48 miles a day.
* **In forecasts**, an actor acting on a far-off place sets out at the start of the round and acts on arrival
  at the pace of what it set out to do: people walk; a faction's armies march (attack, seize, fortify abroad), its
  envoys, agents and spies ride (negotiate, threaten, ally, investigate…), and at home it needs no journey. The
  pace comes from the intent, not the event type a model gave it. The event's summary says how long it took (*A
  march / A ride / A journey of N days*), and late arrivals land after
  the round. Rumors reach a far tavern only once news could get there, and the locals believe them from that day.
* **In the atlas**, each place shows how far it is from where the party is (on foot, horseback, for an army, and how
  long news takes), and the route is drawn on the globe. `GET /api/travel?a=&b=` gives the same between any two
  things.

### 10. Zoom-in maps (`backend/atlas/local.py`)

Right-click the globe (long-press on a phone) and choose **✦ Local map here** for any spot, not just existing places:
the map closes in on it, a pin marks it and a panel at the bottom offers what can be made there. The engine describes the spot from the world around it: the biome underfoot, the province and who
holds it, the nearest settlement (how far, which way), a road, river or coast close by, creatures known in that
province's wilds (or the SRD's fauna for the biome) and recent public events nearby. You can edit the name and brief;
the spot becomes a `wilderness` place (painting the same spot again repaints it), the VTT paints it, and the map is
linked at true scale, so its footprint appears on the globe exactly where you zoomed in. The spot gets no dot or
name of its own on the globe (a batch of maps made a grid of them, unless the party is there): click the map's
footprint to open it.

**Battle maps from a town's own plan.** Inside a town whose plan is on the globe, the same panel offers **✦ Battle
map here**: the VTT's battle-map worker ([battlemap/](battlemap/README.md)) cuts a 40 x 28 square window of the plan
round the spot, builds it as a 3D scene in Blender (houses, roofs, walls with towers and gates, market stalls,
piers and boats, trees, hedges and clutter, all where the plan has them), renders it straight down and has ComfyUI
repaint it in an illustrated style, then adds a title, compass and scale. No grid is drawn: the map is linked at
true scale (70 px a square) so the table's own grid lines up. How well kept the place looks (**pristine**, **kept**,
**worn**, **overgrown**: clean dressed stone, then grime and moss, then ivy and weeds) comes from what the DM wrote
about the town and the place ("abandoned", "crumbling" -> overgrown; "royal", "gleaming" -> pristine; "old", "poor"
-> worn; never the generated brief), or the DM picks it. What wear looks like comes from the biome's climate: in dry
country (deserts, steppe, savanna) there is no moss or ivy, only dust, sun-bleached stone and dry scrub; in warm
Mediterranean country (grassland, seasonal forest, and temperate forest below 38 degrees) mostly dust with a little
green; in rainforests and wetlands there is more green; in the cold north (taiga, tundra) a little moss and no ivy. The climate
also decides what the houses are built of: whitewashed houses (white throws back the sun) under flat white roofs and
domes in dry country, whitewash under terracotta tiles in warm country, thatch, slate and tile over plaster and stone in temperate lands, timber under steep thatch and
wooden shingle where it pours, and log houses under turf and shingle in the north; and how they are shaped, after
the regions fantasy maps draw on: southern cities of flat roofs with rooftop terraces (rugs, pots, striped awnings,
stair huts), domes on the bigger houses and domed temples; the familiar temperate town of steep gables, chimneys and
dormers; fen and jungle villages of very steep reed thatch with deep eaves and no chimneys; and northern halls, low
under turf and shingle, with smoke holes for chimneys, boards crossed over the gables and stave temples. Who builds
changes it again: a description naming a people (dwarven, elven, high elf, halfling, orc, lizardfolk, gnomish, a
necropolis, a wizards' city) brings that people's own materials and shapes whatever the climate (basalt halls stepped up
under stone slabs with glowing forge chimneys; round houses of bark and living leaves; marble and glazed tile with
slender turrets; burrows under grassy mounds with round doors; hide tents and scrap shacks; reed huts on stilts;
verdigris copper, round towers and brass pipes; black mausoleums under lead; glowing crystal spires; moon elves'
pale stone carved like trees and set into the land (the Realms' "grey elves"); a volcanic citadel of cut grey stone
under flat basalt roofs with hot springs). A faction's **Building style** (edit sheet) sets it for every place it holds
or is seated in, whatever the words say; the town's culture
type (naval from a port, else highland, river, lake, nomadic or hunting from what the DM wrote) shifts the mix
(weatherboard, stone slabs, reed and stilts, felt yurts, log cabins under bark); and the plan's district names make a
quarter rich (dressed stone, tile, metal) or poor (straw, hide, scrap), with a hovel poorer and a mansion richer than its
street.

Battle maps made near each other join into one map over time. A map of the usual size (40 x 28 squares) is the map
of the tile it falls in (`atlas/tiles.py`: the world cut into map-sized tiles, rows a tile tall, cut into columns a tile
wide at the latitude of their quarter-degree band, so the rows of a band line up column for column), centred on the tile, so neighbouring maps meet edge to edge. Everything on a map is chosen by
where it stands, not by the window it was drawn in (each house's roof, walls and shape, each tree, tuft, heap of
crates; houses the frame cuts are built whole; open country's trees come from a grid laid on the world), so two maps
build the same street where they overlap. What is seeded by position (tufts, patches, graves) and the ground's own
textures (grass, earth, verges, paving, water) are seeded in a frame fixed to the world (`prep.world_at`: metres from
the corner of the spot's quarter-degree band, the window's `world`; `build.world_textures` moves every texture's
coordinates there), not the plan's: open country's plan is anchored at its own spot, and the ground's textures were
read round each map's middle, so the same meadow rendered differently on each map and the paint followed. Each tile is rendered with a margin of six squares and painted to match
the tiles already made next door: their pictures (the padded one each tile keeps) are laid into the new map's frame
by their offsets; the new tile is painted from its own render, then their paint is kept in the overlap and joined to
the new over three squares band by band: colour and tone fade across the whole band, fine detail switches along one
wavy line through it, so palettes meet gently and the grass stays sharp (a plain fade left a hazy strip at every join,
and starting the painter from their paint left an edge it drew as a path). The join goes house by house (a roof they
painted whole is kept whole, so it is never half thatch and half shingle), so there is no seam. On the globe a tile is drawn with its painted margin round it (`Map.margin_px`; `atlas.footprint.
with_margin`), the margin fading out at its outer edge and stepping aside wherever another map's own picture lies, so
it fills the gaps between maps (a corner, a row that doesn't quite line up) without lying over them; the globe asks
for each picture again whenever the maps change (`?maps=`), so an older tile's margin steps aside for a newer one. `renderer: "auto"` on `POST /api/atlas/local-map` uses the plan whenever one is on the
globe and the worker is up (`"plan"` / `"paint"` force one; `condition` overrides). Set `VTT_BATTLEMAP_URL` to turn it
on. A few minutes a map; without ComfyUI the unpainted render is used, and the job says so.

The map carries the atlas on across its edges: the atlas's roads (highways, roads, trails at 8, 6 and 3 m) and
rivers round the spot go into the plan, up to where the town's own streets take over, so they run exactly where the
globe draws them. Open country can be rendered too (**✦ Battle map from the atlas**) wherever a road or river runs
through: its roads, rivers and trees as thick as the biome's (deserts, tundra and snow are still painted from words).
On the globe a map melts into what's round it: it is drawn from its clean copy (no title or compass) with soft,
ragged edges (`GET /api/atlas/footprint/{vtt_map_id}`, `atlas/footprint.py`), above any town plan, with no outline
round it (a whole area of maps would be a grid of lines).

### 11. Virtual tabletop (`vtt/`)

The tabletop half of the project ("Living World Engine · Tabletop", in the engine's look: see *Look* above): a
FastAPI + SQLite service with a DM screen and a player table synced over WebSockets, AI or imported battle maps, fog
and tokens. See [vtt/README.md](vtt/README.md). It runs as the `vtt`
service in compose (port `VTT_PORT`, default 8080; its settings are the `VTT_*` variables in `.env.example`).

**Map Studio** (epic #76, in progress): hand-painted battle maps as editable documents (terrain and water painted
with materials, paths, rooms with walls and doors, objects, light, DM-only layers), rendered by the VTT at true
scale into its library. Its art comes from **asset packs** (#78) painted once on the GPU (ComfyUI + Flux: textures,
cut-out objects, clutter, reviewed on the DM screen), so each map renders in seconds. Themes: temperate wilds,
camps and taverns, and a volcanic elven citadel (cut grey stone, basalt, ash, lava, hot springs, towers, gatehouses,
chasm bridges). Phase 1 (#77) is the document,
the server renderer, storage, the API and export; see
[vtt/README.md](vtt/README.md#map-studio-epic-76). The browser editor and "start from the world" drafts follow.

The world engine talks to it server-side through `VTT_URL` (`http://vtt:8000` in compose; leave empty to switch the
link off). The link is push-only, so the VTT never needs to know about TerminusDB:

* **Maps are world facts.** Linking a VTT map to a place writes a bi-temporal `Map` document (from an in-world day,
  replacing the place's previous map) at true scale, read from the VTT's grid (AI maps are 140 ft across). The atlas
  draws each linked map's footprint on the globe, georeferenced to its place, when you zoom in close.
* **Scenes are DM-only.** *Send scene to the VTT* pushes the place's current map to the table and a self-contained
  scene to the DM screen for the chosen branch and day: holder, province and realm; who is there with what they want
  and fear; tensions; rumors to read aloud; creatures and NPC stat lines from the SRD; recent non-secret events; and
  plans in motion. Players never receive it.
* **Open in VTT from the briefing.** Every forecast event and rumor carries the place where it happened (its
  location, else a place it targets, else where its target is: a person's location, a faction's headquarters). Its
  **Open in VTT** button (▦ when a battle map is linked there, ▢ when not) shows that place as it stands on the
  forecast branch on the event's day: the map on the table and the scene on the DM screen. It's a preview, so the
  place is not marked visited (`mark_visited: false`) and nothing is written to the branch. The buttons appear only
  when a VTT is configured.
* **Maps follow the world.** *Paint it as it is* builds a map brief from world state on that branch and day (what
  the place is, who holds it, what has happened there lately; secret events are left out because the map goes on
  the players' table). You can edit the brief before the VTT paints it, and the finished map is linked from that day,
  so the map of a burned warehouse replaces the old one only from the day it burned.
* **Portrait tokens.** *Portraits* asks the VTT for a round top-down token for each person at the place who hasn't
  got one (tagged with their character id); the World panel shows them next to each name, with **◉ Place** (or
  *Put everyone on the table*) to drop them onto the map, where the DM moves them with the preview's Tokens tool.
  One step (#251): when they're painted, the place's scene is sent again if it's still the one on the tabletop.
* **Back to the World atlas.** The tabletop's DM screen has *Open in the World atlas* in its header and World panel:
  a plain link to the dashboard, on the scene's place, day and forecast (the tabletop never calls the engine). Its
  address is `VTT_ENGINE_PUBLIC_URL` (multi-user: `https://LWE_WORLD_HOST`); unset, the same host at port 5173.
  Library maps tied to a place carry a **world** badge: the atlas links, replaces and ends them; the tabletop keeps
  improvised and imported maps.
* **The table screen.** **Between scenes** blacks out the players' screen with those words on it (any words: the
  Display panel; **Blackout** is plain black), from the Session screen's table or the DM screen. A Map Studio map
  (a dungeon level) lists its **Rooms** (named rooms; secret ones marked): **Reveal** / **Hide** clears or fogs a whole
  room, walls included, in one click, and **Frame** centres the table on it (`GET /api/maps/{id}/rooms` on the
  tabletop). The engine's dungeon levels name every room by its key ("3. Guard post").
* **The session loop.** The VTT keeps a session log: DM notes typed during play, plus every map shown and scene
  opened. *From the table* in the Session Forecaster turns it into the summary and sets the session's days.

**Merging.** If `main` hasn't moved since the fork, merge is a fast-forward rebase. Otherwise the
fork-point→forecast patch is applied with TerminusDB's `apply`; if that conflicts (e.g. you
cherry-picked some events first), it falls back to a document-level 3-way merge in one commit,
with the forecast winning on documents it changed.

### 12. Helper machines (`backend/agents.py`, `backend/helper/`)

Other PCs on the same network can take work off the server (epic #137). So far they build the world's blocks (#128):
the server's own workers go outward from the region while helpers start from the far side of the planet, and every
block is made once. An admin opens **Helper machines** (in the status menu, top right) and clicks *Add a machine*
for a join code and the line to run. On **Linux** (Debian, Ubuntu, Fedora; needs root):

```bash
curl -fsSL http://<server>:8010/api/agents/install.sh | sudo sh -s -- --join <code> [--workers N]
```

The script installs Python 3.11+ and tippecanoe if the package manager has them, downloads the engine's own code
(`/api/agents/package.tar.gz`: the backend without tests, so a helper always runs the server's version) into
`/opt/lwe-helper` with a venv of `backend/requirements-helper.txt` (no database or AI clients), joins, and starts a
`lwe-helper` systemd service (user `lwe-helper`, nice 10, idle I/O, restarts itself). Run it again without `--join`
to update; `--no-service` installs without systemd; `/api/agents/uninstall.sh` removes it. Anywhere else, from a
checkout of this repository with `backend/requirements-helper.txt` installed:

```bash
cd backend
python -m helper --engine http://<server>:8000 --join <code>   # once: swaps the code for the machine's own key
python -m helper                                                # from then on (settings kept per machine)
```

It builds up to `--workers` blocks at once (default: all cores but two) at a low priority, and sends each one back
whole; the server checks it (only a block's files, its id and version) and makes its globe tiles if the helper has no
tippecanoe. A job a helper stops reporting on goes back to the queue after two minutes. In multi-user mode the API
isn't published, so set `LWE_AGENT_BIND` to the server's LAN address: `/api/agents/` is then reachable on
`LWE_AGENT_PORT` (8010) with the machine's key, and everything else there still needs the sign-in proxy.

On **Windows** (10, 11, Server 2019+), *Add a machine* also offers **Windows installer (.msi)**: the server builds it
with `wixl` (msitools, in the backend image) with its address and that join code inside, so it installs with a
double-click (one machine per download). It holds `install.ps1`, which it runs as SYSTEM: Python from python.org
(pinned, signature checked) into `Program Files\LWE Helper`, the engine's code and a venv as on Linux, the join, and
a scheduled task "LWE Helper" that starts with the machine as LocalService at below-normal priority (settings and
logs in `%ProgramData%\LivingWorldHelper`, readable only by the helper and administrators). Uninstalling it from
Apps runs `uninstall.ps1` (task, Python, code, settings); repairing it updates the code. Without the .msi, in an
administrator PowerShell: `& ([scriptblock]::Create((irm http://<server>:8010/api/agents/install.ps1))) -Join <code>`.

**Sharing Ollama** (#142): a helper with Ollama running reports its models and LAN address with each poll
(`--no-ollama` to keep it to itself). Each attempt of an engine model call goes to the least busy of the server's
own `LLM_BASE_URL` and every switched-on, online helper whose Ollama has the call's model (`LLM_MODEL`, or its kind's `LLM_MODEL_<KIND>`) and answers the server, at most
`LLM_CONCURRENCY` calls on each (forecasts run that many per server at once); one that fails is skipped for two
minutes, and `LLM_BASE_URL` is always the fallback. On the helper, Ollama must listen on the network
(`OLLAMA_HOST=0.0.0.0`) and have the model pulled under the same name; the Machines page says which machines take
calls, and why not. `LLM_POOL=false` keeps every call on `LLM_BASE_URL`; mock mode never uses the pool.

**Sharing ComfyUI** (#143): a helper with ComfyUI running (started with `--listen`; port `COMFYUI_PORT`, 8188)
reports its address, GPU and model files by folder (`--no-comfyui` to keep it to itself). The engine pushes the ones
it can reach to the VTT (`PUT /api/comfy-pool`, every 30 s when the list changes; in multi-user mode the gateway keeps
one list for every table, and only the engine's key sets it), since the VTT never calls the engine. Each painting,
animated loop and studio-pack picture then goes to the ComfyUI with the shortest queue among the configured
`VTT_COMFY_*_URL` and the helpers that have every model the workflow loads (a tie goes to the configured one); the
battle-map worker does the same for its painter, with the list sent along with each job. `COMFY_POOL=false` stops
the engine sending it.

**Updates** (#144): helpers installed by the scripts or the .msi run `python -m helper.launch`, which runs the helper
from outside its code folder. The engine names its code with every answer to a helper; when it differs, the helper
finishes the areas in hand, tells the page it's updating, and stops; the launcher fetches the engine's package, runs
pip only if `requirements-helper.txt` changed, swaps the code folder and starts the helper again (a second or two).
If that fails the old code stays, the page shows "update failed" with the reason, and it tries again an hour later.
A helper started any other way (`python -m helper` from a checkout, or an older service that runs the helper itself)
hands over to the launcher too, so every connected helper updates itself: outside an installer's folder the launcher
keeps a copy of the engine's code beside the helper's settings (`<settings>/code/app`: `%ProgramData%\LivingWorldHelper`
on Windows, `~/.config/lwe-helper` elsewhere), fetched on the first start and swapped on every update, and runs it with
the same Python; the checkout only starts it and is never changed. `--no-update` runs the checkout's own code as it is
(and `--once`/`--join-only` always do); with no engine to fetch from on a first start it runs the checkout's code and
says so. A helper with code from before this (no code fingerprint, or "updates" off on the page) needs starting once
more with today's code; a battle-map worker is updated with its helper only when the helper runs it (`battlemap_blender`
in `helper.json`, #159), not when it is started by hand.

**The battle-map farm** (#157, phase 1 #158): a helper machine that also runs a battle-map worker (`battlemap/`, on
port 8095 or `BATTLEMAP_PORT`; its key from `BATTLEMAP_KEY`, `BATTLEMAP_KEY_FILE` or `battlemap_key` in the helper's
settings) joins the farm: the engine sends it to the VTT, and each battle map goes to the worker with the fewest jobs
in hand for each of its lanes (the configured `VTT_BATTLEMAP_URL` wins a tie). The installers set one up (#159): tick *It renders battle maps too*
when adding a machine (Linux `--battlemap`, Windows the battle-map .msi or `-Battlemap`). That adds Blender
4.2.5 (blender.org, checksum and signature checked) and the Poly Haven textures and models (about 650 MB in all);
the helper runs the worker with its own key, starts it again if it stops, and updates it with itself: before an
update it leaves the farm and lets the worker finish the battle maps it has (up to an hour). Blender renders on
whatever card it finds (NVIDIA, AMD, Intel). A machine with no card it can use would take the best part of an hour
a map (a 2-core test box ran past the worker's 30-minute limit), so it stays out of the farm and the Machines page
says why; `"battlemap_cpu": true` in its `helper.json` lets it in anyway. Battle maps no longer wait behind the
VTT's other jobs: up to 8 from a table run at once, spread over the farm. `BATTLEMAP_FARM=false` keeps them on the
configured worker.

**A whole area at once**: under *✦ Battle map here* (and *Battle map from the atlas*), *Or a whole area at once…*
makes 3 × 3, 5 × 5 or 7 × 7 maps round the spot, or **all of the town** (every tile its plan on the globe touches),
up to 64 maps. It counts them first; tiles that already have a map are left alone unless you tick *Redo existing*,
and tiles with nothing to build are skipped. The maps go out in four **waves** by the tiles' column and row, so no
two neighbours are made together and each map is painted up to the maps made in the waves before it, so they join up
edge to edge. One entry in the job tray follows the batch ("Wave 2 of 4: 9 of 25 made"); **Stop** lets the maps
being made finish and starts no more. The batch is kept in memory like the tray's other jobs: a backend restart ends
it, the maps already made stay.

**What each machine is given**: under each machine, *Give it:* switches world building (CPU), its Ollama, its
ComfyUI and its battle-map worker on or off separately, e.g. a GPU PC that should paint and answer model calls but not build the world map.
Switching world building off sends the areas it holds back to the server. An Ollama that is the server's own
(`LLM_BASE_URL`) is always used by the server. The page shows each machine (online,
switched off, "needs update" when it runs older job formats and gets no work, or "older code" when only its code
fingerprint differs from the server's), what it is building, and switches it off or
removes it; the job tray counts the areas helpers built. `AGENT_PUBLIC_URL` (set by the multi-user compose file from
`LWE_AGENT_BIND`) is the address the page tells helpers to use.

---

## API

Interactive docs at `/docs`. Highlights:

| Method | Path | |
|---|---|---|
| GET | `/api/health` | TerminusDB status, mock mode, optional extras |
| POST | `/api/forecasts` | `{session_number, start_day, end_day, forecast_days, session_summary, base_branch}` → `{run_id, branch}` |
| GET | `/api/forecasts` | the open world's runs (summaries; `resumable`, `branch_gone`): the Play page offers stalled ones to resume |
| GET | `/api/forecasts/{id}/events` | SSE stream of LangGraph progress |
| POST | `/api/forecasts/{id}/resume` | continue an interrupted or failed run from its last checkpoint |
| GET | `/api/diff?base=main&compare=…` | the 4-part briefing |
| GET | `/api/diff/raw?base=…&compare=…` | TerminusDB native diff |
| POST | `/api/branches/{name}/merge` · `/cherry-pick` · `/rerun` | branch controls |
| DELETE | `/api/branches/{name}` | discard |
| GET | `/api/branches/{name}/log` | commit history |
| GET | `/api/world/snapshot?branch=&day=&commit=` | time travel |
| GET | `/api/world/agent/{id}?branch=&day=` | an agent's epistemic context |
| GET | `/api/world/names?types=&branch=&day=` | everything of some types by name (edit-form choices) |
| POST | `/api/world/add` | the DM adds a doc: `{type, fields, branch, day, locals_know}` (a place inside a town: `fields.parent`; at a spot: `fields.lon`/`lat`) |
| POST | `/api/world/tie` | how one person/faction feels about another from a day: `{a, b, trust, label, both, end, branch, day}` |
| POST | `/api/ingest/jobs/{id}/save` | save a preview as reviewed: `skip` ids, `rename`/`retype`/`merge` new things, `force` if the world moved |
| POST | `/api/assistant` | a new DM assistant chat on the open world (`messages`, `proposals`, `status`) |
| GET | `/api/assistant/{id}` | a chat as it stands (poll while `status` is `thinking`) |
| POST | `/api/assistant/{id}/messages` | ask (`text`); answered in the background, proposing changes without writing |
| POST | `/api/assistant/{id}/save` | make the `chosen` proposals in canon, in order, one `[dm]` commit each; 409 if the world moved (`force`) |
| GET | `/api/world/countdowns` | things set for a coming day, open on today (`coming`, with `in_days`) and the last settled (`past`) |
| POST | `/api/world/countdowns` | a new countdown `{name, due_day, description, actors, location, visibility, known_by}`, a change (`countdown`), or `{countdown, settle: happened\|failed\|called_off, outcome}` |
| PUT | `/api/world/today` | `{day}`: today on canon, the party's day (writes and the atlas start there) |
| GET | `/api/world/calendar` | the world's calendar (null: plain day numbers), a preset, canon's last day and its date |
| PUT | `/api/world/calendar` | save it: `calendar` (months, festivals, era, `realms`: `{realm, months, festivals, era}` names), `today` (`day` is `date` of `month` or `festival`, in `year`) |
| DELETE | `/api/world/calendar` | back to plain day numbers |
| GET | `/api/world/codex` | the codex's rows: `kind` people \| factions \| places \| things, `branch`, `day` |
| GET | `/api/world/shops?place=` | a settlement's shops, generated: counts by kind, the first few with keeper and stock |
| POST | `/api/world/shops` | make one shop of the sheet real (`{place, kind, index}`): the shop, keeper, staff, stock |
| POST | `/api/world/sell` | the party sells loot in a settlement (`{place, gp, what, magic?, black_market?}`); refused past what it can pay, and magic where it's shunned unless on the black market |
| GET | `/api/dungeons/suggest?lon=&lat=` | the dungeon wizard's choices for a spot: kinds (names, hooks, denizens, masters), the party, creatures nearby |
| POST | `/api/dungeons/plan` | preview a dungeon from the wizard's spec (nothing saved): levels, rooms, keys |
| POST | `/api/dungeons` | make it in the world; `to_vtt` draws its levels for the VTT (a job) |
| POST | `/api/dungeons/across` | dungeons across the whole world (`{count: few\|some\|many, legendary, band, lost, seed, preview}`): a preview, or one `[dm] Placed` commit |
| GET | `/api/dungeons/{uid}` | a dungeon's plan and the VTT maps made of it |
| POST | `/api/dungeons/{uid}/table` | put a level on the table (`{level, redraw}`; draws first if needed) |
| POST | `/api/world/march` | send a company (with its people) or a person to a place: `{id, to, branch, day, pace (army\|foot\|horse)}` -> days, arrival, km |
| POST | `/api/world/end` | end something from a day: `{id, how (died\|left\|vanished\|disbanded\|destroyed\|abandoned\|slain\|gone\|lost), note, record, branch, day}` |
| POST | `/api/world/desire` | a person/faction wants, needs or fears something from a day: `{agent, kind, target, text, priority, replace, branch, day}`; `{end: <desire id>}` ends one |
| POST | `/api/world/goal` | a new goal with a clock, or a change to one (`goal`): `{owner, name, target, segments, progress, every, priority, description}`; `{goal, end: achieved\|failed\|abandoned}` ends it |
| POST | `/api/world/knows` | an agent knows / believes something from a day, or forgets it (`kind: null`): `{agent, fact, kind, branch, day}` |
| GET | `/api/catalogue/search?q=&kind=monster\|species\|item\|spell` | SRD and this campaign's homebrew entries by name, homebrew first (with `cr`, `rarity`) |
| GET | `/api/atlas/spot?lon=&lat=&branch=&day=` | where a new place there would be: province, town, district, the building under it, what it could be inside |
| POST | `/api/world/edit/{id}` | the DM's edit: `{changes, branch, day}` (fields; `controller` from the day) |
| POST | `/api/places/{id}/own-plan` | draw the town with our own generator: `{branch, day, layout, push}` -> `{job}` |
| GET | `/api/own-plans/{job}` | that drawing's progress, its spec, and how it lay on the globe |
| GET | `/api/atlas?branch=&day=&compare=&view=dm\|party` | live map state: territory, places, events, rumors (party view: fog of war) |
| POST | `/api/party/knowledge` | `{place, state: visited\|heard\|unknown, branch, day}`: what the party knows of a place |
| GET | `/api/atlas/parchment/{slug}/{z}/{x}/{y}.webp?style=` | a parchment raster tile (`colour` or `ink`) |
| GET · POST | `/api/party/map.webp?branch=&day=&style=` · `/api/party/map-to-table` | the party's overland map (`style`: `colour` or `ink`) · show it on the table |
| GET | `/api/travel?a=&b=&branch=&day=` | route and days between two things: on foot, horseback, an army, news |
| GET · POST | `/api/atlas/local-brief?lon=&lat=` · `/api/atlas/local-map` | describe a spot on the globe · paint it, or render it from the town's plan (`renderer` auto/plan/paint, `condition`; poll `/api/vtt/jobs/{job}/collect`) |
| POST | `/api/atlas/local-maps` | battle maps of an area in waves across the farm (`area` around/town, `radius` 0-3, `condition`, `redo`; `preview` only counts them); one job in the tray |
| POST | `/api/jobs/{id}/stop` | stop a batch of battle maps (the maps in hand finish) |
| GET | `/api/atlas/place/{id}` · `/api/atlas/files/{slug}/{file}` | place detail · static layers (GeoJSON / PMTiles; `villages.geojson` and `outer.geojson` are made on first ask) |
| POST | `/api/atlas/import` | import an Azgaar Full JSON export |
| GET · POST | `/api/wizard/spec` · `/api/wizard/build` · `/api/wizard/jobs/{id}` · `/api/wizard/upload` | new-world wizard |
| POST · GET | `/api/wizard/sketch` (a picture) · `/api/wizard/sketch/{id}/read` (`corners`) · `/api/wizard/sketch/{id}/build` · `/api/wizard/sketch/{id}/{photo.jpg,flat.jpg,preview.png}` | the wizard's map from a picture of the DM's own map: page corners, first reading (grid of kinds), the region made from the corrected grid (an `upload_id`) |
| GET · POST · DELETE | `/api/campaigns` · `/api/campaigns/active` · `/api/campaigns/{id}` | campaigns (one database per world) |
| POST · PUT | `/api/campaigns/{id}/copy` · `/api/campaigns/{id}/share` | your own copy of a world (opened) · co-DMs `{users}` (owner or admin) |
| GET | `/api/me` · `/api/users` | the signed-in user · people who have signed in (to share with) |
| GET | `/api/srd` · `/api/srd/entry/{id}` · `/api/srd/search?q=&kind=` | SRD catalogue info, entries (also `home:` ids), search |
| GET · POST · DELETE | `/api/homebrew` · `/api/homebrew/{uid}` | the homebrew library: list (with this world's copies), save `{entry, replace_uid?}`, remove |
| GET · POST | `/api/homebrew/from-srd/{srd_id}` · `/export` · `/import` · `/copy-to-world` | start from an SRD entry · JSON export/import · copy into the current campaign |
| GET | `/api/vtt/status` · `/api/vtt/maps` · `/api/vtt/media/{path}` | tabletop link status, its maps, proxied thumbnails |
| GET | `/api/atlas/footprint/{vtt_map_id}` | a linked map as the globe draws it: its clean still with soft, ragged edges (WebP) |
| GET · POST | `/api/places/{id}/maps` | maps linked to a place · link one `{vtt_map_id, day, branch, kind, rotation_deg}` |
| DELETE | `/api/maps/{id}` | unlink (ends the map on that day) |
| GET · POST | `/api/places/{id}/scene` · `/api/places/{id}/to-table` | preview the DM scene · push map + scene to the VTT (`mark_visited: false` for a preview) |
| GET · POST | `/api/places/{id}/map-brief` · `/api/places/{id}/paint-map` | map brief from world state · have the VTT paint it |
| GET | `/api/vtt/jobs/{job}/collect` | paint progress; links the finished map from its day |
| GET | `/api/atlas/search?q=&branch=&day=&view=` | places, provinces, realms, people, creatures and things by name, best first, with `where` and lon/lat (`view=party`: only places the party knows) |
| POST | `/api/world/undo-edit` | `{commit, branch}`: take back one of the DM's edits (a `[dm] Edited …` save) as a new save |
| POST | `/api/canon/undo` | `{commit, dry_run}`: what putting canon back as it was after that save would change · do it, as one new commit |
| GET · DELETE | `/api/jobs` · `/api/jobs/{id}` | the signed-in user's long jobs, the world's recent forecasts and the tabletop's own jobs (`kind: tabletop`) · take one off the tray (`finished`: all finished ones) |
| POST | `/api/places/{id}/tokens` | portrait tokens for the people at a place |
| GET · POST · PATCH · DELETE | `/api/machines` · `/machines/join-codes` · `/machines/{id}` | admins: helper machines (no keys) · a one-time join code · switch one on/off · remove it |
| GET | `/api/agents/install.sh\|ps1` · `/agents/uninstall.sh\|ps1` · `/agents/package.tar.gz` | helper installer and remover for Linux / Windows (the engine's address filled in) · the engine's backend code for helpers (no key needed) |
| GET | `/api/machines/helper.msi?code=` | the Windows helper installer with this engine and join code inside (admins; 503 without wixl) |
| POST · GET · PUT | `/api/agents/join` · `/agents/lease` · `/agents/jobs/{id}/renew\|fail` · `/agents/jobs/{id}/frame/{file}` · `/agents/jobs/{id}/result` | helper machines (header `X-LWE-Agent-Key`, outside sign-in): join with a code · next job (204: none) · keep / give up a job · a world's frame · the finished job (a tar) |
| GET | `/api/vtt/session-log` | the table's session log as a forecast summary |
| GET | `/api/session` | the Session screen: the party's place today (or `?place=`), who's there with a line for the DM, rumours, maps, the table |
| POST | `/api/session/note` | a line in tonight's log on the tabletop |
| POST | `/api/session/ask` | a quick answer, no AI: who is, what someone knows, stats, prices, how far, the rules |
| POST | `/api/ingest/files` · `/ingest/text` · `/ingest/audio` · `/ingest/transcribe` | ingestion (`dry_run` to preview, `in_world_day` below 0 for the recent past) |
| POST | `/api/admin/seed?reset=true` | reset to the demo world |

---

## Demo world

Greywater, end of session 13, day 10. **House Vane** (Lord Aldric Vane, Captain Hollis Brand) —
broke, wants the docks, fears the Sunken Ledger surfacing — vs **the Ashen Guild** (Sela Marrow) —
holds the docks, wants the ledger as blackmail. Wenna Tull keeps the Drowned Lantern neutral;
Brother Callum wants the Baron exposed; Brand is secretly in debt to the Guild. Four locations plus
the tavern, two items, a marsh hag, three goal clocks, rumors already circulating, and the party
(**the Lantern Company**). `sample_data/` has Obsidian notes and session notes to ingest on top. On the atlas,
Greywater is a port town of the generated region *Thessaly Reach*, and House Vane a vassal of the realm around it.

---

## Running with a real model

Everything works in mock mode; to use a real model, point the engine at any OpenAI-compatible endpoint in `.env`.
The tested setup is **Ollama on the Docker host** with an AMD 7900 XT (20 GB):

```bash
MOCK_LLM=false
LLM_BASE_URL=http://host.docker.internal:11434/v1   # the backend container reaches the host's Ollama here
LLM_MODEL=qwen3.8:27b-16k           # qwen3.8:27b at a 16K context (32K won't fit beside it in 20 GB); or qwen2.5:14b-instruct
LLM_REASONING_EFFORT=none           # reasoning models: skip the thinking before the JSON (empty for instruct models)
LLM_JSON_MODE=json_schema           # Ollama constrains decoding to the schema: far fewer invalid replies
LLM_MAX_TOKENS=4096                 # a looping model stops here instead of running to the timeout
LLM_CONCURRENCY=1                   # one GPU
LLM_TIMEOUT_SECONDS=300
```

**A model per kind of call.** `LLM_MODEL` is used for every call unless that kind has its own:
`LLM_MODEL_SESSION` (the session notes), `LLM_MODEL_AGENT` (each NPC's and faction's intent, by far the most calls),
`LLM_MODEL_ARBITER` (what happens), `LLM_MODEL_RUMORS`, `LLM_MODEL_EXTRACT` (lore from notes), `LLM_MODEL_PROSE`
(the wizard's descriptions) and `LLM_MODEL_ASSISTANT` (the DM assistant's chat). For example a small fast model for agents and rumours and the big one for the session
and the arbiter:

```bash
LLM_MODEL=qwen3.8:27b-16k
LLM_MODEL_AGENT=qwen3:8b
LLM_MODEL_RUMORS=qwen3:8b
```

A kind's model goes to every server whose Ollama has it: the server's own (`LLM_BASE_URL`), helper machines
(`ollama pull` it there; the Machines page says which models each has and so which calls it takes), or both. So the
small model can live on another PC's GPU alone, leaving the big one's VRAM to itself. If no server has it just then
(that helper is off), those calls use `LLM_MODEL` instead of failing. Two models on one card must fit in VRAM
together, or Ollama swaps them in and out (set `OLLAMA_MAX_LOADED_MODELS` to 2 or more). `LLM_REASONING_EFFORT`,
`LLM_JSON_MODE` and the other settings apply to every model. `LLM_BASE_URL` counts as having a model when its
`/api/tags` lists it, or when it has no `/api/tags` (not an Ollama). The Forecaster, the status menu and `forecast_check.py` show each model with its
kinds of call.

**Set up Ollama first:**

* **Context length.** Ollama defaults to 4,096 tokens and *silently truncates* longer prompts
  (`truncating input prompt limit=2050 prompt=4795` in its log). The session-notes prompt with its schema is about
  4.8K tokens, so set `OLLAMA_CONTEXT_LENGTH` to at least 8192 on the Ollama side (32768 for a 14B model; about
  16384 is what fits beside a 27B model's weights in 20 GB) and restart Ollama.
* **VRAM.** `ollama ps` must show `100% GPU`. Another model resident on the same card (a second Ollama, a long
  keep-alive) pushes the model into shared system memory: under 1 token/s instead of 50 to 64, and large contexts
  fail to allocate. Windows Task Manager shows dedicated VRAM.
* **Don't quantize the KV cache for JSON.** `OLLAMA_KV_CACHE_TYPE=q8_0` would fit a longer context, but it breaks
  Ollama's JSON-schema grammar for qwen3.8 (every request fails on its first token, `Unexpected empty grammar stack`,
  and comes back as HTTP 200 with empty content). `OLLAMA_FLASH_ATTENTION=1` is fine.
* **AMD on Windows: run Ollama natively, not in a container.** Under Docker Desktop / WSL2 the GPU is exposed only
  as `/dev/dxg` (no `/dev/kfd`), so the `ollama/ollama:rocm` image can't use it; the native Windows build (ROCm)
  detects the card (gfx1100) and the backend container reaches it through `host.docker.internal`.

Then check every model call before running a forecast. `scripts/llm_smoke.py` makes each of the engine's five
structured calls once on the current campaign (session notes, an NPC's decision, the arbiter, rumors, lore
extraction), read-only, and reports whether each reply validated and how long it took:

```bash
docker compose up -d --build backend
docker compose exec backend python /app/scripts/llm_smoke.py                 # all five, JSON mode from .env
docker compose exec backend python /app/scripts/llm_smoke.py json_object agent rumor   # compare a mode, some calls
```

In Git Bash on Windows, prefix with `MSYS_NO_PATHCONV=1` or it rewrites `/app/...` into a Windows path. Each attempt
is logged (`docker compose logs backend`) with its wall time, finish reason and output tokens.

First run, `qwen2.5:14b-instruct` at 32K context (15 GB VRAM, 50 to 64 tokens/s), `json_schema`: session notes,
agent, arbiter and rumors each validated in 3 to 8 s; lore extraction ran away, copying the KNOWN ENTITIES list
instead of reading the text (issue #13). A 4B model on CPU was too slow to finish a single call.

The biggest prompt is the world arbiter's, which resolves every NPC's intent for a round. It is kept small: payloads
are compact JSON, intents are trimmed, and in `json_schema` mode the prompt carries a one-line outline of the reply
instead of the whole schema (the server enforces it). Intents that touch the same agents, targets or controllers are
resolved together; unrelated ones are packed into calls of at most six intents, so 16 intents take three calls of
about 6K characters each instead of one prompt of 13K tokens. If a reply is cut off by the **context window** (it
stops well short of `LLM_MAX_TOKENS`), the error says so, with the prompt's size, and doesn't waste more attempts.

Once every call passes, run a whole forecast. `scripts/forecast_check.py` forecasts the current campaign on the
real model (one round by default), printing each step as it runs, then a report: every model call type with its
count, failures and mean/max seconds; the events, intents and rumors that came out, plus samples to read; and the
forecast branch, which stays in the campaign so you can open its DM Briefing (discard it when done).

```bash
docker compose exec backend python /app/scripts/forecast_check.py              # 1 round, the demo session notes
docker compose exec backend python /app/scripts/forecast_check.py --days 9     # 3 rounds of 3 days
docker compose exec backend python /app/scripts/forecast_check.py --summary /app/sample_data/session-15-notes.md
```

It is an ordinary durable run: if it stops, it shows under *Unfinished forecasts* and can be resumed there.

## Development without Docker

```bash
# TerminusDB
docker run -d -p 6363:6363 -e TERMINUSDB_ADMIN_PASS=root terminusdb/terminusdb-server:v11.1.14

# Backend (Python 3.11+)
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt pytest
python scripts/seed_demo_world.py --reset
cd backend && uvicorn main:app --reload --port 8000

# Frontend
cd frontend && npm install && npm run dev            # http://localhost:5173 (proxies /api → :8000; override with VITE_API_PROXY)

# Virtual tabletop (optional; then set VTT_URL=http://127.0.0.1:8090 for the backend)
cd vtt/backend && pip install -r requirements.txt && MOCK_AI_PIPELINE=true uvicorn app.main:app --port 8090
cd vtt/frontend && npm install && VTT_BACKEND=http://localhost:8090 npx vite --port 5175

# Tests (unit + integration against a throwaway TerminusDB database)
cd backend && pytest
cd vtt/backend && pytest
```

Layout:

```
backend/
  graph/        schema.py · store.py (TerminusDB: branches, diff, merge, cherry-pick) · world.py (temporal/epistemic views)
  atlas/        azgaar.py (Azgaar Full JSON importer) · sample_world.py · service.py (tiles, live map state)
                party.py (party view: what the party knows, DM marks) · party_map.py (the party's overland map)
                travel.py (routes, roads, sea legs, travel days) · local.py (zoom-in maps of any spot)
  wizard/       spec.py (steps, choices, focuses) · builder.py (answers -> campaign, one commit per step) ·
                prose.py (the model rewrites template descriptions; public facts only)
  srd/          srd_5_2_1.json (generated) · catalogue.py (lookups, biome bestiary, NPC templates, homebrew layer)
                homebrew.py (the DM's own entries: library, validation, import/export, copies into worlds)
                builders.py · briefing.py (4-part diff) · seed.py
  simulation/   engine.py (LangGraph) · models.py (AgentIntent, WorldEvent…) · mutations.py · prompts.py
                runs.py (run records + checkpoints on disk, resume)
  ingestion/    markdown.py · documents.py · audio.py · extract.py · resolution.py · pipeline.py
  llm/          client.py (OpenAI-compatible, validated JSON) · mock.py (deterministic BDI)
  vtt_link/     client.py (VTT HTTP client) · scene.py (map links, footprints, DM scenes)
                session.py (world-aware map briefs, portrait tokens, session log -> forecast)
  api/routes.py · main.py · config.py · tests/
frontend/src/   App.tsx · api.ts · ui.tsx · route.ts · JobTray.tsx ·
                views/{Play,Forecaster,Briefing,Atlas,History,Ingest,Homebrew,NewWorld,SketchMap}.tsx
scripts/seed_demo_world.py · scripts/import_azgaar.py · scripts/build_srd_catalogue.py
scripts/llm_smoke.py (each model call once) · scripts/forecast_check.py (a whole forecast on the real model)
vtt/            the virtual tabletop (backend/ FastAPI + SQLite, frontend/ React DM screen and table)
```

## Notes & limitations

* TerminusDB branch ids can't contain `/`, so `forecast/session-14-…` is stored as
  `forecast--session-14-…`; the API and UI accept and show the slash form.
* Worlds are loaded into memory per operation (fine for hundreds–low thousands of docs). The
  `GraphStore`/`WorldView` split keeps a move to WOQL queries local if your campaign outgrows that.
* In-world time is an integer campaign day. Character location and faction treasury are updated in
  place (history kept by commits, not by valid time).
* The forecast run registry (live progress) is in-memory; finished forecasts persist as
  `ForecastRun` docs on their branch, so briefings survive restarts.
* Mock mode is a deterministic rule-based model, not an LLM: great for testing the pipeline and UI,
  less inventive than a real model.

## SRD attribution

This work includes material from the System Reference Document 5.2.1 ("SRD 5.2.1") by Wizards of the Coast LLC,
available at https://www.dndbeyond.com/srd. The SRD 5.2.1 is licensed under the Creative Commons Attribution 4.0
International License, available at https://creativecommons.org/licenses/by/4.0/legalcode.

The engine is compatible with fifth edition.

## License

MIT — see [LICENSE](LICENSE).

Icons: [Lucide](https://lucide.dev) (ISC) for actions, and pictures from [game-icons.net](https://game-icons.net) by
Lorc, Delapouite and contributors ([CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)) for world things
(`frontend/src/gameIcons.ts`, copied by `frontend/scripts/build_game_icons.mjs`). The SRD rules and catalogue are
CC-BY-4.0, as credited in their own files.
