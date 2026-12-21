# Living World Engine · Tabletop

(Formerly "Local-AI Tabletop VTT"; it shares the engine's look, kit and icons: see the main README's *Look*.)

An open-source (MIT) virtual tabletop engine for a **physical 32" 4K monitor laid flat on the table**.
It runs entirely on your LAN, draws a **calibrated 1-inch hex grid** that matches real miniature
bases, and turns a DM's one-line description into an **animated, seamlessly looping battle map**
using your own GPU box (Ollama/vLLM + ComfyUI with Flux and Wan 2.1).

- **`/table`**: fullscreen kiosk for the tabletop monitor, built from 4 layers: looping video or 4K still → ambient FX → 1" grid → fog of war
- **`/dm`**: control panel for a laptop or tablet: map library, AI map generator, Inkarnate importer, grid/FX/calibration controls, and a live fog-of-war brush that mirrors the table

This is the tabletop half of the [Living World Engine](../README.md): it runs as the `vtt` service of the
repo's `docker compose`, and the world engine's atlas can send it places to show (see *World link* below).

Works out of the box with **`VTT_MOCK_AI_PIPELINE=true`**: no GPU needed. Mock mode simulates the
pipeline stages and paints procedural 4K test maps, so you can try the whole thing on any machine.

---

## Quick start (Docker)

From the **repository root** (the VTT starts with the rest of the stack):

```bash
cp .env.example .env          # defaults to mock mode
docker compose up --build -d
```

Then, from any device on the LAN (replace `<host>` with the server's IP):

| Device | URL |
|---|---|
| Tabletop monitor (Chrome/Edge) | `http://<host>:8080/table`. Click once for fullscreen. |
| DM laptop / tablet | `http://<host>:8080/dm` |

Seed the starter pack (10 maps + 10 tokens):

```bash
docker compose exec vtt python /app/scripts/seed_starter_assets.py
```

Everything persists in the `vtt_data` Docker volume (SQLite DB, maps, thumbnails, inbox, starter pack); local runs use `vtt/data/`.

### Kiosk tips for the table PC

```bash
# Windows
"C:\Program Files\Google\Chrome\Application\chrome.exe" --kiosk --start-fullscreen --autoplay-policy=no-user-gesture-required http://<host>:8080/table
# Linux
chromium --kiosk --autoplay-policy=no-user-gesture-required --noerrdialogs http://<host>:8080/table
```

The cursor auto-hides after 2.5 s. The page requests a screen wake lock where the browser allows it
(secure contexts only), so also turn off display sleep in the OS.

---

## Calibrating the 1-inch grid

OS display scaling (typically **150 %** on a 32" 4K panel) changes how many CSS pixels make an inch,
so the VTT doesn't trust a hard-coded PPI. Calibrate it once:

1. On `/dm`, open **1-Inch Calibration** and click **Show ruler on table**.
2. The table shows 10 high-contrast cells, a yellow inch scale, and a dashed 1" base circle.
3. Lay a physical ruler on the glass and use the **−10 / −1 / −0.1 / +0.1 / +1 / +10 px** buttons
   (or type a value) until **0" to 10" measures exactly 10 inches (254 mm)**.
4. Turn the ruler off. The value (`hexFlatToFlatPx`) is saved in SQLite and sent to every table on connect.

Reference values: a 32" 3840×2160 panel is ~137.7 physical PPI, which is **~91.8 CSS px per inch at
150 %** and 137.7 at 100 %. The **32" 4K preset** button computes this from the table's reported
`devicePixelRatio`. Pointy-top hexes and squares are measured horizontally. Flat-top hexes are
measured vertically, because that's their flat-to-flat axis.

Grid options: pointy-top / flat-top hex / square, colour, opacity, line thickness (device px),
X/Y offset to line up with painted features, and optional coordinates (A1, B1…).

## Matching a map's scale (1" = 5 ft)

Calibration makes the *grid* exactly 1". Each *map* then needs its painted 5 ft squares to match that
inch. This is set per map in the **Map Scale** panel and saved with the map.

- **AI-generated and starter maps** are painted 140 ft wide, so they open at true scale automatically.
- **Imported maps** (Inkarnate, Dungeondraft, etc.) open as *Fill screen*. To fix their scale:
  1. Push the map to the table and pick **📏 Measure** in the DM's Table Preview.
  2. Drag across a known distance. Use as many painted squares as you can, since a longer line is more accurate.
  3. Type how many feet that is and click **Set 1" = 5 ft scale**.
  4. On a square grid, start the line on a painted grid corner and the map also snaps so its squares
     sit on the table grid. Fine-tune with the ⅒-square arrows or the ±0.1% zoom buttons.

To zoom by eye, scroll the **mouse wheel** over the Table Preview, use the on-screen **+ / −** buttons in
its corner, or pinch with two fingers on a tablet. Hold **Shift** for fine steps. The wheel and pinch
zoom around the cursor or fingers, and zooming always switches the map to true-scale mode, starting
from its current size.

The panel also takes the size directly as **squares across** (e.g. an Inkarnate export made 40
squares wide) or **image px per square**, and has an *AI map preset* (140 ft wide). **✥ Pan** in the
preview slides the map under the grid. Fog of war is anchored to the map image, so revealed areas
move and scale with it.

## Arranging the DM screen

Click **⊞ Edit layout** in the `/dm` header to rearrange the panels. In edit mode each panel shows as
a compact card that you can move in two ways:

- **Drag** it to reorder, or onto the other column to move it between the main area and the sidebar.
- Use the card's **↑ / ↓ / To sidebar → / ← To main area** buttons, which also work on a tablet.

**Save layout** keeps the changes and **Cancel** (or **Esc**) discards them. **Reset to default**
restores the original arrangement once you save. The layout is stored in that browser, so a laptop
and a tablet can each keep their own.

---

## The AI pipeline

```
DM text ──► LLM (OpenAI-compatible)        ──► { title, image_prompt, motion_prompt }
              enforced: "strictly 90-degree top-down orthographic battle map, zero perspective
              distortion, no grid, covering a 140ft by 80ft area (doors 5ft wide, corridors 10ft wide)"
        ──► ComfyUI  workflows/flux_battlemap.json   ──► 3840×2160 PNG still
        ──► ComfyUI  workflows/wan21_flf2v_loop.json ──► still = FIRST and LAST frame,
              locked-camera motion prompt              ──► seamless WebM loop
        ──► data/maps/ + SQLite + WebSocket notify /dm (optionally auto-push to /table)

Inkarnate PNG/WebP ──► data/inbox/ (watchdog) or /dm upload "Queue AI animation"
        ──► vision LLM writes a natural-motion-only prompt ──► Wan 2.1 FLF2V loop ──► library
```

At 140 ft × 80 ft on a 16:9 frame, one 5 ft square is 1/28 of the width. On a 32" panel that is
almost exactly 1 inch, so AI maps line up with the calibrated grid without any rescaling.

Jobs run one at a time (a single GPU queue) and stream their stage and progress to `/dm`. If the LLM
is down, a template prompt is used. If animation fails, or `COMFY_VIDEO_URL` is empty, the still map
is kept and the job message says so.

### Configuration (root `.env`)

In the shared `.env` every VTT setting carries a `VTT_` prefix (the world engine has its own `LLM_*` settings);
`docker-compose.yml` maps them to the names below. Running the VTT on its own (local development), use the
unprefixed names.

| Variable (root `.env`) | Default | Purpose |
|---|---|---|
| `VTT_PORT` | `8080` | host port for `/table` and `/dm` |
| `VTT_MOCK_AI_PIPELINE` | `true` | `false` to use the GPU services below |
| `VTT_LLM_API_URL` | `http://host.docker.internal:11434/v1` | OpenAI-compatible base URL (Ollama, vLLM, LM Studio…) |
| `VTT_LLM_MODEL` / `VTT_LLM_VISION_MODEL` | `qwen2.5:14b-instruct` / `qwen2.5vl:7b` | text and vision models |
| `VTT_COMFY_IMAGE_URL` | `http://host.docker.internal:8188` | ComfyUI running Flux |
| `VTT_COMFY_VIDEO_URL` | `http://host.docker.internal:8188` | ComfyUI running Wan 2.1 FLF2V (empty = no animation) |
| `VTT_COMFY_IMAGE_WORKFLOW` / `VTT_COMFY_VIDEO_WORKFLOW` | the two JSONs in `workflows/` | swap in your own graphs |
| `VTT_COMFY_TIMEOUT_S` | `1800` | per-job timeout |
| `VTT_WATCH_INBOX` / `VTT_INBOX_POLLING` | `true` / `true` | watched folder; polling is required on Docker Desktop bind mounts |
| `VTT_DEFAULT_HEX_PX` | `91.8` | starting grid size before calibration |
| `VTT_BATTLEMAP_URL` / `VTT_BATTLEMAP_KEY` | empty | the battle-map worker ([`../battlemap/`](../battlemap/README.md)) and its shared key; empty = no maps from plans |

Model files and node IDs are documented in [`workflows/README.md`](workflows/README.md).

---

## Map Studio (epic #76)

Hand-painted battle maps as editable documents, rendered on the server (phase 1, #77: the document, the renderer,
storage and export).

**The editor** (#86, `/dm/studio`, *Map Studio* in the DM screen's header): the list of Studio maps (dungeon levels
drawn from the World atlas arrive here too) and, per map, the server's picture with the document's shapes drawn
over it. Pan (drag empty ground, the hand tool, Space or the middle button) and zoom (wheel, + / −, F fits); a grid and
snapping (free, ½ or 1 square); layers to add, rename, reorder, hide, lock and mark DM-only; click a shape on the
chosen layer to select it, drag or arrow keys (Shift: finer) to move it, Ctrl+D duplicates, Del deletes; Ctrl+Z / Ctrl+Shift+Z
undo and redo; objects' kind, turn, size and mirroring, a room's name, any item as JSON; the map's size, ground and
seed. Every change saves itself a moment later and the picture is drawn again; *Save to library* and *Put on the
table* export it at true scale.
Painting (#86 part 2): **Paint ground** (B: a material, brush size, soft and ragged edge; strokes of one material go
into one splat; water and shallows on a water layer), **Rub out** (E: cuts the chosen ground or water layer),
**Fill a box** (X), **Place objects** (O: the object browser, with search, groups and starred favourites, size,
a random turn; R turns the selected one, Shift+R a quarter) and **Strew clutter** (C: tick several things, brush size,
how many a square, how clumped). Tools find a layer of the right kind, or make one; ground painted over a river goes on
a new layer above it, so it shows. *Art from packs* in the map's settings picks the asset packs whose pictures the map
uses (and the browser shows). Built-in pictures come from `GET /api/studio/swatch/{material|object}/{name}.webp?px=`.
Part 3: **Roads, rivers and walls** (P: click along the way, double-click or Enter
finishes, Esc drops it; road, trail, path, river, stream, or a free-standing stone wall), **Rooms** (M: drag a box,
or click a shape's corners; floor, walls, thickness; rooms may share walls) and **Doors and windows** (D: click on a
wall; door, double, arch, window or secret, width, standing open). A selected path or room shows its corners and doors
as handles: drag them, Alt+click to remove one. New ground, water and road layers go under objects and rooms; only
trees, rocks and clutter (and pack art marked turnable) get a random turn. The zoom buttons sit on the map. A map is JSON: its size in squares (default 28 x 28,
140 px per square at export, as the AI maps), a base material, and layers drawn bottom to top:

* `terrain` and `water`: splats of a material (`grass`, `meadow`, `dirt`, `mud`, `forest_floor`, `gravel`, `sand`,
  `snow`, `stone`, `flagstone`, `cobbles`, `wood_planks`, `water`, `stone_wall`) over shapes (`poly`, `circle`,
  `rect`, `stroke`, any of them `erase`) and/or a painted mask PNG, with a soft and a noise-broken edge (`soft`, `edge`
  in squares / 0-1). Water gets depth and a foam line.
* `paths`: `road`, `trail`, `path`, `river`, `stream` along points, `width` squares wide.
* `structures`: rooms: a floor polygon, walls `thickness` thick, `doors` (`door`, `double`, `secret`, `arch`,
  `window`) on the nearest wall. A secret door is wall on the table's copy. An optional `name` ("3. Guard post") lists
  the room in the DM's **Rooms** panel: reveal, hide or frame a whole room in one click (`GET /api/maps/{id}/rooms`:
  named rooms if any are named, else every room of the visible layers; rooms on DM-only layers are marked secret).
* `objects`: stamps (`tree.oak`, `tree.pine`, `tree.birch`, `bush`, `rock`, `crate`, `barrel` for now) at a point,
  turned, scaled, flipped, tinted, with a soft shadow; `seed` varies each one.
* `lighting`: ambient `day` / `dusk` / `night` / `#rrggbb` and point lights.
* `notes`: DM-only pins.

Positions are in squares, so a document doesn't care what size it is drawn at, and everything random comes from the
document's seed: the same document always gives the same picture. A Studio map shown at true scale with a square
grid gets the grid anchored to its corner (on the table and the DM preview), so the lines land exactly on its painted
squares however it is panned; the grid's own offset is still there for other maps. Any layer can be `dm_only`: in the DM's preview,
never on the table. Materials are seamless 512 px tiles made once and cached under `DATA_DIR/studio/materials`.

### Asset packs (#78)

The Studio's real art is a **pack**, painted once on the GPU and reused by every map, so a map still renders in
seconds with no GPU. *Map Studio Packs* on `/dm`: pick a theme and *Make pack*. The GPU queue (the same one as the AI
maps) paints every picture through ComfyUI and Flux, about 25-60 s each. The starter *Temperate wilds* theme is 13
grounds, 32 objects and 12 kinds of clutter, about 160 pictures, so roughly one to two hours, best left running.
*Camps and taverns* (#79) adds 6 grounds (tavern floor and flagstones, cobbled yard, trampled earth, straw, hearth
stone), 18 objects (tents, bedrolls, a spit, weapon rack, hitching post, bar counter, kegs, hearth, benches, stools,
tables, bottle shelves, a wagon, a cauldron...) and 6 kinds of clutter, 84 pictures.

* **Grounds** (meadow, dirt, flagstone...) are large pictures that needn't tile: the renderer bombs the map with
  patches cut from anywhere in them, turned and flipped at random (planks and coursed stone only by half-turns). Only
  each patch's fine detail is blended (variance-preserving, so it stays crisp); the broad colour is the material's
  own, wandering gently over the map, so no patch shows as a lighter or darker blotch (#79).
* **Objects and clutter** are painted top-down on a flat key colour, magenta for plants and green for everything else
  (pale wood, linen and red things came apart on magenta), and cut out by that colour's hue, shadows included. Every
  cut-out is checked for key colour left behind, measured against the key's true colour (Flux's background is
  sometimes rose or peach instead); a dirty one is painted again (up to 3 tries, the cleanest kept).
  Each has a size in squares and whether it may turn freely; every copy on a map is a little different.
* **Review** them as they arrive: ✓ keep, ✕ reject (never drawn), ↻ re-roll (paint a new one); a **!** marks a
  cut-out the check flagged. *Re-roll flagged* checks every cut-out and paints the flagged ones again (kept ones are
  left alone); *Paint missing* paints whatever has no picture yet. A re-roll picks up the theme's current wording.

A document uses a pack with `"pack": "<pack id>"`, or several with `"pack": ["<bought>", "<painted>"]`: the first
pack that has an asset wins, and the code-drawn art fills in the rest.

### Bought asset packs (#79)

*Import a bought pack* on the same panel takes a **.zip of top-down pictures** (from an asset maker, or anything
you've made) and makes a pack of it, reviewed and used like the painted ones:

* **opaque** pictures big enough to cover two squares become **grounds** (texture-bombed like the rest);
* **transparent** ones become **objects**, or **clutter** (flat, no shadow) when the name says so (leaves, debris,
  blood, pebbles, straw...);
* the **size in squares** is the picture's size over the maker's **pixels per square** (in their readme: often 100,
  140, 200 or 256). The empty margin is trimmed and the size kept true;
* files named alike but for a trailing number or letter (`Oak_Tree_A1`, `Oak_Tree_A2`) are **variants** of one asset;
  furniture, carts, tents, walls and the like keep their angle, everything else turns freely;
* unreadable files and pictures over 12,000 px are skipped and listed. Up to 6,000 pictures and 4 GB per zip.

Bought art stays in the VTT's data volume and never in this repository: check that the maker's licence covers
personal use in your own tools.

### How a map is put together (#79)

* **Edges:** bare ground and paving (dirt, mud, gravel, sand, stone, cobbles, flagstone, forest floor) get a fringe:
  what lay beneath creeps back over the edge in little clumps, and the rim is a touch darker. A splat's `fringe`
  (squares; `0` for none) overrides the material's. Water keeps its damp, darker bank.
* **Shading:** a room's floor darkens into the feet of its walls, and the walls throw a shadow down and to the right
  outside. Standing objects get a soft contact shadow under them as well as their cast shadow.
* **Order:** in an objects layer, flat clutter (decals) is drawn first, then everything standing from the top of the
  map down, so nearer things overlap farther ones whatever order the document lists them in.
* **Scatter:** an objects-layer item `{"scatter": ["decal.leaves", ...], "shapes": [...], "density": 0.5,
  "clump": 0.7, "edge": 0, "near_objects": 0}` strews things over an area (or the whole map) in clumps and gaps:
  Poisson counts on a quarter-square grid weighted by noise in map squares; `edge` gathers them along the area's edge,
  `near_objects` round the layer's other objects (leaves under trees). The same document gives the same scatter.
Packs live in `DATA_DIR/studio/packs/<id>/` (`manifest.json`, the pictures, thumbnails). `VTT_STUDIO_MOCK=false`
paints packs on the GPU while the rest of the AI pipeline stays mocked (it follows `VTT_MOCK_AI_PIPELINE` when
empty); `VTT_FLUX_CHECKPOINT` is the Flux file in ComfyUI's `models/checkpoints`. Mocked, packs are made from the
code-drawn art in seconds.

| Method | Path | |
|---|---|---|
| GET | `/api/studio/themes` · `/api/studio/packs` | themes; packs with how many pictures are kept / to review / rejected / still to paint |
| POST | `/api/studio/packs` | `{title, theme, variants?, only?, paint?}`: a new pack, and the GPU job painting it |
| GET · DELETE | `/api/studio/packs/{id}` | a pack's manifest; delete it |
| POST | `/api/studio/packs/{id}/paint` | paint whatever has no picture yet |
| POST | `/api/studio/packs/import` | multipart `file` (.zip), `title`, `px_per_square`: a pack from bought pictures |
| POST | `/api/studio/packs/{id}/audit` | check every cut-out; `{flagged: [[name, i]...]}` (kept ones never) |
| POST | `/api/studio/packs/{id}/reroll` | `{items?: [[name, i]...], flagged?: true}`: paint several again in one job |
| PUT · POST | `/api/studio/packs/{id}/assets/{name}/{i}` (`{status}`) · `.../reroll` | keep / reject / pending; throw one away and paint a new one |
| GET | `/api/studio/packs/{id}/files/{path}` | a pack's picture or thumbnail |

| Method | Path | |
|---|---|---|
| GET | `/api/studio/catalogue` | materials, stamps, layer kinds, path styles, door kinds |
| GET · POST | `/api/studio` | list; create `{doc}` (validated: 422 with the errors) |
| GET · PUT · DELETE | `/api/studio/{id}` | one document; replace `{doc}`; delete (its exported library map stays) |
| PUT | `/api/studio/{id}/masks/{mask}` | upload a painted mask (white = covered); use it as `"mask": "masks/<mask>.png"` |
| GET | `/api/studio/{id}/preview.webp?width=&dm=` | a smaller picture; `dm=false` shows the table's copy |
| POST | `/api/studio/{id}/export` | `{push?}`: the table's copy at full size into the library (source `studio`, tag `studio:<id>`) at true scale (`pxPerSquare` = the document's), exporting again updates the same map |

## World link

The DM screen links back with *Open in the World atlas* (header and World panel): a plain link to `ENGINE_PUBLIC_URL`
(`VTT_ENGINE_PUBLIC_URL` in the repo's `.env`; unset, the same host at port 5173), on the scene's place. The players'
screen's **Blackout** may carry words (`display.card`, "Between scenes" from the Session screen's table).

The world engine drives the VTT over its REST API (server to server; the VTT never calls back):

| Method | Path | |
|---|---|---|
| GET | `/api/maps/{id}/view` | how a map sits on the table, with `metresPerPx`, so the atlas can place it at true scale |
| GET · POST · DELETE | `/api/scene` | the DM-only *World* panel: who is at the place on the table, tensions, rumors, SRD stats (the engine sends it again when portraits it asked for are painted) |
| GET | `/api/jobs` | recent jobs: the engine lists them in its job tray, and links finished maps tagged with its places |
| POST | `/api/generate` | also takes `title` and `tags` (e.g. `lwe:Location/the-docks`), so the engine can find its paint jobs |
| POST | `/api/tokens` | `{name, description, tags}`: paint a round portrait token |
| GET | `/api/jobs/{id}` | one job's progress and result |
| GET · POST · DELETE | `/api/session-log` (`DELETE /api/session-log/{id}` for one entry) | the session log |
| POST | `/api/upload` | also takes `tags` (comma-separated); maps tagged `lwe-overland:…` open fitted to the screen with no battle grid |
| GET · POST | `/api/battlemaps/health` · `/api/battlemaps` | the battle-map worker's state · render a map from a town plan `{plan_id \| plan (+land), at, size, condition, climate (dry/warm/temperate/wet/cold), people, culture, district, margin, context (maps next door: `{map_id, dx, dy}`; their padded pictures, kept as `<id>-padded.jpg`, are sent to the worker to paint up to), description, title, subtitle, paint, tags, push}`: a job; the map is added at true scale (`source: "battlemap"`, tags `lwe-battlemap`, `condition:<level>`) |
| GET · POST · DELETE | `/api/table/tokens` | tokens on the current map: list (hidden ones too), place `{asset_id?, name?, x?, y?, size?, hidden?}`, clear |

The **Session Log** panel on `/dm` records every map pushed and scene opened automatically; type notes as play goes.
*New session* clears it, so pull it into the world engine's Session Forecaster (*From the table*) first.
Scenes and the log are only ever sent to `dm` sockets.

---

## Tokens

Portraits and markers sit on the map, above the grid and below the fog, so fogged areas hide them too.

* **Place** a token from the Library's *Tokens* tab, from the World panel (a scene's people with portraits), or with
  *+ Marker* for a plain coloured disc.
* In **Table Preview → ◉ Tokens**, drag tokens to move them; click one to rename it, set its size (½ to 6 squares),
  hide it from players or remove it (Delete key).
* Positions are stored per map in map-image coordinates, like fog, so tokens stay put when you rescale or pan, and
  each map keeps its own tokens. A size of 1 is one calibrated inch on the table at true scale.
* **Hidden tokens never reach the table**: tokens travel in their own `tokens` message, filtered per role.

---

## Starter asset pack

`scripts/seed_starter_assets.py` reads [`scripts/starter_manifest.json`](scripts/starter_manifest.json)
(10 environments: tavern, forest road ambush, dungeon corridor, underground cavern, volcano boss
arena, docks at night, flooded goblin cavern, ruined temple, frozen pass, crypt, plus 10 tokens),
generates each one through the configured pipeline, and writes them to `data/starter_pack/` with an
`index.json`. Each asset is indexed in SQLite, so it shows up in the `/dm` library.

```bash
python scripts/seed_starter_assets.py --dry-run            # list what would be generated
python scripts/seed_starter_assets.py --mock               # force mock mode
python scripts/seed_starter_assets.py --real --no-animate  # GPU stills only (fast)
python scripts/seed_starter_assets.py --keys docks-at-night --force
```

Re-runs skip assets that already exist. Fixed per-asset seeds make real-mode results reproducible.

---

## Local development (no Docker)

```bash
# backend (Python 3.11+)
cd backend
python -m venv .venv && .venv/Scripts/activate      # Windows  (source .venv/bin/activate elsewhere)
pip install -r requirements.txt pytest
uvicorn app.main:app --reload --port 8000

# frontend (Node 20+), in a second terminal
cd frontend
npm install
npm run dev            # http://localhost:5173/table and /dm, proxied to :8000
```

`npm run build` writes `frontend/dist/`, and FastAPI serves it at `:8000` directly.
Without Docker, `DATA_DIR` defaults to `./data`.

Tests:

```bash
cd backend && python -m pytest -q
```

The tests cover the mock pipeline end to end (generate, WebSocket sync, upload, inbox watcher), plus
the **real-mode** pipeline against a fake OpenAI and ComfyUI server. That run checks both workflow
templates (every node link resolves, every `_params` target exists) and the prompt, seed and frame injection.

---

## Repository layout

```
backend/
  app/
    main.py        FastAPI app: REST, /ws, /media, SPA
    state.py       live table state, per-map fog of war, settings persistence
    hub.py         WebSocket fan-out (table / dm roles)
    db.py          SQLite: assets, settings, jobs, fog, tokens, session log, Studio documents
    tokens.py      token validation, per-role visibility
    watcher.py     watchdog inbox watcher
    media.py       thumbnails + procedural mock maps/tokens
    studio/        Map Studio: document.py (the format), materials.py, stamps.py, render.py, service.py,
                   packs.py (AI-made asset packs), importer.py (bought packs from a zip)
    pipeline/
      llm.py       OpenAI-compatible text + vision prompting
      comfy.py     ComfyUI client + workflow param injection
      flows.py     text→animated map, image→loop, tokens
      jobs.py      single-GPU async job queue
  tests/
frontend/src/
  table/           /table page + calibration ruler
  dm/              /dm panels (fog editor, controls, generator, importer, jobs, library, world, session log)
  components/      shared layers (map media, FX, grid, tokens, fog)
  lib/             hex math, fog store/renderer, FX engine, WebSocket sync
workflows/         ComfyUI API workflows (Flux, Wan 2.1 FLF2V) with documented node IDs
scripts/           starter pack seeder + manifest
```

### WebSocket protocol (`/ws?role=table|dm`)

- **Server → client:** `state` (full snapshot on connect), `state_part {key, value}`, `fog_op`, `fog_full`, `fog_meta`, `job`, `jobs`, `asset_added`, `library_changed`, `toast`, `tokens {tokens}` (the table's copy leaves out hidden ones); DM only: `scene`, `log_full {entries}`, `log_entry {entry}`
- **Table → server:** `viewport {w, h, dpr}`, which drives DM preview geometry and brush sizes in inches
- **DM → server:** `grid` / `display` / `fx` / `view` `{patch}`, `calibration {patch | nudge}`, `fog_op`, `fog_reset {base}`, `fog_enabled`, `fog_undo {count}`, `token_add {token}`, `token_move {id, x, y}`, `token_update {id, patch}`, `token_remove {id}`, `tokens_clear`

`view` is the current map's placement: `{mode: cover|contain|scale, pxPerSquare, cx, cy}`. It is
stored per map. Fog ops use coordinates normalised to the map image, so the same op list renders
identically on the 4K table and on the DM's small preview, and follows the map when it is rescaled
or panned. Each map keeps its own fog and view.

## License

MIT. See [LICENSE](LICENSE). Assets you generate with your own models are yours.
